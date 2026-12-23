"""The LLM caption cleanup on a long transcript (save-9): one call with
every unit of a 10-minute video (~500 units, ~6k output tokens) never fit
max_tokens nor the 30 s timeout, so the owner's job came back
'llm_skipped:cleanup' and his captions kept every mishearing. It now
goes out in chunks (in parallel, each its own call) and the model
answers only what it changed."""
from __future__ import annotations

import json
import threading
import types

import pytest

from backend import costs, llm


class _Resp:
    def __init__(self, text, stop_reason="end_turn"):
        self.content = [types.SimpleNamespace(type="text", text=text)]
        self.usage = types.SimpleNamespace(input_tokens=100, output_tokens=10)
        self.stop_reason = stop_reason


class APITimeoutError(Exception):
    pass


def _client(answer):
    calls: list[list[dict]] = []
    lock = threading.Lock()

    class Messages:
        def create(self, **kw):
            phrases = json.loads(kw["messages"][0]["content"])["phrases"]
            with lock:
                calls.append(phrases)
            return answer(phrases)
    return types.SimpleNamespace(messages=Messages()), calls


def _phrases(n):
    return [{"id": i, "text": f"satz {i} mit klio"} for i in range(n)]


def test_a_long_transcript_goes_out_in_chunks(monkeypatch):
    def answer(phrases):
        # every third phrase needs a fix; one stray id from another chunk
        fixed = [{"id": p["id"], "cleaned": f"Satz {p['id']} mit Cleo."}
                 for p in phrases if p["id"] % 3 == 0]
        return _Resp(json.dumps({"phrases": fixed + [{"id": 10_000, "cleaned": "x"}]}))
    client, calls = _client(answer)
    monkeypatch.setattr(llm, "_client", lambda: client)
    out = llm.cleanup_transcript(_phrases(494), language="de")
    assert sorted(len(c) for c in calls) == [94, 100, 100, 100, 100]
    assert out == {i: f"Satz {i} mit Cleo." for i in range(0, 494, 3)}


def test_a_failed_chunk_keeps_the_others_and_is_reported(monkeypatch):
    def answer(phrases):
        if phrases[0]["id"] == 100:
            raise APITimeoutError("timed out")
        return _Resp(json.dumps({"phrases": [
            {"id": phrases[0]["id"], "cleaned": "Fixed."}]}))
    client, _calls = _client(answer)
    monkeypatch.setattr(llm, "_client", lambda: client)
    bucket: dict[str, float] = {}
    with llm.observing(llm.Observer()) as obs, costs.collecting(bucket):
        out = llm.cleanup_transcript(_phrases(250))
    assert out == {0: "Fixed.", 200: "Fixed."}
    # the chunk's timeout reaches the caller's observer (worker threads)
    assert obs.warnings() == ["llm_skipped:cleanup"]
    # and the chunks' usage the caller's cost bucket
    assert bucket["claude_tokens_in"] == 200 and bucket["claude_tokens_out"] == 20


def test_an_answer_cut_at_max_tokens_is_counted(monkeypatch):
    def answer(phrases):
        return _Resp('{"phrases": [{"id": 0, "cleaned": "Fix', stop_reason="max_tokens")
    client, _calls = _client(answer)
    monkeypatch.setattr(llm, "_client", lambda: client)
    bucket: dict[str, float] = {}
    with costs.collecting(bucket):
        assert llm.cleanup_transcript(_phrases(3)) == {}
    assert bucket["llm_truncated:cleanup"] == 1


def test_the_prompt_asks_only_for_changes(monkeypatch):
    seen = {}

    class Messages:
        def create(self, **kw):
            seen.update(kw)
            return _Resp('{"phrases": []}')
    monkeypatch.setattr(llm, "_client", lambda: types.SimpleNamespace(messages=Messages()))
    assert llm.cleanup_transcript(_phrases(2)) == {}
    assert "ONLY the" in seen["system"] and "phrases you changed" in seen["system"]


@pytest.mark.parametrize("n", [1, 100, 101])
def test_chunk_sizes(monkeypatch, n):
    client, calls = _client(lambda phrases: _Resp('{"phrases": []}'))
    monkeypatch.setattr(llm, "_client", lambda: client)
    llm.cleanup_transcript(_phrases(n))
    assert sorted(len(c) for c in calls) == sorted(
        [100] * (n // 100) + ([n % 100] if n % 100 else []))


def _declining(*names):
    """A client whose models `names` decline every text (HTTP 200,
    stop_reason "refusal", nothing in it); the others fix phrase 0."""
    asked: list[dict] = []

    class Messages:
        def create(self, **kw):
            asked.append(kw)
            if kw["model"] in names:
                return _Resp("", stop_reason="refusal")
            return _Resp('{"phrases": [{"id": 0, "cleaned": "Gut."}]}')
    return types.SimpleNamespace(messages=Messages()), asked


def test_what_a_newer_model_declines_goes_to_the_older_one(monkeypatch):
    """The check for misuse in the newer models can be wrong about a
    harmless video: the older one answers, with its own settings, and is
    paid at its own price."""
    client, asked = _declining("claude-haiku-5-5")
    monkeypatch.setattr(llm, "_client", lambda: client)
    bucket: dict[str, float] = {}
    with llm.observing(llm.Observer()) as obs, costs.collecting(bucket):
        assert llm.cleanup_transcript(_phrases(3)) == {0: "Gut."}
    new, old = asked
    assert (new["model"], old["model"]) == ("claude-haiku-5-5",
                                            "claude-haiku-4-5")
    assert old["messages"] == new["messages"] and old["system"] == new["system"]
    assert old["max_tokens"] == llm._MAX_TOKENS_CLEANUP
    assert "thinking" in new and not {"thinking", "output_config"} & set(old)
    assert bucket["llm_refused:cleanup"] == 1
    assert bucket["usd_claude"] == pytest.approx(
        100 * (0.10 + 1.00) / 1e6 + 10 * (0.50 + 5.00) / 1e6)
    assert obs.warnings() == []


def test_a_chunk_both_decline_stays_as_it_is_and_is_counted(monkeypatch):
    client, asked = _declining("claude-haiku-5-5", "claude-haiku-4-5")
    monkeypatch.setattr(llm, "_client", lambda: client)
    bucket: dict[str, float] = {}
    with llm.observing(llm.Observer()) as obs, costs.collecting(bucket):
        assert llm.cleanup_transcript(_phrases(3)) == {}
    assert len(asked) == 2 and bucket["llm_refused:cleanup"] == 2
    assert obs.warnings() == []


@pytest.mark.parametrize("answered,clip", [
    ((3.0, 27.0), (3.0, 27.0)),            # from phrase to phrase
    ((4.1, 26.2), (3.0, 27.0)),            # inside words: to the nearest
    ((-5, 1e9), None),                     # the whole video: too long
    ((3.0, 9.0), None),                    # too short
    ((float("nan"), 30.0), (0.0, 30.0))])
def test_a_clip_goes_from_phrase_to_phrase(monkeypatch, answered, clip):
    """Models mostly give a phrase's start and end, as asked; other times
    would cut a clip inside a word."""
    phrases = [{"id": i, "text": f"Satz {i}.", "start": 3.0 * i,
                "end": 3.0 * i + 3.0} for i in range(40)]
    text = json.dumps({"clips": [{"start": answered[0], "end": answered[1],
                                  "title": "T", "reason": "R"}]})

    class Messages:
        def create(self, **kw):
            return _Resp(text)
    monkeypatch.setattr(llm, "_client",
                        lambda: types.SimpleNamespace(messages=Messages()))
    got = llm.detect_hook_moments(phrases, language="de")
    assert [(c["start"], c["end"]) for c in got] == ([clip] if clip else [])


def test_a_prompt_over_100000_tokens_costs_haiku_five_times_as_much():
    """(The hook search of an hour's video comes near it.)"""
    def usd(model, tokens_in):
        bucket: dict[str, float] = {}
        with costs.collecting(bucket):
            costs.record_claude(model, types.SimpleNamespace(
                input_tokens=tokens_in, output_tokens=1000))
        return bucket["usd_claude"]
    assert usd("claude-haiku-5-5", 100_000) == pytest.approx(0.0105)
    assert usd("claude-haiku-5-5", 100_001) == pytest.approx(0.0525, rel=1e-3)
    assert usd("claude-sonnet-5-6", 200_000) == pytest.approx(0.41)


def test_a_models_settings_go_along_with_every_step(monkeypatch):
    """What a model wants beside the step's own request (_SETTINGS): sent
    with it, and its room for thinking on top of max_tokens; a model
    without any gets the request alone. Thinking that comes back before
    the answer is no part of it."""
    sent: list[dict] = []

    class Messages:
        def create(self, **kw):
            sent.append(kw)
            resp = _Resp('{"phrases": [{"id": 0, "cleaned": "Gut."}], '
                         '"caption": "Gut.", "hashtags": []}')
            resp.content.insert(0, types.SimpleNamespace(
                type="thinking", thinking="", signature="x"))
            return resp
    monkeypatch.setattr(llm, "_client",
                        lambda: types.SimpleNamespace(messages=Messages()))
    keys = {"model", "max_tokens", "system", "messages"}
    monkeypatch.setattr(llm, "_SETTINGS", {})
    assert llm.cleanup_transcript(_phrases(1)) == {0: "Gut."}
    assert set(sent[-1]) == keys
    assert sent[-1]["max_tokens"] == llm._MAX_TOKENS_CLEANUP

    monkeypatch.setattr(llm, "_SETTINGS", {
        m: {"send": {"output_config": {"effort": "low"}}, "room": 1000}
        for m in (llm._MODEL, llm._MODEL_CLEANUP, llm._MODEL_COMMAND_FIX)})
    assert llm.cleanup_transcript(_phrases(1)) == {0: "Gut."}
    assert llm.generate_social_caption("Hallo")["caption"] == "Gut."
    llm.detect_hook_moments([{"id": 0, "text": "Hallo", "start": 0, "end": 2}])
    llm.correct_voice_commands({"segments": [{"words": [
        {"word": "Hallo", "start": 0, "end": 1}]}]})
    assert [kw["max_tokens"] for kw in sent[1:]] == [
        1000 + n for n in (llm._MAX_TOKENS_CLEANUP, llm._MAX_TOKENS_SOCIAL,
                           llm._MAX_TOKENS_HOOKS, llm._MAX_TOKENS_COMMAND_FIX)]
    assert all(set(kw) == keys | {"output_config"} for kw in sent[1:])
