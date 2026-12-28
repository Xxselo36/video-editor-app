"""Caption engine v2 on the render worker (UT4; captions.md §5.2).

The export draws its captions with the editor's own caption engine
(web/src/lib/captions): a Node process (backend/captions/render_layer.mjs,
an esbuild bundle of web/src/lib/captions/node/render-layer.ts on
@napi-rs/canvas) streams the caption band of every output frame as raw
premultiplied RGBA into ONE ffmpeg pass that cuts the mezz, overlays the
band and encodes — instead of the v1 MoviePy burn per clip + concat +
effects pass (2–3 lossy generations).

API side (the render thread / the task queue's worker, before
pipeline.render_to_keys):

    spec = prepare_render(store, job_id, job, subtitles)   # None → v1

- Engine choice (review F11): CLEO_CAPTION_ENGINE unset or v2 makes new
  renders v2; optin only those whose render request asks for it (a
  browser opened with ?captions=v2); v1 / off nobody (engine_default).
  Either way only for jobs with an edit document (UT3) whose
  style's preset is live (CLEO_CAPTION_PRESETS_LIVE) and supports the
  transcript's script. The engine is pinned on the job at its FIRST
  render (job.caption_engine) and never changes, so a project keeps the
  look of its first export; switching the flag back to v1 only affects
  jobs that never rendered.
- Words: the render payload's caption units (the v1 editor's
  phrasesToUnits, source times original_start/original_end) mapped onto
  the doc's words — a unit whose tokens are exactly the doc's words in
  its time span takes those words (their own timings and ids); an edited
  unit splits its time over its tokens by length, like the UT1 preview.
- Style (precedence): a style the user picked for this job
  (settings.caption_style: POST /jobs or PATCH /jobs/{id}) or an
  editor-saved doc (doc_rev > 0) → doc.style; otherwise the v2 alias of
  the job's v1 caption_preset at the web's export position — the look
  the UT1 live preview shows for that job; else doc.style.

Worker side (pipeline.render_to_dir with captions=spec):

    render_primary(mezz, out, segments, effects, spec, work, fetch)

- Every clip boundary snaps to the mezz frame grid (review C8). CFR mezz,
  all speeds 1, no fades: one input, `select` of the kept frames +
  `setpts=N/rate/TB`. Otherwise (speed, fades, VFR mezz, clips out of
  source order) one `-ss -t` input per clip, seeked SEEK_PREROLL_S early
  and cut exactly with `trim` / `atrim`, `fps=rate`, `concat`. Never
  N `trim`s of one video input (3.3 GB peak in the lab).
- Audio: per clip `atrim` to the sample (of the one input's `asplit`,
  or of the clip's own input) + 15 ms `afade` in/out at every cut
  (review C9) + speed / volume / clip fades → `concat`; with
  CLEO_LOUDNORM=1 a linear `loudnorm` to −14 LUFS from the analysis
  measurement (review D10) → AAC 256 kb/s.
- Video: `overlay=0:{band top}:alpha=premultiplied` of the caption
  layer, x264 veryfast crf 17 (CLEO_V2_X264_PRESET / CLEO_V2_CRF), at most
  10 Mbit/s for 1080p30 (CLEO_EXPORT_MAX_MBIT), less for a video that
  would not fit an iPhone's share sheet then (export_rate_cap).
- The primary only; thumbnail, extra formats and hook clips are made
  from it by render_to_dir as before.
"""
from __future__ import annotations

import copy
import json
import math
import os
import shutil
import subprocess
import tempfile
import threading
import time
from bisect import bisect_left
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Iterable

from backend import doc as edit_doc
from backend import errors, timeline_map

REPO = Path(__file__).resolve().parents[1]
# backend/captions: package.json pins @napi-rs/canvas + harfbuzzjs, and
# build.mjs bundles render_layer.mjs there. The Modal image builds it in
# /opt/cleo-captions/backend/captions (CLEO_CAPTION_LAYER_DIR): its
# backend/ mount would hide a build inside /app/backend.
DEFAULT_LAYER_DIR = Path(__file__).resolve().parent / "captions"
FONTS_DIR = REPO / "web" / "public" / "fonts" / "captions"


def layer_dir() -> Path:
    return Path(os.environ.get("CLEO_CAPTION_LAYER_DIR") or DEFAULT_LAYER_DIR)


def layer_bundle() -> Path:
    return layer_dir() / "render_layer.mjs"

SPEC_VERSION = 1
ENGINES = ("v1", "v2")
# The v1 web presets' caption centre (pipeline.WEB_SUB_POS, interim.ts
# WEB_SUB_POS): their v2 alias is drawn where the v1 export put them.
WEB_SUB_POS = {"clean": 0.70, "classic": 0.72, "subtle": 0.76}
# Audio fade at every cut (review C9): long enough to remove the click,
# too short to hear.
CUT_FADE_S = 0.015
AUDIO_BITRATE = "256k"
# The per-clip path seeks each clip's input this much before the clip
# (on the 10 ms grid: a whole sample at 44.1 and 48 kHz) and cuts the
# clip out in the graph, so its sound is sample-exact on any ffmpeg.
# ffmpeg 9 drops the first audio frame after a seek: an input seeked to
# its clip's start began its sound at the next AAC frame whenever the
# start lay within an AAC frame after the keyframe the seek lands on
# (a mezz without B-frames: a clip on a keyframe, one a frame after it
# at 60 fps, a clip at 0), and the whole clip played up to 21 ms ahead
# of its picture. 0.2 s also covers HE-AAC's 2048-sample frames and
# Opus' 80 ms pre-roll.
SEEK_PREROLL_S = 0.2
# Matching a payload unit to the doc's words (source seconds).
_SPAN_EPS = 0.002
# How many of the doc's words may start within a unit besides its own (one
# that runs over its end). A unit over more of them is an edited one.
_OTHER_WORDS = 50


class CaptionLayerError(RuntimeError):
    """The caption layer or the v2 encode failed (the job gets
    render_failed, errors.render_error_code; CaptionCharactersError and
    CaptionTimeoutError have a code of their own)."""


class CaptionTimeoutError(CaptionLayerError):
    """It ran out of its time (render_timeout). The next container would
    take as long: not tried again (pipeline._modal_give_up)."""


# ── switches ────────────────────────────────────────────────────────


MODES = ("v1", "v2", "optin")
# job.settings key a render request's opt-in is kept under (optin mode).
OPTIN_KEY = "caption_engine_optin"


def engine_default() -> str:
    """CLEO_CAPTION_ENGINE: which jobs' first render pins v2.
      unset / v2     every eligible job (the default)
      optin          only eligible jobs whose first render request asks
                     for it ({"caption_engine": "v2"} in POST
                     /jobs/{id}/render: a browser opened once with
                     ?captions=v2)
      v1 / off       nobody; the request field is ignored
    Anything else counts as v1 (nobody)."""
    v = (os.environ.get("CLEO_CAPTION_ENGINE") or "").strip().lower() or "v2"
    if v == "off":
        return "v1"
    return v if v in MODES else "v1"


def optin_fields(cur: Any, requested: Any) -> dict[str, Any] | None:
    """The job change POST /render makes for a render request's
    `caption_engine` field: in optin mode, for a job not pinned yet, the
    request's choice (v2 or not) goes into settings[OPTIN_KEY]; every
    other case ignores the field (None: no change)."""
    if engine_default() != "optin" or cur.caption_engine is not None:
        return None
    settings = dict(cur.settings or {})
    want = requested == "v2"
    if bool(settings.get(OPTIN_KEY) == "v2") == want:
        return None
    if want:
        settings[OPTIN_KEY] = "v2"
    else:
        settings.pop(OPTIN_KEY, None)
    return {"settings": settings}


def loudnorm_enabled() -> bool:
    return (os.environ.get("CLEO_LOUDNORM") or "").strip() == "1"


def node_binary() -> str | None:
    return shutil.which((os.environ.get("CLEO_NODE") or "node").strip() or "node")


def layer_available() -> bool:
    """Can this machine draw the caption layer (node, the bundle and its
    native canvas package)?"""
    return bool(node_binary()) and layer_bundle().is_file() and (
        layer_dir() / "node_modules" / "@napi-rs" / "canvas").is_dir()


# ── API side: engine, style, words ──────────────────────────────────


def style_for(job: Any) -> dict[str, Any]:
    """{presetId, overrides} the v2 render draws (module doc). "none" for a
    transcript in a script no caption font has (Thai, Georgian …), whatever
    was picked: every export would stop at its first word, and v1 burns
    boxes for it."""
    doc = job.doc or {}
    settings = job.settings or {}
    if edit_doc.script_of_lang(doc.get("language") or job.language) == "none":
        return {"presetId": "none", "overrides": {}}
    doc_style = edit_doc.style_ref(doc.get("style"))
    if settings.get("caption_style") is not None or float(job.doc_rev or 0) > 0:
        if doc_style is not None:
            return doc_style
    v1 = settings.get("caption_preset")
    if isinstance(v1, str) and v1.strip():
        ref = edit_doc.style_ref(v1)
        if ref is not None:
            y = WEB_SUB_POS.get(v1.strip().lower())
            if y is not None and "y" not in ref["overrides"]:
                ref["overrides"]["y"] = y
            return ref
    return doc_style or {"presetId": edit_doc.DEFAULT_PRESET, "overrides": {}}


def exported_before(job: Any) -> bool:
    """Was this job exported before UT4 pinned engines (no
    caption_engine yet)? Then it was v1 and stays v1 (review F11,
    DEPLOY.md §12). Its outputs are there, or this render isn't its first
    generation (POST /render already bumped render_gen for this one)."""
    # A speculative render's generation (UX11) isn't an export: it
    # never gave the job outputs of its own.
    spec = getattr(job, "spec", None)
    spec_gens = 1 if (isinstance(spec, dict) and spec.get("gen")
                      and spec.get("status") != "promoted") else 0
    return bool(job.output_keys or job.outputs or job.output_path
                or job.hook_clips or int(job.render_gen or 0) > 1 + spec_gens)


def _v2_draws(job: Any, preset_id: str) -> bool:
    """Can v2 caption the job's transcript in this style? In a "wide"
    language (Greek, Azeri …) in every one, also one that isn't offered for
    it: picked before those languages had a font of their own, when the
    project could not be exported at all."""
    lang = job.doc.get("language") or job.language
    return edit_doc.script_of_lang(lang) == "wide" or edit_doc.support_level(
        preset_id, lang, edit_doc.doc_version(job.doc)) != "unavailable"


def decide(job: Any, style: dict[str, Any] | None = None) -> tuple[str, str]:
    """(engine, reason): the job's pinned engine, or the one its first
    render pins, and why — for the render log line."""
    if job.caption_engine in ENGINES:
        return job.caption_engine, "pinned"
    mode = engine_default()
    if mode == "optin":
        if (job.settings or {}).get(OPTIN_KEY) != "v2":
            return "v1", "no_optin"
    elif mode != "v2":
        return "v1", "mode_v1"
    if not isinstance(job.doc, dict):
        return "v1", "no_doc"
    if exported_before(job):
        return "v1", "exported_before"
    style = style or style_for(job)
    pid = style["presetId"]
    if pid not in edit_doc.live_presets():
        return "v1", f"preset_not_live:{pid}"
    if not _v2_draws(job, pid):
        lang = job.doc.get("language") or job.language
        return "v1", f"script_unsupported:{pid}/{edit_doc.norm_lang(lang)}"
    return "v2", f"{mode}:{pid}"


def editor_engine(job: Any) -> str:
    """What the editor previews captions for (GET /jobs/{id}/doc, UT5):
    "v2" / "v1" for a job whose engine is pinned or whose server mode
    decides it, "optin" when the browser's opt-in decides (?captions=v2).
    A job without a doc or exported before UT4 stays v1, and so does one
    whose style an export would draw now (style_for) isn't live or can't
    caption the transcript's script — decide()'s checks, so the editor
    never previews v2 captions for an export drawn by v1 (review 12)."""
    if job.caption_engine in ENGINES:
        return job.caption_engine
    if not isinstance(job.doc, dict) or exported_before(job):
        return "v1"
    mode = engine_default()
    if mode == "v1":
        return "v1"
    pid = style_for(job)["presetId"]
    if pid not in edit_doc.live_presets() or not _v2_draws(job, pid):
        return "v1"
    return mode


def choose_engine(job: Any, style: dict[str, Any] | None = None) -> str:
    """The job's pinned engine, or the one its first render pins."""
    return decide(job, style)[0]


def _unit_span(u: dict) -> tuple[float, float] | None:
    s = u.get("original_start", u.get("start"))
    e = u.get("original_end", u.get("end"))
    try:
        s, e = float(s), float(e)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(s) and math.isfinite(e)):
        return None
    return (s, e) if e >= s else (e, s)


def _visible_words(doc_words: Iterable[dict] | None) -> list[dict]:
    """The doc's captioned words (not hidden, not empty) in doc order, a
    forced break of a hidden word carried to the next shown one (as the
    editor's captionUnits does, UX8)."""
    out: list[dict] = []
    carry = False
    for w in doc_words or ():
        if not isinstance(w, dict):
            continue
        if w.get("hidden") or not str(w.get("text") or "").strip():
            carry = carry or bool(w.get("breakBefore"))
            continue
        if carry and not w.get("breakBefore"):
            w = {**w, "breakBefore": True}
        carry = False
        out.append(w)
    return out


def source_words(subtitles: Iterable[dict] | None,
                 doc_words: Iterable[dict] | None) -> list[dict]:
    """The payload's caption units as SOURCE-time words (module doc).
    Each unit is taken once (by its source span), in source order.

    Units come from the v1 editor (phrasesToUnits over the analysis'
    units) or from the v2 editor (UX8 captionSource: the doc's shown
    words glued like v1, hidden words dropped, a forced break starting a
    new unit). A unit whose tokens are the doc's words in its span takes
    those words with their ids, timings and forced breaks (breakBefore →
    a new caption page, as in the preview); a unit flagged breakBefore
    itself does the same for its first word."""
    units: dict[tuple[float, float], dict] = {}
    for u in subtitles or ():
        if not isinstance(u, dict):
            continue
        span = _unit_span(u)
        if span is None or span in units:
            continue
        units[span] = {"text": str(u.get("text") or ""), "brk": bool(u.get("breakBefore"))}
    words = sorted(_visible_words(doc_words),
                   key=lambda w: (float(w["start"]), float(w["end"])))
    starts = [float(w["start"]) for w in words]
    out: list[dict] = []
    for ui, (span, unit) in enumerate(sorted(units.items())):
        s, e = span
        tokens = edit_doc.tokenize(unit["text"])
        if not tokens:
            continue
        i = bisect_left(starts, s - _SPAN_EPS)
        last = min(len(words), i + len(tokens) + _OTHER_WORDS)
        inside = []
        while i < last and starts[i] <= e + _SPAN_EPS:
            if float(words[i]["end"]) <= e + _SPAN_EPS:
                inside.append(words[i])
            i += 1
        first = len(out)
        if [str(w["text"]) for w in inside] == tokens:
            for w in inside:
                word = {"id": str(w.get("id") or f"u{ui}"), "text": str(w["text"]),
                        "start": float(w["start"]), "end": float(w["end"])}
                if w.get("breakBefore"):
                    word["breakBefore"] = True
                out.append(word)
        else:
            # Edited unit: its time over its tokens by length (interim.ts
            # interimWords).
            total = sum(len(t) for t in tokens) or 1
            at = 0
            for wi, tok in enumerate(tokens):
                ws = s + (e - s) * at / total
                at += len(tok)
                we = e if wi == len(tokens) - 1 else s + (e - s) * at / total
                out.append({"id": f"u{ui}w{wi}", "text": tok,
                            "start": edit_doc.round_ms(ws),
                            "end": edit_doc.round_ms(max(ws, we))})
            if inside and inside[0].get("breakBefore"):
                out[first]["breakBefore"] = True
        if unit["brk"] and len(out) > first:
            out[first]["breakBefore"] = True
    out.sort(key=lambda w: (w["start"], w["end"]))
    return out


def build_spec(job: Any, subtitles: list | None, style: dict[str, Any]) -> dict[str, Any]:
    """The captions argument of a v2 render (pipeline.render_to_keys →
    render_r2 / render_to_dir): JSON, small enough for a Modal call."""
    doc = job.doc or {}
    lang = doc.get("language") or job.language or "en"
    fonts = []
    font_id = None
    try:
        from backend import font_subset
        font_id = font_subset.font_for(lang)
    except Exception:
        font_id = None
    entry = (job.font_subsets or {}).get(font_id) if font_id else None
    if isinstance(entry, dict) and entry.get("json") and entry.get("ttf"):
        fonts.append({"id": font_id, "json": entry["json"], "ttf": entry["ttf"]})
    spec: dict[str, Any] = {
        "v": SPEC_VERSION,
        "engine": "v2",
        "style": style,
        # the rules the style follows (doc.py doc_version; the layer's
        # resolveStyle): a doc made before wave 3b keeps those of v 2
        "docVersion": edit_doc.doc_version(doc),
        "language": lang,
        "words": source_words(subtitles, doc.get("words")),
        "fonts": fonts,
        "fps": job.mezz_fps,
        "cfr": bool(job.mezz_cfr),
    }
    if loudnorm_enabled() and isinstance(job.audio_loudness, dict):
        spec["loudness"] = dict(job.audio_loudness)
    return spec


class CaptionFontError(CaptionLayerError):
    """The job's CJK font subset can't cover the captions of this render
    (and couldn't be re-made): the layer would draw tofu."""


class CaptionCharactersError(CaptionLayerError):
    """Captions with a character no caption font has, not even the last
    resort's: this render fails every time, so it is not tried again
    (pipeline._try_modal_render_r2). `chars`: which ones, for the answer to
    the person (errors.render_error_params); they are their words, so the
    message, which reaches the logs, only counts them. (Kept through
    Modal's pickling: an attribute besides args.)"""

    def __init__(self, message: str, chars: str = "") -> None:
        super().__init__(message)
        self.chars = chars


def drawable_text(text: str) -> str:
    """`text` without emoji / symbols / private use and their joiners:
    the caption engine leaves those out when no font has them
    (web/src/lib/captions/fonts.ts stripUndrawable), so they never call
    for a font subset."""
    import unicodedata
    out = []
    for ch in text:
        cp = ord(ch)
        if (unicodedata.category(ch) in ("So", "Co", "Cf")
                or 0xFE00 <= cp <= 0xFE0F or 0x1F3FB <= cp <= 0x1F3FF
                or 0x1F1E6 <= cp <= 0x1F1FF or cp == 0x20E3
                or 0xE0000 <= cp <= 0xE01EF):
            continue
        out.append(ch)
    return "".join(out)


def ensure_cjk_font(store: Any, job_id: str, job: Any,
                    spec: dict[str, Any]) -> dict[str, Any]:
    """For a CJK transcript: make sure the job's font subset holds every
    character the render draws — the words actually sent, which may carry
    edits the subset (made from the doc's words) never saw. A missing or
    short subset is re-made (font_subset.refresh, as POST /fonts/refresh)
    from the doc's and the render's text. Raises CaptionFontError when
    that fails."""
    from backend import font_subset
    font_id = font_subset.font_for(spec.get("language"))
    if not font_id:
        return spec
    text = drawable_text(font_subset.text_of(spec.get("words")))
    entry = (job.font_subsets or {}).get(font_id)
    if not (isinstance(entry, dict) and entry.get("json") and entry.get("ttf")
            and font_subset.covers(entry, text)):
        try:
            # covers() of an incomplete entry: re-make even if "chars" hold.
            base = entry if isinstance(entry, dict) and entry.get("ttf") else None
            j = job if base is not None else _without_subset(job, font_id)
            subsets = font_subset.refresh(
                store, job_id, j,
                drawable_text(font_subset.text_of((job.doc or {}).get("words"))) + text,
                tempfile.mkdtemp(prefix="cleo_fonts_"))
        except Exception as e:
            raise CaptionFontError(
                f"CJK caption font for {font_id} unavailable: "
                f"{type(e).__name__}: {e}") from e
        entry = subsets.get(font_id)
        if not (isinstance(entry, dict) and entry.get("json") and entry.get("ttf")
                and font_subset.covers(entry, text)):
            raise CaptionFontError(f"CJK caption font for {font_id} doesn't cover the captions")
    out = dict(spec)
    out["fonts"] = [{"id": font_id, "json": entry["json"], "ttf": entry["ttf"]}]
    return out


def _without_subset(job: Any, font_id: str) -> Any:
    """A view of `job` without its (unusable) subset entry, so refresh()
    makes a new one."""
    import types
    subsets = {k: v for k, v in (job.font_subsets or {}).items() if k != font_id}
    return types.SimpleNamespace(**{**vars(job), "font_subsets": subsets})


def _log_engine(job_id: str, job: Any, engine: str, reason: str) -> None:
    """One line per render: which caption engine and why (no content)."""
    print(f"[captions] job {job_id} r{int(job.render_gen or 0)}: engine={engine} "
          f"reason={reason} mode={engine_default()}", flush=True)


def prepare_render(store: Any, job_id: str, job: Any,
                   subtitles: list | None) -> dict[str, Any] | None:
    """Pin the job's caption engine at its first render and return the
    v2 captions spec, or None for a v1 render. A v2 setup that fails
    (e.g. no usable CJK font subset) renders — and pins — v1 instead
    (logged); a job already pinned to v2 fails the render then
    (CaptionLayerError → render_failed) rather than change its look."""
    pinned = job.caption_engine if job.caption_engine in ENGINES else None
    spec = None
    style: dict[str, Any] = {}
    reason = "?"
    try:
        style = style_for(job)
        engine, reason = decide(job, style)
        if engine == "v2":
            spec = ensure_cjk_font(store, job_id, job, build_spec(job, subtitles, style))
    except Exception as e:
        if pinned == "v2":
            _log_engine(job_id, job, "v2", f"pinned, setup failed: {type(e).__name__}")
            raise
        print(f"[captions] job {job_id}: v2 setup failed, rendering v1: "
              f"{errors.failure_summary(e)}", flush=True)
        reason = f"setup_failed:{type(e).__name__}"
        spec = None
    if pinned is None:
        engine = "v2" if spec else "v1"

        def pin(cur: Any) -> dict | None:
            if cur.caption_engine is not None:
                return None
            return {"caption_engine": engine}
        if store.modify(job_id, pin) is None:
            cur = store.get(job_id)   # pinned meanwhile (another render)
            if cur is not None and cur.caption_engine == "v1":
                spec = None
            elif cur is not None and cur.caption_engine == "v2" and spec is None:
                raise CaptionLayerError("pinned to v2 meanwhile, v2 setup failed")
            reason = "pinned_meanwhile"
    _log_engine(job_id, job, "v2" if spec else "v1", reason)
    if spec is None:
        return None
    snapshot = {"v": 2, "gen": int(job.render_gen or 0),
                "source": "units", "style": copy.deepcopy(style),
                "docVersion": spec.get("docVersion"),
                "language": spec["language"], "words": spec["words"]}
    store.modify(job_id, lambda cur: {"render_doc": snapshot})
    return spec


# ── worker side: clips, words, filter graph ─────────────────────────


def probe(path: str) -> dict[str, Any]:
    """{W, H, square, rate (ffmpeg rate text), fps, cfr, audio, start,
    colors (src.ffmpeg_utils.source_colors' fields)}. W x H is the picture
    as the editor's player shows it: a mezz from before the normalize made
    the pixels of HDV, DV and the like square still has them stretched
    (`square` False: build_graph scales it to W x H)."""
    from src.ffmpeg_utils import get_ffprobe_path, pixel_shape, square_size
    r = subprocess.run(
        [get_ffprobe_path(), "-v", "error", "-show_entries",
         "stream=codec_type,width,height,sample_aspect_ratio,"
         "r_frame_rate,avg_frame_rate,pix_fmt,color_range,color_space:"
         "format=start_time", "-of", "json", path],
        capture_output=True, text=True, timeout=60)
    data = json.loads(r.stdout or "{}")
    streams = data.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    if v is None:
        raise CaptionLayerError(f"no video stream in {path}")

    def rate(x: Any) -> Fraction | None:
        try:
            f = Fraction(str(x))
        except (ValueError, ZeroDivisionError):
            return None
        return f if f > 0 else None

    real, avg = rate(v.get("r_frame_rate")), rate(v.get("avg_frame_rate"))
    if real is not None and real > 120:
        real = None
    cfr = bool(real and avg and abs(float(avg) - float(real)) / float(real) < 0.005)
    nominal = float(avg or real or 30)
    try:
        from backend.pipeline import CFR_RATES
    except Exception:  # pragma: no cover — pipeline always imports
        CFR_RATES = [("30", 30.0)]
    best_text, best = min(CFR_RATES, key=lambda r: abs(r[1] - nominal))
    if cfr and real is not None and abs(best - float(real)) / float(real) > 0.001:
        text = f"{real.numerator}/{real.denominator}"
    else:
        text = best_text
    try:
        start = float((data.get("format") or {}).get("start_time") or 0.0)
    except (TypeError, ValueError):
        start = 0.0
    width, height = int(v["width"]), int(v["height"])
    shape = pixel_shape(v.get("sample_aspect_ratio"))
    W, H = ((width, height) if shape == 1
            else square_size(width, height, shape))
    return {"W": W, "H": H, "square": shape == 1, "rate": text,
            "fps": float(Fraction(text)), "cfr": cfr,
            "audio": any(s.get("codec_type") == "audio" for s in streams),
            "start": start if math.isfinite(start) else 0.0,
            "colors": {"pix_fmt": v.get("pix_fmt") or "",
                       "color_range": v.get("color_range") or "",
                       "color_space": v.get("color_space") or "",
                       "width": width, "height": height}}


def _num(eff: dict, key: str, default: float) -> float:
    v = eff.get(key)
    try:
        f = default if v is None else float(v)
    except (TypeError, ValueError):
        return default
    return f if math.isfinite(f) else default


def clip_plan(segments: Iterable, effects: list[dict] | None,
              fps: float) -> list[dict[str, Any]]:
    """Clips snapped to the frame grid: [{start, end, speed, fadeIn,
    fadeOut, volume, cut_before, cut_after}]; clips shorter than a frame
    are dropped. `cut_*`: the boundary is a cut (not the source-
    continuous edge of a split)."""
    segs = [(float(s), float(e)) for s, e in segments]
    fx = effects if effects and len(effects) == len(segs) else [{}] * len(segs)
    out: list[dict[str, Any]] = []
    for (s, e), eff in zip(segs, fx):
        a = round(s * fps) / fps
        b = round(e * fps) / fps
        if b - a < 0.5 / fps:
            continue
        speed = _num(eff or {}, "speed", 1.0)
        out.append({"start": a, "end": b,
                    "speed": speed if speed > 0 else 1.0,
                    "fadeIn": max(0.0, _num(eff or {}, "fadeIn", 0.0)),
                    "fadeOut": max(0.0, _num(eff or {}, "fadeOut", 0.0)),
                    "volume": max(0.0, _num(eff or {}, "volume", 1.0))})
    for i, c in enumerate(out):
        prev = out[i - 1] if i else None
        nxt = out[i + 1] if i + 1 < len(out) else None
        c["cut_before"] = prev is not None and abs(prev["end"] - c["start"]) > 1e-6
        c["cut_after"] = nxt is not None and abs(c["end"] - nxt["start"]) > 1e-6
    return out


def needs_segment_inputs(clips: list[dict], cfr: bool) -> bool:
    """The single-input select path needs a CFR source, speed 1, no
    fades, and clips in source order."""
    if not cfr:
        return True
    last = -1.0
    for c in clips:
        if abs(c["speed"] - 1.0) > 1e-3 or c["fadeIn"] > 0 or c["fadeOut"] > 0:
            return True
        if c["start"] < last - 1e-6:
            return True
        last = c["end"]
    return False


def clip_frames(c: dict, fps: float) -> int:
    """Output frames of a clip: its sped-up length rounded to whole
    frames. Video, audio and captions all use this length, so a speed
    that leaves half a frame per clip can't add up to drift."""
    # from whole source frames (start / end sit on the grid), so float
    # noise can't turn 3.5 into 3.4999 for one clip and 4 for the next
    src_frames = round((c["end"] - c["start"]) * fps)
    return max(1, int(math.floor(src_frames / c["speed"] + 0.5 + 1e-9)))


def output_frames(clips: list[dict], fps: float) -> int:
    return sum(clip_frames(c, fps) for c in clips)


def _seek_point(start: float) -> float:
    """Where the per-clip path seeks the input of a clip starting at
    `start`: SEEK_PREROLL_S before it, down to the 10 ms grid; 0 (no
    seek) near the start of the mezz."""
    k = math.floor((start - SEEK_PREROLL_S) * 100 + 1e-6)
    return k / 100 if k > 0 else 0.0


def _atempo(speed: float) -> list[str]:
    out = []
    r = speed
    while r > 2.0:
        out.append("atempo=2.0")
        r /= 2.0
    while r < 0.5:
        out.append("atempo=0.5")
        r /= 0.5
    if abs(r - 1.0) > 1e-3:
        out.append(f"atempo={r:.6f}")
    return out


def _f(x: float) -> str:
    return f"{x:.6f}".rstrip("0").rstrip(".") or "0"


def _any_of(terms: list[str]) -> str:
    """The sum of `terms` as an ffmpeg expression, nested as a balanced
    tree: ffmpeg 9 refuses a flat a+b+c… of more than ~300 terms (its
    expression parser's depth limit; "Cannot allocate memory"), ffmpeg 7
    took any length. One term per clip: a 301-clip timeline."""
    if len(terms) == 1:
        return terms[0]
    mid = len(terms) // 2
    return f"({_any_of(terms[:mid])}+{_any_of(terms[mid:])})"


def audio_graph(clips: list[dict], fps: float, *, source: int = 0,
                leads: list[float] | None = None,
                loudness: dict[str, Any] | None = None) -> list[str]:
    """The filter graph parts that make [aout] out of the clips' audio:
    every clip cut at its (frame-grid) times, sped up, exactly as long
    as its video frames (clip_frames / fps, padded with silence past the
    end of the source), its own fades or a 15 ms fade on each side of a
    cut (review C9), then concatenated (+ the linear loudnorm). The
    audio is input `source`'s, split per clip; with `leads`, inputs
    0..n-1's (one per clip, seeked leads[i] s before its clip:
    build_graph's per-clip path). Also the v1 render's audio
    (pipeline._concat_frame_exact), so a cut list sounds the same in
    both engines."""
    n = len(clips)
    parts: list[str] = []
    if leads is None:
        if n == 1:
            parts.append(f"[{source}:a]anull[as0]")
        else:
            parts.append(f"[{source}:a]asplit=" + str(n) + "".join(f"[as{i}]" for i in range(n)))
    for i, c in enumerate(clips):
        if leads is not None:
            end = leads[i] + c["end"] - c["start"]
            a = [f"[{i}:a]atrim=start={_f(leads[i])}:end={_f(end)}",
                 "asetpts=PTS-STARTPTS"]
        else:
            a = [f"[as{i}]atrim=start={_f(c['start'])}:end={_f(c['end'])}",
                 "asetpts=PTS-STARTPTS"]
        a += _atempo(c["speed"])
        # the clip's audio is exactly as long as its video frames
        d = clip_frames(c, fps) / fps
        a.append(f"apad=whole_dur={_f(d)},atrim=duration={_f(d)}")
        if abs(c["volume"] - 1.0) > 1e-3:
            a.append(f"volume={c['volume']:.4f}")
        fi = min(c["fadeIn"], d / 2) if c["fadeIn"] > 0 else 0.0
        fo = min(c["fadeOut"], d / 2) if c["fadeOut"] > 0 else 0.0
        if fi > 0:
            a.append(f"afade=t=in:st=0:d={_f(fi)}")
        elif c["cut_before"] and d > 4 * CUT_FADE_S:
            a.append(f"afade=t=in:st=0:d={_f(CUT_FADE_S)}")
        if fo > 0:
            a.append(f"afade=t=out:st={_f(max(0.0, d - fo))}:d={_f(fo)}")
        elif c["cut_after"] and d > 4 * CUT_FADE_S:
            a.append(f"afade=t=out:st={_f(d - CUT_FADE_S)}:d={_f(CUT_FADE_S)}")
        parts.append(",".join(a) + f"[a{i}]")
    tail = ["".join(f"[a{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1"]
    if loudness:
        try:
            tail.append(
                "loudnorm=I=-14:TP=-1:LRA=11:linear=true"
                f":measured_I={float(loudness['I']):.2f}"
                f":measured_TP={float(loudness['TP']):.2f}"
                f":measured_LRA={float(loudness['LRA']):.2f}"
                f":measured_thresh={float(loudness['thresh']):.2f}"
                f":offset={float(loudness['offset']):.2f}")
            tail.append("aresample=48000")
        except (KeyError, TypeError, ValueError):
            pass
    parts.append(",".join(tail) + "[aout]")
    return parts


def build_graph(clips: list[dict], src: dict[str, Any], *,
                layer: dict[str, Any] | None,
                loudness: dict[str, Any] | None = None,
                segment_inputs: bool | None = None,
                ) -> tuple[list[list[str]], str, bool]:
    """(per-input ffmpeg args, filter graph, has audio). Input 0..k-1:
    the mezz (once, or once per clip, seeked SEEK_PREROLL_S before it);
    the caption layer, if any, is the last input (rawvideo on stdin).
    Output pads: [vout] and [aout]."""
    from src.ffmpeg_utils import OWN_UNTAGGED, to_bt709_tv
    rate = Fraction(src["rate"])
    fps = float(rate)
    # The mezz to limited-range BT.709 (src/ffmpeg_utils.py), by its
    # probed colours (probe()): nothing to do for one made since; a
    # full-range one (an ffmpeg 9 normalize before) converted exactly;
    # an untagged one (SmartCam's) is BT.601. Only the frames kept,
    # before any fade (fades end on its black). Not probed: left to the
    # encoder's -color_range / -colorspace (_encoder_args).
    colors = src.get("colors")
    to_tv = [to_bt709_tv(colors, untagged=OWN_UNTAGGED)] if colors is not None else []
    if not src.get("square", True):
        to_tv.append(f"scale={src['W']}:{src['H']}:flags=lanczos,setsar=1")
    # ffmpeg starts every input at t = 0 (no -copyts), so filter times
    # and -ss positions are source times as the analysis measured them.
    seg = needs_segment_inputs(clips, src["cfr"]) if segment_inputs is None else segment_inputs
    audio = bool(src.get("audio"))
    n = len(clips)
    inputs: list[list[str]] = []
    parts: list[str] = []
    half = 0.5 / fps
    leads: list[float] | None = None
    if not seg:
        inputs.append([])
        terms = _any_of([
            f"gte(t\\,{_f(c['start'] - half)})*lt(t\\,{_f(c['end'] - half)})"
            for c in clips])
        parts.append(",".join([f"[0:v]select='{terms}'",
                               f"setpts=N*{rate.denominator}/{rate.numerator}/TB",
                               *to_tv]) + "[vcat]")
    else:
        leads = []
        for i, c in enumerate(clips):
            # seeked SEEK_PREROLL_S early (no -ss at all for a clip that
            # close to 0: ffmpeg 9 drops the first audio frame of -ss 0
            # too), the clip cut out here: its frames by the select
            # path's rule (start and end half a frame early: -t counts
            # from the first frame after the seek, so it may pass the
            # frame at the clip's end), its samples exactly (audio_graph)
            seek = _seek_point(c["start"])
            lead = c["start"] - seek
            leads.append(lead)
            inputs.append((["-ss", _f(seek)] if seek > 0 else [])
                          + ["-t", _f(c["end"] - seek)])
            end = lead + c["end"] - c["start"] - half
            v = [f"[{i}:v]trim=start={_f(max(0.0, lead - half))}:end={_f(end)}",
                 "setpts=PTS-STARTPTS", *to_tv]
            if abs(c["speed"] - 1.0) > 1e-3:
                v.append(f"setpts=PTS/{c['speed']:.6f}")
            v.append(f"fps={rate.numerator}/{rate.denominator}")
            # exactly clip_frames(): one cloned frame of headroom, then cut
            v.append(f"tpad=stop_mode=clone:stop=1,trim=end_frame={clip_frames(c, fps)}")
            d = clip_frames(c, fps) / fps
            if c["fadeIn"] > 0:
                v.append(f"fade=t=in:st=0:d={_f(min(c['fadeIn'], d / 2))}")
            if c["fadeOut"] > 0:
                fo = min(c["fadeOut"], d / 2)
                v.append(f"fade=t=out:st={_f(max(0.0, d - fo))}:d={_f(fo)}")
            parts.append(",".join(v) + f"[v{i}]")
        parts.append("".join(f"[v{i}]" for i in range(n))
                     + f"concat=n={n}:v=1:a=0[vcat]")
    if audio:
        parts += audio_graph(clips, fps, leads=leads, loudness=loudness)
    if layer:
        k = len(inputs)
        parts.append(f"[vcat][{k}:v]overlay=0:{int(layer['top'])}:"
                     "alpha=premultiplied:eof_action=pass:format=auto,"
                     "format=yuv420p[vout]")
    else:
        parts.append("[vcat]format=yuv420p[vout]")
    return inputs, ";".join(parts), audio


def output_words(spec: dict[str, Any], clips: list[dict],
                 fps: float | None = None) -> dict[str, Any]:
    """timeline_map.map_to_output of the spec's words on the snapped
    clips, with the style's sync offset. With `fps`, every clip lasts its
    whole output frames (clip_frames) — the timeline the video and audio
    really have."""
    over = (spec.get("style") or {}).get("overrides") or {}
    timeline = []
    for c in clips:
        speed = c["speed"]
        if fps:
            speed = (c["end"] - c["start"]) / (clip_frames(c, fps) / fps)
        timeline.append({"start": c["start"], "end": c["end"], "speed": speed})
    return timeline_map.map_to_output(
        timeline, spec.get("words") or [], offset_ms=float(over.get("offsetMs") or 0.0))


# ── worker side: running it ─────────────────────────────────────────


def _layer_input(spec: dict[str, Any], mapped: dict[str, Any], src: dict[str, Any],
                 frames: int, fonts: list[dict], band: dict | None = None,
                 trace: str | None = None) -> dict[str, Any]:
    style = spec.get("style") or {}
    out = {
        "words": [{k: w[k] for k in ("id", "text", "start", "end", "breakBefore") if k in w}
                  for w in mapped["words"]],
        "breaks": mapped["breaks"],
        # Every override, the per-caption position / size (UT5,
        # overrides.captions keyed by the caption's first word id) included:
        # the layer draws them as the editor's preview does.
        "style": {"presetId": style.get("presetId") or "none",
                  "overrides": dict(style.get("overrides") or {})},
        # a spec of an API before wave 3b has none: the layer then follows
        # the rules of version-2 docs, as that API's editor did
        "docVersion": spec.get("docVersion") or edit_doc.LEGACY_DOC_VERSION,
        "lang": spec.get("language") or "en",
        "W": src["W"], "H": src["H"], "fps": src["fps"], "frames": frames,
        "fontsDir": str(Path(os.environ.get("CLEO_CAPTION_FONTS_DIR") or FONTS_DIR)),
        "fonts": fonts,
    }
    if band is not None:
        out["band"] = band
    if trace:
        out["trace"] = trace
    return out


def _node_cmd(mode: str) -> list[str]:
    node = node_binary()
    bundle = layer_bundle()
    if not node or not bundle.is_file():
        raise CaptionLayerError(
            f"caption layer unavailable (node: {node}, {bundle} missing?)")
    return [node, str(bundle), mode]


def layer_plan(layer_in: dict[str, Any], timeout: float = 120) -> dict[str, Any]:
    try:
        r = subprocess.run(_node_cmd("plan"),
                           input=json.dumps(layer_in).encode(),
                           capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise CaptionTimeoutError(
            f"caption layer plan exceeded {timeout:.0f} s") from None
    if r.returncode != 0:
        # 3: a font file failed to load; 4: characters no font covers, or
        # the job's CJK font isn't there (render-layer.ts: counted on
        # stderr, named on stdout). The first line only — what the layer
        # says of itself, not a stack of the captions.
        first = (r.stderr.decode(errors="replace").strip().splitlines()
                 or [""])[0][:300]
        msg = f"caption layer plan failed (exit {r.returncode}): {first}"
        if r.returncode == 4:
            try:
                missing = json.loads(r.stdout.decode())
                chars = "".join(str(c) for c in missing["chars"])
            except (ValueError, KeyError, TypeError):
                missing, chars = {}, ""
            if chars and not missing.get("fonts"):
                raise CaptionCharactersError(msg, chars)
        cls = CaptionFontError if r.returncode in (3, 4) else CaptionLayerError
        raise cls(msg)
    return json.loads(r.stdout.decode())


def _fetch_fonts(spec: dict[str, Any], work: Path,
                 fetch: Callable[[str, str], Any] | None) -> list[dict]:
    """The job's font subsets on local disk. A subset that can't be
    fetched fails the render: the image has no CJK system font, the
    captions would be tofu."""
    out = []
    for f in spec.get("fonts") or []:
        if fetch is None:
            raise CaptionFontError(f"no way to fetch caption font {f.get('id')}")
        d = work / "fonts"
        d.mkdir(parents=True, exist_ok=True)
        jp = d / os.path.basename(f["json"])
        tp = d / os.path.basename(f["ttf"])
        try:
            fetch(f["json"], str(jp))
            fetch(f["ttf"], str(tp))
        except Exception as e:
            raise CaptionFontError(f"caption font {f.get('id')} unavailable: "
                                   f"{type(e).__name__}: {e}") from e
        out.append({"id": f["id"], "json": str(jp), "file": str(tp)})
    return out


def _encoder_args(size: tuple[int, int], fps: float,
                  seconds: float | None = None) -> list[str]:
    from src.ffmpeg_utils import BT709_TV_ARGS, export_rate_cap
    return ["-c:v", "libx264",
            "-preset", os.environ.get("CLEO_V2_X264_PRESET", "veryfast"),
            "-crf", os.environ.get("CLEO_V2_CRF", "17"),
            *export_rate_cap(*size, fps, seconds),
            *BT709_TV_ARGS]


def _ffmpeg_threads() -> list[str]:
    try:
        n = max(0, int(os.environ.get("CLEO_FFMPEG_THREADS", "4")))
    except ValueError:
        n = 4
    return ["-threads", str(n)] if n else []


def _watch(procs: list[subprocess.Popen], cancel_check: Callable[[], bool] | None,
           timeout: float) -> None:
    t0 = time.monotonic()
    while any(p.poll() is None for p in procs):
        if cancel_check and cancel_check():
            for p in procs:
                p.kill()
            raise InterruptedError("Cancelled")
        if time.monotonic() - t0 > timeout:
            for p in procs:
                p.kill()
            raise CaptionTimeoutError(f"v2 render exceeded {timeout:.0f} s")
        time.sleep(0.05)


def _tail(fh) -> str:
    fh.seek(0)
    return fh.read().decode(errors="replace")[-800:]


def render_primary(
    mezz: str,
    out_path: str,
    segments: list,
    effects: list[dict] | None,
    spec: dict[str, Any],
    work: str | Path,
    *,
    fetch: Callable[[str, str], Any] | None = None,
    timings: dict[str, float] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    progress: Callable[[str, float], None] | None = None,
    trace: str | None = None,
    out_short: int | None = None,
) -> dict[str, Any]:
    """Cut + captions + encode in one ffmpeg pass (module doc). Returns
    {frames, band, path: 'select'|'segments', clips, plan, size}.
    `out_short`: the export's short side in px below the mezz's (an
    export quality, backend/exports.py): the captions are drawn at the
    mezz's size and the frame scaled down in the same pass."""
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    timings = timings if timings is not None else {}
    t = time.monotonic()
    src = probe(mezz)
    clips = clip_plan(segments, effects, src["fps"])
    if not clips:
        raise CaptionLayerError("nothing to render: no clip is a frame long")
    seg = needs_segment_inputs(clips, src["cfr"])
    frames = output_frames(clips, src["fps"])
    mapped = output_words(spec, clips, src["fps"])
    style = spec.get("style") or {}
    band = None
    plan: dict[str, Any] = {}
    layer_in = None
    if (style.get("presetId") or "none") != "none" and mapped["words"]:
        fonts = _fetch_fonts(spec, work, fetch)
        layer_in = _layer_input(spec, mapped, src, frames, fonts, trace=trace)
        plan = layer_plan(layer_in)
        band = plan.get("band")
        if plan.get("stripped"):
            # a count only: caption text is the user's content
            print(f"[captions] warning: {plan['stripped']} emoji/symbol character(s) "
                  "without a caption font left out (as in the preview)", flush=True)
        if band:
            layer_in["band"] = band
        else:
            layer_in = None
    timings["captions_plan"] = round(time.monotonic() - t, 3)
    t = time.monotonic()
    inputs, graph, audio = build_graph(
        clips, src, layer=band if layer_in else None,
        # Decided on the API side (build_spec): the worker (Modal) has no
        # CLEO_LOUDNORM of its own, so a loudness in the spec is applied.
        loudness=spec.get("loudness"),
        segment_inputs=seg)
    size = (src["W"], src["H"])
    if out_short and min(size) > int(out_short):
        from backend.pipeline import scaled_size
        size = scaled_size(src["W"], src["H"], int(out_short))
        graph = graph.replace("[vout]", "[vfull]") + (
            f";[vfull]scale={size[0]}:{size[1]}:flags=lanczos,setsar=1[vout]")
    from src.ffmpeg_utils import filter_complex_args, get_ffmpeg_path, knows_alpha_mode
    cmd = [get_ffmpeg_path(), "-y", "-v", "error"]
    if layer_in is None:
        cmd.append("-nostdin")
    for extra in inputs:
        cmd += [*_ffmpeg_threads(), *extra, "-i", mezz]
    if layer_in is not None:
        # The layer's alpha is premultiplied (the overlay's alpha= below).
        # Said so where ffmpeg knows alpha modes: ffmpeg 9 takes the
        # rawvideo frames' unknown mode for straight and the overlay came
        # out wrong (measured: opaque white Y 218 for 235, 50 % white over
        # grey 117 for 181, the captions about 10 RGB levels dark); named,
        # ffmpeg 9 composites exactly as ffmpeg 7 (235 / 181).
        alpha = (["-alpha_mode", "premultiplied"]
                 if knows_alpha_mode(get_ffmpeg_path()) else [])
        cmd += ["-f", "rawvideo", "-pix_fmt", "rgba", *alpha,
                "-s", f"{src['W']}x{band['height']}",
                "-framerate", src["rate"], "-thread_queue_size", "64",
                "-i", "pipe:0"]
    graph_args, script = filter_complex_args(graph, work)
    cmd += graph_args
    cmd += ["-map", "[vout]"]
    if audio:
        cmd += ["-map", "[aout]", "-c:a", "aac", "-b:a", AUDIO_BITRATE]
    fps = float(Fraction(src["rate"]))
    cmd += [*_encoder_args(size, fps, frames / fps), *_ffmpeg_threads(), "-r", src["rate"],
            "-movflags", "+faststart", out_path]
    timeout = float(os.environ.get("CLEO_V2_TIMEOUT_S") or 1800)
    if progress:
        progress("Rendering…", 15)
    with tempfile.TemporaryFile() as ferr, tempfile.TemporaryFile() as nerr:
        node = None
        try:
            if layer_in is not None:
                node = subprocess.Popen(_node_cmd("render"), stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=nerr)
                ff = subprocess.Popen(cmd, stdin=node.stdout, stdout=subprocess.DEVNULL,
                                      stderr=ferr)
                node.stdout.close()
                feeder = threading.Thread(target=_feed, args=(node, layer_in), daemon=True)
                feeder.start()
                _watch([ff, node], cancel_check, timeout)
                feeder.join(timeout=5)
            else:
                ff = subprocess.Popen(cmd, stdin=subprocess.DEVNULL,
                                      stdout=subprocess.DEVNULL, stderr=ferr)
                _watch([ff], cancel_check, timeout)
        finally:
            if script:
                Path(script).unlink(missing_ok=True)
        # ffmpeg first: when it fails, the layer only sees a closed pipe.
        if ff.returncode != 0 or not Path(out_path).is_file():
            raise CaptionLayerError(f"ffmpeg v2 render failed (exit {ff.returncode}): {_tail(ferr)}")
        if node is not None and node.returncode != 0:
            raise CaptionLayerError(f"caption layer failed (exit {node.returncode}): {_tail(nerr)}")
        if node is not None:
            line = _tail(nerr).strip().splitlines()
            if line:
                print(line[-1], flush=True)
    timings["encode"] = round(time.monotonic() - t, 3)
    return {"frames": frames, "band": band, "path": "segments" if seg else "select",
            "clips": len(clips), "size": list(size), "plan": {k: plan.get(k) for k in ("pages", "presetId", "approximate", "fonts", "stripped")}}


def _feed(node: subprocess.Popen, layer_in: dict[str, Any]) -> None:
    try:
        node.stdin.write(json.dumps(layer_in).encode())
    except (BrokenPipeError, OSError):
        pass
    finally:
        try:
            node.stdin.close()
        except OSError:
            pass
