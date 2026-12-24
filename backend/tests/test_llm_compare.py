""".github/scripts/llm_compare.py: the comparison of AI models counts
right. With a model that knows every answer it finds everything and no
harm; with one that answers nothing it counts what the detectors find
alone; a model that rewrites speech is seen doing it; and it stops at
its limit of money."""
from __future__ import annotations

import json
import random
import sys
import types
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / ".github" / "scripts"


@pytest.fixture()
def compare(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import llm_compare
    from backend import llm
    monkeypatch.setattr(llm, "_client", llm._client)   # put back afterwards
    monkeypatch.setattr(llm_compare.Client, "spent", 0.0)
    yield llm_compare
    sys.modules.pop("llm_compare", None)
    sys.modules.pop("llm_compare_texts", None)


def _model(answer, tokens=(1000, 100)):
    """A client whose answer to a request is `answer(its message)`."""
    class Messages:
        def create(self, **kw):
            out = answer(kw["messages"][0]["content"])
            return types.SimpleNamespace(
                content=[types.SimpleNamespace(type="text", text=json.dumps(out))],
                usage=types.SimpleNamespace(input_tokens=tokens[0],
                                            output_tokens=tokens[1]),
                stop_reason="end_turn")
    return types.SimpleNamespace(messages=Messages())


def _use(monkeypatch, client):
    from backend import llm
    monkeypatch.setattr(llm, "_client", lambda: client)


def _forms(compare):
    """What was said, by how Whisper wrote it (two or three tokens)."""
    out = {}
    for kind, (listed, novel) in compare.texts.MISHEARD.items():
        for form in listed + novel:
            out[tuple(form.split())] = compare.SAID[kind]
    return out


def _knows_all(compare):
    forms = _forms(compare)

    def answer(message):
        out = []
        for text in message.split("\n"):
            line, words = text.split(": ", 1)
            right = forms.get(tuple(words.split()))
            if right:
                out.append({"line": int(line), "heard": words,
                            "command": right.split()[1].rstrip(".")})
        return {"corrections": out}
    return answer


def test_a_model_that_knows_every_command_finds_them_all(compare, monkeypatch):
    _use(monkeypatch, _model(_knows_all(compare)))
    total = compare.run_commands(3)
    for how in ("clean", "listed", "novel"):
        assert total[f"{how}:said"] > 30
        assert total[f"{how}:found"] == total[f"{how}:said"], how
    assert total["false"] == 0 and total["speech_rewritten"] == 0


def test_without_an_answer_only_the_detectors_count(compare, monkeypatch):
    alone = compare.run_commands(2, fix=False)
    assert alone["clean:found"] == alone["clean:said"]
    assert alone["novel:found"] < alone["novel:said"] / 2
    _use(monkeypatch, _model(lambda _m: {"corrections": []}))
    assert compare.run_commands(2) == alone


def test_a_model_that_rewrites_speech_is_seen(compare, monkeypatch):
    # the last two words before the finish (a cut that follows another
    # one within a second or two would count as the same)
    def answer(message):
        line, words = message.split("\n")[-2].split(": ", 1)
        return {"corrections": [{"line": int(line), "command": "cut",
                                 "heard": " ".join(words.split()[-2:])}]}
    _use(monkeypatch, _model(answer))
    total = compare.run_commands(1)
    assert total["speech_rewritten"] == len(compare.texts.SCRIPTS)
    assert total["false"] == len(compare.texts.SCRIPTS)


def test_every_variant_gets_the_same_recordings(compare):
    sentences = compare.texts.SCRIPTS[0][2]
    a = compare.session(sentences, random.Random("x:1"))
    assert a == compare.session(sentences, random.Random("x:1"))
    assert a != compare.session(sentences, random.Random("x:2"))
    assert a[1][0].kind == "start" and a[1][-1].kind == "finish"


def test_the_cleanup_is_counted_against_the_right_text(compare, monkeypatch):
    seen = [u for sid, lang, sentences in compare.texts.SCRIPTS
            for u in compare.units(sid, lang, sentences, random.Random(f"{sid}:0"))]
    right = {u.text: u.right for u in seen}
    assert {u.planted for u in seen} == {"", "filler", "brand", "homophone", "form"}
    _use(monkeypatch, _model(lambda m: {"phrases": [
        {"id": p["id"], "cleaned": right[p["text"]]}
        for p in json.loads(m)["phrases"]]}))
    total = compare.run_cleanup(1)
    for kind in ("filler", "brand", "homophone", "form"):
        assert total[f"{kind}:found"] == total[f"{kind}:said"] > 0, kind
    assert total["harmed"] == total["restyled"] == 0
    # nothing answered: every planted mistake stays, nothing is harmed
    _use(monkeypatch, _model(lambda _m: {"phrases": []}))
    total = compare.run_cleanup(1)
    assert sum(total[f"{k}:found"] for k in ("filler", "brand", "homophone", "form")) == 0
    assert total["harmed"] == 0
    # other words in a unit that was right
    _use(monkeypatch, _model(lambda m: {"phrases": [
        {"id": p["id"], "cleaned": p["text"] + " wirklich"}
        for p in json.loads(m)["phrases"]]}))
    assert compare.run_cleanup(1)["harmed"] == total["untouched"]


def test_it_runs_each_variant_and_stops_at_its_limit(compare, monkeypatch,
                                                     capsys):
    """"as it is" is the step's own request; another model comes with its
    own settings, and everything is as before afterwards."""
    from backend import llm
    was = (llm._MODEL_COMMAND_FIX, llm._SETTINGS)
    sent = []

    class Messages:
        def create(self, **kw):
            sent.append(kw)
            return types.SimpleNamespace(
                content=[types.SimpleNamespace(type="text",
                                               text='{"corrections": []}')],
                stop_reason="end_turn", usage=types.SimpleNamespace(
                    input_tokens=1000, output_tokens=1000))
    real = types.SimpleNamespace(messages=Messages())
    monkeypatch.setattr(llm, "_client", lambda: real)
    assert compare.main(["--steps", "commands", "--repeat", "1"]) == 0
    out = capsys.readouterr().out
    n = len(compare.texts.SCRIPTS)
    asks = {(kw["model"], str(kw.get("output_config")), kw["max_tokens"])
            for kw in sent}
    own = llm._MAX_TOKENS_COMMAND_FIX
    assert len(sent) == 3 * n and asks == {
        (was[0], "{'effort': 'low'}", own + 4000),
        ("claude-sonnet-4-6", "None", own),
        ("claude-haiku-5-5", "{'effort': 'medium'}", own + 8000)}
    assert (llm._MODEL_COMMAND_FIX, llm._SETTINGS) == was
    lines = out.strip().split("\n")
    assert [x.split(" | ")[1] for x in lines[:-1]] == [
        "the detectors alone", "as it is", "sonnet-4-6", "haiku-5-5 medium"]
    # 1,000 tokens each way: 12 calls of Sonnet 5.6 at 2 and 10 USD
    assert f"calls {n} failed 0" in lines[1] and "usd 0.1440" in lines[1]

    sent.clear()
    compare.Client.spent = 0.0
    monkeypatch.setattr(llm, "_client", lambda: real)
    assert compare.main(["--steps", "commands", "--max-usd", "0.05"]) == 1
    assert len(sent) == 5                  # the fifth call passed the limit
    assert "::warning::stopped" in capsys.readouterr().out


def test_long_recordings_go_out_in_parts_or_at_once(compare):
    from backend import llm
    for _name, _lang, sentences in compare.long_scripts():
        tr, said = compare.session(sentences, random.Random("x"))
        n = len(tr["segments"][0]["words"])
        assert n > 1900 and len(said) > 50
        assert len(llm._command_windows(n)) > 1
        with compare.using("long", compare.VARIANTS["long"][1]):
            assert len(llm._command_windows(n)) == 1
        assert len(llm._command_windows(n)) > 1


def test_the_modal_run_has_all_it_needs(compare):
    """The image holds the version of the analysis (both take it from the
    server's lock: test_packages.py) and the two files."""
    wrapper = (SCRIPTS / "llm_compare_modal.py").read_text()
    render = (SCRIPTS.parents[1] / "backend" / "modal_render.py").read_text()
    for image in (wrapper, render):
        assert '"backend/requirements.lock", LOCK' in image
        assert '"anthropic",' in image
    assert 'from_name("cleocuts-ai")' in wrapper and "from_name(\"cleocuts-ai\")" in render
    for name in ("llm_compare.py", "llm_compare_texts.py"):
        assert name in wrapper and (SCRIPTS / name).exists()
