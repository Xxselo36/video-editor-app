#!/usr/bin/env python3
"""Caption font coverage (UT2, CI): no missing glyphs, honest support table.

1. For every preset × the 14 UI languages and Vietnamese where the preset
   is offered (script-support.json: native or fallback, not a gap), the
   language's sample line
   (web/src/lib/captions/samples.json, cased like the preset draws it)
   renders with 0 .notdef: every character resolves to a face of the
   preset's chain (same order as web/src/lib/captions/fonts.ts faceChain)
   whose shipped subset file really has the glyph, and Devanagari runs
   shaped by HarfBuzz produce no glyph 0. A preset that draws the spoken
   word in another face (row "highlightFont") is checked in both chains.
2. The support table matches the fonts' real coverage: "native" iff the
   preset's own font covers the script's alphabet, "fallback" iff only the
   configured same-weight fallback does, "unavailable" otherwise; with a
   highlightFont the lower of the two faces' levels.
   CJK rows are "deferred": those fonts are subset per job (UT3).
3. Every language a row lists under "gaps" (greyed although its script is
   supported) is a real gap: the preset's font (or its highlightFont) lacks
   at least one of that language's letters (LANG_LETTERS), in its file or
   in the subsets served for it. And the other way round: wherever a
   preset is offered for Romanian, Vietnamese or Ukrainian (in docs of
   either version), every one of that language's letters is drawn by a
   face its chain serves (Vietnamese ones from the font's Vietnamese
   subset; Ukrainian's Ґ Є І Ї by every Cyrillic face, fallbacks too).
4. Letters deliberately not counted as a language's letters (NOT_GAPS):
   the faces that lack them are pinned, so a new face without them (or an
   update that adds them) is a decision, not an accident.
5. Docs of version 3 (script-support.json "v3": its fallbacks and levels
   replace the shared ones there): checks 1 and 2 again with those, for
   every preset whose level or fallback changes.
6. The last resort (script-support.json "lastFont", behind every chain):
   its served files have every letter of the languages set in it (script
   "wide": Greek, Azerbaijani, Kazakh …; WIDE_LETTERS) and the signs people
   say that the styles' faces lack (LAST_SIGNS). A caption with one of them
   would else stop the export.

Exit 1 on any failure. Requirements: scripts/requirements-caption-fonts.txt.
"""
from __future__ import annotations

import io
import json
import os
import sys
import unicodedata

from fontTools.ttLib import TTFont

try:
    import uharfbuzz as hb
except ImportError:  # shaping check is skipped, cmap check still runs
    hb = None

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "web", "src", "lib", "captions")
WEB_FONTS = os.path.join(ROOT, "web", "public", "fonts", "captions")
UI_LANGS = ["en", "de", "es", "fr", "pt", "it", "tr", "pl", "nl", "ru", "ja", "ko", "id", "hi"]
# Sample lines checked besides the UI languages: Vietnamese, whose letters a
# font serves in a subset of their own (build-caption-fonts.py "vietnamese").
SAMPLE_LANGS = UI_LANGS + ["vi"]
SCRIPTS = ["latin", "cyrillic", "devanagari"]
ALPHABET = {
    "latin": "AaBbCcÄäÖöÜüßÉéÈèÊêÇçÑñÃãÕõÀàÌìÒòÙùĞğİıŞşĄąĆćĘęŁłŃńŚśŹźŻż",
    "cyrillic": "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯабвгдеёжзийклмнопрстуфхцчшщъыьэюя",
    "devanagari": "अआइईउऊएऐओऔकखगघचछजझटठडढणतथदधनपफबभमयरलवशषसहािीुूेैोौंँः्",
}


# The letters a language needs beyond its script's alphabet: a preset
# offered for it draws all of them, a "gaps" entry means a face lacks one.
# The languages whose letters every preset offered for them must draw:
# Romanian's comma-below letters, Vietnamese, and Ukrainian's Ґ Є І Ї
# (every Cyrillic face a style draws with, fallbacks and the version-3
# Oswald fallback included, must have them).
CHECKED_LETTERS = ("ro", "vi", "uk")
LANG_LETTERS = {
    "ro": "ȘșȚț",
    "vi": "ĂăÂâĐđÊêÔôƠơƯưẠạẢảẤấẦầẨẩẪẫẬậẮắẰằẲẳẴẵẶặẸẹẺẻẼẽẾếỀềỂểỄễỆệỈỉỊịỌọỎỏỐốỒồỔổỖỗỘộỚớỜờỞởỠỡỢợỤụỦủỨứỪừỬửỮữỰựỲỳỴỵỶỷỸỹ",
    "uk": "ҐґЄєІіЇї",
}
# Letters of a language that are NOT gaps, with the faces (of any preset or
# highlightFont) that lack them. Catalan ŀ/Ŀ (U+0140/U+013F, the "ela
# geminada" as one character): speech-to-text writes "l·l" (U+00B7, which
# every face has), so a missing ŀ doesn't grey a style for Catalan. A word
# edited to contain one is set in the last resort, as with any other letter
# the style's face lacks.
NOT_GAPS = {
    "ca": ("ŀĿ", {"instrument-serif-400", "instrument-serif-400i", "jersey-10-400"}),
}
# The letters of the languages no style's face has in full (script "wide"),
# beyond the alphabets above: captions in them are set in the last resort.
WIDE_LETTERS = {
    "el": "ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩαβγδεζηθικλμνξοπρσςτυφχψωΆΈΉΊΌΎΏΪΫάέήίόύώϊϋΐΰ",
    "az": "ƏəĞğIıİiÖöŞşÜüÇçXxQq",
    "kk": "ӘәҒғҚқҢңӨөҰұҮүҺһІі",
    "mn": "ӨөҮүЁё",
    "tg": "ҒғӢӣҚқӮӯҲҳҶҷЪъ",
    "tt": "ӘәӨөҮүҖҗҢңҺһ",
    "ba": "ҒғҘҙҠҡҢңӨөҪҫҮүҺһӘә",
    # tones and dots pile up: the marks on their own too
    "yo": "ẸẹỌọṢṣÀàÁáÈèÉéÌìÍíÒòÓóÙùÚúǸǹŃń\u0300\u0301\u0304\u0323",
    "ln": "ƐɛƆɔÁáÂâǍǎÉéÊêĚěÍíÎîǏǐÓóÔôǑǒÚú\u0301\u0302\u030c",
    "ha": "ƁɓƊɗƘƙƳƴʼ",
}
WIDE_WORDS = "Ẹ̀kọ́ ọ̀rọ̀ ɛlɔngɔ́ mɔ̌ko Ελλάδα Ἀθῆναι Əliyev Қазақстан ʼyanci".split()
LAST_SIGNS = "₀₁₂₃₄₅₆₇₈₉⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻≥≤≈≠√∞⅓⅔⅛½¼¾→←↑↓⇒−×÷±∆∑€₿₽₹₺₴₸′″"
LAST_LETTERS = "πµμΩẞΔλσ"
TTF_DIR = os.path.join(ROOT, "assets", "caption-fonts")


def load(name: str) -> dict:
    with open(os.path.join(LIB, name), encoding="utf-8") as fh:
        return json.load(fh)


FONTS = load("fonts.json")
SUPPORT = load("script-support.json")
SAMPLES = load("samples.json")["samples"]
PRESET_CASE = {}  # filled from presets.ts below


def preset_cases() -> dict[str, str]:
    """font.case per preset, read from presets.ts (no TS runtime needed)."""
    src = open(os.path.join(LIB, "presets.ts"), encoding="utf-8").read()
    out = {}
    for pid in SUPPORT["presets"]:
        i = src.find(f"\n  {pid}: {{")
        j = src.find('case: "', i)
        out[pid] = src[j + 7:src.find('"', j + 7)]
    return out


def parse_range(spec: str) -> set[int]:
    cps = set()
    for part in spec.split(","):
        a, _, b = part.removeprefix("U+").partition("-")
        cps.update(range(int(a, 16), int(b or a, 16) + 1))
    return cps


class Face:
    def __init__(self, font_id: str, subset: str, entry: dict):
        self.key = f"{font_id}:{subset}"
        self.font_id, self.subset = font_id, subset
        self.cps = parse_range(entry["unicodeRange"])
        path = os.path.join(WEB_FONTS, entry["file"])
        font = TTFont(path)
        self.cmap = font.getBestCmap()
        font.flavor = None
        buf = io.BytesIO()
        font.save(buf)
        self.sfnt = buf.getvalue()
        self._hb = None

    def shape_notdef(self, text: str) -> int:
        if hb is None:
            return 0
        if self._hb is None:
            self._hb = hb.Font(hb.Face(hb.Blob(self.sfnt)))
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(self._hb, buf, {})
        return sum(1 for g in buf.glyph_infos if g.codepoint == 0)


FACES: dict[str, Face] = {}


def face(font_id: str | None, subset: str) -> Face | None:
    if not font_id or font_id not in FONTS["fonts"]:
        return None
    entry = FONTS["fonts"][font_id]["subsets"].get(subset)
    if not entry:
        return None
    key = f"{font_id}:{subset}"
    if key not in FACES:
        FACES[key] = Face(font_id, subset, entry)
    return FACES[key]


def script_of(ch: str) -> str | None:
    cp = ord(ch)
    if ("A" <= ch <= "Z") or ("a" <= ch <= "z") or (0xC0 <= cp <= 0x24F and cp not in (0xD7, 0xF7)):
        return "latin"
    if 0x400 <= cp <= 0x52F:
        return "cyrillic"
    if 0x900 <= cp <= 0x97F or 0xA8E0 <= cp <= 0xA8FF or 0x1CD0 <= cp <= 0x1CFF:
        return "devanagari"
    return None


def fallbacks(font_id: str, v: int = 2) -> dict:
    """scripts.ts fontFallbacks: the shared fallbacks, those of version-3 docs on top."""
    base = SUPPORT["fallbacks"].get(font_id, {})
    return {**base, **SUPPORT["v3"]["fallbacks"].get(font_id, {})} if v >= 3 else base


def level(row: dict, preset: str, script: str, v: int = 2) -> str:
    """scripts.ts presetSupport's level for a script (gaps aside), in a doc of version `v`."""
    return (SUPPORT["v3"]["presets"].get(preset, {}).get(script) if v >= 3 else None) or row[script]


def chain(font_id: str, script: str, v: int = 2) -> list[Face]:
    """Mirror of fonts.ts faceChain for the shipped scripts (a doc of version `v`)."""
    out: list[Face] = []
    fb = fallbacks(font_id, v)

    def push(f):
        if f and f not in out:
            out.append(f)

    def for_script(s):
        return (face(font_id, s) or face(fb.get(s), s)
                or face(SUPPORT["lastResort"][s], s))

    push(for_script(script))
    # every face of the font, in the manifest's order (the Vietnamese one too)
    for s in FONTS["fonts"].get(font_id, {}).get("subsets", {}):
        push(face(font_id, s))
    for s in SCRIPTS:
        push(for_script(s))
    return out


def upper(text: str, lang: str) -> str:
    if lang in ("tr", "az"):
        text = text.replace("i", "İ").replace("ı", "I")
    return text.upper()


def lower(text: str, lang: str) -> str:
    """As web/src/lib/captions/scripts.ts lowerText: Turkish and Azeri
    lower I to ı; everywhere İ becomes a plain i (no combining dot)."""
    if lang in ("tr", "az"):
        text = text.replace("I", "ı")
    return text.replace("İ", "i").lower()


def lang_script(lang: str) -> str:
    return SUPPORT["languages"].get(lang, "latin")


def row_fonts(row: dict) -> list[str]:
    """The preset's face, then the spoken word's face if it has its own."""
    return [row["font"]] + ([row["highlightFont"]] if row.get("highlightFont") else [])


def check_sample(preset: str, lang: str, case: str, v: int = 2) -> list[str]:
    problems = []
    for font_id in row_fonts(SUPPORT["presets"][preset]):
        # version-3 fallbacks belong to the style's own face (presets.ts getPreset)
        problems += check_sample_in(preset, lang, case, font_id, v if font_id == SUPPORT["presets"][preset]["font"] else 2)
    return problems


def check_sample_in(preset: str, lang: str, case: str, font_id: str, v: int = 2) -> list[str]:
    text = unicodedata.normalize("NFC", SAMPLES[lang])
    if case == "upper":
        text = upper(text, lang)
    elif case == "lower":
        text = lower(text, lang)
    problems = []
    for word in text.split():
        counts: dict[str, int] = {}
        for ch in word:
            s = script_of(ch)
            if s:
                counts[s] = counts.get(s, 0) + 1
        ws = max(counts, key=lambda s: (counts[s], s == lang_script(lang))) if counts else lang_script(lang)
        faces = chain(font_id, ws if ws in SCRIPTS else "latin", v)
        runs: list[tuple[Face, str]] = []
        for ch in word:
            cp = ord(ch)
            f = next((f for f in faces if cp in f.cps), None)
            if f is None or cp not in f.cmap:
                problems.append(f"{preset}/{lang}{'' if v < 3 else ' (v3)'}: no glyph for {ch!r} (U+{cp:04X}) "
                                f"in {word!r} ({font_id})")
                continue
            if runs and runs[-1][0] is f:
                runs[-1] = (f, runs[-1][1] + ch)
            else:
                runs.append((f, ch))
        for f, run in runs:
            if f.subset == "devanagari" and f.shape_notdef(run):
                problems.append(f"{preset}/{lang}: HarfBuzz .notdef shaping {run!r} with {f.key}")
    return problems


LEVELS = ["unavailable", "fallback", "native"]


def real_level(preset: str, script: str, v: int = 2) -> str:
    """The lower of the levels of the preset's faces (both must draw the
    script), in a doc of version `v` (its fallbacks: the style's own face)."""
    row = SUPPORT["presets"][preset]
    return min((face_level(fid, script, v if fid == row["font"] else 2) for fid in row_fonts(row)), key=LEVELS.index)


def face_level(font_id: str, script: str, v: int = 2) -> str:
    def covers(fid):
        f = face(fid, script)
        return f is not None and all(ord(c) in f.cmap for c in ALPHABET[script])

    if covers(font_id):
        return "native"
    fb = fallbacks(font_id, v).get(script)
    if fb and covers(fb):
        return "fallback"
    return "unavailable"


def served(font_id: str, script: str, cp: int, v: int = 2) -> bool:
    """Whether the face chain of the font for `script` (what a browser and
    the render worker load: its own subsets, the Vietnamese one included,
    then the fallbacks) draws the character from a face that has it."""
    f = next((f for f in chain(font_id, script, v) if cp in f.cps), None)
    return f is not None and cp in f.cmap


def gap_problems(preset: str, row: dict) -> list[str]:
    """A listed gap must be real: one of the preset's faces misses one of
    the language's letters, in its font file or in the subsets served for
    the language (Vietnamese: a face whose file has every letter gets them
    served in its Vietnamese subset)."""
    out = []
    cmaps = {fid: TTFont(os.path.join(TTF_DIR, FONTS["fonts"][fid]["ttf"])).getBestCmap() for fid in row_fonts(row)}
    for lang in row.get("gaps", []):
        letters = LANG_LETTERS.get(lang)
        script = SUPPORT["languages"].get(lang, "latin")
        if not letters:
            out.append(f"gaps: {preset} lists {lang}, which has no LANG_LETTERS")
        elif all(ord(c) in cmap and served(fid, script, ord(c)) for fid, cmap in cmaps.items() for c in letters):
            out.append(f"gaps: {preset} lists {lang}, but {' and '.join(cmaps)} have every {lang} letter, served too")
    return out


def letter_problems(preset: str, row: dict) -> list[str]:
    """Where a preset is offered for a LANG_LETTERS language (its script's
    level is not "unavailable" in docs of version 2 or 3, and the language
    is no gap), each of its faces' chains draws every one of the letters."""
    out = []
    for lang in CHECKED_LETTERS:
        letters = LANG_LETTERS[lang]
        if lang in row.get("gaps", []):
            continue
        script = SUPPORT["languages"].get(lang, "latin")
        for v in (2, 3):
            if level(row, preset, script, v) == "unavailable":
                continue
            for fid in row_fonts(row):
                fv = v if fid == row["font"] else 2
                missing = "".join(c for c in letters if not served(fid, script, ord(c), fv))
                if missing:
                    out.append(f"letters: {preset} is offered for {lang} (docs of version {v}) "
                               f"but {fid}'s chain lacks {missing}")
    return out


def last_problems() -> list[str]:
    """What the last resort must have is in its files, as the engine looks
    for it (the manifest's ranges) and in the files themselves."""
    out = []
    last = SUPPORT["lastFont"]
    faces = [face(last, s) for s in FONTS["fonts"][last]["subsets"]]

    def lacking(chars: str) -> str:
        return "".join(c for c in chars if not any(ord(c) in f.cps and ord(c) in f.cmap for f in faces))

    wide = {lang for lang, script in SUPPORT["languages"].items() if script == "wide"}
    if wide != set(WIDE_LETTERS):
        out.append(f"last resort: WIDE_LETTERS has {sorted(WIDE_LETTERS)}, script-support.json {sorted(wide)}")
    for what, chars in {**WIDE_LETTERS, "latin": ALPHABET["latin"], "cyrillic": ALPHABET["cyrillic"],
                        "signs": LAST_SIGNS, "letters": LAST_LETTERS}.items():
        if missing := lacking(chars):
            out.append(f"last resort: {last} lacks {missing!r} ({what})")
    letters = face(last, "letters")
    for word in WIDE_WORDS:
        if letters.shape_notdef(word):
            out.append(f"last resort: HarfBuzz .notdef shaping {word!r}")
    return out


def not_gap_problems() -> list[str]:
    """The faces that lack a NOT_GAPS language's letters are exactly the pinned ones."""
    out = []
    ids = sorted({fid for row in SUPPORT["presets"].values() for fid in row_fonts(row)})
    cmaps = {fid: TTFont(os.path.join(TTF_DIR, FONTS["fonts"][fid]["ttf"])).getBestCmap() for fid in ids}
    for lang, (letters, pinned) in NOT_GAPS.items():
        lacking = {fid for fid, cmap in cmaps.items() if any(ord(c) not in cmap for c in letters)}
        if lacking != pinned:
            out.append(f"not-gaps: {lang} {letters} is missing from {sorted(lacking)}, pinned {sorted(pinned)}")
    return out


def main() -> int:
    cases = preset_cases()
    errors: list[str] = not_gap_problems() + last_problems()
    checked = deferred = skipped = 0
    v3 = 0
    for preset, row in SUPPORT["presets"].items():
        errors += gap_problems(preset, row)
        errors += letter_problems(preset, row)
        for script in SCRIPTS:
            real = real_level(preset, script)
            if row[script] != real:
                errors.append(f"table: {preset}/{script} says {row[script]}, fonts say {real}")
            # docs of version 3: their levels and fallbacks, where they differ
            if level(row, preset, script, 3) != row[script] or fallbacks(row["font"], 3) != fallbacks(row["font"]):
                real3 = real_level(preset, script, 3)
                if level(row, preset, script, 3) != real3:
                    errors.append(f"table (v3): {preset}/{script} says {level(row, preset, script, 3)}, fonts say {real3}")
        for lang in SAMPLE_LANGS:
            script = lang_script(lang)
            lv = "unavailable" if lang in row.get("gaps", []) else row[script]
            if script == "cjk":
                deferred += lv != "unavailable"
                skipped += lv == "unavailable"
                continue
            if lv != "unavailable":
                errors += check_sample(preset, lang, cases[preset])
                checked += 1
            else:
                skipped += 1
            if lang not in row.get("gaps", []) and level(row, preset, script, 3) != "unavailable" and (
                    level(row, preset, script, 3) != lv or fallbacks(row["font"], 3) != fallbacks(row["font"])):
                errors += check_sample(preset, lang, cases[preset], 3)
                v3 += 1
    for preset in SUPPORT["v3"]["presets"]:
        if preset not in SUPPORT["presets"]:
            errors.append(f"v3: {preset} is not a preset")
    print(f"font coverage: {checked} preset×language samples checked, {skipped} unavailable by design, "
          f"{deferred} CJK deferred (per-job subsets, UT3), {v3} more in docs of version 3"
          f"{'' if hb else ' (uharfbuzz missing: no shaping check)'}")
    if errors:
        print("FAILED:\n  " + "\n  ".join(errors), file=sys.stderr)
        return 1
    print("0 .notdef; the support table matches the fonts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
