"""Detect Whisper hallucination loops.

Whisper's decoder occasionally falls into a repetition loop, producing
the same token 10-50+ times in a row within a few seconds. Triggered by:
- Ambiguous audio (silence with mic noise, mumble, room tone)
- Prompt bias (a LIST of filler tokens in the initial prompt encouraged
  the loop under uncertainty — the prompt now carries fillers only
  inside one short example sentence per language, see src/audio.py)
- Long stretches without clear speech

These runs aren't real speech; they're the language model dominating
the acoustic signal. Cut them as ranges so downstream sees clean audio.
"""
from __future__ import annotations

from src.stutter_detection import AND, norm_word as _norm


def find_hallucination_cuts(
    transcription: dict,
    min_repeats: int = 5,
    max_span_seconds: float = 3.0,
) -> list[tuple[float, float, str, int]]:
    """Find runs of identical consecutive words that likely represent
    a Whisper decoding loop.

    Args:
        transcription: Whisper output with segments.words[].
        min_repeats: minimum consecutive count to flag as a loop.
            Real speech rarely repeats a single word 5+ times in a row.
        max_span_seconds: only flag if the entire run fits within this
            duration. Legit repetition ('ja ja ja ja ja') tends to be
            spread over longer time; hallucination loops are packed.

    Returns: list of (start, end, word, count) tuples — audio ranges
    to cut plus debug info.
    """
    words: list[dict] = []
    for seg in transcription.get("segments") or []:
        for w in seg.get("words") or []:
            if w.get("start") is None or w.get("end") is None:
                continue
            words.append({
                "start": float(w["start"]),
                "end": float(w["end"]),
                "text": (w.get("word", "") or "").strip(),
                "norm": _norm(w.get("word", "") or ""),
            })

    cuts: list[tuple[float, float, str, int]] = []
    consumed: set[int] = set()

    # Pass 1: single-word loops ('um um um um um…')
    i = 0
    while i < len(words):
        if i in consumed or not words[i]["norm"]:
            i += 1
            continue
        j = i
        while (j + 1 < len(words)
               and words[j + 1]["norm"] == words[i]["norm"]):
            j += 1
        run_length = j - i + 1
        if run_length >= min_repeats:
            span = words[j]["end"] - words[i]["start"]
            if span <= max_span_seconds:
                cuts.append((
                    round(words[i]["start"], 3),
                    round(words[j]["end"], 3),
                    words[i]["text"],
                    run_length,
                ))
                for k in range(i, j + 1):
                    consumed.add(k)
        i = j + 1

    # Pass 2: multi-word phrase loops ('Cleo keep. Cleo keep. Cleo
    # keep.'). Whisper hedges with 2-3× phrase repeats when uncertain,
    # a subtler hallucination pattern than the single-word case.
    # Threshold looser here: 3+ repeats of a 2-3 word phrase within
    # max_span_seconds is a clear loop.
    PHRASE_LEN_RANGE = (2, 3)
    joint = AND.get(transcription.get("language") or "")
    PHRASE_MIN_REPEATS = 3
    for phrase_len in PHRASE_LEN_RANGE:
        i = 0
        while i + phrase_len * PHRASE_MIN_REPEATS <= len(words):
            if any(k in consumed for k in range(i, i + phrase_len)):
                i += 1
                continue
            # Try to grow a run of identical phrase_len-word phrases
            phrase = tuple(words[i + k]["norm"] for k in range(phrase_len))
            if not all(phrase) or joint in phrase:
                # ("more and more and more and more" is said)
                i += 1
                continue
            reps = 1
            j = i + phrase_len
            while j + phrase_len <= len(words):
                next_phrase = tuple(words[j + k]["norm"]
                                    for k in range(phrase_len))
                if next_phrase != phrase:
                    break
                reps += 1
                j += phrase_len
            if reps >= PHRASE_MIN_REPEATS:
                span = words[j - 1]["end"] - words[i]["start"]
                if span <= max_span_seconds * reps / 2:
                    # KEEP the first legitimate occurrence, cut only
                    # the duplicated copies 2..N. Otherwise the user's
                    # actual command gets removed alongside the hedge.
                    first_end_idx = i + phrase_len - 1
                    dup_start_idx = i + phrase_len
                    cuts.append((
                        round(words[first_end_idx]["end"], 3),
                        round(words[j - 1]["end"], 3),
                        " ".join(words[i + k]["text"] for k in range(phrase_len)),
                        reps,
                    ))
                    # Consume only the duplicate tokens; the first
                    # phrase stays in the word list for scene/voice
                    # trigger detection to pick up.
                    for k in range(dup_start_idx, j):
                        consumed.add(k)
                    i = j
                    continue
            i += 1

    # Sort cuts by start time
    cuts.sort(key=lambda c: c[0])
    return cuts


def find_prompt_leak_cuts(
    transcription: dict,
    examples: list[str],
) -> list[tuple[float, float, str]]:
    """Find places where Whisper copied a prompt example sentence into the
    transcript (a known failure on near-silent or unclear audio).

    Only a (nearly) complete copy counts: all tokens of the example, or
    all but one, INCLUDING its final word ('Idee' / 'idea'). Partial
    matches are ordinary hesitant speech — 'Ähm, also, äh, ich hab da
    eine Frage' shares six tokens with the German example and must stay.

    Returns: list of (start, end, text) — audio ranges to cut.
    """
    ex_tokens = [
        [t for t in (_norm(w) for w in ex.split()) if t]
        for ex in examples
    ]
    ex_tokens = [t for t in ex_tokens if len(t) >= 4]
    if not ex_tokens:
        return []
    words = []
    for seg in transcription.get("segments") or []:
        for w in seg.get("words") or []:
            t = _norm(w.get("word", ""))
            if t:
                words.append((t, float(w.get("start") or 0), float(w.get("end") or 0)))
    out: list[tuple[float, float, str]] = []
    i = 0
    while i < len(words):
        best = 0
        for toks in ex_tokens:
            # Match must start at token 0 or 1 of the example and run to
            # its last token (so at most one leading token is missing).
            for k in (0, 1):
                n = 0
                while (
                    i + n < len(words) and k + n < len(toks)
                    and words[i + n][0] == toks[k + n]
                ):
                    n += 1
                if k + n == len(toks):
                    best = max(best, n)
        if best:
            run = words[i:i + best]
            out.append((run[0][1], run[-1][2], " ".join(t for t, _, _ in run)))
            i += best
        else:
            i += 1
    return out
