"""Exports after the first one (UX11; flows.md §3.6–3.10, PLAN 2.6/2.10).

Pure helpers — stdlib only, the task queue's worker imports this on
Modal too — for:

- **The export limit** (the owner's rule of Dec 2026; the fair-use share
  of UX11 before it): a video can be exported CLEO_EXPORTS_PER_VIDEO (3)
  times. After that none starts, whatever the minutes say, and none can
  be bought; no export ever costs minutes. Every export that ended with
  a finished video counts (exports_done), the instant one of a
  speculative render too; one that failed, was cancelled or interrupted
  doesn't. Whose videos have it: access.exports_limited (everyone whose
  uploads are metered, but the owner). It refuses where uploads are
  refused (access.enforced): 409 export_limit, looked at in the
  compare-and-set that starts the export (main._ExportRules), so that
  two at once never get one more. Reopening a finished project is
  refused the same way: nobody edits for nothing.
- **What an account's export may cost us**: it plays no longer than a
  timeline may be, twice the upload and a minute (main._timeline_limit),
  counted as the finished video plays — a clip slowed to a quarter
  counts four times — and no longer than a render can finish
  (pipeline.longest_render_s); its request (request_units) carries
  caption units the render and its save can use: a failed export doesn't
  count, so none may start that is bound to fail.
- **Caps** (abuse guards): CLEO_MAX_RENDERS_PER_USER exports of one
  account at once (429 too_many_renders), CLEO_MAX_RENDERS_PER_JOB_DAY
  starts per video per 24 h (429 render_limit; under an export limit
  that and 5 more: only exports that fail get there),
  CLEO_MAX_RENDER_QUEUE waiting exports (503 server_busy). 0 = off.
- **Instant export** (speculative render, CLEO_SPECULATIVE_RENDER=1):
  what a render of the job as analysed would get — its fingerprint —
  so a later POST /render of exactly that can take the finished result.
- **Export without the editor** (the Vorschau's "Fertigstellen"): the
  caption units of the job as stored (stored_units), unless only the
  editor can make them (needs_editor).
- **Bonus clips** only for an untouched timeline (review G6).
- **Download names** (review F9) and the **SRT / VTT** caption files
  (review F8) of the latest export.
"""
from __future__ import annotations

import bisect
import hashlib
import json
import math
import os
import re
import time
import unicodedata
from typing import Any, Callable, Iterable

from backend.doc import MAX_WORD_TEXT

DAY_S = 86400.0
# Bonus clips only from videos at least this long (output seconds).
HOOKS_MIN_OUTPUT_S = 90.0


# ── settings ─────────────────────────────────────────────────────────


def _env_num(name: str, default: float) -> float:
    try:
        v = float((os.environ.get(name) or "").strip() or default)
    except ValueError:
        return float(default)
    return v if math.isfinite(v) else float(default)


def exports_per_video() -> int:
    """CLEO_EXPORTS_PER_VIDEO: how often a video can be exported (default
    3, 0 = no limit). Only a 0 switches the limit off: a value that is no
    such number reads as the default."""
    n = _env_num("CLEO_EXPORTS_PER_VIDEO", 3)
    return int(n) if n == 0 or n >= 1 else 3


def max_renders_per_user() -> int:
    """CLEO_MAX_RENDERS_PER_USER (default 1, 0 = no cap)."""
    return max(0, int(_env_num("CLEO_MAX_RENDERS_PER_USER", 1)))


def max_render_queue() -> int:
    """CLEO_MAX_RENDER_QUEUE: exports that may wait for a render slot
    (default 200, 0 = no cap). Without the task queue 50: there each one
    waits in a thread of this process, its captions in memory."""
    from backend import taskq
    return max(0, int(_env_num("CLEO_MAX_RENDER_QUEUE",
                               200 if taskq.enabled() else 50)))


# Starts per video in 24 h beyond the ones its export limit allows.
_STARTS_BEYOND_LIMIT = 5


def max_renders_per_job_day(limit: int | None = None) -> int:
    """CLEO_MAX_RENDERS_PER_JOB_DAY: starts of a video's exports in 24 h
    (default 20, 0 = no cap). Where an export `limit` binds: that many
    and 5 more, so that only exports which fail get there; a lower
    setting holds."""
    if not limit:
        return max(0, int(_env_num("CLEO_MAX_RENDERS_PER_JOB_DAY", 20)))
    cap = limit + _STARTS_BEYOND_LIMIT
    return min(cap, max(0, int(_env_num("CLEO_MAX_RENDERS_PER_JOB_DAY", cap))))


def speculative_enabled() -> bool:
    """CLEO_SPECULATIVE_RENDER=1: render v2-engine jobs once right after
    their analysis, so an export without changes is instant."""
    return (os.environ.get("CLEO_SPECULATIVE_RENDER") or "").strip() == "1"


# ── the export limit ─────────────────────────────────────────────────


def exports_allowed(job: Any, limit: int) -> int:
    """`limit`, the exports every video gets, and those the owner gave this
    one back (POST /admin/credits/export): a finished video had a fault
    of ours."""
    return limit + int(getattr(job, "exports_extra", 0) or 0)


def exports_done(job: Any) -> int:
    """The video's exports that ended with a finished video: the renders
    (renders_ok) and the instant one. A job has at most one speculative
    render, and once taken it stays "promoted" (main._promote_spec)."""
    spec = getattr(job, "spec", None)
    instant = isinstance(spec, dict) and spec.get("status") == "promoted"
    return int(job.renders_ok or 0) + instant


def recent_renders(times: Iterable[Any] | None, now: float | None = None) -> list[float]:
    """The export request times of the last 24 h (job.render_times)."""
    now = time.time() if now is None else now
    out = []
    for t in times or ():
        try:
            f = float(t)
        except (TypeError, ValueError):
            continue
        if now - DAY_S < f <= now + 60:
            out.append(f)
    return out


# ── what an export request carries ───────────────────────────────────

# The times a caption unit may have, in seconds: a day either way — far
# past any video, far from where milliseconds stop being numbers.
MAX_UNIT_TIME_S = DAY_S
# The longest text of one caption, as a saved sentence's (main.py
# post_phrases), and of a word in it, as an edit doc's: more of either is
# off the frame, or too small to see, and every letter is drawn.
MAX_UNIT_TEXT = 2000
_LONG_WORD = re.compile(r"\S{%d}(?=\S)" % MAX_WORD_TEXT)
_SURROGATE = re.compile("[\ud800-\udfff]")


def _usable_time(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and abs(value) <= MAX_UNIT_TIME_S)      # (never true of NaN)


def storable_text(text: str) -> str:
    """`text` without what can't be stored or sent on: NUL characters,
    and the half of an emoji a browser leaves when it cuts a text in the
    middle of one (a lone UTF-16 surrogate)."""
    if "\x00" in text:
        text = text.replace("\x00", "")
    if _SURROGATE.search(text):
        text = text.encode("utf-16-le", "surrogatepass").decode(
            "utf-16-le", "ignore")
    return text


def unit_text(text: str) -> str:
    """A caption unit's text as it is saved and drawn: its storable_text,
    up to MAX_UNIT_TEXT, a word over MAX_WORD_TEXT in pieces of that size
    (as the editor cuts it: web/src/features/editor/state/doc.ts
    wordTokens)."""
    return _LONG_WORD.sub(r"\g<0> ", storable_text(text)[:MAX_UNIT_TEXT])


def clean_units(units: Iterable[dict]) -> list[dict]:
    """The caption units with their unit_text: one half emoji would
    fail the export once its video is made (_digest)."""
    return [{**u, "text": unit_text(str(u.get("text") or ""))}
            for u in units]


def request_units(units: Iterable[Any]) -> list[dict]:
    """The caption units of an export request as the render and its save
    can use them (clean_units). ValueError for any no editor sends: not
    an object, a `text` that is no string, a time (`start` and `end`,
    `original_start` and `original_end`, or both) that is no number
    within MAX_UNIT_TIME_S. Such a unit fails the export, some of them
    only once the video is made: a time without milliseconds, in the
    caption files saved with it."""
    units = list(units)
    for u in units:
        if not isinstance(u, dict):
            raise ValueError("a caption unit is no object")
        if not isinstance(u.get("text"), (str, type(None))):
            raise ValueError("a caption unit's text is no string")
        for edge in ("start", "end"):
            times = [u[k] for k in (f"original_{edge}", edge) if k in u]
            if not times or not all(map(_usable_time, times)):
                raise ValueError(f"a caption unit's {edge} is no time")
    return clean_units(units)


# ── fingerprints ─────────────────────────────────────────────────────


def _digest(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def _ms(x: Any) -> int | None:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return int(round(f * 1000)) if math.isfinite(f) else None


def clip_plan(segments: Iterable[Any] | None,
              effects: list[dict] | None) -> list[list[Any]]:
    """The rendered clip plan: [start ms, end ms, speed, fadeIn, fadeOut,
    volume] per kept segment, in order."""
    segs = list(segments or [])
    effs = list(effects or [])
    if len(effs) != len(segs):
        effs = [{} for _ in segs]
    out = []
    for seg, eff in zip(segs, effs):
        try:
            s, e = float(seg[0]), float(seg[1])
        except (TypeError, ValueError, IndexError, KeyError):
            continue
        eff = eff if isinstance(eff, dict) else {}
        out.append([_ms(s), _ms(e),
                    round(float(eff.get("speed") or 1.0), 4),
                    round(float(eff.get("fadeIn") or 0.0), 3),
                    round(float(eff.get("fadeOut") or 0.0), 3),
                    round(float(1.0 if eff.get("volume") is None
                                else eff.get("volume")), 3)])
    return out


def segments_hash(segments: Iterable[Any] | None,
                  effects: list[dict] | None = None) -> str:
    """job.analysis_segments_hash: the clip plan the analysis made."""
    return _digest(clip_plan(segments, effects))


def job_plan_hash(job: Any) -> str:
    return segments_hash(job.segments,
                         (job.settings or {}).get("segment_effects"))


def hooks_allowed(job: Any, output_s: float) -> bool:
    """Bonus clips for this render (review G6): only when the timeline is
    the analysis' own (their times are found on it) and the video is at
    least HOOKS_MIN_OUTPUT_S long. Jobs analysed before the hash existed
    keep today's behaviour."""
    if output_s < HOOKS_MIN_OUTPUT_S:
        return False
    want = getattr(job, "analysis_segments_hash", None)
    return not want or want == job_plan_hash(job)


def is_v2(job: Any) -> bool:
    """The job's latest export came from the v2 export sheet (POST /render
    {"client": "v2"}, kept as job.export_client). With accounts off every
    UX11 rule that changes an export applies only then; a v1 export
    behaves as before — except the abuse caps (main._render_caps), which
    hold for every export. With `accounts` on, the rules that save a paid
    call hold for every export too (settings_for_render, keep_social):
    leaving the marker out must not buy a search for bonus clips each
    time."""
    return getattr(job, "export_client", None) == "v2"


def settings_for_render(job: Any, output_s: float,
                        accounts: bool = False) -> dict[str, Any]:
    """The settings a render gets: v2 exports, and with `accounts` on
    every one, with the bonus-clip gate (render_settings), v1 exports
    job.settings as before."""
    if accounts or is_v2(job):
        return render_settings(job, output_s)
    return job.settings


def social_digest(subtitles: Iterable[Any] | None,
                  segments: Iterable[Any] | None) -> str:
    """What a post text was made from: the export's captions and cut."""
    return _digest({"units": canonical_units(subtitles),
                    "plan": clip_plan(segments, None)})


def keep_social(job: Any, subtitles: Iterable[Any] | None,
                accounts: bool = False) -> bool:
    """A v2 export, and with `accounts` on every one, keeps the stored
    post text when it was made from the same transcript and cut (no LLM
    call); a v1 export always makes it again, as before."""
    return ((accounts or is_v2(job)) and bool(job.social_caption)
            and getattr(job, "social_source", None)
            == social_digest(subtitles, job.segments))


def render_settings(job: Any, output_s: float) -> dict[str, Any]:
    """job.settings as a render gets them (the job itself is not
    changed): bonus clips switched off unless hooks_allowed; and for a
    job whose captions are off ("Ohne Untertitel", Job._captions_off)
    without a v1 caption_preset of its own — the start screen sends only
    the caption style — caption_preset "none", so a v1-engine render
    burns no captions instead of the burn's default "clean". A job with
    captions keeps its preset."""
    settings = dict(job.settings or {})
    if not hooks_allowed(job, output_s):
        settings["hook_clips_enabled"] = False
    off = getattr(job, "_captions_off", None)
    if not settings.get("caption_preset") and callable(off) and off():
        settings["caption_preset"] = "none"
    return settings


def canonical_units(subtitles: Iterable[Any] | None) -> list[list[Any]]:
    """A render payload's caption units as [text, start ms, end ms] in
    source time (original_start / original_end when given, as the burn
    places them), whitespace-normalized, empty ones and repeats dropped —
    so the same captions compare equal however a client shaped them."""
    out: list[list[Any]] = []
    seen: set[tuple] = set()
    for u in subtitles or ():
        if not isinstance(u, dict):
            continue
        text = " ".join(str(u.get("text") or "").split())
        if not text:
            continue
        s = _ms(u.get("original_start", u.get("start")))
        e = _ms(u.get("original_end", u.get("end")))
        if s is None or e is None:
            continue
        key = (text, s, e)
        if key in seen:
            continue
        seen.add(key)
        out.append([text, s, e])
    return out


def units_hash(subtitles: Iterable[Any] | None) -> str:
    return _digest(canonical_units(subtitles))


def state_fingerprint(job: Any, style: dict | None) -> str:
    """Everything besides the caption units that changes what a render
    of `job` looks like: the clip plan with its effects, the caption
    style and engine, and the revisions of the edit doc and the v1
    transcript. Any save in the editor moves it."""
    settings = job.settings or {}
    return _digest({
        "plan": clip_plan(job.segments, settings.get("segment_effects")),
        "style": style,
        "preset": settings.get("caption_preset"),
        "doc_rev": float(job.doc_rev or 0),
        "phrases_rev": float(job.edited_phrases_rev or 0),
        "disabled_cuts": [],
    })


def analysis_units(job: Any) -> list[dict]:
    """The caption units an unedited editor sends for this job (the
    analysis' word units, as GET /subtitles hands them out): what a
    speculative render draws."""
    out = []
    for u in job.subtitles or ():
        if not isinstance(u, dict) or not str(u.get("text") or "").strip():
            continue
        s = u.get("original_start", u.get("start"))
        e = u.get("original_end", u.get("end"))
        out.append({"start": u.get("start", s), "end": u.get("end", e),
                    "text": u.get("text"), "original_start": s,
                    "original_end": e})
    return out


_DOC_SENTENCE_END = re.compile(r"[.!?…。！？][\"'»”)\]]*$")
MIN_UNIT_S = 0.05


def removed_ranges(segments: Iterable[Any] | None, duration: float | None,
                   min_s: float = 0.05) -> list[tuple[float, float]]:
    """The source ranges the timeline cuts away — web/src/features/editor/
    v2/model.ts removedRanges (via useCuts removedOf: none without a kept
    clip)."""
    kept = []
    for seg in segments or ():
        try:
            s, e = float(seg[0]), float(seg[1])
        except (TypeError, ValueError, IndexError):
            continue
        if e > s:
            kept.append((max(0.0, s), min(float(duration or e) or e, e)))
    if not kept:
        return []
    kept.sort()
    dur = float(duration or 0.0)
    out: list[tuple[float, float]] = []
    cursor = 0.0
    for s, e in kept:
        if s - cursor >= min_s:
            out.append((cursor, s))
        cursor = max(cursor, e)
    if dur - cursor >= min_s:
        out.append((cursor, dur))
    return out


# web/src/features/editor/state/cuts.ts: Whisper stretches a word over
# the pause it ends in (or starts after), so a word longer than
# LONG_WORD_S has its sound at one end — about WORD_SOUND_S of it.
LONG_WORD_S = 1.2
WORD_SOUND_S = 0.4


def word_probes(w: dict) -> tuple[float, ...]:
    """The source moments that decide whether a word plays — cuts.ts
    wordProbes: its middle; for a word longer than LONG_WORD_S the
    middles of a word's length (WORD_SOUND_S) at its head and at its
    tail: it plays when either does."""
    s, e = float(w["start"]), float(w["end"])
    if e - s > LONG_WORD_S:
        return (s + WORD_SOUND_S / 2, e - WORD_SOUND_S / 2)
    return ((s + e) / 2,)


def cut_by(removed: Iterable[Any] | None) -> Callable[[dict], bool] | None:
    """A word cut by the `removed` source ranges — cuts.ts cutBy: every
    probe of it (word_probes) lies in one of them, ends included. None
    without ranges. (Searched like the web's rangeAt; the ranges are
    sorted and merged first, so any list gives its union.)"""
    spans: list[list[float]] = []
    for a, b in sorted((float(r[0]), float(r[1])) for r in removed or ()):
        if spans and a <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], b)
        else:
            spans.append([a, b])
    if not spans:
        return None
    starts = [a for a, _ in spans]

    def cut(w: dict) -> bool:
        for t in word_probes(w):
            i = bisect.bisect_right(starts, t) - 1
            if i < 0 or t > spans[i][1]:
                return False
        return True
    return cut


def _lasts(words: list[dict]) -> bool:
    """Is a unit of these words on for longer than MIN_UNIT_S?"""
    return float(words[-1]["end"]) - float(words[0]["start"]) > MIN_UNIT_S


def doc_units(words: Iterable[dict] | None,
              removed: list[tuple[float, float]] | None = None) -> list[dict]:
    """The caption units the v2 editor sends for an unedited doc — the
    Python twin of web/src/features/editor/state/doc.ts captionUnits
    (phrasesToUnits returns them unchanged for unedited sentences):
    hidden words left out; a segment ends at a sentence end, a pause
    over 1.5 s or a forced break; inside it a word of ≤ 3 characters
    takes the next one with it; a unit of ≤ 0.05 s joins a neighbour.
    For the v2 engine both shapes draw the same words (build_spec maps
    units onto the doc's words), so an instant export accepts either.
    `removed` (UX10 exportCaptionSource): the words cut from the video
    (cut_by: by the same rule as the editor's Text tab, its export and
    the Vorschau — a long word plays when its head or its tail does) are
    left out and end the segment — no unit glues across a cut.
    testdata/cut_words_vectors.json holds both sides to that rule."""
    segs: list[list[dict]] = []
    seg: list[dict] = []
    forced = False
    cut = cut_by(removed)
    for w in words or ():
        if not isinstance(w, dict):
            continue
        if cut is not None and cut(w):
            forced = forced or bool(w.get("breakBefore"))
            if seg:
                segs.append(seg)
            seg = []
            continue
        if w.get("hidden"):
            forced = forced or bool(w.get("breakBefore"))
            continue
        prev = seg[-1] if seg else None
        brk = forced or bool(w.get("breakBefore"))
        forced = False
        if prev is not None and (
                brk or _DOC_SENTENCE_END.search(str(prev.get("text") or ""))
                or float(w["start"]) - float(prev["end"]) > 1.5):
            segs.append(seg)
            seg = []
        seg.append(w)
    if seg:
        segs.append(seg)
    out: list[dict] = []
    for sw in segs:
        groups: list[list[dict]] = []
        i = 0
        while i < len(sw):
            if len(str(sw[i].get("text") or "").strip()) <= 3 and i + 1 < len(sw):
                groups.append([sw[i], sw[i + 1]])
                i += 2
            else:
                groups.append([sw[i]])
                i += 1
        units: list[list[dict]] = []
        for g in groups:
            if not units or _lasts(units[-1]):
                units.append(g)
            else:
                units[-1].extend(g)
        while len(units) > 1 and not _lasts(units[-1]):
            short = units.pop()
            units[-1].extend(short)
        for g in units:
            out.append({"start": g[0]["start"], "end": g[-1]["end"],
                        "text": " ".join(str(w.get("text") or "").strip() for w in g),
                        "original_start": g[0]["start"],
                        "original_end": g[-1]["end"]})
    return out


def stored_units(job: Any) -> list[dict]:
    """The caption units of the job as stored, for an export started
    without the editor (POST /render {"source": "stored"}): what the v2
    editor sends for it — the edit doc's words that play (doc_units minus
    the timeline's cuts; none when every word was deleted) — or, for a
    job without a doc, the analysis' units (one with sentence edits needs
    the editor: needs_editor). Left out, as only an open editor applies
    them: the forced break where a reordered timeline jumps (cuts.ts
    reorderBreaks), so a unit there may join words of both places, and
    v1-editor sentence edits newer than the doc (state/reconcile.ts)."""
    if isinstance(job.doc, dict):
        words = job.doc.get("words")
        return doc_units(words if isinstance(words, list) else None,
                         removed_ranges(job.segments, job.duration))
    return analysis_units(job)


def needs_editor(job: Any) -> bool:
    """A job without an edit doc whose transcript was edited as
    sentences (job.edited_phrases, saved by the editor's sentence view:
    an empty list when every sentence was deleted, as GET /subtitles
    hands it back): only the editor turns those into caption units
    (phraseUnits.ts phrasesToUnits), so an export without it (POST
    /render {"source": "stored"}) is refused (422 needs_editor) instead
    of drawing the analysis' captions."""
    return (not isinstance(job.doc, dict)
            and isinstance(getattr(job, "edited_phrases", None), list))


def spec_unit_digests(job: Any, units: list[dict]) -> list[str]:
    """What a POST /render of the unedited job may carry: the analysis'
    units (v1 editor) and, with an edit doc, the doc's (v2 editor)."""
    out = [units_hash(units)]
    words = (job.doc or {}).get("words") if isinstance(job.doc, dict) else None
    if words:
        removed = removed_ranges(job.segments, job.duration)
        # the v2 editor's export source (UX10: the words that play), and
        # the doc's caption source of editors from before it
        for shape in (doc_units(words, removed), doc_units(words)):
            d = units_hash(shape)
            if d not in out:
                out.append(d)
    return out


def spec_ready(job: Any, style: dict | None) -> bool:
    """A finished speculative render that still matches the job as it is
    stored (no edit since its snapshot)."""
    spec = getattr(job, "spec", None)
    return bool(isinstance(spec, dict) and spec.get("status") == "done"
                and spec.get("output_keys")
                and spec.get("state") == state_fingerprint(job, style))


# ── download names (review F9) ───────────────────────────────────────

_TRANSLIT = {
    # Cyrillic (ISO 9-ish, readable ASCII)
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    "і": "i", "ї": "yi", "є": "ye", "ґ": "g",
    # Greek
    "α": "a", "β": "v", "γ": "g", "δ": "d", "ε": "e", "ζ": "z", "η": "i",
    "θ": "th", "ι": "i", "κ": "k", "λ": "l", "μ": "m", "ν": "n", "ξ": "x",
    "ο": "o", "π": "p", "ρ": "r", "σ": "s", "ς": "s", "τ": "t", "υ": "y",
    "φ": "f", "χ": "ch", "ψ": "ps", "ω": "o",
    # Latin letters NFKD doesn't take apart
    "ß": "ss", "æ": "ae", "ø": "o", "œ": "oe", "ł": "l", "đ": "d",
    "ð": "d", "þ": "th", "ı": "i",
}
_SLUG_MAX = 60


def slug(text: str | None) -> str:
    """ASCII file-name slug: lower case, transliterated (Latin accents,
    Cyrillic, Greek), other scripts dropped, words joined by '_'."""
    base = os.path.splitext(str(text or "").strip())[0] if text else ""
    out = []
    for ch in unicodedata.normalize("NFKD", base.lower()):
        if unicodedata.combining(ch):
            continue
        if ch.isascii():
            out.append(ch if ch.isalnum() else " ")
        else:
            out.append(_TRANSLIT.get(ch, " "))
    words = "".join(out).split()
    s = "_".join(words)
    if len(s) > _SLUG_MAX:
        s = s[:_SLUG_MAX].rsplit("_", 1)[0] or s[:_SLUG_MAX]
    return s.strip("_")


def aspect_tag(fmt: str, primary_aspect: str | None) -> str | None:
    """'9x16' for format '9:16'; the primary's own aspect for 'primary'
    (None when it keeps the source's frame)."""
    a = primary_aspect if fmt == "primary" else fmt
    if not a or a == "original" or ":" not in a:
        return None
    return a.replace(":", "x")


def download_name(title: str | None, fmt: str, primary_aspect: str | None,
                  created_at: float | None = None) -> str:
    """`{slug}_cleocuts_{aspect}.mp4` (hook clips: `…_clip_{k}.mp4`);
    `video_{yyyy-mm-dd}` when the title has no usable letters."""
    name = slug(title)
    if not name:
        when = created_at or time.time()
        name = "video_" + time.strftime("%Y-%m-%d", time.gmtime(when))
    if fmt.startswith("hook_"):
        k = re.sub(r"[^0-9]", "", fmt) or "1"
        return f"{name}_cleocuts_clip_{k}.mp4"
    tag = aspect_tag(fmt, primary_aspect)
    return f"{name}_cleocuts_{tag}.mp4" if tag else f"{name}_cleocuts.mp4"


# ── caption files (review F8) ────────────────────────────────────────

CUE_MAX_CHARS = 42
CUE_MAX_LINES = 2
CUE_MAX_S = 7.0
CUE_MIN_S = 0.5
_SENTENCE_END = re.compile(r"[.!?…。！？]['\"”’)\]]*$")


def export_captions(subtitles: Iterable[Any] | None, job: Any,
                    offset_ms: float = 0.0) -> dict[str, Any]:
    """What GET /captions.srt needs of an export, kept with it (the edit
    may change afterwards): the units it drew, its clips, the offset; and
    what else the finished video is described by once its editing has ended
    (jobs.end_of_editing): its frame and its caption style. Snapshots from
    before Dec 2026 lack those two."""
    clips = []
    for seg in job.edit_segments():
        clips.append([round(float(seg["start"]), 4), round(float(seg["end"]), 4),
                      round(float(seg.get("speed") or 1.0), 4)])
    units = [[u[0], u[1] / 1000.0, u[2] / 1000.0]
             for u in canonical_units(subtitles)]
    style = getattr(job, "_caption_style", None)
    return {"v": 1, "units": units, "clips": clips,
            "offset_ms": float(offset_ms or 0.0),
            "aspect": output_aspect(job),
            "style": style() if callable(style) else None}


def output_aspect(job: Any) -> str:
    """The frame an export of `job` as it is now has: the edit doc's
    format ("9:16", "16:9", "original", …), without one the upload's."""
    from backend import doc as edit_doc
    doc = getattr(job, "doc", None)
    fmt = doc.get("format") if isinstance(doc, dict) else None
    return ((fmt.get("aspect") if isinstance(fmt, dict) else None)
            or edit_doc.aspect_of(job.settings))


def doc_offset_ms(job: Any) -> float:
    """The v2 caption sync nudge (doc.style.overrides.offsetMs) — only
    the v2 engine applies it."""
    if job.caption_engine != "v2":
        return 0.0
    style = (job.doc or {}).get("style") if isinstance(job.doc, dict) else None
    over = (style or {}).get("overrides") if isinstance(style, dict) else None
    try:
        return float((over or {}).get("offsetMs") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _played_units(snapshot: dict[str, Any]) -> list[dict]:
    """The units of an export_captions() snapshot in OUTPUT time ("id":
    their place in it), those its clips leave out dropped."""
    from backend import timeline_map
    clips = [{"start": c[0], "end": c[1], "speed": c[2]}
             for c in snapshot.get("clips") or [] if len(c) >= 3]
    words = [{"id": i, "text": u[0], "start": u[1], "end": u[2]}
             for i, u in enumerate(snapshot.get("units") or []) if len(u) >= 3]
    return timeline_map.map_to_output(
        clips, words, float(snapshot.get("offset_ms") or 0))["words"]


def played_captions(snapshot: dict[str, Any] | None) -> dict[str, Any] | None:
    """An export_captions() snapshot without the units its clips leave
    out: what a project keeps of it once its editing has ended
    (jobs.end_of_editing). Its caption_cues are the same."""
    if not isinstance(snapshot, dict):
        return None
    units = snapshot.get("units") or []
    return {**snapshot, "units": [units[i] for i in sorted(
        u["id"] for u in _played_units(snapshot))]}


def caption_cues(snapshot: dict[str, Any] | None) -> list[tuple[float, float, list[str]]]:
    """Cues (start, end, lines) in OUTPUT time of an export_captions()
    snapshot: units outside the kept clips dropped, ≤ 42 characters per
    line, ≤ 2 lines, a new cue after a sentence end, at every cut and
    past CUE_MAX_S."""
    if not isinstance(snapshot, dict):
        return []
    cues: list[tuple[float, float, list[str]]] = []
    lines: list[str] = []
    start = end = 0.0
    run = None

    def flush() -> None:
        nonlocal lines
        if lines:
            cues.append((start, end, lines))
        lines = []

    for w in _played_units(snapshot):
        text = " ".join(str(w["text"]).split())
        if not text:
            continue
        if lines and (w["run"] != run or w["end"] - start > CUE_MAX_S):
            flush()
        if not lines:
            start, run = float(w["start"]), w["run"]
            lines = [text]
        else:
            cur = lines[-1]
            if len(cur) + 1 + len(text) <= CUE_MAX_CHARS:
                lines[-1] = f"{cur} {text}"
            elif len(lines) < CUE_MAX_LINES:
                lines.append(text)
            else:
                flush()
                start, run = float(w["start"]), w["run"]
                lines = [text]
        end = float(w["end"])
        if _SENTENCE_END.search(text):
            flush()
    flush()
    # Every cue at least CUE_MIN_S long where the next one leaves room;
    # never overlapping.
    out = []
    for i, (s, e, ls) in enumerate(cues):
        nxt = cues[i + 1][0] if i + 1 < len(cues) else None
        e = max(e, s + CUE_MIN_S)
        if nxt is not None:
            e = min(e, nxt)
        if e <= s:
            e = s + 0.001
        out.append((s, e, ls))
    return out


def _ts(t: float, sep: str) -> str:
    ms = int(round(max(0.0, t) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def to_srt(cues: list[tuple[float, float, list[str]]]) -> str:
    blocks = [f"{i}\n{_ts(s, ',')} --> {_ts(e, ',')}\n" + "\n".join(ls)
              for i, (s, e, ls) in enumerate(cues, 1)]
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def to_vtt(cues: list[tuple[float, float, list[str]]]) -> str:
    blocks = [f"{_ts(s, '.')} --> {_ts(e, '.')}\n"
              + "\n".join(_vtt_safe(x) for x in ls) for s, e, ls in cues]
    return "WEBVTT\n\n" + "\n\n".join(blocks) + ("\n" if blocks else "")


def _vtt_safe(line: str) -> str:
    return line.replace("&", "&amp;").replace("<", "&lt;").replace("-->", "→")


# ── The export's quality (owner, Dec 2026: 720p or 1080p, no 4K, and only
# up to the original's own) ─────────────────────────────────────────────
# A quality is the short side of the export in px. Every render is made
# from the job's mezz (pipeline.analyze_only: the upload, its longest
# side at most 1920, never scaled up), so the mezz's size is the ceiling.
# A quality below the mezz's scales the export down in the render
# (out_short_side).
QUALITIES: dict[str, int] = {"720": 720, "1080": 1080}
DEFAULT_QUALITY = "1080"
# A video a little under a quality still offers it (a 1072 px phone
# frame is 1080p).
_QUALITY_SLACK = 0.9
# A job analysed before video_size: what it offers. (Its mezz is at most
# 1080p, or a square one of any size.)
_UNKNOWN_SHORT = 1080
# 4K was a quality for a while: a page from then gets 1080p, not an error.
_QUALITY_ALIASES = {"720p": "720", "1080p": "1080", "2160": "1080",
                    "2160p": "1080", "4k": "1080"}


def _video_sides(job: Any) -> tuple[int, int] | None:
    """(short, long) side of the job's mezz in px (video_size), None when
    not recorded."""
    size = getattr(job, "video_size", None)
    try:
        w, h = int(size[0]), int(size[1])
    except (TypeError, ValueError, IndexError, KeyError):
        return None
    return (min(w, h), max(w, h)) if w > 0 and h > 0 else None


def video_short_side(job: Any) -> int | None:
    """The short side of the job's mezz in px, None when not recorded."""
    sides = _video_sides(job)
    return sides[0] if sides else None


def export_qualities(job: Any) -> list[str]:
    """The qualities an export of the job offers, lowest first: each up
    to the mezz's own (720p always). A film whose pixels were made square
    (job.made_square) is of the quality whose frame it fills: behind a lens
    that squeezes, 1920 x 1080 pixels became 1920 x 810."""
    short, long = _video_sides(job) or (_UNKNOWN_SHORT, 0)
    if getattr(job, "made_square", False):
        short = max(short, long * 9 / 16)
    offered = [q for q, px in QUALITIES.items() if px * _QUALITY_SLACK <= short]
    return offered or ["720"]


def default_quality(job: Any) -> str:
    """1080p, or the highest the job offers when that is lower."""
    offered = export_qualities(job)
    return DEFAULT_QUALITY if DEFAULT_QUALITY in offered else offered[-1]


def pick_quality(job: Any, requested: Any) -> str:
    """The quality an export request asks for (POST /render "quality"):
    none → the default; one above the video's own → its highest (a
    second tab's or an old page's choice: the export is never scaled
    up). Raises ValueError for a value that is no quality."""
    if requested is None:
        return default_quality(job)
    q = str(requested).strip().lower()
    q = _QUALITY_ALIASES.get(q, q)
    if q not in QUALITIES:
        raise ValueError(f"unknown quality {requested!r}")
    offered = export_qualities(job)
    return q if q in offered else offered[-1]


def is_own_size(job: Any, quality: str | None) -> bool:
    """Is `quality` the mezz's own size, so that a video already rendered
    at that size (the speculative one) will do? A mezz of unknown size
    counts as 1080p."""
    px = QUALITIES.get(quality or "")
    return px is None or px >= (video_short_side(job) or _UNKNOWN_SHORT)


def out_short_side(job: Any, quality: str | None) -> int | None:
    """The short side (px) the render scales the export down to for
    `quality`; None: the mezz's own size (no scaling; also every export
    from before the choice). For a mezz of unknown size the quality's own:
    the render only ever scales down."""
    px = QUALITIES.get(quality or "")
    if px is None:
        return None
    short = video_short_side(job)
    return px if short is None or px < short else None
