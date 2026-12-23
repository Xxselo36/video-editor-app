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
    """A client whose answer to a request is `answer(its JSON message)`."""
    class Messages:
        def create(self, **kw):
            out = answer(json.loads(kw["messages"][0]["content"]))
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
        toks = [t["w"] for t in message["tokens"]]
        first = message["tokens"][0]["i"]
        out = []
        for i in range(len(toks)):
            for n in (3, 2):
                right = forms.get(tuple(toks[i:i + n]))
                if right and i + n <= len(toks):
                    out.append({"start_index": first + i,
                                "end_index": first + i + n - 1,
                                "original": "", "corrected_to": right})
                    break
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
    # two words of the last sentence before the finish
    def answer(message):
        n = len(message["tokens"])
        return {"corrections": [{"start_index": n - 6, "end_index": n - 5,
                                 "original": "", "corrected_to": "cleo cut"}]}
    _use(monkeypatch, _model(answer))
    total = compare.run_commands(1)
    assert total["speech_rewritten"] == len(compare.texts.SCRIPTS)
    assert total["false"] >= len(compare.texts.SCRIPTS) - 1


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
        {"id": p["id"], "cleaned": right[p["text"]]} for p in m["phrases"]]}))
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
        {"id": p["id"], "cleaned": p["text"] + " wirklich"} for p in m["phrases"]]}))
    assert compare.run_cleanup(1)["harmed"] == total["untouched"]


def test_it_sends_the_variant_and_stops_at_its_limit(compare):
    sent = []

    class Messages:
        def create(self, **kw):
            sent.append(kw)
            return types.SimpleNamespace(
                content=[], stop_reason="refusal",
                usage=types.SimpleNamespace(input_tokens=1_000_000,
                                            output_tokens=1_000_000))
    meter = compare.Meter()
    variant = compare.VARIANTS["commands"][2]
    client = compare.Client(types.SimpleNamespace(messages=Messages()),
                            variant, meter, max_usd=0.5)
    client.messages.create(model="x", max_tokens=800, system="s", messages=[])
    assert sent[0]["model"] == "claude-haiku-5-5"
    assert sent[0]["max_tokens"] == 4800
    assert sent[0]["output_config"] == {"effort": "low"}
    assert meter.usd == pytest.approx(0.6) and meter.refused == 1
    with pytest.raises(compare.SpentEnough):
        client.messages.create(model="x", max_tokens=800, messages=[])
    assert len(sent) == 1


def test_the_modal_run_has_all_it_needs(compare):
    """The image holds the versions of the analysis and the two files."""
    wrapper = (SCRIPTS / "llm_compare_modal.py").read_text()
    render = (SCRIPTS.parents[1] / "backend" / "modal_render.py").read_text()
    pin = next(line.strip(' ",') for line in render.splitlines()
               if '"anthropic==' in line)
    assert f'"{pin}"' in wrapper
    assert 'from_name("cleocuts-ai")' in wrapper and "from_name(\"cleocuts-ai\")" in render
    for name in ("llm_compare.py", "llm_compare_texts.py"):
        assert name in wrapper and (SCRIPTS / name).exists()
