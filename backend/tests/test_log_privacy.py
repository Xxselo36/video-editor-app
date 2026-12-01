"""Server logs hold no content (the privacy policy): what a failure's
log line may say of it, and what an ffmpeg failure's message carries.

- src/ffmpeg_utils.ffmpeg_cause: ffmpeg's own error lines, never its
  dump of the input (the upload's title, comment, GPS position).
- errors.failure_summary / failure_frames: the class, the chain, the
  message's length and ffmpeg's cause; the frames — never the message.
- The normalize's failure message (job.error, the task's last_error):
  ffmpeg at -v error, so no dump of the upload either.
(The analysis' transcript: test_command_edges.py; the worker's lines:
test_wp4_queue.py; the public diagnose filter: test_wp3_modal_deploy.py.)
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from backend import errors, pipeline
from src.ffmpeg_utils import ffmpeg_cause

FF = pipeline.get_ffmpeg_path()
TITLE = "Mein geheimes Treffen"
WHERE = "+52.5163+013.3777/"


def _tagged_clip(path: Path) -> Path:
    """An MP4 that carries what a phone writes into one: a title, a
    comment and the GPS position."""
    subprocess.run([FF, "-v", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc2=s=160x120:r=30:d=1",
                    "-f", "lavfi", "-i", "sine=f=440:r=48000:d=1",
                    "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac",
                    "-metadata", f"title={TITLE}",
                    "-metadata", "comment=ruf mich an",
                    "-metadata", f"location={WHERE}", "-shortest",
                    str(path)], check=True)
    return path


def test_ffmpeg_cause_keeps_ffmpeg_errors_never_the_dump(tmp_path):
    src = _tagged_clip(tmp_path / "in.mp4")
    # default loglevel: banner, the input dump (with the metadata), then
    # the failure
    r = subprocess.run([FF, "-y", "-i", str(src), "-vf", "nosuchfilter",
                        str(tmp_path / "out.mp4")],
                       capture_output=True, text=True)
    assert r.returncode != 0
    assert TITLE in r.stderr and WHERE in r.stderr     # what ffmpeg wrote
    cause = ffmpeg_cause(r.stderr)
    assert "nosuchfilter" in cause
    for secret in (TITLE, WHERE, "ruf mich", str(tmp_path), "version"):
        assert secret not in cause, secret
    assert " @ 0x" not in cause
    assert ffmpeg_cause("") == ffmpeg_cause(None) == "-"


def test_ffmpeg_cause_cuts_paths_and_lines():
    stderr = ("[vist#0:0/none @ 0x55d0aa] Decoding requested, but no decoder"
              " found for: none\n"
              "Error opening output file /tmp/cleo_analyze_x1/ws/normalized"
              ".mp4.\nError opening output files: Invalid argument\n")
    assert ffmpeg_cause(stderr) == (
        "[vist#0:0/none] Decoding requested, but no decoder found for: none"
        " | Error opening output file normalized.mp4. | Error opening output"
        " files: Invalid argument")
    assert ffmpeg_cause(stderr, lines=1) == ("Error opening output files: "
                                             "Invalid argument")
    assert len(ffmpeg_cause("x" * 500)) == 200


# (built here, not in the raising lines: the frames show those lines'
# source, as Python's own traceback does — code, never a value)
SPOKEN = " ".join(["hallo", "zusammen"])
TAIL = (f"ffmpeg normalize failed:\n  title : {TITLE}\n"
        "[mp4 @ 0x55d0aa12] Could not write header")


def _raise_chain():
    try:
        raise KeyError(SPOKEN)
    except KeyError as e:
        raise RuntimeError(TAIL) from e


def test_failure_summary_and_frames_never_carry_the_message():
    with pytest.raises(RuntimeError) as info:
        _raise_chain()
    exc = info.value
    summary = errors.failure_summary(exc)
    assert summary.startswith("RuntimeError <- KeyError (")
    assert summary.endswith(" | [mp4] Could not write header")
    frames = errors.failure_frames(exc)
    assert "_raise_chain" in frames and frames.count("Traceback") == 2
    assert "direct cause" in frames and "\nKeyError\n" in frames
    for text in (summary, frames):
        assert TITLE not in text and "hallo" not in text, text


def test_a_failed_normalize_carries_no_dump_of_the_upload(tmp_path,
                                                          monkeypatch):
    """The message a failed normalize raises (job.error, last_error, the
    Modal log's traceback) holds ffmpeg's errors only — -v error: no
    title, no position of the upload."""
    src = _tagged_clip(tmp_path / "in.mp4")
    monkeypatch.setattr(pipeline, "to_bt709_tv", lambda *a, **k: "nosuchfilter")
    with pytest.raises(RuntimeError) as info:
        pipeline._normalize_orientation(str(src), str(tmp_path / "n.mp4"),
                                        proxy_path=str(tmp_path / "p.mp4"))
    msg = str(info.value)
    assert msg.startswith("ffmpeg orientation-normalize failed")
    assert "nosuchfilter" in msg
    assert TITLE not in msg and WHERE not in msg


def _tags(path: Path) -> dict:
    import json
    r = subprocess.run([pipeline.get_ffprobe_path(), "-v", "error",
                        "-show_entries", "format_tags:stream_tags", "-of",
                        "json", str(path)], capture_output=True, text=True,
                       check=True)
    d = json.loads(r.stdout)
    tags = dict(d.get("format", {}).get("tags") or {})
    for st in d.get("streams") or []:
        tags.update(st.get("tags") or {})
    return tags


@pytest.mark.parametrize("proxy", [True, False], ids=["proxy", "plain"])
def test_the_mezz_and_its_proxies_carry_none_of_the_uploads_tags(tmp_path,
                                                                 proxy):
    """The upload's title, comment and position stay behind: every later
    reader of the mezz (MoviePy's errors quote ffmpeg's dump of it into
    job.error and Sentry) and every proxy sees none of them."""
    src = _tagged_clip(tmp_path / "in.mp4")
    mezz, prox = tmp_path / "n.mp4", tmp_path / "p.mp4"
    made = pipeline._normalize_orientation(
        str(src), str(mezz), proxy_path=str(prox) if proxy else None)
    assert made is proxy
    outs = [mezz] + ([prox] if proxy else [])
    assert pipeline._make_proxy(str(mezz), str(tmp_path / "own.mp4"))
    outs.append(tmp_path / "own.mp4")
    for out in outs:
        text = " ".join(f"{k}={v}" for k, v in _tags(out).items())
        for secret in (TITLE, WHERE, "ruf mich", "title=", "comment=",
                       "location="):
            assert secret not in text, (out.name, secret)


class _RowError(Exception):
    """What psycopg raises for a write Postgres refused: the row in the
    message, the code in `sqlstate`."""
    sqlstate = "23502"


def test_a_database_errors_line_names_its_sqlstate_never_the_row():
    exc = _RowError('null value in column "n" violates not-null constraint'
                    '\nDETAIL:  Failing row contains (job1, {"message": '
                    f'"Transcribing speech: {SPOKEN}"}}, null).')
    summary = errors.failure_summary(exc, code="x")
    assert summary.startswith("_RowError (")
    assert summary.endswith(" sqlstate=23502 code=x")
    assert SPOKEN not in summary and "Failing row" not in summary


def test_a_failed_progress_write_logs_no_progress_text(monkeypatch, capsys):
    """The progress text is words of the transcript (src/audio.py's
    "Transcribing speech: …"): a refused write's line holds none of it."""
    from backend import jobs, worker

    def refuse(job_id, statuses, **fields):
        raise _RowError(f"Failing row contains ({fields.get('message')})")
    monkeypatch.setattr(jobs.store, "patch_status", refuse)
    worker.ProgressWriter("job1", interval=0)(
        f"Transcribing speech: {SPOKEN}", 40.0)
    out = capsys.readouterr().out
    assert "progress write failed: _RowError (" in out
    assert "sqlstate=23502" in out and "hallo" not in out


def test_the_caption_burn_logs_no_caption_words():
    """The server's v1 caption burn (plugins/premiere, run by the render
    on Modal): its error lines name classes, never a message (it can
    quote a caption's words or MoviePy's dump of the file), and its
    traceback is frames only."""
    import re
    from conftest import REPO
    src = (REPO / "plugins" / "premiere" / "video_editor_premiere.py"
           ).read_text()
    lines = [ln for ln in src.splitlines()
             if re.search(r'print\(f"\[(caption|caption render|multi-clip|'
                          r'SmartCam/plugin)\][^"]*\{_?e\}', ln)]
    assert lines == []
    burn = src[src.index("def _render_segment_with_standalone_captions"):]
    burn = burn[:burn.index("\ndef ", 1)]
    assert "print_exc" not in burn and "format_exc" not in burn
