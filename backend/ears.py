"""Who writes down what is said (CLEO_EARS): one place for everybody who
needs words — an analysis (src/audio.py, on Modal or on this box) and a
passage in the editor (backend/span_transcribe.py).

  groq  Groq does (backend/whisper_groq.py)
  own   our own speech recognition does (backend/modal_ears.py: the same
        model on a GPU at Modal), and Groq steps in when it fails, answers
        late or gets no machine in time. Neither: GroqTranscriptionError,
        as ever — the analysis waits in line (backend/taskq.py, breaker
        "groq") and asks both again

A Listener is that choice for one piece of work. An analysis makes one
before it has the sound: it takes a GPU machine about ten seconds to get
ready, so it is woken (mezz_in) when the sound is about that far away.
Earlier would be paid for nothing.

Unset: own where the analyses run on Modal, too (CLEO_EXECUTOR_INGEST),
else groq. What the API goes by travels with each analysis
(modal_analyze.forward_env); a cost test may name the engine for its own
jobs (settings `_ears`).
"""
from __future__ import annotations

import contextlib
import os
import subprocess
import threading
import time
from contextvars import ContextVar
from typing import Any, Callable, Iterator

# (backend/costs.py where it is needed: the desktop app imports this file.)
from backend import errors, whisper_groq

APP = "cleocuts-ears"
ENGINES = ("groq", "own")

# A machine is ready so long after it was asked for: container 5 to 7 s,
# the model 2 to 3 s more.
LEAD_S = 12.0
# No machine within this: Groq. All of them busy looks the same; the line
# moves fast (an hour of sound takes little over a minute).
START_WAIT_S = 150.0
# From the sound's leaving to its words: a machine hears 45 s of it and more
# in a second. The rest is the way there, and a machine taken away meanwhile.
HEAR_WAIT_S = 120.0
HEAR_WAIT_PER_S = 1 / 8
# Somebody waits for a passage: the longest for ours, and how many at once
# (backend/main.py; each holds a thread of the server).
PASSAGE_WAIT_S = 60.0
PASSAGES_AT_ONCE = 8


def engine(name: Any = None) -> str:
    """Who writes down: `name` if it is one, else CLEO_EARS, else we do
    where the analyses run on Modal, too, and Groq anywhere else."""
    for value in (name, os.environ.get("CLEO_EARS", "").strip().lower()):
        if value in ENGINES:
            return value
    ingest = os.environ.get("CLEO_EXECUTOR_INGEST", "").strip().lower()
    return "own" if ingest == "modal" else "groq"


class Listener:
    """Who writes down one piece of work, and the machine it may need."""

    def __init__(self, name: Any = None, passage: bool = False,
                 reserve: Callable[[], None] | None = None) -> None:
        self.engine = engine(name)
        self.passage = passage
        # Asked before Groq steps in; raises when it may not.
        self.reserve = reserve
        # An analysis' length, and when its mezz was begun.
        self.seconds = 0.0
        self._begun = time.monotonic()
        self._timer: threading.Timer | None = None
        self._lock = threading.Lock()
        self._call: Any = None
        self._error: Exception | None = None

    def mezz_written(self, share: float) -> None:
        """So much of the mezz is written, at an even pace: wakes the
        machine if it is time."""
        if share > 0:
            left = (time.monotonic() - self._begun) * (1 / share - 1)
            if self._sound_in(left) <= LEAD_S:
                self.mezz_in(left)

    def mezz_in(self, left_s: float) -> None:
        """The mezz will be done in about `left_s`: wakes a machine in time
        for its sound, once. A better estimate replaces the last one."""
        if self.engine != "own" or self._call is not None:
            return
        if self._timer is not None:
            self._timer.cancel()
        # (A thread of its own: Modal's answer is not in the analysis' way.)
        self._timer = threading.Timer(
            max(0.0, self._sound_in(left_s) - LEAD_S), self._wake)
        self._timer.daemon = True
        self._timer.start()

    def _sound_in(self, left_s: float) -> float:
        """The sound is read from the finished mezz: 10 min in about 7 s."""
        return left_s + 2.0 + self.seconds / 120

    def _wake(self) -> None:
        with self._lock:
            if self._call is None and self._error is None:
                try:
                    self._call = _spawn("hear", START_WAIT_S)
                except Exception as e:
                    self._error = e

    def machine(self) -> None:
        """Waits until a machine is ready, at most START_WAIT_S. (Waits, and
        doesn't only wake one: a second call beside the one that loads the
        model would get, and cost, a second machine.)"""
        end = time.monotonic() + START_WAIT_S
        self._wake()
        if self._error is not None:
            raise self._error
        _book(_result(self._call, end - time.monotonic()))


_LISTENER: ContextVar[Listener | None] = ContextVar("cleo_listener",
                                                    default=None)


@contextlib.contextmanager
def listening(listener: Listener) -> Iterator[Listener]:
    """transcribe() in this block goes by `listener`."""
    token = _LISTENER.set(listener)
    try:
        yield listener
    finally:
        _LISTENER.reset(token)


def transcribe(audio_path: str, initial_prompt: str | None = None,
               initial_prompt_en: str | None = None) -> dict[str, Any] | None:
    """whisper_groq.transcribe_via_groq_multilang, with ours before it
    where that is switched on: the same arguments, the same result, in
    the language of whisper_groq.spoken_language. None: Groq has the work
    and isn't configured."""
    listener = _LISTENER.get() or Listener()
    if listener.engine != "own":
        return whisper_groq.transcribe_via_groq_multilang(
            audio_path, initial_prompt=initial_prompt,
            initial_prompt_en=initial_prompt_en)
    try:
        return _ours(listener, audio_path, initial_prompt, initial_prompt_en)
    except Exception as e:
        print(f"[ears] ours failed: {errors.failure_summary(e)} — Groq "
              "steps in", flush=True)
    from backend import costs
    costs.record_ears_failed()
    if listener.reserve is not None:
        listener.reserve()
    try:
        result = whisper_groq.transcribe_via_groq_multilang(
            audio_path, initial_prompt=initial_prompt,
            initial_prompt_en=initial_prompt_en)
    except whisper_groq.GroqTranscriptionError as e:
        # How long Groq wants to be left alone (its day's requests are used
        # up) says nothing about ours, which mostly works again in a minute:
        # nobody waits a quarter of an hour for that (taskq.breaker_failure).
        e.retry_after_s = None
        raise
    if result is None:
        raise whisper_groq.GroqTranscriptionError(
            "transcription_unavailable: our own speech recognition failed "
            "and Groq is not configured")
    return result


def _ours(listener: Listener, audio_path: str, prompt: str | None,
          prompt_en: str | None) -> dict[str, Any]:
    language = whisper_groq._SPOKEN_LANGUAGE.get()
    if language == "en" and prompt_en:
        prompt = prompt_en
    flac = _flac(audio_path)
    if listener.passage:
        wait_s = PASSAGE_WAIT_S
    else:
        listener.machine()
        wait_s = HEAR_WAIT_S + HEAR_WAIT_PER_S * whisper_groq._probe_duration(
            audio_path)
    t0 = time.monotonic()
    try:
        call = _spawn("hear_now" if listener.passage else "hear", wait_s,
                      flac, language, prompt)
        result = _book(_result(call, t0 + wait_s - time.monotonic()))
    except Exception:       # paid for all the same, as far as anybody knows
        from backend import costs
        costs.record_ears(time.monotonic() - t0)
        raise
    words = [w for s in result["segments"] for w in s["words"]]
    if not all(0 <= w["start"] <= w["end"] for w in words):
        raise ValueError("words without a time")
    for w in words:
        # As from Groq, which sends none: how sure the model is would mark
        # words in the editor (backend/doc.py conf) and cut phrases it is
        # unsure of (src/mumble_detection.py), right ones too.
        w["probability"] = 1.0
    if language:
        result["language"] = language
    print(f"[ears] {len(words)} words in "
          f"{time.monotonic() - t0:.1f} s, language={result['language']}",
          flush=True)
    return result


def _function(name: str) -> Any:
    """An entry of backend/modal_ears.py."""
    # (Modal's client waits for ever while it is throttled, unless told:
    # pipeline._bound_modal_throttling.)
    os.environ.setdefault("MODAL_MAX_THROTTLE_WAIT", "60")
    import modal
    return modal.Function.from_name(APP, name)


def _spawn(name: str, wait_s: float, *args: Any) -> Any:
    """Starts a call; a TimeoutError when Modal hasn't taken it (and the
    sound) within `wait_s`. Its client puts no end to that itself, and in
    the editor a thread of the server would hang with it."""
    box: dict[str, Any] = {}
    taken, given_up = threading.Event(), threading.Event()

    def ask() -> None:
        try:
            box["call"] = _function(name).spawn(*args)
        except Exception as e:
            box["error"] = e
        taken.set()
        if given_up.is_set() and "call" in box:
            with contextlib.suppress(Exception):
                box["call"].cancel()
    threading.Thread(target=ask, name="ears-spawn", daemon=True).start()
    try:
        if not taken.wait(wait_s):
            raise TimeoutError("Modal did not take the call")
    except BaseException:       # (also when our own container is stopped)
        given_up.set()
        raise
    if "error" in box:
        raise box["error"]
    return box["call"]


def _result(call: Any, wait_s: float) -> dict[str, Any]:
    """What `call` returns within `wait_s`; else it is called off."""
    try:
        return call.get(timeout=max(1.0, wait_s))
    except BaseException:       # (also when our own container is stopped)
        # With its machine: one that hangs in the model hears no cancel, and
        # would be paid for until its time is up (900 s).
        with contextlib.suppress(Exception):
            call.cancel(terminate_containers=True)
        raise


def _book(result: dict[str, Any]) -> dict[str, Any]:
    from backend import costs
    paid = result.pop("paid")
    costs.record_ears(paid["s"], paid["gpu"])
    return result


def _flac(audio_path: str) -> bytes:
    """The sound as Whisper hears it, 16 kHz mono, and nothing lost: an
    hour is about 60 MB. (Modal keeps arguments over 2 MB in its object
    storage by itself; it names no upper limit.)"""
    r = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", audio_path, "-vn",
         "-ac", "1", "-ar", "16000", "-sample_fmt", "s16", "-c:a", "flac",
         "-f", "flac", "pipe:1"],
        capture_output=True, timeout=300)
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError("ffmpeg could not write the sound (exit "
                           f"{r.returncode})")
    return r.stdout
