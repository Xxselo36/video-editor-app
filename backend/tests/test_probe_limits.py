"""What looking at an upload may take of the machine, whatever the file
holds: on the API server ffprobe has a fixed share of the memory and of the
room for what it finds broken (backend/main.py _small), and the length of a
recording that names none is read packet by packet, without keeping them
(src/ffmpeg_utils.py last_packet_s)."""
from __future__ import annotations

import struct
import subprocess
import sys
import tracemalloc
from pathlib import Path

import pytest

import backend.main as M
from backend import modal_analyze, pipeline, worker
from src.ffmpeg_utils import last_packet_s

FF = pipeline.get_ffmpeg_path()


def _el(id_: str, body: bytes) -> bytes:
    """A Matroska element (its size always in 4 bytes)."""
    return (bytes.fromhex(id_) + (0x10000000 | len(body)).to_bytes(4, "big")
            + body)


def _recording(path: Path, track: bytes, blocks: list[bytes]) -> Path:
    """A recording as a stream, without a length: one track, a block every
    millisecond."""
    with open(path, "wb") as f:
        f.write(_el("1A45DFA3", _el("4282", b"matroska") + _el("4287", b"\4")
                    + _el("4285", b"\2"))
                + bytes.fromhex("18538067") + b"\x01" + b"\xff" * 7
                + _el("1549A966", _el("2AD7B1", (10**6).to_bytes(3, "big")))
                + _el("1654AE6B", _el("AE", _el("D7", b"\1")
                                      + _el("73C5", b"\1") + track)))
        for at in range(0, len(blocks), 30_000):
            f.write(_el("1F43B675", _el("E7", at.to_bytes(4, "big")) + b"".join(
                _el("A3", b"\x81" + struct.pack(">h", i) + b"\x80" + block)
                for i, block in enumerate(blocks[at:at + 30_000]))))
    return path


OPUS = (_el("83", b"\2") + _el("86", b"A_OPUS")
        + _el("E1", _el("B5", struct.pack(">d", 48000.0)) + _el("9F", b"\1")))
_SPS = bytes.fromhex("6742c00ad90b1b0110000003001000000303c0f1429960")
_PPS = bytes.fromhex("68cb83cb20")
H264 = (_el("83", b"\1") + _el("86", b"V_MPEG4/ISO/AVC")
        + _el("63A2", b"\1" + _SPS[1:4] + b"\xff\xe1"
              + struct.pack(">H", len(_SPS)) + _SPS + b"\1"
              + struct.pack(">H", len(_PPS)) + _PPS)
        + _el("E0", _el("B0", b"\xa0") + _el("BA", b"\x78")))


def _kept(look, path: Path) -> tuple[object, int]:
    """(what `look` says of the file, the most memory it took of this
    process, in bytes)."""
    tracemalloc.start()
    try:
        said = look(str(path))
        return said, tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


@pytest.mark.parametrize("measure", [
    M._probe_duration, worker.probe_duration,
    lambda path: modal_analyze.measure_s(Path(path))])
def test_a_length_from_the_packets_keeps_none_of_them(tmp_path, measure):
    clip = _recording(tmp_path / "long.mkv", OPUS, [b"\x80"] * 200_000)
    seconds, kept = _kept(measure, clip)
    assert seconds == pytest.approx(200.0, abs=0.1)
    assert kept < 3_000_000


@pytest.mark.parametrize("look", [
    M._probe_remote, M._probe_streams, M._probe_duration])
def test_a_broken_recording_is_not_listed_line_by_line(tmp_path, look):
    """ffprobe has something to say about every packet it can't read."""
    clip = _recording(tmp_path / "broken.mkv", H264, [
        struct.pack(">I", 0x01000000 + n) + b"\x65" for n in range(100_000)])
    assert _kept(look, clip)[1] < 5_000_000


def test_the_packets_time_is_bounded():
    say = "import time; print('1.5'); print('N/A', flush=True); time.sleep(30)"
    with pytest.raises(subprocess.TimeoutExpired):
        last_packet_s([sys.executable, "-c", say], 1.0)
    for code, seconds in (("print('0.5,'); print('N/A'); print(0.25)", 0.5),
                          ("print('nan'); print('inf')", 0.0), ("", 0.0),
                          ("print(2.0); raise SystemExit(1)", 0.0)):
        assert last_packet_s([sys.executable, "-c", code], 30) == seconds


def _peak_mb(cmd: list[str]) -> int:
    """The most memory `cmd` had, as a parent of its own measures it."""
    measure = ("import resource, subprocess, sys\n"
               "subprocess.run(sys.argv[1:], capture_output=True)\n"
               "print(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)")
    r = subprocess.run([sys.executable, "-c", measure, *cmd],
                       capture_output=True, text=True, check=True)
    return int(r.stdout) // 1024


def test_the_probe_keeps_to_its_memory(tmp_path, monkeypatch):
    """ffprobe decodes the first frames of every picture track for their
    header. On this server it does so within a fixed share of the memory,
    whichever probe asks - and an ordinary file, 8K too, never notices."""
    one = tmp_path / "one.mp4"
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i",
                    "color=navy:s=8192x4320:r=30", "-f", "lavfi", "-i",
                    "anullsrc=r=48000:cl=mono", "-frames:v", "8", "-t", "0.27",
                    "-c:v", "libx264", "-preset", "ultrafast", "-bf", "2",
                    "-pix_fmt", "yuv422p10le", "-c:a", "aac", str(one)],
                   check=True)
    many = tmp_path / "many.mp4"
    subprocess.run([FF, "-v", "error", "-y", "-i", str(one),
                    *["-map", "0:v"] * 20, "-map", "0:a", "-c", "copy",
                    str(many)], check=True)
    ran: list[list[str]] = []
    real = subprocess.run
    monkeypatch.setattr(M.subprocess, "run", lambda cmd, **kw: (
        ran.append(cmd), real(cmd, **kw))[1])
    assert M._probe_remote(str(one))[1:] == (True, True)
    for look in (M._probe_remote, M._probe_streams, M._probe_duration):
        look(str(many))
    monkeypatch.undo()
    assert len(ran) >= 4
    for cmd in ran[1:]:
        assert _peak_mb(cmd) < 700
