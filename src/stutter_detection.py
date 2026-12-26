"""Stutter detection — where a speaker breaks off and starts again.

A restart says the same 2-4 words again in quick succession:

    "Es ist ein, es ist ein sehr schönes Thema"
     ^^^^^^^^^^  ← said again at once → the first one is cut

    "Das ist ein guter, das ist ein sehr guter Punkt"
     ^^^^^^^^^^^^^^^^^  ← said again up to where it broke off → cut

Deterministic. No LLM judgment. Runs on Whisper's word timestamps and
returns audio (start, end) ranges to cut.

Every language also says the same words twice where nothing went wrong:
"in the north and in the south", "der Stadt, in der ich lebe", "de los
países víctimas de los efectos", "on and on and on". So words between
the two count as a restart only with a sign of one (_starts_again), and
single words said twice ("ja ja", "sehr, sehr gut") are never cut.
"""
from __future__ import annotations

import unicodedata

from src.filler_detection import NO_SPACES, FillerDetector

_SENTENCE_END = (".", "!", "?", "。", "！", "？", "।", "؟")
_BROKEN_OFF = ("-", "–", "—", "…", "...")
_PAUSE = (",", ";", ":", "，", "、", "،") + _SENTENCE_END + _BROKEN_OFF
# "And": what holds "better and better and better" together.
AND = {"en": "and", "de": "und", "es": "y", "fr": "et", "it": "e", "pt": "e",
       "nl": "en", "pl": "i", "tr": "ve", "ru": "и", "uk": "і", "cs": "a",
       "sv": "och", "da": "og", "no": "og", "fi": "ja", "ro": "și",
       "hu": "és", "ca": "i", "id": "dan"}
# Words nobody ends on: with something else said after them, the speaker
# broke off ("ich gehe ins, ich gehe in die Schule").
_UNFINISHED = {
    "de": frozenset("""eine einen einem einer eines im ins am ans zum zur
        beim vom mein meine meinen meinem meiner dein deine unser unsere
        unseren unserem unserer sehr""".split()),
    "en": frozenset("""the a an my your our their very gonna""".split()),
}
# (… only with a mark after them: "Leute, die in der Stadt …")
_UNFINISHED_AT_A_MARK = {
    "de": frozenset("""der die den dem dass weil ob wenn und oder aber für
        von halt""".split()),
    "en": frozenset("we he she they to and because if just".split()),
    "fr": frozenset("""un une des du au aux le la les mon ma mes ton ta tes
        son sa ses cette ces notre votre leur te me se très""".split()),
    "es": frozenset("un una unos unas el los las al del mi tu su muy".split()),
    "it": frozenset("un una il lo la gli al del della alla nel nella".split()),
    "pt": frozenset("os ao aos do dos da das no na nos nas".split()),
    "nl": frozenset("een de mijn onze".split()),
}
# Put in while the speaker looks for the word: "Ich war, also, ich war da".
_ASIDE = {
    "de": frozenset("also ja nein ne na naja sorry okay".split()),
    "en": frozenset("well so yeah yes no sorry okay right".split()),
}
# Words a clause begins with: they are said again and again only by mistake.
_OPENERS = {
    "de": frozenset("""ich du er sie es wir ihr das die der was wer dann da
        so jetzt wenn weil ein eine in""".split()),
    "en": frozenset("""i you he she it we they this that there what then so
        now if because the a in""".split()),
}
# "To", as in "a poco a poco", "von Zeit zu Zeit zu".
_TO = {"de": "zu", "es": "a", "fr": "à", "it": "a", "pt": "a", "ca": "a",
       "ro": "la"}
_HALT_S = 0.2
_QUOTES = "\"'“”„«»‘’)]」』"
# In languages written without spaces a "word" is a character or two, and
# many a word is two of them said twice (いろいろ, 考虑考虑): there a
# restart is a longer run of characters, said again at once.
_CHARS = (5, 12)


def norm_word(text: str) -> str:
    """Lowercase, letters and digits only, for word equality comparison.
    (With the marks that carry a vowel: without them Hindi "के" and "की"
    would be the same word.)"""
    return "".join(ch for ch in (text or "").lower()
                   if unicodedata.category(ch)[0] in "LMN")


def _collect_words(transcription: dict) -> list[dict]:
    """Flatten the {segments: [{words: [...]}]} shape into one list.

    Each entry: {"word": raw, "norm": normalized, "start": s, "end": e},
    and "hesitates" where a filler follows.
    Pure punctuation and fillers are dropped: "was ich sagen, ähm, was ich
    sagen wollte" and "I was, um, I was" say the same words again at once.
    """
    fillers = [(f.start, f.end) for f in FillerDetector(
        transcription.get("language") or "").detect_fillers(transcription)]
    out: list[dict] = []
    k = 0
    for seg in transcription.get("segments") or []:
        for w in seg.get("words") or []:
            raw = (w.get("word", "") or "").strip()
            norm = norm_word(raw)
            start, end = float(w.get("start") or 0), float(w.get("end") or 0)
            while k < len(fillers) and fillers[k][1] < end:
                k += 1
            if k < len(fillers) and fillers[k][0] <= start:
                if out:
                    out[-1]["hesitates"] = True
                continue
            if not norm:
                continue
            out.append({"word": raw, "norm": norm, "start": start, "end": end})
    return out


def _ends_with(word: dict, marks: tuple[str, ...]) -> bool:
    return word["word"].rstrip(_QUOTES).endswith(marks)


def _ends_sentence(word: dict) -> bool:
    return _ends_with(word, _SENTENCE_END) and not _ends_with(word, _BROKEN_OFF)


def _refrain(words: list[dict], i: int, language: str, before: str) -> int:
    """Where "on and on and on" at `i` ends (the index after it), 0 when
    there is none: one word again and again with the same one between
    ("and" and "to" do it with two of them). `before`: the word before it,
    as far as it stays."""
    j = i + 2
    while (j < len(words) and words[j]["norm"] == words[j - 2]["norm"]
           and not _ends_sentence(words[j - 1])):
        j += 1
    said = j - i
    if said < 4:
        return 0
    pair = (words[i]["norm"], words[i + 1]["norm"])
    openers = _OPENERS.get(language, frozenset())
    halt = _ends_with(words[i + 1], _PAUSE) or words[i + 1].get("hesitates")
    if AND.get(language) == pair[0]:
        # "… and more and more and more", but not "and then and then and
        # then he left" nor "And I, and I, and I went"
        return j if (pair[1] == before or said > 4 and not halt
                     and i > 0 and not _ends_sentence(words[i - 1])
                     and pair[1] not in openers) else 0
    if halt:
        # "years and, um, years and years", "das ist, das ist das Problem"
        return 0
    if AND.get(language) == pair[1] or _TO.get(language) in pair:
        return j
    # "Step by step by step", but not "das ist das ist das Problem"
    return j if said % 2 and pair[0] not in openers else 0


def _starts_again(words: list[dict], i: int, n: int, j: int,
                  language: str) -> bool:
    """Does the speaker start again at `j` with the `n` words said at `i`
    (words[i:i + n] == words[j:j + n])?"""
    said = words[i:i + n]
    norms = [w["norm"] for w in said]
    if len(set(norms)) == 1 or all(t.isdigit() for t in norms):
        return False        # "no, no, no, no", "0 30 0 30"
    last = words[j - 1]
    between = words[i + n:j]
    if any(_ends_sentence(w) for w in words[i:j - 1] + words[j:j + n - 1]):
        return False
    if (_ends_sentence(last) and i > 0 and not _ends_sentence(words[i - 1])):
        # "… what a constitution is. A constitution is …": a new sentence
        return False
    if not between:
        # "Come on, come on!", "If you know, you know."
        return not (_ends_with(words[j + n - 1], ("!", "！"))
                    or i > 0 and words[i - 1]["norm"] in ("if", "wenn")
                    and _ends_sentence(words[j + n - 1]))
    if _ends_with(last, _BROKEN_OFF):
        return True
    halt_inside = any(_ends_with(w, _PAUSE) for w in words[i:j - 1])
    halt = _ends_with(last, _PAUSE)
    if halt_inside and not halt:
        # "… of the plane, the speed of the plane": it breaks elsewhere
        return False
    if (last["norm"] in _UNFINISHED.get(language, ())
            or halt and last["norm"] in _UNFINISHED_AT_A_MARK.get(language, ())):
        return True
    if (len(between) == 1 and halt and halt_inside
            and last["norm"] in _ASIDE.get(language, ())):
        return True
    if (n >= 3 and len(between) <= 2 and last["norm"] != AND.get(language)
            and not halt and words[j]["start"] - last["end"] >= _HALT_S):
        # a halt where no mark belongs
        return True
    after: list[str] = []
    for w in words[j + n:j + n + len(between) + 2]:
        after.append(w["norm"])
        if _ends_sentence(w):
            break
    rest = [w["norm"] for w in between]
    # said again up to where it broke off …
    if after[:len(rest)] == rest:
        return True
    # … with a word or two put in (of a phrase: "in the cortex, in the
    # motor cortex" only says it better) …
    if n >= 3 and any(after[k:k + len(rest)] == rest for k in (1, 2)):
        return True
    # … or with the word it broke off in whole
    return (len(after) >= len(rest) and after[:len(rest) - 1] == rest[:-1]
            and len(rest[-1]) >= 2 and after[len(rest) - 1].startswith(rest[-1]))


def find_stutter_cuts(
    transcription: dict,
    min_ngram_size: int = 2,
    max_ngram_size: int = 4,
    max_gap_seconds: float = 1.0,
) -> list[tuple[float, float]]:
    """Find stutter repetitions in a Whisper transcription.

    For each position i, checks whether words[i:i+n] is said again right
    after itself, or a few words later (_starts_again). Greedy on N:
    tries longest ngrams first so "es ist ein, es ist ein" fires as a
    3-word match rather than a 2-word one.

    The cut range spans from A's start to B's start — that swallows
    any pause between A and B so the video doesn't hang on dead air.

    Args:
        transcription: Whisper result dict with .segments[].words[].
        min_ngram_size: shortest phrase considered a stutter. Default 2
            avoids cutting emphatic single-word repeats ("ja ja").
        max_ngram_size: longest phrase considered. Default 4 covers
            typical restart patterns.
        max_gap_seconds: how far after A's end B may start and still
            count as a stutter. Real restarts happen fast (<1s).

    Returns: list of (start, end) audio ranges to cut, in encounter
    order (may overlap if the same word position anchored multiple
    matches — the caller's segment-cutter handles overlaps).
    """
    words = _collect_words(transcription)
    language = transcription.get("language") or ""
    chars = language in NO_SPACES
    if chars:
        min_ngram_size, max_ngram_size = _CHARS
    if len(words) < 2 * min_ngram_size:
        return []

    cuts: list[tuple[float, float]] = []
    consumed: set[int] = set()

    i = 0
    while i < len(words):
        if i in consumed:
            i += 1
            continue

        refrain = _refrain(words, i, language, words[i - 1]["norm"]
                           if i and i - 1 not in consumed else "")
        if refrain:
            i = refrain
            continue

        matched = False
        for n in range(max_ngram_size, min_ngram_size - 1, -1):
            if i + 2 * n > len(words):
                continue

            a = words[i:i + n]
            # A short lookahead window for B — allow a few words between
            # A and B. max_gap_seconds enforces time separation.
            max_j = min(i + n + (1 if chars else max(n, 3)),
                        len(words) - n + 1)
            for j in range(i + n, max_j):
                b = words[j:j + n]
                if b[0]["start"] - a[-1]["end"] > max_gap_seconds:
                    break
                if (all(a[k]["norm"] == b[k]["norm"] for k in range(n))
                        and _starts_again(words, i, n, j, language)):
                    cut_start = a[0]["start"]
                    cut_end = b[0]["start"]
                    if cut_end > cut_start:
                        cuts.append((round(cut_start, 3),
                                    round(cut_end, 3)))
                    for k in range(i, i + n):
                        consumed.add(k)
                    i = j  # continue scanning from B onwards
                    matched = True
                    break
            if matched:
                break

        if not matched:
            if (i + 1 < len(words) and words[i]["norm"] == words[i + 1]["norm"]
                    and all(w.get("hesitates") for w in words[i:i + 2])
                    and words[i + 1]["start"] - words[i]["end"]
                    <= 2 * max_gap_seconds):
                # "und äh, und äh dann"
                cuts.append((round(words[i]["start"], 3),
                             round(words[i + 1]["start"], 3)))
            i += 1

    return cuts
