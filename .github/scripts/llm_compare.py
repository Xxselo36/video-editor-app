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
            what does harm: commands found where none was said, and
            speech the model rewrote.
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
import copy
import json
import os
import random
import re
import statistics
import sys
import time
from pathlib import Path
from typing import Any, NamedTuple

HERE = Path(__file__).resolve().parent
for p in (HERE, HERE.parent.parent):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import llm_compare_texts as texts  # noqa: E402

from backend import llm  # noqa: E402

# USD per million tokens (input, output). Haiku 5.5 costs five times as
# much for a prompt over 100,000 tokens: no call here is that long.
USD = {
    "claude-haiku-4-5": (1.0, 5.0),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-4-6": (3.0, 15.0),
    "claude-sonnet-5-6": (2.0, 10.0),
}


class Variant(NamedTuple):
    name: str
    model: str
    # sent along with the step's own request
    extra: dict[str, Any] = {}
    # tokens on top of the step's max_tokens (thinking counts there)
    room: int = 0


_OFF = {"thinking": {"type": "disabled"}, "output_config": {"effort": "low"}}


def _think(effort: str) -> dict[str, Any]:
    return {"thinking": {"type": "adaptive"},
            "output_config": {"effort": effort}}


VARIANTS: dict[str, list[Variant]] = {
    "commands": [
        Variant("sonnet-4-6 (now)", "claude-sonnet-4-6"),
        Variant("haiku-5-5 no thinking", "claude-haiku-5-5", _OFF),
        Variant("haiku-5-5 low", "claude-haiku-5-5", _think("low"), 4000),
        Variant("haiku-5-5 medium", "claude-haiku-5-5", _think("medium"), 8000),
        Variant("sonnet-5-6 low", "claude-sonnet-5-6", _think("low"), 4000),
    ],
    "cleanup": [
        Variant("haiku-4-5 (now)", "claude-haiku-4-5"),
        Variant("haiku-5-5 no thinking", "claude-haiku-5-5", _OFF),
        Variant("haiku-5-5 low", "claude-haiku-5-5", _think("low"), 4000),
    ],
    "hooks": [
        Variant("haiku-4-5 (now)", "claude-haiku-4-5"),
        Variant("haiku-5-5 low", "claude-haiku-5-5", _think("low"), 4000),
    ],
    "social": [
        Variant("haiku-4-5 (now)", "claude-haiku-4-5"),
        Variant("haiku-5-5 low", "claude-haiku-5-5", _think("low"), 4000),
    ],
}


class SpentEnough(RuntimeError):
    """--max-usd is reached."""


class Meter:
    """What a variant's calls used, and how they ended."""

    def __init__(self) -> None:
        self.calls = self.failed = self.cut = self.refused = 0
        self.tokens_in = self.tokens_out = 0
        self.usd = 0.0
        self.seconds: list[float] = []

    def line(self) -> str:
        s = sorted(self.seconds) or [0.0]
        return (f"calls {self.calls} failed {self.failed} cut {self.cut} "
                f"refused {self.refused} tokens {self.tokens_in}/"
                f"{self.tokens_out} usd {self.usd:.4f} seconds "
                f"median {statistics.median(s):.1f} longest {s[-1]:.1f}")


class Client:
    """Stands in for backend.llm's client: the step's own request, with
    the variant's model and settings."""

    spent = 0.0

    def __init__(self, real, variant: Variant, meter: Meter,
                 max_usd: float) -> None:
        self._real, self._v, self._m = real, variant, meter
        self._max = max_usd
        self.messages = self

    def create(self, **kw):
        if Client.spent >= self._max:
            raise SpentEnough(f"{Client.spent:.2f} USD")
        kw.update(copy.deepcopy(self._v.extra), model=self._v.model)
        kw["max_tokens"] += self._v.room
        t0 = time.monotonic()
        self._m.calls += 1
        try:
            resp = self._real.messages.create(**kw)
        except Exception:
            self._m.failed += 1
            raise
        finally:
            self._m.seconds.append(time.monotonic() - t0)
        used = resp.usage
        rate_in, rate_out = USD[self._v.model]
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


def run_commands(repeat: int, fix: bool = True) -> dict[str, int]:
    """Every script `repeat` times, each time with other commands (the
    same ones for every variant). fix=False: the detectors alone."""
    total: dict[str, int] = {}
    for r in range(repeat):
        for sid, lang, sentences in texts.SCRIPTS:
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
    ap.add_argument("--steps", default="commands,cleanup,hooks,social")
    ap.add_argument("--repeat", type=int, default=2)
    ap.add_argument("--max-usd", type=float, default=1.5)
    args = ap.parse_args(argv)
    steps = [s for s in args.steps.split(",") if s in VARIANTS]
    real = llm._client()
    if real is None:
        print("no ANTHROPIC_API_KEY", flush=True)
        return 2
    if "commands" in steps:
        print(f"commands | the detectors alone | "
              f"{commands_line(run_commands(args.repeat, fix=False))}", flush=True)
    quiet = open(os.devnull, "w")
    for step in steps:
        for variant in VARIANTS[step]:
            meter = Meter()
            client = Client(real, variant, meter, args.max_usd)
            llm._client = lambda c=client: c  # type: ignore[assignment]
            shown, sys.stdout = sys.stdout, quiet   # the steps' own lines
            try:
                result = {
                    "commands": lambda: commands_line(run_commands(args.repeat)),
                    "cleanup": lambda: cleanup_line(run_cleanup(args.repeat)),
                    "hooks": run_hooks, "social": run_social}[step]()
            finally:
                sys.stdout = shown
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
