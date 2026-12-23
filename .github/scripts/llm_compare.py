"""Which Claude model does the AI steps of an analysis well enough, and
what does it cost?

Runs backend/llm.py's own steps (the voice-command fix, the caption
cleanup, the hook moments and the social caption) on made-up scripts
(llm_compare_texts.py) whose right answer is known, once per variant (a
model and how hard it thinks), and counts:

  commands  spoken commands the analysis finds after the fix (the real
            detectors: src/scene_triggers.py, src/voice_triggers.py), by
            how Whisper wrote them: clean, "listed" (a mishearing the
            prompt or the keyword lists name), "novel" (neither). And
            what does harm: commands found where none was said (or
            another one than was said), and speech the model rewrote.
  long      the same in recordings of 15 to 20 minutes, in parts (as it
            is) and in one call.
  cleanup   caption units with a planted mistake (a filler, the product's
            name, a homophone, a lost capital or full stop) that come
            out right, and units that were right and got other words.
  hooks     answers that hold the rules (length, inside the video).
  social    the caption texts themselves, to read.

Run it before a model in backend/llm.py changes: a model is retired, or
a cheaper one appears. Actions → "Compare AI models" runs it on Modal,
where the key is (llm_compare_modal.py). With a key at hand:

    ANTHROPIC_API_KEY=… python .github/scripts/llm_compare.py --steps commands

It costs money (about 1 USD for everything): --max-usd stops it. The log
is public: it holds counts, and the made-up texts' captions only.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import statistics
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, NamedTuple

HERE = Path(__file__).resolve().parent
for p in (HERE, HERE.parent.parent):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import llm_compare_texts as texts  # noqa: E402

from backend import costs, llm  # noqa: E402

# USD per million tokens (input, output) of models backend/costs.py has no
# price for, because nothing here uses them.
USD: dict[str, tuple[float, float]] = {}


class Variant(NamedTuple):
    name: str
    # "": the step as it is (backend/llm.py)
    model: str = ""
    # its entry in llm._SETTINGS
    settings: dict[str, Any] = {}
    # other constants of backend/llm.py
    more: dict[str, Any] = {}


def _think(effort: str, room: int = 4000) -> dict[str, Any]:
    return {"send": {"thinking": {"type": "adaptive"},
                     "output_config": {"effort": effort}}, "room": room}


# Which constant of backend/llm.py names a step's model.
MODEL_OF = {"commands": "_MODEL_COMMAND_FIX", "long": "_MODEL_COMMAND_FIX",
            "cleanup": "_MODEL_CLEANUP", "hooks": "_MODEL", "social": "_MODEL"}
_COMMANDS = [
    Variant("as it is"),
    Variant("sonnet-4-6", "claude-sonnet-4-6"),
    Variant("haiku-5-5 medium", "claude-haiku-5-5", _think("medium", 8000)),
]
_REST = [Variant("as it is"), Variant("haiku-4-5", "claude-haiku-4-5")]
VARIANTS: dict[str, list[Variant]] = {
    "commands": _COMMANDS,
    "long": [Variant("as it is"),
             Variant("in one call", more={"_COMMAND_FIX_WINDOW": 100_000})],
    "cleanup": _REST, "hooks": _REST, "social": _REST,
}


@contextmanager
def using(step: str, variant: Variant):
    """backend/llm.py as the variant has it."""
    new = dict(variant.more)
    if variant.model:
        new[MODEL_OF[step]] = variant.model
        new["_SETTINGS"] = {variant.model: variant.settings}
    was = {name: getattr(llm, name) for name in new}
    vars(llm).update(new)
    try:
        yield
    finally:
        vars(llm).update(was)


class SpentEnough(RuntimeError):
    """--max-usd is reached."""


class Meter:
    """What a variant's calls used, and how they ended."""

    def __init__(self) -> None:
        self.calls = self.failed = self.cut = self.refused = 0
        self.tokens_in = self.tokens_out = 0
        self.usd = 0.0
        self.models: set[str] = set()
        self.seconds: list[float] = []
        # what the steps booked (backend/costs.py): "llm_unplaced:…" are
        # corrections whose words weren't in the text
        self.booked: dict[str, float] = {}

    def line(self) -> str:
        s = sorted(self.seconds) or [0.0]
        return (f"{'+'.join(sorted(self.models))} "
                f"calls {self.calls} failed {self.failed} cut {self.cut} "
                f"refused {self.refused} tokens {self.tokens_in}/"
                f"{self.tokens_out} usd {self.usd:.4f} seconds "
                f"median {statistics.median(s):.1f} longest {s[-1]:.1f}"
                + "".join(f" {k} {n:.0f}" for k, n in sorted(
                    self.booked.items()) if k.startswith("llm_")))


class Client:
    """Stands in for backend.llm's client: sends what it is given, counts
    it, and stops when enough is spent."""

    spent = 0.0

    def __init__(self, real, meter: Meter, max_usd: float) -> None:
        self._real, self._m, self._max = real, meter, max_usd
        self.messages = self

    def create(self, **kw):
        if Client.spent >= self._max:
            raise SpentEnough(f"{Client.spent:.2f} USD")
        t0 = time.monotonic()
        self._m.calls += 1
        self._m.models.add(kw["model"].removeprefix("claude-"))
        try:
            resp = self._real.messages.create(**kw)
        except Exception:
            self._m.failed += 1
            raise
        finally:
            self._m.seconds.append(time.monotonic() - t0)
        used = resp.usage
        rate_in, rate_out = USD.get(kw["model"]) or (
            costs.RATES[f"{kw['model']}:in"] * 1e6,
            costs.RATES[f"{kw['model']}:out"] * 1e6)
        usd = (used.input_tokens * rate_in + used.output_tokens * rate_out) / 1e6
        self._m.tokens_in += used.input_tokens
        self._m.tokens_out += used.output_tokens
        self._m.usd += usd
        Client.spent += usd
        self._m.cut += resp.stop_reason == "max_tokens"
        self._m.refused += resp.stop_reason == "refusal"
        return resp


# ── The voice-command fix ────────────────────────────────────────────

SAID = {"start": "Cleo start.", "cut": "Cleo cut.", "keep": "Cleo keep.",
        "finish": "Cleo finish.", "stop": "Cleo stop.", "go": "Cleo go."}
# the detectors' name of a command
EVENT = {"cut": "restart"}


class Said(NamedTuple):
    kind: str         # start / cut / keep / finish / stop / go
    how: str          # clean / listed / novel
    first: int        # its tokens in the transcript
    last: int
    start: float
    end: float


def session(sentences: list[str], rng: random.Random
            ) -> tuple[dict[str, Any], list[Said]]:
    """A recording of `sentences` with commands said between them: a
    start, then a cut, a keep or a stop … go every two to four sentences,
    a finish. Whisper's words touch, as they do in real transcripts."""
    words: list[dict[str, Any]] = []
    said: list[Said] = []
    t = 0.4

    def say(text: str) -> None:
        nonlocal t
        for token in text.split():
            d = 0.12 + 0.05 * len(token)
            words.append({"word": token, "start": round(t, 2),
                          "end": round(t + d, 2), "probability": 0.9})
            t += d
        t += rng.choice((0.0, 0.05, 0.4))

    def command(kind: str) -> None:
        listed, novel = texts.MISHEARD[kind]
        how = rng.choices(("clean", "listed", "novel"), (3, 4, 3))[0]
        form = {"clean": SAID[kind], "listed": rng.choice(listed),
                "novel": rng.choice(novel)}[how]
        i = len(words)
        say(form)
        said.append(Said(kind, how, i, len(words) - 1, words[i]["start"],
                         words[-1]["end"]))

    command("start")
    left = rng.randint(2, 4)
    for sentence in sentences:
        say(sentence)
        left -= 1
        if left == 0:
            kind = rng.choice(("cut", "keep", "stop"))
            command(kind)
            if kind == "stop":
                say(rng.choice(sentences))
                command("go")
            left = rng.randint(2, 4)
    if said[-1].last == len(words) - 1:
        say(sentences[-1])
    command("finish")
    return {"segments": [{"words": words}]}, said


def heard(transcription: dict[str, Any]) -> list[tuple[str, float, float]]:
    """The commands the analysis finds: (name, start, end)."""
    from src.scene_triggers import plan_scene_cuts
    from src.voice_triggers import collect_whisper_words, detect_voice_triggers
    words = collect_whisper_words(transcription)
    out = [(k, s, e) for k, s, e in plan_scene_cuts(words).events]
    for p in detect_voice_triggers(words, quiet=True):
        if p.kind in ("pair", "stop"):
            out.append(("stop", p.cut_start, p.cut_start + 0.5))
        if p.kind in ("pair", "go"):
            out.append(("go", p.continue_end - 0.5, p.continue_end))
    return out


def score_commands(said: list[Said], found: list[tuple[str, float, float]],
                   corrections: list[dict[str, Any]]) -> dict[str, int]:
    """found / missed by how it was heard, found where none was said,
    and corrections that rewrote speech."""
    out: dict[str, int] = {}
    left = list(found)
    for c in said:
        name = EVENT.get(c.kind, c.kind)
        hit = next((f for f in left if f[0] == name
                    and f[1] < c.end + 0.3 and f[2] > c.start - 0.3), None)
        if hit:
            left.remove(hit)
        out[f"{c.how}:said"] = out.get(f"{c.how}:said", 0) + 1
        out[f"{c.how}:found"] = out.get(f"{c.how}:found", 0) + bool(hit)
    out["false"] = len(left)
    tokens = {i for c in said for i in range(c.first, c.last + 1)}
    out["speech_rewritten"] = sum(
        1 for c in corrections
        if not tokens.intersection(range(c["range"][0], c["range"][1] + 1)))
    return out


def _add(total: dict[str, int], part: dict[str, int]) -> None:
    for k, v in part.items():
        total[k] = total.get(k, 0) + v


def _share(total: dict[str, int], how: str) -> str:
    return f"{how} {total.get(how + ':found', 0)}/{total.get(how + ':said', 0)}"


def commands_line(total: dict[str, int]) -> str:
    return " ".join([*(_share(total, h) for h in ("clean", "listed", "novel")),
                     f"false {total.get('false', 0)}",
                     f"speech rewritten {total.get('speech_rewritten', 0)}"])


def long_scripts() -> list[tuple[str, str, list[str]]]:
    """All German scripts after one another, three times, and the English
    ones: 3,000 and 2,100 words with their commands."""
    return [(f"long-{lang}", lang, 3 * [
        s for _sid, lg, sentences in texts.SCRIPTS if lg == lang
        for s in sentences]) for lang in ("de", "en")]


def run_commands(repeat: int, fix: bool = True, scripts=texts.SCRIPTS
                 ) -> dict[str, int]:
    """Every script `repeat` times, each time with other commands (the
    same ones for every variant). fix=False: the detectors alone."""
    total: dict[str, int] = {}
    for r in range(repeat):
        for sid, lang, sentences in scripts:
            tr, said = session(sentences, random.Random(f"{sid}:{r}"))
            if fix:
                llm.correct_voice_commands(tr, language=lang)
            _add(total, score_commands(said, heard(tr),
                                       tr.get("_command_corrections") or []))
    return total


# ── The caption cleanup ──────────────────────────────────────────────

class Unit(NamedTuple):
    text: str         # as Whisper wrote it
    right: str
    planted: str      # "" / filler / brand / homophone / form


def _plain(text: str) -> str:
    return re.sub(r"[^\w\s']", " ", text.lower()).split().__str__()


def units(sid: str, lang: str, sentences: list[str], rng: random.Random
          ) -> list[Unit]:
    """The script in caption units of three to six words, a third of them
    with one planted mistake."""
    out: list[Unit] = []
    for sentence in sentences:
        words = sentence.split()
        while words:
            n = rng.randint(3, 6)
            part, words = words[:n], words[n:]
            right = " ".join(part)
            pick = rng.random()
            text, planted = right, ""
            pair = next(((a, b) for a, b in texts.HOMOPHONES.get(lang, [])
                         if a in part), None)
            if "Cleo" in part:
                text = right.replace("Cleo", rng.choice(texts.BRANDS))
                planted = "brand"
            elif pair:
                text = " ".join(pair[1] if w == pair[0] else w for w in part)
                planted = "homophone"
            elif pick < 0.15 and lang in texts.FILLERS:
                at = rng.randint(1, len(part)) if len(part) > 1 else 1
                filler = rng.choice(texts.FILLERS[lang])
                text = " ".join(part[:at] + [filler + ","] + part[at:]
                                if at < len(part) else part + [filler])
                planted = "filler"
            elif pick < 0.22 and (part[0] == sentence.split()[0]
                                  or part[-1][-1] in ".!?"):
                text = right[0].lower() + right[1:].rstrip(".!?")
                planted = "form"
            out.append(Unit(text, right, planted))
    return out


def score_cleanup(us: list[Unit], cleaned: dict[int, str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for i, u in enumerate(us):
        now = cleaned.get(i) or u.text
        if u.planted:
            same = (now == u.right if u.planted == "form"
                    else _plain(now) == _plain(u.right))
            _add(out, {f"{u.planted}:said": 1, f"{u.planted}:found": int(same)})
        else:
            _add(out, {"untouched": 1,
                       "harmed": int(_plain(now) != _plain(u.right)),
                       "restyled": int(now != u.right
                                       and _plain(now) == _plain(u.right))})
    return out


def cleanup_line(total: dict[str, int]) -> str:
    return " ".join([*(_share(total, k) for k in
                       ("filler", "brand", "homophone", "form")),
                     f"right units with other words {total.get('harmed', 0)}/"
                     f"{total.get('untouched', 0)}",
                     f"other punctuation {total.get('restyled', 0)}"])


def run_cleanup(repeat: int) -> dict[str, int]:
    total: dict[str, int] = {}
    for r in range(repeat):
        for lang in dict.fromkeys(x[1] for x in texts.SCRIPTS):
            us = [u for sid, lg, sentences in texts.SCRIPTS if lg == lang
                  for u in units(sid, lg, sentences, random.Random(f"{sid}:{r}"))]
            cleaned = llm.cleanup_transcript(
                [{"id": i, "text": u.text} for i, u in enumerate(us)],
                language=lang)
            _add(total, score_cleanup(us, cleaned))
    return total


# ── Hook moments and the social caption ──────────────────────────────

def run_hooks() -> str:
    good = clips = videos = 0
    for lang in ("de", "en"):
        t, phrases = 0.0, []
        for _sid, lg, sentences in texts.SCRIPTS:
            for s in sentences if lg == lang else []:
                d = 0.4 * len(s.split())
                phrases.append({"id": len(phrases), "text": s, "start": t,
                                "end": round(t + d, 2)})
                t = round(t + d + 0.3, 2)
        found = llm.detect_hook_moments(phrases, language=lang)
        starts = {p["start"] for p in phrases}
        ends = {p["end"] for p in phrases}
        videos += 1
        clips += len(found)
        good += sum(c["start"] in starts and c["end"] in ends for c in found)
    return f"videos {videos} clips {clips} on phrase bounds {good}"


def run_social() -> str:
    lines = []
    for sid, lang, sentences in texts.SCRIPTS:
        got = llm.generate_social_caption(" ".join(sentences), language=lang)
        lines.append(f"  {sid}: {len(got['caption'])} | {got['caption']} | "
                     f"{' '.join('#' + h for h in got['hashtags'])}")
    return "\n" + "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--steps", default="commands,long,cleanup,hooks,social")
    ap.add_argument("--repeat", type=int, default=2)
    ap.add_argument("--max-usd", type=float, default=1.5)
    args = ap.parse_args(argv)
    steps = [s for s in args.steps.split(",") if s in VARIANTS]
    real = llm._client()
    if real is None:
        print("no ANTHROPIC_API_KEY", flush=True)
        return 2
    quiet = open(os.devnull, "w")
    run = {
        "commands": lambda **k: commands_line(run_commands(args.repeat, **k)),
        "long": lambda **k: commands_line(run_commands(
            args.repeat, scripts=long_scripts(), **k)),
        "cleanup": lambda: cleanup_line(run_cleanup(args.repeat)),
        "hooks": run_hooks, "social": run_social}

    def silently(fn, **k) -> str:
        """Without the steps' own lines."""
        shown, sys.stdout = sys.stdout, quiet
        try:
            return fn(**k)
        finally:
            sys.stdout = shown
    for step in steps:
        if step in ("commands", "long"):
            print(f"{step} | the detectors alone | "
                  f"{silently(run[step], fix=False)}", flush=True)
        for variant in VARIANTS[step]:
            meter = Meter()
            client = Client(real, meter, args.max_usd)
            llm._client = lambda c=client: c  # type: ignore[assignment]
            with using(step, variant), costs.collecting(meter.booked):
                result = silently(run[step])
            print(f"{step} | {variant.name} | {result} | {meter.line()}",
                  flush=True)
    print(json.dumps({"usd": round(Client.spent, 4)}), flush=True)
    if Client.spent >= args.max_usd:
        print("::warning::stopped at --max-usd: the last lines are not "
              "complete", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
