"""The public view of the render app's Modal log, for the diagnose mode
of .github/workflows/modal-deploy.yml.

The repository is public, and so is its Actions log: what this prints
are numbers, codes and fixed words — never content (a transcript, a
caption, an upload's title or position, a file name, an e-mail, a job
id). Deny by default. A line of the app's log (`app`) prints only if it
is

  - a failure line of an operational tag ([analyze], [modal], [render],
    …: TAGS) — the tag on the list and a failure term as a whole word
    ("oom" is not "zoom"; "stopp" is a voice command, no failure). It
    prints up to and with its first failure term; after that only what
    backend/errors.failure_summary writes (classes, a length, codes and
    ffmpeg's own words), an exit code, a duration, "(soft)", or an
    exception's class — anything else is "<withheld>". Content tags
    ([voice-triggers], [phonetic], [mumble], …) and untagged lines never
    print;
  - a Python traceback's header or frame, or an exception's class: its
    message withheld, but for botocore's own "An error occurred (…) when
    calling the … operation: …" when the message is just that;
  - ffmpeg's own error lines ("[ctx @ 0x…] …", "Error opening output
    file …", "Conversion failed!"): paths cut to file names (the
    server's own, which are fixed: source.*, normalized.mp4, mezz.mp4,
    … — an upload's name never reaches a server path), what a filter
    description quotes withheld. ffmpeg's dump of the input is indented:
    never.

Modal's own runtime lines (`system`: an OOM kill, a timeout, a
preemption) print like a tagged line, up to and with their first failure
term, the rest only as above; an exception's message never. Every
printed line is masked (mask: e-mail addresses, GPS positions, runs of
12+ hex digits — job ids: with accounts off a job id is all it takes to
open a project —, Clerk user ids, Modal object ids, quoted text with
spaces) and cut at 300 characters.

Usage: modal app logs cleocuts-render … | python public_log.py app|system
backend/tests/test_wp3_modal_deploy.py runs it on a log full of content.
"""
from __future__ import annotations

import re
import sys

TAGS = ("analyze", "modal", "render", "normalize", "proxy", "smartcam",
        "SmartCam/plugin", "multi-clip", "captions", "fonts", "poster",
        "filmstrip", "thumbnail", "audio", "ears", "groq", "llm", "storage", "media",
        "effects", "hooks", "preview", "precheck")
TAGGED = re.compile(r"^\[(?:%s)\] " % "|".join(map(re.escape, TAGS)))
FAILURE = re.compile(
    r"\b(?:errors?|exception|traceback|timeout|timed out|killed|oom|"
    r"out of memory|fail|failed|failure|cancell?ed|unavailable|refused|"
    r"rejected|exhausted|interrupted|preempted|crash(?:ed)?|given up|"
    r"gave up)\b", re.I)

TRACEBACK = "Traceback (most recent call last):"
FRAME = re.compile(r'^  File "[^"\n]+", line \d+, in [A-Za-z0-9_<>.]+$')
CLASS = r"(?:[A-Za-z_][A-Za-z0-9_]*\.)*[A-Z][A-Za-z0-9_]*"
EXC = (r"(?:[A-Za-z_][A-Za-z0-9_]*\.)*(?:[A-Z][A-Za-z0-9_]*)?"
       r"(?:Error|Exception|Exit|Interrupt|Timeout|NoSuchKey|NotFound|"
       r"Cancelled)")
EXC_LINE = re.compile(rf"^({EXC})(?:: (.*))?$")
# the exception line right after a traceback's frames: any class name
EXC_ANY = re.compile(rf"^({CLASS})(?:: (.*))?$")
# botocore's own message, and nothing before it
BOTOCORE = re.compile(r"^An error occurred \([A-Za-z0-9.]+\) when calling "
                      r"the [A-Za-z]+ operation(?:: .*)?$")
FF_CTX = re.compile(r"^\[[A-Za-z0-9_,:#/.+-]{1,60} @ 0x[0-9a-fA-F]{4,16}\] ")
FF_OWN = re.compile(r"^(?:Error opening (?:input|output) files?|"
                    r"Conversion failed!)")

# What may follow a failure term (errors.failure_summary, an exit code,
# a duration, ffmpeg's own words) — a prefix of the rest is kept as far
# as it matches.
SAFE_REST = re.compile(
    r"(?: \((?:exit|rc|signal)[ =]-?\d+\))?"
    r"(?: after \d+(?:\.\d+)? ?(?:ms|s|min))?"
    r"(?: \(soft\))?"
    rf"(?:: {CLASS}(?: <- {CLASS})* \(\d+ chars\)"
    r"(?: [A-Za-z_]+=[A-Za-z0-9_.:/<>-]*)*)?"
    r"(?: ffmpeg: (?P<ffmpeg>.*))?")
# an exception named next: ": Class: …", ": Class(…)", " (Class: …) …"
NEXT_CLASS = re.compile(rf"^(: | \()({EXC})(: |\(|\)|$)")

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
# (as backend/observability.py: also o'brien@… and jürgen@bücher.…)
EMAIL = re.compile(r"[\w.%+'\u2019-]+@[\w.-]+\.[^\W\d_]{2,}")
LOCATION = re.compile(
    r"[+-][0-9]{2,6}(?:\.[0-9]+)?[+-][0-9]{3,7}(?:\.[0-9]+)?(?:[+-][0-9.]+)?/")
HEX = re.compile(r"[0-9a-fA-F]{12,}")
USER = re.compile(r"user_[A-Za-z0-9]{8,}")
MODAL_ID = re.compile(r"\b(?:fc|ta|in|fu|ap|sb|im|vo|st|di|cs|co)-"
                      r"[0-9A-Za-z]{10,}\b")
# a quote at a word's edge (not the apostrophe of "can't"); with a space
# inside it is text
QUOTED = tuple(
    (q, re.compile(rf"(?<![A-Za-z0-9]){q}([^{q}\n]*){q}(?![A-Za-z0-9])"))
    for q in ("'", '"'))
# ffmpeg's: a path (its file name stays, as src/ffmpeg_utils.ffmpeg_cause
# keeps it), the text a filter description quotes
FF_PATH = re.compile(r"(?:[A-Za-z]:)?(?:[\\/][^\s\\/'\"]+)+[\\/]([^\s\\/'\"]+)")
FF_QUOTES = re.compile(r"\b(around:|near) .*")
WIDTH = 300


def mask(line: str) -> str:
    """`line` without ids, e-mail addresses, positions or quoted text,
    cut at WIDTH."""
    line = EMAIL.sub("<email>", line)
    line = LOCATION.sub("<location>", line)
    line = HEX.sub("<id>", line)
    line = USER.sub("<user>", line)
    line = MODAL_ID.sub("<modal-id>", line)
    for q, quoted in QUOTED:
        line = quoted.sub(lambda m, q=q: m.group(0) if " " not in m.group(1)
                          else f"{q}<text>{q}", line)
    return line[:WIDTH]


def ffmpeg_words(text: str) -> str:
    """ffmpeg's own words: paths cut to file names, no quoted filter
    text."""
    return FF_QUOTES.sub(r"\1 <withheld>", FF_PATH.sub(r"\1", text))


def _exception(m: re.Match) -> str:
    cls, msg = m.group(1), m.group(2)
    if msg is None:
        return cls
    if BOTOCORE.match(msg):
        return f"{cls}: {msg}"
    return f"{cls}: <message withheld>"


def _from_failure(line: str, start: int) -> str | None:
    """`line` up to and with its first failure term (from `start`), then
    only a safe rest (SAFE_REST, an exception's class); None without a
    failure term."""
    f = FAILURE.search(line, start)
    if not f:
        return None
    head, rest = line[:f.end()], line[f.end():]
    m = SAFE_REST.match(rest)
    safe, tail = m.group(0), rest[m.end():]
    if m.group("ffmpeg") is not None:
        safe = safe[:m.start("ffmpeg")] + ffmpeg_words(m.group("ffmpeg"))
    if not tail:
        return head + safe
    c = NEXT_CLASS.match(tail)
    if c is None:
        return f"{head}{safe}: <withheld>"
    sep, cls, after = c.groups()
    if sep == " (":
        return (f"{head}{safe} ({cls}"
                + (": <message withheld>)" if after == ": " else ")"))
    if after == "(":
        return f"{head}{safe}: {cls}(<message withheld>)"
    if after == ": ":
        return f"{head}{safe}: {cls}: <message withheld>"
    if after == "":
        return f"{head}{safe}: {cls}"
    return f"{head}{safe}: <withheld>"


def public_line(line: str) -> str | None:
    """What the diagnose prints of one line of the app's log; None:
    nothing."""
    line = ANSI.sub("", line).rstrip()
    tag = TAGGED.match(line)
    if tag:
        out = _from_failure(line, tag.end())
        return None if out is None else mask(out)
    if line == TRACEBACK:
        return line
    if FRAME.match(line):
        return mask(line)
    m = EXC_LINE.match(line)
    if m:
        return mask(_exception(m))
    if FF_CTX.match(line) or FF_OWN.match(line):
        return mask(ffmpeg_words(line))
    return None


class AppFilter:
    """public_line, plus the one thing it has to remember: a traceback's
    frames. The first unindented line after them is the exception, so its
    class prints whatever it is called (a caption layer's
    subprocess.TimeoutExpired, StopIteration …) — its message never."""

    def __init__(self) -> None:
        self._frames = False

    def __call__(self, raw: str) -> str | None:
        line = ANSI.sub("", raw).rstrip()
        if self._frames:
            if FRAME.match(line) or line.startswith(" "):
                return public_line(raw)    # frames print, source lines not
            self._frames = False
            m = EXC_ANY.match(line)
            if m:
                return mask(_exception(m))
        if line == TRACEBACK:
            self._frames = True
        return public_line(raw)


def system_line(line: str) -> str | None:
    """What the diagnose prints of one of Modal's runtime lines."""
    line = ANSI.sub("", line).rstrip()
    m = EXC_LINE.match(line)
    if m:
        return mask(_exception(m))
    out = _from_failure(line, 0)
    return None if out is None else mask(out)


def keeper(kind: str):
    """The filter of one log: `app` (AppFilter) or `system`."""
    return AppFilter() if kind == "app" else system_line


def filtered(kind: str, text: str) -> list[str]:
    keep = keeper(kind)
    return [out for line in text.splitlines()
            if (out := keep(line)) is not None]


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in ("app", "system"):
        print("usage: public_log.py app|system < log", file=sys.stderr)
        return 2
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    keep = keeper(argv[1])
    for line in sys.stdin:
        got = keep(line)
        if got is not None:
            sys.stdout.write(got + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
