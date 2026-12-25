"""What we install is what we locked: the image, the Modal images, the tests
and the workflows take every Python package in the exact version and with
the hashes of backend/requirements.lock (scripts/lock-packages.sh). And a
workflow runs somebody else's action only at a commit, and may write to the
repository only where a release goes out."""
from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from typing import NamedTuple
from unittest import mock

import pytest

from conftest import REPO

BACKEND = REPO / "backend"
SERVER = ("backend/requirements.lock", ["backend/requirements.txt"])
TESTS = ("backend/requirements-dev.lock",
         ["backend/requirements-dev.txt",
          "scripts/requirements-caption-fonts.txt"])
GPU = ("backend/requirements-gpu.lock", ["backend/requirements-gpu.txt"])
HASH = r" \\\n    --hash=sha256:[0-9a-f]{64}"
ENTRY = re.compile(rf"^([a-z0-9][a-z0-9-]*)==([^\s;]+)((?:{HASH})+)\n"
                   r"((?:    #.*\n)*)", re.M)
GITHUB = REPO / ".github"
WORKFLOWS = sorted((GITHUB / "workflows").glob("*.yml"))
STEPS = [*WORKFLOWS, *sorted((GITHUB / "actions").glob("*/action.yml"))]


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


@pytest.mark.parametrize("path, least", [(SERVER[0], 40), (TESTS[0], 40),
                                         (GPU[0], 3)])
def test_the_lock_holds_exact_versions_with_hashes_and_nothing_else(path, least):
    text = (REPO / path).read_text()
    assert len(lock(path)) >= least
    rest = [ln for ln in ENTRY.sub("", text).splitlines()
            if ln and not ln.startswith("#")]
    assert rest == []            # no other index, no link, no open version


@pytest.mark.parametrize("path, files", [SERVER, TESTS, GPU])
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


@pytest.fixture(params=["backend/modal_render.py",
                        ".github/scripts/llm_compare_modal.py"])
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


def test_the_ears_image_installs_from_the_locks_and_checks_its_model(monkeypatch):
    fake = mock.MagicMock()
    monkeypatch.setitem(sys.modules, "modal", fake)
    spec = importlib.util.spec_from_file_location(
        "modal_ears_t", BACKEND / "modal_ears.py")
    ears = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ears)
    calls = [(c[0].rsplit(".", 1)[-1], c.args, c.kwargs)
             for c in fake.mock_calls]
    assert ("debian_slim", (), {"python_version": "3.13"}) in calls
    for path in (SERVER[0], GPU[0]):
        assert any(c[0] == "add_local_file" and c[1][0] == path for c in calls)
    pip, *installs = [c for c in calls if c[0] == "pip_install"]
    assert re.fullmatch(r"pip==\d[\d.]+", pip[1][0])
    held = [lock(SERVER[0]), lock(GPU[0])]
    for (_, names, options), there, have in zip(
            installs, (ears.LOCK, ears.GPU_LOCK), held, strict=True):
        assert set(names) <= set(have)
        assert options == {"extra_options": "--require-hashes "
                           f"--only-binary :all: -c {there}"}
    # Every file of the model at one commit, by its checksum.
    [run] = [c[1] for c in calls if c[0] == "run_commands"]
    fetched = [c for c in run if "curl" in c]
    assert len(fetched) == len(ears.SHA256) == 5
    for name, digest in ears.SHA256.items():
        [c] = [c for c in fetched if f"/{ears.REVISION}/{name} " in c]
        assert re.fullmatch("[0-9a-f]{64}", digest)
        assert c.endswith(f"&& echo '{digest}  /model/{name}' | sha256sum -c -")


def test_one_python_for_all_that_installs_from_the_lock():
    script = (REPO / "scripts" / "lock-packages.sh").read_text()
    assert "--python-version 3.13 " in script
    assert re.findall(r"^FROM (\S+)", (BACKEND / "Dockerfile").read_text(),
                      re.M) == ["python:3.13-slim"]
    for path in WORKFLOWS:
        text = path.read_text()
        if "-c backend/requirements" in text and path.name != "web.yml":
            assert re.search(r"python-version: '3\.13'", text), path.name
    assert "PYTHON_VERSION: '3.13'" in (GITHUB / "workflows/web.yml").read_text()


def runs(path: Path) -> list[str]:
    """The shell commands of a workflow or an action, one per line."""
    yaml = pytest.importorskip("yaml")
    data = yaml.safe_load(path.read_text())
    jobs = data["jobs"].values() if "jobs" in data else [data["runs"]]
    return [ln.strip() for j in jobs for s in j["steps"]
            for ln in str(s.get("run", "")).replace("\\\n", " ").splitlines()]


def test_the_workflows_install_from_the_lock():
    seen = 0
    for path in STEPS:
        if path.name == "build.yml":     # the desktop app's own packages
            continue
        for line in runs(path):
            if not re.search(r"\bpip3? (install|download|wheel)\b", line):
                continue
            seen += 1
            assert "pip install " in line and "--require-hashes" in line, line
            assert re.search(r"-c backend/requirements(-dev)?\.lock\b", line), line
            assert ("--only-binary :all:" in line
                    or "--build-constraint backend/requirements.lock" in line), line
    assert seen >= 9


def test_other_peoples_actions_are_pinned_to_a_commit():
    """A tag can be moved to other code, a commit can't. GitHub's own
    (actions/…) and ours (./…) are named as usual."""
    others = []
    for path in STEPS:
        for ref in re.findall(r"^\s*(?:- )?uses: (.+)$", path.read_text(), re.M):
            if not re.match(r"(actions/|github/|\./)", ref):
                others.append(ref)
                assert re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}  ?# v\d+\.\d+\.\d+",
                                    ref), (path.name, ref)
    assert others


def test_the_desktop_build_checks_the_tools_it_downloads():
    text = (GITHUB / "workflows" / "build.yml").read_text()
    urls = re.findall(r'https://[^\s"]+/releases/download/[^\s"]+', text)
    assert len(urls) == 2
    for url in urls:
        after = "\n".join(text.split(url, 1)[1].splitlines()[:2])
        assert re.search(r'"[0-9a-f]{64}  \w+(\.\w+)?" \| sha256sum -c -$',
                         after), url
    [nsis] = re.findall(r"choco install .*", text)
    assert re.search(r" --version \d+\.\d+\.\d+ ", nsis)


def test_only_a_job_that_installs_nothing_may_write_to_the_repository():
    yaml = pytest.importorskip("yaml")
    writing = []
    for path in WORKFLOWS:
        data = yaml.safe_load(path.read_text())
        assert "write" not in str(data["permissions"]), path.name
        for name, job in data["jobs"].items():
            if "write" in str(job.get("permissions", "")):
                writing.append((path.name, name))
                shell = "\n".join(str(s.get("run", "")) for s in job["steps"])
                assert not re.search(r"\b(pip|npm|npx|choco|apt-get|curl|wget|python)\b",
                                     shell), name
    assert writing == [("build.yml", "upload"), ("build.yml", "release")]
