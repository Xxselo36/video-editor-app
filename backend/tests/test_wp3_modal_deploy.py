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


def _diagnose(fn: str, log: str) -> str:
    """The diagnose step's shell function `fn` (public_lines: the app's
    log, system_lines: Modal's runtime lines) as the workflow defines
    it, run on `log`."""
    import re
    import subprocess
    import textwrap
    wf = (REPO / ".github" / "workflows" / "modal-deploy.yml").read_text()
    m = re.search(r"\n( +)failure='.*?\n\1system_lines\(\) \{\n.*?\n\1\}\n",
                  wf, re.S)
    assert m, "the diagnose step's log filter moved"
    defs = textwrap.dedent(m.group(0))
    assert f"| {fn} |" in wf
    return subprocess.run(["bash", "-c", f"{defs}\n{fn}"], input=log,
                          capture_output=True, text=True, check=True).stdout


# What `modal app logs` held before the analysis stopped logging content
# (and what a library or an old line could still print): a transcript
# with "zoom", "stopp" and "error" in it, the voice-trigger pairs, the
# cleanup passes' words, ffmpeg's dump of an upload (title, position),
# exceptions that carry a transcript, an e-mail, caption characters —
# next to the lines that say what failed.
DIAGNOSE_LOG = """\
[silence] threshold=0.025→0.0213 min_gap=0.6s → 14 speech regions
[filler] 3 filler word(s) detected: ['äh', 'ähm', 'äh']
[mumble] cut 1.00-2.00s (avg conf 0.31): 'my memory of the error room'
[cmd-fix] applied 1 correction(s): [{'from': 'clear stopp', 'to': 'cleo stopp'}]
[phonetic] added stop @ 12.30s — raw='Kleo stoppt.'
[voice-triggers] heard (23 words):
[voice-triggers] hallo zusammen heute zoom meeting mit dem anwalt cleo stopp das war ein error cleo weiter
  pair: 'cleo stopp' @ 12.30s → 'cleo weiter' @ 15.20s (range=2.90s)
[hallucination] cut 40.00-44.00s (12× 'Untertitel der Amara.org-Community') — a loop
Transcribing speech: hallo zoom meeting failed in my memory
[analyze] job 0123456789ab attempt 138:3 failed after 41s: RuntimeError (812 chars) code=unreadable_video ffmpeg: [vist#0:0/none] Decoding requested, but no decoder found for: none | Error opening output file normalized.mp4. | Error opening output files: Invalid argument
[analyze] job 0123456789ab attempt 77:1 failed: OSError: MoviePy error: failed to read the duration of file /tmp/cleo_analyze_x/ws/normalized.mp4.
Here are the file infos returned by ffmpeg:
Input #0, mov,mp4,m4a,3gp,3g2,mj2, from '/tmp/cleo_analyze_x/ws/normalized.mp4':
  Metadata:
    title           : My epic fail compilation in the zoom room
    location        : +52.5163+013.3777/
[analyze] job 0123456789ab attempt 1:1 failed: ValueError: cleo stopp cleo weiter hallo zusammen
[smartcam] reframe failed: RuntimeError: tracker lost the face of max@example.com
[analyze] job 0123456789ab starting
[analyze] job 0123456789ab attempt 1:1 done: {'get': 1.2}
[render] job 0123456789ab finished in 12 s
[vost#0:0/libx264 @ 0x5642c23ce640] Invalid framerate value: None
Error opening output file /tmp/cleo_analyze_k2j4x9qa/ws/normalized.mp4.
Error opening output files: Invalid argument
Traceback (most recent call last):
  File "/pkg/modal/_runtime/container_io_manager.py", line 987, in handle_input_exception
    raise self._exception
  File "/root/backend/modal_render.py", line 350, in render_r2
    storage.get_file(mezz_key, str(mezz))
botocore.errorfactory.NoSuchKey: An error occurred (NoSuchKey) when calling the GetObject operation: The specified key does not exist.
ValueError: hallo zusammen das ist mein geheimes zoom meeting mit max@example.com in +52.5163+013.3777/
backend.captions_v2.CaptionFontError: caption layer plan failed (exit 4): uncovered characters: 你 好 世 界
KeyError: 'hallo'
[Parsed_drawtext_0 @ 0x55d00e82a500] Could not find text 'hallo zusammen wie geht es'
[groq] transcription attempt 1/3 failed: Error code: 429 - {'error': {'message': 'Rate limit reached, please try again in 1m40s.'}}
Error: uploads/user_2abcDEF345ghiJKL678/00112233445566778899aabbccddeeff.mp4
FileNotFoundError: input not found at /vol/abcdef012345/in.mp4
[modal] render_r2 failed for job 0123456789ab: fc-01JABCDEFGHJKMNPQRSTVWXYZ0 of user_2abcDEF345ghiJKL678
"""
CONTENT = ("hallo", "zusammen", "zoom", "stopp", "meeting", "anwalt",
           "weiter", "geheimes", "max@example.com", "+52.5163", "013.3777",
           "epic", "Amara", "Untertitel", "Kleo", "äh", "你", "memory",
           "Rate limit reached")
IDS = ("0123456789ab", "abcdef012345", "5642c23ce640", "user_2abc",
       "00112233445566778899", "fc-01JABCDEF")


def test_the_diagnose_log_publishes_no_content_and_keeps_the_cause():
    """The diagnose step's log is public (launch audit #11; the privacy
    policy: logs hold no content). Deny by default: only the failure
    lines of operational tags (whole words: "zoom" is no "oom", the
    voice command "stopp" no failure), tracebacks, exception classes and
    ffmpeg's own error lines — the cause the old grep dropped — every one
    masked (ids: with accounts off a job id opens a project)."""
    out = _diagnose("public_lines", DIAGNOSE_LOG)
    for text in CONTENT + IDS:
        assert text not in out, text
    lines = out.splitlines()
    assert lines[0] == (
        "[analyze] job <id> attempt 138:3 failed after 41s: RuntimeError "
        "(812 chars) code=unreadable_video ffmpeg: [vist#0:0/none] Decoding "
        "requested, but no decoder found for: none | Error opening output "
        "file normalized.mp4. | Error opening output files: Invalid argument")
    for line in (
            "[vost#0:0/libx264 @ 0x<id>] Invalid framerate value: None",
            "Error opening output files: Invalid argument",
            "Traceback (most recent call last):",
            '  File "/root/backend/modal_render.py", line 350, in render_r2',
            "botocore.errorfactory.NoSuchKey: An error occurred (NoSuchKey) "
            "when calling the GetObject operation: The specified key does "
            "not exist.",
            "ValueError: <message withheld>",
            "backend.captions_v2.CaptionFontError: <message withheld>",
            "KeyError: <message withheld>",
            "FileNotFoundError: <message withheld>",
            "[Parsed_drawtext_0 @ 0x<id>] Could not find text '<text>'",
            "[modal] render_r2 failed for job <id>: <modal-id> of <user>",
            # an exception's message inside a tagged line (lines of the
            # analysis from before it logged codes only)
            "[analyze] job <id> attempt 1:1 failed: ValueError: <message "
            "withheld>",
            "[smartcam] reframe failed: RuntimeError: <message withheld>"):
        assert line in lines, line
    # no start / finish lines, no line of a content tag, no dump
    for text in ("starting", "finished", " done:", "[voice-triggers]",
                 "[phonetic]", "[mumble]", "[filler]", "[cmd-fix]",
                 "Metadata", "Input #0", "Transcribing", "pair:"):
        assert text not in out, text
    assert all(len(line) <= 300 for line in lines)


def test_the_diagnose_shows_modals_own_failures_masked():
    out = _diagnose("system_lines", (
        "Container started for fc-01JABCDEFGHJKMNPQRSTVWXYZ0\n"
        "Runner terminated: out of memory (OOM), container "
        "ta-01JABCDEFGHJKMNPQRSTVWXYZ1 killed\n"
        "Function call timed out after 3600s (job 0123456789ab)\n"
        "Zoom call notes: room 4\n"))
    assert out.splitlines() == [
        "Runner terminated: out of memory (OOM), container <modal-id> killed",
        "Function call timed out after 3600s (job <id>)"]
