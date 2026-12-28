#!/usr/bin/env python3
"""Narration for a town video: a script becomes one voice track and the
word timings the video is cut to.

    src/videos/<Name>/script.json  ->  public/voice/<Name>/narration.wav  (48 kHz mono, peak -3 dB)
                                       src/videos/<Name>/narration.json   (type `Narration`, src/town/narration.ts)

script.json:

    {"voice": "af_heart", "speed": 0.95,
     "lines": [{"id": "l1", "text": "In this town, ...", "pause": 0.35}, ...]}

    `pause` is the silence after a line in seconds (default 0.3). A line may
    carry its own "voice" and "speed". Write what is to be spoken: numbers as
    words, no abbreviations. A word is whatever stands between spaces and has
    a letter or digit in it; that is also how `indexOfWord` counts.

What it does:

    1. Synthesises each line on its own with Kokoro (open model, Apache-2.0)
       and cuts the silence off both ends, so where a line starts and ends is
       measured, not estimated.
    2. Joins the lines with their pauses. Every line starts exactly on a
       frame boundary of the video (--fps), so a cut on a line start never
       slices into the voice. A pause can grow by up to one frame for that.
    3. Times every word three ways and uses the best there is for it:
       - measured in the sound: the first word of a line starts where the
         line starts, and a word whose start falls into a silence starts
         where that silence ends (exact to 5 ms);
       - Kokoro's own clock: the model decides how many steps of 25 ms each
         phoneme and each space gets, and this script makes it report them
         (a few bytes appended to the model in memory; the file is not
         touched). The sound runs ahead of that clock: a word is heard
         0.04 s before the space in front of it is due, a sound inside a
         word 0.065 s before it is due. Measured on the hiss of s and sh,
         which starts and stops sharply, for five voices and three speeds;
         with that taken off, a word start is right to about 0.02 s;
       - Whisper (faster-whisper) with word timestamps, aligned to the words
         of the script with difflib. It is the check that the voice said
         what the script says, and the clock of last resort (about 0.1 s)
         when the model file gives no durations. A word Whisper did not
         hear gets an interpolated time there.
    4. Refuses to write anything if Whisper hears fewer than 90% of the
       words as written.

Set-up, once (Python 3.10 or newer; about 2 GB with the models):

    python3 -m venv <dir>/narrate
    <dir>/narrate/bin/pip install kokoro-onnx soundfile faster-whisper
    # tested with kokoro-onnx 0.7.0 and faster-whisper 1.2.1
    # Kokoro model files, into one folder (--model-dir):
    #   https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx
    #   https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin
    # Whisper "medium.en" is fetched by faster-whisper on first use.

Use, from the tiktok folder:

    <dir>/narrate/bin/python scripts/narrate.py <Name> --model-dir <folder> [--words]

    --script, --audio and --json replace the three default paths.
    --words also prints every word with its time, its frame, where the time
    comes from and what Whisper thinks. Nobody has to listen to check a run:
    read the tables.
"""
import argparse
import difflib
import json
import math
import os
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent

OUT_RATE = 48000  # narration.wav
STT_RATE = 16000  # what Whisper listens to
PEAK_DB = -3.0  # loudest sample of narration.wav
HOP = 0.005  # loudness is measured in steps of 5 ms
QUIET_DB = -45.0  # this far below the loudest 5 ms of a line counts as silence
PRE_ROLL = 0.02  # kept before a line's first sound, faded in
TAIL = 0.04  # kept after its last sound, faded out
GAP = 0.04  # shortest silence a word start is moved out of (the hold of a t or k)
PAUSE = 0.15  # a silence this long is a pause for certain: no consonant holds that long
LEAD = 0.04  # a word is heard this much before Kokoro's durations place the space in front of it
INSIDE = 0.065  # and a sound inside a word this much before they place that sound
MIN_MATCH = 0.9  # share of script words Whisper must hear as written
LISTEN_PAD = 0.25  # silence around a line when Whisper listens to it
DURATIONS = b"/encoder/Gather_output_0"  # the tensor of kokoro-v1.0.onnx that holds the frames per phoneme

MARKS = set(';:,.!?—…"()“”')  # punctuation in Kokoro's phonemes: silence, not sound
STRESS = set("ˈˌ")


def die(message: str) -> None:
    print(f"narrate: {message}", file=sys.stderr)
    sys.exit(1)


def spoken_words(text: str) -> list[str]:
    """The words of a line as written, without tokens that are only punctuation."""
    return [w for w in text.split() if any(c.isalnum() for c in w)]


def plain(word: str) -> str:
    """A word reduced to what can be compared: lower case letters and digits."""
    return "".join(c for c in word.lower() if c.isalnum())


def bare(phonemes: str) -> str:
    """Phonemes without stress, punctuation and spaces: what a word keeps in any sentence."""
    return "".join(p for p in phonemes if p not in MARKS and p not in STRESS and not p.isspace())


def load_script(path: Path) -> dict:
    if not path.exists():
        die(f"no script at {path}")
    try:
        script = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        die(f"{path} is not valid JSON: {error}")
    lines = script.get("lines")
    if not isinstance(lines, list) or not lines:
        die(f'{path} needs "lines": [{{"id": ..., "text": ...}}, ...]')
    voice, speed = script.get("voice", "af_heart"), float(script.get("speed", 1.0))
    seen: set[str] = set()
    out = []
    for n, line in enumerate(lines):
        ident, text = line.get("id"), line.get("text")
        if not isinstance(ident, str) or not ident:
            die(f'line {n + 1} of {path} has no "id"')
        if ident in seen:
            die(f'two lines of {path} share the id "{ident}"')
        seen.add(ident)
        if not isinstance(text, str) or not spoken_words(text):
            die(f'line "{ident}" has no words to speak')
        pause = float(line.get("pause", 0.3))
        if pause < 0:
            die(f'line "{ident}" has a negative pause')
        out.append(
            {
                "id": ident,
                "text": " ".join(text.split()),
                "pause": pause,
                "voice": line.get("voice", voice),
                "speed": float(line.get("speed", speed)),
                "words": spoken_words(text),
            }
        )
    return {"voice": voice, "speed": speed, "lang": script.get("lang", "en-us"), "lines": out}


def open_kokoro(model: Path, voices: Path):
    """Kokoro, made to report how many frames it gives each phoneme if this model file allows it."""
    import onnxruntime
    from kokoro_onnx import Kokoro

    def field(number: int, payload: bytes) -> bytes:  # one length-delimited protobuf field
        def varint(n: int) -> bytes:
            return bytes([n & 0x7F | 0x80]) + varint(n >> 7) if n > 0x7F else bytes([n])

        return varint(number << 3 | 2) + varint(len(payload)) + payload

    # Protobuf merges a message that is appended to another. This one adds a
    # node `duration = Identity(<frames per phoneme>)` and names it an output
    # of the graph, which kokoro-onnx then reads as its phoneme timings.
    node = field(1, DURATIONS) + field(2, b"duration") + field(3, b"duration_out") + field(4, b"Identity")
    int64_vector = bytes([0x08, 7]) + field(2, field(1, field(2, b"tokens")))
    output = field(1, b"duration") + field(2, field(1, int64_vector))
    patch = field(7, field(1, node) + field(12, output))
    try:
        session = onnxruntime.InferenceSession(model.read_bytes() + patch, providers=["CPUExecutionProvider"])
        kokoro = Kokoro.from_session(session, str(voices))
        if kokoro.has_timings:
            return kokoro
    except Exception as error:  # another export of the model, or an older kokoro-onnx
        print(f"note: no durations from this model ({type(error).__name__}); word times will come from Whisper alone")
    else:
        print("note: this kokoro-onnx reports no durations; word times will come from Whisper alone (about 0.1 s)")
    return Kokoro(str(model), str(voices))


def loudness_db(x: np.ndarray, rate: int) -> np.ndarray:
    """Level of every 5 ms of `x`, in dB below its loudest 5 ms."""
    hop = int(HOP * rate)
    count = len(x) // hop
    rms = np.sqrt((x[: count * hop].astype(np.float64).reshape(count, hop) ** 2).mean(1))
    return 20 * np.log10(rms / max(rms.max(), 1e-9) + 1e-9)


def resample(x: np.ndarray, rate_in: int, rate_out: int) -> np.ndarray:
    """Band-limited resampling by a ratio of whole numbers (windowed sinc)."""
    if rate_in == rate_out:
        return x.astype(np.float32)
    common = math.gcd(rate_in, rate_out)
    up, down = rate_out // common, rate_in // common
    half = 48 * max(up, down)
    n = np.arange(-half, half + 1)
    cutoff = 1.0 / max(up, down)
    taps = cutoff * np.sinc(cutoff * n) * np.kaiser(len(n), 9.0)
    taps *= up / taps.sum()
    stuffed = np.zeros(len(x) * up, dtype=np.float64)
    stuffed[::up] = x
    return np.convolve(stuffed, taps, mode="same")[::down].astype(np.float32)


def synthesise(kokoro, line: dict, lang: str) -> dict:
    """One line as sound, cut to its first and last audible moment.

    Returns the samples (with a short faded lead-in and tail), where in them
    the voice sets in and ends (in samples), the phonemes, and when each
    phoneme is due by Kokoro's clock (seconds from the first sample; empty
    if the model reports no durations).
    """
    timed = getattr(kokoro, "has_timings", False)
    try:
        phonemes = " ".join(kokoro.tokenizer.phonemize(line["text"], lang).split())
        setting = {"voice": line["voice"], "speed": line["speed"], "lang": lang, "is_phonemes": True, "trim": False}
        if timed:
            raw, rate, clock = kokoro.create_timed(phonemes, sentence_pause=0, clause_pause=0, **setting)
        else:
            (raw, rate), clock = kokoro.create(phonemes, **setting), []
    except ValueError as error:
        die(f'line "{line["id"]}": {error}')
    raw = np.asarray(raw, dtype=np.float32).ravel()
    if not len(raw) or not np.isfinite(raw).all() or np.abs(raw).max() < 0.01:
        die(f'line "{line["id"]}": Kokoro returned no usable sound')
    hop = int(HOP * rate)
    loud = np.where(loudness_db(raw, rate) > QUIET_DB)[0]
    first, last = int(loud[0]) * hop, (int(loud[-1]) + 1) * hop
    start, stop = max(0, first - int(PRE_ROLL * rate)), min(len(raw), last + int(TAIL * rate))
    samples = raw[start:stop].copy()
    onset, finish = first - start, last - start
    samples[:onset] *= np.linspace(0, 1, onset, dtype=np.float32)
    samples[finish:] *= np.linspace(1, 0, len(samples) - finish, dtype=np.float32)
    sounds = [(t.phoneme, t.start - start / rate, t.end - start / rate) for t in clock]
    return {"samples": samples, "rate": rate, "onset": onset, "finish": finish, "phonemes": phonemes, "sounds": sounds}


def by_durations(kokoro, line: dict, lang: str) -> list[dict] | None:
    """When each script word is spoken according to Kokoro's own durations.

    The phonemes come in groups, one per word, but espeak runs some words
    together ("of the" is "ʌvðə") and breaks others up ("twenty-one"). So
    the groups are paired with the words by how each word sounds on its own,
    and a group shared by several words is divided where their sounds meet.
    Returns None if that cannot be done with confidence.
    """
    sounds, words = line["sounds"], line["words"]
    groups: list[list[int]] = [[]]
    for k, (phoneme, _, _) in enumerate(sounds):
        if phoneme == " ":
            groups.append([])
        elif phoneme not in MARKS:
            groups[-1].append(k)
    groups = [g for g in groups if any(sounds[k][0] not in STRESS for k in g)]
    said = ["".join(sounds[k][0] for k in g if sounds[k][0] not in STRESS) for g in groups]
    alone = [bare(kokoro.tokenizer.phonemize(w.strip("".join(MARKS) + "'’‘-–"), lang)) for w in words]
    if not groups or not all(alone):
        return None

    def unlike(a: str, b: str) -> float:
        return (1 - difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()) * max(len(a), len(b))

    # cheapest way to pair all groups with all words: one with one, one group
    # with up to four words, or up to three groups with one word. Anything but
    # one with one costs extra: "a" alone is "eɪ" and "ɐ" in a sentence, and
    # that must not look like a reason to pair it with its neighbour.
    steps = [(1, 1), (1, 2), (1, 3), (1, 4), (2, 1), (3, 1)]
    cost = {(0, 0): (0.0, None)}
    for g in range(1, len(groups) + 1):
        for w in range(1, len(words) + 1):
            for dg, dw in steps:
                before = cost.get((g - dg, w - dw))
                if before is None:
                    continue
                price = before[0] + unlike("".join(said[g - dg : g]), "".join(alone[w - dw : w])) + (dg + dw - 2)
                if (g, w) not in cost or price < cost[(g, w)][0]:
                    cost[(g, w)] = (price, (dg, dw))
    end = (len(groups), len(words))
    if end not in cost or cost[end][0] > 0.5 * sum(len(s) for s in said):
        return None
    spans: list[tuple[int, int]] = []  # first and last phoneme of every word, back to front
    g, w = end
    while (g, w) != (0, 0):
        dg, dw = cost[(g, w)][1]
        members = [k for group in groups[g - dg : g] for k in group]
        if dw == 1:
            spans.append((members[0], members[-1]))
        else:
            # where one word ends inside the shared group: carry the ends of
            # the words spoken alone over to the group through what matches
            voiced = [k for k in members if sounds[k][0] not in STRESS]
            a, parts = "".join(sounds[k][0] for k in voiced), alone[w - dw : w]
            b = "".join(parts)
            blocks = difflib.SequenceMatcher(None, b, a, autojunk=False).get_matching_blocks()
            xs = [0.0] + [x for m in blocks for x in (m.a, m.a + m.size)] + [float(len(b))]
            ys = [0.0] + [y for m in blocks for y in (m.b, m.b + m.size)] + [float(len(a))]
            ends = np.cumsum([len(p) for p in parts])[:-1]
            cuts = [0] + [int(round(float(np.interp(c, xs, ys)))) for c in ends] + [len(a)]
            if any(q1 <= q0 for q0, q1 in zip(cuts[:-1], cuts[1:])):  # nothing matched: divide by length
                cuts = [0] + [max(n + 1, min(len(a) - dw + n + 1, int(round(c * len(a) / len(b))))) for n, c in enumerate(ends)] + [len(a)]
            if any(q1 <= q0 for q0, q1 in zip(cuts[:-1], cuts[1:])):
                return None
            for n in range(dw - 1, -1, -1):
                head = members[0] if n == 0 else next(k for k in members if k > voiced[cuts[n] - 1])
                spans.append((head, voiced[cuts[n + 1] - 1]))
        g, w = g - dg, w - dw
    out = []
    for first, last in reversed(spans):
        # the space in front of a word sounds like the word already; without one (words run together) the first phoneme counts
        spaced = first > 0 and (sounds[first - 1][0] == " " or sounds[first - 1][0] in MARKS)
        closed = last + 1 == len(sounds) or sounds[last + 1][0] == " " or sounds[last + 1][0] in MARKS
        out.append(
            {
                "start": sounds[first - 1][1] - LEAD if spaced else sounds[first][1] - INSIDE,
                "end": sounds[last][2] - (LEAD if closed else INSIDE),
                "via": "kokoro",
            }
        )
    return out


def hear(whisper, samples: np.ndarray, rate: int) -> list[tuple[str, float, float]]:
    """What Whisper hears in a line: (word, start, end), seconds from the first sample."""
    pad = np.zeros(int(LISTEN_PAD * STT_RATE), dtype=np.float32)
    audio = np.concatenate([pad, resample(samples, rate, STT_RATE), pad])
    segments, _ = whisper.transcribe(
        audio,
        language="en",
        beam_size=5,
        temperature=0.0,
        condition_on_previous_text=False,
        word_timestamps=True,
        vad_filter=False,
    )
    return [
        (w.word.strip(), w.start - LISTEN_PAD, w.end - LISTEN_PAD)
        for segment in segments
        for w in segment.words or []
        if plain(w.word)
    ]


def alike(a: str, b: str) -> bool:
    """The same word in another spelling ("Cleo" heard as "Clio", "forty" as "40")."""
    return any(c.isdigit() for c in b) or difflib.SequenceMatcher(None, a, b).ratio() >= 0.6


def by_ear(words: list[str], heard: list[tuple[str, float, float]], start: float, end: float) -> list[dict]:
    """Give every script word a time span out of what Whisper heard.

    `via` is "whisper" for a word heard as written (or alike and in the same
    place) and "guess" for one that was not heard: it gets the time between
    its neighbours, shared out by word length.
    """
    # Whisper likes to start a line's first word in the silence before it
    heard = [(word, min(max(t0, start), end), min(max(t1, start), end)) for word, t0, t1 in heard]
    a, b = [plain(w) for w in words], [plain(h[0]) for h in heard]
    out: list[dict | None] = [None] * len(words)
    holes: list[tuple[int, int, float | None, float | None]] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "insert":
            continue
        pairs = list(zip(range(i1, i2), range(j1, j2)))
        if tag == "equal" or (i2 - i1 == j2 - j1 and all(alike(a[i], b[j]) for i, j in pairs)):
            for i, j in pairs:
                out[i] = {"start": heard[j][1], "end": heard[j][2], "via": "whisper", "heard": heard[j][0]}
        elif j2 > j1:
            holes.append((i1, i2, heard[j1][1], heard[j2 - 1][2]))
        else:
            holes.append((i1, i2, None, None))
    for i1, i2, t0, t1 in holes:
        before = next((out[i]["end"] for i in range(i1 - 1, -1, -1) if out[i]), start)
        after = next((out[i]["start"] for i in range(i2, len(words)) if out[i]), end)
        t0, t1 = (before if t0 is None else max(t0, before)), (after if t1 is None else min(t1, after))
        share = np.cumsum([0] + [max(1, len(a[i])) for i in range(i1, i2)], dtype=np.float64)
        share /= share[-1]
        for k, i in enumerate(range(i1, i2)):
            out[i] = {"start": t0 + (t1 - t0) * share[k], "end": t0 + (t1 - t0) * share[k + 1], "via": "guess", "heard": ""}
    return [w for w in out if w is not None]


def silences(samples: np.ndarray, rate: int, onset: int, finish: int) -> list[tuple[float, float]]:
    """Silent stretches inside a line, as (start, end) in seconds from its first sample."""
    quiet = loudness_db(samples, rate) <= QUIET_DB
    hop = int(HOP * rate)
    runs, begin = [], None
    for k in range(onset // hop, finish // hop):
        if quiet[k] and begin is None:
            begin = k
        elif not quiet[k] and begin is not None:
            runs.append((begin * HOP, k * HOP))
            begin = None
    return [(s, e) for s, e in runs if e - s >= GAP - 1e-9]


def settle(timed: list[dict], gaps: list[tuple[float, float]], start: float, end: float, exact: bool) -> list[str]:
    """Let the sound have the last word on where words start and end.

    The line's first word starts with the line and its last word ends with
    it. A word that would start in a silence, or a moment before or after
    it, starts where the silence ends, and the word before it ends where the
    silence starts. How far "a moment" reaches depends on the silence (after
    a pause the next sound is the next word for certain) and on the clock:
    `exact` for Kokoro's durations, not for Whisper. Returns what could not
    be settled.
    """
    notes = []
    timed[0].update(start=start, via="sound" if timed[0]["via"] != "guess" else "guess")
    timed[-1]["end"] = end
    for s, e in gaps:
        pause = e - s >= PAUSE - 1e-9
        before, after = ((0.03, 0.05) if exact else (0.3, 0.3)) if pause else (0.015, 0.03)
        near = [j for j in range(1, len(timed)) if s - before <= timed[j]["start"] <= e + after]
        if not near:
            if pause:
                notes.append(f"the pause from {s:.2f} to {e:.2f} s into the line is not where any word starts")
            continue
        j = min(near, key=lambda j: abs(timed[j]["start"] - e))
        timed[j].update(start=e, via="sound" if timed[j]["via"] != "guess" else "guess")
        timed[j - 1]["end"] = s
    for j in range(1, len(timed)):
        timed[j]["start"] = max(timed[j]["start"], timed[j - 1]["start"] + HOP)
        timed[j - 1]["end"] = min(max(timed[j - 1]["end"], timed[j - 1]["start"] + HOP), timed[j]["start"])
    timed[-1]["end"] = max(timed[-1]["end"], timed[-1]["start"] + HOP)
    return notes


def frame_of(seconds: float, fps: float) -> int:
    """The video frame a moment falls into; the same rule as toFrame in src/town/narration.ts."""
    return int(math.floor((seconds + 0.0002) * fps))


def main() -> None:
    parser = argparse.ArgumentParser(description="script.json -> narration.wav + narration.json")
    parser.add_argument("name", help="the video's folder name in src/videos")
    parser.add_argument("--model-dir", default=os.environ.get("KOKORO_MODEL_DIR"), help="folder with kokoro-v1.0.onnx and voices-v1.0.bin (or set KOKORO_MODEL_DIR)")
    parser.add_argument("--script", type=Path, help="default: src/videos/<name>/script.json")
    parser.add_argument("--audio", type=Path, help="default: public/voice/<name>/narration.wav")
    parser.add_argument("--json", type=Path, help="default: src/videos/<name>/narration.json")
    parser.add_argument("--fps", type=float, default=30, help="frame rate of the video; line starts sit on whole frames (default 30)")
    parser.add_argument("--whisper", default="medium.en", help="faster-whisper model (default medium.en)")
    parser.add_argument("--words", action="store_true", help="print every word with its time and frame")
    args = parser.parse_args()
    if args.fps <= 0:
        die("--fps must be positive")

    script_path = args.script or ROOT / "src/videos" / args.name / "script.json"
    audio_path = args.audio or ROOT / "public/voice" / args.name / "narration.wav"
    json_path = args.json or ROOT / "src/videos" / args.name / "narration.json"
    script = load_script(script_path)
    if not args.model_dir:
        die("say where the Kokoro model files are: --model-dir <folder>")
    model, voices = Path(args.model_dir) / "kokoro-v1.0.onnx", Path(args.model_dir) / "voices-v1.0.bin"
    for needed in (model, voices):
        if not needed.exists():
            die(f"{needed} is missing (see the set-up at the top of this script)")

    import soundfile
    from faster_whisper import WhisperModel

    kokoro = open_kokoro(model, voices)
    known = sorted(kokoro.voices.keys())
    for line in script["lines"]:
        if line["voice"] not in known:
            die(f'line "{line["id"]}": no voice "{line["voice"]}"; there are: {", ".join(known)}')
    whisper = WhisperModel(args.whisper, device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 4)

    # 1 and 2: the lines as sound, each starting on a frame boundary
    rate = 0
    placed = []
    cursor = 0.0  # earliest moment the next line may start, seconds
    for line in script["lines"]:
        take = synthesise(kokoro, line, script["lang"])
        rate = rate or take["rate"]
        if take["rate"] != rate:
            die("Kokoro changed its sample rate between lines")
        start = math.ceil(max(cursor, take["onset"] / rate) * args.fps - 1e-9) / args.fps
        length = (take["finish"] - take["onset"]) / rate
        placed.append({**line, **take, "start": start, "end": start + length})
        cursor = start + length + line["pause"]
    total = math.ceil(cursor * args.fps - 1e-9) / args.fps
    track = np.zeros(int(round(total * rate)) + rate, dtype=np.float32)
    for line in placed:
        at = int(round(line["start"] * rate)) - line["onset"]
        track[at : at + len(line["samples"])] += line["samples"]
    track = track[: int(round(total * rate))]

    # 3: when each word is spoken
    words_out, notes, matched = [], [], 0
    for line in placed:
        t0, t1 = line["onset"] / rate, line["finish"] / rate
        heard = hear(whisper, line["samples"], rate)
        ear = by_ear(line["words"], heard, t0, t1)
        matched += sum(1 for w in ear if w["via"] == "whisper")
        line["heard"] = " ".join(h[0] for h in heard)
        if [plain(h[0]) for h in heard] != [plain(w) for w in line["words"]]:
            notes.append(f'{line["id"]}: the script says "{line["text"]}", Whisper heard "{line["heard"]}"')
        own = by_durations(kokoro, line, script["lang"]) if line["sounds"] else None
        if line["sounds"] and own is None:
            notes.append(f'{line["id"]}: could not tell the words apart in the phonemes "{line["phonemes"]}"; times from Whisper')
        timed = own or [dict(w) for w in ear]
        gaps = silences(line["samples"], rate, line["onset"], line["finish"])
        notes += [f'{line["id"]}: {note}' for note in settle(timed, gaps, t0, t1, own is not None)]
        shift = line["start"] - t0
        for word, t, e in zip(line["words"], timed, ear):
            words_out.append(
                {
                    "text": word,
                    "line": line["id"],
                    "start": t["start"] + shift,
                    "end": t["end"] + shift,
                    "via": t["via"],
                    "heard": e["heard"],
                    "ear": e["start"] + shift if e["via"] == "whisper" else None,
                }
            )
    count = len(words_out)
    if matched < MIN_MATCH * count:
        for note in notes:
            print(f"  {note}", file=sys.stderr)
        die(f"Whisper heard only {matched} of {count} words as written ({100 * matched / count:.0f}%, need {100 * MIN_MATCH:.0f}%). Nothing written. Reword those lines or change the voice.")

    # the files
    out = resample(track, rate, OUT_RATE)
    out *= 10 ** (PEAK_DB / 20) / np.abs(out).max()
    audio_path.parent.mkdir(parents=True, exist_ok=True)
    soundfile.write(str(audio_path), out, OUT_RATE, subtype="PCM_16")
    narration = {
        "voice": script["voice"],
        "speed": script["speed"],
        "duration": round(len(out) / OUT_RATE, 4),
        "lines": [{"id": l["id"], "text": l["text"], "start": round(l["start"], 4), "end": round(l["end"], 4)} for l in placed],
        "words": [{"text": w["text"], "start": round(w["start"], 4), "end": round(w["end"], 4), "line": w["line"]} for w in words_out],
    }
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(narration, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    # the tables
    gain = 20 * math.log10(10 ** (PEAK_DB / 20) / np.abs(track).max())
    print(f'{args.name}: voice {script["voice"]}, speed {script["speed"]}, {len(placed)} lines, {count} words, {args.fps:g} fps')
    print(f'{"line":<8}{"start":>8}{"end":>8}{"frame":>7}{"words":>7}{"w/s":>6}{"pause":>7}{"rms dB":>8}  Whisper heard')
    for k, line in enumerate(placed):
        following = placed[k + 1]["start"] if k + 1 < len(placed) else total
        level = 10 * math.log10(float(np.mean(line["samples"][line["onset"] : line["finish"]] ** 2))) + gain
        n = len(line["words"])
        print(f'{line["id"]:<8}{line["start"]:>8.3f}{line["end"]:>8.3f}{frame_of(line["start"], args.fps):>7}{n:>7}{n / (line["end"] - line["start"]):>6.2f}{following - line["end"]:>7.3f}{level:>8.1f}  {line["heard"]}')
    speech = sum(l["end"] - l["start"] for l in placed)
    print(f"{total:.3f} s; {count / total:.2f} words/s with pauses, {count / speech:.2f} words/s while speaking")
    print(f"Whisper heard {matched} of {count} words as written")
    sources = {via: sum(1 for w in words_out if w["via"] == via) for via in ("sound", "kokoro", "whisper", "guess")}
    print(
        f'word starts: {sources["sound"]} measured in the sound, {sources["kokoro"]} by Kokoro\'s durations (about 0.02 s), '
        f'{sources["whisper"]} by Whisper (about 0.1 s), {sources["guess"]} guessed'
    )
    apart = [(abs(w["ear"] - w["start"]), w["text"]) for w in words_out if w["ear"] is not None and w["via"] == "kokoro"]
    if apart:
        print(f"Whisper's own word starts differ from Kokoro's by {np.median([a for a, _ in apart]):.2f} s in the middle, at most {max(apart)[0]:.2f} s (\"{max(apart)[1]}\")")
        notes += [f'"{text}" starts {a:.2f} s apart for Kokoro and Whisper: look at it' for a, text in apart if a > 0.3]
    if args.words:
        print(f'{"#":>4}  {"line":<8}{"word":<18}{"start":>8}{"end":>8}{"frame":>7}  {"from":<8}Whisper')
        for k, w in enumerate(words_out):
            if k == 0 or words_out[k - 1]["line"] != w["line"]:
                print(f'      {w["line"]:<8}{next(l["phonemes"] for l in placed if l["id"] == w["line"])}')
            said = "not heard" if w["ear"] is None else f'{w["ear"] - w["start"]:+.2f} s'
            if w["ear"] is not None and plain(w["heard"]) != plain(w["text"]):
                said += f' as "{w["heard"]}"'
            print(f'{k:>4}  {w["line"]:<8}{w["text"]:<18}{w["start"]:>8.3f}{w["end"]:>8.3f}{frame_of(w["start"], args.fps):>7}  {w["via"]:<8}{said}')
    for note in notes:
        print(f"note: {note}")
    print(f"wrote {audio_path}")
    print(f"wrote {json_path}")


if __name__ == "__main__":
    main()
