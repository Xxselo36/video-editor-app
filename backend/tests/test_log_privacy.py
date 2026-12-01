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
