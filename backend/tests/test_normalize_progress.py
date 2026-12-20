"""The normalize reports its progress: ffmpeg runs with -progress, and the
time its output reached goes to the progress callback — at most every
_PROGRESS_EVERY_S and only when that time moved on — so the percent moves
during a long normalize and, on Modal, the stuck rule (executor_modal.
stuck_limit: nothing reported for half the deadline) no longer gives a
long but healthy normalize up (the Modal side: test_wp4_modal_ingest.py).
An encode that hangs still reports nothing.

Fake "ffmpeg"s print progress blocks the way ffmpeg 9 does; the real one
(slowed to real time with -re) shows the parsing holds for its output.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from backend import pipeline
from test_analysis_doc import _clip, fake_transcription  # noqa: F401 (fixture)

FF = pipeline.get_ffmpeg_path()

# What a fake "ffmpeg" (_script) can call: block(t) prints one progress
# block as ffmpeg 9 does (None: N/A, before the first frame).
_BLOCKS = '''
def say(*lines):
    sys.stdout.write("".join(line + "\\n" for line in lines))
    sys.stdout.flush()


def block(t):
    us = "N/A" if t is None else str(round(t * 1e6))
    hms = "N/A" if t is None else f"00:00:{t:09.6f}"
    say("frame=12", "fps=0.00", "stream_0_0_q=24.0", "bitrate=N/A",
        "total_size=48", f"out_time_us={us}", f"out_time_ms={us}",
        f"out_time={hms}", "dup_frames=0", "drop_frames=0", "speed=1x",
        "progress=continue")

'''


def _script(tmp: Path, name: str, body: str) -> str:
    """An executable `name` in `tmp` running the Python `body` (with
    `args`, its arguments, and _BLOCKS' helpers) in its own process."""
    py = tmp / f"{name}.py"
    py.write_text("import os, sys, time\nargs = sys.argv[1:]\n" + _BLOCKS
                  + body)
    exe = tmp / name
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{py}" "$@"\n')
    exe.chmod(0o755)
    return str(exe)


# The normalize's mezz encode (_normalize_orientation; no other encode of
# the analysis has these settings).
NORMALIZE = " -preset fast -crf 18 "


def _realtime_ffmpeg(tmp: Path) -> str:
    """The real ffmpeg, its normalize runs (NORMALIZE) reading their
    input at real time (-re): a 4 s clip takes 4 s, with or without
    progress reports.

    Write it once per test, before anything runs it, and hand out the
    path: rewriting the script on every get_ffmpeg_path() call while
    another thread starts it fails with "Text file busy" (ETXTBSY)."""
    exe = tmp / "ffmpeg-rt"
    exe.write_text("#!/bin/sh\ncase \" $* \" in\n"
                   f"  *'{NORMALIZE}'*) exec '{FF}' -re \"$@\" ;;\nesac\n"
                   f"exec '{FF}' \"$@\"\n")
    exe.chmod(0o755)
    return str(exe)


def _reporting(tmp_path, body, every=0.05, on_time=None):
    exe = _script(tmp_path, "ffmpeg", body)
    seen: list[float] = []
    res = pipeline._run_reporting([exe, "-i", "in.mp4", "out.mp4"],
                                  on_time or seen.append, every_s=every)
    return res, seen


# ── the report's lines ───────────────────────────────────────────────


@pytest.mark.parametrize("line,seconds", [
    ("out_time_us=1500000", 1.5),
    ("out_time_ms=2500000\n", 2.5),        # microseconds too (a misnomer)
    ("out_time=00:01:02.500000", 62.5),
    ("out_time=01:00:00.000000", 3600.0),
    ("out_time_us=0", 0.0),
    ("out_time_us=N/A", None),             # before the first frame
    ("out_time=N/A", None),
    ("out_time_us=-23220", None),          # timestamps before the start
    ("out_time=-00:00:00.023220", None),
    ("frame=12", None),
    ("progress=continue", None),
    ("speed=1.47x", None),
    ("", None),
    ("garbage", None),
])
def test_progress_seconds_reads_ffmpegs_report(line, seconds):
    assert pipeline._progress_seconds(line) == seconds


# ── the run ──────────────────────────────────────────────────────────


def test_reports_the_output_time_as_it_moves_on(tmp_path):
    res, seen = _reporting(tmp_path, (
        "for t in [None, None, 0.0, 0.5, 1.0, 1.0, 1.0, 1.5, 2.0]:\n"
        "    block(t)\n"
        "    time.sleep(0.12)\n"
        "time.sleep(0.3)\n"))
    assert res.returncode == 0 and res.stdout == "" and res.stderr == ""
    # -progress pipe:1 right after the binary (a global option)
    assert res.args[1:3] == ["-progress", "pipe:1"]
    assert res.args[3:] == ["-i", "in.mp4", "out.mp4"]
    assert len(seen) >= 3
    assert seen == sorted(set(seen))              # strictly rising
    assert set(seen) <= {0.0, 0.5, 1.0, 1.5, 2.0}
    assert seen[-1] == 2.0


def test_an_encode_that_hangs_reports_nothing_more(tmp_path):
    """ffmpeg goes on printing blocks while its output stands still (a
    hung decoder): nothing is reported after the time stopped moving —
    the stuck rule still sees a hang."""
    _res, seen = _reporting(tmp_path, (
        "for _ in range(30):\n"
        "    block(0.5)\n"
        "    time.sleep(0.03)\n"))
    assert seen == [0.5]


def test_reports_at_most_every_interval(tmp_path):
    stamps: list[float] = []
    seen: list[float] = []

    def on_time(t):
        stamps.append(time.monotonic())
        seen.append(t)
    _reporting(tmp_path, (
        "for i in range(60):\n"
        "    block(i * 0.1)\n"
        "    time.sleep(0.02)\n"
        "time.sleep(0.3)\n"), every=0.25, on_time=on_time)
    # ~1.5 s at one report per 0.25 s, not one per block (60)
    assert 3 <= len(seen) <= 8, seen
    assert seen == sorted(set(seen))
    gaps = [b - a for a, b in zip(stamps, stamps[1:])]
    assert min(gaps) >= 0.2, gaps


def test_what_the_callback_raises_stops_ffmpeg(tmp_path, monkeypatch):
    """The disk guard's stop (or a cancel) raised by the callback: ffmpeg
    is killed, then it passes on — no encode left running."""
    pidfile = tmp_path / "pid"
    monkeypatch.setenv("FAKE_PIDFILE", str(pidfile))
    calls: list[float] = []

    def on_time(t):
        calls.append(t)
        if len(calls) == 2:
            raise InterruptedError("Cancelled")
    t0 = time.monotonic()
    with pytest.raises(InterruptedError):
        _reporting(tmp_path, (
            "open(os.environ['FAKE_PIDFILE'], 'w').write(str(os.getpid()))\n"
            "for i in range(1, 400):           # 8 s, unless stopped\n"
            "    block(i * 0.1)\n"
            "    time.sleep(0.02)\n"), every=0.1, on_time=on_time)
    assert time.monotonic() - t0 < 5          # stopped, not run out
    pid = int(pidfile.read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)                       # killed and reaped
    assert not [t for t in threading.enumerate()
                if t.name in ("ffmpeg-progress", "ffmpeg-stderr")]


def test_its_exit_code_and_errors_come_back(tmp_path):
    res, _seen = _reporting(tmp_path, (
        "block(0.2)\n"
        "sys.stderr.write('[out#0/mp4] Error opening output file x.mp4.\\n')\n"
        "sys.exit(3)\n"))
    assert res.returncode == 3
    assert "Error opening output file x.mp4." in res.stderr


def test_a_chatty_stderr_never_blocks_the_encode(tmp_path):
    """stderr is drained while ffmpeg runs (not only after it): 4 MB of
    it — far more than a pipe holds — and the run still ends."""
    done: list = []

    def go():
        done.append(_reporting(tmp_path, (
            "sys.stderr.write('x' * 4_000_000)\n"
            "sys.stderr.flush()\n"
            "block(1.0)\n"
            "time.sleep(0.2)\n")))
    th = threading.Thread(target=go, daemon=True)
    th.start()
    th.join(30)
    assert not th.is_alive()
    res, seen = done[0]
    assert res.returncode == 0 and len(res.stderr) == 4_000_000
    assert seen == [1.0]


# ── the normalize ────────────────────────────────────────────────────


def _frames(path: Path) -> list[str]:
    """Every decoded frame's checksum and time (video and audio)."""
    r = subprocess.run([FF, "-v", "error", "-i", str(path), "-map", "0",
                        "-f", "framemd5", "-"], capture_output=True,
                       text=True, check=True)
    return [ln for ln in r.stdout.splitlines() if not ln.startswith("#")]


def test_the_normalize_reports_its_share_and_writes_the_same_files(
        tmp_path, monkeypatch):
    src = _clip(tmp_path / "in.mp4", 4.0)
    plain = tmp_path / "plain"
    plain.mkdir()
    assert pipeline._normalize_orientation(
        str(src), str(plain / "n.mp4"), proxy_path=str(plain / "p.mp4"))
    rt = _realtime_ffmpeg(tmp_path)  # written once (see there)
    monkeypatch.setattr(pipeline, "get_ffmpeg_path", lambda: rt)
    shares: list[float | None] = []
    assert pipeline._normalize_orientation(
        str(src), str(tmp_path / "n.mp4"), proxy_path=str(tmp_path / "p.mp4"),
        progress=shares.append) is True
    assert len(shares) >= 2, shares
    assert shares == sorted(set(shares))          # strictly rising
    assert 0 < shares[0] and shares[-1] <= 1 and shares[-1] >= 0.5
    # the same mezz and proxy, frame for frame
    for name in ("n.mp4", "p.mp4"):
        assert _frames(tmp_path / name) == _frames(plain / name), name
    assert not list(tmp_path.glob("*.tmp.mp4"))


def test_an_unknown_length_still_reports(tmp_path, monkeypatch):
    """No duration in the header: the share is None, the reports (the
    stuck rule's sign of life) come all the same."""
    src = _clip(tmp_path / "in.mp4", 3.0)
    rt = _realtime_ffmpeg(tmp_path)  # written once (see there)
    monkeypatch.setattr(pipeline, "get_ffmpeg_path", lambda: rt)
    monkeypatch.setattr(pipeline, "_media_duration", lambda p: 0.0)
    shares: list[float | None] = []
    pipeline._normalize_orientation(str(src), str(tmp_path / "n.mp4"),
                                    progress=shares.append)
    assert shares and set(shares) == {None}


def test_the_length_cap_is_the_whole(tmp_path, monkeypatch):
    """-t cuts the output at _max_seconds: the share counts to it."""
    src = _clip(tmp_path / "in.mp4", 4.0)
    assert pipeline._expected_seconds(str(src), None) == pytest.approx(4.0, abs=0.1)
    assert pipeline._expected_seconds(str(src), 2.0) == 2.0
    monkeypatch.setattr(pipeline, "_media_duration", lambda p: 0.0)
    assert pipeline._expected_seconds(str(src), 2.0) == 2.0
    assert pipeline._expected_seconds(str(src), None) is None

    def boom(p):
        raise subprocess.TimeoutExpired("ffprobe", 30)
    monkeypatch.setattr(pipeline, "_media_duration", boom)
    assert pipeline._expected_seconds(str(src), None) is None


def test_a_failed_normalize_says_why_with_progress_too(tmp_path, monkeypatch):
    """The failure's message is ffmpeg's errors, as without progress."""
    src = _clip(tmp_path / "in.mp4", 2.0)
    monkeypatch.setattr(pipeline, "to_bt709_tv",
                        lambda *a, **k: "nosuchfilter")
    with pytest.raises(RuntimeError) as info:
        pipeline._normalize_orientation(
            str(src), str(tmp_path / "n.mp4"),
            proxy_path=str(tmp_path / "p.mp4"), progress=lambda s: None)
    msg = str(info.value)
    assert msg.startswith("ffmpeg orientation-normalize failed")
    assert "nosuchfilter" in msg


def test_the_disk_guards_stop_ends_the_normalize_at_once(tmp_path,
                                                         monkeypatch):
    """The progress callback raises (worker.DiskGuard.progress once the
    disk is full or the job is gone): the normalize stops there — no
    second, plain pass after the combined one."""
    src = _clip(tmp_path / "in.mp4", 4.0)
    rt = _realtime_ffmpeg(tmp_path)  # written once (see there)
    monkeypatch.setattr(pipeline, "get_ffmpeg_path", lambda: rt)
    runs: list[list[str]] = []
    real = pipeline._run_reporting

    def counted(cmd, on_time, every_s=None):
        runs.append(cmd)
        return real(cmd, on_time, every_s)
    monkeypatch.setattr(pipeline, "_run_reporting", counted)

    def stop(share):
        raise InterruptedError("Cancelled")
    t0 = time.monotonic()
    with pytest.raises(InterruptedError):
        pipeline._normalize_orientation(
            str(src), str(tmp_path / "n.mp4"),
            proxy_path=str(tmp_path / "p.mp4"), progress=stop)
    assert time.monotonic() - t0 < 3.5        # not the whole 4 s clip
    assert len(runs) == 1
    assert not (tmp_path / "p.mp4").exists()


# ── analyze_only: the percent ────────────────────────────────────────


def _stages(calls):
    """(code, pct) of each progress report (code None: plain text)."""
    return [(getattr(m, "code", None), p) for m, p in calls]


def _analyze(tmp_path, settings, seconds=4.0):
    calls: list = []
    res = pipeline.analyze_only(str(_clip(tmp_path / "in.mp4", seconds)),
                                str(tmp_path / "job"), settings,
                                progress_cb=lambda m, p: calls.append((m, p)))
    return res, _stages(calls)


def test_analysis_percent_moves_while_it_normalizes(
        tmp_path, monkeypatch, fake_transcription):  # noqa: F811
    rt = _realtime_ffmpeg(tmp_path)  # written once (see there)
    monkeypatch.setattr(pipeline, "get_ffmpeg_path", lambda: rt)
    res, stages = _analyze(tmp_path, {"smartcam_enabled": False})
    assert Path(res["normalized_path"]).is_file()
    norm = [p for c, p in stages if c == "analyze.normalize"]
    assert norm[:2] == [1, 3]                 # checking audio, the start
    own = norm[2:]
    assert len(own) >= 2, stages
    assert own == sorted(own) and 3 < own[0] and own[-1] <= 9
    assert len(set(own)) >= 2                 # it moved
    # then the transcription, from 10: never lower than before
    after = stages[[c for c, _p in stages].index("analyze.transcribe"):]
    assert after[0] == ("analyze.transcribe", 10)
    assert stages[:len(stages) - len(after)][-1][0] == "analyze.normalize"


def test_with_smartcam_the_normalize_stops_at_six(
        tmp_path, monkeypatch, fake_transcription):  # noqa: F811
    """SmartCam's own passes report from 6: the normalize before them
    counts from 3 to 6 at most."""
    rt = _realtime_ffmpeg(tmp_path)  # written once (see there)
    monkeypatch.setattr(pipeline, "get_ffmpeg_path", lambda: rt)
    monkeypatch.setattr(pipeline, "_run_smartcam_preprocess",
                        lambda **kw: None)        # reframe gives nothing
    _res, stages = _analyze(tmp_path, {"smartcam_enabled": True})
    own = [p for c, p in stages if c == "analyze.normalize"][2:]
    assert len(own) >= 2, stages
    assert own == sorted(own) and 3 < own[0] and own[-1] <= 6
    assert ("analyze.smartcam", 6) in stages


def test_a_failed_combined_pass_never_lowers_the_percent(
        tmp_path, monkeypatch, fake_transcription):  # noqa: F811
    """normalize+proxy fails at 80 % (a proxy problem): the plain pass
    starts over from 0, the percent stays where it was until that pass
    is further."""
    fake = _script(tmp_path, "ffmpeg-flaky", (
        f"real = {FF!r}\n"
        "if 'split=2' in ' '.join(args):\n"
        "    for i in range(1, 17):\n"
        "        block(i * 0.2)                  # 3.2 s of 4: 80 %\n"
        "        time.sleep(0.1)\n"
        "    time.sleep(0.5)\n"
        "    sys.stderr.write('[vf#0:0] proxy filter broke\\n')\n"
        "    sys.exit(1)\n"
        f"if {NORMALIZE!r} in ' ' + ' '.join(args) + ' ':\n"
        "    os.execv(real, [real, '-re', *args])\n"
        "os.execv(real, [real, *args])\n"))
    monkeypatch.setattr(pipeline, "get_ffmpeg_path", lambda: fake)
    monkeypatch.setattr(pipeline, "_PROGRESS_EVERY_S", 0.25)
    res, stages = _analyze(tmp_path, {"smartcam_enabled": False})
    own = [p for c, p in stages if c == "analyze.normalize"][2:]
    assert own == sorted(own), own
    assert max(own) >= 3 + 6 * 0.7            # the combined pass got far
    assert max(own) <= 9
    # and the analysis went on as before: the plain mezz, its own proxy
    job = tmp_path / "job"
    assert Path(res["normalized_path"]) == job / "normalized.mp4"
    assert (job / pipeline.PROXY_NAME).is_file()
