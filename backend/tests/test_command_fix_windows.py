"""Web launch P1: the voice-command fix (llm.correct_voice_commands) on
long transcripts. It sent every word in one call with a 30 s timeout and
max_tokens 800: on a 60-minute take (~9,000 words) the call timed out or
its answer was cut, and every "Cleo cut / keep" correction was lost
without a word. Now a transcript goes out in overlapping windows of at
most _COMMAND_FIX_WINDOW words (up to ten minutes of speech is one), each
correction counted once (by the window that owns its first word), a
failing window costing only its own words, at most
_COMMAND_FIX_MAX_WINDOWS calls and nothing started after
_COMMAND_FIX_BUDGET_S.

The model reads numbered lines, a sentence each, and names the line, the
words it heard there and the command (llm._command_lines, _where_heard):
an index for every word took seven times as many tokens."""
from __future__ import annotations

import copy
import hashlib
import json
import random
import threading
import types

import pytest

from backend import costs, llm

N60 = 9000            # words of a 60-minute take (8,900 measured)


class _Resp:
    def __init__(self, text, stop_reason="end_turn"):
        self.content = [types.SimpleNamespace(type="text", text=text)]
        self.usage = types.SimpleNamespace(input_tokens=1000, output_tokens=50)
        self.stop_reason = stop_reason


class APITimeoutError(Exception):
    """Same class name as anthropic.APITimeoutError (llm.classify_error)."""


def _transcript(words):
    return {"segments": [{"words": [
        {"word": w, "start": round(i * 0.4, 2), "end": round(i * 0.4 + 0.3, 2)}
        for i, w in enumerate(words)]}]}


def _words(tr):
    return [w for seg in tr["segments"] for w in seg["words"]]


# Whisper's mishearings of a command (two tokens) and what they were.
MISHEARD = {("clear", "finish."): "cleo finish", ("klio", "kip."): "cleo keep",
            ("kleo", "kutt."): "cleo cut"}
PAIRS = list(MISHEARD)


def _long(n, at):
    """`n` words of speech with a misheard command (two tokens) at each
    index in `at`."""
    words = [f"wort{i}" for i in range(n)]
    for k, i in enumerate(at):
        words[i], words[i + 1] = PAIRS[k % len(PAIRS)]
    return words


def _read(content):
    """The lines as the model gets them, as words with their index and the
    line they stand in."""
    out = []
    for text in content.split("\n"):
        line, words = text.split(": ", 1)
        out += [{"i": int(line) + k, "w": w, "line": int(line)}
                for k, w in enumerate(words.split(" "))]
    return out


def _says(tokens, i, n, command):
    """The model's correction of the `n` words from index `i` on."""
    said = [t for t in tokens if i <= t["i"] < i + n]
    return {"line": said[0]["line"],
            "heard": " ".join(t["w"] for t in said), "command": command}


class Model:
    """A stand-in for the model: finds every misheard command whose two
    tokens it was shown and answers it with the line it was given.
    `fail` / `answer`: per call number (from 0, in window order)."""

    def __init__(self):
        self.calls: list[dict] = []
        self.lock = threading.Lock()
        self.fail: dict[int, BaseException] = {}
        self.answer: dict[int, object] = {}
        self.plan: list = []          # llm._command_windows of the run

    def create(self, **kw):
        tokens = _read(kw["messages"][0]["content"])
        with self.lock:
            self.calls.append({"tokens": tokens, "system": kw["system"],
                               "max_tokens": kw["max_tokens"],
                               "model": kw["model"]})
        # the window's number, by its first token (calls run in parallel)
        k = [w.lo for w in self.plan].index(tokens[0]["i"])
        if k in self.fail:
            raise self.fail[k]
        if k in self.answer:
            out = self.answer[k]
            return out(tokens) if callable(out) else out
        return _Resp(json.dumps({"corrections": self.find(tokens)}))

    @staticmethod
    def find(tokens):
        return [_says(tokens, a["i"], 2, MISHEARD[key].split()[1])
                for a, b in zip(tokens, tokens[1:])
                if (key := (a["w"].lower(), b["w"].lower())) in MISHEARD]


@pytest.fixture
def model(monkeypatch):
    m = Model()
    monkeypatch.setattr(llm, "_client",
                        lambda: types.SimpleNamespace(messages=m))
    return m


def _run(model, words, **kw):
    model.plan = llm._command_windows(len(words))
    tr = _transcript(words)
    out = llm.correct_voice_commands(tr, language="de", **kw)
    assert out is tr
    return tr


# ── the windows ──────────────────────────────────────────────────────


@pytest.mark.parametrize("n,windows", [
    (1, 1), (1499, 1), (1500, 1), (1501, 2), (3000, 2), (3001, 3), (4500, 3),
    (6000, 4), (7500, 5), (7501, 6), (N60, 6),
    (24_000, 16), (24_001, 16), (40_000, 16)])
def test_the_window_plan(n, windows):
    plan = llm._command_windows(n)
    assert len(plan) == windows
    if windows == 1:
        assert plan == [llm._Window(0, n, 0, n)]
        return
    # the own parts tile the transcript from 0 (up to the window cap),
    # none larger than a window; every window sees the overlap around
    # its part and never more than a window + both overlaps
    assert plan[0].own_lo == 0
    for a, b in zip(plan, plan[1:]):
        assert a.own_hi == b.own_lo
    covered = plan[-1].own_hi
    assert covered == min(n, llm._COMMAND_FIX_WINDOW * 16)
    for w in plan:
        assert 0 < w.own_hi - w.own_lo <= llm._COMMAND_FIX_WINDOW
        assert w.lo == max(0, w.own_lo - llm._COMMAND_FIX_OVERLAP)
        assert w.hi == min(n, w.own_hi + llm._COMMAND_FIX_OVERLAP)
        assert w.hi - w.lo <= llm._COMMAND_FIX_WINDOW + 2 * llm._COMMAND_FIX_OVERLAP
    if n <= llm._COMMAND_FIX_WINDOW * 16:
        # equal parts (a full window and a scrap would leave the scrap
        # little to read): 7,501 words are 6 × 1,251 (the last 1,246),
        # not 5 × 1,500 + 1
        sizes = [w.own_hi - w.own_lo for w in plan]
        assert max(sizes) - min(sizes) < len(plan)


@pytest.mark.parametrize("n", [40, 750, 1500])
def test_up_to_ten_minutes_of_speech_are_one_call(model, n):
    """One call with every word, and no word about parts."""
    words = _long(n, [10, n // 2, n - 2])
    tr = _run(model, words)
    [call] = model.calls
    assert [t["i"] for t in call["tokens"]] == list(range(n))
    assert call["system"] == llm._command_fix_system("Cleo", "de")
    assert "this part holds" not in call["system"]
    assert sorted(c["range"][0] for c in tr["_command_corrections"]) == [
        10, n // 2, n - 2]


def test_a_60_minute_take_goes_out_in_windows(model):
    words = _long(N60, [10, 4000, 8990])
    _run(model, words)
    assert len(model.calls) == 6
    assert max(len(c["tokens"]) for c in model.calls) <= 1580
    # every call: the same model and output cap, global indices
    for c in sorted(model.calls, key=lambda c: c["tokens"][0]["i"]):
        assert c["model"] == llm._MODEL_COMMAND_FIX
        assert c["max_tokens"] == llm._MAX_TOKENS_COMMAND_FIX + 4000
        ids = [t["i"] for t in c["tokens"]]
        assert ids == list(range(ids[0], ids[-1] + 1))
        # told where it is in the video
        assert (f"this part holds words {ids[0]} to {ids[-1]} of {N60}"
                in c["system"])
        assert c["system"].startswith(
            "You correct misheard voice commands in a video transcript.")


# ── corrections: all of them, once ───────────────────────────────────


def test_every_command_of_a_long_take_is_corrected_once(model, capsys):
    plan = llm._command_windows(N60)
    # one at the very start and end, one in each window, and one on
    # every seam (its two tokens in two windows' own parts)
    at = [0, N60 - 2] + [w.own_lo + 700 for w in plan] + \
        [w.own_hi - 1 for w in plan[:-1]]
    tr = _run(model, _long(N60, at))
    words = _words(tr)
    applied = tr["_command_corrections"]
    assert sorted(c["range"][0] for c in applied) == sorted(at)
    for k, i in enumerate(at):
        want = MISHEARD[PAIRS[k % len(PAIRS)]].split()
        assert [words[i]["word"], words[i + 1]["word"]] == want
        assert words[i]["cmd_fix"] and words[i + 1]["cmd_fix"]
    assert sum(1 for w in words if w.get("cmd_fix")) == 2 * len(at)
    out = capsys.readouterr().out
    assert f"[cmd-fix] {N60} tokens in 6 windows" in out
    assert f"[cmd-fix] applied {len(at)} correction(s)" in out


def test_a_seam_command_counts_for_the_window_that_owns_its_first_word(
        model, capsys):
    """Both windows see a command said across their seam; the second
    one's correction of it (other boundaries, other words) never lands
    on tokens the first one corrected, and a window's answer about
    words it doesn't own or didn't see is ignored."""
    plan = llm._command_windows(7501)
    seam = plan[0].own_hi
    words = _long(7501, [seam - 1])
    model.plan = plan

    def second(tokens):
        beyond = _says(tokens, plan[1].hi - 1, 1, "go")
        return _Resp(json.dumps({"corrections": [
            # the same command, read one token later: overlaps the first
            # window's correction
            _says(tokens, seam, 2, "cut"),
            # first word in the first window's part (only seen as overlap)
            _says(tokens, seam - 3, 2, "start"),
            # a word this window didn't see
            {**beyond, "heard": beyond["heard"] + f" wort{plan[1].hi}"},
        ]}))
    model.answer[1] = second
    tr = _transcript(words)
    llm.correct_voice_commands(tr, language="de")
    got = _words(tr)
    assert [got[seam - 1]["word"], got[seam]["word"]] == ["cleo", "finish"]
    assert got[seam + 1]["word"] == f"wort{seam + 1}"
    assert got[seam - 3]["word"] == f"wort{seam - 3}"
    assert got[plan[1].hi - 1]["word"] == f"wort{plan[1].hi - 1}"
    assert [c["range"] for c in tr["_command_corrections"]] == [
        [seam - 1, seam]]
    assert "[cmd-fix] 1 correction(s) at a seam left to the window before" \
        in capsys.readouterr().out


def test_a_command_at_the_very_edge_of_a_window_is_seen_whole(model):
    """The last word of a window's own part starts a command whose
    second word only the overlap shows: corrected."""
    plan = llm._command_windows(N60)
    at = [w.own_hi - 1 for w in plan[:-1]]
    tr = _run(model, _long(N60, at))
    assert sorted(c["range"] for c in tr["_command_corrections"]) == [
        [i, i + 1] for i in at]


# ── a window that fails costs only its own words ─────────────────────


def test_a_window_that_times_out_leaves_only_its_own_words(model, capsys):
    plan = llm._command_windows(N60)
    at = [w.own_lo + 100 for w in plan]
    model.fail[2] = APITimeoutError("timed out")
    bucket: dict[str, float] = {}
    with llm.observing(llm.Observer()) as obs, costs.collecting(bucket):
        tr = _run(model, _long(N60, at))
    got = sorted(c["range"][0] for c in tr["_command_corrections"])
    assert got == [i for k, i in enumerate(at) if k != 2]
    assert _words(tr)[at[2]]["word"] == PAIRS[2][0]           # as heard
    # reported like a failed call always was (the caller's observer,
    # from the window's own thread), the others' usage counted
    assert obs.warnings() == ["llm_skipped:command_fix"]
    assert bucket["claude_tokens_in"] == 5 * 1000
    assert ("[llm] command-fix call failed: APITimeoutError (9 chars) "
            "status=- kind=unavailable") in capsys.readouterr().out


@pytest.mark.parametrize("bad", [
    _Resp("Sorry, I can't tell."), _Resp(""), _Resp('{"corrections": "none"}'),
    _Resp('{"corrections": 5}'), _Resp('{"fixes": []}'),
    _Resp('{"corrections": [null, 3, "x", {"line": "a", "heard": "b", '
          '"command": "cut"}, {"command": ["cut"]}, {"line": 1}]}'),
], ids=["prose", "empty", "string", "number", "other-key", "junk-entries"])
def test_a_window_answering_junk_costs_only_its_own_words(model, bad):
    plan = llm._command_windows(N60)
    at = [w.own_lo + 100 for w in plan]
    model.answer[4] = bad
    tr = _run(model, _long(N60, at))
    got = sorted(c["range"][0] for c in tr["_command_corrections"])
    assert got == [i for k, i in enumerate(at) if k != 4]


def test_every_window_failing_leaves_the_transcript_alone(model):
    plan = llm._command_windows(N60)
    for k in range(len(plan)):
        model.fail[k] = APITimeoutError("timed out")
    words = _long(N60, [w.own_lo + 5 for w in plan])
    tr = _run(model, words)
    assert "_command_corrections" not in tr
    assert [w["word"] for w in _words(tr)] == words


# ── an answer cut at max_tokens ──────────────────────────────────────


def _cut(corrections, keep_chars):
    text = json.dumps({"corrections": corrections})
    return _Resp(text[:keep_chars], stop_reason="max_tokens")


def test_an_answer_cut_at_max_tokens_keeps_its_complete_corrections(model,
                                                                     capsys):
    plan = llm._command_windows(N60)
    lo = plan[1].own_lo
    at = [lo + 10, lo + 20, lo + 30]
    model.plan = plan
    words = _long(N60, at)
    seen = [{"i": i, "w": words[i], "line": lo + (i - lo) // 20 * 20}
            for i in range(plan[1].lo, plan[1].hi)]
    # (the lines begin where the window does, 40 words before its own part)
    full = [{**_says(seen, i, 2, "keep"),
             "line": plan[1].lo + (i - plan[1].lo) // 20 * 20} for i in at]
    text = json.dumps({"corrections": full})
    cut_at = text.rindex('{"line"') + 25                       # in the 3rd
    model.answer[1] = _cut(full, cut_at)
    bucket: dict[str, float] = {}
    tr = _transcript(words)
    with costs.collecting(bucket):
        llm.correct_voice_commands(tr, language="de")
    assert [c["range"][0] for c in tr["_command_corrections"]] == at[:2]
    assert bucket["llm_truncated:command_fix"] == 1
    assert ("command-fix answer cut at max_tokens (1580 tokens): 2 complete "
            "correction(s) kept") in capsys.readouterr().out


@pytest.mark.parametrize("keep,applied", [
    (5, []),                     # cut before the list
    (40, []),                    # cut inside the first correction
    (None, [[3, 4], [7, 8]]),    # whole list, closing brackets cut
])
def test_a_short_transcripts_answer_cut_at_max_tokens(model, keep, applied):
    """One window: what was complete before the cut still counts (it
    used to be lost with the rest)."""
    words = _long(40, [3, 7])
    full = Model.find(_read(llm._command_lines(
        [{"i": i, "w": w} for i, w in enumerate(words)])))
    text = json.dumps({"corrections": full})
    model.answer[0] = _Resp(text[:keep] if keep else text[:-2],
                            stop_reason="max_tokens")
    tr = _run(model, words)
    assert [c["range"] for c in tr.get("_command_corrections", [])] == applied


# ── bounded cost and time ────────────────────────────────────────────


def test_at_most_max_windows_calls(model, capsys):
    n = 40_000
    last = llm._COMMAND_FIX_WINDOW * llm._COMMAND_FIX_MAX_WINDOWS
    tr = _run(model, _long(n, [100, last - 2, last + 500]))
    assert len(model.calls) == llm._COMMAND_FIX_MAX_WINDOWS == 16
    # the words after the last window keep what Whisper heard
    assert [c["range"][0] for c in tr["_command_corrections"]] == [
        100, last - 2]
    assert f"[cmd-fix] tokens {last} to {n - 1} left out" in \
        capsys.readouterr().out


def test_windows_not_started_within_the_budget_are_left_out(model,
                                                            monkeypatch,
                                                            capsys):
    """The first batch runs; once the clock is past the budget no window
    starts — the step ends within the budget plus one call."""
    now = {"t": 1000.0}
    monkeypatch.setattr(llm, "_clock", lambda: now["t"])
    plan = llm._command_windows(N60)
    model.plan = plan
    first_batch = threading.Barrier(llm._COMMAND_FIX_PARALLEL)
    real_create = model.create

    def create(**kw):
        out = real_create(**kw)
        first_batch.wait(5)                  # the four run together …
        now["t"] = 1000.0 + llm._COMMAND_FIX_BUDGET_S + 1   # … slowly
        return out
    model_ns = types.SimpleNamespace(create=create)
    monkeypatch.setattr(llm, "_client",
                        lambda: types.SimpleNamespace(messages=model_ns))
    at = [w.own_lo + 100 for w in plan]
    bucket: dict[str, float] = {}
    with llm.observing(llm.Observer()) as obs, costs.collecting(bucket):
        tr = _transcript(_long(N60, at))
        llm.correct_voice_commands(tr, language="de")
    assert len(model.calls) == llm._COMMAND_FIX_PARALLEL == 4
    assert sorted(c["range"][0] for c in tr["_command_corrections"]) == at[:4]
    assert obs.warnings() == ["llm_skipped:command_fix"]
    assert bucket["llm_partial:command_fix"] == 1
    assert "[cmd-fix] 2 of 6 windows left out: not started within 150 s" in \
        capsys.readouterr().out


def test_windows_run_in_parallel_and_report_to_the_caller(model,
                                                         monkeypatch):
    model.plan = llm._command_windows(N60)
    threads = set()
    together = threading.Barrier(2)
    real_create = model.create

    def create(**kw):
        threads.add(threading.current_thread().name)
        together.wait(5)               # two calls at the same time
        return real_create(**kw)
    monkeypatch.setattr(llm, "_client", lambda: types.SimpleNamespace(
        messages=types.SimpleNamespace(create=create)))
    bucket: dict[str, float] = {}
    with costs.collecting(bucket):
        tr = _transcript(_long(N60, [5]))
        llm.correct_voice_commands(tr, language="de")
    assert all(t.startswith("llm-cmdfix") for t in threads)
    assert 1 < len(threads) <= llm._COMMAND_FIX_PARALLEL
    assert len(model.calls) == 6
    assert bucket["claude_tokens_in"] == 6 * 1000
    assert bucket["claude_tokens_out"] == 6 * 50


def test_degraded_mode_and_no_key_call_nothing(model, monkeypatch):
    words = _long(N60, [5])
    with llm.observing(llm.Observer(skip=True)):
        tr = _run(model, words)
    assert model.calls == [] and "_command_corrections" not in tr
    monkeypatch.setattr(llm, "_client", lambda: None)
    tr = _transcript(words)
    assert llm.correct_voice_commands(tr) is tr
    assert "_command_corrections" not in tr


# ── a short transcript: the request and the result as before ─────────


# SHA-256 of the request (json, sorted keys) for GOLDEN_WORDS: the one
# "Compare AI models" measured (OPERATIONS.md, "KI-Modell wechseln"). Who
# changes it (the prompt, the model, how the words go out) measures again
# before it goes live, and then puts the new sums here.
GOLDEN_WORDS = ["Clio", "ist", "ab.", "Hallo", "zusammen,", "heute",
                "geht's", "um", "Kaffee.", "Klio", "kip.", "Danach", "kommt",
                "mehr.", "Clear", "finish."]
GOLDEN = {
    ("Cleo", "de"): "51ddbbf972e38a121d98b9bd042657ff5030589302bbd8d627f2cf55e9efaca7",
    ("Cleo", None): "a3da5177786d60dc7664e49482b776fb6a87d20fde40dc885c51c24dc85ee415",
    ("Max", "en"): "d576a71d773b8c7eda5b5c19c5bf3bd15522fa8581ccbf25b6f258d1953279de",
}


@pytest.mark.parametrize("brand,language", list(GOLDEN))
def test_the_request_is_the_one_that_was_measured(monkeypatch, brand,
                                                  language):
    seen = []

    class Messages:
        def create(self, **kw):
            seen.append(kw)
            return _Resp('{"corrections": []}')
    monkeypatch.setattr(llm, "_client",
                        lambda: types.SimpleNamespace(messages=Messages()))
    llm.correct_voice_commands(_transcript(GOLDEN_WORDS), language=language,
                               brand=brand)
    [kw] = seen
    assert kw["messages"] == [{"role": "user", "content": (
        "0: Clio ist ab.\n3: Hallo zusammen, heute geht's um Kaffee.\n"
        "9: Klio kip.\n11: Danach kommt mehr.\n14: Clear finish.")}]
    digest = hashlib.sha256(json.dumps(kw, sort_keys=True,
                                       ensure_ascii=False).encode()).hexdigest()
    assert digest == GOLDEN[(brand, language)]


def _reference(transcription, text):
    """What an answer `text` makes of a transcript of one window, written
    out plainly: each correction in turn, where its words stand (the first
    place from its line on that no other correction has taken)."""
    all_words = _words(transcription)
    heard = [llm.gate.normalize(w["word"]) for w in all_words]
    parsed = llm._extract_json(text)
    if not isinstance(parsed, dict) or not parsed.get("corrections"):
        return transcription
    applied, taken = [], set()
    for c in parsed["corrections"]:
        want = [llm.gate.normalize(w) for w in str(c.get("heard") or "").split()]
        try:
            line = int(c.get("line"))
        except (TypeError, ValueError):
            continue
        if (c.get("command") not in ("start", "cut", "keep", "finish", "stop",
                                     "go")
                or not 1 <= len(want) <= 4 or not 0 <= line < len(heard)):
            continue
        at = next((i for i in range(line, min(line + 40, len(heard)) - len(want) + 1)
                   if heard[i:i + len(want)] == want
                   and not taken & set(range(i, i + len(want)))), None)
        if at is None:
            continue
        span = range(at, at + len(want))
        taken |= set(span)
        # one word: both go there; more: one each, and nothing in the rest
        texts = ([f"cleo {c['command']}"] if len(want) == 1
                 else ["cleo", c["command"]] + [""] * (len(want) - 2))
        for i, new in zip(span, texts):
            all_words[i].update(word=new, cmd_fix=True)
        applied.append({"range": [span[0], span[-1]], "from": c["heard"],
                        "to": f"cleo {c['command']}"})
    if applied:
        transcription["_command_corrections"] = applied
        print(f"[cmd-fix] applied {len(applied)} correction(s) at token "
              f"ranges {[c['range'] for c in applied]}", flush=True)
    return transcription


def _random_answer(rng, words):
    """A model's answer, well-formed or not, about a transcript of
    `words`."""
    n = len(words)
    kind = rng.random()
    if kind < 0.05:
        return rng.choice(["", "no commands here", "{", "[]", "{\"x\": 1}",
                           '{"corrections": []}', '{"corrections": null}'])

    def entry():
        i = rng.randrange(n)
        said = " ".join(words[i:i + rng.choice([1, 2, 2, 2, 3, 4, 5])])
        line = max(0, i - rng.choice([0, 0, 0, 1, 7, 30, 45, -2]))
        out = {"line": line, "heard": said,
               "command": rng.choice(["start", "cut", "keep", "finish", "stop",
                                      "go"])}
        r = rng.random()
        if r < 0.08:
            out["line"] = rng.choice([-1, n, n + 3, None, "x", str(line),
                                      line + 0.7, True])
        elif r < 0.16:
            out["heard"] = rng.choice(["", "   ", None, 7, "nicht da", "…"])
        elif r < 0.24:
            out["command"] = rng.choice(["", "restart", None, 7, "Cut", ["cut"]])
        elif r < 0.28:
            out.pop(rng.choice(list(out)))
        elif r < 0.4:
            out["heard"] = said.upper()
        return out
    text = json.dumps({"corrections": [entry()
                                       for _ in range(rng.randrange(0, 8))]})
    return rng.choice([text, f"```json\n{text}\n```",
                       f"Here you go:\n{text}\nDone."])


def test_answers_of_every_shape_end_as_they_should(monkeypatch, capsys):
    """400 transcripts of one window and a model's answers, right and
    wrong ones: exactly the transcript and the log line of _reference."""
    rng = random.Random(20261219)
    answer = {}

    class Messages:
        def create(self, **kw):
            return _Resp(answer["text"])
    monkeypatch.setattr(llm, "_client",
                        lambda: types.SimpleNamespace(messages=Messages()))
    corrected = 0
    for n in [1, 2, 3, 1499, 1500] + [rng.randrange(1, 1501)
                                      for _ in range(395)]:
        words = [rng.choice(["clear", "finish.", "Klio", "kip.", "Hallo",
                             "wir", "gehen", "los", "Kaffee", "äh"])
                 for _ in range(n)]
        base = _transcript(words)
        answer["text"] = _random_answer(rng, words)
        want = _reference(copy.deepcopy(base), answer["text"])
        want_log = capsys.readouterr().out
        got = llm.correct_voice_commands(copy.deepcopy(base), language="de")
        got_log = capsys.readouterr().out
        # (no correction that counts: an empty list, or none at all)
        if not got.get("_command_corrections"):
            got.pop("_command_corrections", None)
        assert got == want, (n, answer["text"][:200])
        assert got_log == want_log
        corrected += len(want.get("_command_corrections", []))
    assert corrected > 600


# ── the lines ────────────────────────────────────────────────────────


def _tokens(text, first=0):
    return [{"i": first + k, "w": w} for k, w in enumerate(text.split())]


def test_a_sentence_is_a_line_with_the_place_of_its_first_word():
    text = ("Cleo ist ab. Hallo zusammen! Heute, sagte er „los.“ und ging "
            + " ".join(f"w{k}" for k in range(25)))
    assert llm._command_lines(_tokens(text, 100)).split("\n") == [
        "100: Cleo ist ab.", "103: Hallo zusammen!",
        "105: Heute, sagte er „los.“",
        "109: und ging " + " ".join(f"w{k}" for k in range(18)),
        "129: " + " ".join(f"w{k}" for k in range(18, 25))]
    assert llm._command_lines(_tokens("今日は 晴れ です。 クレオ カット。")) == (
        "0: 今日は 晴れ です。\n3: クレオ カット。")
    # every word is there once, in order
    assert [(t["i"], t["w"]) for t in _read(llm._command_lines(
        _tokens(text, 100)))] == [(t["i"], t["w"]) for t in _tokens(text, 100)]


@pytest.mark.parametrize("line,heard,found", [
    (4, "Klick hat.", (4, 5)),
    (4, "klick, HAT", (4, 5)),           # as it writes them
    (0, "Klick hat.", (4, 5)),           # one line off
    (6, "Kleo. Kutt.", (6, 7)),          # Whisper ended a sentence inside
    (0, "Cleo Kiew.", None),             # not there
    (4, "Klick", (4, 4)), ("4", "Klick hat.", (4, 5)),
    (4, "", None), (4, None, None), (None, "Klick hat.", None),
    (99, "Klick hat.", None), (-1, "Klick hat.", None),
    # more words than a command has: that would cost speech
    (0, "Das war gut so. Klick", None)])
def test_where_the_words_stand(line, heard, found):
    tokens = _tokens("Das war gut so. Klick hat. Kleo. Kutt. Weiter geht es.")
    assert llm._where_heard(tokens, line, heard, set()) == found


def test_words_that_stand_nowhere_near_are_counted(model):
    model.plan = [llm._Window(0, 8, 0, 8)]
    model.answer[0] = _Resp(json.dumps({"corrections": [
        {"line": 0, "heard": "Kleo kutt", "command": "cut"},
        {"line": 0, "heard": "Kleo Kot", "command": "cut"}]}))
    tr = _transcript("Kleo kutt wir gehen los und fangen an".split())
    bucket: dict[str, float] = {}
    with costs.collecting(bucket):
        llm.correct_voice_commands(tr, language="de")
    assert [c["range"] for c in tr["_command_corrections"]] == [[0, 1]]
    assert bucket["llm_unplaced:command_fix"] == 1


def test_the_same_mishearing_twice_is_two_commands(model):
    model.plan = [llm._Window(0, 8, 0, 8)]
    model.answer[0] = _Resp(json.dumps({"corrections": [
        {"line": 0, "heard": "Kleo kutt", "command": "cut"},
        {"line": 0, "heard": "Kleo kutt", "command": "cut"},
        {"line": 0, "heard": "Kleo kutt", "command": "cut"},
        {"line": 0, "heard": "und weiter", "command": "restart"}]}))
    tr = _transcript("Kleo kutt Kleo kutt und weiter geht es".split())
    llm.correct_voice_commands(tr, language="de")
    assert [c["range"] for c in tr["_command_corrections"]] == [[0, 1], [2, 3]]
    assert [w["word"] for w in _words(tr)] == (
        "cleo cut cleo cut und weiter geht es".split())
