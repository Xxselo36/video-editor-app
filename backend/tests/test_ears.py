"""Who writes down what is said (backend/ears.py, CLEO_EARS): Groq, or our
own speech recognition at Modal (backend/modal_ears.py) with Groq as its
reserve. Modal is faked here; the GPU is measured by
.github/scripts/ears_service.py."""
from __future__ import annotations

import importlib.util
import io
import subprocess
import sys
import threading
import time
import types
import wave
from unittest import mock

import numpy as np
import pytest

import backend.main as M
from backend import (costs, ears, modal_analyze, pipeline, span_transcribe,
                     taskq, whisper_groq)
from backend.jobs import store
from conftest import REPO
from test_span_transcribe import _review_job, _span

GROQ = {"text": "by groq", "language": "de", "segments": []}
A10_S = 0.000275 + 4 * 0.0000131 + 8 * 0.00000222
L4_S = 0.000206 + 4 * 0.0000131 + 8 * 0.00000222


def _heard(gpu="A10", s=4.0, word="ours"):
    words = [{"word": word, "start": 0.7, "end": 1.0, "probability": 0.5}]
    return {"text": word, "language": "de", "paid": {"gpu": gpu, "s": s},
            "segments": [{"id": 0, "start": 0.7, "end": 1.0, "text": word,
                          "words": words}]}


class NotFoundError(Exception):
    pass


class FakeModal:
    """`wake` and `hear`: what a call without and with a sound returns, or
    raises (a TimeoutError: no answer in time)."""

    def __init__(self):
        self.wake = {"paid": {"gpu": "A10", "s": 25.0}}
        self.hear = _heard()
        self.deployed = True
        self.spawned: list[tuple] = []
        self.waited: list[float] = []
        self.cancelled = self.stopped = 0
        self.hold: threading.Event | None = None
        self.module = types.SimpleNamespace(
            Function=types.SimpleNamespace(from_name=self._function))

    def _function(self, app, name):
        return types.SimpleNamespace(
            spawn=lambda *args: self._spawn(app, name, args))

    def _spawn(self, app, name, args):
        if not self.deployed:
            raise NotFoundError("no such app")
        self.spawned.append((app, name, *args))
        answer = self.hear if args else self.wake

        def get(timeout):
            self.waited.append(timeout)
            if self.hold is not None:
                assert self.hold.wait(20)
            if isinstance(answer, BaseException):
                raise answer
            return dict(answer)

        def cancel(terminate_containers=False):
            self.cancelled += 1
            self.stopped += terminate_containers
        return types.SimpleNamespace(get=get, cancel=cancel)

    @property
    def names(self):
        return [(name, bool(args)) for _app, name, *args in self.spawned]


@pytest.fixture
def modal(monkeypatch):
    fake = FakeModal()
    monkeypatch.setitem(sys.modules, "modal", fake.module)
    return fake


@pytest.fixture
def own(modal, monkeypatch):
    monkeypatch.setenv("CLEO_EARS", "own")
    return modal


@pytest.fixture
def groq(monkeypatch):
    state = types.SimpleNamespace(calls=[], answer=GROQ)

    def fake(path, initial_prompt=None, initial_prompt_en=None):
        state.calls.append((path, initial_prompt, initial_prompt_en))
        if isinstance(state.answer, BaseException):
            raise state.answer
        return state.answer
    monkeypatch.setattr(whisper_groq, "transcribe_via_groq_multilang", fake)
    return state


@pytest.fixture
def audio(tmp_path):
    """Two seconds of a tone, in stereo at 44.1 kHz."""
    path = tmp_path / "a.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "sine=f=300:r=44100:d=2", "-ac", "2", str(path)],
                   check=True)
    return str(path)


# ── the switch ───────────────────────────────────────────────────────


@pytest.mark.parametrize("value", [None, "", "groq", "ours"])
def test_groq_unless_ours_is_switched_on(monkeypatch, modal, groq, value):
    """Off (or anything it doesn't know): what Groq says is the result, the
    very object, for the very arguments, and Modal is never asked."""
    if value is None:
        monkeypatch.delenv("CLEO_EARS", raising=False)
    else:
        monkeypatch.setenv("CLEO_EARS", value)
    listener = ears.Listener()
    listener.mezz_written(0.99)
    listener.mezz_in(0.0)
    with ears.listening(listener):
        assert ears.transcribe("a.wav", initial_prompt="p",
                               initial_prompt_en="e") is GROQ
    groq.answer = None                      # not configured: as ever
    assert ears.transcribe("a.wav") is None
    groq.answer = whisper_groq.GroqTranscriptionError("down")
    with pytest.raises(whisper_groq.GroqTranscriptionError):
        ears.transcribe("a.wav")
    assert groq.calls[0] == ("a.wav", "p", "e")
    assert modal.spawned == [] and listener._timer is None


@pytest.mark.parametrize("ears_env, ingest, who", [
    (None, "modal", "own"), ("", "modal", "own"), ("groq", "modal", "groq"),
    (None, "local", "groq"), (None, None, "groq"), ("own", None, "own")])
def test_ours_where_the_analyses_are_on_modal(monkeypatch, ears_env, ingest,
                                              who):
    """Unless CLEO_EARS says it. On a developer's machine: Groq."""
    for k, v in (("CLEO_EARS", ears_env), ("CLEO_EXECUTOR_INGEST", ingest)):
        monkeypatch.delenv(k, raising=False)
        if v is not None:
            monkeypatch.setenv(k, v)
    assert ears.engine() == who
    # The machine on Modal knows only what it is told.
    assert modal_analyze.forward_env()["CLEO_EARS"] == who


def test_the_setting_travels_with_each_analysis(monkeypatch):
    monkeypatch.setenv("CLEO_EARS", "own")
    env = modal_analyze.forward_env()
    assert env["CLEO_EARS"] == "own"
    monkeypatch.delenv("CLEO_EARS")
    modal_analyze.apply_env(env)
    assert ears.engine() == "own"
    modal_analyze.apply_env({})             # the next call on that machine
    assert ears.engine() == "groq"


def test_only_a_cost_test_names_its_own(monkeypatch):
    asked = {"style": "none", "_cost_test": True, "_ears": "own"}
    assert "_ears" not in M._clean_settings(asked, None)
    assert M._clean_settings(asked, None, admin_token=True)["_ears"] == "own"
    assert "_ears" not in M._clean_settings({**asked, "_ears": "x"}, None,
                                            admin_token=True)
    assert "_ears" not in M._clean_settings(
        {"_ears": "own"}, None, admin_token=True)
    monkeypatch.setenv("CLEO_EARS", "own")
    assert ears.engine("groq") == "groq" and ears.engine(None) == "own"


def test_groqs_hourly_budget_holds_only_groq_back(monkeypatch):
    assert taskq.groq_budget_s() == 160_000
    monkeypatch.setenv("CLEO_EARS", "own")
    assert taskq.groq_budget_s() == 0       # (0: no limit, leader.py)


# ── ours ─────────────────────────────────────────────────────────────


def _booked(job):
    return store.get(job.id).costs


def test_ours_answers(own, groq, audio):
    """A machine first, then the sound to it, in FLAC, with the analysis'
    prompt; nobody asks Groq, and the machine's seconds are booked, not the
    time waited."""
    own.hear = _heard("L4", 4.0)
    job = store.create(None, {})
    with costs.tracking(job.id, "analyze"):
        out = ears.transcribe(audio, initial_prompt="p",
                              initial_prompt_en="e")
    assert own.names == [("hear", False), ("hear", True)]
    app, _name, flac, language, prompt = own.spawned[1]
    assert (app, flac[:4], language, prompt) == ("cleocuts-ears", b"fLaC",
                                                 None, "p")
    # How sure the model is of a word stays with us: Groq doesn't say it, and
    # with it the editor would mark words and the analysis cut some.
    [segment] = out["segments"]
    assert segment["words"] == [{"word": "ours", "start": 0.7, "end": 1.0,
                                 "probability": 1.0}]
    assert (out["text"], out["language"]) == ("ours", "de")
    assert groq.calls == [] and own.cancelled == 0
    assert own.waited[0] <= ears.START_WAIT_S
    assert own.waited[1] == pytest.approx(ears.HEAR_WAIT_S + 2 / 8, abs=0.1)
    c = _booked(job)
    assert c["ears_s"] == pytest.approx(29.0)
    assert c["usd_ears"] == pytest.approx(25 * A10_S + 4 * L4_S)
    assert c["usd_total"] >= c["usd_ears"] and "ears_failed" not in c
    [row] = [r for r in store.spend_rows(0, include_tests=True)
             if r["job_id"] == job.id]
    assert row["usd_providers"] == pytest.approx(c["usd_ears"])


@pytest.mark.parametrize("language, prompt", [("de", "p"), ("en", "e")])
def test_the_language_the_uploader_named(own, groq, audio, language, prompt):
    own.hear = {**_heard(), "language": "nl"}
    with whisper_groq.spoken_language(language):
        out = ears.transcribe(audio, initial_prompt="p",
                              initial_prompt_en="e")
    assert own.spawned[1][3:] == (language, prompt)
    assert out["language"] == language


def test_silence_is_an_answer(own, groq, audio):
    own.hear = {"text": "", "segments": [], "language": "en",
                "paid": {"gpu": "A10", "s": 1.0}}
    assert ears.transcribe(audio)["segments"] == []
    assert groq.calls == []


@pytest.mark.parametrize("what", ["not deployed", "no machine", "late",
                                  "breaks", "no sound"])
def test_groq_steps_in(own, groq, audio, what, monkeypatch):
    if what == "not deployed":
        own.deployed = False
    elif what == "no machine":
        own.wake = TimeoutError()
    elif what == "late":
        own.hear = TimeoutError()
    elif what == "breaks":
        own.hear = RuntimeError("CUDA out of memory")
    else:
        monkeypatch.setattr(ears, "_flac", mock.Mock(side_effect=OSError))
    job = store.create(None, {})
    with costs.tracking(job.id, "analyze"):
        assert ears.transcribe(audio, "p", "e") is GROQ
    assert groq.calls == [(audio, "p", "e")]
    assert own.cancelled == (what in ("no machine", "late", "breaks"))
    assert own.stopped == own.cancelled     # (a machine that hangs, too)
    assert _booked(job)["ears_failed"] == 1
    [event] = store.events(0, kinds=("ears_failed",))
    assert event["data"] == {"stage": "analyze"}


@pytest.mark.parametrize("answer", [
    None, whisper_groq.GroqTranscriptionError("transcription_unavailable: x")])
def test_neither_is_the_error_an_analysis_waits_with(own, groq, audio, answer):
    """Groq's day is used up, or it has no key: the task waits in line, as
    for Groq alone (backend/worker.py: provider:groq)."""
    own.hear = RuntimeError("gone")
    groq.answer = answer
    with pytest.raises(whisper_groq.GroqTranscriptionError,
                       match="^transcription_unavailable"):
        ears.transcribe(audio)


def test_groqs_long_wait_is_not_ours(own, groq, audio):
    """Groq's requests of the day are used up, and ours failed just now:
    this video tries again in a minute, and no other one waits 15 minutes
    for Groq (a wait over 60 s opens the breaker for everybody)."""
    groq.answer = whisper_groq.GroqTranscriptionError("transcription_…")
    groq.answer.retry_after_s = 40_000.0
    own.hear = RuntimeError("gone")
    with pytest.raises(whisper_groq.GroqTranscriptionError) as e:
        ears.transcribe(audio)
    assert e.value.retry_after_s is None
    _b, opened = taskq.breaker_failure(taskq.Breaker("groq"), time.time(),
                                       retry_after_s=e.value.retry_after_s)
    assert not opened and taskq.provider_wait_s(0, None) == 60
    # Groq alone: its wait counts, as ever
    groq.answer.retry_after_s = 40_000.0
    with ears.listening(ears.Listener("groq")), \
            pytest.raises(whisper_groq.GroqTranscriptionError):
        ears.transcribe(audio)
    assert groq.answer.retry_after_s == 40_000.0


@pytest.mark.parametrize("words", [
    None, [{"word": "a", "start": float("nan"), "end": 1.0}],
    [{"word": "a", "start": 2.0, "end": 1.0}], [{"word": "a"}]])
def test_rubbish_is_no_transcript(own, groq, audio, words):
    own.hear = {**_heard(), "segments": [{"words": words}]}
    assert ears.transcribe(audio) is GROQ


@pytest.mark.parametrize("passage", [False, True])
def test_modal_that_says_nothing_holds_nobody_up(own, groq, audio, passage,
                                                 monkeypatch):
    """Not even spawn() comes back: Groq steps in all the same, and what
    Modal takes after all is called off."""
    monkeypatch.setattr(ears, "START_WAIT_S", 0.3)
    monkeypatch.setattr(ears, "PASSAGE_WAIT_S", 0.3)
    silent = threading.Event()
    spawn = own._spawn

    def never(*args):
        assert silent.wait(20)
        return spawn(*args)
    monkeypatch.setattr(own, "_spawn", never)
    listener = ears.Listener(passage=passage)
    listener.mezz_in(0.0)
    t0 = time.monotonic()
    with ears.listening(listener):
        assert ears.transcribe(audio) is GROQ
    assert time.monotonic() - t0 < 5 and own.cancelled == 0
    silent.set()
    _until(lambda: own.cancelled)


def test_our_own_container_is_stopped_so_is_the_call(own, groq, audio):
    class InputCancellation(BaseException):
        pass
    own.hear = InputCancellation()
    with pytest.raises(InputCancellation):
        ears.transcribe(audio)
    assert own.cancelled == 1 and groq.calls == []


def test_the_sound_is_whispers_and_nothing_is_lost(audio, service):
    x = service.sound(ears._flac(audio))
    assert x.dtype == np.float32 and len(x) == 32_000
    assert 0.05 < float(np.abs(x).max()) <= 1


# ── the machine is woken in time ─────────────────────────────────────


def _until(what, seconds=5.0):
    end = time.monotonic() + seconds
    while not what() and time.monotonic() < end:
        time.sleep(0.01)
    assert what()


def test_woken_when_the_sound_is_near_and_once(own):
    now = [100.0]
    with pytest.MonkeyPatch.context() as clock:
        clock.setattr(ears.time, "monotonic", lambda: now[0])
        listener = ears.Listener()
        listener.seconds = 240.0        # its sound: 4 s after the mezz
        listener.mezz_written(0.0)      # (nothing known yet)
        now[0] += 40
        listener.mezz_written(0.80)     # 10 s and 4 more
        assert listener._timer is None and own.spawned == []
        now[0] += 2
        listener.mezz_written(0.84)     # 8 s and 4 more
    _until(lambda: own.spawned)
    listener.mezz_written(0.9)
    listener.mezz_in(0.0)
    time.sleep(0.05)
    assert own.names == [("hear", False)]


def test_a_long_film_wakes_it_later_than_its_mezz(own):
    """An hour's sound takes half a minute to read: a machine woken with
    the finished mezz would be gone again."""
    listener = ears.Listener()
    listener.seconds = 3600.0
    listener.mezz_in(0.0)
    assert listener._timer.interval == pytest.approx(20.0)
    assert own.spawned == []
    listener.mezz_in(5.0)                           # a better estimate
    assert listener._timer.interval == pytest.approx(25.0)
    listener._timer.cancel()


def test_the_analysis_waits_for_the_machine_it_woke(own, groq, audio):
    """Never a second call while the first one loads the model: it would
    get a machine of its own."""
    own.hold = threading.Event()
    listener = ears.Listener()
    listener.mezz_in(0.0)
    _until(lambda: own.spawned)
    out = []

    def analysis():
        with ears.listening(listener):
            out.append(ears.transcribe(audio))
    t = threading.Thread(target=analysis)
    t.start()
    _until(lambda: own.waited)
    time.sleep(0.1)
    assert own.names == [("hear", False)]
    own.hold.set()
    t.join(20)
    assert own.names == [("hear", False), ("hear", True)]
    assert out[0]["text"] == "ours"


@pytest.mark.parametrize("engine", ["groq", "own"])
def test_an_upload_from_the_mezz_to_the_words(own, groq, tmp_path, monkeypatch,
                                              engine):
    """The whole analysis of a film of 6 s: a cost test's own engine, and
    the words it heard in the project."""
    monkeypatch.setattr(pipeline, "_ffmpeg_cuts_preview",
                        lambda *a, **k: None)
    film = tmp_path / "film.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc=s=180x320:r=30:d=6", "-f", "lavfi", "-i",
                    "sine=f=300:d=6", "-c:v", "libx264", "-preset",
                    "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    "-shortest", str(film)], check=True)

    def heard(word):
        words = [{"word": f"{word}{i}", "start": 0.5 + i, "end": 1.2 + i,
                  "probability": 0.9} for i in range(5)]
        return {"text": word, "language": "de", "segments": [
            {"id": 0, "start": 0.5, "end": 5.2, "text": word,
             "words": words}]}
    own.hear = {**heard("own"), "paid": {"gpu": "A10", "s": 1.0}}
    groq.answer = heard("groq")
    res = pipeline.analyze_only(str(film), str(tmp_path / "ws"),
                                {"_ears": engine, "style": "none"})
    assert [w["text"] for w in res["doc"]["words"]] == [
        f"{engine}{i}" for i in range(5)]
    assert own.names == ([("hear", False), ("hear", True)]
                         if engine == "own" else [])
    assert len(groq.calls) == (engine == "groq")


# ── a passage in the editor ──────────────────────────────────────────


@pytest.fixture
def passages(monkeypatch):
    def extract(source, start, duration, out):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                        "sine=f=300:r=16000:d=1", out], check=True)
    monkeypatch.setattr(span_transcribe, "extract_audio", extract)
    M._SPAN_RATE._events.clear()
    M._SPAN_BLIND._events.clear()


def _texts(r):
    assert r.status_code == 200, r.text
    return [w["text"] for w in r.json()["words"]]


def _groq_left(left):
    store.record_event("groq_quota", None, {"limit": 100, "left": left})


def test_a_passage_has_an_entry_of_its_own(client, own, groq, passages):
    """At once (its machine isn't woken first), at most a minute, and
    whatever Groq has left of the day."""
    _groq_left(0)
    job = _review_job()
    assert _texts(_span(client, job.id)) == ["ours"]
    assert own.names == [("hear_now", True)]
    assert own.waited == [pytest.approx(60.0, abs=1)]
    assert groq.calls == [] and _booked(job)["ears_s"] == 4.0


def test_groq_steps_in_for_a_passage_while_it_has_enough(client, own, groq,
                                                         passages):
    own.hear = TimeoutError()
    groq.answer = _heard(word="groqs")
    _groq_left(80)
    assert _texts(_span(client, _review_job().id)) == ["groqs"]
    _groq_left(20)                          # the analyses' share
    r = _span(client, _review_job().id)
    assert r.status_code == 503 and int(r.headers["retry-after"]) > 60
    assert r.json()["code"] == "transcription_unavailable"
    assert len(groq.calls) == 1
    groq.answer = whisper_groq.GroqTranscriptionError("down")
    _groq_left(80)
    assert _span(client, _review_job().id).status_code == 502
    # each of ours that failed is told, whatever came of it
    assert [e["data"] for e in store.events(0, kinds=("ears_failed",))
            ] == [{"stage": "span"}] * 3


def test_so_many_passages_at_once(client, own, groq, passages):
    for _ in range(ears.PASSAGES_AT_ONCE):
        assert M._OWN_SPANS.acquire(blocking=False)
    try:
        r = _span(client, _review_job().id)
        assert r.status_code == 503 and r.headers["retry-after"] == "10"
        assert own.spawned == [] and groq.calls == []
    finally:
        for _ in range(ears.PASSAGES_AT_ONCE):
            M._OWN_SPANS.release()
    own.hear = RuntimeError("gone")         # a failed one gives its place back
    groq.answer = _heard()
    for _ in range(ears.PASSAGES_AT_ONCE + 1):
        _groq_left(90)
        assert _span(client, _review_job().id).status_code == 200


def test_a_number_a_day_stays(client, own, groq, passages, auth_on, bearer,
                              monkeypatch):
    monkeypatch.setattr(span_transcribe, "PER_DAY", 1)
    codes = [_span(client, _review_job("user_a").id,
                   headers=bearer("user_a")).status_code for _ in range(2)]
    assert codes == [200, 429]


# ── what the owner is told ───────────────────────────────────────────


@pytest.fixture
def alerts(monkeypatch):
    from backend import pg_backup, provider_keys
    monkeypatch.setattr(pg_backup, "stale", lambda now=None: False)
    keys = {"anthropic": "ok", "groq": "ok"}
    monkeypatch.setattr(provider_keys, "states", lambda wait=False: keys)
    return types.SimpleNamespace(keys=keys, now=M.status_alerts)


def test_groqs_warnings_only_while_groq_works(alerts, monkeypatch):
    alerts.keys["groq"] = "rejected"
    _groq_left(5)
    store.record_event("ears_failed", None, {"stage": "analyze"},
                       at=time.time() - 7 * 3600)
    assert alerts.now() == ["groq_key", "groq_low"]
    monkeypatch.setenv("CLEO_EARS", "own")
    # Few requests left: nobody needs them. A refused key: there is no
    # reserve. No key: the owner wants none.
    assert alerts.now() == ["groq_key"]
    alerts.keys["groq"] = "missing"
    assert alerts.now() == []
    store.record_event("ears_failed", None, {"stage": "analyze"},
                       at=time.time() - 5 * 3600)
    assert alerts.now() == ["groq_key", "groq_low", "ears_failed"]
    monkeypatch.setenv("CLEO_EARS", "groq")     # (a cost test's failure)
    assert alerts.now() == ["groq_key", "groq_low"]


# ── the service (backend/modal_ears.py) ──────────────────────────────


class Words(list):
    """faster-whisper's words: a namespace each."""

    def __init__(self, *words):
        super().__init__(types.SimpleNamespace(
            word=w, start=np.float64(a), end=np.float64(b),
            probability=np.float32(p)) for w, a, b, p in words)


@pytest.fixture
def service(monkeypatch):
    """backend/modal_ears.py with a model that hears `found`, and the word
    times' own part (backend/word_times.py) moving everything by 0.1 s."""
    fake = mock.MagicMock()
    fake.App.return_value.function = lambda **kw: lambda f: f
    fake.concurrent = lambda **kw: lambda f: f
    monkeypatch.setitem(sys.modules, "modal", fake)
    spec = importlib.util.spec_from_file_location(
        "modal_ears_t", REPO / "backend" / "modal_ears.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    times = types.ModuleType("backend.word_times")
    times.settle = lambda words, audio: [
        {**w, "start": w["start"] + 0.1, "end": w["end"] + 0.1} for w in words]
    times.unheard = lambda words, audio: []
    monkeypatch.setitem(sys.modules, "backend.word_times", times)
    monkeypatch.setattr("backend.word_times", times, raising=False)
    mod.times = times
    mod.asked = []
    mod.found, mod.language = [], "fr"

    def transcribe(audio, **kw):
        mod.asked.append((audio, kw))
        return iter(mod.found), types.SimpleNamespace(
            language=kw["language"] or mod.language)
    monkeypatch.setattr(mod, "_model", lambda: types.SimpleNamespace(
        transcribe=transcribe))
    monkeypatch.setattr(mod, "_gpu", lambda: "A10")
    return mod


def _segment(text, words, nobody=0.01, circles=1.2):
    return types.SimpleNamespace(
        text=text, words=words, avg_logprob=np.float32(-0.1),
        compression_ratio=circles, no_speech_prob=nobody)


def _flac(seconds=1.0):
    pcm = np.zeros(int(16_000 * seconds), "<i2").tobytes()
    wav = io.BytesIO()
    with wave.open(wav, "wb") as w:
        w.setparams((1, 2, 16_000, 0, "NONE", ""))
        w.writeframes(pcm)
    return subprocess.run(
        ["ffmpeg", "-v", "error", "-i", "pipe:0", "-f", "flac", "pipe:1"],
        input=wav.getvalue(), capture_output=True, check=True).stdout


def test_what_the_model_skipped_is_heard_once_more(service, monkeypatch):
    first = [_segment(" Eins. Vier.", Words((" Eins.", 0.0, 0.5, 0.9),
                                            (" Vier.", 9.0, 9.5, 0.9))),
             _segment(" Ende.", Words((" Ende.", 14.0, 14.5, 0.9)))]
    again = [_segment(" Zwei und drei.", Words(
                 (" Zwei", 3.0, 3.5, 0.9), (" und", 3.5, 3.7, 0.9),
                 (" drei.", 3.7, 4.0, 0.9))),
             _segment(" Äh, äh, äh.", Words((" Äh,", 11.0, 11.1, 0.9)), 0.94)]
    asked = []

    def transcribe(audio, **kw):
        asked.append(kw)
        return (iter(again if "clip_timestamps" in kw else first),
                types.SimpleNamespace(language="de"))
    monkeypatch.setattr(service, "_model", lambda: types.SimpleNamespace(
        transcribe=transcribe))
    monkeypatch.setattr(service.times, "unheard", lambda words, audio: [
        (w["end"], w["end"] + 5) for w in words[:2]])
    monkeypatch.setattr(service, "voices", lambda audio, passages: [
        {"start": a + 1, "end": b} for a, b in passages])
    out = service.hear(_flac(), None, "prompt")
    assert [[w["word"] for w in s["words"]] for s in out["segments"]] == [
        ["Eins."], ["Zwei", "und", "drei."], ["Vier."], ["Ende."]]
    assert out["text"] == "Eins. Zwei und drei. Vier. Ende."
    assert [s["id"] for s in out["segments"]] == [0, 1, 2, 3]
    one, two = asked
    assert two["clip_timestamps"] == [{"start": 1.5, "end": 5.5},
                                      {"start": 10.5, "end": 14.5}]
    assert two["language"] == "de"
    assert {k: v for k, v in two.items()
            if k not in ("clip_timestamps", "language")} == {
        k: v for k, v in one.items()
        if k not in ("vad_parameters", "language",
                     "language_detection_segments",
                     "language_detection_threshold")}


def _spoken(text, start, **kw):
    """`text` as one segment, two words a second."""
    return _segment(" " + text, Words(*(
        (" " + w, start + i / 2, start + i / 2 + 0.4, 0.9)
        for i, w in enumerate(text.split()))), **kw)


def test_a_second_look_adds_only_what_was_not_there(service):
    """In a recording with breaths before the sentences, the first look put
    "beliebtere Option" two seconds off: its sound seemed to have no words,
    and the second look wrote 100 times "äh" into the sentence, which then
    was cut to pieces."""
    found = [_spoken("Cleo keep.", 1), _spoken("Eine immer beliebtere", 5),
             _spoken("Option für Menschen, die planen", 10)]
    new = _spoken("Ein Jahr Auszeit", 3)
    command = _spoken("Cleo cut.", 2)       # (one word of it is near)
    twice = _spoken("Option für Menschen, die planen", 14)  # (said again)
    assert service._new(found, [
        command, new, twice,
        _spoken("Äh, " * 20, 7, nobody=0.56, circles=20.3),     # circles
        _spoken("Äh, äh.", 7, nobody=0.94),                     # nobody
        _spoken("beliebtere Option für", 8),                    # there
        _spoken("option", 8.5),
        _spoken("Please.", 1.4),                # (half a word)
        _spoken("Option für Menschen, die planen", 8),
        _segment("", None)]) == [command, new, twice]


def test_the_transcript_has_the_shape_of_groqs(service):
    service.found = [
        _segment(" L'Afrique, 80%.", Words(
            (" L", 0.0, 0.2, 0.9), ("'Afrique,", 0.2, 0.6, 0.6),
            (" 80", 0.8, 0.9, 1.0), ("%.", 0.9, 1.0, 0.4))),
        _segment("", None),
        _segment(" Oui.", Words((" Oui.", 2.0, 2.4, 0.8)))]
    out = service.hear(_flac(), None, "prompt")
    paid = out.pop("paid")
    assert paid["gpu"] == "A10"
    assert out["language"] == "fr" and out["text"] == "L'Afrique, 80%. Oui."
    assert [(s["id"], s["start"], s["end"], s["text"])
            for s in out["segments"]] == [
        (0, pytest.approx(0.1), pytest.approx(1.1), " L'Afrique, 80%."),
        (1, pytest.approx(2.1), pytest.approx(2.5), " Oui.")]
    words = [w for s in out["segments"] for w in s["words"]]
    assert [w["word"] for w in words] == ["L'Afrique,", "80%.", "Oui."]
    assert [round(w["probability"], 2) for w in words] == [0.75, 0.7, 0.8]
    assert [round(w["end"], 2) for w in words] == [0.7, 1.1, 2.5]
    assert all(type(w[k]) is float for w in words
               for k in ("start", "end", "probability"))
    assert set(out["segments"][0]) >= {
        "seek", "tokens", "avg_logprob", "compression_ratio",
        "no_speech_prob"}
    [(audio, kw)] = service.asked
    assert audio.dtype == np.float32 and len(audio) == 16_000
    assert kw["initial_prompt"] == "prompt" and kw["language"] is None
    # (the way that was measured, and the language of more than the start)
    assert (kw["batch_size"], kw["beam_size"], kw["without_timestamps"],
            kw["vad_parameters"]) == (8, 5, False, {
                "min_silence_duration_ms": 500, "speech_pad_ms": 200})
    assert kw["language_detection_segments"] == 5
    assert kw["language_detection_threshold"] == 1.0


def test_where_words_have_no_spaces_they_stay_apart(service):
    service.found = [_segment("今日は", Words(("今日", 0.0, 0.2, 0.9),
                                           ("は", 0.2, 0.3, 0.9)))]
    out = service.hear(_flac(), "ja")
    assert [w["word"] for w in out["segments"][0]["words"]] == ["今日", "は"]


def test_a_word_lost_on_the_way_is_a_failure(service):
    """Groq steps in then, instead of words at other words' times."""
    service.found = [_segment(" a b", Words((" a", 0, 1, 1), (" b", 1, 2, 1)))]
    service.times.settle = lambda words, audio: words[:1]
    with pytest.raises(RuntimeError):
        service.hear(_flac())
    service.found = []              # (nothing said: nothing to settle)
    service.times.settle = None
    assert service.hear(_flac())["segments"] == []


def test_a_machines_calls_pay_for_all_of_it(service, monkeypatch):
    """The start and the idle time after the last call go to the first one,
    the time between two calls to the second."""
    now = [service._BORN]
    monkeypatch.setattr(service.time, "monotonic", lambda: now[0])
    now[0] += 3
    assert service.hear() == {"paid": {"gpu": "A10", "s": 5 + 3 + 15}}
    now[0] += 8.5
    assert service.hear(_flac())["paid"]["s"] == 8.5
    now[0] += 2
    assert service.hear(_flac())["paid"]["s"] == 2


def test_not_more_gpus_than_the_workspace_has():
    text = (REPO / "backend" / "modal_ears.py").read_text()
    import re
    assert sum(map(int, re.findall(r"max_containers=(\d+)", text))) == 10


def test_every_spoken_language_is_one_the_model_knows():
    codes = pytest.importorskip("faster_whisper.tokenizer")._LANGUAGE_CODES
    assert set(whisper_groq.SPOKEN_LANGUAGES) <= set(codes)


def test_deployed_after_the_render_app():
    yaml = pytest.importorskip("yaml")
    steps = yaml.safe_load((REPO / ".github" / "workflows" /
                            "modal-deploy.yml").read_text())["jobs"]["deploy"][
                                "steps"]
    runs = [str(s.get("run", "")) for s in steps]
    [render] = [i for i, r in enumerate(runs)
                if "modal deploy backend/modal_render.py" in r]
    [own] = [i for i, r in enumerate(runs)
             if "modal deploy backend/modal_ears.py" in r]
    assert own > render
    assert steps[own]["if"] == steps[render]["if"]


# ── the tool that proves the deployed one ────────────────────────────


def test_the_comparison_asks_the_service_as_a_video_does(own, monkeypatch,
                                                         capsys):
    """"Compare AI models", steps "ears --service": through backend/ears.py,
    in a container without OpenCV, and a failure of ours is not hidden by
    Groq."""
    monkeypatch.syspath_prepend(str(REPO / ".github" / "scripts"))
    fake = mock.MagicMock()
    fake.App.return_value.function = lambda **kw: lambda f: f
    fake.App.return_value.local_entrypoint = lambda **kw: lambda f: f
    fake.Function = own.module.Function
    monkeypatch.setitem(sys.modules, "modal", fake)
    monkeypatch.setitem(sys.modules, "backend.pipeline", None)
    spec = importlib.util.spec_from_file_location(
        "ears_compare_modal_t",
        REPO / ".github" / "scripts" / "ears_compare_modal.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    import ears_compare
    rec = {"name": "en-people", "lang": "en", "minutes": 0.05, "heard": {},
           "said": [{"kind": "speech", "text": "ours", "start": 0.7,
                     "end": 1.0}],
           "audio": ears_compare.wav_bytes(np.zeros(48_000, np.float32))}
    assert [w["word"] for w in tool.ask_service(rec)] == ["ours"]
    assert own.names == [("hear", False), ("hear", True), ("hear_now", True),
                         ("hear_now", True)]
    assert own.spawned[1][4] == ears_compare.PROMPT
    out = capsys.readouterr().out
    assert "service" in out and "wrong % 0.0" in out
    assert "paid: 29 s and 8 s of a GPU" in out
    own.hear = TimeoutError()
    with pytest.raises(TimeoutError):
        tool.ask_service(rec)
