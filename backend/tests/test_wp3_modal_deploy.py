"""The Modal deploy can't take render_burn_concat down with it: the
workflow deploys render_r2 only when the Modal secret "cleocuts-r2"
exists, and the probe (ops-watch, diagnose) checks the render function
the API actually uses (CLEO_MODAL_RENDER_FN)."""
from __future__ import annotations

import importlib.util
import sys
import types

from backend import media
from conftest import REPO


def test_modal_deploy_checks_the_secret_first():
    wf = (REPO / ".github" / "workflows" / "modal-deploy.yml").read_text()
    deploy = wf[wf.index("- name: Deploy"):]
    assert "modal secret list --json" in deploy and "cleocuts-r2" in deploy
    assert "CLEO_MODAL_R2=1" in deploy and "CLEO_MODAL_R2=0" in deploy
    assert deploy.index("modal secret list") < deploy.index("modal deploy")
    # The probe checks the function the API uses.
    for name in ("modal-deploy.yml", "ops-watch.yml"):
        text = (REPO / ".github" / "workflows" / name).read_text()
        assert "--function" in text and "vars.CLEO_MODAL_RENDER_FN" in text


def _probe_module():
    path = REPO / ".github" / "scripts" / "modal_probe.py"
    spec = importlib.util.spec_from_file_location("modal_probe_t", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_probe_spawns_the_function_the_api_uses(monkeypatch):
    probe = _probe_module()
    spawned = []

    class ClientError(Exception):
        pass

    class _Call:
        def get(self, timeout):
            raise ClientError("An error occurred (404) when calling the "
                              "HeadObject operation: Not Found")

    class _Fn:
        def __init__(self, name):
            self.name = name

        def spawn(self, **kw):
            spawned.append((self.name, kw))
            return _Call()

    fake = types.SimpleNamespace(Function=types.SimpleNamespace(
        from_name=lambda app, name: _Fn(name)))
    monkeypatch.setitem(sys.modules, "modal", fake)
    exc = probe.probe(5, "render_r2")
    assert spawned[0][0] == "render_r2"
    kw = spawned[0][1]
    assert kw["out_prefix"].startswith(f"jobs/{kw['job_id']}/r1/")
    assert media.valid_job_id(kw["job_id"])
    assert probe.classify(exc, 5)[0] is True
    probe.probe(5, "render_burn_concat")
    assert spawned[1][0] == "render_burn_concat"
    assert "input_filename" in spawned[1][1]


def test_render_r2_is_only_in_a_deploy_with_the_secret():
    """`modal deploy` without CLEO_MODAL_R2=1 must not reference the
    cleocuts-r2 secret at all (Modal would refuse the whole deploy)."""
    import os
    import subprocess
    import pytest
    pytest.importorskip("modal")
    code = ("import backend.modal_render as m; "
            "print(sorted(m.app.registered_functions))")
    for flag, want in (("0", ["render_burn_concat"]),
                       ("1", ["render_burn_concat", "render_r2"])):
        env = {**os.environ, "CLEO_MODAL_R2": flag}
        out = subprocess.run([sys.executable, "-c", code], cwd=REPO, env=env,
                             capture_output=True, text=True, timeout=120)
        assert out.returncode == 0, out.stderr[-500:]
        assert out.stdout.strip().splitlines()[-1] == repr(want)


def test_probe_names_a_missing_module_instead_of_a_modal_outage():
    """render_r2 answers the probe with botocore's 404; a runner without
    botocore gets Modal's deserialization error. That must not read as
    "Modal probe failed" (crashing container), and never as healthy."""
    probe = _probe_module()

    class ExecutionError(Exception):
        pass

    exc = ExecutionError(
        "Could not deserialize remote exception due to local error: "
        "Deserialization failed because the 'botocore' module is not "
        "available in the local environment.")
    healthy, title, fix = probe.classify(exc, 5)
    assert healthy is False
    assert title == "Probe can't read Modal's answer"
    assert "pip install botocore" in fix


def test_probe_workflows_install_botocore():
    for wf in ("ops-watch.yml", "modal-deploy.yml"):
        text = (REPO / ".github" / "workflows" / wf).read_text()
        assert '"botocore>=1.43,<1.44"' in text, wf


def test_the_diagnose_log_publishes_no_job_ids():
    """The diagnose step's log is public, and with accounts off a job id
    is all it takes to open a project (launch audit #11): the Modal log
    lines it prints have every run of 12+ hex digits (job ids, upload
    keys) and Clerk user ids masked, and no start/finish lines."""
    import re
    import subprocess
    wf = (REPO / ".github" / "workflows" / "modal-deploy.yml").read_text()
    m = re.search(r"modal app logs cleocuts-render 2>&1 \\\n(.*?)\| tail -60",
                  wf, re.S)
    assert m, "the diagnose step's log filter moved"
    filters = " ".join(line.strip().rstrip("\\").strip()
                       for line in m.group(1).splitlines())
    sample = (
        "[analyze] job 0123456789ab attempt 4f3e2d1c0b9a8f7e failed: boom\n"
        "[analyze] job 0123456789ab starting\n"
        "[render] job 0123456789ab finished in 12 s\n"
        "FileNotFoundError: input not found at /vol/abcdef012345/in.mp4\n"
        "Error: uploads/user_2abcDEF345ghiJKL678/"
        "00112233445566778899aabbccddeeff.mp4\n")
    out = subprocess.run(["bash", "-c", f"cat {filters}"], input=sample,
                         capture_output=True, text=True, check=True).stdout
    assert out.count("\n") == 3                     # the error lines
    for secret in ("0123456789ab", "abcdef012345", "user_2abc",
                   "00112233445566778899"):
        assert secret not in out, secret
    assert "job <id> attempt <id> failed" in out
    assert "starting" not in out and "finished" not in out
