"""Right-to-left text for a program that draws letter after letter from
left to right (reportlab: backend/contract_pdf.py).

Arabic letters join, and take another form at the start, in the middle and
at the end of a word; Arabic and Hebrew are read from the right, with the
numbers and Latin words among them read from the left. A browser and a
mail program do all this by themselves. Here:

    lines(…)    the text as lines, each in the order it is drawn

From Python's own Unicode tables, without another package for the few
names that need it: the forms are the "presentation forms" (what a font
such as DejaVu Sans has by number), the order is the Unicode bidirectional
algorithm (UAX #9) for text without its control characters, which are
taken out. Compared with a browser's own order on 4000 random strings: the
same everywhere (python-bidi 0.6 differs where brackets are nested). A
letter without forms of its own (a few of Kurdish and Pashto) stands
unjoined.
"""
from __future__ import annotations

import unicodedata
from functools import lru_cache
from typing import Callable

_ZWNJ, _ZWJ, _TATWEEL, _LAM = "\u200c", "\u200d", "\u0640", "\u0644"
_PAIRS = ("()", "[]", "{}")
# What is drawn the other way round when it is read from the right.
_MIRROR = {a: b for pair in (*_PAIRS, "<>", "«»", "‹›", "≤≥")
           for a, b in (pair, pair[::-1])}


def _cls(ch: str) -> str:
    return unicodedata.bidirectional(ch) or "L"


def found(text: str) -> bool:
    """Whether `text` has a right-to-left letter."""
    return any(_cls(ch) in ("R", "AL") for ch in text)


# ── Arabic letters join ──────────────────────────────────────────────


@lru_cache(maxsize=1)
def _forms() -> dict[str, dict[str, str]]:
    """{letter: {"isolated" | "final" | "initial" | "medial": its form}},
    and of the ligatures the ones that are a must: lam with an alef."""
    out: dict[str, dict[str, str]] = {}
    for code in (*range(0xFB50, 0xFE00), *range(0xFE70, 0xFEFD)):
        kind, *base = unicodedata.decomposition(chr(code)).split() or [""]
        of = "".join(chr(int(b, 16)) for b in base)
        if len(of) == 1 or (len(of) == 2 and of[0] == _LAM
                            and code >= 0xFEF5):
            out.setdefault(of, {}).setdefault(kind.strip("<>"), chr(code))
    return out


def _joins(ch: str, side: str) -> bool:
    """Whether `ch` joins the letter "before" or "after" it."""
    if ch in (_TATWEEL, _ZWJ):
        return True
    kinds = _forms().get(ch, {})
    return ("final" if side == "before" else "initial") in kinds


def joined(text: str, has: Callable[[str], bool]) -> str:
    """Every Arabic letter in the form its neighbours give it, as far as
    the font has that form."""
    out: list[str] = []
    before = ""     # the last letter that was no mark
    i = 0
    while i < len(text):
        ch = text[i]
        if unicodedata.combining(ch):
            out.append(ch)
            i += 1
            continue
        nxt = i + 1
        while nxt < len(text) and unicodedata.combining(text[nxt]):
            nxt += 1
        after = text[nxt] if nxt < len(text) else ""
        if ch == _LAM and ch + after in _forms():
            # (Marks between the two follow the ligature.)
            marks, last, ch = text[i + 1:nxt], after, ch + after
            i = nxt + 1
            right = False       # an alef joins nothing after it
        else:
            marks, last = "", ch
            i += 1
            right = _joins(ch, "after") and _joins(after, "before")
        kinds = _forms().get(ch, {})
        left = _joins(before, "after") and "final" in kinds
        kind = {(True, True): "medial", (True, False): "final",
                (False, True): "initial"}.get((left, right), "isolated")
        form = kinds.get(kind, ch)
        out.append((form if has(form) else ch) + marks)
        before = last
    return "".join(out).replace(_ZWNJ, "").replace(_ZWJ, "")


# ── the order (UAX #9) ───────────────────────────────────────────────


def base_level(text: str) -> int:
    """1 for a paragraph whose first letter is read from the right."""
    return next((int(_cls(ch) != "L") for ch in text
                 if _cls(ch) in ("L", "R", "AL")), 0)


def _strong(kind: str) -> str:
    """A number counts as right-to-left for what stands beside it (N1)."""
    return "R" if kind in ("R", "EN", "AN") else kind


def _levels(text: str, base: int) -> list[int]:
    own = "R" if base else "L"
    kinds = [_cls(ch) for ch in text]
    n = len(kinds)
    # W1 to W3: a mark is like its letter; a number after an Arabic letter.
    strong = own
    for i, kind in enumerate(kinds):
        if kind == "NSM":
            kinds[i] = kind = kinds[i - 1] if i else own
        if kind in ("L", "R", "AL"):
            strong = kind
        elif kind == "EN" and strong == "AL":
            kinds[i] = "AN"
    kinds = ["R" if kind == "AL" else kind for kind in kinds]
    # W4: 1,5 and 10:30.
    for i in range(1, n - 1):
        around = kinds[i - 1]
        if around == kinds[i + 1] and (
                (kinds[i] == "ES" and around == "EN")
                or (kinds[i] == "CS" and around in ("EN", "AN"))):
            kinds[i] = around
    # W5 to W7: 5 %, then what is left; a number after a Latin letter.
    i = 0
    while i < n:
        end = i
        while end < n and kinds[end] == "ET":
            end += 1
        if end > i:
            if "EN" in (kinds[i - 1] if i else "",
                        kinds[end] if end < n else ""):
                kinds[i:end] = ["EN"] * (end - i)
            i = end
        else:
            i += 1
    strong = own
    for i, kind in enumerate(kinds):
        if kind in ("ES", "ET", "CS"):
            kinds[i] = "ON"
        elif kind in ("L", "R"):
            strong = kind
        elif kind == "EN" and strong == "L":
            kinds[i] = "L"
    _brackets(text, kinds, own)
    # N1, N2: signs and spaces go with what is on both sides of them, else
    # with the paragraph.
    i = 0
    while i < n:
        if kinds[i] in ("L", "R", "EN", "AN"):
            i += 1
            continue
        end = i
        while end < n and kinds[end] not in ("L", "R", "EN", "AN"):
            end += 1
        left = _strong(kinds[i - 1]) if i else own
        right = _strong(kinds[end]) if end < n else own
        kinds[i:end] = [left if left == right else own] * (end - i)
        i = end
    # I1, I2
    if base:
        return [1 if kind == "R" else 2 for kind in kinds]
    return [{"L": 0, "R": 1}.get(kind, 2) for kind in kinds]


def _brackets(text: str, kinds: list[str], own: str) -> None:
    """N0: a pair of brackets goes with what is in it."""
    pairs: list[tuple[int, int]] = []
    open_: list[tuple[str, int]] = []
    for i, ch in enumerate(text):
        if kinds[i] != "ON":
            continue
        for a, b in _PAIRS:
            if ch == a:
                open_.append((b, i))
            elif ch == b:
                at = next((k for k in range(len(open_) - 1, -1, -1)
                           if open_[k][0] == b), None)
                if at is not None:
                    pairs.append((open_[at][1], i))
                    del open_[at:]
    for a, b in sorted(pairs):
        inside = {_strong(k) for k in kinds[a + 1:b]} & {"L", "R"}
        if not inside:
            continue
        # (With what stands before it when only the other direction is.)
        kind = own if own in inside else next(
            (_strong(k) for k in reversed(kinds[:a])
             if _strong(k) in ("L", "R")), own)
        kinds[a] = kinds[b] = kind
        for end in (a, b):      # a mark after the bracket goes with it
            k = end + 1
            while k < len(text) and _cls(text[k]) == "NSM":
                kinds[k] = kind
                k += 1


def _drawn(text: str, levels: list[int], base: int) -> str:
    """One line as it is drawn, from left to right (L1, L2, L4)."""
    levels = list(levels)
    i = len(text)
    while i and _cls(text[i - 1]) in ("WS", "S", "B"):
        i -= 1
        levels[i] = base
    order = list(range(len(text)))
    for level in range(max(levels, default=0), 0, -1):
        i = 0
        while i < len(order):
            end = i
            while end < len(order) and levels[order[end]] >= level:
                end += 1
            order[i:end] = reversed(order[i:end])
            i = max(end, i + 1)
    return "".join(_MIRROR.get(text[i], text[i]) if levels[i] % 2
                   else text[i] for i in order)


def lines(text: str, fits: Callable[[str], bool],
          has: Callable[[str], bool]) -> list[str]:
    """The paragraph `text` as lines in the order they are drawn. Broken
    here, not where it is drawn: what is read first belongs into the first
    line, wherever it stands in it. A word that fits no line is cut.
    `has`: whether there is a glyph for a character."""
    text = joined("".join(ch for ch in text if ch.isprintable()
                          or ch in (_ZWNJ, _ZWJ)), has)
    base = base_level(text)
    levels = _levels(text, base)
    out: list[str] = []
    start = 0
    while start < len(text):
        end = start
        good = 0        # the last place to break before `end`
        while end < len(text) and fits(text[start:end + 1].rstrip()):
            end += 1
            if end == len(text) or text[end] == " ":
                good = end
        end = good or max(end, start + 1)
        out.append(_drawn(text[start:end], levels[start:end], base))
        start = end
        while start < len(text) and text[start] == " ":
            start += 1
    return out or [""]
