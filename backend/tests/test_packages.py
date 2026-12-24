"""What we install is what we locked: the image and the Modal images take
every Python package in the exact version and with the hashes of
backend/requirements.lock (scripts/lock-packages.sh)."""
from __future__ import annotations

import importlib.util
import re
import sys
from typing import NamedTuple
from unittest import mock

import pytest

from conftest import REPO

BACKEND = REPO / "backend"
SERVER = ("backend/requirements.lock", ["backend/requirements.txt"])
TESTS = ("backend/requirements-dev.lock",
         ["backend/requirements-dev.txt",
          "scripts/requirements-caption-fonts.txt"])
HASH = r" \\\n    --hash=sha256:[0-9a-f]{64}"
ENTRY = re.compile(rf"^([a-z0-9][a-z0-9-]*)==([^\s;]+)((?:{HASH})+)\n"
                   r"((?:    #.*\n)*)", re.M)


class Locked(NamedTuple):
    version: str
    hashes: frozenset[str]
    via: frozenset[str]


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def lock(path: str) -> dict[str, Locked]:
    return {m[1]: Locked(m[2], frozenset(re.findall(r"sha256:(\w+)", m[3])),
                         frozenset(ln.strip(" #").removeprefix("via ").strip()
                                   for ln in m[4].splitlines()))
            for m in ENTRY.finditer((REPO / path).read_text())}


def asked(path: str) -> dict:
    """The requirements of a file that count for the server's Python."""
    requirements = pytest.importorskip("packaging.requirements")
    env = {"python_version": "3.13", "sys_platform": "linux"}
    lines = (ln.split(" #")[0].strip()
             for ln in (REPO / path).read_text().splitlines())
    found = [requirements.Requirement(ln) for ln in lines
             if ln and not ln.startswith("#")]
    return {canonical(r.name): r for r in found
            if r.marker is None or r.marker.evaluate(env)}


@pytest.mark.parametrize("path", [SERVER[0], TESTS[0]])
def test_the_lock_holds_exact_versions_with_hashes_and_nothing_else(path):
    text = (REPO / path).read_text()
    assert len(lock(path)) > 40
    rest = [ln for ln in ENTRY.sub("", text).splitlines()
            if ln and not ln.startswith("#")]
    assert rest == []            # no other index, no link, no open version


@pytest.mark.parametrize("path, files", [SERVER, TESTS])
def test_the_lock_fits_what_we_ask_for(path, files):
    """Changed in a requirements file and not locked again: this says it
    before the image does (pip stops at a package without a hash)."""
    held = lock(path)
    for file in files:
        want = asked(file)
        assert {n for n, e in held.items()
                if any(v.startswith("-r ") and v.endswith(file)
                       for v in e.via)} == set(want), file
        for name, req in want.items():
            assert req.specifier.contains(held[name].version), name


def test_the_tests_run_on_the_servers_versions():
    server, tests = lock(SERVER[0]), lock(TESTS[0])
    both = set(server) & set(tests)
    assert {"boto3", "botocore", "httpx", "brotli"} <= both
    for name in both:
        assert tests[name].version == server[name].version, name
        assert tests[name].hashes & server[name].hashes, name


def test_what_builds_a_source_package_is_in_the_lock():
    """moviepy 1.0.3 has no wheel: pip fetches setuptools to build it, and
    takes that from the lock too (--build-constraint)."""
    held = lock(SERVER[0])
    assert held["moviepy"].version == "1.0.3" and "setuptools" in held


def test_the_image_installs_from_the_lock():
    docker = (BACKEND / "Dockerfile").read_text().replace("\\\n", " ")
    assert "COPY backend/requirements.txt backend/requirements.lock /tmp/\n" in docker
    [run] = [" ".join(ln.split()) for ln in docker.splitlines()
             if "pip" in ln and not ln.startswith("#")]
    assert run == ("RUN pip install --no-cache-dir --require-hashes "
                   "-c /tmp/requirements.lock "
                   "--build-constraint /tmp/requirements.lock "
                   "-r /tmp/requirements.txt")


@pytest.fixture(params=["backend/modal_render.py"])
def modal_calls(request, monkeypatch):
    """Every call that a file with a Modal image makes on the client."""
    fake = mock.MagicMock()
    monkeypatch.setitem(sys.modules, "modal", fake)
    path = REPO / request.param
    spec = importlib.util.spec_from_file_location("modal_image_t", path)
    spec.loader.exec_module(importlib.util.module_from_spec(spec))
    return fake.mock_calls


def test_the_modal_images_install_from_the_servers_lock(modal_calls):
    """Names only, all of them the server's; then the versions are too."""
    images = [c for c in modal_calls if c[0] == "Image.debian_slim"]
    assert images and all(c.kwargs == {"python_version": "3.13"}
                          for c in images)
    held, named = lock(SERVER[0]), asked("backend/requirements.txt")
    calls = [(c[0].rsplit(".", 1)[-1], c.args, c.kwargs) for c in modal_calls]
    steps = [c for c in calls
             if re.search(r"pip|uv_|poetry|dockerfile|micromamba", c[0])
             or re.search(r"requirements|pip install", str(c[1]))]
    assert len(steps) == 3 * len(images)
    for copy, pip, install in zip(*[iter(steps)] * 3):
        assert copy[0] == "add_local_file" and copy[2] == {"copy": True}
        source, there = copy[1]
        assert source == SERVER[0]
        # The first pip that takes hashes from a constraints file is 26.1.
        assert pip[0] == "pip_install" and pip[2] == {}
        [version] = re.findall(r"^pip==(\d+)\.(\d+)[\d.]*$", pip[1][0])
        assert tuple(map(int, version)) >= (26, 1)
        assert install[0] == "pip_install"
        assert {canonical(n) for n in install[1]} <= set(held) & set(named)
        options = install[2]["extra_options"]
        assert options.startswith("--require-hashes ")
        assert f"-c {there}" in options
        assert (f"--build-constraint {there}" in options
                or "--only-binary :all:" in options)


def test_the_lock_is_for_the_images_python():
    script = (REPO / "scripts" / "lock-packages.sh").read_text()
    assert "--python-version 3.13 " in script
    assert re.findall(r"^FROM (\S+)", (BACKEND / "Dockerfile").read_text(),
                      re.M) == ["python:3.13-slim"]
