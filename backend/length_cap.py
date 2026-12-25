"""The length cap of an upload, by its picture (web launch, P1), and the
largest picture that is taken at all.

Two classes of source, by what the analysis costs per minute:

  light  the short side at most LIGHT_MAX_SHORT_SIDE (1080) pixels and
         at most LIGHT_MAX_FPS (30) frames a second: a 1080p30 phone
         video, portrait or landscape. A 90° rotation (a phone held
         upright) swaps width and height; the short side stays, so the
         rotation needs no reading. The frame rate is the one the
         analysis' mezz gets (backend/pipeline.py cfr_rate_of), rounded
         to a whole number: 29.97 and a phone's 30.02 are 30. That is
         the average rate (frames / length, what a browser can work out
         too), unless the mezz keeps the source's own timing — bursty
         VFR like a phone's screen recording on a 90 Hz display, which
         averages 28 but gets a 90 fps mezz: then that rate, which a
         browser can't read (POST /jobs can find heavy what the
         browser's average called light, never the other way).
  heavy  everything else (4K, 1440p, 50 / 60 fps and up), and every
         source whose size or frame rate isn't known.

CLEO_MAX_MINUTES (default 30) caps heavy sources, CLEO_MAX_MINUTES_LIGHT
light ones (default 60, what every plan promises:
backend/contract_texts.py). A CLEO_MAX_MINUTES below its default is a
brake and holds for light sources too, unless theirs is set as well.
<= 0: no cap for that class. As before, one second of slack for how
containers and browsers round a length.

Who decides the class: POST /jobs, from the header probe of the upload
itself (ffprobe: the video streams' width, height and frame rates), and
stores it in the job's settings (LIGHT_KEY, never taken from a client:
backend/main.py _clean_settings drops it). Every later check of that job
— the analysis-time length gate, the per-job cap (_max_seconds), the
Modal deadline and the Groq estimate that follow from it — reads it
there. Before the upload, /uploads/presign and /uploads/multipart/init
judge by what the browser read (`width`, `height`, `fps`, next to
`duration`); missing → heavy, and POST /jobs checks again in any case.
GET /config tells the web app both caps and the rule.

When POST /jobs's header probe of an upload in R2 read nothing at all (a
timeout, a network fault) while the classes' caps differ, the class is
not known there — which is not heavy: an upload the browser found light
would be refused, and deleted, after an upload of hours. It is left open
(UNDECIDED_KEY, also never taken from a client): POST /jobs refuses only
what is too long for either class and holds the job to the looser cap
(loose_cap_s); the analysis' length gate reads the picture of its own
copy of the file (probe_streams: on the API box, or in the Modal
container, which reports it with the length it measured) and applies
that class's cap.

The largest picture (Picture.too_large): MAX_PIXELS a frame and
MAX_PIXELS_PER_S a second, above everything phones and cameras record (8K
at 30 frames a second, 4K at 120). More is refused, whatever the length:
413 picture_too_large at the upload's start by what the browser read, at
POST /jobs by the header probe; the length gate and the analysis
(backend/pipeline.py _pick_streams) look again at their own copy, before
the charge and the work. Where one frame is small enough, it names the
frame rate that goes with that size (Picture.too_large_params).
"""
from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, field
from typing import Any

from src.ffmpeg_utils import (UPLOAD_MAX_PIXELS, undecoded_size,
                              upload_input)

# 8K at 30 frames a second and 4K at 120 are 995 million, a recording of
# a 6K screen at 60 is 1274 million.
MAX_PIXELS = UPLOAD_MAX_PIXELS
MAX_PIXELS_PER_S = 1_300_000_000
# The usual frame rates an export offers, for the words of a refusal (as
# web lib/uploadLimits.ts). The last goes with every size that is taken.
_USUAL_FPS = (240, 120, 60, 30)
LIGHT_MAX_SHORT_SIDE = 1080
LIGHT_MAX_FPS = 30
# The caps in minutes while their variables are unset.
HEAVY_MINUTES = 30.0
LIGHT_MINUTES = 60.0
# The job settings key POST /jobs sets for a light source.
LIGHT_KEY = "_light"
# ... and for a source whose class its header probe couldn't read (the
# analysis' length gate decides it, see the module doc).
UNDECIDED_KEY = "_class_undecided"
# r_frame_rate above this is a timebase artefact (phones report 600 or
# 90000), not a frame rate (as backend/pipeline.py _MAX_REAL_FPS).
_MAX_REAL_FPS = 120.0
# When the normalize keeps a source's own timing instead of snapping its
# average to a common rate (as backend/pipeline.py cfr_rate_of, which
# this module can't import): an average further than this from the real
# rate (bursty VFR), or an average under _CFR_MIN_FPS.
_RATE_SPREAD = 0.2
_CFR_MIN_FPS = 20.0
# ffmpeg writes such a source at its real rate — unless that is above
# this next to an average under _GUESS_AVG_BELOW (av_guess_frame_rate):
# then at the average.
_GUESS_REAL_ABOVE = 210.0
_GUESS_AVG_BELOW = 70.0
# Sizes and rates beyond these are junk, not a video (a client's claim).
_MAX_SIDE = 65_536
_MAX_FPS = 1_000.0

# What ffprobe must show for picture_of (with codec_type): the size, both
# frame rates and the number of frames of every stream, and the
# dispositions that make a "video" stream a picture that isn't the video
# (cover art).
STREAM_FIELDS = ("codec_type,width,height,avg_frame_rate,r_frame_rate,"
                 "nb_frames")
DISPOSITION_FIELDS = "attached_pic,timed_thumbnails"


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "").strip() or default)
    except ValueError:
        return float(default)


def heavy_minutes() -> float:
    """CLEO_MAX_MINUTES (default 30): the cap of heavy sources and of
    every source whose picture isn't known."""
    return _env_float("CLEO_MAX_MINUTES", HEAVY_MINUTES)


def light_minutes() -> float:
    """CLEO_MAX_MINUTES_LIGHT (default 60): the cap of light sources.
    Unset, it is never under the heavy cap, and a heavy cap under its
    default (a brake) or none at all holds for both."""
    heavy = heavy_minutes()
    usual = max(LIGHT_MINUTES, heavy) if heavy >= HEAVY_MINUTES else heavy
    return _env_float("CLEO_MAX_MINUTES_LIGHT", usual)


def minutes(light: bool = False) -> float:
    """The cap in minutes of a light / heavy source (<= 0: none)."""
    return light_minutes() if light else heavy_minutes()


def too_long(seconds: float | None, light: bool = False) -> bool:
    """Over its class's cap (+1 s: container durations and the browser's
    reading round a bit)? Unknown length (None) and no cap pass."""
    cap = minutes(light)
    return seconds is not None and cap > 0 and seconds > cap * 60 + 1


def cap_s(light: bool = False) -> float | None:
    """The most of a source of this class that is analysed (the cap with
    too_long's second of slack); None when the class has no cap."""
    cap = minutes(light)
    return cap * 60 + 1 if cap > 0 else None


def loose_cap_s() -> float | None:
    """cap_s of the class with the larger cap: the most a source of
    either class may be (None: one of them has no cap)."""
    light, heavy = cap_s(True), cap_s(False)
    return None if light is None or heavy is None else max(light, heavy)


def classes_differ() -> bool:
    """Does the light class admit more than the heavy one? Only then
    can a picture nobody read cost an upload (see UNDECIDED_KEY)."""
    return cap_s(False) is not None and loose_cap_s() != cap_s(False)


def job_is_light(settings: Any) -> bool:
    """Did POST /jobs find this job's source light (LIGHT_KEY)?"""
    return isinstance(settings, dict) and settings.get(LIGHT_KEY) is True


def job_is_undecided(settings: Any) -> bool:
    """Did POST /jobs leave this job's class to the analysis
    (UNDECIDED_KEY)?"""
    return isinstance(settings, dict) and settings.get(UNDECIDED_KEY) is True


def cap_settings(settings: dict) -> dict:
    """settings["_max_seconds"] no higher than the cap of the job's class
    (job_is_light) — the looser cap while it is undecided; a lower one
    stays."""
    cap = (loose_cap_s() if job_is_undecided(settings)
           else cap_s(job_is_light(settings)))
    if cap is None:
        return settings
    try:
        cur = float(settings.get("_max_seconds") or 0) or None
    except (TypeError, ValueError):
        cur = None
    settings["_max_seconds"] = cap if cur is None else min(cur, cap)
    return settings


@dataclass(frozen=True)
class Picture:
    """What decides the class: the short side in pixels and the frame
    rate (None: not known). And what is held to the largest picture: the
    pixels of a frame, and of a second."""

    short_side: float | None
    fps: float | None
    pixels: float | None = field(default=None, compare=False)
    pixels_per_s: float | None = field(default=None, compare=False)

    @property
    def light(self) -> bool:
        return (self.short_side is not None and self.fps is not None
                and self.short_side <= LIGHT_MAX_SHORT_SIDE
                and math.floor(self.fps + 0.5) <= LIGHT_MAX_FPS)

    @property
    def too_large(self) -> bool:
        """Larger than what is taken? What isn't known passes."""
        return ((self.pixels or 0) > MAX_PIXELS
                or (self.pixels_per_s or 0) > MAX_PIXELS_PER_S)

    @property
    def too_large_params(self) -> dict[str, int]:
        """What the refusal says besides (its params): `max_fps`, the
        highest usual frame rate this size goes with, where one frame is
        small enough and only so many a second are too much."""
        if not self.too_large or (self.pixels or 0) > MAX_PIXELS:
            return {}
        return {"max_fps": next(
            (r for r in _USUAL_FPS
             if (self.pixels or 0) * r <= MAX_PIXELS_PER_S), _USUAL_FPS[-1])}


def is_light(picture: Picture | None) -> bool:
    """Light only when both the size and the frame rate are known and
    within the rule; unknown is heavy."""
    return picture is not None and picture.light


def _num(value: Any, limit: float) -> float | None:
    """A positive finite number up to `limit`, or None (a bool, junk —
    also a JSON integer too large for a float)."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return v if math.isfinite(v) and 0 < v <= limit else None


def _rate(value: Any) -> float | None:
    """ffprobe's rate text: "30000/1001" → 29.97; None for "0/0", junk."""
    num, _, den = str(value or "").partition("/")
    try:
        r = float(num) / float(den or 1)
    except (ValueError, ZeroDivisionError):
        return None
    return r if math.isfinite(r) and r > 0 else None


def _stream_fps(stream: dict) -> float | None:
    """The rate of the mezz the analysis makes of this stream
    (backend/pipeline.py cfr_rate_of): the average rate, which the
    normalize snaps to the nearest common one — without an average the
    real rate, unless that is a timebase artefact. When the normalize
    keeps the source's own timing instead (an average more than
    _RATE_SPREAD off the real rate, or under _CFR_MIN_FPS), ffmpeg writes
    the real rate (av_guess_frame_rate): the higher of that and the
    average decides."""
    avg = _rate(stream.get("avg_frame_rate"))
    raw = _rate(stream.get("r_frame_rate"))
    real = raw if raw is not None and raw <= _MAX_REAL_FPS else None
    if avg is None:
        return real
    bursty = real is not None and abs(avg - real) / real > _RATE_SPREAD
    if not bursty and avg >= _CFR_MIN_FPS:
        return avg
    own = raw
    if own is not None and own > _GUESS_REAL_ABOVE and avg < _GUESS_AVG_BELOW:
        own = avg
    return avg if own is None else max(avg, own)


def _sure_fps(stream: dict) -> float | None:
    """How many frames a second the stream holds, where that is sure: the
    average of a file that lists its frames (MP4, MOV, AVI), else what
    both its rates say. None when they disagree: a browser's recording
    says 30000, a DV tape 60000."""
    avg = _rate(stream.get("avg_frame_rate"))
    raw = _rate(stream.get("r_frame_rate"))
    if _num(stream.get("nb_frames"), math.inf):
        return avg
    if avg and raw and abs(avg - raw) / raw <= _RATE_SPREAD:
        return avg
    return None


def _is_picture(stream: Any) -> bool:
    """A video stream, but no cover art and no timed thumbnails."""
    if not isinstance(stream, dict) or stream.get("codec_type") != "video":
        return False
    disp = stream.get("disposition")
    disp = disp if isinstance(disp, dict) else {}
    return not (disp.get("attached_pic") or disp.get("timed_thumbnails"))


def picture_of(streams: Any) -> Picture | None:
    """The picture of a file from ffprobe's stream list (STREAM_FIELDS,
    DISPOSITION_FIELDS; streams_of): every video stream counts but cover
    art and timed thumbnails, and the largest size and highest rate among
    them decide (one unknown → that field unknown; for the largest
    picture the known ones). None when there is no such stream or the
    list can't be read."""
    if not isinstance(streams, list):
        return None
    sides: list[float | None] = []
    rates: list[float | None] = []
    pixels: list[float] = []
    per_s: list[float] = []
    for s in filter(_is_picture, streams):
        w = _num(s.get("width"), _MAX_SIDE)
        h = _num(s.get("height"), _MAX_SIDE)
        sides.append(min(w, h) if w and h else None)
        rates.append(_stream_fps(s))
        if w and h:
            pixels.append(w * h)
            per_s.append(w * h * (_sure_fps(s) or 0))
    if not sides:
        return None
    return Picture(None if None in sides else max(s for s in sides if s),
                   None if None in rates else max(r for r in rates if r),
                   max(pixels, default=None), max(per_s, default=None))


def streams_of(r: Any) -> list | None:
    """The stream list of ffprobe's answer `r` (a CompletedProcess of
    -of json); None when it read none. A picture too large to decode
    (src/ffmpeg_utils.py upload_input) has no size there, or leaves no
    list at all: its size is in what ffprobe says of it."""
    try:
        streams = (json.loads(r.stdout or "{}").get("streams")
                   if r.returncode == 0 else None)
    except (ValueError, AttributeError):
        streams = None
    streams = streams if isinstance(streams, list) else None
    size = undecoded_size(r.stderr)
    if size is None:
        return streams
    named = {"width": size[0], "height": size[1]}
    if streams is None:
        return [{"codec_type": "video", **named}]
    return [{**s, **named} if _is_picture(s) and not s.get("width") else s
            for s in streams]


def probe_streams(path: str, timeout: float = 30) -> list | None:
    """ffprobe's stream list (STREAM_FIELDS, DISPOSITION_FIELDS) of a
    local file, for picture_of: the analysis' length gate reads the class
    of an undecided upload from its own copy (backend/main.py, the
    queue's worker, the Modal container). None when ffprobe can't read
    it. Never raises."""
    import subprocess
    from src.ffmpeg_utils import get_ffprobe_path
    try:
        return streams_of(subprocess.run(
            [get_ffprobe_path(), "-v", "error", "-show_entries",
             f"stream={STREAM_FIELDS}:stream_disposition={DISPOSITION_FIELDS}",
             "-of", "json", *upload_input(path)],
            capture_output=True, text=True, timeout=timeout))
    except Exception:
        return None


def picture_from(width: Any, height: Any, fps: Any) -> Picture | None:
    """The picture as a client read it (presign / multipart init: the
    browser's reading, next to `duration`); None when it sent none of
    it. A missing or junk field is unknown."""
    if width is None and height is None and fps is None:
        return None
    w, h, rate = (_num(width, _MAX_SIDE), _num(height, _MAX_SIDE),
                  _num(fps, _MAX_FPS))
    if not (w and h):
        return Picture(None, rate)
    return Picture(min(w, h), rate, w * h, w * h * (rate or 0))
