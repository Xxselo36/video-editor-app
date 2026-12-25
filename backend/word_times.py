"""Word times that fit the sound.

faster-whisper knows the times of its words from the model's attention, and
they are off in ways that are always the same (measured on synthetic voices
whose sounds are known to a hundredth of a second, .github/scripts/
ears_compare.py):

  - every word is about 0.12 s early;
  - the first word after a pause begins another 0.2 s early, the last one
    before a pause ends 0.2 s early;
  - it hears the recording with the pauses taken out. A word that begins
    after such a pause is now and then put at the end of the sound before
    it: seconds away from the sentence it opens.

settle() moves the words onto the sound: the stretches between pauses are
found by their level, every word goes to the stretch it was said in, and
where a stretch begins and ends, its first and last word do. Inside a
stretch words touch, as people speak them. A longer sound that no word
covers stays uncovered: an "äh" that was not written down.

Where voice and background can't be told apart by level (loud music),
the words are only moved by the 0.12 s.

unheard() finds what the model left out: it writes down each window of 30
seconds once, and sometimes skips a sentence of it.

Used on the GPU machine right after listening (backend/modal_ears.py), so:
the standard library and numpy only. An hour takes about a second.
"""
from __future__ import annotations

from bisect import bisect_right
from typing import NamedTuple

import numpy as np

RATE = 16_000
HOP_S = 0.01
_HOP = int(RATE * HOP_S)

LATE_S = 0.12       # all words are this early

# The sound. Shorter silences belong to speech: a "t" closes the mouth for
# up to 0.1 s.
PAUSE_S = 0.15
SOUND_S = 0.08      # a shorter one is a click, no word
CLEAR_DB = 15.0     # voice over background; below it no pause can be seen
QUIET_DB = 25.0     # below it a sound may be the background's (a beat)
GRID = 50           # frames
# A weak beginning (a breath, an "s") counts for this long before the voice
# is there, a weak ending (room, breath) for this long after it.
VOICE_DB = 14.0     # below the loudest
LEAD_S = 0.15
TAIL_S = 0.2

# How far the first word of a stretch may reach back to its beginning, and
# how far a word may reach on to the end of it or to the next word.
BACK_S = 0.35
ON_S = 0.45
# A long first word may reach back further: nobody says
# "Naturwissenschaftler" in half a second, and what stays uncovered before it
# would be cut as an "äh", the first half of the word with it.
LETTER_S = 0.06
# Closer than this, one word passes into the next one.
TOUCH_S = 0.05
# A word with less than this share before the end of a sound was not said
# in it (the last words of 580 sentences: 0.62 and more; first words of
# the next sentence: 0.5 and less).
SHARE = 0.55
# Sounds this close together are one phrase.
PHRASE_S = 0.6
SHORT_WORD_S = 0.02

# unheard: this much sound without a word is worth a second look.
UNHEARD_S = 0.4


class Sound(NamedTuple):
    runs: list[tuple[float, float]]     # from pause to pause
    voice: np.ndarray                   # times of the frames as loud as a voice
    ends: np.ndarray                    # ends of all frames that are no pause
    over: np.ndarray                    # voice over background, per GRID frames


def levels(audio: np.ndarray) -> np.ndarray:
    """dB per 10 ms, without what lies below a voice (hum, rumble): less
    the mean of the 5 ms around each sample."""
    n = len(audio) // _HOP
    out = np.empty(n)
    half = 40
    step = 6000 * _HOP      # a minute at a time: no copy of the whole sound
    for a in range(0, n * _HOP, step):
        b = min(a + step, n * _HOP)
        x = np.asarray(audio[max(0, a - half - 1):b + half], np.float64)
        x = np.pad(x, (max(0, half + 1 - a), max(0, b + half - len(audio))))
        total = np.cumsum(x)
        mean = ((total[2 * half + 1:] - total[:-2 * half - 1])
                / (2 * half + 1))
        y = x[half + 1:-half] - mean
        out[a // _HOP:b // _HOP] = (y * y).reshape(-1, _HOP).mean(axis=1)
    return 10 * np.log10(out + 1e-10)


def find_sound(db: np.ndarray) -> Sound:
    """Where there is sound, by the levels of the 8 seconds around: people
    move away from the microphone, and backgrounds change."""
    n = len(db)
    grid, reach = GRID, 400
    pad = np.pad(db, reach, mode="reflect" if n > reach else "edge")
    near = np.lib.stride_tricks.sliding_window_view(
        pad, 2 * reach + 1)[::grid]
    low, high = np.percentile(near, [5, 95], axis=1)
    # (8 seconds without a word have no voice of their own to go by)
    high = np.maximum(high, np.percentile(db, 95) - 20)
    low = np.maximum(low, high - 60)
    least = np.maximum(low + 6, np.clip(low + 0.35 * (high - low),
                                        high - 30, high - 18))
    least[high - low < CLEAR_DB] = -np.inf

    def frames(per_grid: np.ndarray) -> np.ndarray:
        return np.repeat(per_grid, grid)[:n]
    on = db > frames(least)
    voice = db > frames(np.maximum(least, high - VOICE_DB))
    step = np.diff(np.concatenate(([0], on.astype(np.int8), [0])))
    runs: list[list[float]] = []
    for a, b in zip(np.flatnonzero(step == 1) * HOP_S,
                    np.flatnonzero(step == -1) * HOP_S):
        # (a click before a word is not the beginning of it)
        click = runs and runs[-1][1] - runs[-1][0] < 0.055
        if runs and a - runs[-1][1] < (0.05 if click else PAUSE_S):
            runs[-1][1] = b
        else:
            runs.append([a, b])
    return Sound([(float(a), float(b)) for a, b in runs
                  if b - a >= SOUND_S - 1e-9],
                 np.flatnonzero(voice) * HOP_S,
                 (np.flatnonzero(on) + 1) * HOP_S, high - low)


def settle(words: list[dict], audio: np.ndarray) -> list[dict]:
    """The same words in the same order, with times that fit the sound.

    words: {"word", "start", "end", "probability"} as faster-whisper gives
    them; audio: float32, 16 kHz, mono. None of the words overlap."""
    out = [{**w, "start": float(w["start"]) + LATE_S,
            "end": float(w["end"]) + LATE_S} for w in words]
    if out and len(audio) >= RATE // 2:
        sound = find_sound(levels(audio))
        if sound.runs:
            _fit(out, sound, _places(out, sound))
    _in_order(out)
    for w in out:
        w["start"], w["end"] = round(w["start"], 3), round(w["end"], 3)
    return out


def _text(w: dict) -> str:
    return str(w["word"]).strip()


def _places(words: list[dict], sound: Sound) -> list[tuple[int, int] | None]:
    """The run each word is in: (first, last), for one may go on after a
    short pause. None: in a pause, and it stays there."""
    runs = sound.runs
    starts = [a for a, _b in runs]

    def opens(i: int) -> bool:
        """A sentence begins with this word, and then comes a long pause:
        it was said after the pause."""
        return (i + 1 < len(words) and _text(words[i])[-1:].isalnum()
                and (i == 0 or not _text(words[i - 1])[-1:].isalnum())
                and words[i + 1]["start"] - words[i]["end"] >= 1.0)

    # The run it shares most time with, and whether it was said in it.
    home: list[int] = []
    sure: list[bool] = []
    for i, w in enumerate(words):
        s, e = w["start"], w["end"]
        first = max(0, bisect_right(starts, s) - 1)
        shared = [(min(e, runs[k][1]) - max(s, runs[k][0]), -k)
                  for k in range(first, max(first + 1, bisect_right(starts, e)))]
        most, k = max(shared)
        home.append(-k)
        before_end = (runs[-k][1] - (s - LATE_S)) / max(e - s, 1e-9)
        loud = sound.over[min(len(sound.over) - 1, int(s / HOP_S / GRID))]
        sure.append(most > 0 and before_end >= (
            SHARE if not opens(i) else 0.9 if loud >= QUIET_DB else np.inf))

    # From the last word to the first: one that was not said in the run
    # before a pause opens the phrase after it.
    at: list[int | None] = list(home)
    for i in range(len(words) - 1, -1, -1):
        if sure[i]:
            continue
        w, k = words[i], home[i]
        a, b = runs[k]
        after = at[i + 1] if i + 1 < len(words) else None
        moves = (after is not None and after > k
                 and _text(w)[-1:] not in tuple(".!?…。！？")
                 # the pause is not in the next word's time
                 and (words[i + 1]["start"] - w["end"] >= 0.25
                      or w["end"] >= starts[after])
                 # that run has words without it (or is no word at all)
                 and ((i > 0 and home[i - 1] == k) or b - a < 0.12
                      or opens(i)))
        if moves:
            at[i] = after
            c, d = runs[after - 1]      # "Uh," and a short pause after it
            if (after - 1 > k and not opens(i) and d - c >= PAUSE_S
                    and starts[after] - d <= PHRASE_S):
                at[i] = after - 1
        elif not (a < w["end"] and w["start"] < b):
            at[i] = None
    top = 0
    for i, k in enumerate(at):
        if k is not None:
            at[i] = top = max(top, k)
    out = [None if k is None else (k, k) for k in at]

    # A run without a word between two words is the end of the one before
    # it, or the beginning of the one after it, or that word itself.
    for i in range(1, len(words)):
        if out[i - 1] is None:
            continue
        p, w = words[i - 1], words[i]
        placed = out[i] is not None
        k = out[i][0] if placed else bisect_right(starts, w["start"])
        for m in range(out[i - 1][1] + 1, k):
            a, b = runs[m]
            if min(p["end"], b) - max(p["start"], a) >= (b - a) / 2:
                out[i - 1] = (out[i - 1][0], m)
            elif placed and starts[k] - runs[out[i - 1][1]][1] <= PHRASE_S:
                more = i + 1 < len(words) and at[i + 1] == k
                if more and min(w["end"], b) > max(w["start"] - LATE_S, a):
                    out[i], at[i] = (m, m), m
                    break
                if min(w["end"], b) - max(w["start"], a) >= (b - a) / 2:
                    out[i] = (m, k)
                    break
        # One word, a stop, the rest of the word, and the next one at once.
        if (placed and out[i][0] > out[i - 1][1]
                and min(p["end"], w["start"]) - starts[out[i][0]] >= PAUSE_S):
            out[i - 1] = (out[i - 1][0], out[i][0])
    return out


def _fit(words: list[dict], sound: Sound,
         places: list[tuple[int, int] | None]) -> None:
    """Every word inside its run, the first and the last one to its edges."""
    # Where one word passes into the next one, as the model has it.
    touch = [w["start"] if i and w["start"] - words[i - 1]["end"] < TOUCH_S
             else None for i, w in enumerate(words)]

    def clear(a: float, b: float) -> bool:
        return min(sound.over[min(len(sound.over) - 1, int(t / HOP_S / GRID))]
                   for t in (a, b)) >= QUIET_DB

    for i, w in enumerate(words):
        if places[i] is None:
            continue
        a, b = sound.runs[places[i][0]][0], sound.runs[places[i][1]][1]
        first = i == 0 or places[i - 1] is None or places[i - 1][1] != places[i][0]
        last = (i == len(words) - 1 or places[i + 1] is None
                or places[i + 1][0] != places[i][1])
        lo = np.searchsorted(sound.voice, a)
        hi = np.searchsorted(sound.voice, b) - 1
        if lo <= hi:
            if first and sound.voice[lo] < w["end"]:
                a = max(a, float(sound.voice[lo]) - LEAD_S)
            if last and sound.voice[hi] > w["start"]:
                b = min(b, float(sound.voice[hi]) + TAIL_S)
        if w["end"] > b:        # what fades into the background is its, too
            k = places[i][1] + 1
            to = min(w["end"], sound.runs[k][0] if k < len(sound.runs) else np.inf)
            k = np.searchsorted(sound.ends, to, "right") - 1
            b = max(b, float(sound.ends[k])) if k >= 0 else b
        s, e = max(w["start"], a), min(w["end"], b)
        if first and w["start"] - a < max(BACK_S, LETTER_S * len(_text(w))
                                          - (w["end"] - w["start"])):
            s = a
        if last and b - w["end"] < ON_S:
            e = b
        if e <= s:              # all of it outside: at the nearer edge
            long = min(b - a, max(0.06, w["end"] - w["start"]))
            if w["start"] < a:
                s, e = a, a + long
                if not last:    # (the next word's time is known better)
                    e = max(a + 0.06, min(e, words[i + 1]["start"]))
            elif w["end"] > b:
                s, e = b - long, b
        w["start"], w["end"] = s, e
    for i in range(1, len(words)):
        p, w = words[i - 1], words[i]
        if not (places[i] and places[i - 1]
                and 0 < w["start"] - p["end"] < ON_S):
            continue
        if places[i - 1][1] == places[i][0]:
            p["end"] = w["start"]
        elif touch[i] is not None and not clear(p["end"], w["start"]):
            # A pause that only the level shows, where noise or music is
            # nearly as loud as the voice: a quiet syllable, more likely.
            p["end"] = w["start"] = min(max(touch[i], p["end"]), w["start"])


def _in_order(words: list[dict]) -> None:
    """No two words at the same time, none without a length."""
    for i, w in enumerate(words):
        w["start"] = max(0.0, w["start"])
        if i and w["start"] < words[i - 1]["end"]:
            p = words[i - 1]
            middle = (max(p["start"], w["start"]) + min(p["end"], w["end"])) / 2
            p["end"] = max(p["start"] + SHORT_WORD_S, min(p["end"], middle))
            w["start"] = p["end"]
        w["end"] = max(w["end"], w["start"] + SHORT_WORD_S)


def unheard(words: list[dict], audio: np.ndarray) -> list[tuple[float, float]]:
    """(from, to) of every stretch with sound but without a word, for a
    second look at it. It may be music or a machine: the voice detection
    has the last word. words: as settle() takes them, not settled."""
    if len(audio) < RATE // 2:
        return []
    ends = find_sound(levels(audio)).ends
    out: list[tuple[float, float]] = []
    t = 0.0
    last = {"start": len(audio) / RATE, "end": len(audio) / RATE}
    for w in [*sorted(words, key=lambda w: w["start"]), last]:
        a, b = t, float(w["start"])
        t = max(t, float(w["end"]) + ON_S)
        inside = ends[np.searchsorted(ends, a, "right"):np.searchsorted(ends, b)]
        if len(inside) * HOP_S >= UNHEARD_S:
            out.append((round(max(a, float(inside[0]) - PAUSE_S), 3),
                        round(min(b, float(inside[-1]) + PAUSE_S), 3)))
    return out
