"""An edited project's preview, made from the one before it.

An edit changes little of a cut: one clip goes, an edge moves. So the new
preview's picture is copied out of the stored preview, packet by packet,
and only what that one doesn't have, or has no keyframe for, is encoded:
at most a second (one GOP) after each new join. The sound is made anew,
all of it: it is quick, and has a fade at every cut.

What comes out is what the full pass (pipeline._concat_preview) makes of
the same timeline: the same frames of the source at the same times. It is
planned in frames, not seconds: `_layout` says which source frames the
full pass takes and when it shows each, and the stored preview must hold
exactly the ones its own timeline says. On any doubt (another encoder's
headers, another time base, a count that is off) `recut` raises
`FullPass`, and the caller makes it whole.

A copy may end at any packet (the preview has no B-frames) but starts at
a keyframe; hence the short encodes.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
from bisect import bisect_left
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from typing import NamedTuple

from backend import pipeline
from src.ffmpeg_utils import get_ffmpeg_path, get_ffprobe_path

# More of the new cut than this to encode: the full pass is as quick.
MAX_ENCODED_SHARE = 0.5
# Pieces the picture is put together from at most (each opens its file
# once more).
MAX_PIECES = 300
# A shift of a clip's ends (seconds) that only frames exactly on them see.
_HAIR = 1e-4
# Frames from which on the times of all move, at most (_picture).
MAX_STEPS = 200
# How far a frame may be from where the full pass puts it, in ticks of the
# time base (1/15360 s for 30 fps). A copy is placed to the nearest one,
# and a copy of a copy can be one more off; beyond this the full pass
# makes the preview new.
MAX_TICKS_OFF = 2


class FullPass(Exception):
    """This preview has to be made whole; why, in a word for the log."""


class _Video(NamedTuple):
    """A file's video stream: time base, headers, packets in the order
    they are shown (time in ticks, keyframe or not)."""
    tb: Fraction
    shape: tuple
    pts: list[int]
    key: list[bool]


def _read_video(path: str) -> _Video | None:
    """None: no H.264, or packets without a time."""
    r = subprocess.run(
        [get_ffprobe_path(), "-v", "error", "-select_streams", "v:0",
         "-show_data_hash", "md5", "-show_entries",
         "stream=codec_name,width,height,time_base,has_b_frames,extradata_hash"
         ":packet=pts,flags", "-of", "json=compact=1", path],
        capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        return None
    data = json.loads(r.stdout or "{}")
    st = (data.get("streams") or [{}])[0]
    if st.get("codec_name") != "h264" or not st.get("extradata_hash"):
        return None
    packets = data.get("packets") or []
    if not packets or any("pts" not in p for p in packets):
        return None
    packets.sort(key=lambda p: p["pts"])
    return _Video(
        Fraction(st["time_base"]),
        (st["width"], st["height"], st["has_b_frames"], st["extradata_hash"]),
        [int(p["pts"]) for p in packets],
        ["K" in p.get("flags", "") for p in packets])


def _near(x: Fraction) -> int:
    """To the nearest whole, halves away from zero (av_rescale_q)."""
    n = (abs(x.numerator) * 2 + x.denominator) // (2 * x.denominator)
    return n if x >= 0 else -n


def _us(seconds: float) -> int:
    """As the concat demuxer reads a "%.6f" of its list."""
    return round(float(f"{seconds:.6f}") * 1e6)


class _Clip(NamedTuple):
    """Source frames [i0, i1) and how many ticks later each is shown."""
    i0: int
    i1: int
    shift: int


def _layout(pts: list[int], tb: Fraction, offset: float, segments,
            start: int = 0) -> list[_Clip]:
    """What the full pass makes of `segments`: the source frames each clip
    has and its shift, by the arithmetic of the concat demuxer (a clip's
    shift, rounded to a tick) and of concatdec_select (compares in whole
    microseconds). `start`: where the first is shown, in microseconds."""
    out: list[_Clip] = []
    for s, e in segments:
        s, e = float(s), float(e)
        length = _us(e - s)
        inpoint = _us(max(0.0, offset + s - pipeline._PREVIEW_LATE_S))
        shift = _near(Fraction(start - inpoint, 1_000_000) / tb)

        def shown(p: int, shift=shift) -> int:
            return _near((p + shift) * tb * 1_000_000)
        i0 = bisect_left(pts, start, key=shown)
        i1 = bisect_left(pts, start + length, lo=i0, key=shown)
        out.append(_Clip(i0, i1, shift))
        start += length
    return out


class _Piece(NamedTuple):
    """Frames of the new cut from `at` on: packets [a, b) of the old
    preview (`copy`), or source frames [a, b) of clip `clip` to encode."""
    copy: bool
    a: int
    b: int
    at: int
    clip: int


def _fades(eff: dict, seg) -> tuple[float, float]:
    return pipeline._fade_lengths(eff, float(seg[1]) - float(seg[0]))


def _plan(new: list[_Clip], new_fades: list, old: list[_Clip],
          old_fades: list, key: list[bool]) -> list[_Piece]:
    """The pieces of the new cut in order. A clip whose picture fades is
    copied only whole, from one that is the same."""
    first: list[int] = []      # the packet each old clip starts with
    n = 0
    for c in old:
        first.append(n)
        n += c.i1 - c.i0
    # the next keyframe at or after each packet
    next_key = [len(key)] * (len(key) + 1)
    for p in range(len(key) - 1, -1, -1):
        next_key[p] = p if key[p] else next_key[p + 1]
    plain = [k for k, f in enumerate(old_fades)
             if f == (0.0, 0.0) and old[k].i1 > old[k].i0]
    plain.sort(key=lambda k: old[k].i0)
    starts = [old[k].i0 for k in plain]
    # the furthest any clip up to here reaches: where a look back can stop
    reach: list[int] = []
    for k in plain:
        reach.append(max(old[k].i1, reach[-1] if reach else 0))

    pieces: list[_Piece] = []
    at = 0

    def add(copy: bool, a: int, b: int, clip: int) -> None:
        nonlocal at
        if b <= a:
            return
        last = pieces[-1] if pieces else None
        if last and last.copy == copy and last.b == a and (
                copy or last.clip == clip):
            pieces[-1] = last._replace(b=b)
        else:
            pieces.append(_Piece(copy, a, b, at, clip))
        at += b - a

    for k, c in enumerate(new):
        if c.i1 <= c.i0:
            continue
        if new_fades[k] != (0.0, 0.0):
            for j, o in enumerate(old):
                p = first[j]
                if (old_fades[j] == new_fades[k] and (o.i0, o.i1) == (c.i0, c.i1)
                        and (key[p] or (pieces and pieces[-1].copy
                                        and pieces[-1].b == p))):
                    add(True, p, p + c.i1 - c.i0, k)
                    break
            else:
                add(False, c.i0, c.i1, k)
            continue
        pos = c.i0
        while pos < c.i1:
            goes_on = pieces[-1].b if pieces and pieces[-1].copy else -1
            best: tuple[int, int, int] | None = None  # (copied, from, packet)
            i = bisect_left(starts, pos + 1) - 1
            while i >= 0 and reach[i] > pos:
                o, p0 = old[plain[i]], first[plain[i]]
                i -= 1
                if o.i1 <= pos:
                    continue
                p = p0 + pos - o.i0
                q = p if p == goes_on else next_key[p]
                end = min(o.i1, c.i1)
                src = o.i0 + q - p0
                if src < end and (best is None or end - src > best[0]):
                    best = (end - src, src, q)
            if best is None:
                # nothing here to copy: up to where another clip begins
                j = bisect_left(starts, pos + 1)
                to = min(c.i1, starts[j]) if j < len(starts) else c.i1
                add(False, pos, to, k)
                pos = to
                continue
            copied, src, q = best
            add(False, pos, src, k)
            add(True, q, q + copied, k)
            pos = src + copied
    return pieces


def _run(cmd: list[str]) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg recut failed:\n{(r.stderr or '')[-800:]}")


def _quoted(path: str) -> str:
    return os.path.abspath(path).replace("'", "'\\''")


def _encode(ff: str, source: str, offset: float, colors, segments, effects,
            keys: list[float], tb: Fraction, out: str) -> None:
    """`segments` of the source as the full pass encodes them (without
    sound), a keyframe at each of `keys` (seconds)."""
    with open(out + ".txt", "w") as f:
        f.write(pipeline._preview_list(source, offset, segments))
    _run([ff, "-y", *pipeline._threads(), "-copyts",
          "-f", "concat", "-safe", "0", "-segment_time_metadata", "1",
          "-i", out + ".txt", "-map", "0:v:0", "-an",
          "-vf", pipeline._preview_filter(colors, segments, effects),
          *pipeline._AT_ITS_TIME, *pipeline._preview_video_args(),
          "-force_key_frames", ",".join(f"{t:.6f}" for t in keys),
          "-video_track_timescale", str(tb.denominator), out])


def recut(source: str, old_path: str, old_segments, old_effects,
          segments, effects, output_path: str) -> dict[str, int]:
    """The preview of `segments` (with `effects`) in `output_path`, from
    `old_path`: the preview of `old_segments` with `old_effects`, cut from
    the same `source`. Returns numbers for the log. Raises FullPass when
    it has to be made whole, and what ffmpeg or the disk raise; nothing is
    left behind then."""
    if not segments or not old_segments:
        raise FullPass("nothing_shown")
    with ThreadPoolExecutor(2) as both:
        old, src = both.map(_read_video, (old_path, source))
    if old is None or src is None or old.tb != src.tb or old.shape[2] != 0:
        raise FullPass("other_encode")
    offset, colors = pipeline._start_time(source)
    was = _layout(src.pts, src.tb, offset, old_segments)
    if sum(c.i1 - c.i0 for c in was) != len(old.pts):
        raise FullPass("other_frames")
    times = (src.pts[i] + c.shift for c in was for i in range(c.i0, c.i1))
    if any(abs(a - b) > MAX_TICKS_OFF for a, b in zip(times, old.pts)):
        raise FullPass("other_times")
    new = _layout(src.pts, src.tb, offset, segments)
    want = [src.pts[i] + c.shift for c in new for i in range(c.i0, c.i1)]
    if not want or any(b <= a for a, b in zip(want, want[1:])):
        raise FullPass("times_meet")
    new_fx = pipeline._fx(effects, len(segments))
    old_fx = pipeline._fx(old_effects, len(old_segments))
    pieces = _plan(new, [_fades(f, s) for f, s in zip(new_fx, segments)],
                   was, [_fades(f, s) for f, s in zip(old_fx, old_segments)],
                   old.key)
    encodes = [p for p in pieces if not p.copy]
    encoded = sum(p.b - p.a for p in encodes)
    if encoded > MAX_ENCODED_SHARE * len(want) or len(pieces) > MAX_PIECES:
        raise FullPass("too_much_new")

    ff = get_ffmpeg_path()
    work = tempfile.mkdtemp(prefix="cleo_recut_",
                            dir=os.path.dirname(os.path.abspath(output_path)))
    failed: list[BaseException] = []

    def sound() -> None:
        try:
            pipeline._encode_with_streamed_audio(
                [ff, "-y", "-f", "s16le", "-ar", str(pipeline._PREVIEW_SR),
                 "-ac", str(pipeline._PREVIEW_CHANNELS), "-i", "pipe:0",
                 *pipeline._PREVIEW_AAC, os.path.join(work, "sound.m4a")],
                lambda sink: pipeline._write_preview_audio(
                    ff, source, segments, effects, work, sink), work)
        except BaseException as e:  # noqa: BLE001 - re-raised below
            failed.append(e)

    listener = threading.Thread(target=sound, name="recut-sound", daemon=True)
    try:
        listener.start()
        try:
            listed, late = _picture(ff, source, offset, colors, src, old, old_path,
                              segments, new_fx, pieces, want, work)
        finally:
            listener.join()
        if failed:
            raise failed[0]
        _run([ff, "-y", "-copyts", "-f", "concat", "-safe", "0", "-i", listed,
              "-i", os.path.join(work, "sound.m4a"),
              "-map", "0:v:0", "-map", "1:a:0", "-c", "copy",
              "-bsf:v", f"setts=pts='PTS+{late}':dts='DTS+{late}'",
              "-video_track_timescale", str(old.tb.denominator),
              "-movflags", "+faststart", output_path])
        made = _read_video(output_path)
        if (made is None or made.tb != old.tb or made.shape != old.shape
                or len(made.pts) != len(want)
                or any(abs(a - b) > MAX_TICKS_OFF
                       for a, b in zip(made.pts, want))):
            raise FullPass("came_out_wrong")
        return {"pieces": len(pieces), "frames": len(want),
                "encoded": encoded}
    except BaseException:
        if os.path.exists(output_path):
            os.unlink(output_path)
        raise
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _picture(ff: str, source: str, offset: float, colors, src: _Video,
             old: _Video, old_path: str, segments, effects, pieces, want,
             work: str) -> tuple[str, str]:
    """Encodes what the plan can't copy. Returns the concat list of the
    whole picture and by how many ticks each of its frames is later than
    that puts it, as an expression of the packet's number N. FullPass when
    the two parts don't fit together."""
    # Without its sound: the concat demuxer ends a part at the first packet
    # of any stream that is past its end.
    kept = os.path.join(work, "kept.mp4")
    _run([ff, "-y", "-i", old_path, "-map", "0:v:0", "-c", "copy", "-copyts",
          kept])
    encodes = [p for p in pieces if not p.copy]
    fresh = os.path.join(work, "fresh.mp4")
    fresh_pts: list[int] = []
    if encodes:
        segs: list[tuple[float, float]] = []
        fx: list[dict] = []

        def edge(i: int) -> float:
            """Between source frames i - 1 and i, in seconds."""
            p = src.pts
            if i <= 0:
                t = Fraction(p[0]) - 1
            elif i >= len(p):
                t = Fraction(p[-1]) + 1
            else:
                t = Fraction(p[i - 1] + p[i], 2)
            return float(t * src.tb) - offset
        parts: list[_Clip] = []
        start = 0
        for p in encodes:
            s, e = (float(x) for x in segments[p.clip])
            if _fades(effects[p.clip], (s, e)) != (0.0, 0.0):
                # Whole: its fades hang on its ends. A frame exactly on
                # one falls to this side or that with the rounding, which
                # is another here than in the whole cut.
                ways = [(s, e), (s - _HAIR, e - _HAIR), (s + _HAIR, e + _HAIR),
                        (s - _HAIR, e + _HAIR), (s + _HAIR, e - _HAIR)]
                fx.append(effects[p.clip])
            else:
                ways = [(edge(p.a), edge(p.b))]
                fx.append({})
            for a, b in ways:
                a = max(0.0, a)
                part = _layout(src.pts, src.tb, offset, [(a, b)], start)[0]
                if (part.i0, part.i1) == (p.a, p.b):
                    break
            else:
                raise FullPass("edges")
            segs.append((a, b))
            parts.append(part)
            start += _us(b - a)
        firsts = [src.pts[c.i0] + c.shift for c in parts]
        half = Fraction(1, 2)
        _encode(ff, source, offset, colors, segs, fx,
                [max(0.0, float((t - half) * src.tb)) for t in firsts],
                old.tb, fresh)
        made = _read_video(fresh)
        if made is None or made.tb != old.tb or made.shape != old.shape:
            raise FullPass("other_headers")
        fresh_pts = made.pts
        if (len(fresh_pts) != sum(p.b - p.a for p in encodes)
                or not all(made.key[n] for n in _starts(encodes))):
            raise FullPass("part_came_out_wrong")
    lines: list[tuple[str, int, int, int | None]] = []
    # Inside a piece the frames keep the distances they had. Those across a
    # join of two clips change when a clip before it starts or ends at
    # another place between two frames.
    late, steps, by = str(want[0]), 0, 0
    n = 0
    for p in pieces:
        if p.copy:
            path, pts, a, b = kept, old.pts, p.a, p.b
        else:
            path, pts, a, b = fresh, fresh_pts, n, n + p.b - p.a
            n = b
        # Read from its first keyframe to just before the packet after it,
        # and shown where the full pass shows its first frame.
        lo = _near(pts[a] * old.tb * 1_000_000)
        hi = (_near(Fraction(pts[b - 1] + pts[b], 2) * old.tb * 1_000_000)
              if b < len(pts) else None)
        start = lo + _near((want[p.at] - want[0] - pts[a]) * old.tb * 1_000_000)
        lines.append((path, lo, start, hi))
        base = want[p.at] - pts[a]
        for x in range(a, b):
            off = want[p.at + x - a] - pts[x] - base
            if abs(off - by) > 1 or (x == a and by):
                late += f"+{off - by}*gte(N,{p.at + x - a})"
                steps, by = steps + 1, off
    if steps > MAX_STEPS:
        raise FullPass("too_many_steps")
    listed = os.path.join(work, "picture.txt")
    with open(listed, "w") as f:
        for k, (path, lo, start, hi) in enumerate(lines):
            f.write(f"file '{_quoted(path)}'\ninpoint {lo / 1e6:.6f}\n")
            if hi is not None:
                f.write(f"outpoint {hi / 1e6:.6f}\n")
            if k + 1 < len(lines):
                f.write(f"duration {(lines[k + 1][2] - start) / 1e6:.6f}\n")
    return listed, late.replace("+-", "-")


def _starts(encodes: list[_Piece]) -> list[int]:
    out, n = [], 0
    for p in encodes:
        out.append(n)
        n += p.b - p.a
    return out
