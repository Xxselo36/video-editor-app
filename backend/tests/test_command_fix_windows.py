"""Web launch P1: the voice-command fix (llm.correct_voice_commands) on
long transcripts. It sent every word in one call with a 30 s timeout and
max_tokens 800: on a 60-minute take (~9,000 words) the call timed out or
its answer was cut, and every "Cleo cut / keep" correction was lost
without a word. Now a transcript of more than _COMMAND_FIX_SINGLE words
(longer than any take the 30-minute cap admits: only once a cap is
raised) goes out in overlapping windows of at most _COMMAND_FIX_WINDOW
words, each correction counted once (by the window that owns its first
word), a failing window costing only its own words, at most
_COMMAND_FIX_MAX_WINDOWS calls and nothing started after
_COMMAND_FIX_BUDGET_S. Up to _COMMAND_FIX_SINGLE words it is the very
request it always was, with the same result (proved against the code
before)."""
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
N30_FAST = 6000       # 30 minutes at 200 words a minute: still one call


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


class Model:
    """A stand-in for the model: finds every misheard command whose two
    tokens it was shown and answers it with the indices it was given.
    `fail` / `answer`: per call number (from 0, in window order)."""

    def __init__(self):
        self.calls: list[dict] = []
        self.lock = threading.Lock()
        self.fail: dict[int, BaseException] = {}
        self.answer: dict[int, object] = {}
        self.plan: list = []          # llm._command_windows of the run

    def create(self, **kw):
        tokens = json.loads(kw["messages"][0]["content"])["tokens"]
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
        out = []
        for a, b in zip(tokens, tokens[1:]):
            key = (a["w"].lower(), b["w"].lower())
            if key in MISHEARD:
                out.append({"start_index": a["i"], "end_index": b["i"],
                            "original": f"{a['w']} {b['w']}",
                            "corrected_to": MISHEARD[key]})
        return out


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
    # every take the 30-minute cap admits (production): one call
    (1, 1), (1500, 1), (1501, 1), (3000, 1), (4500, 1), (N30_FAST, 1),
    # longer ones: windows of at most _COMMAND_FIX_WINDOW words
    (N30_FAST + 1, 5), (7500, 5), (7501, 6), (N60, 6),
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


@pytest.mark.parametrize("n", [1501, 3000, 4500, N30_FAST])
def test_every_take_the_30_minute_cap_admits_is_one_call(model, n):
    """Ten to thirty minutes of speech (production's cap): the one call
    with every word it always was, no part note, no window."""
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
    # every call: the same model and output cap as before, global indices
    for c in sorted(model.calls, key=lambda c: c["tokens"][0]["i"]):
        assert c["model"] == llm._MODEL_COMMAND_FIX
        assert c["max_tokens"] == llm._MAX_TOKENS_COMMAND_FIX
        ids = [t["i"] for t in c["tokens"]]
        assert ids == list(range(ids[0], ids[-1] + 1))
        # told where it is in the video
        assert (f"this part holds tokens {ids[0]} to {ids[-1]} of {N60}"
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
        return _Resp(json.dumps({"corrections": [
            # the same command, read one token later: overlaps the first
            # window's correction
            {"start_index": seam, "end_index": seam + 1,
             "corrected_to": "cleo cut"},
            # first word in the first window's part (only seen as overlap)
            {"start_index": seam - 3, "end_index": seam - 2,
             "corrected_to": "cleo start"},
            # beyond what this window saw
            {"start_index": plan[1].own_hi - 1, "end_index": plan[1].hi,
             "corrected_to": "cleo go"},
        ]}))
    model.answer[1] = second
    tr = _transcript(words)
    llm.correct_voice_commands(tr, language="de")
    got = _words(tr)
    assert [got[seam - 1]["word"], got[seam]["word"]] == ["cleo", "finish"]
    assert got[seam + 1]["word"] == f"wort{seam + 1}"
    assert got[seam - 3]["word"] == f"wort{seam - 3}"
    assert got[plan[1].own_hi - 1]["word"] == f"wort{plan[1].own_hi - 1}"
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
    _Resp('{"corrections": [null, 3, "x", {"start_index": "a"}]}'),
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
    full = [{"start_index": i, "end_index": i + 1, "original": "x y",
             "corrected_to": "cleo keep"} for i in at]
    text = json.dumps({"corrections": full})
    cut_at = text.index('{"start_index": %d' % at[2]) + 25   # in the 3rd
    model.answer[1] = _cut(full, cut_at)
    bucket: dict[str, float] = {}
    tr = _transcript(_long(N60, at))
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
    full = Model.find([{"i": i, "w": w} for i, w in enumerate(words)])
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


# SHA-256 of the request (json, sorted keys) for GOLDEN_WORDS, as the
# code before windows sent it (computed at fab03c5).
GOLDEN_WORDS = ["Clio", "ist", "ab.", "Hallo", "zusammen,", "heute",
                "geht's", "um", "Kaffee.", "Klio", "kip.", "Danach", "kommt",
                "mehr.", "Clear", "finish."]
GOLDEN = {
    ("Cleo", "de"): "97124d3d4ed5b6128da7b5057618fca22e0e0d42d330508d566aadedd0e3a053",
    ("Cleo", None): "2b3a710ec2ff56fb2548238b8e3f188498af7e9453776e8dfe162a8e5710981d",
    ("Max", "en"): "d028ce36245007824956119ba6f26845db972ce1e5ed1d7aeaed504f1d156086",
}


@pytest.mark.parametrize("brand,language", list(GOLDEN))
def test_a_short_transcript_is_the_request_it_always_was(monkeypatch, brand,
                                                         language):
    seen = []

    class Messages:
        def create(self, **kw):
            seen.append(kw)
            return _Resp('{"corrections": []}')
    monkeypatch.setattr(llm, "_client",
                        lambda: types.SimpleNamespace(messages=Messages()))
    tr = {"segments": [{"words": [{"word": w, "start": i, "end": i + 0.5}
                                  for i, w in enumerate(GOLDEN_WORDS)]}]}
    llm.correct_voice_commands(tr, language=language, brand=brand)
    [kw] = seen
    digest = hashlib.sha256(json.dumps(kw, sort_keys=True,
                                       ensure_ascii=False).encode()).hexdigest()
    assert digest == GOLDEN[(brand, language)]


def _reference(transcription, text):
    """What correct_voice_commands did with the model's answer `text`
    before windows (backend/llm.py at fab03c5, everything after the
    call), kept here to prove a short transcript ends the same."""
    all_words = []
    for seg in transcription.get("segments") or []:
        for w in seg.get("words") or []:
            all_words.append(w)
    parsed = llm._extract_json(text)
    if not isinstance(parsed, dict):
        return transcription
    corrections = parsed.get("corrections") or []
    if not corrections:
        return transcription
    applied = []
    for c in corrections:
        try:
            s_i = int(c.get("start_index"))
            e_i = int(c.get("end_index"))
            corrected = str(c.get("corrected_to", "")).strip()
        except (TypeError, ValueError):
            continue
        if not corrected or s_i < 0 or e_i >= len(all_words) or e_i < s_i:
            continue
        corr_tokens = corrected.split()
        span = e_i - s_i + 1
        if len(corr_tokens) == span:
            for offset, tok in enumerate(corr_tokens):
                all_words[s_i + offset]["word"] = tok
        elif len(corr_tokens) < span:
            for offset, tok in enumerate(corr_tokens):
                all_words[s_i + offset]["word"] = tok
            for offset in range(len(corr_tokens), span):
                all_words[s_i + offset]["word"] = ""
        else:
            for offset in range(span - 1):
                all_words[s_i + offset]["word"] = corr_tokens[offset]
            all_words[s_i + span - 1]["word"] = " ".join(corr_tokens[span - 1:])
        for offset in range(span):
            all_words[s_i + offset]["cmd_fix"] = True
        applied.append({"range": [s_i, e_i], "from": c.get("original", ""),
                        "to": corrected})
    if applied:
        print(f"[cmd-fix] applied {len(applied)} correction(s) at token "
              f"ranges {[c['range'] for c in applied]}", flush=True)
    transcription["_command_corrections"] = applied
    return transcription


def _random_answer(rng, n):
    """A model's answer, well-formed or not, about a transcript of n
    tokens."""
    kind = rng.random()
    if kind < 0.05:
        return rng.choice(["", "no commands here", "{", "[]", "{\"x\": 1}",
                           '{"corrections": []}', '{"corrections": null}'])

    def index():
        r = rng.random()
        if r < 0.75:
            return rng.randrange(n)
        return rng.choice([-1, n, n + 3, None, "x", str(rng.randrange(n)),
                           rng.randrange(n) + 0.7, True])
    entries = []
    for _ in range(rng.randrange(0, 8)):
        s = index()
        e = (s + rng.choice([0, 1, 1, 2, -1, 3])
             if isinstance(s, int) and not isinstance(s, bool) else index())
        entry = {"start_index": s, "end_index": e,
                 "corrected_to": rng.choice([
                     "cleo keep", "cleo cut", "Cleo", "cleo finish now",
                     "", "   ", "cleo  start", None, 7])}
        if rng.random() < 0.7:
            entry["original"] = "clear finish"
        if rng.random() < 0.1:
            entry.pop("start_index")
        entries.append(entry)
    text = json.dumps({"corrections": entries})
    return rng.choice([text, f"```json\n{text}\n```",
                       f"Here you go:\n{text}\nDone."])


def test_a_short_transcript_ends_as_it_always_did(monkeypatch, capsys):
    """400 transcripts of up to one call (_COMMAND_FIX_SINGLE, 6,000
    words: every take the 30-minute cap admits) and model answers of
    every shape: the new code leaves exactly the transcript and the log
    line the code before windows did."""
    rng = random.Random(20261219)
    answer = {}

    class Messages:
        def create(self, **kw):
            return _Resp(answer["text"])
    monkeypatch.setattr(llm, "_client",
                        lambda: types.SimpleNamespace(messages=Messages()))
    sizes = ([1, 2, 3, 1500, 1499, 1501, N30_FAST - 1, N30_FAST]
             + [rng.randrange(1, N30_FAST + 1) for _ in range(392)])
    for n in sizes:
        words = [rng.choice(["clear", "finish.", "Klio", "kip.", "Hallo",
                             "wir", "gehen", "los", "Kaffee", "äh"])
                 for _ in range(n)]
        base = _transcript(words)
        answer["text"] = _random_answer(rng, n)
        want = _reference(copy.deepcopy(base), answer["text"])
        want_log = capsys.readouterr().out
        got = llm.correct_voice_commands(copy.deepcopy(base), language="de")
        got_log = capsys.readouterr().out
        assert got == want, (n, answer["text"][:200])
        assert got_log == want_log
