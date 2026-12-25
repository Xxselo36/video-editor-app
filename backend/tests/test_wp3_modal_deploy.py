"""The Modal deploy can't take render_burn_concat down with it: the
workflow deploys render_r2 only when the Modal secret "cleocuts-r2"
exists, and the probe (ops-watch, diagnose) checks the render function
the API actually uses (CLEO_MODAL_RENDER_FN)."""
from __future__ import annotations

import importlib.util
import re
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
    """A render_r2 deployed before fetch_render_source answers the probe
    with botocore's 404 (and any R2 error but a 404 still is botocore's);
    a runner without botocore gets Modal's deserialization error. That
    must not read as "Modal probe failed" (crashing container), and never
    as healthy."""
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


def test_probe_annotations_mask_ids(monkeypatch):
    """The probe's ::error:: line is public: Modal's text, with its ids,
    job ids, user ids and e-mail addresses masked (as the diagnose masks
    the log), never a token."""
    probe = _probe_module()
    monkeypatch.setenv("MODAL_TOKEN_SECRET", "as-secret-token-value")

    class ExecutionError(Exception):
        pass
    exc = ExecutionError(
        "Function call fc-01JABCDEFGHJKMNPQRSTVWXYZ0 of app "
        "ap-01JABCDEFGHJKMNPQRSTVW for job 0123456789ab (user_2abcDEF345"
        "ghiJKL678, max@example.com) failed: as-secret-token-value")
    healthy, title, fix = probe.classify(exc, 5)
    assert healthy is False and title == "Modal probe failed"
    for text in ("fc-01J", "ap-01J", "0123456789ab", "user_2abc",
                 "max@example.com", "as-secret"):
        assert text not in fix, text
    assert ("Function call <modal-id> of app <modal-id> for job <id> "
            "(<user>, <email>) failed: ***") in fix


def test_probe_workflows_install_botocore():
    """… with the client, both in the server's version (test_packages.py)."""
    for wf in ("ops-watch.yml", "modal-deploy.yml"):
        text = (REPO / ".github" / "workflows" / wf).read_text()
        assert "-c backend/requirements.lock modal botocore\n" in text, wf


PUBLIC_LOG = REPO / ".github" / "scripts" / "public_log.py"


def _diagnose(kind: str, log: str) -> str:
    """The diagnose step's filter (.github/scripts/public_log.py) run on
    `log` the way the workflow runs it: `app` for the app's log, `system`
    for Modal's runtime lines."""
    import subprocess
    wf = (REPO / ".github" / "workflows" / "modal-deploy.yml").read_text()
    assert 'python .github/scripts/public_log.py "$kind"' in wf
    return subprocess.run([sys.executable, str(PUBLIC_LOG), kind],
                          input=log.encode(), capture_output=True,
                          check=True).stdout.decode()


def test_the_diagnose_reads_the_last_day_through_the_filter():
    """`modal app logs` without --since returns Modal's last 100 entries
    only; both logs go through the filter; a failing CLI shows its exit
    status, never its message."""
    wf = (REPO / ".github" / "workflows" / "modal-deploy.yml").read_text()
    diag = wf[wf.index("- name: Diagnose"):wf.index("- name: Deploy")]
    assert "modal app logs cleocuts-render --since 24h" in diag
    assert "-n 5000" in diag
    assert "app_logs app " in diag and "app_logs system " in diag
    assert "--source system" in diag
    assert "exited $rc" in diag and "::warning" in diag
    # no raw log line reaches the output but through the filter
    assert "| public_lines" not in diag and "grep" not in diag
    # `app logs` takes --since, -n and --source from modal 1.4 on
    held = (REPO / "backend" / "requirements.lock").read_text()
    major, minor = re.search(r"^modal==(\d+)\.(\d+)", held, re.M).groups()
    assert int(major) == 1 and int(minor) >= 4
    assert "-c backend/requirements.lock modal" in diag


# What `modal app logs` held before the analysis stopped logging content
# (and what a library or an old line could still print): a transcript
# with "zoom", "stopp" and "error" in it, the voice-trigger pairs, the
# cleanup passes' words, ffmpeg's dump of an upload (title, position),
# exceptions that carry a transcript, an e-mail, caption characters —
# next to the lines that say what failed. Tagged lines print up to their
# failure term only: free text after it ("failed: {e}", "(Class: msg)",
# a raw stderr tail), quotes broken by an apostrophe and botocore's
# phrase after content are withheld too.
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
[normalize] on_normalized callback failed: could not store Zoom meeting with Anna Schmidt about the divorce
[hooks] detection failed (soft): could not parse answer: Anna explains the divorce at 12s
[groq] chunk extract failed: ssionen Zoom mit Anna Schmidt
[multi-clip] worker crashed: no glyph for Scheidungsanwalt Anna
[analyze] channel progress write failed (ValueError: Transcribing speech: zoom meeting mit Anna) — going on without it
[captions] render failed: no glyph for 'Scheidungsanwalt'
[render] failed: can't burn the caption 'Zoom mit Anna' for job 0123456789abcdef
[llm] cleanup failed: Anna said "the divorce is final" in the zoom call
[llm] ANTHROPIC KEY REJECTED in cleanup: AuthenticationError (401) — set a valid key
RuntimeError: caption for zoom meeting with Anna failed: An error occurred (AccessDenied) when calling the PutObject operation: Access Denied
[normalize] retrying without proxy: normalize+proxy failed (exit 234) ffmpeg: [vist#0:0/none] Decoding requested, but no decoder found for: none | Error opening output file /tmp/cleo_analyze_x/ws/normalized.mp4.
[groq] transcription attempt 2/3 failed: APIStatusError (96 chars) status=503
[proxy] previews use the full file: encode failed (exit 1) ffmpeg: [AVFilterGraph] Error parsing a filter description around: :text=Zoom mit Anna
[llm] cleanup call failed: OverloadedError (79 chars) status=529 kind=unavailable
[groq] chunk extract exception: TimeoutExpired (61 chars)
[SmartCam/plugin] ffmpeg re-encode failed (exit 234) ffmpeg: [fc#0] Stream specifier ':a' in filtergraph description [0:v]setpts=PTS-STARTPTS[v] matches no streams. | Error binding filtergraph inputs/outputs: Invalid argument
[SmartCam/plugin] CFR pre-convert failed (exit 234) ffmpeg: [out#0/mp4] Nothing was written into output file, because at least one of its streams received no packets. | Conversion failed!
[multi-clip] MoviePy import failed: ModuleNotFoundError (25 chars) module=moviepy
Error opening input file /tmp/cleo_analyze_abc/user_2abcDEF345ghiJKL678/source.mov.
[Parsed_drawtext_0 @ 0x55d00e82a501] Stray % near 'Scheidung'
  File "/tmp/x/Zoom mit Anna.py", line 3, in <module>
"""
CONTENT = ("hallo", "zusammen", "zoom", "stopp", "meeting", "anwalt",
           "weiter", "geheimes", "max@example.com", "+52.5163", "013.3777",
           "epic", "Amara", "Untertitel", "Kleo", "äh", "你", "memory",
           "Rate limit reached", "Anna", "Schmidt", "divorce", "Scheidung",
           "glyph", "ssionen", "Transcribing", "/tmp/cleo")
IDS = ("0123456789ab", "abcdef012345", "5642c23ce640", "user_2abc",
       "00112233445566778899", "fc-01JABCDEF")


def test_the_diagnose_log_publishes_no_content_and_keeps_the_cause():
    """The diagnose step's log is public (launch audit #11; the privacy
    policy: logs hold no content). Deny by default: only the failure
    lines of operational tags (whole words: "zoom" is no "oom", the
    voice command "stopp" no failure) up to their failure term, then
    classes, codes, numbers and ffmpeg's own words; tracebacks;
    exception classes; ffmpeg's own error lines — the cause the old grep
    dropped — every one masked (ids: with accounts off a job id opens a
    project)."""
    out = _diagnose("app", DIAGNOSE_LOG)
    for text in CONTENT + IDS:
        assert text.lower() not in out.lower(), text
    lines = out.splitlines()
    assert lines[0] == (
        "[analyze] job <id> attempt 138:3 failed after 41s: RuntimeError "
        "(812 chars) code=unreadable_video ffmpeg: [vist#0:0/none] Decoding "
        "requested, but no decoder found for: none | Error opening output "
        "file normalized.mp4. | Error opening output files: Invalid argument")
    for line in (
            "[vost#0:0/libx264 @ 0x<id>] Invalid framerate value: None",
            "Error opening output file normalized.mp4.",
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
            "Error: <message withheld>",
            "[Parsed_drawtext_0 @ 0x<id>] Could not find text '<text>'",
            # botocore's phrase after content: the message is withheld
            "RuntimeError: <message withheld>",
            # an exception's message inside a tagged line (lines of the
            # analysis from before it logged codes only)
            "[analyze] job <id> attempt 1:1 failed: ValueError: <message "
            "withheld>",
            "[analyze] job <id> attempt 77:1 failed: OSError: <message "
            "withheld>",
            "[smartcam] reframe failed: RuntimeError: <message withheld>",
            "[analyze] channel progress write failed (ValueError: <message "
            "withheld>)",
            # free text after the failure term
            "[modal] render_r2 failed: <withheld>",
            "[normalize] on_normalized callback failed: <withheld>",
            "[hooks] detection failed (soft): <withheld>",
            "[groq] chunk extract failed: <withheld>",
            "[groq] transcription attempt 1/3 failed: <withheld>",
            "[multi-clip] worker crashed: <withheld>",
            "[captions] render failed: <withheld>",
            "[render] failed: <withheld>",
            "[llm] cleanup failed: <withheld>",
            "[llm] ANTHROPIC KEY REJECTED: <withheld>",
            # what the code logs now: classes, codes, ffmpeg's own words
            "[normalize] retrying without proxy: normalize+proxy failed "
            "(exit 234) ffmpeg: [vist#0:0/none] Decoding requested, but no "
            "decoder found for: none | Error opening output file "
            "normalized.mp4.",
            "[groq] transcription attempt 2/3 failed: APIStatusError (96 "
            "chars) status=503",
            "[proxy] previews use the full file: encode failed (exit 1) "
            "ffmpeg: [AVFilterGraph] Error parsing a filter description "
            "around: <withheld>",
            "[llm] cleanup call failed: OverloadedError (79 chars) "
            "status=529 kind=unavailable",
            "[groq] chunk extract exception: TimeoutExpired (61 chars)",
            "[SmartCam/plugin] ffmpeg re-encode failed (exit 234) ffmpeg: "
            "[fc#0] Stream specifier ':a' in filtergraph description "
            "[0:v]setpts=PTS-STARTPTS[v] matches no streams. | Error binding "
            "filtergraph inputs/outputs: Invalid argument",
            "[SmartCam/plugin] CFR pre-convert failed (exit 234) ffmpeg: "
            "[out#0/mp4] Nothing was written into output file, because at "
            "least one of its streams received no packets. | Conversion "
            "failed!",
            "[multi-clip] MoviePy import failed: ModuleNotFoundError (25 "
            "chars) module=moviepy",
            # ffmpeg: paths cut to file names (ours are fixed: source.*,
            # normalized.mp4, mezz.mp4, …), quoted filter text withheld
            "Error opening input file source.mov.",
            "[Parsed_drawtext_0 @ 0x<id>] Stray % near <withheld>",
            '  File "<text>", line 3, in <module>'):
        assert line in lines, line
    # no start / finish lines, no line of a content tag, no dump
    for text in ("starting", "finished", " done:", "[voice-triggers]",
                 "[phonetic]", "[mumble]", "[filler]", "[cmd-fix]",
                 "Metadata", "Input #0", "Transcribing", "pair:",
                 "raise self._exception"):
        assert text not in out, text
    assert all(len(line) <= 300 for line in lines)


def test_the_diagnose_shows_modals_own_failures_without_messages():
    out = _diagnose("system", (
        "Container started for fc-01JABCDEFGHJKMNPQRSTVWXYZ0\n"
        "Runner terminated: out of memory (OOM), container "
        "ta-01JABCDEFGHJKMNPQRSTVWXYZ1 killed\n"
        "Function call timed out after 3600s (job 0123456789ab)\n"
        "Function call failed with exception: RuntimeError: caption for "
        "zoom meeting with Anna Schmidt about the divorce\n"
        "Input in-01JABCDEFGHJKMNPQ failed: ValueError(Zoom mit Anna)\n"
        "RuntimeError: caption for zoom meeting with Anna\n"
        "Zoom call notes: room 4\n"))
    assert out.splitlines() == [
        "Runner terminated: out of memory: <withheld>",
        "Function call timed out after 3600s: <withheld>",
        "Function call failed: <withheld>",
        "Input <modal-id> failed: ValueError(<message withheld>)",
        "RuntimeError: <message withheld>"]


def test_a_traceback_shows_its_exception_whatever_the_class_is_called():
    """The line after a traceback's frames is its exception: its class
    prints whatever the name ends in (a caption layer's TimeoutExpired, a
    bare StopIteration), its message never; the next line is an ordinary
    line again."""
    out = _diagnose("app", (
        "Traceback (most recent call last):\n"
        '  File "/root/modal_render.py", line 354, in render_r2\n'
        "    files = render_to_dir(\n"
        '  File "/app/backend/captions_v2.py", line 864, in layer_plan\n'
        "subprocess.TimeoutExpired: Command '['node', 'layer.js', "
        "'Zoom mit Anna']' timed out after 120 seconds\n"
        "Hallo Anna, das bleibt privat\n"
        "Traceback (most recent call last):\n"
        '  File "/app/backend/pipeline.py", line 10, in nxt\n'
        "StopIteration\n"
        "Anna\n"))
    assert out.splitlines() == [
        "Traceback (most recent call last):",
        '  File "/root/modal_render.py", line 354, in render_r2',
        '  File "/app/backend/captions_v2.py", line 864, in layer_plan',
        "subprocess.TimeoutExpired: <message withheld>",
        "Traceback (most recent call last):",
        '  File "/app/backend/pipeline.py", line 10, in nxt',
        "StopIteration"]


def test_the_filter_masks_what_it_prints():
    """Ids, e-mail addresses, positions and quoted text with spaces —
    not the apostrophe of a word ("can't") — in every printed line."""
    spec = importlib.util.spec_from_file_location("public_log_t", PUBLIC_LOG)
    pl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pl)
    assert pl.mask("job 0123456789abcdef of user_2abcDEF345ghiJKL678 "
                   "(max@example.com) at +52.5163+013.3777/ in "
                   "fc-01JABCDEFGHJKMNPQRSTVWXYZ0") == (
        "job <id> of <user> (<email>) at <location> in <modal-id>")
    # Of an address nothing stays, whatever it is made of.
    for address in ("sean.o'brien@example.com", "sean.o\u2019brien@example.com",
                    "jürgen@example.com",
                    "lena@bücher.example"):
        assert pl.mask(f"mail to {address} failed") == (
            "mail to <email> failed")
        assert _probe_module()._redact(f"mail to {address} failed") == (
            "mail to <email> failed")
    assert pl.mask("can't open 'Zoom mit Anna' or \"two words\"") == (
        "can't open '<text>' or \"<text>\"")
    assert pl.mask("Stream map '' and option 'map'") == (
        "Stream map '' and option 'map'")
    assert len(pl.mask("x" * 1000)) == 300
    assert pl.public_line("\x1b[31m[render] failed: hallo\x1b[0m") == (
        "[render] failed: <withheld>")
    assert pl.main(["public_log.py"]) == 2
