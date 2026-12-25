"""Our own speech recognition: Whisper large-v3 on a GPU at Modal.

Deploy with:
    modal deploy backend/modal_ears.py

An app of its own beside the render app (backend/modal_render.py): its
image, 5 GB with the model in it, can never keep that one from being
deployed. Needs no secret. The callers are in backend/ears.py.

Two entries, the same work behind both:
  hear       an analysis' whole sound (backend/modal_analyze.py's
             container calls it): one at a time per machine
  hear_now   a passage somebody waits for in the editor (Railway): on
             machines of their own, so that no analysis is in the way
Our workspace may have 10 GPUs at once: 8 and 2.

`flac`: the sound, 16 kHz mono. None: only get ready — the caller wakes a
machine while the sound is still being made. Both return {"paid": {gpu,
s}}, the seconds of the machine that this call is to pay for (_paid), and
with a sound the transcript, in the shape src/audio.py reads.

A GPU machine can be taken away at any time; Modal then gives the same call
to another one. That is harmless: a call leaves nothing behind.
"""
from __future__ import annotations

import copy
import subprocess
import sys
import threading
import time
from typing import Any

import modal

app = modal.App("cleocuts-ears")

MODEL = "Systran/faster-whisper-large-v3"
REVISION = "edaa852ec7e145841d8ffdb056a99866b5f0a478"
SHA256 = {
    "model.bin":
        "69f74147e3334731bc3a76048724833325d2ec74642fb52620eda87352e3d4f1",
    "config.json":
        "a9306624f5ec14270a014b647e5c316b6e03a662c369758d1b90697a7b0655b9",
    "preprocessor_config.json":
        "7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711",
    "tokenizer.json":
        "6d8cbd7cd0d8d5815e478dac67b85a26bbe77c1f5e0c6d76d1ce2abc0e5f21ca",
    "vocabulary.json":
        "c69260f2ab26d659b7c398f9a2b2b48ed0df16c3b47d7326782fd9cba71690c1",
}
MODEL_DIR = "/model"

# As in backend/modal_render.py: names only, the locks say which version
# and check the hashes. (A GPU's own libraries have a lock of their own.)
LOCK = "/opt/cleo-requirements.lock"
GPU_LOCK = "/opt/cleo-requirements-gpu.lock"
LOCKED = "--require-hashes --only-binary :all: -c "
PIP = "pip==26.3.1"
NVIDIA = "/usr/local/lib/python3.13/site-packages/nvidia"

image = (
    modal.Image.debian_slim(python_version="3.13")
    .apt_install("ca-certificates", "curl")
    # First, for it never changes: 3 GB.
    .run_commands(
        f"mkdir -p {MODEL_DIR}",
        *(f"curl -fsSL --retry 3 -o {MODEL_DIR}/{name} "
          f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name} "
          f"&& echo '{digest}  {MODEL_DIR}/{name}' | sha256sum -c -"
          for name, digest in SHA256.items()))
    .add_local_file("backend/requirements.lock", LOCK, copy=True)
    .add_local_file("backend/requirements-gpu.lock", GPU_LOCK, copy=True)
    .pip_install(PIP)
    .pip_install("faster-whisper", "av", "numpy", extra_options=LOCKED + LOCK)
    .pip_install("nvidia-cublas-cu12", "nvidia-cudnn-cu12",
                 extra_options=LOCKED + GPU_LOCK)
    .env({"LD_LIBRARY_PATH": f"{NVIDIA}/cublas/lib:{NVIDIA}/cudnn/lib"})
    .add_local_file("backend/word_times.py", "/app/backend/word_times.py")
)

# How long a machine stays on after a call. It is paid meanwhile; the next
# passage of the same person mostly comes within half a minute.
IDLE_S = 15
IDLE_NOW_S = 30
# From the start of a machine to this file's first line, about: paid, too.
BOOT_S = 5.0
MACHINE: dict[str, Any] = dict(image=image, gpu=["A10", "L4"], cpu=4.0,
                               memory=8192)

# One call at a time has the GPU, and the clock of what is paid.
_LOCK = threading.Lock()
_BORN = time.monotonic()
_listener: Any = None
_paid_until: float | None = None


def _model() -> Any:
    """The model on the GPU: loaded once per machine (2 to 3 s)."""
    global _listener
    if _listener is None:
        sys.path.insert(0, "/app")
        from faster_whisper import BatchedInferencePipeline, WhisperModel
        _listener = BatchedInferencePipeline(model=WhisperModel(
            MODEL_DIR, device="cuda", compute_type="float16"))
    return _listener


def _gpu() -> str:
    """Which of the two it is. Can't tell: the dearer one."""
    try:
        name = subprocess.run(
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=10).stdout
    except Exception:
        name = ""
    return "L4" if "L4" in name else "A10"


def _paid(idle_s: float) -> dict[str, Any]:
    """The machine's seconds since the last call ended; the first call
    also takes the start, and the idle time after the last one, whichever
    that will be. So all of a machine's calls together pay for all of it."""
    global _paid_until
    now = time.monotonic()
    since, more = ((_BORN - BOOT_S, idle_s) if _paid_until is None
                   else (_paid_until, 0.0))
    _paid_until = now
    return {"gpu": _gpu(), "s": round(now - since + more, 2)}


# Written without spaces: here every word stands without one before it.
NO_SPACES = frozenset({"zh", "ja", "th", "lo", "my", "yue"})


def whole_words(words: list[dict], language: str) -> list[dict]:
    """The words of one segment as people count them, and as Groq gives
    them: faster-whisper makes two of l'Afrique, Wi-Fi and 80 %, the second
    one without a space before it."""
    out: list[dict] = []
    parts = 0
    for w in words:
        if out and language not in NO_SPACES and not w["word"].startswith(" "):
            last, parts = out[-1], parts + 1
            last["word"] += w["word"]
            last["end"] = w["end"]
            last["probability"] += (w["probability"]
                                    - last["probability"]) / parts
        else:
            out.append(dict(w))
            parts = 1
    return [{**w, "word": w["word"].strip()} for w in out]


def sound(flac: bytes) -> Any:
    """float32, 16 kHz mono, from the FLAC of 16 bits that backend/ears.py
    makes. (Not by faster_whisper.decode_audio: 1.2.1 asks PyAV for an
    option that PyAV no longer has.)"""
    import io

    import av
    import numpy as np
    with av.open(io.BytesIO(flac)) as f:
        frames = list(f.decode(audio=0))
    if {(x.sample_rate, x.layout.name, x.format.name)
            for x in frames} - {(16_000, "mono", "s16")}:
        raise ValueError("not 16 kHz mono of 16 bits")
    x = np.concatenate([np.zeros(0, np.int16),
                        *(x.to_ndarray()[0] for x in frames)])
    return x.astype(np.float32) / 32768


# Between two sentences, and what a voice may need before and after it.
PAUSES = dict(min_silence_duration_ms=500, speech_pad_ms=200)


def voices(audio: Any, passages: list[tuple[float, float]]
           ) -> list[dict[str, float]]:
    """Where somebody speaks in these passages, in pieces of 30 s at most."""
    if not passages:
        return []
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    return [{k: a + c[k] / 16_000 for k in ("start", "end")}
            for a, b in passages
            for c in get_speech_timestamps(
                audio[int(a * 16_000):int(b * 16_000)],
                VadOptions(max_speech_duration_s=30, **PAUSES))]


def _words(segments: list[Any]) -> list[dict[str, Any]]:
    return [{"word": w.word, "start": float(w.start), "end": float(w.end),
             "probability": float(w.probability)}
            for s in segments for w in s.words or []]


def _new(found: list[Any], more: list[Any]) -> list[Any]:
    """What the second look really adds: no segment that repeats itself or
    where the model hears nobody (over music, noise and breath it writes
    "äh, äh, äh" then); no single word, for out of its sentence it makes
    "Please." of half a "cut" and stands between "Cleo" and it; and none
    whose words stand beside it already. Their times were off, so their
    sound seemed to have no words."""
    from bisect import bisect_left
    from difflib import SequenceMatcher

    def plain(words: list[Any]) -> list[str]:
        return ["".join(c for c in w.word.lower() if c.isalnum())
                for w in words]
    said = sorted((w for s in found for w in s.words or []),
                  key=lambda w: w.start)
    out = []
    for s in more:
        # (2.4: Whisper's own limit for text that goes in circles)
        if not s.words or s.no_speech_prob >= 0.6 or s.compression_ratio > 2.4:
            continue
        mine = plain(s.words)
        if len(mine) < 3 and mine[0] != "cleo":
            continue
        at = bisect_left(said, s.words[0].start, key=lambda w: w.start)
        near = said[max(0, at - len(mine) - 2):at + len(mine) + 2]
        same = SequenceMatcher(None, plain(near), mine,
                               False).find_longest_match()
        if same.size * 2 > len(mine):
            first, last = s.words[same.b], s.words[same.b + same.size - 1]
            # (a sentence said twice stands further off than it is long)
            if (len(mine) < 4 or abs(near[same.a].start - first.start)
                    < last.end - first.start):
                continue
        out.append(s)
    return out


def _in_time(found: list[Any], more: list[Any]) -> list[Any]:
    """Both, by the time of the words: a segment in whose pause others were
    said comes in two parts."""
    from itertools import groupby
    each = sorted(((w, s) for s in [*found, *more] for w in s.words or []),
                  key=lambda x: x[0].start)
    out = []
    for _id, part in groupby(each, key=lambda x: id(x[1])):
        part = list(part)
        s, words = part[0][1], [w for w, _s in part]
        whole = len(words) == len(s.words)
        s = copy.copy(s)
        s.words = words
        s.text = s.text if whole else "".join(w.word for w in words)
        out.append(s)
    return out


def listen(model: Any, flac: bytes, language: str | None,
           prompt: str | None) -> dict[str, Any]:
    """What is said in `flac`, and when.

    The batched way writes down each window of 30 s once, and now and then
    skips a sentence of it (in 4 of 21 recordings of some minutes): where
    there is a voice and no word, it listens once more."""
    from backend import word_times
    audio = sound(flac)
    # Measured against other ways to run it: .github/scripts/ears_compare.py
    # (the commands, the word times and what is heard in silence depend on
    # it).
    how = dict(batch_size=8, beam_size=5, without_timestamps=False,
               word_timestamps=True, no_speech_threshold=0.98,
               # In front of every window: the commands' names, how "äh" is
               # written.
               initial_prompt=prompt)
    found, info = model.transcribe(
        audio, language=language, **how, vad_parameters=PAUSES,
        # The language that most of the first five windows of 30 s of speech
        # are in, not the first one that seems sure: many films begin with a
        # few words in another one.
        language_detection_segments=5, language_detection_threshold=1.0)
    found = list(found)
    clips = voices(audio, word_times.unheard(_words(found), audio))
    if clips:
        more = _new(found, list(model.transcribe(
            audio, language=info.language, **how, clip_timestamps=clips)[0]))
        print(f"[ears] {len(clips)} passages heard once more, "
              f"{len(_words(more))} words", flush=True)
        found = _in_time(found, more)
    words = _words(found)
    if words:
        words = word_times.settle(words, audio)
    segments, at = [], 0
    for s in found:
        n = len(s.words or [])
        mine = whole_words(words[at:at + n], info.language)
        at += n
        if mine:
            segments.append({
                "id": len(segments), "seek": 0,
                "start": mine[0]["start"], "end": mine[-1]["end"],
                "text": s.text, "tokens": [],
                "avg_logprob": float(s.avg_logprob),
                "compression_ratio": float(s.compression_ratio),
                "no_speech_prob": float(s.no_speech_prob), "words": mine})
    if at != len(words):
        raise RuntimeError(f"{at} words went in, {len(words)} came back")
    return {"text": "".join(s["text"] for s in segments).strip(),
            "segments": segments, "language": info.language}


def _hear(flac: bytes | None, language: str | None, prompt: str | None,
          idle_s: float) -> dict[str, Any]:
    t0 = time.monotonic()
    with _LOCK:
        model = _model()
        t1 = time.monotonic()
        out = {} if flac is None else listen(model, flac, language, prompt)
        out["paid"] = _paid(idle_s)
    if flac is not None:
        # (never a word of it)
        print(f"[ears] {len(flac) / 1e6:.1f} MB heard in "
              f"{time.monotonic() - t1:.1f} s after {t1 - t0:.1f} s, "
              f"{sum(len(s['words']) for s in out['segments'])} words, "
              f"{out['language']}, {out['paid']['gpu']}", flush=True)
    return out


@app.function(**MACHINE, max_containers=8, scaledown_window=IDLE_S,
              timeout=900)
def hear(flac: bytes | None = None, language: str | None = None,
         prompt: str | None = None) -> dict[str, Any]:
    return _hear(flac, language, prompt, IDLE_S)


# Four calls share a machine: a passage takes a second or two, a new machine
# ten. (They wait for each other at _LOCK.)
@app.function(**MACHINE, max_containers=2, scaledown_window=IDLE_NOW_S,
              timeout=120)
@modal.concurrent(max_inputs=4)
def hear_now(flac: bytes | None = None, language: str | None = None,
             prompt: str | None = None) -> dict[str, Any]:
    return _hear(flac, language, prompt, IDLE_NOW_S)
