"""Filler word detection module for SmartCut video editor.

Detects filler words (um, uh, like, etc.) in Whisper transcription results
and provides time ranges for removal. Works with Whisper's word-level timestamps
to identify and segment filler words across multiple languages.

Usage:
    detector = FillerDetector(language="auto", sensitivity="medium")
    fillers = detector.detect_fillers(transcription_result)
    filler_segments = detector.get_filler_segments(transcription_result)
    clean_segments = detector.filter_segments(speech_segments, filler_segments)
"""

import re
from dataclasses import dataclass
from typing import Optional


# Languages Whisper writes without spaces between the words.
NO_SPACES = frozenset({"zh", "ja", "th", "lo", "my", "yue"})

# Filler sounds that are a word in no language, in any spelling Whisper
# produces — äh, äääh, ähmm, öhm, øh, ehm, uh, uhm, hm, hmmm, mhm, mmm,
# French "euh", Polish and Czech "yyy", "eee", Russian "эээ", "хм",
# Turkish "ııı", Romanian "ăăă", Greek "χμ". Cut and never captioned in
# every language, also one nobody listed below: German speakers say 'uh'
# too, and Whisper's English pass writes German 'äh' as 'uh'.
_SOUND = (
    r"ä+h+m*|ä{3,}|ö+h+m*|ö{3,}|ø+h+m*|ø{3,}|e+h+m+|e{2,}h+|e+h{2,}|e{3,}"
    r"|e+u+h+m*|a+h+m+|u+h+m*|h+m+|m+h+m*|m{2,}h*|y{3,}|ă{2,}|i?ı{2,}h*m*"
    r"|э{2,}м*|э+м{2,}|х+м+|г+м+|м{2,}|χ+μ+|μ{2,}|ε{3,}|ъ{2,}"
)
# Sounds that are a filler in one language and a word in another: "ah" is
# an "oh, I see" in most ("ah bon"), "em" is Portuguese for "in", "heu"
# Catalan for "you have", "öm" Swedish for "sore". Only what is no word
# in that language belongs here.
_SOUNDS: dict[str, str] = {
    "de": r"ä+m*|ö+m+|a+h+",
    "en": r"ä+m*|ö+m+|a+h+|u+m{3,}|u{2,}m+|e+m{3,}|e+r{3,}m*",
    "es": r"e+m{2,}|e{2,}m+",
    "fr": r"h+e+u+|e+u+m+|h+u+m+",
    "it": r"e+m{2,}|e{2,}m+",
    "nl": r"e+u+m+",
    "pl": r"y{2,}|y+m+|y+h+m+",
    "pt": r"a+h+n+|ã+h*|u+h+n+|h+u+m+",
    "tr": r"ı+h+m*|h+ı+m+",
}
_SOUND_RE = re.compile(f"^(?:{_SOUND})$")
_SOUNDS_RE = {lang: re.compile(f"^(?:{_SOUND}|{more})$")
              for lang, more in _SOUNDS.items()}
# Reduplicated forms that mean 'no' — not fillers.
_NEGATIONS = {"uh-uh", "mm-mm", "m-m", "hm-hm"}
_MARKS = ".,!?;:\"'()[]…–—-¿¡«»“”„‘’।؟。，、！？「」"

# Real words Whisper writes for an "ähm" / "um" (German "am", "ham";
# English "am"), per language. They count as a filler only where the
# word itself can't be (filler-um-heard-am, _am_is_filler): set off by a
# break on both sides — German "am" always runs on into its noun ("am
# Ende"), English "am" follows its "I" — and heard like a hesitation.
_HEARD_AS_WORD: dict[str, frozenset[str]] = {
    "de": frozenset({"am", "ham", "hamm"}),
    "en": frozenset({"am"}),
}
# Seconds of silence (Whisper's times) that set a word off, before / after.
_SET_OFF_BEFORE_S = 0.15
_SET_OFF_AFTER_S = 0.3
# Heard like a hesitation: drawn out at least this long, or (when the
# transcript has real word probabilities) below this one.
_HESITATION_MIN_S = 0.25
_HESITATION_MAX_PROB = 0.6


def _bare(raw: str) -> str:
    """A transcript word without the marks around it."""
    return (raw or "").strip().strip(_MARKS)


def _is_vocalisation(raw: str, language: str | None = None,
                     before: str = "") -> bool:
    """True for a pure filler sound of `language` (None: of any), incl.
    hyphenated 'äh-äh' / 'm-hm'. `before`: the transcript word before it
    ('5 mm' are millimetres)."""
    text = _bare(raw)
    if _is_initials(text):
        return False
    text = text.lower()
    if text in _NEGATIONS:
        return False
    if text in ("mm", "мм") and _bare(before)[-1:].isdigit():
        return False
    parts = [p for p in text.split("-") if p]
    sound = _SOUNDS_RE.get(language or "", _SOUND_RE)
    # A lone 'm' only counts as part of 'm-hm' style tokens.
    return bool(parts) and (all(
        sound.match(p) or (len(parts) > 1 and re.fullmatch(r"m+", p))
        for p in parts
    ) or sound.match("".join(parts)) is not None)       # "э-э-э"


def _is_initials(text: str) -> bool:
    """'ER', 'UM', 'HM': two capitals are a name or a unit, no sound."""
    return len(text) == 2 and text.isupper()


@dataclass
class FillerWord:
    """A detected filler word with timing and confidence information."""
    start: float
    end: float
    word: str
    confidence: float


class FillerDetector:
    """Detects filler words in Whisper transcription results.

    Supports multiple languages and sensitivity levels. Handles both
    single-word fillers ("um") and multi-word fillers ("you know").
    """

    # Hesitations that read like a word (and are one elsewhere: "um" is
    # Portuguese for "a", German for "at", "er" Dutch for "there"): a
    # filler wherever they stand, in their own language only.
    FILLER_WORDS: dict[str, frozenset[str]] = {
        "en": frozenset({"um", "er", "erm"}),
    }
    # Hesitations that are also said for something else ("¿eh?", "das ist
    # eh klar"): a filler where they are set off (_is_set_off_sound).
    SET_OFF_SOUNDS: dict[str, frozenset[str]] = {
        "de": frozenset({"eh"}),
        "en": frozenset({"umm", "emm"}),    # ("Umm" is a name, too)
        "es": frozenset({"eh", "em", "um"}),
        "fr": frozenset({"um"}),
        "it": frozenset({"eh", "em", "um"}),
        "nl": frozenset({"eh", "um"}),
        "pl": frozenset({"ee", "um"}),
        "pt": frozenset({"eh"}),
        "ru": frozenset({"э", "эм"}),
        "tr": frozenset({"ee"}),
    }
    # Real words said to fill: only where the sentence does without them,
    # set off by marks on both sides ("it was, like, great"), never in "I
    # like it", "what kind of", "do you know".
    MARKERS: dict[str, frozenset[str]] = {
        "en": frozenset({
            "like", "oh", "you know", "i mean", "kind of", "sort of",
            "so yeah", "um yeah", "so um", "like um", "well um", "um well",
        }),
        "de": frozenset({
            "ähm ja", "ähm also", "so ähm", "also ähm", "ja ähm",
            "ähm quasi", "ähm halt",
        }),
    }
    # … and these only inside a sentence: they say something at its start
    # ("Actually, it was him").
    INNER_MARKERS: dict[str, frozenset[str]] = {
        "en": frozenset({"basically", "literally", "actually", "you see"}),
    }
    # … and these need no mark after "uh": "Uh, I mean the second one".
    AFTER_A_SOUND = frozenset({"i mean", "you know"})

    SENSITIVITY_THRESHOLDS: dict[str, float] = {
        "low": 0.5,
        "medium": 0.3,
        "high": 0.1,
    }

    def __init__(self, language: str = "auto", sensitivity: str = "medium") -> None:
        self.language = language
        if sensitivity not in self.SENSITIVITY_THRESHOLDS:
            raise ValueError(
                f"Invalid sensitivity '{sensitivity}'. "
                f"Must be one of: {', '.join(self.SENSITIVITY_THRESHOLDS)}"
            )
        self.sensitivity = sensitivity
        self.confidence_threshold = self.SENSITIVITY_THRESHOLDS[sensitivity]

    def _resolve_language(self, transcription_result: dict) -> str:
        """Resolve the language to use for filler detection ("": nobody
        knows it, so only sounds that are a word in no language)."""
        if self.language != "auto":
            return self.language
        return transcription_result.get("language") or ""

    def detect_fillers(self, transcription_result: dict) -> list[FillerWord]:
        """Scan all words in all segments and return detected filler words.

        Args:
            transcription_result: Whisper transcription dict with "segments"
                and optionally "language". Each segment has a "words" list
                with entries like {"word": " um", "start": 1.23, "end": 1.45,
                "probability": 0.9}.

        Returns:
            List of FillerWord instances for each detected filler, sorted by
            start time. Only includes fillers whose probability meets the
            confidence threshold.
        """
        if not transcription_result:
            return []

        language = self._resolve_language(transcription_result)
        segments = transcription_result.get("segments", [])
        if not segments:
            return []

        none: frozenset[str] = frozenset()
        always = self.FILLER_WORDS.get(language, none)
        set_off_sounds = self.SET_OFF_SOUNDS.get(language, none)
        inner = self.INNER_MARKERS.get(language, none)
        markers = self.MARKERS.get(language, none) | inner
        max_tokens = max((len(m.split()) for m in markers), default=0)
        heard_as_word = _HEARD_AS_WORD.get(language, none)
        detected: list[FillerWord] = []
        # Groq gives no per-word probability (its words read 1.0): only
        # a transcript with real ones can tell a low-confidence word.
        has_probs = any(
            w.get("probability") is not None and float(w["probability"]) < 0.999
            for seg in segments for w in (seg.get("words") or []))

        for segment in segments:
            words = segment.get("words", [])
            if not words:
                continue

            raws = [(w.get("word") or "").strip() for w in words]
            cleaned = []
            for w in words:
                cleaned.append({
                    "text": _bare(w.get("word", "")).lower(),
                    "start": w.get("start", 0.0),
                    "end": w.get("end", 0.0),
                    "probability": w.get("probability", 0.0),
                })

            # Track which word indices have already been consumed by a
            # multi-word filler so we don't double-detect them.
            consumed: set[int] = set()

            # Check markers first (longest match wins)
            for n in range(max_tokens, 0, -1):
                for i in range(len(cleaned) - n + 1):
                    if any(j in consumed for j in range(i, i + n)):
                        continue
                    phrase = " ".join(cleaned[j]["text"] for j in range(i, i + n))
                    if (i >= n and i - 1 not in consumed and phrase == " ".join(
                            w["text"] for w in cleaned[i - n:i])):
                        continue    # "If you know, you know."
                    if phrase in markers and (self._set_off(
                            raws, i, i + n, inside=phrase in inner)
                            or i and phrase in self.AFTER_A_SOUND
                            and (cleaned[i - 1]["text"] in always
                                 or _is_vocalisation(raws[i - 1], language))):
                        # Average probability across constituent words
                        avg_prob = sum(
                            cleaned[j]["probability"] for j in range(i, i + n)
                        ) / n
                        if avg_prob >= self.confidence_threshold:
                            detected.append(FillerWord(
                                start=cleaned[i]["start"],
                                end=cleaned[i + n - 1]["end"],
                                word=phrase,
                                confidence=avg_prob,
                            ))
                            for j in range(i, i + n):
                                consumed.add(j)

            # Check single-word fillers: whatever Whisper's confidence —
            # if it transcribed a filler sound at all, it's a filler, and
            # the "small" model gives low confidence for these tokens
            # which was hiding them entirely.
            for i, w in enumerate(cleaned):
                if i in consumed or _is_initials(_bare(raws[i])):
                    continue
                if w["text"] in heard_as_word:
                    # never by the word list alone: a real "am" ("um"
                    # in German) unless it can't be one
                    if not self._am_is_filler(words, i, has_probs, language):
                        continue
                    detected.append(FillerWord(start=w["start"], end=w["end"],
                                               word=w["text"],
                                               confidence=w["probability"]))
                    continue
                if (w["text"] in always
                        or (w["text"] in set_off_sounds
                            and self._is_set_off_sound(words, i, language))
                        or _is_vocalisation(raws[i], language,
                                            raws[i - 1] if i else "")):
                    detected.append(FillerWord(
                        start=w["start"],
                        end=w["end"],
                        word=w["text"],
                        confidence=w["probability"],
                    ))

        detected.sort(key=lambda f: f.start)
        return detected

    @staticmethod
    def _set_off(raws: list[str], i: int, j: int, inside: bool) -> bool:
        """Do marks set raws[i:j] off from the sentence, before (its start
        counts, except with `inside`) and after? Only marks: people pause
        beside a word they mean, too."""
        before = raws[i - 1].rstrip("\"'”“»)") if i else ""
        sentence_start = not before or before[-1] in ".!?" and before[-2:] != ".."
        if sentence_start and inside:
            return False
        return ((sentence_start or before[-1] in ",;:…–—-.")
                and raws[j - 1].rstrip("\"'”“»)")[-1:] in tuple(",.;:…–—-?"))

    @classmethod
    def _is_set_off_sound(cls, words: list[dict], i: int, language: str) -> bool:
        """Is words[i], one of SET_OFF_SOUNDS, a hesitation?"""
        if language == "de":
            return cls._eh_is_hesitation(words, i)
        raw = [(w.get("word") or "").strip() for w in words]
        if raw[i][-1:] in ("?", "!") or raw[i][:1] in ("¿", "¡"):
            return False        # "¿eh?" asks, "¡eh!" calls
        if raw[i][-1:] == "." and raw[i][-2:] != "..":
            return False        # "до н. э."
        s, e = float(words[i].get("start") or 0), float(words[i].get("end") or 0)
        before = i == 0 or raw[i - 1][-1:] in tuple(",.!?;:…–—-") or (
            s - float(words[i - 1].get("end") or s) >= _SET_OFF_BEFORE_S)
        after = i + 1 == len(words) or raw[i][-1:] in tuple(",.;:…–—-") or (
            float(words[i + 1].get("start") or e) - e >= _SET_OFF_AFTER_S)
        return before and after

    @staticmethod
    def _am_is_filler(words: list[dict], i: int, has_probs: bool,
                      language: str) -> bool:
        """Is words[i] — "am" / "ham" (_HEARD_AS_WORD) — an "ähm"? Only
        when nothing else fits, and conservatively:
          - set off on both sides: a break before it (the start,
            punctuation on the word before, a pause of _SET_OFF_BEFORE_S)
            and after it (its own punctuation — "am," "Am…" — a hesitation
            mark, a pause of _SET_OFF_AFTER_S, the end); German "am" runs
            on into its noun, so it never has one after it;
          - not English "I am" ("Yes, I am.", "who I am,"), not after a
            number ("9 am"), not before another filler ("Am, ähm,
            Montag": a real "am" the speaker hesitated after — or two
            fillers; left alone);
          - heard like a hesitation: low confidence when the transcript
            has real word probabilities (_HESITATION_MAX_PROB), else
            drawn out (_HESITATION_MIN_S) or a real pause beside it."""
        def raw(k: int) -> str:
            return (words[k].get("word") or "").strip()

        def bare(k: int) -> str:
            return raw(k).lower().strip(".,!?;:\"'()[]…–—-")

        punct = ",.!?;:…"
        t = raw(i)
        s = float(words[i].get("start") or 0.0)
        e = float(words[i].get("end") or s)
        prev_end = float(words[i - 1].get("end") or s) if i > 0 else None
        next_start = (float(words[i + 1].get("start") or e)
                      if i + 1 < len(words) else None)
        gap_b = s - prev_end if prev_end is not None else None
        gap_a = next_start - e if next_start is not None else None
        before = (i == 0 or raw(i - 1)[-1:] in punct or not bare(i - 1)
                  or t[:1] in ",…" or (gap_b is not None and gap_b >= _SET_OFF_BEFORE_S))
        after = (i + 1 >= len(words) or t[-1:] in punct or not bare(i + 1)
                 or (gap_a is not None and gap_a >= _SET_OFF_AFTER_S))
        if not (before and after):
            return False
        if i > 0 and (bare(i - 1) in ("i", "i'm") or bare(i - 1).isdigit()):
            return False
        if i + 1 < len(words) and _is_vocalisation(raw(i + 1), language):
            return False
        if has_probs:
            p = words[i].get("probability")
            return p is not None and float(p) < _HESITATION_MAX_PROB
        return (e - s >= _HESITATION_MIN_S
                or (gap_b is not None and gap_b >= _SET_OFF_BEFORE_S)
                or (gap_a is not None and gap_a >= _SET_OFF_AFTER_S))

    @staticmethod
    def _eh_is_hesitation(words: list[dict], i: int) -> bool:
        """Plain 'eh' is a German word ('anyway'). Count it as a filler
        only when punctuation or a >= 0.15 s pause sets it apart."""
        raw = (words[i].get("word") or "").strip()
        if raw[-1:] in ",.!?;:…" or raw[:1] in ",…":
            return True
        prev_raw = (words[i - 1].get("word") or "").strip() if i > 0 else ""
        if prev_raw[-1:] in ",.!?;:…":
            return True
        s = float(words[i].get("start") or 0)
        e = float(words[i].get("end") or 0)
        if i > 0 and s - float(words[i - 1].get("end") or s) >= 0.15:
            return True
        if i + 1 < len(words) and float(words[i + 1].get("start") or e) - e >= 0.15:
            return True
        return i == 0 or i == len(words) - 1

    def get_filler_segments(
        self, transcription_result: dict
    ) -> list[tuple[float, float]]:
        """Return merged (start, end) time ranges of detected fillers.

        Adjacent or overlapping filler segments with a gap smaller than 0.1s
        are merged into a single segment.

        Args:
            transcription_result: Whisper transcription dict.

        Returns:
            Sorted list of (start, end) tuples.
        """
        fillers = self.detect_fillers(transcription_result)
        if not fillers:
            return []

        # Build raw segments sorted by start time (already sorted)
        raw: list[tuple[float, float]] = [(f.start, f.end) for f in fillers]

        # Merge overlapping / adjacent segments (gap < 0.1s)
        merged: list[tuple[float, float]] = [raw[0]]
        for start, end in raw[1:]:
            prev_start, prev_end = merged[-1]
            if start <= prev_end + 0.1:
                # Merge: extend the previous segment
                merged[-1] = (prev_start, max(prev_end, end))
            else:
                merged.append((start, end))

        return merged

    def filter_segments(
        self,
        speech_segments: list[tuple[float, float]],
        filler_segments: list[tuple[float, float]],
        min_gap: float = 0.05,
    ) -> list[tuple[float, float]]:
        """Remove filler time ranges from speech segments.

        Handles all edge cases:
        - Filler at the start of a segment
        - Filler at the end of a segment
        - Filler in the middle of a segment (splits it)
        - Filler spanning the entirety of a segment
        - Filler spanning multiple segments

        Args:
            speech_segments: List of (start, end) speech time ranges.
            filler_segments: List of (start, end) filler time ranges to remove.
            min_gap: Minimum duration for a resulting segment to be kept.
                Segments shorter than this are discarded.

        Returns:
            New list of (start, end) speech segments with fillers removed.
        """
        if not speech_segments:
            return []
        if not filler_segments:
            return list(speech_segments)

        result: list[tuple[float, float]] = []

        for seg_start, seg_end in speech_segments:
            # Collect all fillers that overlap with this speech segment
            overlapping = [
                (fs, fe)
                for fs, fe in filler_segments
                if fs < seg_end and fe > seg_start
            ]

            if not overlapping:
                result.append((seg_start, seg_end))
                continue

            # Sort overlapping fillers by start time
            overlapping.sort()

            # Walk through the segment, carving out filler regions
            cursor = seg_start
            for filler_start, filler_end in overlapping:
                # Clamp filler to segment boundaries
                f_start = max(filler_start, seg_start)
                f_end = min(filler_end, seg_end)

                if cursor < f_start:
                    # There's a speech portion before this filler
                    gap = f_start - cursor
                    if gap >= min_gap:
                        result.append((cursor, f_start))

                # Advance cursor past the filler
                cursor = max(cursor, f_end)

            # Remaining speech after the last filler
            if cursor < seg_end:
                gap = seg_end - cursor
                if gap >= min_gap:
                    result.append((cursor, seg_end))

        return result


def get_supported_languages() -> list[str]:
    """Return list of language codes with filler word support."""
    return sorted({*_SOUNDS, *FillerDetector.SET_OFF_SOUNDS})


def detect_fillers_audio(sample_rate: int, audio_data, speech_segments: list[tuple[float, float]],
                         min_duration: float = 0.2, max_duration: float = 1.5) -> list[tuple[float, float]]:
    """Detect filler sounds directly from audio signal.

    Filler sounds (ähm, uh, um) have characteristic properties:
    - Low energy compared to normal speech
    - Low spectral variation (monotone)
    - Duration typically 0.2-1.5s
    - Occur within speech segments (not silence)

    Args:
        sample_rate: Audio sample rate.
        audio_data: Numpy audio array (mono, float).
        speech_segments: List of (start, end) speech time ranges.
        min_duration: Minimum filler duration in seconds.
        max_duration: Maximum filler duration in seconds.

    Returns:
        List of (start, end) tuples for detected filler sounds.
    """
    import numpy as np

    fillers = []
    window_ms = 50  # 50ms analysis window
    window_size = int(sample_rate * window_ms / 1000)
    hop_size = window_size // 2

    for seg_start, seg_end in speech_segments:
        i_start = int(seg_start * sample_rate)
        i_end = int(seg_end * sample_rate)
        seg_audio = audio_data[i_start:i_end]

        if len(seg_audio) < window_size * 2:
            continue

        # Compute RMS energy for each window
        rms_values = []
        for i in range(0, len(seg_audio) - window_size, hop_size):
            w = seg_audio[i:i + window_size]
            rms_values.append(np.sqrt(np.mean(w ** 2)))

        if not rms_values:
            continue

        rms_arr = np.array(rms_values)
        median_rms = np.median(rms_arr)

        if median_rms < 1e-6:
            continue

        # Compute spectral flatness for each window (monotone = high flatness)
        flatness_values = []
        for i in range(0, len(seg_audio) - window_size, hop_size):
            w = seg_audio[i:i + window_size]
            spectrum = np.abs(np.fft.rfft(w * np.hanning(len(w))))
            spectrum = spectrum[1:]  # skip DC
            spectrum = np.maximum(spectrum, 1e-10)
            geo_mean = np.exp(np.mean(np.log(spectrum)))
            arith_mean = np.mean(spectrum)
            flatness_values.append(geo_mean / arith_mean if arith_mean > 0 else 0)

        flatness_arr = np.array(flatness_values)

        # Detect filler candidates: low-ish energy + high spectral flatness (monotone)
        # Filler = energy between 15-60% of median AND flatness > 0.3
        filler_mask = (
            (rms_arr > median_rms * 0.15) &
            (rms_arr < median_rms * 0.6) &
            (flatness_arr > 0.25)
        )

        # Find contiguous runs
        in_filler = False
        filler_start_idx = 0
        for j in range(len(filler_mask)):
            if filler_mask[j] and not in_filler:
                filler_start_idx = j
                in_filler = True
            elif not filler_mask[j] and in_filler:
                in_filler = False
                t_start = seg_start + filler_start_idx * hop_size / sample_rate
                t_end = seg_start + j * hop_size / sample_rate
                dur = t_end - t_start
                if min_duration <= dur <= max_duration:
                    fillers.append((t_start, t_end))

        # Handle filler at end of segment
        if in_filler:
            t_start = seg_start + filler_start_idx * hop_size / sample_rate
            t_end = seg_end
            dur = t_end - t_start
            if min_duration <= dur <= max_duration:
                fillers.append((t_start, t_end))

    # Merge close fillers
    if not fillers:
        return []
    fillers.sort()
    merged = [fillers[0]]
    for s, e in fillers[1:]:
        if s <= merged[-1][1] + 0.1:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))

    return merged
