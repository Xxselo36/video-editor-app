"""Two ways to hear the same recordings: Groq's whisper-large-v3 and the
same model on a GPU of our own (faster-whisper). How many words each gets
wrong, how far its word times are off, which voice commands it finds, what
it hears in silence and how long it takes.

The recordings are made here: people reading sentences (FLEURS, CC BY 4.0)
and two synthetic voices (Piper) that also say the commands, joined with
pauses of known length. So where each sentence begins and ends is known to
a few hundredths of a second. The log holds numbers only.

    python ears_compare.py --data DIR --engine cpu:tiny:seq
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import random
import re
import statistics
import sys
import tarfile
import tempfile
import time
import unicodedata
import wave
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import numpy as np

RATE = 16_000
PAUSES = (0.25, 0.4, 0.7, 1.2, 2.5, 4.0)

WAKE = ("Cleo start. Cleo cut. Cleo keep. Cleo finish. Cleo stop. Cleo go. "
        "Cleo neu. Cleo behalten. Cleo ende.")
DIS_EN = "Uh, so, uhm, I have, hmm, like an idea."
DIS_DE = "Ähm, also, äh, ich hab da, hm, so eine Idee."
PROMPT = f"{WAKE} {DIS_EN} {DIS_DE}"        # src/audio.py's

# Piper's voices of a language (the first one unless a recording names
# another), and FLEURS' name for it.
VOICES = {"de": ("de_DE-thorsten-medium", "de_DE-kerstin-low"),
          "en": ("en_US-ryan-medium", "en_US-lessac-medium"),
          "fr": ("fr_FR-siwis-medium",), "it": ("it_IT-paola-medium",),
          "es": ("es_ES-davefx-medium",), "pt": ("pt_BR-faber-medium",),
          "pl": ("pl_PL-gosia-medium",), "nl": ("nl_BE-nathalie-medium",),
          "tr": ("tr_TR-dfki-medium",), "ru": ("ru_RU-irina-medium",)}
FLEURS = {"de": "de_de", "en": "en_us", "tr": "tr_tr", "es": "es_419",
          "fr": "fr_fr", "pl": "pl_pl", "it": "it_it", "pt": "pt_br",
          "nl": "nl_nl", "ru": "ru_ru"}
# What lies under the voice, and how loud it is (dB of full scale; the
# voices are at about -20).
BEDS = {"clean": -66, "noise": -38, "music": -34, "loud": -28}
# What a voice says for each command, as a German and an American say it.
SAY = {
    "de": {"start": "Kleo Start.", "cut": "Kleo Katt.", "keep": "Kleo Kiep.",
           "finish": "Kleo Finnisch.", "stop": "Kleo Stopp.", "go": "Kleo Goh."},
    "en": {"start": "Cleo start.", "cut": "Cleo cut.", "keep": "Cleo keep.",
           "finish": "Cleo finish.", "stop": "Cleo stop.", "go": "Cleo go."},
}
FILLERS = {"de": ("Ähm, also, ", "Äh, ich meine, "), "en": ("Uhm, so, ", "Uh, I mean, ")}


# ── sound ─────────────────────────────────────────────────────────────


def _wav(data: bytes) -> np.ndarray:
    from scipy.io import wavfile
    rate, x = wavfile.read(io.BytesIO(data))
    if x.dtype == np.int16:
        x = x.astype(np.float32) / 32768
    elif x.dtype == np.int32:
        x = x.astype(np.float32) / 2 ** 31
    x = x.astype(np.float32)
    if x.ndim > 1:
        x = x.mean(axis=1)
    return resample(x, rate)


def resample(x: np.ndarray, rate: int) -> np.ndarray:
    if rate == RATE:
        return x
    from math import gcd
    from scipy.signal import resample_poly
    g = gcd(rate, RATE)
    return resample_poly(x, RATE // g, rate // g).astype(np.float32)


def trimmed(x: np.ndarray) -> np.ndarray:
    """From the first to the last 10 ms that carry speech."""
    hop = RATE // 100
    n = len(x) // hop
    rms = np.sqrt((x[:n * hop].reshape(n, hop) ** 2).mean(axis=1) + 1e-12)
    loud = np.flatnonzero(20 * np.log10(rms / rms.max()) > -34)
    x = x[loud[0] * hop:(loud[-1] + 1) * hop]
    return x * (0.5 / max(1e-6, np.abs(x).max()))


def texts(data: Path, lang: str) -> dict[str, str]:
    """{file: what is read in it}"""
    with open(data / f"{FLEURS[lang]}.dev.tsv", encoding="utf-8") as f:
        return {row[1]: row[2] for row in
                csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE)}


def lines(data: Path, lang: str, rnd: random.Random):
    """(text, None): sentences for a synthetic voice."""
    every = sorted({t for t in texts(data, lang).values()
                    if not re.search(r"\d", t)})
    rnd.shuffle(every)
    for text in every:
        yield text, None


def bed(kind: str, n: int) -> np.ndarray:
    """`n` samples of what lies under the voice."""
    rng = np.random.default_rng(7)
    if kind in ("clean", "noise"):
        x = rng.standard_normal(n)
    else:       # four chords, a beat, and a little air
        t = np.arange(n) / RATE
        chord = np.floor(t / 2).astype(int) % 4
        x = np.zeros(n)
        for tones in ((220, 277.2, 329.6), (174.6, 220, 261.6),
                      (196, 246.9, 293.7), (164.8, 207.7, 246.9)):
            on = chord == ((220, 174.6, 196, 164.8).index(tones[0]))
            for f in tones:
                x += on * (np.sin(2 * np.pi * f * t)
                           + 0.4 * np.sin(4 * np.pi * f * t))
        beat = np.exp(-30 * (t % 0.5)) * rng.standard_normal(n) * 3
        x = x * (0.7 + 0.3 * np.exp(-3 * (t % 1.0))) + beat
    x = x.astype(np.float32)
    return x * (10 ** (BEDS[kind] / 20) / np.sqrt((x ** 2).mean()))


def sentences(data: Path, lang: str, rnd: random.Random):
    """(text, sound) of people reading, one after the other."""
    code = FLEURS[lang]
    text = texts(data, lang)
    with tarfile.open(data / f"{code}.dev.tar.gz") as tar:
        members = [m for m in tar if m.name.endswith(".wav")][:120]
        rnd.shuffle(members)
        seen: set[str] = set()
        for m in members:
            said = text.get(Path(m.name).name)
            if not said or said in seen or re.search(r"\d", said):
                continue        # (numbers are written in many ways)
            seen.add(said)
            yield said, trimmed(_wav(tar.extractfile(m).read()))


class Voice:
    def __init__(self, data: Path, name: str) -> None:
        from piper import PiperVoice
        self.v = PiperVoice.load(str(data / f"{name}.onnx"))

    def say(self, text: str) -> np.ndarray:
        parts, rate = [], 22_050
        for chunk in self.v.synthesize(text):
            rate = chunk.sample_rate
            parts.append(chunk.audio_float_array)
        return trimmed(resample(np.concatenate(parts), rate))


def recording(data: Path, name: str, minutes: float) -> dict[str, Any]:
    """{name, lang, audio, said: [{kind, text, start, end}]}. `name`:
    <language>-people | -commands | -voice, then the number of a voice and
    what lies under it, if wanted: de-commands-1-music."""
    lang, kind, *more = name.split("-")
    if kind == "noise":
        kind, more = "people", ["0", "noise"]
    which, under = (more + ["0", "clean"][len(more):])[:2]
    rnd = random.Random(name)
    parts: list[np.ndarray] = []
    said: list[dict] = []
    at = 0.0

    def add(x: np.ndarray) -> tuple[float, float]:
        nonlocal at
        parts.append(x)
        a, at = at, at + len(x) / RATE
        return a, at

    def quiet(seconds: float) -> None:
        add(np.zeros(int(seconds * RATE), np.float32))

    quiet(1.0)
    voice = (None if kind == "people"
             else Voice(data, VOICES[lang][int(which)]))
    source = (sentences if voice is None else lines)(data, lang, rnd)
    order = ["start", "cut", "keep", "cut", "keep", "stop", "go", "cut", "keep"]
    n = 0
    while at < minutes * 60:
        try:
            text, sound = next(source)
        except StopIteration:
            break
        if voice is not None:
            text = " ".join(text.split()[:14])
            if lang in FILLERS and rnd.random() < 0.35:
                text = rnd.choice(FILLERS[lang]) + text
            sound = voice.say(text)
        a, b = add(sound)
        said.append({"kind": "speech", "text": text, "start": a, "end": b})
        quiet(rnd.choice(PAUSES))
        if kind == "commands":
            cmd = order[n % len(order)]
            n += 1
            a, b = add(voice.say(SAY[lang][cmd]))
            said.append({"kind": "command", "text": f"cleo {cmd}", "cmd": cmd,
                         "start": a, "end": b})
            quiet(rnd.choice(PAUSES[1:]))
    x = np.concatenate(parts)
    x = x + bed(under, len(x))
    return {"name": name, "lang": lang, "said": said, "minutes": len(x) / RATE / 60,
            "audio": np.clip(x, -1, 1)}


def wav_bytes(x: np.ndarray) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((x * 32767).astype("<i2").tobytes())
    return out.getvalue()


# ── measuring ─────────────────────────────────────────────────────────


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower().replace("ß", "ss")
    return re.sub(r"[^\w]+", "", text)


def tokens(text: str) -> list[str]:
    return [t for t in (norm(w) for w in re.split(r"[\s\-–—]+", text)) if t]


FILL = {"äh", "ähm", "öh", "öhm", "hm", "hmm", "uh", "uhm", "um", "eh", "ehm"}


def edits(a: list[str], b: list[str]) -> int:
    """Word errors of `b` against `a`."""
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1,
                                       prev + (x != y))
    return row[-1]


def measure(rec: dict, words: list[dict]) -> dict[str, Any]:
    words = sorted(words, key=lambda w: w["start"])
    said = rec["said"]
    speech = [s for s in said if s["kind"] == "speech"]
    truth = [t for s in speech for t in tokens(s["text"]) if t not in FILL]
    cmds = [s for s in said if s["kind"] == "command"]

    def inside(w: dict, s: dict, more: float) -> bool:
        mid = (w["start"] + w["end"]) / 2
        return s["start"] - more <= mid <= s["end"] + more
    heard = [t for w in words if not any(inside(w, c, 0.15) for c in cmds)
             for t in tokens(w["word"]) if t not in FILL]
    wrong = edits(truth, heard)
    begin, end = edges(said, words)
    quiet = 0
    for a, b in zip(said, said[1:]):
        if b["start"] - a["end"] >= 0.7:
            quiet += sum(a["end"] + 0.3 < (w["start"] + w["end"]) / 2 < b["start"] - 0.3
                         for w in words)
    fill_said = sum(t in FILL for s in speech for t in tokens(s["text"]))
    fill_heard = sum(t in FILL for w in words for t in tokens(w["word"]))
    out = {"words": len(truth), "wrong %": round(100 * wrong / max(1, len(truth)), 1),
           "begin": spread(begin), "end": spread(end), "in silence": quiet,
           "fillers": f"{fill_heard}/{fill_said}"}
    if cmds:
        out["commands"] = commands(cmds, words)
    ps = [w["probability"] for w in words if w.get("probability") is not None]
    out["p"] = round(statistics.mean(ps), 3) if ps else None
    return out


def edges(said: list[dict], words: list[dict]) -> tuple[list[float], list[float]]:
    """How far the begin of each sentence's first word and the end of its
    last one are from the truth. Which word is which: by the text."""
    truth = [(norm_cmd(t), i) for i, s in enumerate(said)
             for t in tokens(s["text"])]
    heard = [(norm_cmd(t), w) for w in words for t in tokens(w["word"])]
    at: dict[int, dict] = {}
    for m in SequenceMatcher(a=[t for t, _ in truth], b=[t for t, _ in heard],
                             autojunk=False).get_matching_blocks():
        for k in range(m.size):
            at[m.a + k] = heard[m.b + k][1]
    begin, end, first = [], [], 0
    for i, s in enumerate(said):
        n = sum(1 for _t, j in truth if j == i)
        a, z = at.get(first), at.get(first + n - 1)
        first += n
        for w, key, out in ((a, "start", begin), (z, "end", end)):
            if n and w is not None and abs(w[key] - s[key]) < 1.5:
                out.append(w[key] - s[key])
    return begin, end


def norm_cmd(t: str) -> str:
    """A command's words as they are mostly written down."""
    return {"clio": "cleo", "kleo": "cleo", "klio": "cleo", "kat": "cut",
            "cat": "cut", "katt": "cut", "stopp": "stop", "goh": "go",
            "kiep": "keep"}.get(t, t)


def spread(errors: list[float]) -> str:
    """median / 90 % of the distance, and the mean (early is minus), ms."""
    if not errors:
        return "-"
    d = sorted(abs(e) * 1000 for e in errors)
    return (f"{statistics.median(d):.0f}/{d[int(0.9 * (len(d) - 1))]:.0f}"
            f" ({statistics.mean(errors) * 1000:+.0f}) n={len(d)}")


def commands(cmds: list[dict], words: list[dict]) -> str:
    """found / said, + those nobody said, as the analysis finds them."""
    from src.scene_triggers import plan_scene_cuts
    from src.voice_triggers import detect_voice_triggers
    got = [("cut" if t == "restart" else t, a) for t, a, _b in
           plan_scene_cuts([dict(w) for w in words]).events]
    for p in detect_voice_triggers([dict(w) for w in words], quiet=True):
        if p.kind != "go":
            got.append(("stop", p.cut_start))
        if p.kind != "stop":        # the end of the go: its start is near
            got.append(("go", p.continue_end))
    found, used = 0, set()
    for c in cmds:
        for i, (t, a) in enumerate(got):
            if i not in used and t == c["cmd"] and c["start"] - 1 <= a <= c["end"] + 1:
                used.add(i)
                found += 1
                break
    return f"{found}/{len(cmds)} +{len(got) - len(used)}"


def beside(a: list[dict], b: list[dict]) -> str:
    """How alike two ways hear: words in common, and how far apart their
    times are (median/90 %, begin and end, ms)."""
    ta, tb = [norm(w["word"]) for w in a], [norm(w["word"]) for w in b]
    ds, de, same = [], [], 0
    for m in SequenceMatcher(a=ta, b=tb, autojunk=False).get_matching_blocks():
        for k in range(m.size):
            same += 1
            ds.append(b[m.b + k]["start"] - a[m.a + k]["start"])
            de.append(b[m.b + k]["end"] - a[m.a + k]["end"])
    return (f"{100 * same / max(1, len(ta), len(tb)):.1f} % the same words, "
            f"begin {spread(ds)}, end {spread(de)}")


# ── the two ways ──────────────────────────────────────────────────────


def flat(segments: list[dict]) -> list[dict]:
    return [w for s in segments for w in s.get("words") or []]


def groq(rec: dict, language: str | None = None
         ) -> tuple[list[dict], str, float]:
    """One request, as backend/whisper_groq.py makes it: the language found
    by itself, or English (the second pass of an analysis)."""
    from backend import whisper_groq
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        f.write(wav_bytes(rec["audio"]))
    t = time.monotonic()
    try:
        r = whisper_groq._transcribe_single(
            f.name, PROMPT if language is None else f"{WAKE} {DIS_EN}", language)
    finally:
        os.unlink(f.name)
    return flat(r["segments"]), r["language"], time.monotonic() - t


def heard_words(segments: Any) -> list[dict]:
    return [{"word": w.word, "start": float(w.start), "end": float(w.end),
             "probability": float(w.probability)}
            for s in segments for w in s.words or []]


class Own:
    """faster-whisper with one of the ways to run it (`mode`)."""

    def __init__(self, model: str, device: str, compute: str, workers: int = 1):
        from faster_whisper import BatchedInferencePipeline, WhisperModel
        t = time.monotonic()
        self.model = WhisperModel(model, device=device, compute_type=compute,
                                  num_workers=workers)
        self.batched = BatchedInferencePipeline(model=self.model)
        self.load_s = time.monotonic() - t

    def __call__(self, audio: np.ndarray, mode: str,
                 language: str | None = None) -> tuple[list[dict], str, float]:
        t = time.monotonic()
        kind, *more = mode.split("+")
        common = dict(language=language, word_timestamps=True, beam_size=5,
                      no_speech_threshold=0.98, initial_prompt=PROMPT)
        if "names" in more:         # only the commands' names in front
            common["initial_prompt"] = WAKE
        if "bare" in more:          # nothing
            common["initial_prompt"] = None
        if "wake" in more:          # the commands in front of every window
            common["hotwords"] = PROMPT
        if "hot" in more:
            common["hotwords"] = f"{DIS_EN} {DIS_DE}"
        if "multi" in more:         # the language of every window
            common["multilingual"] = True
        if kind.startswith("batch"):
            if "ts" in more:        # with the model's own times of sentences
                common["without_timestamps"] = False
            if "short" in more:
                common["chunk_length"] = 15
            pad = 200 if "pad2" in more else 400
            gap = 1000 if "gap10" in more else 500 if "gap5" in more else 160
            segs, info = self.batched.transcribe(
                audio, batch_size=int(kind[5:] or 8),
                vad_parameters=dict(min_silence_duration_ms=gap,
                                    speech_pad_ms=pad), **common)
        else:
            segs, info = self.model.transcribe(
                audio, condition_on_previous_text=False,
                vad_filter="vad" in more, **common)
        words = heard_words(segs)
        if "again" in more:         # what it skipped, once more by itself
            words = self.again(audio, words, info.language, common)
        if "fit" in more:           # as the service gives them
            from backend import word_times
            words = word_times.settle(words, audio)
        return words, info.language, time.monotonic() - t

    def again(self, audio: np.ndarray, words: list[dict], language: str,
              common: dict) -> list[dict]:
        """The batched way writes down each window once and now and then
        skips a sentence of it: every stretch with sound but without words
        in which there is a voice is heard once more."""
        from backend import word_times
        from faster_whisper.vad import VadOptions, get_speech_timestamps
        clips = [{k: a + c[k] / RATE for k in ("start", "end")}
                 for a, b in word_times.unheard(words, audio)
                 for c in get_speech_timestamps(
                     audio[int(a * RATE):int(b * RATE)],
                     VadOptions(max_speech_duration_s=30, speech_pad_ms=200,
                                min_silence_duration_ms=500))]
        if not clips:
            return words
        segs, _info = self.batched.transcribe(
            audio, clip_timestamps=clips, batch_size=8,
            **{**common, "language": language})
        # (over music and noise it repeats itself, and says it heard nobody;
        # the service leaves out more: backend/modal_ears.py _new)
        more = [{**w, "again": [round(float(x), 3) for x in (
                    s.no_speech_prob, s.avg_logprob,
                    max(min(s.end, c["end"]) - max(s.start, c["start"])
                        for c in clips))]}
                for s in segs if s.no_speech_prob < 0.6
                for w in heard_words([s])]
        print(f"   again: {len(clips)} clips, "
              f"{sum(c['end'] - c['start'] for c in clips):.1f} s, "
              f"{len(more)} words", flush=True)
        return sorted(words + more, key=lambda w: w["start"])


def line(who: str, rec: dict, m: dict, lang: str, took: float) -> str:
    return (f"{rec['name']:<12} {who:<16} {lang} {took:6.1f} s "
            f"({rec['minutes'] * 60 / max(took, 1e-3):5.1f}x)  "
            + "  ".join(f"{k} {v}" for k, v in m.items()))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--recordings", default="de-commands,de-people")
    ap.add_argument("--minutes", type=float, default=1.0)
    ap.add_argument("--engine", default="cpu:tiny:seq",
                    help="device:model:mode[,mode]")
    a = ap.parse_args()
    sys.path.insert(0, os.environ.get("REPO", "."))
    device, model, modes = a.engine.split(":")
    own = Own(model, device, "int8" if device == "cpu" else "float16")
    print(f"loaded in {own.load_s:.1f} s", flush=True)
    for name in a.recordings.split(","):
        rec = recording(a.data, name, a.minutes)
        first = None
        for mode in modes.split(","):
            words, lang, took = own(rec["audio"], mode)
            print(line(mode, rec, measure(rec, words), lang, took), flush=True)
            if first is None:
                first = words
            else:
                print("   beside the first:", beside(first, words), flush=True)
            if os.environ.get("SHOW"):
                print(json.dumps([w["word"] for w in words], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
