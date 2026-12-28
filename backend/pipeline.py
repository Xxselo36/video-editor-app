"""Web-pipeline: analyze → multi_clip_burn → concat → single MP4.

Re-uses the working Premiere-plugin code path (which already supports
voice triggers, caption presets, filler removal, etc.) and stitches the
per-segment clips into a single MP4 for the web user to download.
"""
from __future__ import annotations

import contextlib
import functools
import json
import logging
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, NamedTuple

from backend import ears, errors, length_cap, media
from src.ffmpeg_utils import (
    BT709_TV_ARGS,
    BT709_TV_TAGS,
    OWN_UNTAGGED,
    ffmpeg_cause,
    get_ffmpeg_path,
    get_ffprobe_path,
    is_sound_format,
    other_format,
    pixel_shape,
    scale_to_fit,
    source_colors,
    square_to_fit,
    to_bt709_tv,
    undecoded_size,
    upload_input,
)


def _ffmpeg_threads() -> int:
    """Thread cap for every ffmpeg encode/decode on the API box
    (CLEO_FFMPEG_THREADS, default 4; 0 = ffmpeg's own default).

    Without a cap x264 sizes its thread pool from the CPU count it sees
    (1.5x cores): a 1080p normalize took 0.55 GB at 4 threads but 1.8 GB
    at 64, and concurrent jobs just fight over the same cores. Read on
    every call so the Modal worker can lift it (modal_render.py)."""
    try:
        return max(0, int(os.environ.get("CLEO_FFMPEG_THREADS", "4")))
    except ValueError:
        return 4


def _threads() -> list[str]:
    """`-threads N` for one input (decoder) or output (encoder), or
    nothing when uncapped."""
    n = _ffmpeg_threads()
    return ["-threads", str(n)] if n else []


def _to_tv(path: str) -> str:
    """The filter that makes `path`, one of our own files (mezz, proxy,
    a render), limited-range BT.709 (src/ffmpeg_utils.py): nothing for
    one made since (tagged so), a full-range one (an ffmpeg 9 encode
    before) converted exactly, an untagged one (a SmartCam mezz, a v1
    export from before) read as the BT.601 it is (OWN_UNTAGGED) and
    converted. Never an upload: those are read by the normalize, as a
    player reads them."""
    return to_bt709_tv(source_colors(path), untagged=OWN_UNTAGGED)

# Per-clip caption burns are only an intermediate (they get re-encoded
# by the final concat), so encode them fast. Benchmark (90 s 1080x1920,
# 12 clips): veryfast burn + veryfast/crf 20 final vs. medium + medium/
# crf 16 was 27 % faster, 39 % smaller, SSIM 0.995. The Premiere plugin
# keeps its own default ("medium") since its clips are final output.
os.environ.setdefault("CLEO_BURN_PRESET", "veryfast")
from src.plugin_api import analyze_video
from plugins.premiere.video_editor_premiere import (
    _multi_clip_burn,
    _run_smartcam_preprocess,
)


# Multi-format export targets in (width, height) at 1080p baseline.
EXPORT_FORMATS: dict[str, tuple[int, int]] = {
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
    "16:9": (1920, 1080),
}


# ── Caption burn: the web's options (UX2) ─────────────────────────────
# _multi_clip_burn is shared with the SmartCut desktop app's Premiere
# plugin. The web turns these on by keyword; their defaults keep the
# plugin's look (backend/tests/captions/test_burn_golden.py), and
# src/styles.py's positions stay the desktop's.
#
# sub_pos = vertical CENTRE of the caption block as a fraction of the frame
# height: _render_segment_with_standalone_captions passes it on as
# subtitle_position_y, and every renderer centres its block there
# (create_dynamic_subtitle: h*y - block/2; create_pil_text_clip: h*y -
# image/2; highlight styles: h*y - fontsize/2). The desktop defaults put
# Clean (0.50) on the speaker's mouth and Classic (0.85) / Subtle (0.90)
# inside TikTok's bottom UI band (captions.md §1.5).
WEB_SUB_POS: dict[str, float] = {"clean": 0.70, "classic": 0.72,
                                 "subtle": 0.76}


def web_burn_kwargs(caption_preset: str | None) -> dict[str, Any]:
    """The keyword arguments every web render passes to _multi_clip_burn:
    assign_by_midpoint (a caption is burned in one clip only, never twice
    across a cut), bounce_anchor="caption" (Clipper's bounce-in no longer
    moves the text), frame_exact (every clip exactly its frames, video
    only: _concat_frame_exact adds the audio), and the web position of
    Clean / Classic / Subtle."""
    kw: dict[str, Any] = {"assign_by_midpoint": True,
                          "bounce_anchor": "caption",
                          "frame_exact": True}
    pos = WEB_SUB_POS.get(caption_preset or "")
    if pos is not None:
        kw["sub_pos"] = pos
    return kw


# HDR transfer functions we tone-map to SDR. iPhone Dolby Vision is
# smpte2084 (PQ); iPhone HDR Video (HLG mode) is arib-std-b67. Both must
# be tone-mapped or the 4K→1080p re-encode clips highlights to pure
# white (skin blown out, walls solid #FFFFFF, no highlight roll-off).
_HDR_TRANSFERS = {"smpte2084", "arib-std-b67"}


def _probe_hdr(input_path: str) -> bool:
    """Return True if the input video is HDR (PQ or HLG).

    ffprobe returns the transfer characteristics; if it's a known HDR
    transfer function, we need the tonemap chain in the encode step.
    Falls back to False on any probe failure — safer to skip tonemap
    than to accidentally apply it to SDR content.
    """
    cmd = [
        get_ffprobe_path(), "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=color_transfer,color_primaries",
        "-of", "default=noprint_wrappers=1:nokey=1",
        *upload_input(input_path),
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        if result.returncode != 0:
            return False
        output = result.stdout.strip().lower()
        for line in output.splitlines():
            if line.strip() in _HDR_TRANSFERS:
                return True
        return False
    except Exception:
        return False


# Filter chain that maps HDR (BT.2020 + PQ/HLG) to SDR (BT.709 + gamma).
# Uses the `hable` operator — the closest-to-Rec-709-camera-neutral
# tonemap, avoids the "grey wash" of `reinhard` and the "crushed shadows"
# of `mobius`. `npl=100` is the SDR display peak luminance in nits.
# `desat=0` keeps saturation — we want the color grade to survive the
# down-conversion, not get flattened.
_HDR_TONEMAP_CHAIN = (
    "zscale=t=linear:npl=100,"
    "tonemap=tonemap=hable:desat=0,"
    "zscale=p=bt709:t=bt709:m=bt709:r=tv"
)


def _smartcam_reframe(
    input_path: str,
    output_path: str,
    smartcam_format: str,
    resolution: str,
    progress_cb: Callable[[str, float], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    same_aspect_zoom: float | None = None,
) -> str | None:
    """Face-track-reframe the source for a target aspect (portrait/landscape).

    Re-uses the premiere-plugin SmartCam preprocess (YuNet face tracking
    + rule-of-thirds composition + letterbox-crop pre-pass + VFR→CFR
    conversion). Returns `output_path` on success, None on failure (the
    caller keeps the original).

    `output_path` is job-scoped: the plugin's own default name
    (<input basename>_smartcam_<unix second>.mp4 in a shared cache dir)
    is the same for every web job ("normalized") that starts SmartCam
    in the same second, so two concurrent jobs could write — and hand
    out — each other's video.

    `same_aspect_zoom`: the plugin's zoom for a source already in the
    target aspect (None = its 1.3 "Speaker Focus"; the web passes 1.0,
    see analyze_only).
    """
    def _sc_cb(msg: str) -> None:
        if progress_cb:
            progress_cb(msg, -1)

    extra: dict[str, Any] = {}
    if same_aspect_zoom is not None:
        extra["same_aspect_zoom"] = same_aspect_zoom
    return _run_smartcam_preprocess(
        video_path=input_path,
        smartcam_format=smartcam_format,
        resolution_label=resolution,
        progress_cb=_sc_cb,
        cancel_check=cancel_check,
        output_path=output_path,
        threads=_ffmpeg_threads() or None,
        **extra,
    )


def _display_size(path: str, shape: float = 1.0) -> tuple[int, int] | None:
    """(width, height) of the first video stream as it is shown — its
    pixels in their `shape` (_Picked.shape), a 90°/270° rotation (tag or
    display matrix, phone videos) swaps the two — or None if ffprobe
    can't tell."""
    try:
        r = subprocess.run(
            [get_ffprobe_path(), "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height:stream_tags=rotate"
             ":stream_side_data=rotation", "-of", "json",
             *upload_input(path)],
            capture_output=True, text=True, timeout=15)
        stream = (json.loads(r.stdout or "{}").get("streams") or [{}])[0]
        w, h = round(int(stream["width"]) * shape), int(stream["height"])
    except Exception:
        return None
    rotation = 0.0
    try:
        rotation = float((stream.get("tags") or {}).get("rotate") or 0)
        for sd in stream.get("side_data_list") or []:
            if "rotation" in sd:
                rotation = float(sd["rotation"])
                break
    except (TypeError, ValueError):
        pass
    if int(abs(rotation)) % 180 == 90:
        w, h = h, w
    return (w, h) if w > 0 and h > 0 else None


def is_vertical_9x16(size: tuple[int, int] | None) -> bool:
    """A portrait frame of (about) 9:16 — what phones record vertically."""
    if not size:
        return False
    w, h = size
    return h > w and abs(w / h - 9 / 16) <= 0.02


def _extract_hook_clip(
    input_path: str,
    output_path: str,
    start: float,
    end: float,
) -> None:
    """Cut a single hook clip out of the final rendered video.

    Re-encodes (not stream-copy) so the trim lands on an exact frame,
    not the prior keyframe. Hooks tend to start mid-sentence so we
    can't rely on keyframe boundaries.
    """
    duration = max(0.5, end - start)
    cmd = [
        # -v error: the failure's stderr is ffmpeg's errors, never its
        # dump of the input (the upload's title, GPS position, …)
        get_ffmpeg_path(), "-hide_banner", "-v", "error", "-y",
        *_threads(),
        "-ss", f"{start:.3f}",
        "-i", input_path,
        "-t", f"{duration:.3f}",
        # limited BT.709 like every export (src/ffmpeg_utils.py)
        "-vf", _to_tv(input_path),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        *_threads(),
        *BT709_TV_ARGS,
        "-c:a", "aac", "-b:a", "320k",
        "-movflags", "+faststart",
        "-avoid_negative_ts", "make_zero",
        output_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        tail = result.stderr[-500:] if result.stderr else "(no stderr)"
        raise RuntimeError(f"ffmpeg hook-extract failed:\n{tail}")


def _video_size(path: str) -> tuple[int, int] | None:
    """(width, height) of the first video stream as stored, or None."""
    try:
        r = subprocess.run(
            [get_ffprobe_path(), "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x",
             path], capture_output=True, text=True, timeout=15)
        w, h = r.stdout.strip().split("x")[:2]
        return int(w), int(h)
    except Exception:
        return None


def _size_list(size: tuple[int, int] | None) -> list[int] | None:
    """(w, h) as the job stores it ([w, h]), None when unknown."""
    return [int(size[0]), int(size[1])] if size else None


def scaled_size(w: int, h: int, short: int) -> tuple[int, int]:
    """(w, h) scaled so its short side is `short`, both even (libx264
    yuv420p); never larger than (w, h)."""
    f = min(1.0, short / max(1, min(w, h)))
    return (max(2, int(round(w * f / 2)) * 2),
            max(2, int(round(h * f / 2)) * 2))


def format_size(fmt: str, out_short: int | None = None) -> tuple[int, int]:
    """EXPORT_FORMATS[fmt] at the export's quality: the 1080 baseline,
    scaled down so its short side is `out_short` when that is smaller
    (a 720p export's 9:16 is 720x1280, not 1080x1920). Never larger."""
    tw, th = EXPORT_FORMATS[fmt]
    return scaled_size(tw, th, int(out_short)) if out_short else (tw, th)


def _scale_down(path: Path, out_short: int) -> None:
    """The v1 primary at an export quality below the mezz's (exports.py
    out_short_side): scaled in place so its short side is `out_short`,
    audio as it is. Nothing when it is that small already."""
    size = _video_size(str(path))
    if not size or min(size) <= out_short:
        return
    tw, th = scaled_size(size[0], size[1], out_short)
    tmp = path.with_name(path.stem + "_q.mp4")
    cmd = [get_ffmpeg_path(), "-y", "-v", "error", "-i", str(path),
           "-vf", f"scale={tw}:{th}:flags=lanczos,setsar=1",
           "-c:v", "libx264",
           "-preset", os.environ.get("CLEO_FINAL_PRESET", "veryfast"),
           "-crf", os.environ.get("CLEO_FINAL_CRF", "20"),
           *_threads(), *BT709_TV_ARGS, "-c:a", "copy",
           "-movflags", "+faststart", str(tmp)]
    r = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if r.returncode != 0 or not tmp.is_file():
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"scaling the export failed (exit {r.returncode})")
    os.replace(tmp, path)


def _export_format(
    input_path: str,
    output_path: str,
    target_w: int,
    target_h: int,
) -> None:
    """Re-encode `input_path` to (target_w, target_h) with letterbox padding.

    Preserves the speaker (no cropping content out) — adds black bars
    on the dimension that doesn't match. Fast libx264 single-pass.
    If the input already has the target size (e.g. a 9:16 export of a
    9:16 primary), it is hard-linked instead — same bytes, no second
    encode and no extra storage.
    """
    if _video_size(input_path) == (target_w, target_h):
        try:
            Path(output_path).unlink(missing_ok=True)
            os.link(input_path, output_path)
        except OSError:
            shutil.copyfile(input_path, output_path)
        return
    # limited BT.709 first (at the source's even size: vf_colorspace
    # takes no odd one), so the pad's bars are that range's black
    vf = (
        f"{_to_tv(input_path)},"
        f"scale=w={target_w}:h={target_h}:force_original_aspect_ratio=decrease,"
        f"pad=w={target_w}:h={target_h}:x=(ow-iw)/2:y=(oh-ih)/2:color=black"
    )
    cmd = [
        get_ffmpeg_path(), "-hide_banner", "-v", "error", "-y",
        *_threads(),
        "-i", input_path,
        "-vf", vf,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        *_threads(),
        *BT709_TV_ARGS,
        "-c:a", "copy",
        "-movflags", "+faststart",
        output_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        tail = result.stderr[-500:] if result.stderr else "(no stderr)"
        raise RuntimeError(f"ffmpeg format-export failed:\n{tail}")


def _precheck_audio(input_path: str, max_seconds: float | None = None,
                    audio: int | None = None) -> dict:
    """Quick volume / clipping / silence check via ffmpeg volumedetect.

    Runs before the heavy pipeline so we can warn the user about a bad
    recording (muted mic, distortion, totally silent) within ~2 seconds
    instead of after a 5-minute render. `max_seconds`: only look at the
    start (see _max_seconds in analyze_only). `audio`: the index of the
    stream the normalize keeps (_pick_streams) — ffmpeg's own choice
    can be one it has no decoder for (Apple's positional audio next to
    an iPhone's AAC), which measured nothing: "audio_silent".

    Returns: {"mean_db": float|None, "max_db": float|None,
              "warnings": list[str]} — warnings are codes
    (backend/errors.py AUDIO_WARNINGS: audio_silent, audio_quiet,
    audio_clipping); the web app words them.
    """
    cmd = [
        get_ffmpeg_path(), "-hide_banner",
        *upload_input(input_path),
        *(["-map", f"0:{int(audio)}"] if audio is not None else []),
        "-af", "volumedetect",
        "-vn", "-sn", "-dn",
        *(["-t", f"{max_seconds:.3f}"] if max_seconds else []),
        "-f", "null", "-",
    ]
    # errors="replace": ffmpeg's dump of the upload is its bytes as they
    # are (an AVI's Latin-1 title) — not a reason to fail the analysis.
    result = subprocess.run(cmd, capture_output=True, text=True,
                            errors="replace")

    mean_db: float | None = None
    max_db: float | None = None
    for line in result.stderr.split("\n"):
        if "mean_volume:" in line:
            try:
                mean_db = float(line.split("mean_volume:")[1].replace("dB", "").strip())
            except (ValueError, IndexError):
                pass
        elif "max_volume:" in line:
            try:
                max_db = float(line.split("max_volume:")[1].replace("dB", "").strip())
            except (ValueError, IndexError):
                pass

    warnings: list[str] = []
    # Silent / no input
    if mean_db is None or (max_db is not None and max_db < -50):
        warnings.append("audio_silent")
    elif mean_db < -45:
        # (-45..-35 dB used to add "on the quiet side but should still
        # work" — a note with nothing to do about it; dropped in UX5.)
        warnings.append("audio_quiet")

    # Clipping / distortion
    if max_db is not None and max_db >= -0.3:
        warnings.append("audio_clipping")

    return {"mean_db": mean_db, "max_db": max_db, "warnings": warnings}


# 720p editor proxy, written next to the normalized file. Every preview
# build (analysis preview, edit rebuilds, recompute-scenes) cuts from it
# — about 7x less CPU per save than decoding the 1080p/4K mezzanine;
# the render keeps using the normalized file. See preview_source().
PROXY_NAME = "proxy.mp4"
_PROXY_SCALE = scale_to_fit(720)


def proxy_step(fps: float | None) -> int:
    """n: the proxy of a video at `fps` has every n-th of its frames, the
    first one included, each at its own time — at most 30 fps, which every
    player joins clips on without a cut frame showing (media.PROXY_MAX_FPS:
    48 -> 24, 50 -> 25, 59.94 -> 29.97, 60 and 120 -> 30). 1, every
    frame: up to 30 fps, a rate that isn't known, and with proxy playback
    off (the previews then cut from it are all anybody sees)."""
    if not fps or not media.proxy_playback():
        return 1
    return max(1, math.ceil(fps / media.PROXY_MAX_FPS))


# An output's frames each at its own time, in the source's own time steps:
# ffmpeg rounds to whole frames of the output's rate otherwise.
_AT_ITS_TIME = ["-fps_mode", "passthrough", "-enc_time_base", "filter"]


def _every_nth(step: int) -> tuple[str, list[str]]:
    """The filter that keeps every `step`-th frame, and the arguments of
    its output: each at its time, shown for `step` frames — the last one
    too, or the proxy would end a frame before the video."""
    return (f"select='not(mod(n,{step}))'",
            [*_AT_ITS_TIME, "-bsf:v",
             f"setts=pts=PTS:dts=DTS:duration=DURATION*{step}"])


# The mezz family (normalize without a cfr_rate, proxy, centre crop):
# constant frame rate at the source's own rate. Named, not left to the
# MP4 muxer's default: ffmpeg 7 made a VFR source constant-rate like
# this, ffmpeg 9 keeps its variable timing — a different mezz (fewer
# frames), a different mezz_fps / mezz_cfr for the editor's frame grid,
# another v2 render path. A constant-rate source passes unchanged.
_CFR_OWN_RATE = ["-fps_mode", "cfr"]


def _proxy_video_args() -> list[str]:
    """Encoder settings of the proxy: veryfast crf 26 (a preview source,
    not a mezzanine), same 1 s GOP as the normalized file so the per-
    segment seeks of _ffmpeg_cuts_preview stay cheap."""
    return [
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
        *_threads(),
        "-g", "30", "-keyint_min", "30", "-sc_threshold", "0",
        *BT709_TV_ARGS,
    ]


POSTER_NAME = "poster.jpg"
# A video frame on its way to a JPEG (the poster, the thumbnail): RGB
# from the video's own matrix, then JFIF's YUV — BT.601, full range —
# named, not left to ffmpeg (see THUMB_WIDTH).
_TO_JFIF = "format=rgb24,scale=out_color_matrix=bt601:out_range=pc,format=yuvj420p"


def make_poster(source_path: str, at: float, poster_path: str,
                width: int = 540) -> bool:
    """A small JPEG of the frame at `at` seconds (the start of the first
    kept clip): the editor shows it until its <video> has a frame of its
    own (iOS Safari decodes none before playback, UT5), and the
    Vorschau's finished frame when the export's thumbnail doesn't show.
    At most `width` px wide; like the thumbnail (THUMB_WIDTH) a baseline
    4:2:0 JPEG in the video's own colours, through RGB. False (logged)
    when it can't be made."""
    cmd = [get_ffmpeg_path(), "-y", "-v", "error", "-ss", f"{max(0.0, at):.3f}",
           "-i", source_path, "-frames:v", "1",
           "-vf", f"scale='min({int(width)},iw)':-2,{_TO_JFIF}",
           "-q:v", "5", poster_path]
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=60)
    except Exception as e:
        print(f"[poster] not made: {type(e).__name__}: {e}", flush=True)
        return False
    p = Path(poster_path)
    return p.is_file() and p.stat().st_size > 0


def preview_source(normalized_path: str) -> str:
    """The file edit previews are cut from: the 720p proxy next to
    `normalized_path` when there is one, else `normalized_path` itself
    (jobs analysed before proxies existed, or a failed proxy encode).

    The proxy is on the timeline of the normalized file it sits next to
    (analyze_only makes sure of that, also for SmartCam), so segment
    times apply to both unchanged. It shows the same frames, of a video
    faster than 30 fps every n-th (proxy_step): a preview cut from it
    then has that rate too, with every join within one of its frames and
    the sound to the sample. Not from the normalized file: that is up to
    four times the work and, for an hour of 60 fps, several GB to fetch
    first.
    """
    if not normalized_path:
        return normalized_path
    proxy = Path(normalized_path).with_name(PROXY_NAME)
    return str(proxy) if proxy.is_file() else normalized_path


def first_preview_wanted(proxy_path: str) -> bool:
    """Does the analysis encode the first cut preview (preview/v1)? Not
    with proxy playback once the analysis made the proxy: the editor and
    the project page play the proxy, and nothing else reads the preview
    (the poster and the filmstrip come from the proxy, renders, bonus
    clips and the speculative render from the mezz). A player that falls
    back to the preview gets it built on demand (GET /jobs/{id}/
    preview-video, POST /jobs/{id}/preview). Without a proxy (its encode
    failed) the preview is all there is to play: made as before."""
    return not (media.proxy_playback() and Path(proxy_path).is_file())


def first_preview_fields(segments: Any, stored: dict[str, Any]
                         ) -> dict[str, Any]:
    """The job fields of the analysis' first preview: version 1, showing
    the analysis' segments, when one was stored (`stored` has its
    preview_key); else none (version 0, no segments) — the first build
    on demand is then version 1."""
    if stored.get("preview_key"):
        return {"preview_segments": [list(s) for s in segments],
                "preview_version": 1}
    return {"preview_segments": [], "preview_version": 0}


# ── the normalize's streams ──────────────────────────────────────────
# The normalize maps one video and at most one audio stream itself.
# ffmpeg's automatic choice (no -map) failed the whole analysis when the
# picture it picked had no decoder ("Decoding requested, but no decoder
# found for: none"), when it found nothing to pick (a moov without
# tracks, a cut-off TS: "Output file does not contain any stream"),
# when an image grid outscored the video (HEIF: "-vf" refused on a
# complex filtergraph's output) or when it copied an audio stream the
# MP4 muxer refuses (AMR, A-law, WMA, Apple's positional audio, …):
# every attempt failed the same way, and the task was retried until its
# attempts ran out.


class UnusableMediaError(RuntimeError):
    """The upload holds no video the normalize can use — the same on
    every attempt, so the worker fails it at once (backend/worker.py
    _ingest_failure) instead of retrying it as ours. `code`:

      unreadable_video  no video stream ffmpeg can decode: none at all,
                        a codec ffmpeg doesn't know, a stream without a
                        picture; or the only sound in a codec
                        ffprobe doesn't name (the file's fault)
      no_video          sound but no picture: an audio file (the file's)

    The message starts with "ffmpeg", as every normalize failure's
    (errors.analysis_error_code: job code unreadable_video)."""

    code = "unreadable_video"


class NoVideoError(UnusableMediaError):
    """An audio file: sound, no picture (job code no_video) — one that
    got past POST /jobs's probe (which refuses it with no_video, before
    the charge). It fails here, before the transcription, refunded; the
    normalize used to make an audio-only mezz of it, and the analysis
    then failed without a code after the transcription (MoviePy: no
    video_fps), not refunded."""

    code = "no_video"


class PictureTooLargeError(UnusableMediaError):
    """More pixels than are taken (backend/length_cap.py
    Picture.too_large) in an upload POST /jobs couldn't look at: refused
    here, before the work, refunded."""

    code = "picture_too_large"


class NoDecoderError(UnusableMediaError):
    """The only picture is in a codec ffmpeg knows but this build can't
    decode (EVC, JPEG XS, …), or the only sound (Apple's positional
    audio alone): the same on every attempt, but ours — a build that
    lost a decoder must still show on /status. Failed at once and
    refunded, counted as our failure (backend/worker.py)."""

    code = "no_decoder"


# Audio the mezz keeps exactly as recorded (-c:a copy): what the MP4
# muxer writes as a standard sample entry. AAC — every phone — stays bit
# for bit. Anything else (AMR, A-law / mu-law, unsigned 8-bit, DVD or
# Blu-ray PCM, ADPCM, WMA, Nellymoser, Speex, MP2, Vorbis, DTS, TrueHD,
# Apple's positional audio, MP3 below 16 kHz) the muxer refuses when it
# writes the header — the whole normalize failed — or stores as a non-
# standard entry: it becomes AAC.
_MEZZ_AUDIO_COPY = frozenset({
    "aac", "mp3", "ac3", "eac3", "alac", "flac", "opus",
    "pcm_s16le", "pcm_s16be", "pcm_s24le", "pcm_s24be",
    "pcm_s32le", "pcm_s32be", "pcm_f32le", "pcm_f32be",
    "pcm_f64le", "pcm_f64be",
})
# The proxy is what the browser plays: copied only what every browser
# decodes from MP4 (Chromium plays no AC-3, E-AC-3, ALAC or DTS — silent
# video, no error), the rest as AAC.
_PROXY_AUDIO_COPY = frozenset({"aac", "mp3"})
# The MP4 muxer refuses MP3 below this rate ("not standard").
_MP3_MIN_RATE = 16000
# AAC for audio that isn't copied: transparent for speech, as the burn's
# (the only other lossy pass).
_MEZZ_AAC = ("-c:a", "aac", "-b:a", "320k")
_PROXY_AAC = ("-c:a", "aac", "-b:a", "192k")
# A "default" stream's bonus in ffmpeg's own choice (fftools
# ffmpeg_mux_init.c map_auto_video / map_auto_audio). Its largest term,
# for a stream that had packets, is _has_packet.
_DEFAULT_BONUS = 5_000_000


@functools.lru_cache(maxsize=4)
def _codec_listing(ffmpeg: str) -> frozenset[str]:
    """_without_decoder, kept for the process' life — a complete listing
    only: one that failed raises (lru_cache keeps no call that raised),
    and the next pick asks again."""
    r = subprocess.run([ffmpeg, "-hide_banner", "-codecs"],
                       capture_output=True, text=True, timeout=30)
    names: set[str] = set()
    listing = False
    for line in (r.stdout or "").splitlines():
        parts = line.split()
        if parts and set(parts[0]) == {"-"}:
            listing = True     # the flags legend ends here
            continue
        # " ..V.L. evc   MPEG-5 EVC": no D (decode) flag
        if (listing and len(parts) >= 2 and len(parts[0]) == 6
                and parts[0][0] == "." and parts[0][2] in "VA"):
            names.add(parts[1])
    if r.returncode != 0 or not listing:
        raise RuntimeError(f"ffmpeg -codecs listed nothing (exit "
                           f"{r.returncode})")
    return frozenset(names)


def _without_decoder(ffmpeg: str) -> frozenset[str]:
    """Codec names the ffmpeg at `ffmpeg` knows but cannot decode (its
    -codecs list without the D flag: EVC, JPEG XS, LCEVC, Apple's
    positional audio, …); empty when it can't be asked. That empty
    answer isn't kept: kept, one listing that failed (out of processes,
    a timeout) made every later upload in such a codec fail the
    normalize — retried as ours until its attempts ran out."""
    try:
        return _codec_listing(ffmpeg)
    except (OSError, subprocess.SubprocessError, RuntimeError):
        return frozenset()


class _Picked(NamedTuple):
    """The normalize's streams (_pick_streams)."""
    video: str                # a -map specifier: "0:<index>" or "0:V:0"
    audio: int | None         # the audio stream's index, or none
    audio_codec: str | None   # its codec (ffprobe's name)
    audio_rate: int           # its sample rate (0: unknown)
    audio_channels: int       # its channels (0: unknown)
    # False: ffprobe couldn't read the file (_streams_for)
    probed: bool = True
    shape: float = 1.0        # the picture's pixels (pixel_shape)


# ffmpeg's words for a stream it has no decoder for (7 and later; 5 and
# 6 say "Decoder (codec X) not found for input stream"): the codec's
# name, "none" for one ffmpeg doesn't know at all.
_NO_DECODER = re.compile(r"no decoder found for: ([\w-]+)|"
                         r"Decoder \(codec ([\w-]+)\) not found")
# ffmpeg's words when it ran to its end and the stream gave no picture —
# the file's doing, the same on every attempt: nothing to map (an audio
# file, a moov without tracks), no packet that decodes (a TS cut after
# its tables), data it can't read.
_FF_NO_PICTURE = re.compile(
    r"matches no streams|Nothing was written into output file|"
    r"Invalid data found when processing input|"
    r"could not find codec parameters|"
    r"Error opening input files?: End of file")
# ffmpeg's words when it lacked a resource (memory, a thread, file
# handles, disk, I/O) or was told to stop — ours: the next attempt may
# well decode the same stream.
_FF_RESOURCE = re.compile(
    r"Resource temporarily unavailable|Cannot allocate memory|"
    r"Input/output error|No space left on device|Too many open files|"
    r"received signal|Immediate exit requested")
# ffmpeg's exit code after a signal it caught (SIGTERM, SIGINT): stopped,
# not finished.
_FF_EXIT_SIGNAL = 255


def _first_frame(input_path: str, spec: str) -> tuple[bool, str | None]:
    """Does the ffmpeg the normalize runs decode a picture from stream
    `spec` of `input_path`? (decoded, the codec ffmpeg said it has no
    decoder for — "none": a codec it doesn't know).

    "No" only when ffmpeg ran to its end and said why the stream gives
    no picture (no decoder, nothing to map, no packet that decodes, data
    it can't read) or produced none. Any other failure — killed, timed
    out, out of memory or threads (EAGAIN, ENOMEM), I/O, a signal, or a
    cause it didn't name — raises RuntimeError: ours, not the file's
    (_streams_for then maps ffmpeg's first streams, and a failing
    normalize is retried as ours)."""
    cmd = [get_ffmpeg_path(), "-hide_banner", "-v", "error", "-nostdin",
           *_threads(), *upload_input(input_path), "-map", spec,
           "-frames:v", "1", "-f", "framecrc", "-"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True,
                           errors="replace", timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        raise RuntimeError(f"ffmpeg first-frame check failed: "
                           f"{type(e).__name__}") from e
    if r.returncode < 0 or r.returncode == _FF_EXIT_SIGNAL:
        raise RuntimeError(f"ffmpeg first-frame check stopped "
                           f"(exit {r.returncode})")
    if any(ln and not ln.startswith("#")
           for ln in (r.stdout or "").splitlines()):
        # A picture, whatever the exit code: 69 is ffmpeg's verdict on
        # the packets before it (more than 2/3 failed to decode — a
        # stream that starts mid-GOP), and its errors name invalid data.
        return True, None
    err = r.stderr or ""
    if _FF_RESOURCE.search(err):
        raise RuntimeError(f"ffmpeg first-frame check failed (exit "
                           f"{r.returncode}): out of a resource")
    m = _NO_DECODER.search(err)
    if m:
        return False, m.group(1) or m.group(2)
    if r.returncode == 0 or _FF_NO_PICTURE.search(err):
        return False, None
    raise RuntimeError(f"ffmpeg first-frame check failed (exit "
                       f"{r.returncode})")


def _has_packet(input_path: str, spec: str) -> bool:
    """Does stream `spec` of `input_path` hold a packet? A track's header
    names its codec, size and channels whether or not the track holds a
    sample (a recorder that never wrote to it); ffmpeg's own choice
    ranks the streams that had packets first. True when ffmpeg can't
    tell (it failed, was stopped): the stream is taken as before, and
    the normalize says what's wrong."""
    cmd = [get_ffmpeg_path(), "-hide_banner", "-v", "error", "-nostdin",
           *upload_input(input_path), "-map", spec, "-c", "copy",
           # a packet before the first keyframe counts too
           "-copyinkf", "-frames", "1", "-f", "framecrc", "-"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True,
                           errors="replace", timeout=120)
    except (OSError, subprocess.SubprocessError):
        return True
    return r.returncode != 0 or any(
        ln and not ln.startswith("#") for ln in (r.stdout or "").splitlines())


# ── the streams as the normalize's ffmpeg numbers them ───────────────
# _pick_streams asks the system ffprobe (5.1 … 7.1 in production), the
# normalize runs imageio's ffmpeg (9): when the two number an input's
# streams differently, "-map 0:N" takes another stream than the one
# picked — without an error. Newer ffmpegs list HEIF image items (the
# tiles of a grid) as streams of their own, numbered first when the
# file's meta box comes before its moov (an animated AVIF, a HEIF
# sequence); older ffprobes don't see them. Every pick is checked
# against the encoding ffmpeg's own listing.

# "  Stream #0:2[0x1](und): Video: h264 (High) (avc1 / …), …, 640x360 …"
_FF_LISTED = re.compile(
    r"^[ \t]*Stream #0:(\d+)(?:\[(0x[0-9a-fA-F]+)\])?(?:\([^)\n]*\))?: "
    r"(Video|Audio|Subtitle|Data|Attachment): ([^\s,]+)([^\n]*)$", re.M)
_FF_SIZE = re.compile(r", (\d+)x(\d+)\b")
# "[SAR 1:1 DAR 16:9]", the codec's word, and ", SAR 4:3 DAR 64:27" after
# it where the container says something else: ffmpeg goes by the latter
_FF_SAR = re.compile(r"\bSAR (\d+:\d+) DAR ")
_FF_RATE = re.compile(r", (\d+) Hz\b")
# a codec name that says nothing (ffprobe's or ffmpeg's)
_UNNAMED = ("", "none", "unknown")


class _Listed(NamedTuple):
    """One stream of the encoding ffmpeg's listing."""
    kind: str                       # "video", "audio", …
    codec: str
    id: int | None                  # the container's id (track, PID)
    size: tuple[int, int] | None    # video
    rate: int | None                # audio
    shape: float = 1.0              # video: its pixels (pixel_shape)


def _ffmpeg_numbering(input_path: str) -> dict[int, _Listed] | None:
    """The streams the ffmpeg the normalize runs lists for `input_path`,
    by its own index; None when it lists none (it couldn't be asked,
    couldn't open the file) or an index twice — ffprobe's numbering
    stands then. Its dump of the upload is read here, never logged."""
    try:
        # errors="replace": the dump is the upload's bytes as they are
        # (an AVI's Latin-1 title)
        r = subprocess.run([get_ffmpeg_path(), "-hide_banner", "-nostdin",
                            *upload_input(input_path)], capture_output=True,
                           text=True, errors="replace", timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    out: dict[int, _Listed] = {}
    for m in _FF_LISTED.finditer(r.stderr or ""):
        index = int(m.group(1))
        if index in out:
            return None
        size = _FF_SIZE.search(m.group(5))
        rate = _FF_RATE.search(m.group(5))
        out[index] = _Listed(
            kind=m.group(3).lower(), codec=m.group(4),
            id=int(m.group(2), 16) if m.group(2) else None,
            size=(int(size.group(1)), int(size.group(2))) if size else None,
            rate=int(rate.group(1)) if rate else None,
            shape=pixel_shape(next(reversed(_FF_SAR.findall(m.group(5))),
                                   None)))
    return out or None


def _probe_id(st: dict) -> int | None:
    try:
        return int(str(st.get("id")), 16)
    except (TypeError, ValueError):
        return None


def _same_stream(st: dict, ff: _Listed, strict: bool = True) -> bool:
    """Is ffprobe's stream `st` the stream ffmpeg listed as `ff`? Same
    kind, and the same id where both have one; `strict`: also the same
    codec, picture size and sample rate where both name them."""
    if ff.kind != st.get("codec_type"):
        return False
    sid = _probe_id(st)
    if sid is not None and ff.id is not None and sid != ff.id:
        return False
    if not strict:
        return True
    name = str(st.get("codec_name") or "")
    if (name not in _UNNAMED and ff.codec not in _UNNAMED
            and name != ff.codec):
        return False
    if ff.kind == "video" and ff.size:
        w, h = int(st.get("width") or 0), int(st.get("height") or 0)
        if w and h and (w, h) != ff.size:
            return False
    if ff.kind == "audio" and ff.rate:
        rate = int(st.get("sample_rate") or 0)
        if rate and rate != ff.rate:
            return False
    return True


def _ffmpeg_index(st: dict, listed: dict[int, _Listed] | None) -> int | None:
    """The index the normalize's ffmpeg has for ffprobe's stream `st`:
    ffprobe's own when ffmpeg lists the same stream there (or listed
    nothing), else the one stream ffmpeg lists that is it; a codec
    renamed between the two (v410: rawvideo) still matches by kind and
    id at the same index. None: ffmpeg lists no such stream, or several."""
    index = int(st["index"])
    if listed is None:
        return index
    here = listed.get(index)
    if here is not None and _same_stream(st, here):
        return index
    same = [i for i, ff in listed.items() if _same_stream(st, ff)]
    if len(same) == 1:
        return same[0]
    if here is not None and not same and _same_stream(st, here,
                                                      strict=False):
        return index
    return None


def _pick_streams(input_path: str) -> _Picked:
    """The streams the normalize maps.

    Video: the one ffmpeg would pick (the most pixels, a "default" one
    first, ties to the lower index) among those it can decode — never an
    attached picture (cover art), a timed thumbnail or a dependent
    stream (a tile of an image grid), nor a codec this ffmpeg knows to
    have no decoder, nor a track without a packet (_has_packet). One
    whose codec or size the (older) ffprobe can't tell — Samsung's APV,
    "unknown" to ffprobe up to 7.1, a TS that starts mid-GOP, or a
    stream that never had a packet — is taken only once ffmpeg decoded
    a picture of it; when ffprobe sees no video at all, ffmpeg's first
    one (0:V:0) is tried the same way.

    Audio: the one ffmpeg would pick (a "default" one first, then the
    most channels) among those with a packet that it can decode or the
    MP4 keeps as they are — never one of neither kind (Apple's
    positional audio next to the AAC of an iPhone recording). Sound
    only of that kind fails here: the mezz would have none, and the
    analysis would say the video has no audio track.

    Indexes are the normalize's ffmpeg's (_ffmpeg_index): a stream it
    doesn't list is never picked.

    Raises UnusableMediaError (or a subclass) when the file is of another
    kind (UPLOAD_FORMATS), its picture is larger than what is taken
    (backend/length_cap.py), no video decodes or the only sound doesn't,
    and RuntimeError when ffprobe can't read the file at all."""
    r = subprocess.run(
        [get_ffprobe_path(), "-v", "error",
         "-show_entries",
         f"stream=index,id,codec_name,channels,sample_rate,"
         f"{length_cap.STREAM_FIELDS}:stream_disposition",
         "-of", "json", *upload_input(input_path)],
        capture_output=True, text=True, timeout=60,
    )
    streams = length_cap.streams_of(r)
    picture = length_cap.picture_of(streams)
    if picture is not None and picture.too_large:
        raise PictureTooLargeError(
            "ffmpeg orientation-normalize: more pixels than are taken")
    if r.returncode != 0:
        kind = other_format(r.stderr)
        if is_sound_format(kind):
            raise NoVideoError(
                "ffmpeg orientation-normalize: a file of sound alone")
        if kind:
            raise UnusableMediaError(
                "ffmpeg orientation-normalize: not a video file")
        raise RuntimeError(f"ffprobe failed (exit {r.returncode})")
    no_decoder = _without_decoder(get_ffmpeg_path())
    listed = _ffmpeg_numbering(input_path)
    # (score, -index, ffmpeg's index, sure: ffprobe knows its codec and
    # size) / (score, -index, ffmpeg's index, stream)
    video: list[tuple[int, int, int, bool]] = []
    audio: list[tuple[int, int, int, dict]] = []
    undecodable: list[str] = []
    # sound the normalize can't use: a codec this ffmpeg can't decode
    # or one ffprobe doesn't name — its name (ffmpeg's, if ffprobe has
    # none)
    mute: list[str] = []
    # a picture stream exists, decodable or not (else: an audio file)
    pictures = False
    for st in streams or []:
        disp = st.get("disposition") or {}
        name = str(st.get("codec_name") or "")
        known = name not in _UNNAMED
        bonus = _DEFAULT_BONUS if disp.get("default") else 0
        kind = st.get("codec_type")
        if kind == "video":
            if (disp.get("attached_pic") or disp.get("timed_thumbnails")
                    or disp.get("dependent")):
                continue
            pictures = True
            if name in no_decoder:
                undecodable.append(name)
                continue
            index = _ffmpeg_index(st, listed)
            if index is None:
                continue
            pixels = int(st.get("width") or 0) * int(st.get("height") or 0)
            video.append((pixels + bonus, -index, index,
                          known and pixels > 0))
        elif kind == "audio":
            channels = int(st.get("channels") or 0)
            # no channels: a stream that never had a packet (ffmpeg's
            # own choice passes it over too)
            if channels <= 0:
                continue
            index = _ffmpeg_index(st, listed)
            if (known and name not in no_decoder) or name in _MEZZ_AUDIO_COPY:
                if index is not None:
                    audio.append((channels + bonus, -index, index, st))
                continue
            if not known and listed is not None and index is not None:
                name = listed[index].codec      # ffmpeg's name for it
            mute.append(name)
    spec = None
    candidates = [(f"0:{index}", sure) for _s, _i, index, sure
                  in sorted(video, key=lambda c: c[:2], reverse=True)]
    if not candidates and not undecodable:
        candidates = [("0:V:0", False)]
    for cand, sure in candidates:
        decoded, missing = ((_has_packet(input_path, cand), None) if sure
                            else _first_frame(input_path, cand))
        if decoded:
            spec = cand
            break
        pictures = pictures or missing is not None
        if missing and missing != "none":
            undecodable.append(missing)
    if spec is None:
        if undecodable:
            raise NoDecoderError(
                f"ffmpeg orientation-normalize: this ffmpeg has no "
                f"decoder for the video codec {undecodable[0]}")
        if audio and not pictures:
            raise NoVideoError(
                "ffmpeg orientation-normalize: no video stream, only audio")
        raise UnusableMediaError(
            "ffmpeg orientation-normalize: no video stream ffmpeg can "
            "decode")
    picked = ((listed or {}).get(int(spec[2:])) if spec[2:].isdigit()
              else None)
    shape = picked.shape if picked else 1.0
    for _score, _i, index, a in sorted(audio, key=lambda c: c[:2],
                                       reverse=True):
        if _has_packet(input_path, f"0:{index}"):
            return _Picked(video=spec, audio=index,
                           audio_codec=str(a.get("codec_name") or "") or None,
                           audio_rate=int(a.get("sample_rate") or 0),
                           audio_channels=int(a.get("channels") or 0),
                           shape=shape)
    # No sound to map. Sound in a codec ffmpeg can't decode or doesn't
    # know is the same on every attempt: failed here, not as "no audio
    # track" after the transcription — ours when ffmpeg knows the codec
    # (as for the picture). (No "no audio stream" in the message: that
    # is errors.NO_AUDIO_TEXTS, job code no_audio.)
    lost = [n for n in mute if n in no_decoder]
    if lost:
        raise NoDecoderError(
            f"ffmpeg orientation-normalize: this ffmpeg has no decoder "
            f"for the audio codec {lost[0]}")
    if mute:
        raise UnusableMediaError(
            "ffmpeg orientation-normalize: the only sound is in an "
            "unknown codec")
    return _Picked(spec, None, None, 0, 0, shape=shape)


def _streams_for(input_path: str) -> _Picked:
    """_pick_streams; when ffprobe can't read the file, ffmpeg's first
    picture and first sound (`probed` False: the normalize makes the
    sound AAC, its codec unknown). UnusableMediaError passes."""
    try:
        return _pick_streams(input_path)
    except UnusableMediaError:
        raise
    except Exception as e:
        print(f"[normalize] stream probe failed ({type(e).__name__}), "
              "mapping the first streams", flush=True)
        return _Picked("0:V:0", None, None, 0, 0, probed=False)


def _audio_args(codec: str | None, rate: int, keep: frozenset[str],
                aac: tuple[str, ...], channels: int = 0) -> list[str]:
    """-c:a copy for a codec in `keep` (MP3 from 16 kHz), else `aac`
    with the channel count named: ffmpeg 9's AAC encoder refuses a
    layout without an order (Speex decodes to "1 channels"); -ac N makes
    it the standard one (mono, stereo, … 7.1; more than 8: stereo)."""
    if codec in keep and (codec != "mp3" or rate >= _MP3_MIN_RATE):
        return ["-c:a", "copy"]
    if channels <= 0:
        return list(aac)
    return [*aac, "-ac", str(channels if channels <= 8 else 2)]


# ── the normalize's progress ─────────────────────────────────────────
# The normalize is the longest step of a big upload (a 60-min 4K 60 fps
# HDR take: over an hour of encoding) and used to run without a word:
# the percent stood at 3, and on Modal the stuck rule (executor_modal.
# stuck_limit: nothing reported for half the deadline) gave a long but
# healthy normalize up. Run with -progress, ffmpeg says how far its
# output got (a block every 0.5 s); that time is passed on at most every
# _PROGRESS_EVERY_S — its readers write at most once a second each
# (worker.ProgressWriter, modal_analyze.Channel) — and only when it moved
# on: an encode that hangs still reports nothing, and the stuck rule
# still sees it.
_PROGRESS_EVERY_S = 1.0
# "out_time=00:01:02.500000" (N/A before the first frame; a negative
# time is never matched)
_OUT_TIME = re.compile(r"^(\d+):(\d{1,2}):(\d{1,2}(?:\.\d+)?)$")


def _progress_seconds(line: str) -> float | None:
    """The output time of one line of ffmpeg's -progress report, in
    seconds: out_time_us, out_time_ms (microseconds as well, an old
    misnomer) or out_time; None for any other line, N/A, or a time
    before the start."""
    key, sep, value = line.strip().partition("=")
    if not sep:
        return None
    value = value.strip()
    if key in ("out_time_us", "out_time_ms"):
        try:
            us = int(value)
        except ValueError:
            return None
        return us / 1e6 if us >= 0 else None
    if key == "out_time":
        m = _OUT_TIME.match(value)
        if m:
            return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
    return None


def _run_reporting(cmd: list[str], on_time: Callable[[float], None],
                   every_s: float | None = None
                   ) -> subprocess.CompletedProcess:
    """subprocess.run(cmd, capture_output=True, text=True) for an ffmpeg
    call that writes its media to files, reporting its progress: run
    with `-progress pipe:1`, on_time(seconds of output written) is called
    from this thread every `every_s` (_PROGRESS_EVERY_S) while that time
    moved on since the last call — never for a time no later than the
    one before. Its pipes are read by threads of their own, so a slow
    on_time never holds ffmpeg up. Whatever on_time raises (the disk
    guard's stop) and anything raised here meanwhile (Modal cancelling
    the call) kills ffmpeg, then passes on — as subprocess.run does."""
    every = _PROGRESS_EVERY_S if every_s is None else max(0.01, every_s)
    argv = [cmd[0], "-progress", "pipe:1", *cmd[1:]]
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    latest = [-1.0]
    err: list[bytes] = []

    def read_progress() -> None:
        for raw in proc.stdout:
            t = _progress_seconds(raw.decode("ascii", "replace"))
            if t is not None and t > latest[0]:
                latest[0] = t

    readers = [threading.Thread(target=read_progress, daemon=True,
                                name="ffmpeg-progress"),
               threading.Thread(target=lambda: err.append(proc.stderr.read()),
                                daemon=True, name="ffmpeg-stderr")]
    for r in readers:
        r.start()
    try:
        told = -1.0
        while True:
            try:
                proc.wait(timeout=every)
                break
            except subprocess.TimeoutExpired:
                pass
            t = latest[0]
            if t > told:
                told = t
                on_time(t)
    except BaseException:
        proc.kill()
        proc.wait()
        raise
    finally:
        for r in readers:
            r.join(timeout=10)
        for pipe in (proc.stdout, proc.stderr):
            with contextlib.suppress(Exception):
                pipe.close()
    return subprocess.CompletedProcess(
        argv, proc.returncode, "", b"".join(err).decode(errors="replace"))


def _normalize_vf(scale_filter: str, is_hdr: bool, to_tv: str) -> str:
    """The normalize's video filter: the resize (`scale_filter`), an HDR
    upload's tonemap (_HDR_TONEMAP_CHAIN) after it, then `to_tv`.

    Resize first: the tonemap turns every pixel into linear float RGB and
    back, and a 4K upload has 4 x the pixels of its 1080p mezz. It used
    to run at full size, before the resize: a 4K 60 fps HLG take (the
    cost test's iphone4k60loop) took 13.7 CPU-s per video second, now
    8.9 (-35 %, 1.56 x faster; ffmpeg 9, 4 cores). The resize works on
    the upload's own 10-bit HLG / PQ signal instead of the tonemap's SDR
    one: SSIM 0.989 against the mezz before, the frames and their times
    the same (one filter per frame, the rate set at the output).

    The tonemap's float RGB still goes to YUV through swscale, as it did
    in the resize after it (format=gbrpf32le): swscale clips a colour
    outside BT.709 (a saturated BT.2020 green) to the gamut first, where
    zscale's own YUV keeps it as codes out of range — another picture
    (that take: mean Y 5 levels higher, SSIM 0.979)."""
    if is_hdr:
        return (f"{scale_filter},{_HDR_TONEMAP_CHAIN},format=gbrpf32le,"
                f"{to_tv}")
    return f"{scale_filter},{to_tv}"


# How much of the length in an upload's header has to be missing from its
# video before we say so: rounded headers, a held last frame and a sound
# track that ends a little earlier stay below.
_MISSING_END_S = 2.0
_MISSING_END_SHARE = 0.05


def end_is_missing(header_s: float, made_s: float,
                   max_seconds: float | None = None) -> bool:
    """Does the upload hold clearly less video than its header promises? A
    film copied only in part, with the header at its start, reads like a
    whole one: ffmpeg stops at the last frame there is, without an error.
    `made_s`: the normalized file's length; `max_seconds`: where we cut it
    ourselves (_max_seconds in analyze_only). False when a length is
    unknown (0)."""
    if header_s <= 0 or made_s <= 0:
        return False
    expected = min(header_s, max_seconds) if max_seconds else header_s
    return expected - made_s > max(_MISSING_END_S, _MISSING_END_SHARE * expected)


def _promised_seconds(path: str) -> float:
    """The length an upload's header gives (0: none). Matroska's counts
    from 0 to the last moment, also for a film that starts later (a part
    of a longer recording): its start is taken off."""
    r = subprocess.run(
        [get_ffprobe_path(), "-v", "error", "-show_entries",
         "format=format_name,start_time,duration", "-of", "json",
         *upload_input(path)],
        capture_output=True, text=True, timeout=30)
    try:
        fmt = json.loads(r.stdout or "{}").get("format") or {}
        seconds = float(fmt.get("duration") or 0)
        if "matroska" in str(fmt.get("format_name")):
            seconds -= max(0.0, float(fmt.get("start_time") or 0))
        return seconds
    except (ValueError, TypeError):
        return 0.0


def _ends_early(input_path: str, normalized_path: str,
                max_seconds: float | None) -> bool:
    """end_is_missing of the two files; a note never fails an analysis."""
    try:
        return end_is_missing(_promised_seconds(input_path),
                              _media_duration(normalized_path), max_seconds)
    except (OSError, subprocess.SubprocessError):
        return False


def _expected_seconds(input_path: str, max_seconds: float | None
                      ) -> float | None:
    """How long the normalize's output will be: the upload's header
    duration, at most `max_seconds`; None when that is unknown."""
    try:
        seconds = _media_duration(input_path)
    except Exception:
        seconds = 0.0
    if max_seconds:
        seconds = min(seconds, max_seconds) if seconds > 0 else max_seconds
    return seconds if seconds > 0 else None


def _normalize_orientation(
    input_path: str,
    output_path: str,
    max_side: int = 1920,
    max_seconds: float | None = None,
    proxy_path: str | None = None,
    cfr_rate: str | None = None,
    streams: _Picked | None = None,
    progress: Callable[[float | None], None] | None = None,
) -> bool:
    """Re-encode the upload with rotation baked in; its AAC (and every
    audio the MP4 holds as it is) copied bit for bit, any other audio as
    AAC.

    `progress`: called with the share of the output written so far
    (0..1; None when the upload's length is unknown) at most every
    _PROGRESS_EVERY_S while the encode moves on (_run_reporting). What it
    raises stops the encode and passes on. A pass that failed and runs
    again (the plain one after normalize+proxy) counts from 0 again.

    `max_seconds` cuts the output there (everything downstream works on
    this file); see _max_seconds in analyze_only.

    `proxy_path`: also write the 720p editor proxy (PROXY_NAME) from the
    same decode — a `split` of the filtered video into a second output.
    Of a video faster than 30 fps every n-th frame (proxy_step), taken
    from the normalized video itself: ffmpeg decodes what it has just
    encoded (a loopback decoder, -dec), so frame k is that file's frame
    k * n whatever the upload's timing; an upload that may be faster and
    has no `cfr_rate` gets none here (False: _make_proxy asks the
    finished file for its rate).
    Returns True when the proxy was written. The proxy is optional: if
    the combined call fails, the plain normalize runs again on its own
    (returns False), so a proxy problem can never fail an analysis.

    `cfr_rate` (web jobs, UT3 / review C8): also make the video
    constant frame rate at that rate (an ffmpeg rate like "30000/1001",
    see cfr_rate_of) — phone recordings are often VFR, and the v2 render
    snaps cuts to the mezz's frame grid.
    None (the default) keeps the source's timing as before: constant at
    the stream's own rate (r_frame_rate), every frame at its time, a
    held frame repeated (_CFR_OWN_RATE).

    `streams`: what _streams_for(input_path) says (analyze_only asks
    once for the audio pre-check too); None asks here. Both passes map
    them explicitly — one video, at most one audio, nothing else (no
    subtitles, data, cover art or chapters) — never ffmpeg's own
    choice. A file without a usable picture raises UnusableMediaError
    (_pick_streams).

    Video is re-encoded without -noautorotate so rotation metadata
    (iPhone/most mobile cams) is baked into pixels. MoviePy ignores the
    rotation tag, which is why portrait phone uploads used to come out
    landscape. No audio filter runs here (no afftdn, no loudnorm); the
    loudness is only measured (backend/audio_analysis.py) for the v2
    render.

    Uses libx264 because bundled imageio_ffmpeg's videotoolbox is broken.
    """
    # AUDIO: bit-perfect passthrough via -c:a copy for AAC (every phone)
    # and the rest the MP4 holds as it is (_MEZZ_AUDIO_COPY). Prior
    # 'anull filter + AAC 192k re-encode' still lost quality on quiet
    # iPhone audio — audible as hollow/squeaky artifacts when user
    # played back with volume boosted. Skipping the normalize re-encode
    # entirely means the burn step is the ONLY lossy AAC pass, and at
    # 320k that's transparent for speech. Audio the MP4 can't hold (AMR,
    # A-law, WMA, …) is AAC 320k here: copied, it failed the normalize.
    if streams is None:
        streams = _streams_for(input_path)
    # Cap longest side at `max_side`: 1920, 1080p (no upload is analysed
    # larger), also a square one's. Pixels that aren't square are made so
    # here, once: the mezz is what everything after it goes by.
    scale_filter = (scale_to_fit(max_side) if streams.shape == 1
                    else square_to_fit(max_side))

    # HDR → SDR tonemap. iPhone videos (Dolby Vision / HLG) will clip to
    # pure white without this, because the 8-bit yuv420p output truncates
    # anything above SDR peak. Detect via ffprobe; skip on SDR input to
    # avoid unnecessary color-space round-trip on already-Rec709 content.
    is_hdr = _probe_hdr(input_path)
    # Then limited-range BT.709 (src/ffmpeg_utils.py), after the resize
    # (fewer pixels): an upload as tagged, an untagged one as a player
    # reads it. The tonemap's output is limited BT.709 already, on 7 and 9
    # alike: only tagged (TO_BT709_TV there measured 0.71 mean RGB from
    # the tonemap's own RGB where it gives 0.66).
    to_tv = (f"format=yuv420p,{BT709_TV_TAGS}" if is_hdr
             else to_bt709_tv(source_colors(input_path, upload=True)))
    vf = _normalize_vf(scale_filter, is_hdr, to_tv)
    cut = ["-t", f"{max_seconds:.3f}"] if max_seconds else []
    cfr = ["-fps_mode", "cfr", "-r", cfr_rate] if cfr_rate else _CFR_OWN_RATE
    if cfr_rate:
        # The frame nearest to each moment of the new rate. -fps_mode cfr
        # alone repeats or drops one only once it is more than a frame
        # off: a phone's wobbling recording ran up to 50 ms behind its
        # sound (the lips, the owner's report of Dec 28), now at most
        # half a frame either way. It still fills a late first frame.
        vf += f",fps=fps={cfr_rate}:round=near"

    step = 1
    if proxy_path and cfr_rate:
        step = proxy_step(_rate(cfr_rate))
    elif proxy_path and proxy_step(
            _video_rates(input_path)[1] or _MAX_REAL_FPS) > 1:
        proxy_path = None

    if progress is None:
        def run(cmd: list[str]) -> subprocess.CompletedProcess:
            return subprocess.run(cmd, capture_output=True, text=True)
    else:
        total = _expected_seconds(input_path, max_seconds)

        def on_time(t: float) -> None:
            progress(min(1.0, t / total) if total else None)

        def run(cmd: list[str]) -> subprocess.CompletedProcess:
            return _run_reporting(cmd, on_time)

    if streams.probed:
        v_in = streams.video
        a_map = (["-map", f"0:{streams.audio}"]
                 if streams.audio is not None else [])
        main_audio = _audio_args(streams.audio_codec, streams.audio_rate,
                                 _MEZZ_AUDIO_COPY, _MEZZ_AAC,
                                 streams.audio_channels) if a_map else []
        proxy_audio = _audio_args(streams.audio_codec, streams.audio_rate,
                                  _PROXY_AUDIO_COPY, _PROXY_AAC,
                                  streams.audio_channels) if a_map else []
    else:
        # ffprobe couldn't read it: ffmpeg's first picture and first
        # sound, the sound as AAC (its codec is unknown here).
        v_in, a_map = "0:V:0", ["-map", "0:a:0?"]
        main_audio, proxy_audio = list(_MEZZ_AAC), list(_PROXY_AAC)

    # -v error: stderr (the failure's message, job.error) holds ffmpeg's
    # errors only — not its dump of the upload (title, GPS position, …).
    head = [get_ffmpeg_path(), "-hide_banner", "-v", "error", "-y",
            *_threads(), *upload_input(input_path)]
    main_out = [
        # 'fast' preset + crf 18 — the normalized file is re-encoded
        # during burn, so investing extra encode time here pays off in
        # the final quality. Fast (~40% slower than veryfast) still
        # fits Railway's CPU budget for typical 60-90s videos, and
        # crf 18 is visually near-lossless as a source for the burn.
        "-c:v", "libx264", "-preset", "fast", "-crf", "18",
        *_threads(),
        # Force a keyframe every ~1s. The web editor plays this file
        # directly and seeks over cut regions; sparse keyframes
        # (libx264's default ~10s) made the browser buffer for
        # hundreds of ms at every hop → visibly frozen playback.
        "-g", "30", "-keyint_min", "30", "-sc_threshold", "0",
        # Tagged BT.709 SDR, limited range (players don't re-interpret
        # our tonemapped pixels as still-HDR).
        *BT709_TV_ARGS,
        *cfr,
        # Bit-perfect audio passthrough where the MP4 takes the stream
        # as it is (AAC: unchanged, no re-encode, no quality loss).
        *main_audio,
        *cut,
        # Nothing of the upload's own: no chapters, no tags — its title,
        # comment, GPS position, device — which every later reader of
        # the mezz would carry on (MoviePy's errors quote ffmpeg's dump
        # of it into job.error and Sentry).
        "-map_chapters", "-1", "-map_metadata", "-1",
        "-movflags", "+faststart",
        output_path,
    ]

    if proxy_path:
        # Written under a temp name and renamed when complete, so a
        # half-written proxy is never picked up by preview_source().
        tmp_proxy = str(Path(proxy_path).with_suffix(".tmp.mp4"))
        if step > 1:
            every, timing = _every_nth(step)
            first = [
                "-map", v_in, *a_map, "-vf", vf, *main_out,
                *_threads(), "-dec", "0:0",
                "-filter_complex",
                f"[dec:0]{every},{_PROXY_SCALE}[proxy]",
            ]
        else:
            first = [
                "-filter_complex",
                f"[{v_in}]{vf},split=2[main][proxy_in];"
                f"[proxy_in]{_PROXY_SCALE}[proxy]",
                "-map", "[main]", *a_map,
                *main_out,
            ]
            timing = cfr
        cmd = [
            *head,
            *first,
            "-map", "[proxy]", *a_map,
            *_proxy_video_args(),
            *timing,
            *proxy_audio,
            *cut,
            "-map_chapters", "-1", "-map_metadata", "-1",
            "-movflags", "+faststart",
            tmp_proxy,
        ]
        result = run(cmd)
        if result.returncode == 0 and Path(tmp_proxy).is_file():
            os.replace(tmp_proxy, proxy_path)
            return True
        Path(tmp_proxy).unlink(missing_ok=True)
        tail = result.stderr[-800:] if result.stderr else "(no stderr)"
        if "No space left on device" in tail:
            raise RuntimeError(
                f"ffmpeg orientation-normalize failed (hdr={is_hdr}):\n{tail}"
            )
        print(f"[normalize] retrying without proxy: normalize+proxy "
              f"failed (exit {result.returncode}) ffmpeg: "
              f"{ffmpeg_cause(result.stderr)}", flush=True)

    cmd = [*head, "-map", v_in, *a_map, "-vf", vf, *main_out]
    result = run(cmd)
    if result.returncode != 0:
        if undecoded_size(result.stderr):
            # (ffprobe couldn't read it, or it grows on the way.)
            raise PictureTooLargeError(
                "ffmpeg orientation-normalize: more pixels than are taken")
        tail = result.stderr[-800:] if result.stderr else "(no stderr)"
        raise RuntimeError(
            f"ffmpeg orientation-normalize failed (hdr={is_hdr}):\n{tail}"
        )
    return False


# Frame rates a web mezz is made constant at (review C8): the probed rate
# snaps to the nearest.
CFR_RATES: list[tuple[str, float]] = [
    ("24000/1001", 24000 / 1001), ("24", 24.0), ("25", 25.0),
    ("30000/1001", 30000 / 1001), ("30", 30.0), ("50", 50.0),
    ("60000/1001", 60000 / 1001), ("60", 60.0),
]


def _rate(value: Any) -> float | None:
    """"30000/1001" → 29.97; None for 0/0, junk."""
    try:
        num, _, den = str(value or "").partition("/")
        r = float(num) / float(den or 1)
    except (ValueError, ZeroDivisionError):
        return None
    return r if math.isfinite(r) and r > 0 else None


def _video_rates(path: str) -> tuple[float | None, float | None]:
    """(avg_frame_rate, r_frame_rate) of the video stream ffmpeg picks
    (cover art excluded); (None, None) when ffprobe can't tell."""
    try:
        r = subprocess.run(
            [get_ffprobe_path(), "-v", "error", "-select_streams", "V",
             "-show_entries", "stream=avg_frame_rate,r_frame_rate",
             "-of", "json", *upload_input(path)],
            capture_output=True, text=True, timeout=30)
        streams = json.loads(r.stdout or "{}").get("streams") or []
    except Exception:
        return None, None
    if not streams:
        return None, None
    return _rate(streams[0].get("avg_frame_rate")), _rate(streams[0].get("r_frame_rate"))


# Below this a source (a still-image podcast, a screen capture) keeps its
# own timing: forcing it up to 24 fps would only multiply its frames.
CFR_MIN_FPS = 20.0
# r_frame_rate above this is a timebase artefact (phones report 600 or
# 90000), not a frame rate.
_MAX_REAL_FPS = 120.0
# Average and real rate further apart than this: bursty VFR (a screen
# recording at r=60 averaging 25) — not snapped, it would look choppy.
_RATE_SPREAD = 0.2


def cfr_rate_of(path: str) -> tuple[str, float] | None:
    """The constant rate a web mezz of `path` gets: its average frame
    rate snapped to 23.976/24/25/29.97/30/50/59.94/60 (ffmpeg rate text,
    fps) — phone video, whose rate wobbles around a nominal one. None
    (keep the source's timing, as before UT3) when the rate can't be
    trusted: unknown, below CFR_MIN_FPS, or an average far from the real
    rate."""
    avg, real = _video_rates(path)
    if real is not None and real > _MAX_REAL_FPS:
        real = None
    if avg and real and abs(avg - real) / real > _RATE_SPREAD:
        return None
    fps = avg or real
    if not fps or fps < CFR_MIN_FPS:
        return None
    return min(CFR_RATES, key=lambda r: abs(r[1] - fps))


def _proxy_fps(proxy_path: str, mezz_fps: float | None) -> float | None:
    """The rate of the proxy next to a mezz of `mezz_fps`: that, or the
    n-th part of it (proxy_step), whichever the file has. None without a
    proxy, or when either rate isn't known."""
    if not mezz_fps or not Path(proxy_path).is_file():
        return None
    avg, real = _video_rates(proxy_path)
    fps = real or avg
    return mezz_fps / max(1, round(mezz_fps / fps)) if fps else None


def _is_cfr(path: str, fps: float) -> bool:
    """Is `path` constant `fps`? (average and real rate agree with it)"""
    avg, real = _video_rates(path)
    return bool(avg and real and abs(avg - fps) / fps < 0.005
                and abs(real - fps) / fps < 0.005)


def _first_audio(path: str) -> tuple[str | None, int, int]:
    """(codec, sample rate, channels) of the first audio stream of one
    of our own files; (None, 0, 0) when there is none or ffprobe can't
    tell."""
    try:
        r = subprocess.run(
            [get_ffprobe_path(), "-v", "error", "-select_streams", "a:0",
             "-show_entries", "stream=codec_name,sample_rate,channels",
             "-of", "json", path],
            capture_output=True, text=True, timeout=30)
        st = (json.loads(r.stdout or "{}").get("streams") or [{}])[0]
        return (st.get("codec_name") or None, int(st.get("sample_rate") or 0),
                int(st.get("channels") or 0))
    except Exception:
        return None, 0, 0


def _make_proxy(source_path: str, proxy_path: str) -> bool:
    """Write the 720p editor proxy of `source_path` in a pass of its own
    (SmartCam output, or a normalize that couldn't produce it). Returns
    False — and leaves no proxy behind — on failure; previews then fall
    back to the full-size file. Its audio as the browser plays it: the
    mezz's copied when every browser decodes it (_PROXY_AUDIO_COPY),
    else AAC. A source faster than 30 fps: every n-th frame of it
    (proxy_step)."""
    tmp_proxy = str(Path(proxy_path).with_suffix(".tmp.mp4"))
    step = proxy_step(_video_rates(source_path)[1])
    scale, timing = _PROXY_SCALE, _CFR_OWN_RATE
    if step > 1:
        every, timing = _every_nth(step)
        scale = f"{every},{scale}"
    codec, rate, channels = _first_audio(source_path)
    cmd = [
        get_ffmpeg_path(), "-hide_banner", "-v", "error", "-y",
        *_threads(),
        "-i", source_path,
        "-map", "0:V:0", "-map", "0:a:0?",
        "-vf", f"{scale},{_to_tv(source_path)}",
        *_proxy_video_args(),
        *timing,
        *_audio_args(codec, rate, _PROXY_AUDIO_COPY, _PROXY_AAC, channels),
        "-map_chapters", "-1", "-map_metadata", "-1",
        "-movflags", "+faststart",
        tmp_proxy,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode == 0 and Path(tmp_proxy).is_file():
        os.replace(tmp_proxy, proxy_path)
        return True
    Path(tmp_proxy).unlink(missing_ok=True)
    Path(proxy_path).unlink(missing_ok=True)
    print(f"[proxy] previews use the full file: encode failed (exit "
          f"{result.returncode}) ffmpeg: {ffmpeg_cause(result.stderr)}",
          flush=True)
    return False


# ── Filmstrip (UX7b): the timeline's thumbnails ─────────────────────
# One JPEG sprite of n tiles side by side (tile=n x 1), each FILMSTRIP_
# TILE_H px high, tile i showing the frame at i * interval s of the
# source (seconds = mezz seconds). n <= FILMSTRIP_MAX_TILES: a longer
# video gets a longer interval. Stored as jobs/{id}/filmstrip.jpg with
# Job.filmstrip_meta {n, interval, tileW, tileH}; GET /jobs/{id}/filmstrip.
FILMSTRIP_NAME = "filmstrip.jpg"
FILMSTRIP_MAX_TILES = 200
FILMSTRIP_TILE_H = 90
# One tile a second at most (the proxy's keyframe spacing: only
# keyframes are decoded, see make_filmstrip).
FILMSTRIP_MIN_INTERVAL_S = 1.0
# Wider frames are cropped to this (n x tileW stays under JPEG's 65535).
_FILMSTRIP_MAX_TILE_W = 320
_FILMSTRIP_TIMEOUT_S = 300


def filmstrip_plan(duration: float) -> tuple[int, float]:
    """(n tiles, interval s) for a video of `duration` s: one tile per
    FILMSTRIP_MIN_INTERVAL_S, the interval stretched (to the next 0.01 s)
    so that n <= FILMSTRIP_MAX_TILES."""
    d = max(float(duration or 0.0), 0.0)
    interval = max(FILMSTRIP_MIN_INTERVAL_S,
                   math.ceil(d / FILMSTRIP_MAX_TILES * 100 - 1e-9) / 100)
    n = max(1, min(FILMSTRIP_MAX_TILES, math.ceil(d / interval - 1e-6)))
    return n, interval


def _media_duration(path: str) -> float:
    r = subprocess.run(
        [get_ffprobe_path(), "-v", "error", "-show_entries",
         "format=duration", "-of", "default=nw=1:nk=1",
         *upload_input(path)],
        capture_output=True, text=True, timeout=30)
    try:
        return float((r.stdout or "").strip())
    except ValueError:
        return 0.0


def _image_size(path: str) -> tuple[int, int]:
    r = subprocess.run(
        [get_ffprobe_path(), "-v", "error", "-show_entries",
         "stream=width,height", "-of", "csv=p=0:s=x", path],
        capture_output=True, text=True, timeout=30)
    w, _, h = (r.stdout or "").strip().partition("x")
    return int(w), int(h)


def make_filmstrip(source_path: str, out_path: str,
                   duration: float | None = None) -> dict[str, Any] | None:
    """Write the filmstrip sprite of `source_path` (the 720p proxy, else
    the mezz) to `out_path` — `ffmpeg -vf fps=1/N,scale=-2:90,tile=Kx1` —
    and return its meta {n, interval, tileW, tileH}. Best effort: None
    (and no file left) on any failure, never raises — nothing depends on
    the filmstrip.

    Only keyframes are decoded (-skip_frame nokey): the proxy and the
    mezz have a keyframe every second (or more often), so tile i shows a
    frame within a second of i * interval, for a fraction of the decode
    (every frame is decoded when that gives no picture)."""
    out = Path(out_path)
    tmp = out.with_name(out.stem + ".tmp" + out.suffix)
    try:
        d = float(duration or 0.0) or _media_duration(source_path)
        if d <= 0:
            raise ValueError("unknown duration")
        n, interval = filmstrip_plan(d)
        vf = (f"fps=fps=1/{interval:g},"
              f"scale=-2:{FILMSTRIP_TILE_H},"
              f"crop=w='min(iw,{_FILMSTRIP_MAX_TILE_W})':h=ih,setsar=1,"
              f"tile={n}x1")
        for skip in (["-skip_frame", "nokey"], []):
            # keyframes only; every frame when that gave no picture (a
            # source with almost no keyframes: not ours)
            tmp.unlink(missing_ok=True)
            cmd = [get_ffmpeg_path(), "-v", "error", "-y", *_threads(),
                   *skip, "-i", source_path,
                   "-map", "0:V:0", "-an", "-sn", "-dn",
                   "-vf", vf, "-frames:v", "1", "-q:v", "5",
                   "-f", "image2", "-update", "1", str(tmp)]
            r = subprocess.run(cmd, capture_output=True, text=True,
                               timeout=_FILMSTRIP_TIMEOUT_S)
            if r.returncode == 0 and tmp.is_file() and tmp.stat().st_size:
                break
        else:
            raise RuntimeError(f"ffmpeg exited {r.returncode}: "
                               f"{(r.stderr or '')[-300:]}")
        w, h = _image_size(str(tmp))
        tile_w = w // n
        if tile_w <= 0 or h <= 0:
            raise RuntimeError(f"unexpected sprite size {w}x{h} for {n}")
        os.replace(tmp, out)
        return {"n": n, "interval": interval, "tileW": tile_w, "tileH": h}
    except Exception as e:
        tmp.unlink(missing_ok=True)
        out.unlink(missing_ok=True)
        print(f"[filmstrip] not made: {type(e).__name__}: {e}", flush=True)
        return None


# A segment may start this much before its predecessor ends (float
# noise in editor values) and still count as "in order".
_ORDER_SLACK_S = 0.1


def _ascending_runs(
    segments: list[tuple[float, float]],
) -> list[list[tuple[float, float]]]:
    """Split `segments` (timeline order) into maximal runs whose source
    ranges ascend without overlapping. One run = the plain in-order case."""
    runs: list[list[tuple[float, float]]] = []
    for s, e in segments:
        s, e = float(s), float(e)
        if runs and s >= runs[-1][-1][1] - _ORDER_SLACK_S:
            runs[-1].append((s, e))
        else:
            runs.append([(s, e)])
    return runs


# The preview is 720 px on its longest side (a square one on both) so iOS
# Safari can play it inline — 4K MP4s often fail to start on the phone.
_PREVIEW_SCALE = "scale=w='if(gte(iw,ih),720,-2)':h='if(gte(iw,ih),-2,720)'"

# The concat demuxer ends a segment at the first packet of ANY stream
# whose decoding timestamp reaches its outpoint; read this far past the
# segment end so no frame of it is cut off (the exact end comes from its
# `duration` + concatdec_select).
_CONCAT_SLACK_S = 0.1
# Every clip of a preview is shown this much late: over what rounding to
# the file's time step moves it, far under a frame. So a frame exactly
# where a clip starts is always the clip's, and one exactly where it ends
# never is. (It went by the rounding of the lengths before it: an edit at
# the start of a timeline moved single frames at joins all through it.)
_PREVIEW_LATE_S = 5e-5

# The preview's sound: cut sample-exactly from the source, with the
# export's fade at every cut (captions_v2.CUT_FADE_S) — no click at a
# join, no fragment of a cut word, no lost onset. Only the audio the
# timeline uses is decoded (one seek per decode span, _preview_spans),
# and it is streamed into the encode as it is cut: no PCM on disk, and
# the decode runs alongside the picture's encode instead of before it
# (F2: decoding the whole source into a file first made every rebuild
# ~18 % slower than the concat build before it and took ~3x its temp
# disk: 115 MB of PCM for a 10 min source).
_PREVIEW_SR = 48000
_PREVIEW_CHANNELS = 2
_PREVIEW_CUT_FADE_S = 0.015
_PREVIEW_BLOCK = 10 * _PREVIEW_SR   # samples per write
# A decode starts this long before the first sample it needs (on the
# 10 ms grid, where the seek is exact at 44.1 and 48 kHz) and throws the
# lead-in away: the AAC decoder's first frame after a seek lacks the
# overlap of the frame before it.
_PREVIEW_PREROLL_S = 0.2
# Clips further apart than this in the source take a decode of their
# own: one seek (a process start, ~30 ms) costs less than decoding the
# gap (~400x realtime).
_PREVIEW_SPAN_GAP_S = 20.0
# A timeline in more pieces than this (many moved clips) decodes the
# range it covers once into a work file instead (≤ 192 KB per source
# second) and is cut from that — a process per piece would cost more.
_PREVIEW_MAX_SPANS = 16
# The native AAC encoder's fast coder: ~40 % less CPU than the default
# two-loop search (2.8 → 1.6 s per 80 s of stereo), plenty for a preview.
_PREVIEW_AAC = ["-c:a", "aac", "-aac_coder", "fast", "-b:a", "128k"]


def _preview_video_args() -> list[str]:
    return [
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26",
        *_threads(),
        # Force a keyframe every ~1s. Without this, libx264 ultrafast
        # produces GOPs of ~10s, which makes seeking + decoding at
        # segment concat points visibly stutter — the user sees the
        # transitions as 'hangs' when the preview swaps in after a
        # rebuild. Dense keyframes also let currentTime restore snap
        # instantly on src swap.
        "-g", "30", "-keyint_min", "30", "-sc_threshold", "0",
        *BT709_TV_ARGS,
        "-profile:v", "main",
    ]


def _run_preview_ffmpeg(cmd: list[str]) -> None:
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        tail = result.stderr[-800:] if result.stderr else "(no stderr)"
        raise RuntimeError(f"ffmpeg preview-cut failed:\n{tail}")


def _start_time(path: str) -> tuple[float, dict[str, Any] | None]:
    """(the container's start timestamp (0 for our own encodes), the
    video's colours as src.ffmpeg_utils.source_colors gives them, or
    None): one ffprobe - a preview build is that, an audio decode per
    span and the encode."""
    try:
        r = subprocess.run(
            [get_ffprobe_path(), "-v", "error", "-select_streams", "v:0",
             "-show_entries", ("format=start_time:stream=pix_fmt,color_range,"
                              "color_space,color_transfer,width,height"),
             "-of", "json", path],
            capture_output=True, text=True, timeout=15)
        data = json.loads(r.stdout or "{}")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 0.0, None
    st = (data.get("streams") or [None])[0]
    colors = None
    if st and st.get("pix_fmt"):
        colors = {k: st.get(k) or "" for k in ("pix_fmt", "color_range",
                                               "color_space", "color_transfer")}
        colors.update(width=int(st.get("width") or 0),
                      height=int(st.get("height") or 0))
    try:
        value = float((data.get("format") or {}).get("start_time") or 0.0)
    except (TypeError, ValueError):
        value = 0.0
    return (value if math.isfinite(value) else 0.0), colors


def _fx(effects: list[dict] | None, n: int) -> list[dict]:
    """Per-segment effects (missing → none); a list of another length
    (a stale one) counts as none."""
    if not effects or len(effects) != n:
        return [{} for _ in range(n)]
    return [e if isinstance(e, dict) else {} for e in effects]


def _fx_num(eff: dict, key: str, default: float) -> float:
    try:
        v = float(eff.get(key, default))
    except (TypeError, ValueError):
        return default
    return v if math.isfinite(v) else default


def _fade_lengths(eff: dict, src_len: float) -> tuple[float, float]:
    """The clip's fade in / out as SOURCE seconds of the preview, which
    plays at 1x (the player applies the speed): the export's fade
    (min(fade, sped length / 2), captions_v2.build_graph) times speed."""
    speed = _fx_num(eff, "speed", 1.0)
    speed = speed if speed > 0 else 1.0
    half = src_len / speed / 2
    fi = max(0.0, min(_fx_num(eff, "fadeIn", 0.0), half)) * speed
    fo = max(0.0, min(_fx_num(eff, "fadeOut", 0.0), half)) * speed
    return fi, fo


class _AudioClip(NamedTuple):
    """One clip of the preview's sound: source sample `first`, `n`
    output samples, volume, fade in / out (samples)."""
    first: int
    n: int
    vol: float
    fi: int
    fo: int


def _preview_audio_clips(segments: list[tuple[float, float]],
                         effects: list[dict] | None) -> list[_AudioClip]:
    """Segment k as sound: source [s_k, e_k) to the sample, exactly as
    long as the picture's segment k (cumulative rounding, so nothing
    drifts over hundreds of joins); 15 ms fades at every cut (not at a
    split's seamless edge) unless the clip fades itself; the clips'
    volume and fades as the export applies them."""
    sr = _PREVIEW_SR
    fade = int(round(_PREVIEW_CUT_FADE_S * sr))
    out: list[_AudioClip] = []
    t_out, pos = 0.0, 0
    for k, ((s, e), eff) in enumerate(zip(segments, _fx(effects, len(segments)))):
        s, e = float(s), float(e)
        t_out += e - s
        n = max(0, int(round(t_out * sr)) - pos)
        pos += n
        fi_s, fo_s = _fade_lengths(eff, e - s)
        cut_before = k > 0 and abs(float(segments[k - 1][1]) - s) > 1e-6
        cut_after = (k + 1 < len(segments)
                     and abs(e - float(segments[k + 1][0])) > 1e-6)
        fi = int(round(fi_s * sr)) or (fade if cut_before and n > 4 * fade else 0)
        fo = int(round(fo_s * sr)) or (fade if cut_after and n > 4 * fade else 0)
        out.append(_AudioClip(int(round(s * sr)), n,
                              max(0.0, _fx_num(eff, "volume", 1.0)), fi, fo))
    return out


def _preview_spans(clips: list[_AudioClip]) -> list[list[int]]:
    """The clips (indices, timeline order) each decode reads: runs of
    consecutive clips whose source ranges ascend (a clip may start up to
    _ORDER_SLACK_S before the run's end, as _ascending_runs) with at most
    _PREVIEW_SPAN_GAP_S between them."""
    slack = int(_ORDER_SLACK_S * _PREVIEW_SR)
    gap = int(_PREVIEW_SPAN_GAP_S * _PREVIEW_SR)
    spans: list[list[int]] = []
    hi = 0
    for k, c in enumerate(clips):
        if c.n <= 0:
            continue
        if spans and hi - slack <= c.first <= hi + gap:
            spans[-1].append(k)
            hi = max(hi, c.first + c.n)
            continue
        spans.append([k])
        hi = c.first + c.n
    return spans


class _PcmSource:
    """s16le frames (_PREVIEW_CHANNELS) addressed by absolute source
    sample: read in order from `fh` (a decode's stdout) whose first
    frame is sample `start`, or (`frames`) an array holding them. Frames
    the stream doesn't have read as silence."""

    def __init__(self, start: int, fh=None, frames=None):
        import numpy as np
        self._np = np
        self._fh = fh
        self._b0 = start
        if frames is not None:
            self._buf = frames
            self._eof = True
        else:
            self._buf = np.zeros((0, _PREVIEW_CHANNELS), dtype="<i2")
            self._eof = fh is None

    def _read(self, frames: int):
        np = self._np
        size = 2 * _PREVIEW_CHANNELS
        raw = self._fh.read(frames * size) if frames > 0 else b""
        got = len(raw) // size
        if got < frames:
            self._eof = True
        return np.frombuffer(raw[:got * size], dtype="<i2").reshape(-1, _PREVIEW_CHANNELS)

    def take(self, a: int, b: int, keep_from: int):
        """Frames [a, b); afterwards everything before `keep_from` is
        dropped (a later take must not ask for it)."""
        np = self._np
        end = self._b0 + len(self._buf)
        if not self._eof and end < b:
            if not len(self._buf) and end < a:
                # skip the lead-in / a gap without keeping it
                while end < a and not self._eof:
                    end += len(self._read(min(a - end, _PREVIEW_BLOCK)))
                self._b0 = end
            if end < b and not self._eof:
                more = self._read(b - end)
                self._buf = (np.concatenate([self._buf, more])
                             if len(self._buf) else more)
        out = np.zeros((b - a, _PREVIEW_CHANNELS), dtype="<i2")
        lo, hi = max(a, self._b0), min(b, self._b0 + len(self._buf))
        if hi > lo:
            out[lo - a:hi - a] = self._buf[lo - self._b0:hi - self._b0]
        if self._fh is not None:
            drop = min(len(self._buf), max(0, keep_from - self._b0))
            if drop:
                self._buf = self._buf[drop:]
                self._b0 += drop
        return out

    @property
    def ended(self) -> bool:
        """The stream has been read to its end."""
        return self._eof

    def drain(self) -> None:
        while self._fh is not None and not self._eof:
            self._read(_PREVIEW_BLOCK)


def _emit_clip(c: _AudioClip, src: _PcmSource, sink, keep_after: int) -> None:
    """Clip `c` from `src` into `sink`, with its volume and fades."""
    import numpy as np
    for b0 in range(0, c.n, _PREVIEW_BLOCK):
        b1 = min(c.n, b0 + _PREVIEW_BLOCK)
        data = src.take(c.first + b0, c.first + b1,
                        min(c.first + b1, keep_after))
        if c.vol == 1.0 and b0 >= c.fi and b1 <= c.n - c.fo:
            sink.write(data.tobytes())
            continue
        idx = np.arange(b0, b1, dtype=np.float64)
        gain = np.full(b1 - b0, c.vol, dtype=np.float64)
        if c.fi:
            gain *= np.clip(idx / c.fi, 0.0, 1.0)
        if c.fo:
            gain *= np.clip((c.n - idx) / c.fo, 0.0, 1.0)
        block = data.astype(np.float32) * gain[:, None].astype(np.float32)
        sink.write(np.clip(np.rint(block), -32768, 32767).astype("<i2").tobytes())


def _no_audio_stream(stderr: str) -> bool:
    err = (stderr or "").lower()
    return "matches no streams" in err or "no stream" in err


def _audio_decode_cmd(ff: str, input_path: str, lo: int, hi: int,
                      out: str) -> tuple[list[str], int]:
    """ffmpeg decoding source samples [lo, hi) (with the preroll before
    them) as s16le to `out`, and the source sample its output starts at.
    The seek is on the 10 ms grid (exact in samples); from 0 there is no
    seek at all (a seek to 0 skips the encoder's priming frame)."""
    sr = _PREVIEW_SR
    t0 = math.floor(max(0.0, lo / sr - _PREVIEW_PREROLL_S) * 100) / 100
    start = int(round(t0 * sr))
    dur = (hi - start) / sr + 0.05
    seek = ["-ss", f"{t0:.2f}"] if t0 > 0 else []
    return ([ff, "-v", "error", "-nostdin", *_threads(), *seek,
             "-t", f"{dur:.3f}", "-i", input_path,
             "-map", "0:a:0", "-vn", "-sn", "-dn",
             # the stream's own start (if after the seek point) as silence
             "-af", "aresample=async=1:first_pts=0",
             "-ac", str(_PREVIEW_CHANNELS), "-ar", str(sr), "-f", "s16le", out],
            start)


def _write_preview_audio(ff: str, input_path: str,
                         segments: list[tuple[float, float]],
                         effects: list[dict] | None, work: str,
                         sink) -> None:
    """The preview's sound as raw s16le (_PREVIEW_SR, _PREVIEW_CHANNELS)
    written to `sink` in timeline order (_preview_audio_clips), decoded
    from `input_path` span by span (_preview_spans: only the audio the
    timeline uses, streamed — nothing on disk). More than
    _PREVIEW_MAX_SPANS spans: the range they cover is decoded once into
    `work` and cut from there. A source without sound gives silence."""
    import numpy as np
    clips = _preview_audio_clips(segments, effects)
    spans = _preview_spans(clips)
    if not spans:
        return
    if len(spans) > _PREVIEW_MAX_SPANS:
        lo = min(clips[k].first for s in spans for k in s)
        hi = max(clips[k].first + clips[k].n for s in spans for k in s)
        path = os.path.join(work, "source.raw")
        cmd, start = _audio_decode_cmd(ff, input_path, lo, hi, path)
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0 and not _no_audio_stream(r.stderr):
            raise RuntimeError(
                f"ffmpeg preview audio failed:\n{(r.stderr or '')[-800:]}")
        size = os.path.getsize(path) if os.path.exists(path) else 0
        frames = size // (2 * _PREVIEW_CHANNELS)
        arr = (np.memmap(path, dtype="<i2", mode="r",
                         shape=(frames, _PREVIEW_CHANNELS))
               if frames else np.zeros((0, _PREVIEW_CHANNELS), dtype="<i2"))
        src = _PcmSource(start, frames=arr)
        try:
            for c in clips:
                _emit_clip(c, src, sink, 0)
        finally:
            del src, arr
            with contextlib.suppress(OSError):
                os.remove(path)
        return
    silent = False
    for n_span, span in enumerate(spans):
        lo = min(clips[k].first for k in span)
        hi = max(clips[k].first + clips[k].n for k in span)
        if silent:
            src, proc = _PcmSource(lo), None
        else:
            cmd, start = _audio_decode_cmd(ff, input_path, lo, hi, "pipe:1")
            err_path = os.path.join(work, f"decode{n_span}.log")
            with open(err_path, "wb") as err:
                proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL,
                                        stdout=subprocess.PIPE, stderr=err)
            src = _PcmSource(start, fh=proc.stdout)
        # where the clips after each one start: the stream keeps what
        # they still need (a clip may start a little before the one
        # ahead of it ends, _ORDER_SLACK_S)
        keep = [hi] * len(span)
        for j in range(len(span) - 2, -1, -1):
            keep[j] = min(keep[j + 1], clips[span[j + 1]].first)
        try:
            for j, k in enumerate(span):
                _emit_clip(clips[k], src, sink, keep[j])
            if proc is not None:
                src.drain()
        finally:
            if proc is not None:
                proc.stdout.close()
                if not src.ended:
                    proc.kill()   # stopped early (the encode failed)
                rc = proc.wait()
        if proc is not None and rc != 0:
            with open(err_path, errors="replace") as fh:
                text = fh.read()
            if not _no_audio_stream(text):
                raise RuntimeError(
                    f"ffmpeg preview audio failed:\n{text[-800:]}")
            silent = True


def _preview_audio(ff: str, input_path: str,
                   segments: list[tuple[float, float]],
                   effects: list[dict] | None, work: str,
                   out_path: str) -> None:
    """_write_preview_audio into the file `out_path`."""
    with open(out_path, "wb") as out:
        _write_preview_audio(ff, input_path, segments, effects, work, out)


def _preview_fades(segments: list[tuple[float, float]],
                   effects: list[dict] | None) -> str:
    """The clips' picture fades (to black, as the export) as filters on
    the concatenated timeline ('' for none), each enabled only over the
    frames concatdec_select took for its clip: those whose time, in whole
    microseconds, is from the clip's start to just before the next one's.
    (A rounding off, a clip's first frame stayed bright
    before its fade in, or went black with the fade out before it.)"""
    parts: list[str] = []
    start = 0   # microseconds, as the list has the lengths ("%.6f")
    for (s, e), eff in zip(segments, _fx(effects, len(segments))):
        d = float(e) - float(s)
        end = start + round(float(f"{d:.6f}") * 1e6)
        fi, fo = _fade_lengths(eff, d)
        t, till = start / 1e6, end / 1e6
        if fi > 0:
            parts.append(f"fade=t=in:st={t:.6f}:d={fi:.6f}"
                         f":enable='between(t,{t - 5e-7:.7f},"
                         f"{min(t + fi, till - 5e-7):.7f})'")
        if fo > 0:
            st = till - fo
            parts.append(f"fade=t=out:st={st:.6f}:d={fo:.6f}"
                         f":enable='between(t,{st:.6f},{till - 5e-7:.7f})'")
        start = end
    return "".join(f"{x}," for x in parts)


def _ffmpeg_cuts_preview(
    input_path: str,
    segments: list[tuple[float, float]],
    output_path: str,
    effects: list[dict] | None = None,
) -> None:
    """Produce a fast preview MP4 of the source with cut segments concatenated.

    Lets the user scrub in the browser against the actual edit timeline
    (silence/fillers/voice-trigger ranges already removed). No captions
    burned in — those will be overlaid live in the UI for the review
    step. Callers pass preview_source(normalized_path) as `input_path`.

    Every timeline — any order, any count, the analysis' first preview
    too — takes one pass (_concat_preview): the picture keeps the
    source's frame rate and each segment starts exactly at the sum of
    the lengths before it, so the editor's preview_segments mapping
    holds to the frame (the old trim/concat filter graph for short
    ascending timelines re-timed 30 fps to 25 fps and drifted up to
    0.16 s by its 24th segment; it was also twice as slow). `effects`
    (per segment: volume, fadeIn, fadeOut, speed) are baked in as the
    export applies them — the volume and the fades of picture and
    sound; the preview plays at 1x, the player applies the speed.
    """
    if not segments:
        raise ValueError("no segments to preview")
    _concat_preview(get_ffmpeg_path(), input_path, segments, output_path,
                    effects)


def _encode_with_streamed_audio(cmd: list[str], feed: Callable[[Any], None],
                                work: str) -> None:
    """Run the preview encode `cmd`, which reads its sound from stdin,
    while `feed(stdin)` writes it from a thread. Raises on either side's
    failure — a failed feed stops the encode, so no preview with a short
    sound is ever left behind."""
    err_path = os.path.join(work, "encode.log")
    failed: list[BaseException] = []
    with open(err_path, "wb") as err:
        enc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                               stdout=subprocess.DEVNULL, stderr=err)

    def run() -> None:
        try:
            feed(enc.stdin)
        except BrokenPipeError:
            pass   # the encode ended first: its exit code says why
        except BaseException as e:  # noqa: BLE001 - re-raised below
            failed.append(e)
            enc.kill()
        finally:
            with contextlib.suppress(OSError):
                enc.stdin.close()

    feeder = threading.Thread(target=run, name="preview-audio", daemon=True)
    feeder.start()
    try:
        rc = enc.wait()
    except BaseException:
        enc.kill()
        enc.wait()
        raise
    finally:
        feeder.join()
    if failed:
        raise failed[0]
    if rc != 0:
        with open(err_path, errors="replace") as fh:
            tail = fh.read()[-800:] or "(no stderr)"
        raise RuntimeError(f"ffmpeg preview-cut failed:\n{tail}")


def _preview_list(path: str, offset: float,
                  segments: list[tuple[float, float]]) -> str:
    """The concat demuxer's list of `segments` of `path`, whose timestamps
    start at `offset`."""
    late = _PREVIEW_LATE_S
    source = os.path.abspath(path).replace("'", "'\\''")
    return "".join(f"file '{source}'\n"
                   f"inpoint {max(0.0, offset + float(s) - late):.6f}\n"
                   f"outpoint {offset + float(e) + _CONCAT_SLACK_S:.6f}\n"
                   f"duration {float(e) - float(s):.6f}\n"
                   for s, e in segments)


def _preview_filter(colors: dict[str, Any] | None,
                    segments: list[tuple[float, float]],
                    effects: list[dict] | None) -> str:
    """The preview's picture from that list. Limited BT.709 (as _to_tv)
    before the fades: they fade to that black."""
    return (f"select=concatdec_select,"
            f"{to_bt709_tv(colors, untagged=OWN_UNTAGGED)},"
            f"{_preview_fades(segments, effects)}{_PREVIEW_SCALE}")


def _concat_preview(
    ff: str,
    input_path: str,
    segments: list[tuple[float, float]],
    output_path: str,
    effects: list[dict] | None = None,
) -> None:
    """One ffmpeg pass over `segments` in timeline order: the concat
    demuxer reads each one from the source (seek to its inpoint, ≤ 1 GOP
    decoded before it), concatdec_select drops the frames around each
    cut, and the result is encoded once. Each segment starts exactly at
    the sum of the lengths before it (its `duration`), so the editor's
    preview_segments math holds; the sound comes sample-exact from
    _write_preview_audio, on the same lengths, through the encoder's
    stdin while it encodes. The work files sit next to the output (the
    job folder, on the work volume)."""
    # inpoints are the container's own timestamps
    offset, colors = _start_time(input_path)
    out_dir = os.path.dirname(os.path.abspath(output_path))
    work = tempfile.mkdtemp(prefix="cleo_preview_", dir=out_dir)
    try:
        list_path = os.path.join(work, "segments.txt")
        with open(list_path, "w") as f:
            f.write(_preview_list(input_path, offset, segments))
        _encode_with_streamed_audio([
            ff, "-y", *_threads(),
            # Keep the demuxer's timestamps: concatdec_select compares
            # them with each segment's start (by default the CLI shifts
            # them by the frames decoded before the first inpoint).
            "-copyts",
            "-f", "concat", "-safe", "0", "-segment_time_metadata", "1",
            "-i", list_path,
            "-f", "s16le", "-ar", str(_PREVIEW_SR),
            "-ac", str(_PREVIEW_CHANNELS), "-i", "pipe:0",
            "-map", "0:v:0", "-map", "1:a:0",
            "-vf", _preview_filter(colors, segments, effects),
            # Every frame at its own time: a constant-rate output would
            # shift each segment by up to a frame and a half against
            # the sound (no frame is added or dropped either way).
            # (To the file's own time step: a part of a 60 fps video can
            # begin between two frames of its proxy.)
            *_AT_ITS_TIME,
            *_preview_video_args(),
            *_PREVIEW_AAC,
            "-movflags", "+faststart",
            output_path,
        ], lambda sink: _write_preview_audio(ff, input_path, segments,
                                             effects, work, sink), work)
    finally:
        shutil.rmtree(work, ignore_errors=True)


# The export's thumbnail (thumb.jpg): the Projekte tile, the editor's
# done view and the Vorschau's finished frame show it — on iOS Safari it
# is all the finished frame shows before a tap (no frame is drawn before
# playback, UT5). At most this wide, like the poster (make_poster), never
# upscaled; a baseline JPEG with 4:2:0 chroma (yuvj420p), the layout
# every decoder takes. (Given an RGB frame, ffmpeg's mjpeg picks 4:4:4
# with 1x2 sampling on every component — what the thumbnails were.) The
# frame goes through RGB on its way (format=rgb24): read with the
# video's own colour matrix (every export is tagged BT.709; an older v1
# export is untagged BT.601, which is what ffmpeg assumes for untagged
# video: keep the input matrix on auto), written as JFIF's (BT.601), which is
# how every decoder reads a JPEG. Straight from the
# video's YUV to yuvj420p the scaler converts the range but keeps the
# BT.709 values: saturated colours came out off by up to 35 levels.
# The RGB -> YUV step names its matrix and range (_TO_JFIF): left to
# ffmpeg, 7 picks BT.601 but 9 carries the video's BT.709 over to it —
# the same 35 levels.
THUMB_WIDTH = 540


def _generate_thumbnail(input_path: str, output_path: str, at_seconds: float = 1.0) -> None:
    """Extract a JPG poster frame from the rendered video.

    Instead of dumb "grab frame at 1s" (often black/blur/loading screen),
    scan candidate frames and pick the one with the highest visual
    interest score: brightness (not black) × edge density (not blur),
    then take that frame from the video at the thumbnail's size
    (_grab_thumbnail). Whenever that leaves no JPEG (any error), the
    simple grab at `at_seconds` makes it instead. Never raises: the
    thumbnail is best effort.
    """
    # Probe duration; if too short (<3s) just grab frame 0.
    try:
        probe = subprocess.run(
            [get_ffprobe_path(), "-v", "error", "-show_entries",
             "format=duration", "-of",
             "default=noprint_wrappers=1:nokey=1", input_path],
            capture_output=True, text=True, timeout=10,
        )
        duration = float((probe.stdout or "0").strip() or 0)
    except Exception:
        duration = 0.0

    if duration < 3.0:
        _generate_thumbnail_simple(input_path, output_path, at_seconds=0.5)
        return

    best_at = _pick_best_frame(input_path, duration)
    if best_at is not None:
        failed = _grab_thumbnail(input_path, output_path, best_at)
        if not failed:
            return
        print(f"[thumbnail] best frame not made ({failed}), simple grab",
              flush=True)
    _generate_thumbnail_simple(input_path, output_path, at_seconds=at_seconds)


def _grab_thumbnail(input_path: str, output_path: str, at: float) -> str | None:
    """The frame at `at` s of `input_path` as the thumbnail JPEG at
    `output_path` (THUMB_WIDTH, 4:2:0). None when it is there; else a
    short code for the log (no paths: they name the job) and no file at
    `output_path` — a file already there is removed first, so it is never
    taken for this frame (ffmpeg exits 0 without writing one when `at` is
    past the end)."""
    out = Path(output_path)
    cmd = [
        get_ffmpeg_path(), "-y", "-v", "error",
        *_threads(),
        "-ss", f"{max(0.0, at):.3f}",
        "-i", input_path,
        "-frames:v", "1",
        "-vf", f"scale='min({THUMB_WIDTH},iw)':-2,{_TO_JFIF}",
        "-q:v", "3",
        *_threads(),
        output_path,
    ]
    try:
        out.unlink(missing_ok=True)
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        if result.returncode != 0:
            failed = f"exit {result.returncode}"
        elif not out.is_file():
            failed = "no frame"
        elif out.stat().st_size == 0:
            failed = "empty"
        else:
            return None
    except Exception as e:  # not started, timed out
        failed = type(e).__name__
    with contextlib.suppress(OSError):
        out.unlink(missing_ok=True)
    return failed


def _generate_thumbnail_simple(
    input_path: str, output_path: str, at_seconds: float = 1.0,
) -> None:
    """Fallback: grab a single frame at the given timestamp — the first
    frame when that leaves no JPEG (e.g. a video shorter than that)."""
    failed = _grab_thumbnail(input_path, output_path, at_seconds)
    if failed and at_seconds > 0:
        failed = _grab_thumbnail(input_path, output_path, 0.0)
    if failed:
        print(f"[thumbnail] not made ({failed})", flush=True)


def _pick_best_frame(
    input_path: str, duration: float, num_candidates: int = 8,
) -> float | None:
    """Sample `num_candidates` frames spread across the video's middle
    60%, score each on brightness × sharpness, return the time (s) of the
    best — None when no candidate could be extracted. Skips the first 15%
    (often loading / talking-head intro) and the last 25% (outro /
    hand-in-frame reaching for phone).
    """
    start = duration * 0.15
    end = duration * 0.75
    if end <= start:
        return None
    spacing = (end - start) / max(1, num_candidates - 1)

    tmp_dir: str | None = None
    best_score = -1.0
    best_at: float | None = None

    try:
        tmp_dir = tempfile.mkdtemp(prefix="cleo_thumb_")
        for i in range(num_candidates):
            t = start + i * spacing
            candidate = str(Path(tmp_dir) / f"cand_{i:02d}.png")
            # Scaled down for a cheap score (_score_frame is tuned on
            # 320 px frames), as 8-bit RGB, a format PNG takes — 10-bit
            # / HDR sources too. (ffmpeg chose it anyway when this asked
            # for yuv420p, which PNG doesn't take: the same frames.)
            extract_cmd = [
                get_ffmpeg_path(), "-y",
                *_threads(),
                "-ss", f"{t:.3f}",
                "-i", input_path,
                "-frames:v", "1",
                "-vf", "scale=320:-2",
                "-pix_fmt", "rgb24",
                *_threads(),
                candidate,
            ]
            r = subprocess.run(
                extract_cmd, capture_output=True, text=True, timeout=10,
            )
            if r.returncode != 0 or not Path(candidate).exists():
                continue
            score = _score_frame(candidate)
            Path(candidate).unlink(missing_ok=True)
            if score > best_score:
                best_score = score
                best_at = t
        return best_at
    except Exception as e:
        print(f"[thumbnail] frame-pick failed ({type(e).__name__})", flush=True)
        return best_at
    finally:
        if tmp_dir:
            shutil.rmtree(tmp_dir, ignore_errors=True)


def _score_frame(image_path: str) -> float:
    """Score = brightness × sharpness. Both normalised to 0-1.

    - Brightness: mean pixel value / 255. Kills black or almost-black
      frames. Also lightly penalises blown-out white frames via a
      distance-from-middle curve.
    - Sharpness: variance of the Laplacian, a classic quick blur
      detector. High variance = strong edges = not blurry.
    """
    try:
        import numpy as np
        import cv2  # opencv-python-headless in requirements
    except Exception:
        return 0.0
    img = cv2.imread(image_path, cv2.IMREAD_GRAYSCALE)
    if img is None or img.size == 0:
        return 0.0
    mean = float(np.mean(img)) / 255.0
    # Kill pure black or pure white. Prefer mid-tone.
    brightness_ok = 1.0 - abs(mean - 0.5) * 1.6
    brightness_ok = max(0.0, brightness_ok)
    # Sharpness: variance of Laplacian. Real speaker frames land
    # around 200-2000. Cap at 500 to normalise.
    lap = cv2.Laplacian(img, cv2.CV_64F)
    sharp_raw = float(lap.var())
    sharp = min(1.0, sharp_raw / 500.0)
    return brightness_ok * sharp


def _has_audio(path: str) -> bool:
    """Does `path` have an audio stream? (False when ffprobe fails.)"""
    try:
        r = subprocess.run(
            [get_ffprobe_path(), "-v", "error", "-select_streams", "a",
             "-show_entries", "stream=index", "-of", "csv=p=0", path],
            capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0 and bool(r.stdout.strip())


def _concat_list(paths: list[str], list_path: str) -> None:
    """A concat-demuxer list of `paths` (absolute: the demuxer resolves
    relative ones against the list's own folder)."""
    with open(list_path, "w") as f:
        for p in paths:
            q = os.path.abspath(p).replace("'", "'\\''")
            f.write(f"file '{q}'\n")


def _concat_frame_exact(
    clip_paths: list[str],
    output_path: str,
    source_path: str,
    segments: list[tuple[float, float]],
) -> None:
    """The v1 render's primary from the clips _multi_clip_burn burned
    frame-exact (web_burn_kwargs) out of `source_path` for `segments`:
    one encode, frame-exact and in sync, whichever ffmpeg.

    - Video: the clips back to back through the concat demuxer (one
      input, read in turn: a 10-minute render doesn't open hundreds of
      decoders), every frame put on the source's frame grid (frame n at
      n / rate). The burned clips have their exact frame counts, so the
      output has every frame once and nothing for ffmpeg's constant
      frame rate output to round. (The clips used to start 21 ms late —
      AAC priming — and end short of their audio: ffmpeg 7 filled the
      gaps with a repeated frame, ffmpeg 9 started the video a frame
      late; either way a frame or two off per clip.)
    - Audio: cut from the source at the clips' frame times, sample-exact
      (captions_v2.audio_graph, as the v2 render: every clip exactly as
      long as its frames, a 15 ms fade on each side of a cut), one AAC
      encode. (It used to be the source's AAC packets stream-copied per
      clip: cut on 21 ms packet steps, so each clip came out a little
      off its video.)

    _frame_plan(segments) gives the same clips here as in the burn.
    Raises when the clips aren't those (a clip failed to burn: its
    missing frames would put every later clip's sound early)."""
    from backend import captions_v2
    from plugins.premiere.video_editor_premiere import _burn_frame_rate, _frame_plan
    from src.ffmpeg_utils import export_rate_cap, filter_complex_args
    if not clip_paths:
        raise ValueError("no clips to concat")
    rate = _burn_frame_rate(source_path)
    if rate is None:
        raise RuntimeError("concat: no frame rate for the source")
    fps = float(rate)
    plan = _frame_plan(segments, rate)
    if len(plan) != len(clip_paths):
        raise RuntimeError(f"concat: {len(clip_paths)} clip(s) burned, "
                           f"{len(plan)} planned")
    clips = captions_v2.clip_plan(
        [(a / fps, (a + n) / fps) for a, n in plan], None, fps)
    audio = _has_audio(source_path)
    graph = (f"[0:v]setpts=N*{rate.denominator}/{rate.numerator}/TB,"
             f"{_to_tv(clip_paths[0])}[vout]")
    if audio:
        graph += ";" + ";".join(captions_v2.audio_graph(clips, fps, source=1))
    work = tempfile.mkdtemp(prefix="cleo_concat_")
    list_path = os.path.join(work, "list.txt")
    _concat_list(clip_paths, list_path)
    graph_args, _script = filter_complex_args(graph, work)
    cmd = [get_ffmpeg_path(), "-hide_banner", "-v", "error", "-y",
           *_threads(), "-f", "concat", "-safe", "0", "-i", list_path]
    if audio:
        cmd += [*_threads(), "-i", source_path]
    cmd += [*graph_args, "-map", "[vout]"]
    if audio:
        cmd += ["-map", "[aout]", "-c:a", "aac", "-b:a", "320k"]
    cmd += [
        # Final encode — runs once per render. Defaults tuned with a
        # benchmark (CLEO_FINAL_PRESET / CLEO_FINAL_CRF override).
        "-c:v", "libx264",
        "-preset", os.environ.get("CLEO_FINAL_PRESET", "veryfast"),
        "-crf", os.environ.get("CLEO_FINAL_CRF", "20"),
        *export_rate_cap(*(_video_size(clip_paths[0]) or (1080, 1920)), fps,
                         sum(n for _, n in plan) / fps),
        *_threads(),
        *BT709_TV_ARGS,
        "-r", f"{rate.numerator}/{rate.denominator}",
        "-movflags", "+faststart",
        output_path,
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg concat failed: {result.stderr[-800:]}")


# ── UX6: the start screen's settings ──────────────────────────────────

# "No cuts": silence longer than this at the very start or end is
# trimmed; everything in between is kept.
NO_CUT_EDGE_S = 1.0


def smartcam_plan(settings: dict[str, Any]) -> tuple[bool, str]:
    """(SmartCam on, its format) for an upload's settings. A web upload
    from UX6 on names its target frame (settings.target_aspect) and the
    server decides on the real video: 9:16 → reframe to portrait (a
    source that is already 9:16 is kept as recorded, see analyze_only);
    16:9 and original → no reframe (a portrait source asked for 16:9 is
    treated as original — never pillarboxed). Older clients send
    smartcam_enabled / smartcam_format themselves."""
    aspect = settings.get("target_aspect")
    if aspect in ("9:16", "16:9", "original"):
        return aspect == "9:16", "portrait"
    return (bool(settings.get("smartcam_enabled")),
            settings.get("smartcam_format", "portrait"))


def _mezz_through(src: str, dst: str, vf: str) -> str | None:
    """`src` (a mezz) through the filter `vf` into another one, `dst`: the
    same frames, audio copied. None, or why not (and no `dst`)."""
    cmd = [get_ffmpeg_path(), "-hide_banner", "-v", "error", "-y",
           *_threads(), "-i", src,
           "-map", "0:V:0", "-map", "0:a:0?", "-vf", f"{vf},{_to_tv(src)}",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
           *BT709_TV_ARGS, *_CFR_OWN_RATE, "-c:a", "copy",
           "-movflags", "+faststart", dst]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode == 0 and Path(dst).is_file():
        return None
    Path(dst).unlink(missing_ok=True)
    return (f"(exit {result.returncode}) "
            f"ffmpeg: {ffmpeg_cause(result.stderr)}")


def centre_crop(src: str, dst: str, fmt: str) -> bool:
    """Crop the centre of `src` to 9:16 (fmt "portrait") or 16:9
    ("landscape") into `dst` — the fallback when SmartCam can't track
    anyone. Audio copied. False (and no `dst`) on failure."""
    w, h = (9, 16) if fmt == "portrait" else (16, 9)
    failed = _mezz_through(src, dst, (f"crop=trunc(min(iw\\,ih*{w}/{h})/2)*2"
                                      f":trunc(min(ih\\,iw*{h}/{w})/2)*2"))
    if failed:
        print(f"[smartcam] centre crop failed {failed}", flush=True)
    return failed is None


def _square_mezz(mezz: str, work: str | Path) -> str:
    """The mezz for the v1 burn, which goes by its pixels alone: `mezz`
    itself, or for one from before the normalize made them square a copy
    of it in `work` that has square ones."""
    r = subprocess.run(
        [get_ffprobe_path(), "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=sample_aspect_ratio", "-of",
         "csv=p=0", mezz], capture_output=True, text=True, timeout=60)
    if pixel_shape(r.stdout.strip().rstrip(",")) == 1:
        return mezz
    square = str(Path(work) / "mezz_square.mp4")
    failed = _mezz_through(mezz, square, square_to_fit(1920))
    if failed:
        raise RuntimeError(f"making the mezz's pixels square failed {failed}")
    return square


def no_cut_plan(segments: list, subtitles: list[dict], duration: float
                ) -> tuple[list[tuple[float, float]], list[dict]]:
    """The analysis of a "No cuts" upload: one segment over the whole
    video — silence longer than NO_CUT_EDGE_S before the first or after
    the last speech trimmed — and the captions on that timeline. The
    subtitles' source times (original_start/end) are kept; a subtitle
    the cut plan split over two segments appears once."""
    first = float(segments[0][0])
    last = float(segments[-1][1])
    lead = first if first > NO_CUT_EDGE_S else 0.0
    end = last if duration - last > NO_CUT_EDGE_S else float(duration)
    seen: set[tuple] = set()
    out: list[dict] = []
    for sub in subtitles:
        o_start = float(sub.get("original_start", sub["start"]))
        o_end = float(sub.get("original_end", sub["end"]))
        key = (round(o_start, 3), round(o_end, 3), sub.get("text"))
        if key in seen:
            continue
        seen.add(key)
        a, b = max(o_start, lead), min(o_end, end)
        if b - a <= 0.05:
            continue
        out.append({**sub, "start": round(a - lead, 3),
                    "end": round(b - lead, 3)})
    out.sort(key=lambda x: x["start"])
    return [(lead, end)], out


def _spoken_language(language: Any):
    """whisper_groq.spoken_language(...) — a no-op where that module
    can't load."""
    try:
        from backend.whisper_groq import spoken_language
    except ImportError:
        return contextlib.nullcontext()
    return spoken_language(language if isinstance(language, str) else None)


def analyze_only(
    input_path: str,
    output_dir: str,
    settings: dict[str, Any],
    progress_cb: Callable[[str, float], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    on_normalized: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """Normalize + run analysis. Returns dict with the pieces the render
    step + the subtitle-editor UI need.

    `on_normalized` is called once, right after normalized.mp4 (and the
    editor proxy) were written and before SmartCam / analysis: nothing
    reads `input_path` after that point, so the web backend deletes the
    upload there instead of keeping a second full-size copy for the
    whole analysis. An exception from it is logged, not raised.

    Result keys:
      - normalized_path: where the rotation-fixed MP4 lives
      - preview_path: the cut preview (built from preview_source()), or
        None when the editor plays the proxy (first_preview_wanted)
      - segments: list of (start, end) speech segments after cuts
      - subtitles: list of {start, end, text, original_start, original_end}
      - language: ISO code from Whisper
      - cut_suggestions: what a command before any "Cleo start" would
        remove beyond a minute (cut_suggestions_of): not in the
        segments, the editor offers them
      - doc: the edit document (backend/doc.py; None if it couldn't be
        built — the job then opens like a job from before UT3)
      - mezz_fps, mezz_cfr: the mezz's frame rate, and whether it is
        constant (the normalize makes it so: review C8)
      - audio_loudness: {I, TP, LRA, thresh, offset} (or None)
      - peaks_path: peaks.bin in output_dir (or None); font_files: CJK
        font subsets made for the doc ({} for other scripts);
        filmstrip_path / filmstrip_meta: the timeline's thumbnail sprite
        (or None: best effort) — all stored by store_analysis_extras
    """
    Path(output_dir).mkdir(parents=True, exist_ok=True)

    # One tight cut for everyone (owner, 2026-10): "tight", the old
    # "smooth" / "balanced" and anything unknown or missing analyse as
    # "fast". "No cuts" keeps the detection it always had and its own
    # no-cut plan below.
    pace = str(settings.get("style") or "").strip().lower()
    no_cuts = pace == "none"
    style = "smooth" if no_cuts else "fast"

    voice_triggers = settings.get("voice_triggers", True)
    remove_fillers = settings.get("remove_fillers", True)
    # "No cuts" (UX6): the whole video, only long silence at the very
    # start and end trimmed (no_cut_plan below). Transcription and the
    # text cleanup still run — the captions need them.
    if no_cuts:
        voice_triggers = False
        remove_fillers = False
    # 'medium' catches short wake words ('Cleo cut', 'Cleo go') that
    # 'small' regularly swallows. Slower (~2x) but the voice-trigger
    # feature simply doesn't work reliably on 'small'.
    whisper_model = settings.get("whisper_model", "medium")
    cut_keywords = settings.get("cut_keywords")
    continue_keywords = settings.get("continue_keywords")

    def _stage(code: str, pct: float, text: str | None = None,
               **params: Any) -> None:
        # The stage code (backend/errors.py STAGES) and its English
        # message for old clients, in one StageMessage.
        if progress_cb:
            progress_cb(errors.stage_message(code, text, **params), pct)

    def _analyze_cb(msg: str, step=None, total_steps=None, progress=None) -> None:
        if progress is not None:
            pct = 90 * (progress if progress <= 1 else progress / 100)
        elif step is not None and total_steps:
            pct = 10 + 80 * (step / total_steps)
        else:
            pct = None
        if progress_cb:
            progress_cb(msg, pct if pct is not None else -1)

    # Set by the web backend (never by the client) when the minutes
    # quota is enforced: the length that was charged plus a small
    # tolerance. The charge is based on the container's duration header,
    # which the uploader controls — without the cap a file claiming 1 s
    # would still be transcribed and cleaned up in full.
    try:
        max_seconds = float(settings.get("_max_seconds") or 0) or None
    except (TypeError, ValueError):
        max_seconds = None

    _stage("analyze.normalize", 1, "Checking audio…")
    # The streams the normalize keeps (one video, one audio): asked once,
    # for the pre-check too. A file without a usable picture stops here
    # (UnusableMediaError: the same on every attempt).
    streams = _streams_for(input_path)
    audio_precheck = _precheck_audio(input_path, max_seconds=max_seconds,
                                     audio=streams.audio)

    _stage("analyze.normalize", 3)
    normalized_path = str(Path(output_dir) / "normalized.mp4")
    smartcam, sc_format = smartcam_plan(settings)
    sc_zoom: float | None = None
    # Set when the reframe failed and the video was centre-cropped
    # instead (job.format_warning, UX6).
    format_warning: str | None = None
    if smartcam and sc_format == "portrait":
        # No hidden "Speaker Focus" zoom on videos that are already
        # vertical (owner decision 2026-09-30; the plugin zooms 1.3). A
        # 9:16 recording stays exactly as recorded — no face tracking, no
        # reframe, no extra encode; another portrait frame (3:4, a tall
        # screen recording) is only reframed to 9:16, never zoomed.
        # Landscape → 9:16 is unchanged (face-tracked reframe, zoom 1.1).
        sc_zoom = 1.0
        if is_vertical_9x16(_display_size(input_path, streams.shape)):
            smartcam = False
            print("[smartcam] source is already vertical 9:16 — kept as "
                  "recorded (no reframe, no zoom)", flush=True)
    proxy_path = str(Path(output_dir) / PROXY_NAME)
    # A stale proxy (a re-run in the same folder) must never outlive the
    # file it was made from.
    Path(proxy_path).unlink(missing_ok=True)
    # SmartCam replaces normalized.mp4 with a reframed video, so its
    # proxy is made from that output below; otherwise it comes out of
    # the normalize pass itself.
    # The web mezz is constant frame rate (review C8): the v2 render
    # snaps cuts to its frame grid, and a VFR phone clip drifts.
    cfr = cfr_rate_of(input_path)
    cfr_rate, cfr_fps = cfr if cfr else (None, None)
    # The normalize's own progress (the share of its output written): 3 %
    # on towards 9 — 6 with SmartCam, whose passes report from 6 — and
    # never lower within it (a combined pass that failed starts over).
    norm_to = 6.0 if smartcam else 9.0
    norm_done = [0.0]

    def _normalize_progress(share: float | None) -> None:
        if share is not None:
            norm_done[0] = max(norm_done[0], min(1.0, max(0.0, share)))
            if not smartcam:
                listener.mezz_written(norm_done[0])
        _stage("analyze.normalize", round(3 + (norm_to - 3) * norm_done[0], 1))

    # Who writes down what is said (backend/ears.py): it wakes a machine of
    # its own when the mezz, and with it the sound, is nearly there.
    listener = ears.Listener(settings.get("_ears"))
    if listener.engine == "own":
        listener.seconds = _expected_seconds(input_path, max_seconds) or 0.0
    norm_t0 = time.monotonic()
    has_proxy = _normalize_orientation(
        input_path, normalized_path, max_seconds=max_seconds,
        proxy_path=None if smartcam else proxy_path,
        cfr_rate=cfr_rate, streams=streams, progress=_normalize_progress,
    )
    norm_s = time.monotonic() - norm_t0
    warnings = list(audio_precheck.get("warnings", []))
    if _ends_early(input_path, normalized_path, max_seconds):
        warnings.append("video_incomplete")
        print("[normalize] the upload ends before its header says: copied "
              "only in part", flush=True)
    if not smartcam and not has_proxy:
        _make_proxy(normalized_path, proxy_path)

    if on_normalized is not None:
        try:
            on_normalized()
        except Exception as e:
            print(f"[normalize] on_normalized callback failed: "
                  f"{errors.failure_summary(e)}", flush=True)

    # Optional SmartCam reframe — runs ONCE for the primary aspect the
    # user selected. Other multi-format outputs derive from the rendered
    # primary via simple letterbox-pad in the render step.
    if smartcam:
        _stage("analyze.smartcam", 6,
               f"SmartCam tracking faces ({sc_format})…", format=sc_format)
        # Written straight into this job's folder (job-scoped name; the
        # plugin's shared-cache default collides between jobs).
        sc_dest = str(Path(output_dir) / "normalized_smartcam.mp4")
        # UX6 uploads (target_aspect set) never pass a failed reframe
        # through: a note and a centre crop instead. Older payloads keep
        # the old behaviour exactly (an exception fails the job, no file
        # keeps the normalized source).
        targeted = settings.get("target_aspect") in ("9:16", "16:9", "original")
        try:
            # cancel_check reaches the tracking and reframe passes (every
            # frame): they run in this process (OpenCV), so a stop (the
            # job deleted, the disk full, the attempt fenced out) has no
            # ffmpeg to kill there, and SmartCam swallows the progress
            # callback's interrupt.
            sc_out = _smartcam_reframe(
                normalized_path, sc_dest, sc_format, "1080",
                progress_cb=progress_cb, cancel_check=cancel_check,
                same_aspect_zoom=sc_zoom,
            )
        except InterruptedError:
            raise
        except Exception as e:
            if not targeted:
                raise
            print(f"[smartcam] reframe failed: "
                  f"{errors.failure_summary(e)}", flush=True)
            sc_out = None
        if cancel_check and cancel_check():
            # Stopped, not failed: no centre crop (a full re-encode).
            Path(sc_dest).unlink(missing_ok=True)
            raise InterruptedError("Cancelled")
        if sc_out and Path(sc_out).exists():
            if os.path.abspath(sc_out) != os.path.abspath(sc_dest):
                shutil.move(sc_out, sc_dest)
            # Drop the now-unused plain normalized.mp4.
            Path(normalized_path).unlink(missing_ok=True)
            normalized_path = sc_dest
        else:
            Path(sc_dest).unlink(missing_ok=True)  # partial output
            if not targeted:
                print("[smartcam] reframe returned no file — falling back to source",
                      flush=True)
            else:
                # Say so (the editor shows a note) and centre-crop to the
                # target frame instead of passing the source through (a
                # landscape video would end up letterboxed).
                format_warning = "smartcam_failed"
                if centre_crop(normalized_path, sc_dest, sc_format):
                    Path(normalized_path).unlink(missing_ok=True)
                    normalized_path = sc_dest
                    print("[smartcam] reframe failed — centre-cropped to "
                          f"{sc_format}", flush=True)
                else:
                    print("[smartcam] reframe and centre crop failed — "
                          "falling back to source", flush=True)
        _stage("analyze.smartcam", 9, "Preparing preview…")
        # (The proxy alone takes about half as long as the normalize did.)
        listener.mezz_in(norm_s / 2)
        _make_proxy(normalized_path, proxy_path)

    mezz_fps: float | None = cfr_fps
    mezz_cfr = cfr_fps is not None
    if cfr_fps is None or (Path(normalized_path).name != "normalized.mp4"
                           and not _is_cfr(normalized_path, cfr_fps)):
        # the source's own timing, or SmartCam's encode: as it came out
        avg, real = _video_rates(normalized_path)
        mezz_fps = avg or real
        mezz_cfr = bool(avg and real and abs(avg - real) / real < 0.005)
    proxy_fps = _proxy_fps(proxy_path, mezz_fps)

    # Loudness + peaks of the mezz audio (one decode), next to the
    # transcription: it only reads the finished mezz.
    audio: dict[str, Any] = {"loudness": None, "peaks": False}
    peaks_path = str(Path(output_dir) / "peaks.bin")

    def _measure_audio() -> None:
        t0 = time.time()
        try:
            from backend import audio_analysis
            audio["loudness"], audio["peaks"] = audio_analysis.write_peaks(
                normalized_path, peaks_path)
        except Exception as e:
            print(f"[audio] measurement skipped: "
                  f"{errors.failure_summary(e)}", flush=True)
        print(f"[audio] loudness {audio['loudness']}, peaks "
              f"{'written' if audio['peaks'] else 'none'} "
              f"({time.time() - t0:.1f}s)", flush=True)

    audio_thread = threading.Thread(target=_measure_audio,
                                    name="audio-measure", daemon=True)
    audio_thread.start()

    _stage("analyze.transcribe", 10)
    listener.mezz_in(0.0)
    # What each analysis pass cut, so every cut range gets its reason
    # (backend/cut_kinds.py, UX10).
    cut_log: list = []
    with (_spoken_language(settings.get("spoken_language")),
          ears.listening(listener)):
        result = analyze_video(
            video_path=normalized_path,
            whisper_model=whisper_model,
            style=style,
            remove_fillers=remove_fillers,
            voice_triggers=voice_triggers,
            cut_keywords=cut_keywords,
            continue_keywords=continue_keywords,
            progress_callback=_analyze_cb,
            cancel_check=cancel_check,
            include_words=True,
            cut_kinds=cut_log,
        )

    segments = result.segments
    subtitles = result.subtitles if isinstance(result.subtitles, list) else []

    if not segments:
        # Nothing but silence: 0 s of speech (see NoSpeechError).
        raise NoSpeechError("No speech detected in the video.",
                            speech_seconds=0.0)

    duration = result.duration
    if no_cuts:
        segments, subtitles = no_cut_plan(segments, subtitles, duration)

    # LLM cleanup + bad-take detection. Runs only if ANTHROPIC_API_KEY
    # is set; soft-fails to no-op otherwise so dev works without a key.
    _stage("analyze.cleanup", 85)
    has_key = bool(os.environ.get("ANTHROPIC_API_KEY"))
    cleaned: dict[int, str] = {}
    print(f"[llm] cleanup starting — API key present: {has_key}, "
          f"{len(subtitles)} subtitles to process", flush=True)
    try:
        from backend.llm import cleanup_transcript
        # Text cleanup only — typos, brand names, filler vocalisations
        # in the visible transcript. Does NOT decide any cuts. Failed
        # takes are handled by voice triggers ("Cleo cut/go"), which
        # the user controls explicitly during recording.
        llm_input = [
            {
                "id": i,
                "text": s.get("text", ""),
                "start": s.get("start"),
                "end": s.get("end"),
            }
            for i, s in enumerate(subtitles)
        ]
        cleaned = cleanup_transcript(llm_input, language=result.language)
        print(f"[llm] cleanup — {len(cleaned)} phrase(s) rewritten",
              flush=True)
        for i, s in enumerate(subtitles):
            c = cleaned.get(i)
            if c:
                s["text"] = c
    except Exception as e:
        print(f"[llm] cleanup pass failed (soft): "
              f"{errors.failure_summary(e)}\n{errors.failure_frames(e)}",
              flush=True)

    # Compute the cut ranges (inverse of kept segments) so the user can
    # see exactly what's being removed, and tap to disable individual
    # cuts on the timeline. Includes the LLM bad-takes from above.
    cut_ranges = _invert_segments(segments, duration)

    doc = _analysis_doc(result, subtitles, cleaned, settings, segments)
    # Each cut's reason (pause, filler, "Cleo cut"): additive `kind`.
    try:
        from backend import cut_kinds
        cut_ranges = cut_kinds.label(cut_ranges, log=cut_log,
                                     words=(doc or {}).get("words"))
        # and each cut word why (informational: clips decide what plays)
        cut_kinds.mark_words((doc or {}).get("words"), cut_ranges)
    except Exception as e:
        print(f"[cuts] kinds not labelled: {errors.failure_summary(e)}",
              flush=True)
    fonts: dict[str, Any] = {}

    def _subset_fonts() -> None:
        from backend import font_subset
        fonts.update(font_subset.for_doc(doc, Path(output_dir) / "fonts"))

    font_thread = threading.Thread(target=_subset_fonts, name="font-subset",
                                   daemon=True)
    font_thread.start()

    # The timeline's filmstrip (UX7b) from the proxy, next to the cut
    # preview; best effort (make_filmstrip never raises).
    filmstrip_path = str(Path(output_dir) / FILMSTRIP_NAME)
    filmstrip: dict[str, Any] = {}

    def _filmstrip() -> None:
        meta = make_filmstrip(preview_source(normalized_path),
                              filmstrip_path, duration)
        if meta:
            filmstrip["meta"] = meta

    filmstrip_thread = threading.Thread(target=_filmstrip, name="filmstrip",
                                        daemon=True)
    filmstrip_thread.start()

    _stage("analyze.cuts", 95)
    preview_path: str | None = str(Path(output_dir) / "preview.mp4")
    if first_preview_wanted(proxy_path):
        _ffmpeg_cuts_preview(preview_source(normalized_path), segments,
                             preview_path)
    else:
        # The editor plays the proxy: no preview encode (a stale one of
        # a re-run in this folder is never stored either).
        Path(preview_path).unlink(missing_ok=True)
        preview_path = None
        print("[preview] first preview skipped: the editor plays the "
              "proxy; built on demand", flush=True)
    poster_path = str(Path(output_dir) / POSTER_NAME)
    poster_ok = make_poster(preview_source(normalized_path),
                            float(segments[0][0]) if segments else 0.0,
                            poster_path)
    font_thread.join()
    audio_thread.join()
    filmstrip_thread.join()

    return {
        "normalized_path": normalized_path,
        "preview_path": preview_path,
        "segments": segments,
        "subtitles": subtitles,
        "duration": duration,
        "cut_ranges": cut_ranges,
        "language": result.language,
        "scene_events": getattr(result, "scene_events", None) or [],
        "cut_suggestions": cut_suggestions_of(
            getattr(result, "cut_suggestions", None), segments, duration),
        "audio_warnings": warnings,
        "audio_levels": {
            "mean_db": audio_precheck.get("mean_db"),
            "max_db": audio_precheck.get("max_db"),
        },
        "doc": doc,
        "mezz_fps": round(mezz_fps, 4) if mezz_fps else None,
        "mezz_cfr": mezz_cfr,
        "proxy_fps": round(proxy_fps, 4) if proxy_fps else None,
        # The upload's frame as shown and the mezz's (what every render
        # is made from: the ceiling of an export's quality, exports.py
        # export_qualities).
        "source_size": _size_list(_display_size(input_path, streams.shape)),
        "video_size": _size_list(_video_size(normalized_path)),
        "made_square": streams.shape != 1,
        "audio_loudness": audio["loudness"],
        "peaks_path": peaks_path if audio["peaks"] else None,
        "poster_path": poster_path if poster_ok else None,
        "font_files": fonts,
        "format_warning": format_warning,
        "filmstrip_path": filmstrip_path if filmstrip else None,
        "filmstrip_meta": filmstrip.get("meta"),
    }


def _analysis_doc(result: Any, subtitles: list, cleaned: dict[int, str],
                  settings: dict, segments: list) -> dict | None:
    """The edit document of the analysis (backend/doc.py): the words
    before the caption-unit gluing with the LLM cleanup applied as a
    token diff, or — from an analysis without word timings — the units'
    words. None when it can't be built (logged): the job then opens
    like one from before the doc."""
    try:
        from backend import doc as edit_doc
        raw = getattr(result, "words", None)
        language = getattr(result, "language", None)
        if raw:
            words = edit_doc.words_from_transcript(
                raw, getattr(result, "fillers", None), language)
            words = edit_doc.apply_cleanup(words, subtitles, cleaned)
        else:
            words = edit_doc.words_from_units(subtitles, language)
        return edit_doc.build_doc(words, language, settings, segments=segments)
    except Exception as e:
        print(f"[doc] not built: {errors.failure_summary(e)}", flush=True)
        return None


# Job fields of an analysis result besides the ones every release wrote
# (UT3); the doc is committed through backend.doc.commit_change.
_ANALYSIS_FIELDS = ("mezz_fps", "mezz_cfr", "proxy_fps", "audio_loudness",
                    "format_warning", "cut_suggestions", "source_size",
                    "video_size", "made_square")


def analysis_fields(res: dict[str, Any]) -> dict[str, Any]:
    return {k: res[k] for k in _ANALYSIS_FIELDS if k in res}


# A suggestion the timeline already leaves out (all but this many
# seconds of it) is not offered.
_SUGGESTION_SLACK_S = 0.1


def cut_suggestions_of(items: list | None, segments: list, duration: float
                       ) -> list[dict[str, Any]]:
    """Suggested cuts (src.plugin_api AnalysisResult.cut_suggestions:
    what a command before any "Cleo start" would remove beyond
    src/scene_triggers.py IMPLICIT_CUT_MAX_S, {start, end}) as job
    cut_suggestions: {id, start, end, kind "voice_cmd"} in source
    seconds, within the video; one the segments already leave out (a
    later "Cleo finish", other cuts) is dropped. Not applied — the editor
    offers each one (owner decision: one tap confirms it)."""
    out: list[dict[str, Any]] = []
    for item in items or []:
        try:
            a = max(0.0, float(item["start"]))
            b = float(item["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if duration:
            b = min(b, float(duration))
        if not b > a:
            continue
        kept = sum(max(0.0, min(b, float(e)) - max(a, float(s)))
                   for s, e in segments or [])
        if kept <= _SUGGESTION_SLACK_S:
            continue
        out.append({"id": len(out), "start": round(a, 3), "end": round(b, 3),
                    "kind": "voice_cmd"})
    return out


def store_analysis_outputs(
    res: dict[str, Any], job_id: str,
    put: Callable[[Any, str, str], int],
    progress: Callable[[str, float], None] | None = None,
) -> dict[str, Any]:
    """Store everything an analysis made under the job's keys — the mezz,
    the editor proxy and the first preview when it made one (in that
    order, a "Saving…" tick before each), then store_analysis_extras —
    with put(path, key, content_type) -> size (the caller's store, fence
    and error handling).
    Returns the job fields: the keys, `media_bytes` {key: size} and the
    extras' fields. One function for both places an analysis is stored:
    the task queue's worker (backend/worker.py) and the Modal analysis
    (backend/modal_analyze.py), so both write the same keys."""
    from backend import media
    prefix = media.job_prefix(job_id)
    mezz = Path(res["normalized_path"])
    items = [(mezz, prefix + "mezz.mp4", "mezz_key")]
    proxy = mezz.with_name(PROXY_NAME)
    if proxy.is_file():
        items.append((proxy, prefix + "proxy.mp4", "proxy_key"))
    preview = res.get("preview_path")
    if preview and Path(preview).is_file():
        items.append((Path(preview), prefix + "preview/v1.mp4",
                      "preview_key"))
    fields: dict[str, Any] = {"media_bytes": {}}
    for i, (path, key, field_name) in enumerate(items):
        if progress is not None:
            progress(errors.stage_message("analyze.cuts", "Saving…"), 96 + i)
        size = put(path, key, "video/mp4")
        fields[field_name] = key
        fields["media_bytes"][key] = size
    extra, sizes = store_analysis_extras(res, job_id, put)
    fields.update(extra)
    fields["media_bytes"].update(sizes)
    return fields


def store_analysis_extras(
    res: dict[str, Any], job_id: str,
    put: Callable[[str, str, str], int],
) -> tuple[dict[str, Any], dict[str, int]]:
    """Store what the analysis made besides the videos — peaks.bin, the
    poster (UT5), the CJK font subsets and the filmstrip (best effort)
    — with put(path, key, content_type) -> size (the caller's store
    and error handling).
    Returns (job fields, {key: size})."""
    from backend import font_subset, media
    prefix = media.job_prefix(job_id)
    fields: dict[str, Any] = {}
    sizes: dict[str, int] = {}
    peaks = res.get("peaks_path")
    if peaks and Path(peaks).is_file():
        key = prefix + "peaks.bin"
        sizes[key] = put(peaks, key, "application/octet-stream")
        fields["peaks_key"] = key
    poster = res.get("poster_path")
    if poster and Path(poster).is_file():
        key = prefix + POSTER_NAME
        # best effort: the poster is optional (the editor seeks its video
        # instead), so a failed upload never fails the analysis
        try:
            sizes[key] = put(poster, key, "image/jpeg")
        except Exception as e:
            print(f"[poster] not stored: {type(e).__name__}: {e}", flush=True)
        else:
            fields["poster_key"] = key
    if res.get("font_files"):
        subsets, more = font_subset.store(res["font_files"], prefix, put)
        fields["font_subsets"] = subsets
        sizes.update(more)
    sprite, meta = res.get("filmstrip_path"), res.get("filmstrip_meta")
    if sprite and meta and Path(sprite).is_file():
        # Best effort: a failed upload leaves the job without thumbnails
        # (GET /jobs/{id}/filmstrip makes them later), never fails the
        # analysis. A fence (InterruptedError) still ends the attempt.
        key = prefix + FILMSTRIP_NAME
        try:
            sizes[key] = put(sprite, key, "image/jpeg")
            fields["filmstrip_key"] = key
            fields["filmstrip_meta"] = dict(meta)
        except InterruptedError:
            raise
        except Exception as e:
            print(f"[filmstrip] not stored: {type(e).__name__}: {e}",
                  flush=True)
    return fields, sizes


def _apply_segment_effects(
    input_path: str,
    output_path: str,
    segments: list[tuple[float, float] | list[float]],
    effects: list[dict],
) -> None:
    """Apply per-segment speed / fade / volume to the v1 primary.

    The primary (_concat_frame_exact) has every segment's frames back to
    back on its frame grid: segment N is frames F..F+n-1, n its frame
    count (_frame_plan). Each such slice gets its own chain, then they're
    concatenated again, frame-exact: a sped-up slice is resampled onto
    the grid and comes out exactly clip_frames() long, its audio exactly
    as long (captions_v2: the v2 render's rules). Effects supported:
      - speed: setpts + fps (video) + atempo (audio). Chained for >2x /
        <0.5x.
      - fadeIn / fadeOut: video fade + afade at slice boundary.
      - volume: audio scale.
    """
    from backend import captions_v2
    from plugins.premiere.video_editor_premiere import _burn_frame_rate
    from src.ffmpeg_utils import filter_complex_args
    if not segments or not effects:
        raise ValueError("nothing to apply")
    rate = _burn_frame_rate(input_path)
    if rate is None:
        raise ValueError("no frame rate")
    fps = float(rate)
    clips = captions_v2.clip_plan(segments, effects, fps)
    if not clips:
        raise ValueError("segments have zero total duration")
    # The slices in the primary's timeline: the cuts' fades are in it
    # already (_concat_frame_exact), only the effects are added here.
    tl, f0 = [], 0
    for c in clips:
        n = round((c["end"] - c["start"]) * fps)
        tl.append({**c, "start": f0 / fps, "end": (f0 + n) / fps,
                   "first": f0, "frames": n,
                   "cut_before": False, "cut_after": False})
        f0 += n
    k = len(tl)
    parts = (["[0:v]null[vs0]"] if k == 1 else
             ["[0:v]split=" + str(k) + "".join(f"[vs{i}]" for i in range(k))])
    for i, c in enumerate(tl):
        v = [(f"[vs{i}]trim=start_frame={c['first']}:"
              f"end_frame={c['first'] + c['frames']}"),
             "setpts=PTS-STARTPTS"]
        if abs(c["speed"] - 1.0) > 1e-3:
            v.append(f"setpts=PTS/{c['speed']:.6f}")
        m = captions_v2.clip_frames(c, fps)
        # exactly clip_frames(): onto the grid, one cloned frame of
        # headroom, then cut
        v.append(f"fps={rate.numerator}/{rate.denominator},"
                 f"tpad=stop_mode=clone:stop=1,trim=end_frame={m}")
        d = m / fps
        if c["fadeIn"] > 0:
            v.append(f"fade=t=in:st=0:d={captions_v2._f(min(c['fadeIn'], d / 2))}")
        if c["fadeOut"] > 0:
            fo = min(c["fadeOut"], d / 2)
            v.append(f"fade=t=out:st={captions_v2._f(max(0.0, d - fo))}"
                     f":d={captions_v2._f(fo)}")
        parts.append(",".join(v) + f"[v{i}]")
    parts.append("".join(f"[v{i}]" for i in range(k))
                 + f"concat=n={k}:v=1:a=0,{_to_tv(input_path)}[outv]")
    audio = _has_audio(input_path)
    if audio:
        parts += captions_v2.audio_graph(tl, fps, source=0)
    graph_args, script_path = filter_complex_args(";".join(parts))
    cmd = [
        get_ffmpeg_path(), "-hide_banner", "-v", "error", "-y",
        *_threads(),
        "-i", input_path,
        *graph_args,
        "-map", "[outv]",
        *(["-map", "[aout]", "-c:a", "aac", "-b:a", "320k"] if audio else []),
        "-c:v", "libx264", "-preset", "fast", "-crf", "18",
        *_threads(),
        *BT709_TV_ARGS,
        "-r", f"{rate.numerator}/{rate.denominator}",
        "-movflags", "+faststart",
        output_path,
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True,
                                timeout=1800, check=False)
    finally:
        if script_path:
            with contextlib.suppress(OSError):
                os.unlink(script_path)
    if result.returncode != 0:
        raise RuntimeError(
            f"ffmpeg segment-effects failed: {result.stderr[-800:]}"
        )


class NoSpeechError(RuntimeError):
    """The analysis found no speech to cut and caption (music only,
    silence, a screen recording without a mic). A content failure with
    a user-facing code: the web backend stores `code` as the job's
    error_code, and credits the minutes back when less than
    NO_SPEECH_REFUND_S of speech was detected (`speech_seconds`). The
    message stays the English sentence old clients match on."""

    code = "no_speech"

    def __init__(self, message: str = "No speech detected in the video.",
                 speech_seconds: float = 0.0) -> None:
        super().__init__(message)
        self.speech_seconds = float(speech_seconds or 0.0)


class RenderUnavailableError(RuntimeError):
    """The render worker (Modal) still failed after its retries and the
    local fallback is off. The web backend turns any render exception
    into `render_failed` (job back to review; renders aren't charged)
    and stores str(e) as the job's error — so with a `code` the text
    starts with it: "render_unavailable: …" (Modal can't run renders
    now: spend limit, quota, credentials, not deployed, nothing
    scheduled) or "render_timeout: …" (no result in time). `refused`:
    Modal didn't take the last call (modal_refused), so with the task
    queue the export waits for it instead of failing."""

    def __init__(self, message: str, code: str | None = None,
                 refused: bool = False) -> None:
        super().__init__(f"{code}: {message}" if code else message)
        self.code = code
        self.refused = refused


def _env_flag(name: str) -> bool | None:
    v = os.environ.get(name, "").strip().lower()
    if v in ("1", "true", "yes", "on"):
        return True
    if v in ("0", "false", "no", "off"):
        return False
    return None


def _modal_configured() -> bool:
    return bool(os.environ.get("MODAL_TOKEN_ID"))


def local_render_fallback_enabled() -> bool:
    """May a render run in-process (MoviePy burn on the API box)?

    CLEO_LOCAL_RENDER_FALLBACK=1/0; unset = only when Modal isn't
    configured (local dev). With Modal on, a Modal outage must not move
    ~12 CPU-s per output second and ~1.4 GB RSS per render onto the API
    box, exactly when it is busiest.
    """
    flag = _env_flag("CLEO_LOCAL_RENDER_FALLBACK")
    return (not _modal_configured()) if flag is None else flag


def _modal_retry_delays() -> list[float]:
    """Backoff before each Modal retry: CLEO_MODAL_RETRY_DELAYS, seconds,
    comma-separated. Default "10,30" = up to 2 retries (3 attempts)."""
    raw = os.environ.get("CLEO_MODAL_RETRY_DELAYS", "10,30")
    try:
        return [max(0.0, float(x)) for x in raw.split(",") if x.strip()]
    except ValueError:
        return [10.0, 30.0]


_log = logging.getLogger(__name__)

# Modal's own hard cap per render call (modal_render.py render_r2
# `timeout=`; render_burn_concat, the default volume path, still has
# 1800 — DEPLOY.md: renders over ~30 min only work with render_r2).
_MODAL_FUNCTION_TIMEOUT_S = 3600.0
# What render_r2 needs for a second of finished video, in seconds: 0.75
# measured (Dec 2026, 1080p: 45 s a minute, 15 s to start), and a fifth on
# top for a slow container.
_RENDER_S_PER_OUTPUT_S = 0.9


def longest_render_s() -> float:
    """The longest video (output seconds) a render surely finishes before
    Modal stops it: about 66 minutes."""
    return _MODAL_FUNCTION_TIMEOUT_S / _RENDER_S_PER_OUTPUT_S


# Workspace-level problems every retry would hit the same way, only
# 10 + 30 s later: the spend limit or a quota (ResourceExhaustedError —
# spawn raises it once the billing-cycle limit is reached), missing or
# revoked credentials (AuthError, PermissionDeniedError). NotFoundError
# (render app / volume not deployed) joins them except while
# downloading, where it is just a missing output file.
_MODAL_UNAVAILABLE = frozenset(
    {"ResourceExhaustedError", "AuthError", "PermissionDeniedError"})
# Modal's API can't be reached or doesn't answer, after the client's own
# three retries (modal/_utils/grpc_utils.py): its ConnectionError, a gRPC
# status UNAVAILABLE / DEADLINE_EXCEEDED (ServiceError) or INTERNAL, a
# connection cut mid-request.
_MODAL_AWAY = frozenset({"ConnectionError", "ServiceError", "InternalError",
                         "StreamTerminatedError"})


def modal_refused(exc: BaseException, called: bool) -> bool:
    """Did Modal not take the call? Then nothing ran, nothing is billed and
    every other video meets the same wall: no failure of this one, it
    waits for free (taskq.PROVIDER_MODAL). `called`: spawn() returned a
    call. Strict on purpose: a call that did run (a crashed or silent
    container, a timeout, the work's own error) costs an attempt or is
    final, or a video that kills every container would be tried for hours;
    so does one we asked for wrongly (its arguments, not deployed)."""
    if getattr(exc, "started", None) is False:
        return True         # waited for, and never started
    return not called and (
        type(exc).__name__ in _MODAL_UNAVAILABLE | _MODAL_AWAY
        or isinstance(exc, (ConnectionError, TimeoutError)))


# modal's client retries a throttled RPC (RESOURCE_EXHAUSTED with a
# server retry policy) for as long as the server keeps throttling: its
# `max_throttle_wait` config defaults to None = no limit, and neither
# the poll's timeout nor Retry.attempt_timeout stops it
# (modal/_utils/grpc_utils.py _retry_transient_errors). A long throttle
# on spawn (FunctionMap), a poll (FunctionGetOutputs), cancel or
# get_call_graph would hold the render thread past its deadline. Capped
# here unless the operator set MODAL_MAX_THROTTLE_WAIT; the client then
# raises ResourceExhaustedError → render_unavailable.
_MODAL_MAX_THROTTLE_WAIT_S = "60"


def _bound_modal_throttling() -> None:
    """Before any Modal RPC: cap the client's throttle retries (modal
    reads its config from the environment on every RPC)."""
    os.environ.setdefault("MODAL_MAX_THROTTLE_WAIT",
                          _MODAL_MAX_THROTTLE_WAIT_S)


class _ModalGiveUp(Exception):
    """Internal: end this render now, no retry. `code` becomes the
    RenderUnavailableError code; started=False: the call never ran (so
    Modal billed nothing for it)."""

    def __init__(self, code: str, reason: str,
                 started: bool | None = None) -> None:
        super().__init__(reason)
        self.code = code
        self.started = started


def _env_seconds(name: str, default: float) -> float:
    try:
        return max(0.0, float(os.environ.get(name, "").strip() or default))
    except ValueError:
        return default


def _modal_deadline_s(segments: list[tuple[float, float]],
                      mezz_bytes: int | None = None) -> float:
    """How long one Modal call may take from spawn to result before it
    is cancelled: CLEO_MODAL_DEADLINE_S_BASE (240) + CLEO_MODAL_DEADLINE_
    S_PER_S (6) × output seconds + CLEO_MODAL_DEADLINE_S_PER_GB (60) ×
    the mezz's GB (render_r2 downloads it, and uploads outputs of about
    that size, inside the call), at most CLEO_MODAL_DEADLINE_S_MAX
    (Modal's 3600 s function timeout + 120 s to get scheduled; the volume
    path's render_burn_concat is capped by Modal at 1800 s whatever this
    says — renders that need longer fail there with render_timeout). It is
    for calls that never produce a result (never scheduled, lost) or
    render far slower than normal — without it the render thread waited
    forever and held its render slot. 0 is no "off" switch (it would
    fail every render at once): a MAX of 0, or a BASE + PER_S of 0,
    falls back to the defaults."""
    out_s = sum(max(0.0, float(e) - float(s)) for s, e in segments)
    default_cap = _MODAL_FUNCTION_TIMEOUT_S + 120.0
    cap = _env_seconds("CLEO_MODAL_DEADLINE_S_MAX", default_cap) or default_cap
    base = _env_seconds("CLEO_MODAL_DEADLINE_S_BASE", 240.0)
    per_s = _env_seconds("CLEO_MODAL_DEADLINE_S_PER_S", 6.0)
    per_gb = _env_seconds("CLEO_MODAL_DEADLINE_S_PER_GB", 60.0)
    gb = max(0.0, float(mezz_bytes or 0)) / 1e9
    deadline = base + per_s * out_s
    if deadline <= 0:
        deadline = 240.0 + 6.0 * out_s
    return min(deadline + per_gb * gb, cap)


def _modal_give_up(exc: BaseException, phase: str) -> tuple[str, str] | None:
    """(code, reason) when a failed attempt must not be retried, else
    None (retry after the CLEO_MODAL_RETRY_DELAYS backoff).

    A deadline miss (render_timeout) is deliberately NOT retried either:
    the call was then either never scheduled — a capacity / billing
    problem another spawn won't fix — or rendering far slower than
    normal, and a retry would double the worst-case wait (2 × ~32 min)
    while the user stares at a progress bar. Same for Modal's own
    FunctionTimeoutError and for the time limits inside a v2 render
    (captions_v2.CaptionTimeoutError): the same render hits the same cap
    again."""
    if isinstance(exc, _ModalGiveUp):
        return exc.code, str(exc)
    name = type(exc).__name__
    if name in ("FunctionTimeoutError", "CaptionTimeoutError"):
        return "render_timeout", f"{name}: {exc}"
    if name in _MODAL_UNAVAILABLE or (name == "NotFoundError"
                                      and phase != "download"):
        return "render_unavailable", f"{name}: {exc}"
    return None


def _modal_alert(code: str, reason: str) -> None:
    """One loud line per render Modal couldn't do: stdout like the other
    [modal] lines, and logging.ERROR so an error tracker's logging
    integration (Sentry) reports it."""
    title = ("RENDER UNAVAILABLE" if code == "render_unavailable"
             else "RENDER TIMEOUT")
    line = f"[modal] {title} — {reason}"
    print(line, flush=True)
    _log.error(line)


def _out_of_attempts(attempt: int, last_exc: BaseException | None,
                     refused: bool) -> RenderUnavailableError:
    """The end of a render whose attempts all failed; loud when Modal
    can't be reached (the owner hears of an outage from the log)."""
    reason = (f"Modal render failed after {attempt} attempt(s): "
              f"{type(last_exc).__name__}: {last_exc}")
    if refused:
        _modal_alert("render_unavailable", reason)
    return RenderUnavailableError(reason, refused=refused)


def _is_poll_timeout(exc: BaseException) -> bool:
    """FunctionCall.get(timeout=…) has no result yet. modal 1.x raises
    the builtin TimeoutError there (modal/_functions.py poll_function);
    compared by exact class name, because the subclasses of
    modal.exception.TimeoutError mean something else: OutputExpiredError
    (no result will ever come), FunctionTimeoutError (Modal's cap)."""
    return type(exc).__name__ == "TimeoutError"


def _modal_call_state(fn, call, log: bool = True) -> str:
    """'started', 'stuck' or 'unknown' for a spawned call without a
    result yet. FunctionCall.get_call_graph() is best-effort and may lag
    (Modal's docs), and its PENDING status covers queued and running —
    so it is only trusted to say 'started' (a container was assigned).
    'stuck' needs Function.get_current_stats() (live, per function) to
    report no container at all: then nothing can be running this call.
    Other renders' containers running → 'unknown' (it may just wait in
    line; the deadline still applies)."""
    try:
        for info in call.get_call_graph() or []:
            if getattr(info, "task_id", "") or int(getattr(info, "status", 0)):
                return "started"
    except Exception:
        pass
    try:
        runners = int(fn.get_current_stats().num_total_runners)
    except Exception as e:
        if log:
            print(f"[modal] can't tell whether the call started: "
                  f"{type(e).__name__}: {e}", flush=True)
        return "unknown"
    return "stuck" if runners == 0 else "unknown"


def _await_modal_call(
    fn,
    call,
    t0: float,
    deadline_s: float,
    n_clips: int,
    _stage,
    cancel_check: Callable[[], bool] | None = None,
    on_started: Callable[[], None] | None = None,
):
    """call.get(), bounded. Polls every CLEO_MODAL_POLL_S (10 s). Every
    CLEO_MODAL_HEARTBEAT_S (300 s; 0 = never) it writes the elapsed time
    to the job, so a long render still moves the job's updated_at
    (cost_test.py's stall check) — no screen shows it, and a write every
    poll would keep the dashboard from backing off its status polling
    (it slows down after 60 s without a change). Raises _ModalGiveUp
    render_timeout at t0 + deadline_s, and render_unavailable when the
    call still hasn't started after CLEO_MODAL_START_TIMEOUT_S (120 s;
    0 = don't check) on two probes in a row. `on_started` hears once that
    a container has the call: then it is probed from the first poll on.
    The caller cancels the call on any exception."""
    poll_s = max(0.01, _env_seconds("CLEO_MODAL_POLL_S", 10.0))
    start_s = _env_seconds("CLEO_MODAL_START_TIMEOUT_S", 120.0)
    beat_s = _env_seconds("CLEO_MODAL_HEARTBEAT_S", 300.0)
    last_beat = t0
    started = False
    stuck = 0
    probes = 0
    while True:
        if cancel_check and cancel_check():
            raise InterruptedError("Cancelled")
        remaining = t0 + deadline_s - time.monotonic()
        if remaining <= 0:
            raise _ModalGiveUp(
                "render_timeout",
                f"no result from Modal within {deadline_s:.0f} s")
        wait_s = min(poll_s, remaining)
        t_poll = time.monotonic()
        try:
            return call.get(timeout=wait_s)
        except Exception as e:
            # Modal's "no result yet" comes only after the whole wait
            # (pop_function_call_outputs loops until then). A TimeoutError
            # sooner is the render's own (remote) exception, which every
            # further get() returns at once: an ordinary failed attempt —
            # polling on would spin on it until the deadline.
            if not (_is_poll_timeout(e)
                    and time.monotonic() - t_poll >= wait_s / 2):
                raise
        now = time.monotonic()
        elapsed = now - t0
        if beat_s > 0 and now - last_beat >= beat_s:
            last_beat = now
            _stage(errors.stage_message(
                "render.encode", f"Rendering {n_clips} clip(s) on Modal… "
                f"{int(elapsed) // 60}:{int(elapsed) % 60:02d}", n=n_clips), 10)
        late = 0 < start_s <= elapsed
        if not started and (late or on_started is not None):
            # A probe every poll until it is known; a failing one is
            # logged at most every 30th probe (~5 min), not every poll.
            state = _modal_call_state(fn, call, log=probes % 30 == 0)
            probes += 1
            started = state == "started"
            if started and on_started is not None:
                on_started()
            stuck = stuck + 1 if state == "stuck" and late else 0
            if stuck >= 2:
                raise _ModalGiveUp(
                    "render_unavailable",
                    f"Modal hasn't started the render after "
                    f"{elapsed:.0f} s and runs no container for it "
                    "(spend limit, quota or capacity?)",
                    started=False)


# Volume transfers (upload of the source, download of the outputs).
# modal's block GETs / PUTs have no read timeout — Volume.read_file and
# the block uploads retry with attempt_timeout=None on an aiohttp session
# built with ClientTimeout(total=None) — so one stalled connection would
# block the render thread (and its slot) forever. Upload: at most
# _MODAL_UPLOAD_S_BASE + the file at _MODAL_UPLOAD_MIN_BPS; download: at
# most CLEO_MODAL_TRANSFER_IDLE_S (300; 0 = no idle check) without a new
# block (8 MiB); both at most CLEO_MODAL_TRANSFER_S_MAX (3600).
_MODAL_UPLOAD_S_BASE = 300.0
_MODAL_UPLOAD_MIN_BPS = 2_000_000


class _TransferAbandoned(Exception):
    """Raised inside a transfer thread that was given up on."""


def _modal_transfer_max_s() -> float:
    # 0 is no "off" switch (it would fail every transfer at once).
    return _env_seconds("CLEO_MODAL_TRANSFER_S_MAX", 3600.0) or 3600.0


def _modal_upload_limit_s(path: str) -> float:
    try:
        nbytes = os.path.getsize(path)
    except OSError:
        nbytes = 0
    return min(_MODAL_UPLOAD_S_BASE + nbytes / _MODAL_UPLOAD_MIN_BPS,
               _modal_transfer_max_s())


def _run_modal_transfer(
    work: Callable[[Callable[[], None]], None],
    what: str,
    limit_s: float,
    idle_s: float = 0.0,
    cancel_check: Callable[[], bool] | None = None,
) -> None:
    """Run work(tick) in a helper thread and wait at most limit_s for it
    — and, with idle_s, at most idle_s between two tick() calls (work
    calls tick() after each piece of data). Raises _ModalGiveUp
    render_timeout when it isn't done in time and InterruptedError on
    the user's cancel; work's own exception is re-raised here. A thread
    given up on is left behind (daemon): its next tick() raises, so it
    writes nothing more once it wakes up."""
    stop = threading.Event()
    last = [time.monotonic()]
    box: dict[str, BaseException] = {}

    def tick() -> None:
        if stop.is_set():
            raise _TransferAbandoned(what)
        last[0] = time.monotonic()

    def run() -> None:
        try:
            work(tick)
        except BaseException as e:  # noqa: BLE001 — handed to the waiter
            box["exc"] = e

    t0 = time.monotonic()
    th = threading.Thread(target=run, name=f"modal-{what}", daemon=True)
    th.start()
    step = min(1.0, max(0.01, _env_seconds("CLEO_MODAL_POLL_S", 10.0)))
    while True:
        th.join(step)
        if not th.is_alive():
            break
        if cancel_check and cancel_check():
            stop.set()
            raise InterruptedError("Cancelled")
        now = time.monotonic()
        if now - t0 >= limit_s:
            reason = f"Modal {what} not done within {limit_s:.0f} s"
        elif idle_s > 0 and now - last[0] >= idle_s:
            reason = f"Modal {what} stalled: no data for {now - last[0]:.0f} s"
        else:
            continue
        stop.set()
        raise _ModalGiveUp("render_timeout", reason)
    if "exc" in box:
        raise box["exc"]


# ── Modal volume folders ─────────────────────────────────────────────
# Each render copies the normalized source (and its outputs) into a
# random /<folder> of the Modal volume. _try_modal_render removes it when
# it ends, but a process killed mid-render (deploy after the shutdown
# grace) never gets there, and a call that could not be cancelled may
# still write into it later. So every folder is recorded in a ledger on
# the work volume before anything is uploaded — one empty marker file
# per folder, set by the web backend (MODAL_LEDGER_DIR) — and
# sweep_modal_folders() removes what is left (at boot and hourly).
MODAL_LEDGER_DIR: str | None = None
_MODAL_VOLUME = "cleocuts-render-volume"
# A marker stays until its folder can no longer be written to: longer
# than any call of it can run (3 attempts × the ~32 min call deadline,
# _modal_deadline_s, + backoff). A render that left something behind
# (an uncancelled call, a stalled upload) refreshes its marker as it
# ends, so the age counts from then.
_MODAL_ORPHAN_AGE_S = 2 * 3600
_MODAL_ACTIVE: set[str] = set()   # folders of renders running here
_MODAL_LOCK = threading.Lock()


def _modal_ledger_path(folder: str) -> Path | None:
    return Path(MODAL_LEDGER_DIR) / folder if MODAL_LEDGER_DIR else None


def _modal_ledger_add(folder: str) -> None:
    path = _modal_ledger_path(folder)
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    except OSError as e:  # bookkeeping never fails a render
        print(f"[modal] could not record volume folder {folder}: {e}",
              flush=True)


def _modal_ledger_drop(folder: str) -> None:
    path = _modal_ledger_path(folder)
    if path is not None:
        path.unlink(missing_ok=True)


def _remove_modal_folder(vol, folder: str) -> bool:
    """Delete /<folder> from the volume. True once it is gone."""
    try:
        vol.remove_file(f"/{folder}", recursive=True)
    except Exception as e:
        if type(e).__name__ == "NotFoundError":
            return True
        print(f"[modal] removing volume folder {folder} failed: {e}",
              flush=True)
        return False
    return True


def _note_call(call: Any, on_spawned: Callable[[str], None] | None) -> None:
    """`on_spawned` with the call's id: whoever comes after this process can
    stop it. Never fails the work."""
    call_id = getattr(call, "object_id", None)
    if on_spawned is None or not call_id:
        return
    try:
        on_spawned(str(call_id))
    except Exception as e:
        print(f"[modal] noting a render's call failed: "
              f"{errors.failure_summary(e)}", flush=True)


def _cancel_modal_call(call) -> bool:
    """Stop a failed attempt's call, so it can't keep writing into the
    folder the next attempt renders into. True if Modal confirmed."""
    try:
        call.cancel()
        return True
    except Exception as e:
        print(f"[modal] cancelling the failed call failed: "
              f"{errors.failure_summary(e)}", flush=True)
        return False


def sweep_modal_folders(now: float | None = None) -> int:
    """Remove the volume folders in the ledger that no render of this
    process uses (left by a restart or an uncancelled call); a marker
    is dropped once its folder is gone and older than
    _MODAL_ORPHAN_AGE_S. Returns the number of markers dropped."""
    ledger = Path(MODAL_LEDGER_DIR) if MODAL_LEDGER_DIR else None
    if ledger is None or not ledger.is_dir() or not _modal_configured():
        return 0
    now = time.time() if now is None else now
    with _MODAL_LOCK:
        active = set(_MODAL_ACTIVE)
    markers = [p for p in ledger.iterdir()
               if p.is_file() and p.name not in active]
    if not markers:
        return 0
    _bound_modal_throttling()
    try:
        import modal
        vol = modal.Volume.from_name(_MODAL_VOLUME)
    except Exception as e:
        print(f"[modal] volume sweep skipped: {e}", flush=True)
        return 0
    dropped = 0
    for marker in markers:
        try:
            age = now - marker.stat().st_mtime
        except OSError:
            continue
        if _remove_modal_folder(vol, marker.name) and age > _MODAL_ORPHAN_AGE_S:
            marker.unlink(missing_ok=True)
            dropped += 1
    return dropped


def _try_modal_render(
    normalized_path: str,
    segments: list[tuple[float, float]],
    subtitles: list[dict],
    caption_preset: str,
    cut_style: str,
    language: str | None,
    output_formats: list[str],
    primary_out_path: str,
    thumbnail_out_path: str,
    output_dir: str,
    _stage,
    cancel_check: Callable[[], bool] | None = None,
) -> bool:
    """Offload the burn+concat step to a Modal.com worker.

    Returns False if Modal isn't configured (MODAL_TOKEN_ID unset), True
    once the outputs are on disk. A failed attempt (outage, crashed
    container) is retried after the CLEO_MODAL_RETRY_DELAYS backoff;
    when all attempts failed it raises RenderUnavailableError and the
    caller decides whether a local render may take over
    (local_render_fallback_enabled). Never silently returns False after
    a failure, and never waits forever: each call is bounded by
    _modal_deadline_s and each volume transfer by _run_modal_transfer
    (→ code render_timeout), throttled RPCs by MODAL_MAX_THROTTLE_WAIT
    (_bound_modal_throttling), and a spend limit / quota / auth /
    not-deployed error or a call Modal doesn't start fails at once,
    without retries (→ code render_unavailable) — see _modal_give_up.
    """
    if not _modal_configured():
        return False
    _bound_modal_throttling()
    try:
        import modal
    except ImportError as e:
        raise RenderUnavailableError("modal package not installed") from e

    import uuid
    from backend import costs

    # The volume folder of this render (Modal's `job_id` parameter).
    job_id = uuid.uuid4().hex[:12]
    input_filename = os.path.basename(normalized_path)
    delays = _modal_retry_delays()
    attempts = len(delays) + 1
    deadline_s = _modal_deadline_s(segments)
    vol = None
    uploaded = False
    touched = False     # something may be in /<job_id> on the volume
    abandoned = False   # a call that may still write there wasn't cancelled
    last_exc: BaseException | None = None
    refused = False
    attempt = 0
    with _MODAL_LOCK:
        _MODAL_ACTIVE.add(job_id)
    _modal_ledger_add(job_id)
    try:
        for attempt in range(1, attempts + 1):
            phase = "upload"
            call = None
            try:
                if vol is None:
                    vol = modal.Volume.from_name(_MODAL_VOLUME)
                if not uploaded:
                    _stage(errors.stage_message(
                        "render.prepare", "Uploading to Modal storage…"), 5)
                    # Stream file into Modal Volume — no Railway RAM spike
                    # from reading the whole file. Volume SDK chunks it
                    # internally. force: a retry may overwrite a partial
                    # upload of the failed attempt.
                    touched = True

                    def _upload(tick, vol=vol):
                        with vol.batch_upload(force=True) as batch:
                            batch.put_file(normalized_path,
                                           f"/{job_id}/{input_filename}")
                    try:
                        _run_modal_transfer(
                            _upload, "upload",
                            _modal_upload_limit_s(normalized_path),
                            cancel_check=cancel_check)
                    except (_ModalGiveUp, InterruptedError):
                        # The upload left behind may still land in the
                        # folder: keep its ledger marker for the sweep.
                        abandoned = True
                        raise
                    uploaded = True

                phase = "render"
                _stage(errors.stage_message(
                    "render.encode",
                    f"Rendering {len(segments)} clip(s) on Modal…",
                    n=len(segments)), 10)
                if cancel_check and cancel_check():
                    # Cancelled meanwhile (a backoff): no container for it.
                    raise InterruptedError("Cancelled")
                # Modal 1.x renamed lookup → from_name
                fn = modal.Function.from_name(
                    "cleocuts-render", "render_burn_concat")
                _modal_t0 = time.monotonic()
                billed = True
                try:
                    # spawn + get (not remote): a failed attempt's call can
                    # be cancelled before the retry renders into the same
                    # folder — it may only have failed on our side.
                    call = fn.spawn(
                        job_id=job_id,
                        input_filename=input_filename,
                        segments=[[float(s), float(e)] for s, e in segments],
                        subtitles=subtitles,
                        caption_preset=caption_preset,
                        cut_style=cut_style,
                        language=language,
                        output_formats=list(output_formats),
                    )
                    result_map = _await_modal_call(
                        fn, call, _modal_t0, deadline_s, len(segments),
                        _stage, cancel_check)
                except BaseException as e:
                    billed = call is not None and getattr(
                        e, "started", None) is not False
                    if call is None or not _cancel_modal_call(call):
                        abandoned = True
                    raise
                finally:
                    # Failed attempts are billed by Modal too (a call
                    # that never started isn't).
                    if billed:
                        costs.record_modal(time.monotonic() - _modal_t0)

                phase = "download"
                _stage(errors.stage_message(
                    "render.finish", "Downloading from Modal…"), 88)
                _run_modal_transfer(
                    lambda tick, vol=vol, result_map=result_map:
                        _download_modal_outputs(
                            vol, job_id, result_map, primary_out_path,
                            thumbnail_out_path, output_dir, tick=tick),
                    "download", _modal_transfer_max_s(),
                    idle_s=_env_seconds("CLEO_MODAL_TRANSFER_IDLE_S", 300.0),
                    cancel_check=cancel_check)
                print(f"[modal] render complete for job {job_id} "
                      f"(attempt {attempt}/{attempts})", flush=True)
                return True
            except InterruptedError:
                raise   # cancelled by the user: no retry, no alert
            except Exception as e:
                last_exc = e
                refused = modal_refused(e, call is not None)
                costs.record_event("modal_failed")
                print(f"[modal] render attempt {attempt}/{attempts} failed: "
                      + errors.failure_summary(
                          e, code=errors.render_error_code(e))
                      + f"\n{errors.failure_frames(e)}", flush=True)
                verdict = _modal_give_up(e, phase)
                if verdict is not None:
                    code, reason = verdict
                    _modal_alert(code, reason)
                    raise RenderUnavailableError(reason, code=code,
                                                 refused=refused) from e
                if attempt >= attempts:
                    break
                delay = delays[attempt - 1]
                _stage(errors.stage_message(
                    "render.encode", "Render worker unavailable, retrying in "
                    f"{delay:.0f} s…", retry_s=round(delay)), 10)
                waited = 0.0
                while waited < delay:
                    if cancel_check and cancel_check():
                        raise InterruptedError("Cancelled")
                    step = min(1.0, delay - waited)
                    time.sleep(step)
                    waited += step
        raise _out_of_attempts(attempt, last_exc, refused) from last_exc
    finally:
        # Drop this job's files from the volume so it doesn't accumulate
        # — after failures too, not only on success. Non-fatal: what
        # can't be removed now stays in the ledger for the sweep.
        with _MODAL_LOCK:
            _MODAL_ACTIVE.discard(job_id)
        gone = not touched or (vol is not None
                               and _remove_modal_folder(vol, job_id))
        if gone and not abandoned:
            _modal_ledger_drop(job_id)
        elif abandoned:
            _modal_ledger_add(job_id)   # restart the marker's age


def _download_modal_outputs(
    vol,
    job_id: str,
    result_map: dict[str, str],
    primary_out_path: str,
    thumbnail_out_path: str,
    output_dir: str,
    tick: Callable[[], None] | None = None,
) -> None:
    """Stream each result file out of the Modal Volume. Each file goes to
    a temp name first, so a download that dies half-way never replaces
    the outputs of an earlier successful render. tick() is called after
    every block and before each output is put in place: it raises once
    _run_modal_transfer gave up on this download. The temp name is
    unique, so a download left behind never touches another one's."""
    import uuid

    tick = tick or (lambda: None)
    # result_map is {"primary": "output.mp4", "_thumbnail": "thumbnail.jpg", "9:16": "output_9-16.mp4", ...}
    primary_fname = result_map.get("primary")
    if not primary_fname:
        raise RuntimeError("Modal returned no primary output")
    for fmt in ["primary"] + [f for f in result_map if f != "primary"]:
        fname = result_map[fmt]
        if fmt == "primary":
            local_out = primary_out_path
        elif fmt == "_thumbnail":
            local_out = thumbnail_out_path
        else:
            local_out = str(
                Path(output_dir) / f"cleo_output_{fmt.replace(':', '-')}.mp4"
            )
            if fname == primary_fname and Path(primary_out_path).exists():
                # Same file as the primary (export already had the
                # target size) — link it instead of downloading twice.
                tick()
                Path(local_out).unlink(missing_ok=True)
                try:
                    os.link(primary_out_path, local_out)
                except OSError:
                    shutil.copyfile(primary_out_path, local_out)
                continue
        part = f"{local_out}.{uuid.uuid4().hex[:8]}.part"
        try:
            with open(part, "wb") as out_f:
                for chunk in vol.read_file(f"/{job_id}/{fname}"):
                    out_f.write(chunk)
                    tick()
            tick()
            os.replace(part, local_out)
        finally:
            Path(part).unlink(missing_ok=True)


def _apply_extra_cuts(
    segments: list[tuple[float, float]],
    extra_cuts: list[tuple[float, float]],
) -> list[tuple[float, float]]:
    """Subtract extra cut ranges from the existing speech segments.

    Used to fold LLM bad-take ranges into the segments after the regular
    pipeline computed silence/filler/voice-trigger cuts.
    """
    out: list[tuple[float, float]] = list(segments)
    for cs, ce in extra_cuts:
        new: list[tuple[float, float]] = []
        for s, e in out:
            if ce <= s or cs >= e:
                new.append((s, e))
            elif cs <= s and ce >= e:
                continue
            elif cs <= s:
                new.append((ce, e))
            elif ce >= e:
                new.append((s, cs))
            else:
                new.append((s, cs))
                new.append((ce, e))
        out = new
    return [(s, e) for (s, e) in out if e - s > 0.05]


def _invert_segments(
    segments: list[tuple[float, float]],
    duration: float,
) -> list[dict]:
    """Compute the removed-time ranges, ordered, with stable IDs.

    These are what the user sees on the cut-timeline. Each cut gets an
    integer id so the frontend can pass back which ones to "undo".
    """
    cuts: list[dict] = []
    cursor = 0.0
    for start, end in segments:
        if start - cursor > 0.05:
            cuts.append({
                "start": round(cursor, 3),
                "end": round(start, 3),
            })
        cursor = end
    if duration - cursor > 0.05:
        cuts.append({"start": round(cursor, 3), "end": round(duration, 3)})
    for i, c in enumerate(cuts):
        c["id"] = i
    return cuts


def _segments_from_disabled_cuts(
    original_segments: list[tuple[float, float]],
    cut_ranges: list[dict],
    disabled_ids: list[int],
    duration: float,
) -> list[tuple[float, float]]:
    """Rebuild segments after the user un-checked some cuts.

    For each disabled cut we extend the kept-segments to re-include
    that range, then merge adjacent / overlapping ones.
    """
    if not disabled_ids:
        return original_segments
    disabled_set = {int(i) for i in disabled_ids}
    re_added = [
        (c["start"], c["end"]) for c in cut_ranges
        if c["id"] in disabled_set
    ]
    merged = sorted(list(original_segments) + re_added)
    out: list[tuple[float, float]] = []
    for s, e in merged:
        if out and s <= out[-1][1] + 0.05:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return [(max(0.0, s), min(duration, e)) for s, e in out if e - s > 0.05]


_DEFAULT_FX = {"speed": 1.0, "fadeIn": 0.0, "fadeOut": 0.0, "volume": 1.0}


def _merge_for_render(
    segments: list,
    effects: list[dict],
    min_gap: float = 0.3,
) -> tuple[list[tuple[float, float]], list[dict]]:
    """Merge clips separated by a tiny FORWARD gap (<= min_gap) into one,
    once, up front — so the burned video, the rebuilt audio and the
    per-segment effects pass all see the same clip boundaries.

    (Previously only the video burn merged, so audio / effect slices
    were computed from the unmerged durations and drifted by the sum
    of the merged gaps.) Two clips are only merged when neither has a
    fade and their speed/volume match, so each merged clip still has a
    single, correct effect. Effects are returned aligned 1:1 with the
    merged segments; a mismatched effects list is ignored.
    """
    segs = [(float(s), float(e)) for s, e in segments]
    if len(effects) != len(segs):
        effects = []
    fx = [dict(_DEFAULT_FX, **(effects[i] if effects else {})) for i in range(len(segs))]
    if not segs:
        return [], []
    out_s = [list(segs[0])]
    out_fx = [fx[0]]
    for (s, e), f in zip(segs[1:], fx[1:]):
        prev = out_fx[-1]
        gap = s - out_s[-1][1]
        mergeable = (
            -1e-6 <= gap <= min_gap
            and prev["fadeIn"] == 0 and prev["fadeOut"] == 0
            and f["fadeIn"] == 0 and f["fadeOut"] == 0
            and prev["speed"] == f["speed"] and prev["volume"] == f["volume"]
        )
        if mergeable:
            out_s[-1][1] = max(out_s[-1][1], e)
        else:
            out_s.append([s, e])
            out_fx.append(f)
    return [(a, b) for a, b in out_s], out_fx


def _prepare_render(
    segments: list,
    settings: dict[str, Any],
    cut_ranges: list[dict] | None,
    disabled_cuts: list[int] | None,
    duration: float | None,
) -> tuple[list[tuple[float, float]], list[dict]]:
    """The clips a render encodes, with their effects aligned 1:1: cuts
    the user un-checked are re-included, then clips are merged."""
    if disabled_cuts and cut_ranges and duration:
        segments = _segments_from_disabled_cuts(
            segments, cut_ranges, disabled_cuts, duration,
        )
    # min_gap=0: every gap between web-editor segments is a deliberate
    # cut (silence, filler word, failed take, user trim). Bridging gaps
    # up to 0.3 s — the Premiere plugin's encode-count optimisation —
    # put short cut 'äh's back into the final video.
    return _merge_for_render(
        segments, (settings or {}).get("segment_effects") or [], min_gap=0.0,
    )


def _has_effects(effects: list[dict]) -> bool:
    return bool(effects) and any(
        (e.get("speed", 1.0) != 1.0)
        or (e.get("fadeIn", 0.0) > 0)
        or (e.get("fadeOut", 0.0) > 0)
        or (e.get("volume", 1.0) != 1.0)
        for e in effects
    )


_SENTENCE_END = (".", "!", "?", "…")


def _transcript_lines(subtitles: list, max_words: int = 10,
                      max_gap: float = 1.5) -> list[dict[str, Any]]:
    """Subtitles (the render payload: word units since UX2) grouped into
    transcript lines the way the editor shows them (web buildPhrases: a
    sentence end, a pause over 1.5 s or 10 words end a line). The hook
    LLM gets lines, as it did before the payload became word-level — the
    same prompt size, and hooks that start and end with a sentence."""
    lines: list[dict[str, Any]] = []
    cur: list[dict] = []

    def flush() -> None:
        if cur:
            lines.append({"text": " ".join(s["text"] for s in cur),
                          "start": cur[0]["start"], "end": cur[-1]["end"]})
            cur.clear()

    for s in subtitles:
        try:
            text = str(s.get("text") or "").strip()
            item = {"text": text, "start": float(s.get("start") or 0.0),
                    "end": float(s.get("end") or 0.0)}
        except (AttributeError, TypeError, ValueError):
            continue          # malformed (client payload): hooks stay soft
        if not text:
            continue
        if cur:
            prev = cur[-1]
            ends = prev["text"].rstrip("\"'»)] ").endswith(_SENTENCE_END)
            words = sum(len(c["text"].split()) for c in cur)
            if (ends or item["start"] - prev["end"] > max_gap
                    or words + len(text.split()) > max_words):
                flush()
        cur.append(item)
    flush()
    return lines


# How much transcript the hook search reads per second of the video, in
# characters with the JSON around each line (_HOOK_LINE_CHARS): real
# speech makes 35 to 75, and a timeline may play every part twice. The
# text comes with the export request and the LLM is paid by its length.
_HOOK_CHARS_PER_S = 150.0
_HOOK_LINE_CHARS = 60


def _hook_lines(subtitles: list, duration: float) -> list[dict[str, Any]]:
    """The transcript lines the hook search reads: from the start, as
    many as _HOOK_CHARS_PER_S allows."""
    room = duration * _HOOK_CHARS_PER_S
    lines = _transcript_lines(subtitles)
    for n, line in enumerate(lines):
        room -= len(line["text"]) + _HOOK_LINE_CHARS
        if room < 0:
            print(f"[hooks] {n} of {len(lines)} transcript lines read: more "
                  f"text than {duration:.0f}s of video hold", flush=True)
            return lines[:n]
    return lines


def detect_hooks(
    subtitles: list,
    settings: dict[str, Any],
    duration: float | None,
    language: str | None,
    progress_cb: Callable[[str, float], None] | None = None,
) -> list[dict[str, Any]]:
    """Short-form hook moments (LLM) in the edited subtitles — output
    time, so independent of the encode. [] when off, too short (< 90 s,
    < 4 lines) or the LLM fails (soft)."""
    if not (
        (settings or {}).get("hook_clips_enabled", True)
        and duration is not None
        and duration >= 90.0
    ):
        return []
    lines = _hook_lines(subtitles, duration)
    if len(lines) < 4:
        return []
    try:
        from backend.llm import detect_hook_moments
        if progress_cb:
            progress_cb(errors.stage_message(
                "render.hooks", "Finding hook moments…"), 5)
        hooks = detect_hook_moments(
            [{"id": i, **line} for i, line in enumerate(lines)],
            language=language,
        )
    except Exception as e:
        print(f"[hooks] detection failed (soft): "
              f"{errors.failure_summary(e)}", flush=True)
        return []
    out = []
    for h in hooks or []:
        try:
            out.append({"start": float(h["start"]), "end": float(h["end"]),
                        "title": str(h.get("title")
                                     or f"Hook {len(out) + 1}"),
                        "reason": str(h.get("reason") or "")})
        except (KeyError, TypeError, ValueError):
            continue
    return out


def render_only(
    normalized_path: str,
    output_dir: str,
    segments: list,
    subtitles: list,
    settings: dict[str, Any],
    language: str | None = None,
    cut_ranges: list[dict] | None = None,
    disabled_cuts: list[int] | None = None,
    duration: float | None = None,
    progress_cb: Callable[[str, float], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    hooks: list[dict[str, Any]] | None = None,
    use_modal: bool = True,
) -> dict[str, Any]:
    """Render edited subtitles + segments into the final MP4.

    If the user un-checked some cuts in the timeline UI, we expand the
    segment list to re-include those ranges before handing off to the
    burn step.

    `hooks`: hook moments found beforehand (detect_hooks) — cut as
    given instead of asking the LLM here. `use_modal=False`: render on
    this machine even with Modal configured (the fallback after a
    failed render_r2, see render_to_keys).
    """
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    normalized_path = _square_mezz(normalized_path, output_dir)

    caption_preset = settings.get("caption_preset", "clean")

    segments, seg_effects = _prepare_render(
        segments, settings, cut_ranges, disabled_cuts, duration)

    def _stage(msg: str, pct: float) -> None:
        if progress_cb:
            progress_cb(msg, pct)

    # Modal offload: if MODAL_TOKEN_ID is set, ship the render step to
    # Modal.com's pay-per-second workers. 3-5× faster than Railway CPU
    # (more parallelism + better CPUs) at ~1/3 the cost. Failed attempts
    # are retried (10 s / 30 s backoff); rendering locally instead is
    # only allowed by CLEO_LOCAL_RENDER_FALLBACK (default: only without
    # Modal) — otherwise the render fails and the job goes back to review.
    primary_path = str(Path(output_dir) / "cleo_output.mp4")
    thumbnail_path = str(Path(output_dir) / "cleo_thumbnail.jpg")
    modal_ok = False
    try:
        modal_ok = use_modal and _try_modal_render(
            normalized_path=normalized_path,
            segments=segments,
            subtitles=subtitles,
            caption_preset=caption_preset,
            cut_style=settings.get("style", "balanced"),
            language=language,
            output_formats=settings.get("output_formats") or [],
            primary_out_path=primary_path,
            thumbnail_out_path=thumbnail_path,
            output_dir=output_dir,
            _stage=_stage,
            cancel_check=cancel_check,
        )
    except RenderUnavailableError as e:
        if not local_render_fallback_enabled():
            raise
        print(f"[modal] {e} — rendering locally "
              "(CLEO_LOCAL_RENDER_FALLBACK=1)", flush=True)

    if not modal_ok:
        if not local_render_fallback_enabled():
            raise RenderUnavailableError(
                "no render worker: MODAL_TOKEN_ID is not set and "
                "CLEO_LOCAL_RENDER_FALLBACK=0"
            )
        # Local path (dev without Modal, or explicitly allowed fallback)
        _stage(errors.stage_message(
            "render.encode", f"Rendering {len(segments)} clip(s)…",
            n=len(segments)), 0)
        burn_dir = tempfile.mkdtemp(prefix="cleo_burn_", dir=output_dir)
        clip_outputs = _multi_clip_burn(
            input_video=normalized_path,
            segments=segments,
            subtitles=subtitles,
            caption_preset=caption_preset,
            output_dir=burn_dir,
            cut_style=settings.get("style", "balanced"),
            cancel_check=cancel_check,
            language=language,
            progress_cb=_stage,
            merge_gap=0.0,  # already merged above, in sync with audio/effects
            **web_burn_kwargs(caption_preset),
        )

        # Stopped during the burn (a cancel, or the worker shutting
        # down): the burn hands back only the clips that finished. An
        # interruption (the worker retries it for free), not a failed
        # render ("no output clips", _concat_frame_exact's clip count).
        if cancel_check and cancel_check():
            raise InterruptedError("Cancelled")
        if not clip_outputs:
            raise RuntimeError("Render produced no output clips.")

        clip_paths = [p for (p, _dur) in clip_outputs]

        _stage(errors.stage_message("render.encode", "Stitching clips…"), 80)
        # The clips are video only: the audio is cut from normalized.mp4
        # at the same frame times (the burn's own frame plan).
        try:
            _concat_frame_exact(clip_paths, primary_path, normalized_path,
                                segments)
        finally:
            # Per-clip burns are only concat input — don't keep them.
            shutil.rmtree(burn_dir, ignore_errors=True)

        _generate_thumbnail(primary_path, thumbnail_path)

    # Per-segment effects (speed / fade / volume) from timeline editor.
    # Applied after concat so we can build a filter_complex that maps
    # each segment slice to its own filter chain. If any effect is a
    # no-op across the board, skip the pass entirely to save encode time.
    effects = seg_effects
    fx_applied = False
    if effects and any(
        (e.get("speed", 1.0) != 1.0)
        or (e.get("fadeIn", 0.0) > 0)
        or (e.get("fadeOut", 0.0) > 0)
        or (e.get("volume", 1.0) != 1.0)
        for e in effects
    ):
        try:
            fx_path = str(Path(output_dir) / "cleo_output_fx.mp4")
            _stage(errors.stage_message("render.encode", "Applying effects…"),
                   92)
            _apply_segment_effects(
                primary_path, fx_path, segments, effects,
            )
            if Path(fx_path).exists():
                # Swap in the effects output as the new primary.
                try:
                    Path(primary_path).unlink()
                except Exception:
                    pass
                Path(fx_path).rename(primary_path)
                fx_applied = True
                # Regenerate thumbnail from post-fx primary.
                _generate_thumbnail(primary_path, thumbnail_path)
        except Exception as e:
            print(f"[effects] failed, using un-effected output: "
                  f"{errors.failure_summary(e)}", flush=True)

    # Assemble outputs dict. Modal path already wrote extra-format files
    # to output_dir; local path still needs to encode them below.
    outputs: dict[str, str] = {"primary": primary_path}
    formats = settings.get("output_formats") or []
    valid_formats = [f for f in formats if f in EXPORT_FORMATS] if isinstance(formats, list) else []
    if modal_ok and not fx_applied:
        # Just pick up whatever Modal already wrote — no re-encoding.
        # (With effects applied, Modal's extra formats were cut from the
        # pre-effects primary, so they are re-exported below instead.)
        for fmt in valid_formats:
            fmt_path = str(
                Path(output_dir) / f"cleo_output_{fmt.replace(':', '-')}.mp4"
            )
            if Path(fmt_path).exists():
                outputs[fmt] = fmt_path
    if valid_formats and (not modal_ok or fx_applied):
        # Run all extra-format exports in parallel — each is an independent
        # ffmpeg pass off the same primary file, so they don't contend
        # on shared state. Cuts multi-format export time roughly Nx.
        from concurrent.futures import ThreadPoolExecutor
        _stage(errors.stage_message(
            "render.encode", f"Exporting {len(valid_formats)} extra format(s)…",
            formats=len(valid_formats)), 85)

        def _do_export(fmt: str) -> tuple[str, str]:
            tw, th = EXPORT_FORMATS[fmt]
            fmt_path = str(
                Path(output_dir) / f"cleo_output_{fmt.replace(':', '-')}.mp4"
            )
            _export_format(primary_path, fmt_path, tw, th)
            return fmt, fmt_path

        with ThreadPoolExecutor(max_workers=min(4, len(valid_formats))) as ex:
            for fmt, path in ex.map(_do_export, valid_formats):
                outputs[fmt] = path

    # Optional hook-clip generation: LLM picks the top short-form moments
    # out of the final timeline, ffmpeg slices them as standalone MP4s.
    # Only meaningful for content over ~2 min (single-clip videos have
    # nothing to slice into hooks).
    hook_clips: list[dict[str, Any]] = []
    if hooks is None:
        hooks = detect_hooks(subtitles, settings, duration, language,
                             lambda msg, pct: _stage(msg, 95))
    if hooks:
        try:
            for i, h in enumerate(hooks):
                clip_path = str(Path(output_dir) / f"cleo_hook_{i + 1}.mp4")
                _stage(errors.stage_message(
                    "render.hooks", f"Cutting hook {i + 1}/{len(hooks)}…",
                    i=i + 1, n=len(hooks)), 96 + i)
                try:
                    _extract_hook_clip(
                        primary_path, clip_path, h["start"], h["end"],
                    )
                    hook_clips.append({
                        "key": f"hook_{i + 1}",
                        "title": h.get("title", f"Hook {i + 1}"),
                        "reason": h.get("reason", ""),
                        "start": h["start"],
                        "end": h["end"],
                        "path": clip_path,
                    })
                    outputs[f"hook_{i + 1}"] = clip_path
                except Exception as e:
                    print(f"[hooks] clip {i + 1} extract failed: "
                          f"{errors.failure_summary(e)}", flush=True)
        except Exception as e:
            print(f"[hooks] detection failed (soft): "
                  f"{errors.failure_summary(e)}", flush=True)

    _stage(errors.stage_message("render.finish", "Done"), 100)
    return {"outputs": outputs, "hook_clips": hook_clips}


# ── WP3: renders read and write job media (backend/media.py, R2) ─────
# The render source is the job's mezz object; every output goes under
# jobs/{id}/r{gen}/ (a new prefix per render: keys are never reused).
# Default: the volume path — Modal's render_burn_concat (render_only)
# renders, the API stores the outputs in the job's store. Opt-in
# (CLEO_MODAL_RENDER_FN=render_r2, for jobs whose media is in R2):
# Modal's render_r2 reads the mezz from R2 and writes the outputs there
# itself — burn, concat, effects, thumbnail, formats and hook cuts all
# run on Modal, nothing big passes through the API. If render_r2 isn't
# deployed (NotFoundError: the Modal secret "cleocuts-r2" is missing, so
# the deploy left it out) the render takes the volume path instead.
# Without Modal (or with CLEO_LOCAL_RENDER_FALLBACK=1 after a failure)
# the render runs here (render_only) and is stored the same way.

RENDER_KEY_THUMB = "thumb.jpg"


def modal_render_fn(r2: bool) -> str:
    """The Modal function that renders a job: render_r2 only when
    CLEO_MODAL_RENDER_FN=render_r2 AND the job's media is in R2 (`r2`:
    render_r2 reads and writes R2 itself); render_burn_concat (the
    volume path) otherwise — the default."""
    name = os.environ.get("CLEO_MODAL_RENDER_FN", "").strip()
    return "render_r2" if (r2 and name == "render_r2") else "render_burn_concat"


class _RenderR2Missing(Exception):
    """render_r2 isn't deployed on Modal (NotFoundError before any call
    ran): render on the volume path instead."""


# render_r2's error when R2 no longer holds the job's mezz: the project
# was deleted while its render (an export, or the speculative one) was
# starting — DELETE /jobs removes jobs/{id}/ at once.
RENDER_SOURCE_MISSING = "render source missing"


def fetch_render_source(get_file: Callable[[str, str], Any], key: str,
                        path: str) -> None:
    """render_r2's fetch of the mezz. A key R2 doesn't hold raises a
    builtin FileNotFoundError(ENOENT, RENDER_SOURCE_MISSING): it comes
    back to the API as itself (botocore's NoSuchKey is a generated
    class) and ends the render without a retry (_try_modal_render_r2).
    Any other failure is raised as it is."""
    import errno
    from backend import storage
    try:
        get_file(key, path)
    except Exception as e:
        if storage.is_not_found(e):
            raise FileNotFoundError(errno.ENOENT,
                                    RENDER_SOURCE_MISSING) from None
        raise


def _render_source_missing(exc: BaseException) -> bool:
    """render_r2 found no mezz (fetch_render_source)."""
    return (isinstance(exc, FileNotFoundError)
            and getattr(exc, "strerror", None) == RENDER_SOURCE_MISSING)


def output_key(out_prefix: str, fmt: str) -> str:
    """jobs/{id}/r{g}/primary.mp4, …/16x9.mp4, …/hook_1.mp4."""
    if fmt == "primary":
        return f"{out_prefix}primary.mp4"
    return f"{out_prefix}{fmt.replace(':', 'x')}.mp4"


def render_to_dir(
    mezz_path: str,
    out_dir: str,
    segments: list[tuple[float, float]],
    effects: list[dict],
    subtitles: list[dict],
    caption_preset: str,
    cut_style: str,
    language: str | None,
    output_formats: list[str],
    hooks: list[dict],
    *,
    parallelism: int | None = None,
    progress_cb: Callable[[str, float], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    timings: dict[str, float] | None = None,
    captions: dict[str, Any] | None = None,
    fetch: Callable[[str, str], Any] | None = None,
    out_short: int | None = None,
) -> dict[str, Any]:
    """burn → concat → effects → thumbnail → formats → hook cuts, all in
    `out_dir` (render_r2 on Modal). `segments` / `effects` come from
    _prepare_render. Returns {"primary": path, "thumb": path | None,
    "formats": {fmt: path} (a format with the primary's size IS the
    primary's path), "hooks": [{k, path, title, reason, start, end}]}.

    `captions` (UT4, backend/captions_v2.py build_spec): a v2 render —
    cut, caption layer, audio and encode in one pass
    (captions_v2.render_primary) instead of burn → concat → effects;
    `fetch(key, path)` gets the job's CJK font subset. None: v1, as
    before.

    `out_short`: the export's quality below the mezz's (exports.py
    out_short_side): the primary's short side in px, scaled down in the
    v2 encode itself (v1: one more encode). None: the mezz's size."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stage = progress_cb or (lambda msg, pct: None)
    timings = timings if timings is not None else {}
    t = time.monotonic()

    def lap(name: str) -> None:
        nonlocal t
        now = time.monotonic()
        timings[name] = round(now - t, 3)
        t = now

    primary = out / "primary.mp4"
    if captions and captions.get("engine") == "v2":
        from backend import captions_v2
        stage(errors.stage_message("render.encode", "Rendering…"), 10)
        info = captions_v2.render_primary(
            str(mezz_path), str(primary), segments, effects, captions,
            out / "captions", fetch=fetch, timings=timings,
            cancel_check=cancel_check,
            **({"out_short": out_short} if out_short else {}))
        shutil.rmtree(out / "captions", ignore_errors=True)
        print(f"[captions] v2 primary: {info['frames']} frames, "
              f"{info['clips']} clip(s), {info['path']} path, band "
              f"{info['band']}", flush=True)
        t = time.monotonic()
    else:
        _render_v1_primary(mezz_path, primary, segments, effects, subtitles,
                           caption_preset, cut_style, language, parallelism,
                           stage, cancel_check, lap)
        if out_short:
            _scale_down(primary, int(out_short))
            lap("scale")
    return _finish_render(out, primary, output_formats, hooks, stage, lap,
                          out_short=out_short)


def _render_v1_primary(mezz_path, primary: Path, segments, effects,
                       subtitles, caption_preset, cut_style, language,
                       parallelism, stage, cancel_check, lap) -> None:
    """render_to_dir's v1 primary: MoviePy burn per clip (video only,
    frame-exact) → concat with the mezz's audio → effects pass."""
    out = primary.parent
    burn_dir = out / "burn"
    burn_dir.mkdir(exist_ok=True)
    mezz_path = _square_mezz(str(mezz_path), burn_dir)
    extra: dict[str, Any] = web_burn_kwargs(caption_preset)
    if parallelism:
        extra["parallelism"] = parallelism
    stage(f"Rendering {len(segments)} clip(s)…", 10)
    clips = _multi_clip_burn(
        input_video=str(mezz_path), segments=segments, subtitles=subtitles,
        caption_preset=caption_preset, output_dir=str(burn_dir),
        cut_style=cut_style, cancel_check=cancel_check, language=language,
        merge_gap=0.0, **extra)
    # Stopped during the burn: an interruption, not a failed render (as
    # in render_only).
    if cancel_check and cancel_check():
        raise InterruptedError("Cancelled")
    if not clips:
        raise RuntimeError("Render produced no output clips.")
    lap("burn")
    stage(errors.stage_message("render.encode", "Stitching clips…"), 70)
    try:
        _concat_frame_exact([p for p, _d in clips], str(primary),
                            str(mezz_path), segments)
    finally:
        shutil.rmtree(burn_dir, ignore_errors=True)
    lap("concat")
    if _has_effects(effects):
        fx = out / "primary_fx.mp4"
        stage(errors.stage_message("render.encode", "Applying effects…"), 80)
        try:
            _apply_segment_effects(str(primary), str(fx), segments, effects)
            if fx.exists():
                os.replace(fx, primary)
        except Exception as e:
            print(f"[effects] failed, using un-effected output: "
                  f"{errors.failure_summary(e)}", flush=True)
            fx.unlink(missing_ok=True)
        lap("effects")


def _finish_render(out: Path, primary: Path, output_formats, hooks, stage,
                   lap, out_short: int | None = None) -> dict[str, Any]:
    """render_to_dir after the primary: thumbnail → formats → hooks.
    `out_short`: the extra formats are made at the export's quality too
    (format_size), never scaled back up from a smaller primary."""
    thumb = out / "thumb.jpg"
    _generate_thumbnail(str(primary), str(thumb))
    lap("thumbnail")
    formats: dict[str, str] = {}
    valid = [f for f in output_formats or [] if f in EXPORT_FORMATS]
    if valid:
        from concurrent.futures import ThreadPoolExecutor
        stage(f"Exporting {len(valid)} extra format(s)…", 85)
        size = _video_size(str(primary))

        def _do(fmt: str) -> tuple[str, str]:
            tw, th = format_size(fmt, out_short)
            if size == (tw, th):
                return fmt, str(primary)   # same size: alias the primary
            path = out / f"{fmt.replace(':', 'x')}.mp4"
            _export_format(str(primary), str(path), tw, th)
            return fmt, str(path)
        with ThreadPoolExecutor(max_workers=min(4, len(valid))) as ex:
            for fmt, path in ex.map(_do, valid):
                formats[fmt] = path
        lap("formats")
    hook_files: list[dict[str, Any]] = []
    for i, h in enumerate(hooks or []):
        k = i + 1
        path = out / f"hook_{k}.mp4"
        stage(f"Cutting hook {k}/{len(hooks)}…", 90 + min(k, 8))
        try:
            _extract_hook_clip(str(primary), str(path), float(h["start"]),
                               float(h["end"]))
        except Exception as e:
            print(f"[hooks] clip {k} extract failed: "
                  f"{errors.failure_summary(e)}", flush=True)
            continue
        hook_files.append({"k": k, "path": str(path),
                           "title": h.get("title") or f"Hook {k}",
                           "reason": h.get("reason", ""),
                           "start": h["start"], "end": h["end"]})
    if hooks:
        lap("hooks")
    return {"primary": str(primary),
            "thumb": str(thumb) if thumb.is_file() else None,
            "formats": formats, "hooks": hook_files}


def store_render_files(
    files: dict[str, Any],
    out_prefix: str,
    put: Callable[..., int],
) -> dict[str, Any]:
    """Upload what render_to_dir (or render_only, see _files_of) made
    under `out_prefix` with put(path, key, content_type=…). A file that
    is the same file as the primary (same path, or a hard link: a
    same-size format) is stored once and aliases the primary's key.
    Returns {"outputs": {fmt: {key, size}}, "thumb": {key, size} | None,
    "hooks": [{k, key, size, title, reason, start, end}]}."""
    def ident(path: str) -> tuple:
        st = os.stat(path)
        return (st.st_dev, st.st_ino)

    stored: dict[tuple, dict[str, Any]] = {}

    def store(path: str, key: str, ctype: str) -> dict[str, Any]:
        i = ident(path)
        if i in stored:
            return stored[i]
        stored[i] = {"key": key, "size": put(path, key, content_type=ctype)}
        return stored[i]

    outputs = {"primary": store(files["primary"],
                                output_key(out_prefix, "primary"),
                                "video/mp4")}
    for fmt, path in (files.get("formats") or {}).items():
        outputs[fmt] = store(path, output_key(out_prefix, fmt), "video/mp4")
    thumb = None
    if files.get("thumb") and os.path.isfile(files["thumb"]):
        thumb = store(files["thumb"], out_prefix + RENDER_KEY_THUMB,
                      "image/jpeg")
    hooks = []
    for h in files.get("hooks") or []:
        ref = store(h["path"], output_key(out_prefix, f"hook_{h['k']}"),
                    "video/mp4")
        hooks.append({**{k: v for k, v in h.items() if k != "path"}, **ref})
    return {"outputs": outputs, "thumb": thumb, "hooks": hooks}


def _files_of(res: dict[str, Any], output_dir: str) -> dict[str, Any]:
    """render_only's result as render_to_dir's."""
    outputs = dict(res["outputs"])
    primary = outputs.pop("primary")
    thumb = Path(output_dir) / "cleo_thumbnail.jpg"
    hooks = []
    for i, h in enumerate(res.get("hook_clips") or []):
        outputs.pop(h.get("key"), None)
        try:
            k = int(str(h.get("key")).rsplit("_", 1)[1])
        except (IndexError, ValueError):
            k = i + 1
        hooks.append({"k": k, "path": h["path"],
                      "title": h.get("title"), "reason": h.get("reason", ""),
                      "start": h.get("start"), "end": h.get("end")})
    formats = {f: p for f, p in outputs.items() if f in EXPORT_FORMATS}
    return {"primary": primary,
            "thumb": str(thumb) if thumb.is_file() else None,
            "formats": formats, "hooks": hooks}


# Exports whose files pass through this server's disk (the volume path, a
# render here): two at a time, however many may run (taskq.running_limit
# counts on Modal doing all of it).
_DISK_TURNS = threading.BoundedSemaphore(2)


@contextlib.contextmanager
def _disk_turn(workspace: Path, cancel_check: Callable[[], bool] | None):
    """One of the two, and its folder is gone before the next one starts.
    Who waits for a turn can still be cancelled."""
    while not _DISK_TURNS.acquire(timeout=1.0):
        if cancel_check and cancel_check():
            raise InterruptedError("Cancelled")
    try:
        workspace.mkdir(parents=True, exist_ok=True)
        yield
    finally:
        shutil.rmtree(workspace, ignore_errors=True)
        _DISK_TURNS.release()


def render_to_keys(
    *,
    job_id: str,
    gen: int,
    mezz_key: str,
    out_prefix: str,
    segments: list,
    subtitles: list,
    settings: dict[str, Any],
    language: str | None,
    cut_ranges: list[dict] | None,
    disabled_cuts: list[int] | None,
    duration: float | None,
    workspace: str,
    progress_cb: Callable[[str, float], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    store: str | None = None,
    mezz_bytes: int | None = None,
    captions: dict[str, Any] | None = None,
    out_short: int | None = None,
    on_started: Callable[[], None] | None = None,
    on_spawned: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Render job `job_id` (generation `gen`) from its mezz object into
    keys under `out_prefix`, both in `store` (the job's, media.store_of).
    Hook moments are found first (LLM, output time). Returns
    store_render_files' shape (+ "timings"). Raises
    RenderUnavailableError like render_only.

    `captions` (UT4, captions_v2.prepare_render): a v2 render. It runs
    on render_r2 or locally (render_to_dir); the volume path
    (render_burn_concat) and a machine without the caption layer render
    v1 instead (logged).

    `out_short` (exports.py out_short_side): the export's short side in
    px when its quality is below the mezz's; None renders at the mezz's
    size, as before.

    `on_started` hears that Modal has started render_r2, long before the
    end (_await_modal_call); `on_spawned` the id of each call to it."""
    import functools
    from backend import media

    def _stage(msg: str, pct: float) -> None:
        if progress_cb:
            progress_cb(msg, pct)

    settings = settings or {}
    hooks = detect_hooks(subtitles, settings, duration, language, _stage)
    where = store or media.backend()
    r2 = where == "r2"
    use_modal = _modal_configured()
    if use_modal and modal_render_fn(r2) == "render_r2":
        clips, effects = _prepare_render(segments, settings, cut_ranges,
                                         disabled_cuts, duration)
        try:
            return _try_modal_render_r2(
                job_id=job_id, gen=gen, mezz_key=mezz_key,
                out_prefix=out_prefix, segments=clips, effects=effects,
                subtitles=subtitles,
                caption_preset=settings.get("caption_preset", "clean"),
                cut_style=settings.get("style", "balanced"),
                language=language,
                output_formats=settings.get("output_formats") or [],
                hooks=hooks, _stage=_stage, cancel_check=cancel_check,
                mezz_bytes=mezz_bytes, on_started=on_started,
                on_spawned=on_spawned,
                **({"captions": captions} if captions else {}),
                **({"out_short": int(out_short)} if out_short else {}))
        except _RenderR2Missing as e:
            print(f"[modal] render_r2 is not deployed ({e}) — rendering "
                  "on the volume path (render_burn_concat)", flush=True)
        except RenderUnavailableError as e:
            if not local_render_fallback_enabled():
                raise
            print(f"[modal] {e} — rendering locally "
                  "(CLEO_LOCAL_RENDER_FALLBACK=1)", flush=True)
            use_modal = False
    # Volume path (render_burn_concat) or a local render: the mezz and
    # the outputs pass through this machine.
    if captions:
        from backend import captions_v2
        fn = os.environ.get("CLEO_MODAL_RENDER_FN", "").strip() or "unset"
        why = (f"the volume render path has no caption layer (media store "
               f"{where}, CLEO_MODAL_RENDER_FN={fn})" if use_modal
               else None if captions_v2.layer_available()
               else "no caption layer on this machine")
        if why:
            print(f"[captions] job {job_id}: {why} — rendering v1 captions",
                  flush=True)
            captions = None
    ws = Path(workspace)
    with _disk_turn(ws, cancel_check):
        mezz = ws / "mezz.mp4"
        _stage(errors.stage_message("render.prepare"), 2)
        media.get_file(mezz_key, mezz, store=where)
        out_dir = ws / "out"
        if captions:
            clips, effects = _prepare_render(segments, settings, cut_ranges,
                                             disabled_cuts, duration)
            timings: dict[str, float] = {}
            files = render_to_dir(
                str(mezz), str(out_dir), clips, effects, subtitles,
                settings.get("caption_preset", "clean"),
                settings.get("style", "balanced"), language,
                settings.get("output_formats") or [], hooks,
                progress_cb=progress_cb, cancel_check=cancel_check,
                timings=timings, captions=captions,
                fetch=functools.partial(media.get_file, store=where),
                out_short=out_short)
            _stage(errors.stage_message("render.finish"), 99)
            result = store_render_files(
                files, out_prefix,
                functools.partial(media.put_file, store=where))
            result["timings"] = timings
            return result
        res = render_only(
            normalized_path=str(mezz), output_dir=str(out_dir),
            segments=segments, subtitles=subtitles, settings=settings,
            language=language, cut_ranges=cut_ranges,
            disabled_cuts=disabled_cuts, duration=duration,
            progress_cb=progress_cb, cancel_check=cancel_check, hooks=hooks,
            use_modal=use_modal)
        files = _files_of(res, str(out_dir))
        if out_short:
            # render_only makes the extra formats and hook clips at the
            # mezz's size too: every file follows the export's quality.
            for path in dict.fromkeys(
                    [files["primary"], *files["formats"].values(),
                     *(h["path"] for h in files["hooks"])]):
                _scale_down(Path(path), int(out_short))
        _stage(errors.stage_message("render.finish"), 99)
        return store_render_files(files, out_prefix,
                                  functools.partial(media.put_file, store=where))


def _try_modal_render_r2(
    *,
    job_id: str,
    gen: int,
    mezz_key: str,
    out_prefix: str,
    segments: list[tuple[float, float]],
    effects: list[dict],
    subtitles: list[dict],
    caption_preset: str,
    cut_style: str,
    language: str | None,
    output_formats: list[str],
    hooks: list[dict],
    _stage,
    cancel_check: Callable[[], bool] | None = None,
    mezz_bytes: int | None = None,
    captions: dict[str, Any] | None = None,
    out_short: int | None = None,
    on_started: Callable[[], None] | None = None,
    on_spawned: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """render_r2 on Modal: reads the mezz from R2, writes every output
    under `out_prefix`, returns their keys and sizes. Same policy as
    _try_modal_render — bounded wait (_await_modal_call), retries with
    backoff, spend limit / auth / not deployed / never started fail at
    once (_modal_give_up) — minus the volume. A retry renders into the
    same prefix (an uncommitted one; a cancelled or finished attempt
    can't write there any more, and S3 PUTs are atomic). Raises
    _RenderR2Missing when render_r2 isn't deployed."""
    _bound_modal_throttling()
    try:
        import modal
    except ImportError as e:
        raise RenderUnavailableError("modal package not installed") from e
    from backend import costs, storage

    delays = _modal_retry_delays()
    attempts = len(delays) + 1
    deadline_s = _modal_deadline_s(segments, mezz_bytes)
    last_exc: BaseException | None = None
    refused = False
    attempt = 0
    for attempt in range(1, attempts + 1):
        phase = "render"
        call = None
        try:
            _stage(errors.stage_message(
                "render.encode", f"Rendering {len(segments)} clip(s) on Modal…",
                n=len(segments)), 10)
            if cancel_check and cancel_check():
                # Deleted (or shutting down) meanwhile — during the hook
                # detection or a backoff: no container for it.
                raise InterruptedError("Cancelled")
            fn = modal.Function.from_name("cleocuts-render", "render_r2")
            t0 = time.monotonic()
            billed = True
            try:
                call = fn.spawn(
                    job_id=job_id, gen=int(gen), mezz_key=mezz_key,
                    out_prefix=out_prefix,
                    segments=[[float(s), float(e)] for s, e in segments],
                    subtitles=subtitles, caption_preset=caption_preset,
                    cut_style=cut_style, language=language,
                    output_formats=list(output_formats),
                    segment_effects=list(effects), hooks=list(hooks),
                    bucket=storage.bucket(),
                    # Only for v2 renders: a render_r2 deployed before
                    # UT4 doesn't take the argument (deploy Modal before
                    # the API: v2 is the CLEO_CAPTION_ENGINE default).
                    **({"captions": captions} if captions else {}),
                    # Only for an export below the mezz's quality (720p
                    # of a 1080p video): deploy Modal before the API.
                    **({"out_short": int(out_short)} if out_short else {}))
                _note_call(call, on_spawned)
                result = _await_modal_call(fn, call, t0, deadline_s,
                                           len(segments), _stage,
                                           cancel_check, on_started)
            except BaseException as e:
                billed = call is not None and getattr(
                    e, "started", None) is not False
                if call is not None:
                    _cancel_modal_call(call)
                raise
            finally:
                if billed:
                    costs.record_modal(time.monotonic() - t0)
            if not isinstance(result, dict) or not (
                    result.get("outputs") or {}).get("primary"):
                raise RuntimeError(f"render_r2 returned no primary: {result!r}"[:300])
            timings = result.get("timings") or {}
            # Which captions Modal drew: v2 times its caption plan and the
            # single encode, v1 its burn and concat (UT4).
            drawn = "v2" if "captions_plan" in timings else "v1"
            print(f"[modal] render_r2 complete for job {job_id} r{gen} "
                  f"(attempt {attempt}/{attempts}) captions={drawn} "
                  f"(asked {'v2' if captions else 'v1'}) {timings}",
                  flush=True)
            # (By key: a same-size format is the primary's file.)
            costs.record_modal_egress({f.get("key"): f.get("size") for f in (
                *result["outputs"].values(), result.get("thumb") or {},
                *(result.get("hooks") or []))})
            return result
        except InterruptedError:
            raise
        except Exception as e:
            if type(e).__name__ == "NotFoundError" and attempt == 1:
                # Not deployed (no cleocuts-r2 secret yet): nothing ran.
                raise _RenderR2Missing(f"{type(e).__name__}: {e}") from e
            if _render_source_missing(e):
                # R2 no longer holds the mezz: the project was deleted
                # meanwhile. Another spawn would read the same missing
                # key, and Modal did nothing wrong: no retry, no alert.
                print(f"[modal] render_r2 for job {job_id} r{gen}: the "
                      "mezz is gone (project deleted?) — not retried",
                      flush=True)
                raise
            if errors.render_error_code(e) == "caption_characters":
                # A word no caption font can draw: the next container has
                # the same fonts, and Modal did nothing wrong.
                print(f"[modal] render_r2 for job {job_id} r{gen}: a "
                      "character no caption font has — not retried",
                      flush=True)
                raise
            last_exc = e
            refused = modal_refused(e, call is not None)
            costs.record_event("modal_failed")
            print(f"[modal] render attempt {attempt}/{attempts} failed: "
                  + errors.failure_summary(e, code=errors.render_error_code(e))
                  + f"\n{errors.failure_frames(e)}", flush=True)
            verdict = _modal_give_up(e, phase)
            if verdict is not None:
                code, reason = verdict
                _modal_alert(code, reason)
                raise RenderUnavailableError(reason, code=code,
                                             refused=refused) from e
            if attempt >= attempts:
                break
            delay = delays[attempt - 1]
            _stage(errors.stage_message(
                "render.encode", "Render worker unavailable, retrying in "
                f"{delay:.0f} s…", retry_s=round(delay)), 10)
            waited = 0.0
            while waited < delay:
                if cancel_check and cancel_check():
                    raise InterruptedError("Cancelled")
                step = min(1.0, delay - waited)
                time.sleep(step)
                waited += step
    raise _out_of_attempts(attempt, last_exc, refused) from last_exc
