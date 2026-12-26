"""LLM helper layer — Claude for misheard voice commands, transcript
polish, hook moments and social-media captions.

Soft-fails when ANTHROPIC_API_KEY is missing: callers just get the
original input back, the pipeline continues. This way the web app keeps
working in dev without a key, and any feature using the LLM is opt-in
from the env-config side.

Cost (December 2026, measured live): about 0.2 cents a minute of video,
most of it the voice commands.
"""
from __future__ import annotations

import json
import logging
import math
import os
import random
import re
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, NamedTuple

from backend import costs, errors
from src import command_gate as gate

# Auto-load repo-root .env so direct imports of this module (not just
# via FastAPI) pick up ANTHROPIC_API_KEY.
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass

# Chosen by measuring (OPERATIONS.md, "KI-Modell wechseln"; Dec 2026).
# The voice commands: Sonnet 5.6 finds more of the unusual mishearings
# ("Klick hat." for "Cleo keep.") than Sonnet 4.6 did and far more than
# Haiku 5.5, whose guesses are as good only where the prompt names them.
# The rest: Haiku 5.5, better than Haiku 4.5 at a third of its cost.
_MODEL = "claude-haiku-5-5"
_MODEL_CLEANUP = "claude-haiku-5-5"
_MODEL_COMMAND_FIX = "claude-sonnet-5-6"
_MAX_TOKENS_CLEANUP = 4000
# The caption cleanup goes out in chunks of this many phrases, at most
# _CLEANUP_PARALLEL at a time, and asks back only for the phrases it
# changed: one call with every unit of a 10-min video (~500 units, ~6k
# output tokens) never fit _MAX_TOKENS_CLEANUP nor the 30 s timeout.
# (A chunk takes about 5 s; an hour of speech has some 30 of them.)
_CLEANUP_CHUNK = 100
_CLEANUP_PARALLEL = 8
_MAX_TOKENS_COMMAND_FIX = 2000
_MAX_TOKENS_SOCIAL = 800
_MAX_TOKENS_HOOKS = 2000
# What a model wants beside a step's own request: `send` goes along,
# `room` is added to max_tokens (thinking counts there), `instead` is asked
# when the model declines a text: newer ones check for misuse and can be
# wrong about a harmless video.
_THINK_A_LITTLE = {"thinking": {"type": "adaptive"},
                   "output_config": {"effort": "low"}}
_SETTINGS: dict[str, dict[str, Any]] = {
    "claude-sonnet-5-6": {"send": _THINK_A_LITTLE, "room": 4000,
                          "instead": "claude-sonnet-4-6"},
    "claude-haiku-5-5": {"send": _THINK_A_LITTLE, "room": 4000,
                         "instead": "claude-haiku-4-5"},
}
# The voice-command fix goes out in windows of at most _COMMAND_FIX_WINDOW
# words, about ten minutes of speech (most videos are one), each its own
# call, _COMMAND_FIX_PARALLEL at a time: an hour in one call (~9,000 words)
# once ran into the 30 s timeout, and all its "Cleo cut / keep" corrections
# were lost without a word. Every window also sees _COMMAND_FIX_OVERLAP
# words on each side: a command said across a seam is whole in the window
# that owns its first word, and only that window's correction of it counts.
_COMMAND_FIX_WINDOW = 1500
_COMMAND_FIX_OVERLAP = 40
_COMMAND_FIX_PARALLEL = 4
# Bounded cost: at most this many windows (24,000 words, more than two
# hours of speech); words after them keep what Whisper heard.
_COMMAND_FIX_MAX_WINDOWS = 16
# Bounded time: a window that hasn't started this long after the step
# began is left out (each call is bounded by _TIMEOUT_S and one retry).
_COMMAND_FIX_BUDGET_S = 150.0
_clock = time.monotonic

# Every call here is a soft step (the pipeline goes on without it), and
# they run inside analysis / render slots: the SDK defaults (10 min
# timeout, 2 retries → up to ~30 min) let one slow API episode stall
# every slot. 30 s per attempt and one retry: at most ~1 min per call.
_TIMEOUT_S = 30.0
_MAX_RETRIES = 1
# Too busy (429: also for a sudden jump of requests far below the
# account's limits; 529: overloaded) passes in seconds. A step of the
# analysis waits as long as the answer's retry-after says, between
# _BUSY_WAIT_S, and tries _BUSY_TRIES times in all: without it a video's
# voice commands or caption corrections would be missing. Never longer
# than _BUSY_BUDGET_S after the step began, for all its calls together:
# an analysis is given up only after a quarter of an hour without a word
# (executor_modal.stuck_limit). The steps of an export, which somebody
# waits for, have the one retry of every call.
_BUSY_TRIES = 4
_BUSY_WAIT_S = (10.0, 60.0)
_BUSY_BUDGET_S = 150.0
_sleep = time.sleep


def _client():
    """Lazy-create the Anthropic client (_TIMEOUT_S; the tries are
    _create's, not the SDK's).
    Returns None if no key set."""
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return None
    try:
        import anthropic
        return anthropic.Anthropic(api_key=key, timeout=_TIMEOUT_S,
                                   max_retries=0)
    except Exception as e:
        print(f"[llm] anthropic init failed: {type(e).__name__}",
              flush=True)
        return None


# ── Outages (the WP4 task queue) ─────────────────────────────────────
# The task queue's worker (backend/worker.py) watches the LLM steps of
# one task attempt through an Observer on its thread: every failed call
# is classified (Anthropic's spend limit → the worker holds the analysis
# and the leader opens the `anthropic` breaker; unavailable after its
# retries → the step is left out with a warning), and in degraded
# mode (skip=True) every step is left out at once. Without an Observer —
# the WP1 path, the desktop app — nothing here changes what a call does.

SPEND_LIMIT = "spend_limit"
UNAVAILABLE = "unavailable"
# The key is refused (401 authentication / 403 permission: deleted,
# revoked, no access): every call fails alike until someone sets a
# valid ANTHROPIC_API_KEY — an ERROR line and a processing warning, not
# a silent skip.
AUTH = "auth"
OTHER = "other"


class LLMSpendLimit(RuntimeError):
    """Anthropic refused for the account's spend limit / billing."""


class LLMUnavailable(RuntimeError):
    """Anthropic unreachable, overloaded or rate-limited after its
    retries."""


_UNAVAILABLE_ERRORS = frozenset({
    "RateLimitError", "OverloadedError", "ServiceUnavailableError",
    "InternalServerError", "APIConnectionError", "APITimeoutError",
    "DeadlineExceededError"})
_AUTH_ERRORS = frozenset({"AuthenticationError", "PermissionDeniedError"})
# "You have reached your specified API usage limits: …" (the limit set in
# the Console), "Your credit balance is too low to access …".
_SPEND_LIMIT_WORDS = ("enforced_spend_limit_reached", "spend limit",
                      "api usage limits", "credit balance")


def classify_error(exc: BaseException) -> str:
    """SPEND_LIMIT (the account's: a 429 enforced_spend_limit_reached, a
    billing_error / 402, or a 400 that only its words tell from a bad
    request: the limit the owner set, an empty balance), AUTH (401
    authentication_error / 403 permission_error: the key), UNAVAILABLE
    (rate limits, overload, 5xx, connection problems, timeouts) or OTHER
    (keeps today's soft skip)."""
    status = getattr(exc, "status_code", None)
    body = getattr(exc, "body", None)
    etype = getattr(exc, "type", None)
    if isinstance(body, dict):
        err = body.get("error") if isinstance(body.get("error"), dict) else body
        etype = etype or err.get("type")
    text = " ".join(str(x) for x in (getattr(exc, "message", ""), body, exc)
                    if x).lower()
    if any(words in text for words in _SPEND_LIMIT_WORDS):
        return SPEND_LIMIT
    if etype == "billing_error" or status == 402:
        return SPEND_LIMIT
    if (type(exc).__name__ in _AUTH_ERRORS or status in (401, 403)
            or etype in ("authentication_error", "permission_error")):
        return AUTH
    if type(exc).__name__ in _UNAVAILABLE_ERRORS:
        return UNAVAILABLE
    if isinstance(status, int) and (status >= 500 or status in (408, 409,
                                                                429)):
        return UNAVAILABLE
    return OTHER


class Observer:
    """What the LLM steps of one task attempt ran into."""

    def __init__(self, skip: bool = False) -> None:
        self.skip = skip
        self.skipped: list[str] = []
        self.failed: list[tuple[str, str]] = []
        self.spend_limit = False
        self.detail = ""

    def warnings(self) -> list[str]:
        """processing_warnings: llm_skipped:<step> for every step left
        out (degraded mode, or Anthropic unavailable / at its limit /
        refusing the key)."""
        steps = list(self.skipped) + [
            s for s, kind in self.failed
            if kind in (SPEND_LIMIT, UNAVAILABLE, AUTH)]
        return [f"llm_skipped:{s}" for s in dict.fromkeys(steps)]

    def merge(self, other: "Observer") -> None:
        self.skipped += other.skipped
        self.failed += other.failed
        self.spend_limit = self.spend_limit or other.spend_limit
        self.detail = self.detail or other.detail


_obs = threading.local()
_raw_logged = False


@contextmanager
def observing(observer: Observer) -> Iterator[Observer]:
    """The LLM calls of this thread report to `observer`."""
    prev = getattr(_obs, "observer", None)
    _obs.observer = observer
    try:
        yield observer
    finally:
        _obs.observer = prev


def _observer() -> Observer | None:
    return getattr(_obs, "observer", None)


def _skip(step: str) -> bool:
    """Degraded mode: leave `step` out (recorded as a warning)."""
    obs = _observer()
    if obs is None or not obs.skip:
        return False
    obs.skipped.append(step)
    print(f"[llm] {step} skipped (LLM degraded mode)", flush=True)
    return True


def _failure(exc: BaseException) -> str:
    """A failed call, for the log: its class, the HTTP status and the
    kind (classify_error) — never the message (a provider's answer).
    errors.failure_summary's shape: the one the public diagnose keeps
    (.github/scripts/public_log.py)."""
    return errors.failure_summary(
        exc, status=getattr(exc, "status_code", None) or "-",
        kind=classify_error(exc))


def _note_failure(step: str, exc: BaseException) -> None:
    """A call of `step` failed: classified for the observer (if any); a
    refused key is an ERROR line in any case."""
    global _raw_logged
    kind = classify_error(exc)
    if kind == AUTH:
        line = (f"[llm] ANTHROPIC KEY REJECTED in {step}: "
                f"{type(exc).__name__} "
                f"({getattr(exc, 'status_code', None) or 'no status'}) — "
                "set a valid ANTHROPIC_API_KEY")
        print(line, flush=True)
        logging.getLogger("backend.llm").error(line)
    obs = _observer()
    if obs is None:
        return
    obs.failed.append((step, kind))
    costs.record_event(f"llm_failed:{step}")
    if kind != SPEND_LIMIT:
        return
    obs.spend_limit = True
    obs.detail = obs.detail or f"{type(exc).__name__} in {step}"
    line = f"[llm] SPEND LIMIT hit in {step}: {type(exc).__name__}"
    if not _raw_logged:
        # The exact body isn't verified (WP4 §8.2): the first one is
        # logged as it came (bounded), to confirm the detection.
        _raw_logged = True
        line += f" — first occurrence, raw: {str(getattr(exc, 'body', exc))[:500]}"
    print(line, flush=True)
    logging.getLogger("backend.llm").error(line)


def _busy(exc: BaseException) -> bool:
    """Too many requests at this moment, no limit of the account's."""
    return ((getattr(exc, "status_code", None) in (429, 529)
             or type(exc).__name__ in ("RateLimitError", "OverloadedError"))
            and classify_error(exc) == UNAVAILABLE)


def _busy_wait(exc: BaseException, tries: int) -> float:
    """How long to wait after `tries` busy answers: what the last one asks
    for (retry-after, seconds), else 10, 20, 40 s; some more by chance, so
    that those refused together don't come back together."""
    lo, hi = _BUSY_WAIT_S
    headers = getattr(getattr(exc, "response", None), "headers", None) or {}
    try:
        wait = float(headers.get("retry-after"))
    except (TypeError, ValueError):
        wait = lo * 2 ** (tries - 1)
    return min(hi, max(lo, wait) * random.uniform(1.0, 1.25))


def _create(client, label: str, until: float | None, **request: Any) -> Any:
    """client.messages.create, and once more a second later when the API
    was away for a moment (UNAVAILABLE). `until` (_clock; None: somebody
    waits for this answer): how long it may go on waiting for an API that
    is too busy, up to _BUSY_TRIES tries in all."""
    tries = 0
    while True:
        tries += 1
        try:
            return client.messages.create(**request)
        except Exception as e:
            patient = until is not None and _busy(e)
            wait = _busy_wait(e, tries) if patient else 1.0
            if (classify_error(e) != UNAVAILABLE
                    or tries >= (_BUSY_TRIES if patient else 1 + _MAX_RETRIES)
                    or patient and _clock() + wait > until):
                raise
            print(f"[llm] {label}: {_failure(e)}, try {tries + 1} in "
                  f"{wait:.0f} s", flush=True)
        _sleep(wait)


def _ask(client, step: str, label: str, model: str, max_tokens: int,
         system: str, content: str, until: float | None = None
         ) -> tuple[str, str | None]:
    """One request of `step`: (the answer's text, its stop_reason), its
    cost booked. A failed one is noted (_note_failure) and answers
    ("", None): every step here goes on without its answer. One the model
    declines goes to the model named `instead` (_SETTINGS). `until`: how
    long it may wait for a busy API (_create)."""
    extra = _SETTINGS.get(model, {})
    try:
        resp = _create(
            client, label, until,
            model=model,
            max_tokens=max_tokens + extra.get("room", 0),
            system=system,
            messages=[{"role": "user", "content": content}],
            **extra.get("send", {}),
        )
        costs.record_claude(model, getattr(resp, "usage", None))
        # (By type: an answer can begin with a block of thinking.)
        text = "".join(
            getattr(b, "text", "") for b in (resp.content or [])
            if getattr(b, "type", None) == "text"
        )
        stopped = getattr(resp, "stop_reason", None)
    except Exception as e:
        print(f"[llm] {label} call failed: {_failure(e)}", flush=True)
        _note_failure(step, e)
        return "", None
    if stopped != "refusal":
        return text, stopped
    print(f"[llm] {label} declined by the model", flush=True)
    costs.record_event(f"llm_refused:{step}")
    if not extra.get("instead"):
        return "", stopped
    return _ask(client, step, label, extra["instead"], max_tokens, system,
                content, until)


def _extract_json(text: str) -> Any | None:
    """Pull the first valid JSON object out of the model response.

    Models sometimes wrap JSON in prose or code fences — strip those.
    """
    if not text:
        return None
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    # Find the first {...} block
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None


def _command_fix_system(brand: str, language: str | None) -> str:
    """The command fix's system prompt (the same for every window)."""
    lang_hint = f"Spoken language: {language}." if language else ""
    return f"""You correct misheard voice commands in a video transcript.

The user records short videos with these voice commands to control
editing at recording time:
  '{brand} start'   — begin a take
  '{brand} cut'     — discard the current take, restart
  '{brand} keep'    — commit the current take, next scene
  '{brand} finish'  — end the video
  '{brand} stop'    — mark a bad sentence (paired with 'go')
  '{brand} go'      — resume after 'stop'

Whisper often mishears these in mixed English/German audio. Known patterns:
  - '{brand}' → 'clear', 'clara', 'kleo', 'klio', 'cleer', 'clean', 'kilo'
  - 'start'   → 'ist ab', 'istab', 'is auf', 'ist tough', 'is doof'
  - 'cut'     → 'kutt', 'kot', 'gut', 'kurt', 'schnitt'
  - 'keep'    → 'kip', 'kiep', 'geeb', 'behalten' (DE-legit)
  - 'finish'  → 'finnisch', 'fenish', 'finito', 'finished'
  - 'stop'    → 'stopp', 'top', 'halt'
  - 'go'      → 'goes', 'los', 'weiter', 'gone'

You get the transcript as numbered lines, one sentence each. Find spots
where the user LIKELY said a voice command but Whisper misheard. A
strong signal is a sentence of its own, 2-3 words long and out of place
where it stands, in which:
  1. The first word phonetically resembles '{brand}' (starts with 'k'
     or 'cl' sound, ends in vowel), AND
  2. The following 1-2 words phonetically resemble a command word

Also consider position: video intros often START with a command
('Cleo start'), video ends often FINISH with one ('Cleo finish').

BE CONSERVATIVE. Only correct when you are >90% confident it was a
mangled command. When in doubt, leave the transcript alone — a wrong
correction cuts real content out of the video.

{lang_hint}

Respond with ONLY a JSON object:
{{
  "corrections": [
    {{"line": 42, "heard": "Clear finish.", "command": "finish"}},
    ...
  ]
}}

"line" is the number of the line it begins in, "heard" the misheard
words exactly as they stand there, "command" one of start, cut, keep,
finish, stop, go. Empty corrections list is a valid answer.
"""


def _command_fix_part(lo: int, hi: int, n: int) -> str:
    """What a window's call is told about its place in a long transcript
    (appended to the system prompt; a transcript of one window gets
    nothing)."""
    return (f"\nThis transcript is long, so it comes in parts: this part "
            f"holds words {lo} to {hi - 1} of {n}. A line's number is the "
            f"position of its first word; use it as given. The video starts "
            f"at word 0 and ends at word {n - 1}; a part that begins or ends "
            f"elsewhere begins or ends in the middle of the video.\n")


class _Window(NamedTuple):
    """Tokens [lo, hi) go out in one call; the window owns the
    corrections whose first token is in [own_lo, own_hi) (its own part:
    the rest is the overlap it sees of its neighbours)."""
    lo: int
    hi: int
    own_lo: int
    own_hi: int


def _command_windows(n: int) -> list[_Window]:
    """The calls for a transcript of `n` tokens: equal parts of at most
    _COMMAND_FIX_WINDOW (at most _COMMAND_FIX_MAX_WINDOWS of them — tokens
    after those go nowhere), each seeing _COMMAND_FIX_OVERLAP tokens on
    either side."""
    k = math.ceil(n / _COMMAND_FIX_WINDOW)
    size = (math.ceil(n / k) if k <= _COMMAND_FIX_MAX_WINDOWS
            else _COMMAND_FIX_WINDOW)
    out: list[_Window] = []
    for j in range(min(k, _COMMAND_FIX_MAX_WINDOWS)):
        own_lo, own_hi = j * size, min(n, (j + 1) * size)
        if own_lo >= own_hi:
            break
        out.append(_Window(max(0, own_lo - _COMMAND_FIX_OVERLAP),
                           min(n, own_hi + _COMMAND_FIX_OVERLAP),
                           own_lo, own_hi))
    return out


def _salvage_corrections(text: str) -> list[Any]:
    """The complete entries of an answer's "corrections" list that was
    cut short (max_tokens): those before the cut, in order."""
    m = re.search(r'"corrections"\s*:\s*\[', text or "")
    if not m:
        return []
    decoder = json.JSONDecoder()
    out: list[Any] = []
    pos = m.end()
    while True:
        while pos < len(text) and text[pos] in " \t\r\n,":
            pos += 1
        if pos >= len(text) or text[pos] != "{":
            return out
        try:
            entry, pos = decoder.raw_decode(text, pos)
        except json.JSONDecodeError:
            return out
        out.append(entry)


# A line the model reads: a sentence, or this many words of a longer one.
_LINE_WORDS = 20
_LINE_END = re.compile(r"[.!?…。！？]+[\"'»«“”‘’)\]]*$")
_COMMANDS = ("start", "cut", "keep", "finish", "stop", "go")


def _command_lines(tokens: list[dict]) -> str:
    """`tokens` as the model reads them: a sentence a line, because a
    command is said as one, with the index of its first word in front. (An
    index for every word took seven times as much.)"""
    lines: list[str] = []
    line: list[dict] = []
    for token in tokens:
        line.append(token)
        if len(line) == _LINE_WORDS or _LINE_END.search(token["w"]):
            lines.append(f"{line[0]['i']}: {' '.join(t['w'] for t in line)}")
            line = []
    if line:
        lines.append(f"{line[0]['i']}: {' '.join(t['w'] for t in line)}")
    return "\n".join(lines)


def _where_heard(tokens: list[dict], line: Any, heard: Any,
                 taken: set[int]) -> tuple[int, int] | None:
    """The first and last index of the words `heard`, from the line `line`
    on (Whisper can end a sentence inside a command: the next line counts,
    too). None when they aren't there: then nothing is corrected."""
    want = [w for w in map(gate.normalize, str(heard or "").split()) if w]
    try:
        at = int(line) - tokens[0]["i"]
    except (TypeError, ValueError):
        return None
    # (A command has two or three words: a longer one would cost speech.)
    if not 0 < len(want) <= 4 or not 0 <= at < len(tokens):
        return None
    near = [(t["i"], w) for t in tokens[at:at + 2 * _LINE_WORDS]
            if (w := gate.normalize(t["w"]))]
    for k in range(len(near) - len(want) + 1):
        found = near[k:k + len(want)]
        if ([w for _i, w in found] == want
                and not taken.intersection(i for i, _w in found)):
            return found[0][0], found[-1][0]
    return None


def _command_fix_call(client, system: str, tokens: list[dict],
                      brand: str, until: float | None = None
                      ) -> list[dict[str, Any]]:
    """One command-fix call on `tokens`: the corrections it answered, in
    its order ([] when it fails or finds none), as {start_index, end_index,
    original, corrected_to}. An answer cut at max_tokens keeps its complete
    corrections; one whose words stand nowhere near its line is left out."""
    text, stopped = _ask(client, "command_fix", "command-fix",
                         _MODEL_COMMAND_FIX, _MAX_TOKENS_COMMAND_FIX, system,
                         _command_lines(tokens), until)
    parsed = _extract_json(text)
    answered = (parsed.get("corrections") or []
                if isinstance(parsed, dict) else [])
    if not isinstance(answered, list):
        answered = []
    if stopped == "max_tokens":
        if not isinstance(parsed, dict):
            answered = _salvage_corrections(text)
        print(f"[llm] command-fix answer cut at max_tokens ({len(tokens)} "
              f"tokens): {len(answered)} complete correction(s) kept",
              flush=True)
        costs.record_event("llm_truncated:command_fix")
    out: list[dict[str, Any]] = []
    taken: set[int] = set()
    for c in answered:
        if not isinstance(c, dict) or c.get("command") not in _COMMANDS:
            continue
        found = _where_heard(tokens, c.get("line"), c.get("heard"), taken)
        if found is None:
            costs.record_event("llm_unplaced:command_fix")
            continue
        taken.update(range(found[0], found[1] + 1))
        out.append({"start_index": found[0], "end_index": found[1],
                    "original": str(c["heard"]),
                    "corrected_to": f"{brand} {c['command']}".lower()})
    return out


def _command_fix_answers(client, system: str, indexed: list[dict],
                         windows: list[_Window], brand: str
                         ) -> list[list[dict[str, Any]]]:
    """Each window's corrections, in window order: up to
    _COMMAND_FIX_PARALLEL at a time, each its own call and timeout,
    reporting to the caller's observer and cost bucket — a window not
    started within _COMMAND_FIX_BUDGET_S of the first is left out."""
    started = _clock()
    until = started + _BUSY_BUDGET_S
    if len(windows) == 1:
        w = windows[0]
        return [_command_fix_call(client, system, indexed[w.lo:w.hi], brand,
                                  until)]
    from concurrent.futures import ThreadPoolExecutor
    n = len(indexed)
    obs = _observer()
    late: list[int] = []

    def run(k: int) -> tuple[list[Any], dict[str, float]]:
        w = windows[k]
        if _clock() - started > _COMMAND_FIX_BUDGET_S:
            late.append(k)
            return [], {}
        part = system + _command_fix_part(w.lo, w.hi, n)
        usage: dict[str, float] = {}
        with costs.collecting(usage):
            if obs is None:
                return _command_fix_call(client, part, indexed[w.lo:w.hi],
                                         brand, until), usage
            with observing(obs):
                return _command_fix_call(client, part, indexed[w.lo:w.hi],
                                         brand, until), usage

    with ThreadPoolExecutor(
            max_workers=min(_COMMAND_FIX_PARALLEL, len(windows)),
            thread_name_prefix="llm-cmdfix") as pool:
        results = list(pool.map(run, range(len(windows))))
    for _answer, usage in results:
        costs.merge(usage)
    if late:
        print(f"[cmd-fix] {len(late)} of {len(windows)} windows left out: "
              f"not started within {_COMMAND_FIX_BUDGET_S:.0f} s", flush=True)
        costs.record_event("llm_partial:command_fix")
        if obs is not None:
            obs.skipped.append("command_fix")
    return [answer for answer, _usage in results]


def correct_voice_commands(
    transcription: dict[str, Any],
    language: str | None = None,
    brand: str = "Cleo",
) -> dict[str, Any]:
    """Post-process Whisper transcription to fix misheard voice commands.

    Whisper often mangles 'Cleo <cmd>' in mixed-language audio:
    'Cleo restart' → 'Cleo is what', 'Cleo finish' → 'Clear finish',
    'Cleo start' → 'Cleo ist ab'. Hand-coding every variant is
    whack-a-mole; the LLM sees full context and can identify likely
    commands even in novel mishearings.

    Runs on the raw whisper transcription (segments with per-word
    timestamps). For each identified correction, mutates the affected
    word tokens IN PLACE so downstream voice-trigger / scene-trigger
    detection sees clean command phrases.

    It goes out in overlapping windows of about ten minutes
    (_command_windows, _command_fix_answers): a window's correction
    counts only when its first token is in the window's own part, and
    none touches tokens an earlier window corrected. A window that fails
    (timeout, an error, an answer that isn't JSON) leaves its tokens as
    transcribed — the others still count; one cut at max_tokens keeps its
    complete corrections.

    Args:
        transcription: Whisper output {segments: [{words: [...]}]}.
        language: ISO code hint for the LLM.
        brand: canonical wake word.

    Returns:
        The transcription (same object, mutated) plus a debug list of
        corrections applied under key '_command_corrections'.

    Soft-fails on no key / model error — returns transcription unchanged.
    """
    if not transcription:
        return transcription
    if _skip("command_fix"):
        return transcription
    client = _client()
    if client is None:
        return transcription

    # Flatten all words with global index
    all_words: list[dict[str, Any]] = []
    for seg in transcription.get("segments") or []:
        for w in seg.get("words") or []:
            all_words.append(w)
    if not all_words:
        return transcription

    # Build a compact indexed transcript for the LLM
    indexed = [
        {"i": i, "w": (w.get("word", "") or "").strip()}
        for i, w in enumerate(all_words)
    ]
    system = _command_fix_system(brand, language)
    windows = _command_windows(len(indexed))
    if len(windows) > 1:
        print(f"[cmd-fix] {len(indexed)} tokens in {len(windows)} windows",
              flush=True)
        if windows[-1].own_hi < len(indexed):
            print(f"[cmd-fix] tokens {windows[-1].own_hi} to "
                  f"{len(indexed) - 1} left out: more than "
                  f"{_COMMAND_FIX_MAX_WINDOWS} windows", flush=True)
    answers = _command_fix_answers(client, system, indexed, windows, brand)
    if not any(answers):
        return transcription

    # Apply corrections IN PLACE: replace the text of the token range
    # with the corrected phrase's tokens. Keep original timestamps —
    # the LLM only fixes the word text. Every token of the range is
    # marked `cmd_fix`: the command scan takes it as said
    # (src/command_gate.py), and reads a crammed "cleo keep" as two
    # words (split_tokens).
    applied: list[dict[str, Any]] = []
    # tokens an earlier window corrected (a command seen across a seam)
    taken: set[int] = set()
    dropped = 0
    for win, corrections in zip(windows, answers):
        mine: set[int] = set()
        for c in corrections:
            s_i, e_i = c["start_index"], c["end_index"]
            corrected = c["corrected_to"]
            if not win.own_lo <= s_i < win.own_hi:
                continue            # the window's own commands only
            if taken.intersection(range(s_i, e_i + 1)):
                dropped += 1
                continue

            corr_tokens = corrected.split()
            span = e_i - s_i + 1
            # If the corrected phrase has the same token count as the
            # span, do a 1:1 replace. Otherwise map best-effort: distribute
            # tokens across the span, padding/joining as needed.
            if len(corr_tokens) == span:
                for offset, tok in enumerate(corr_tokens):
                    all_words[s_i + offset]["word"] = tok
            elif len(corr_tokens) < span:
                # Fewer corrected tokens than span → put them in the first
                # slots, mark the rest as empty (they'll be stripped later)
                for offset, tok in enumerate(corr_tokens):
                    all_words[s_i + offset]["word"] = tok
                for offset in range(len(corr_tokens), span):
                    all_words[s_i + offset]["word"] = ""
            else:
                # More corrected tokens than span → cram the extras into
                # the last slot as a single joined word.
                for offset in range(span - 1):
                    all_words[s_i + offset]["word"] = corr_tokens[offset]
                all_words[s_i + span - 1]["word"] = " ".join(corr_tokens[span - 1:])

            for offset in range(span):
                all_words[s_i + offset]["cmd_fix"] = True
            mine.update(range(s_i, e_i + 1))
            applied.append({
                "range": [s_i, e_i],
                "from": c["original"],
                "to": corrected,
            })
        taken |= mine

    if dropped:
        print(f"[cmd-fix] {dropped} correction(s) at a seam left to the "
              "window before", flush=True)
    if applied:
        # where, never what: the corrections quote the transcript
        print(f"[cmd-fix] applied {len(applied)} correction(s) at token "
              f"ranges {[c['range'] for c in applied]}", flush=True)

    transcription["_command_corrections"] = applied
    return transcription


def cleanup_transcript(
    phrases: list[dict],
    language: str | None = None,
    brand: str = "Cleo",
) -> dict[int, str]:
    """Text-only cleanup — typos, brand canonicalization, filler removal.

    Does NOT decide anything about cuts. Long transcripts go out in chunks of _CLEANUP_CHUNK phrases (each its
    own call and timeout, _CLEANUP_PARALLEL at a time); the model answers
    only the phrases it changed. A chunk that fails or is cut short
    leaves its phrases as they are.

    Returns {phrase_id: cleaned_text}. Empty on failure / no key.
    """
    if not phrases:
        return {}
    if _skip("cleanup"):
        return {}
    client = _client()
    if client is None:
        return {}

    payload = [
        {"id": int(p.get("id", i)), "text": (p.get("text", "") or "").strip()}
        for i, p in enumerate(phrases)
    ]
    lang_hint = f"The spoken language is {language}." if language else ""

    system = f"""You are a transcript editor for short-form video.

Clean up each phrase:
- Fix obvious speech-to-text typos (homophones, missed words).
- Canonicalize brand names. The product is called "{brand}" — replace
  misheard variants like "Clio", "Cleyo", "Klio", "Kleo" with "{brand}".
- Restore proper capitalization and end-of-sentence punctuation.
- REMOVE filler vocalisations from the visible text:
    DE: äh, ähm, ähhh, öh, öhm, ehm, hm, hmm, mhm, mmh
    EN: um, uh, uhm, uhh, hmm, hm, er, mhm
  but never a word of the spoken language (Portuguese and German "um",
  Dutch "er" are words).
  Also collapse the resulting extra whitespace. Keep meaningful
  discourse markers ("also", "quasi", "you know") — they're only
  fillers when the speech-cut pipeline agrees.
- DO NOT paraphrase, rewrite, or change meaning. Keep speaker's voice.

{lang_hint}

Respond with ONLY a JSON object in this exact shape, listing ONLY the
phrases you changed (an empty list when none needs a fix):
{{"phrases": [{{"id": 0, "cleaned": "Fixed text."}}, ...]}}
"""

    chunks = [payload[i:i + _CLEANUP_CHUNK]
              for i in range(0, len(payload), _CLEANUP_CHUNK)]
    obs = _observer()
    cleaned: dict[int, str] = {}
    until = _clock() + _BUSY_BUDGET_S
    if len(chunks) == 1:
        cleaned.update(_cleanup_chunk(client, system, chunks[0], until))
        return cleaned
    from concurrent.futures import ThreadPoolExecutor

    def run(chunk: list[dict]) -> tuple[dict[int, str], dict[str, float]]:
        # The worker thread reports to the caller's observer and cost
        # bucket (both are per thread).
        usage: dict[str, float] = {}
        with costs.collecting(usage):
            if obs is None:
                return _cleanup_chunk(client, system, chunk, until), usage
            with observing(obs):
                return _cleanup_chunk(client, system, chunk, until), usage

    with ThreadPoolExecutor(max_workers=min(_CLEANUP_PARALLEL, len(chunks)),
                            thread_name_prefix="llm-cleanup") as pool:
        for part, usage in pool.map(run, chunks):
            cleaned.update(part)
            costs.merge(usage)
    return cleaned


def _cleanup_chunk(client, system: str, chunk: list[dict],
                   until: float | None = None) -> dict[int, str]:
    """One cleanup call: {phrase_id: cleaned_text} of the phrases of
    `chunk` the model changed; {} when it fails."""
    user_msg = json.dumps({"phrases": chunk}, ensure_ascii=False)
    text, stopped = _ask(client, "cleanup", "cleanup", _MODEL_CLEANUP,
                         _MAX_TOKENS_CLEANUP, system, user_msg, until)
    if stopped == "max_tokens":
        print(f"[llm] cleanup answer cut at max_tokens ({len(chunk)} phrases)"
              " — those phrases stay as transcribed", flush=True)
        costs.record_event("llm_truncated:cleanup")

    parsed = _extract_json(text)
    if not isinstance(parsed, dict):
        return {}

    ids = {p["id"] for p in chunk}
    cleaned: dict[int, str] = {}
    for entry in parsed.get("phrases", []) or []:
        try:
            pid = int(entry["id"])
            txt = str(entry.get("cleaned", "")).strip()
            if txt and pid in ids:
                cleaned[pid] = txt
        except (KeyError, TypeError, ValueError):
            continue
    return cleaned


def _nearest(times: list[float], t: float) -> float:
    return min(times, key=lambda x: abs(x - t))


def detect_hook_moments(
    phrases: list[dict],
    language: str | None = None,
    max_clips: int = 3,
    min_seconds: float = 20.0,
    max_seconds: float = 60.0,
) -> list[dict]:
    """Find the top short-form hook moments in a long-form transcript.

    Args:
        phrases: list of {"id": int, "text": str, "start": float, "end": float}
            in final-render timeline order.
        language: ISO code (informs the model).
        max_clips: hard cap on returned clips.
        min_seconds, max_seconds: hook duration window.

    Returns:
        list of {"start": float, "end": float, "title": str, "reason": str}
        in score-desc order. Empty on no-key / failure.
    """
    if not phrases:
        return []
    if _skip("hooks"):
        return []
    client = _client()
    if client is None:
        return []

    payload = [
        {
            "id": p.get("id", i),
            "text": p.get("text", "").strip(),
            "start": float(p.get("start", 0)),
            "end": float(p.get("end", 0)),
        }
        for i, p in enumerate(phrases)
    ]
    lang_hint = f"The content is in {language}." if language else ""
    total_dur = phrases[-1].get("end", 0) if phrases else 0

    system = f"""You are a short-form video producer finding viral hook
moments inside a longer video transcript.

Pick UP TO {max_clips} non-overlapping moments that would each work as
a {int(min_seconds)}-{int(max_seconds)} second standalone clip for
TikTok / Reels / Shorts. Look for:
  - Strong punchlines / surprising statements
  - Concrete wow-facts or counterintuitive claims
  - Emotional peaks (laughter, frustration, excitement)
  - Self-contained mini-stories with setup + payoff

DO NOT pick:
  - Generic intros ("hi guys welcome back")
  - Mid-sentence cutoffs
  - Boring transitions

{lang_hint}
Total transcript duration: {total_dur:.0f}s.

Respond with ONLY a JSON object:
{{
  "clips": [
    {{
      "start": 12.5,
      "end": 42.0,
      "title": "Short clickbait-ish title (under 50 chars)",
      "reason": "Why this is a hook (one sentence)"
    }}
  ]
}}

Use TIME RANGES that align with phrase boundaries — pick a phrase's
start time as your start, a later phrase's end time as your end. Stay
within {int(min_seconds)}-{int(max_seconds)} seconds total per clip.
"""

    user_msg = json.dumps({"phrases": payload}, ensure_ascii=False)
    text, _stopped = _ask(client, "hooks", "hook-detection", _MODEL,
                          _MAX_TOKENS_HOOKS, system, user_msg)
    parsed = _extract_json(text)
    if not isinstance(parsed, dict):
        return []
    out: list[dict] = []
    for c in parsed.get("clips", []) or []:
        try:
            # (from phrase to phrase, as asked: most answers are, and the
            # others would begin or end inside a word)
            s = _nearest([p["start"] for p in payload], float(c["start"]))
            e = _nearest([p["end"] for p in payload], float(c["end"]))
            if e - s < min_seconds * 0.7 or e - s > max_seconds * 1.3:
                continue  # outside acceptable bounds
            out.append({
                "start": round(max(0.0, s), 2),
                "end": round(max(s + 1.0, e), 2),
                "title": str(c.get("title", "Clip"))[:80],
                "reason": str(c.get("reason", "")),
            })
        except (KeyError, TypeError, ValueError):
            continue
    return out[:max_clips]


def generate_social_caption(
    full_transcript: str,
    language: str | None = None,
) -> dict[str, Any]:
    """Generate a short-form caption + hashtags for the final render."""
    if not full_transcript.strip():
        return {"caption": "", "hashtags": []}
    if _skip("caption"):
        return {"caption": "", "hashtags": []}
    client = _client()
    if client is None:
        return {"caption": "", "hashtags": []}

    lang_hint = (
        f"Write the caption in {language}."
        if language else
        "Write the caption in the same language as the transcript."
    )

    system = f"""You write social-media captions for TikTok / Reels / Shorts.

Read the transcript. Return ONE punchy caption (under 220 chars,
hook in the first 6 words, no emojis unless it's the brand vibe)
and 4-6 relevant hashtags.

{lang_hint}

Respond with ONLY a JSON object:
{{"caption": "...", "hashtags": ["tag", "tag"]}}
"""

    text, _stopped = _ask(client, "caption", "social-caption", _MODEL,
                          _MAX_TOKENS_SOCIAL, system, full_transcript[:6000])
    parsed = _extract_json(text)
    if not isinstance(parsed, dict):
        return {"caption": "", "hashtags": []}
    caption = str(parsed.get("caption", "")).strip()
    hashtags = [
        str(h).lstrip("#").strip()
        for h in (parsed.get("hashtags") or [])
        if str(h).strip()
    ]
    return {"caption": caption, "hashtags": hashtags}
