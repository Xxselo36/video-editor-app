#!/usr/bin/env python3
"""Caption fonts for the v2 caption engine (UT2): web subsets + metric tables.

The caption engine (web/src/lib/captions/) lays text out from metric tables
instead of asking the canvas (ctx.measureText differs between Skia, CoreText
and FreeType), so line breaks and word positions are identical in Chrome,
Safari and on the render worker. This script produces those tables and the
web font files from the static TTFs in assets/caption-fonts/.

Outputs (committed; the --check mode keeps them honest in CI):
  web/public/fonts/captions/LICENSES/   the licence of every served font
      (copied from assets/caption-fonts/LICENSES/): it goes with the files.
      NOTICE.txt next to them says per font which files are served, the
      upstream font, its copyright line and what this build changed
      (subset, instanced, renamed, features removed), as the OFL and
      Apache-2.0 §4(b) ask of modified versions.
  web/public/fonts/captions/<font>.<subset>.woff2   latin (+ latin-ext) and
      cyrillic subsets; devanagari as .ttf, because the engine shapes
      Devanagari with HarfBuzz (web/src/lib/captions/shape-hb.ts), which
      needs sfnt bytes — the browser loads that one file for drawing and
      shaping; so are all subsets of a font laid out with HarfBuzz
      widths (Font.shaped: Pacifico). A "vietnamese" subset for every font that has all of
      Vietnamese's letters: only the letters the latin subset lacks (and
      the tone marks), loaded only for a caption that has them. And the
      last resort (Font.last): "letters" and "signs", what no other face
      has (CO₂, ≥, √, Greek, ə), loaded only for a text that needs it.
  web/src/lib/captions/fonts.json   manifest (families, files, unicode
      ranges, hashes, unitsPerEm, ascender, descender, capHeight, xHeight)
      and per font the name of its metric file.
  web/src/lib/captions/face-metrics/<font>.json   the metric tables of one
      font: advances per codepoint of the shipped subsets and GPOS pair
      kerning flattened to those codepoints (stored as exact class tables:
      codepoints with identical kerning rows or columns share a class), and
      the ink extents of its letters (backend/font_metrics.py ink_table: how
      far they reach above and below the baseline, for boxes sized from the
      real ink).
      One file per font, loaded with the font (metrics.ts loadFontMetrics),
      so a caption downloads only the tables of the faces it can draw with.
  web/src/lib/captions/face-metrics/index.ts   the import map of those
      files (static specifiers, so every bundler splits them).

Modes:
  build-caption-fonts.py            write the outputs
  build-caption-fonts.py --check    rebuild in memory; exit 1 if a committed
                                    output differs, a TTF or licence doesn't
                                    match assets/caption-fonts/SOURCES.md,
                                    a size budget is broken, a served
                                    subset draws words at other widths
                                    than the metric tables (SHAPED_DRIFT),
                                    or a font in docs/ or web/ (file or
                                    data: URI) lacks its licence records
                                    or carries a Reserved Font Name
  build-caption-fonts.py --fetch    download the pinned upstream files
                                    (google/fonts @ GF_COMMIT), instantiate
                                    the variable fonts to static weights
                                    (bake_rvrn where a Font says so) and
                                    write assets/caption-fonts/ (TTFs,
                                    LICENSES/, SOURCES.md). Needs network.

Licences: every subset keeps the name records 0-6 and 13/14 (licence
description and URL). A font whose name is a Reserved Font Name of its OFL
(Playfair Display) is renamed in its instance (Font.names), and its engine
id, files and CSS families don't carry the name either.

Budgets (review C17): the default style's font (Power: Montserrat Black,
latin subset) <= 60 KB; the latin subsets of all preset fonts <= 600 KB;
the last resort, both files, <= 90 KB.

Requirements: scripts/requirements-caption-fonts.txt (pinned: the woff2
bytes depend on the fontTools and Brotli versions).
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import os
import re
import ssl
import sys
import tempfile
import unicodedata
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from fontTools.ttLib import TTFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
# The table and subset helpers are shared with the per-job CJK subsets
# (backend/font_subset.py): one implementation, one format.
from backend.font_metrics import (  # noqa: E402
    flatten_kerning,
    ink_table,
    kerning_classes,
    layout_feature_tags,
    make_subset,
    range_string,
    runs,
    sha256,
    vertical_metrics,
)
TTF_DIR = os.path.join(ROOT, "assets", "caption-fonts")
LICENSE_DIR = os.path.join(TTF_DIR, "LICENSES")
SOURCES_MD = os.path.join(TTF_DIR, "SOURCES.md")
WEB_FONT_DIR = os.path.join(ROOT, "web", "public", "fonts", "captions")
FONTS_JSON = os.path.join(ROOT, "web", "src", "lib", "captions", "fonts.json")
METRICS_DIR = os.path.join(ROOT, "web", "src", "lib", "captions", "face-metrics")
METRICS_INDEX = "index.ts"
WEB_FONT_URL = "/fonts/captions/"

# google/fonts is the upstream for every family; pinned so a rebuild is
# reproducible. METADATA.pb in each family folder names the designer repo.
GF_COMMIT = "23e54b51ddffbc7713c583748e3bd86f62b1fa4a"
GF_RAW = f"https://raw.githubusercontent.com/google/fonts/{GF_COMMIT}/"

KB = 1024
BUDGET_DEFAULT_FONT = 60 * KB  # Power's font, latin subset
BUDGET_LATIN_TILES = 600 * KB  # latin subsets of all preset fonts
BUDGET_LAST = 90 * KB  # the last resort (Font.last), both files
DEFAULT_FONT = "montserrat-900"


# Ligatures that make words narrower than the metric tables (which add up
# single advances): left out of the served subsets of the fonts that have
# such ligatures for ordinary words (Oswald, Instrument Serif: "fi", "ff").
NO_LIGATURES = ("liga", "dlig", "clig")


@dataclass(frozen=True)
class Font:
    id: str  # engine font id (also the CSS family, prefixed "cc-")
    file: str  # static TTF in assets/caption-fonts/
    name: str  # human name
    weight: int
    italic: bool
    source: str  # path in google/fonts
    license: str  # licence path in google/fonts
    license_file: str  # name under assets/caption-fonts/LICENSES/
    spdx: str
    instance: dict = field(default_factory=dict)  # VF axis location, or {} if static upstream
    note: str = ""
    # (family, style) for instances the VF's STAT table cannot name, and for
    # renamed fonts (a Reserved Font Name may not name a modified version)
    names: tuple[str, str] | None = None
    # why the font is renamed (SOURCES.md "How"), if it is
    renamed: str = ""
    # layout features left out of the served subsets: ligatures that change
    # word widths against the metric tables (which sum single advances)
    drop_features: tuple[str, ...] = ()
    # the upstream family, for fonts named by this build (LICENSES/NOTICE.txt)
    original: str = ""
    # apply the instance's required variation alternates (an 'rvrn' feature
    # of single substitutions left by the instancer) to its character map, so
    # the metric tables measure the glyphs every shaper draws (bake_rvrn)
    bake_rvrn: bool = False
    # laid out with HarfBuzz widths, not the metric tables: a face that keeps
    # width-changing contextual forms (Pacifico's calt). Its subsets are served
    # as .ttf (the bytes the browser draws with feed HarfBuzz too) and marked
    # "shaped" in fonts.json (metrics.ts measureText, fonts.ts ensureFonts).
    # Only for faces no shipped style lays out with the tables: turning it on
    # for one moves that style's words.
    shaped: bool = False
    # the last resort (script-support.json "lastFont"): behind every face
    # chain, for what no other face has. Served as LAST_SUBSETS instead of a
    # subset per script, and with the default features alone (LAST_FEATURES)
    last: bool = False


FONTS: list[Font] = [
    Font("montserrat-900", "Montserrat-Black.ttf", "Montserrat Black", 900, False,
         "ofl/montserrat/Montserrat[wght].ttf", "ofl/montserrat/OFL.txt", "Montserrat-OFL.txt", "OFL-1.1",
         {"wght": 900}),
    Font("montserrat-800", "Montserrat-ExtraBold.ttf", "Montserrat ExtraBold", 800, False,
         "ofl/montserrat/Montserrat[wght].ttf", "ofl/montserrat/OFL.txt", "Montserrat-OFL.txt", "OFL-1.1",
         {"wght": 800}),
    Font("luckiest-guy-400", "LuckiestGuy-Regular.ttf", "Luckiest Guy", 400, False,
         "apache/luckiestguy/LuckiestGuy-Regular.ttf", "apache/luckiestguy/LICENSE.txt",
         "LuckiestGuy-LICENSE.txt", "Apache-2.0"),
    Font("bangers-400", "Bangers-Regular.ttf", "Bangers", 400, False,
         "ofl/bangers/Bangers-Regular.ttf", "ofl/bangers/OFL.txt", "Bangers-OFL.txt", "OFL-1.1"),
    Font("poppins-800", "Poppins-ExtraBold.ttf", "Poppins ExtraBold", 800, False,
         "ofl/poppins/Poppins-ExtraBold.ttf", "ofl/poppins/OFL.txt", "Poppins-OFL.txt", "OFL-1.1"),
    Font("poppins-900", "Poppins-Black.ttf", "Poppins Black", 900, False,
         "ofl/poppins/Poppins-Black.ttf", "ofl/poppins/OFL.txt", "Poppins-OFL.txt", "OFL-1.1"),
    Font("inter-display-700", "InterDisplay-Bold.ttf", "Inter Display Bold", 700, False,
         "ofl/inter/Inter[opsz,wght].ttf", "ofl/inter/OFL.txt", "Inter-OFL.txt", "OFL-1.1",
         {"wght": 700, "opsz": 32},
         "Inter Bold at the display optical size (opsz 32, = upstream's Inter Display Bold): the size "
         "browsers pick automatically for text >= 32 px, and the look of the approved lab gallery. "
         "Named by the script (the VF's STAT table has no opsz=32 value).",
         ("Inter Display", "Bold"), original="Inter"),
    Font("anton-400", "Anton-Regular.ttf", "Anton", 400, False,
         "ofl/anton/Anton-Regular.ttf", "ofl/anton/OFL.txt", "Anton-OFL.txt", "OFL-1.1"),
    Font("rubik-800", "Rubik-ExtraBold.ttf", "Rubik ExtraBold", 800, False,
         "ofl/rubik/Rubik[wght].ttf", "ofl/rubik/OFL.txt", "Rubik-OFL.txt", "OFL-1.1",
         {"wght": 800}),
    Font("elegant-serif-800i", "ElegantSerif-ExtraBoldItalic.ttf", "CC Elegant Serif ExtraBold Italic",
         800, True, "ofl/playfairdisplay/PlayfairDisplay-Italic[wght].ttf", "ofl/playfairdisplay/OFL.txt",
         "PlayfairDisplay-OFL.txt", "OFL-1.1", {"wght": 800},
         "Playfair Display ExtraBold Italic (wght 800 of the italic VF), renamed CC Elegant Serif: "
         "\"Playfair Display\" is a Reserved Font Name of its OFL, so a modified version (instance, subset) "
         "may not carry it. Glyphs, advances and kerning are the original's; the copyright line stays.",
         ("CC Elegant Serif", "ExtraBold Italic"), "renamed: Reserved Font Name", original="Playfair Display"),
    # catalogue v2, wave 2
    Font("oswald-700", "Oswald-Bold.ttf", "Oswald Bold", 700, False,
         "ofl/oswald/Oswald[wght].ttf", "ofl/oswald/OFL.txt", "Oswald-OFL.txt", "OFL-1.1",
         {"wght": 700}, drop_features=NO_LIGATURES),
    Font("instrument-serif-400", "InstrumentSerif-Regular.ttf", "Instrument Serif", 400, False,
         "ofl/instrumentserif/InstrumentSerif-Regular.ttf", "ofl/instrumentserif/OFL.txt",
         "InstrumentSerif-OFL.txt", "OFL-1.1", drop_features=NO_LIGATURES),
    Font("baloo-2-800", "Baloo2-ExtraBold.ttf", "Baloo 2 ExtraBold", 800, False,
         "ofl/baloo2/Baloo2[wght].ttf", "ofl/baloo2/OFL.txt", "Baloo2-OFL.txt", "OFL-1.1",
         {"wght": 800}),
    Font("native-sans-700", "CCNativeSans-Bold.ttf", "CC Native Sans Bold", 700, False,
         "ofl/tiktoksans/TikTokSans[opsz,slnt,wdth,wght].ttf", "ofl/tiktoksans/OFL.txt",
         "CCNativeSans-OFL.txt", "OFL-1.1", {"wght": 700, "wdth": 100, "opsz": 36, "slnt": 0},
         "TikTok Sans (google/fonts ofl/tiktoksans) instanced at opsz 36, wdth 100, wght 700 and named "
         "CC Native Sans, so no platform name is in our ids, files or CSS; its copyright line and licence "
         "are the original's. The served subsets leave out 'calt', whose arrows and dash sequences change "
         "widths against the metric tables.",
         ("CC Native Sans", "Bold"), "renamed: no platform name in ids, files or CSS",
         drop_features=("calt",), original="TikTok Sans"),
    # catalogue v2, wave 3a
    Font("montserrat-300", "Montserrat-Light.ttf", "Montserrat Light", 300, False,
         "ofl/montserrat/Montserrat[wght].ttf", "ofl/montserrat/OFL.txt", "Montserrat-OFL.txt", "OFL-1.1",
         {"wght": 300}),
    Font("instrument-serif-400i", "InstrumentSerif-Italic.ttf", "Instrument Serif Italic", 400, True,
         "ofl/instrumentserif/InstrumentSerif-Italic.ttf", "ofl/instrumentserif/OFL.txt",
         "InstrumentSerif-OFL.txt", "OFL-1.1", drop_features=NO_LIGATURES),
    Font("pacifico-400", "Pacifico-Regular.ttf", "Pacifico", 400, False,
         "ofl/pacifico/Pacifico-Regular.ttf", "ofl/pacifico/OFL.txt", "Pacifico-OFL.txt", "OFL-1.1",
         note="Keeps calt (word-final letter forms) and liga: without calt every word ends in a connecting "
              "stroke that reaches into the next word. Its drawn widths differ from the metric tables (single "
              "advances + kerning) by up to 12 %, so it is laid out with HarfBuzz widths (shaped): its subsets "
              "are served as TrueType, for the browser and HarfBuzz alike.",
         shaped=True),
    Font("gloria-hallelujah-400", "GloriaHallelujah.ttf", "Gloria Hallelujah", 400, False,
         "ofl/gloriahallelujah/GloriaHallelujah.ttf", "ofl/gloriahallelujah/OFL.txt",
         "GloriaHallelujah-OFL.txt", "OFL-1.1"),
    Font("fraunces-900s", "Fraunces-SoftBlack.ttf", "Fraunces Soft Black", 900, False,
         "ofl/fraunces/Fraunces[SOFT,WONK,opsz,wght].ttf", "ofl/fraunces/OFL.txt", "Fraunces-OFL.txt", "OFL-1.1",
         {"wght": 900, "SOFT": 100, "WONK": 0, "opsz": 144},
         "Fraunces at wght 900, SOFT 100, WONK 0, opsz 144. The instance keeps the variable font's alternates "
         "for that location as a required 'rvrn' feature; the build applies them to its character map, so the "
         "metric tables measure the glyphs every shaper draws.", bake_rvrn=True),
    Font("courier-prime-700", "CourierPrime-Bold.ttf", "Courier Prime Bold", 700, False,
         "ofl/courierprime/CourierPrime-Bold.ttf", "ofl/courierprime/OFL.txt", "CourierPrime-OFL.txt", "OFL-1.1"),
    Font("jersey-10-400", "Jersey10-Regular.ttf", "Jersey 10", 400, False,
         "ofl/jersey10/Jersey10-Regular.ttf", "ofl/jersey10/OFL.txt", "Jersey10-OFL.txt", "OFL-1.1"),
    Font("vt323-400", "VT323-Regular.ttf", "VT323", 400, False,
         "ofl/vt323/VT323-Regular.ttf", "ofl/vt323/OFL.txt", "VT323-OFL.txt", "OFL-1.1",
         drop_features=NO_LIGATURES),
    # The last resort: no caption may fail to export because of a character.
    # The file is inter-display-700's; an id of its own keeps its tables (the
    # wide alphabets) out of what every caption downloads.
    Font("last-resort-700", "InterDisplay-Bold.ttf", "Inter Display Bold", 700, False,
         "ofl/inter/Inter[opsz,wght].ttf", "ofl/inter/OFL.txt", "Inter-OFL.txt", "OFL-1.1",
         {"wght": 700, "opsz": 32},
         names=("Inter Display", "Bold"), original="Inter", last=True),
]

# CJK fallbacks are subset per job from the transcript's characters (UT3,
# backend/font_subset.py): a full Noto Sans CJK face is several MB. Declared
# here so the engine knows the family and can degrade gracefully until a
# job's subset (and its metrics, same format as a "fonts" entry) arrives.
# --fetch writes their static 800 instances to assets/caption-fonts/cjk/
# (22.6 MB together), which the backend image ships for the subsetting.
DEFERRED = {
    "noto-sans-jp-800": {"name": "Noto Sans JP ExtraBold", "weight": 800, "lang": "ja",
                         "source": "ofl/notosansjp/NotoSansJP[wght].ttf", "file": "NotoSansJP-ExtraBold.ttf",
                         "license": "ofl/notosansjp/OFL.txt", "license_file": "NotoSansJP-OFL.txt"},
    "noto-sans-kr-800": {"name": "Noto Sans KR ExtraBold", "weight": 800, "lang": "ko",
                         "source": "ofl/notosanskr/NotoSansKR[wght].ttf", "file": "NotoSansKR-ExtraBold.ttf",
                         "license": "ofl/notosanskr/OFL.txt", "license_file": "NotoSansKR-OFL.txt"},
    "noto-sans-sc-800": {"name": "Noto Sans SC ExtraBold", "weight": 800, "lang": "zh",
                         "source": "ofl/notosanssc/NotoSansSC[wght].ttf", "file": "NotoSansSC-ExtraBold.ttf",
                         "license": "ofl/notosanssc/OFL.txt", "license_file": "NotoSansSC-OFL.txt"},
}
CJK_DIR = os.path.join(TTF_DIR, "cjk")


def parse_ranges(spec: str) -> list[tuple[int, int]]:
    out = []
    for part in spec.replace(" ", "").split(","):
        a, _, b = part.removeprefix("U+").partition("-")
        out.append((int(a, 16), int(b or a, 16)))
    return out


# Subsets per script: users download only the scripts their captions use.
# "vietnamese" is not a script but an extension of the latin subset (see
# VIETNAMESE below).
#
# Every subset also carries the COMMON characters (space, digits,
# punctuation, currency) and is registered as its own font family
# ("cc-<font>-<subset>"). The engine draws word by word and lists the
# family of the word's script first, so "дела?" or "नमस्ते," is one font
# run in the browser (kerned/shaped with its punctuation), exactly like the
# full TTF on the render worker, and like the metric tables.
COMMON = ("U+0020-0040,U+005B-0060,U+007B-007E,U+00A0-00BF,U+00D7,U+00F7,U+2010-2027,U+202F-203A,U+2044,"
          # currency: KRW, VND, EUR, UAH, KZT, INR, TRY, RUB (USD, GBP, JPY are Latin-1)
          "U+20A9,U+20AB-20AC,U+20B4,U+20B8-20BA,U+20BD,U+2122,U+2190-2193,U+2212,U+2215")
COMMON_RANGES = parse_ranges(COMMON)
SUBSETS: dict[str, list[tuple[int, int]]] = {
    # Latin letters: Basic Latin, Latin-1, Latin Extended-A (tr, pl, ...),
    # a few spacing modifiers. Enough for the 11 Latin-script UI languages.
    "latin": parse_ranges(COMMON + ",U+0041-005A,U+0061-007A,U+00C0-017F,U+0192,U+0218-021B,U+02BB-02BC,"
                          "U+02C6-02C7,U+02D8-02DD"),
    "cyrillic": parse_ranges(COMMON + ",U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116"),
    # ZWJ/ZWNJ and the dotted circle take part in Devanagari shaping.
    "devanagari": parse_ranges(COMMON + ",U+0900-097F,U+1CD0-1CF9,U+200C-200D,U+20F0,U+25CC,U+A830-A839,"
                               "U+A8E0-A8FF"),
    # Vietnamese (catalogue v2 §11): the letters the latin subset lacks
    # (Ơ ơ Ư ư and Latin Extended Additional's Ạ … ỹ) and the combining
    # tone marks the font has (grave, acute, tilde, hook above, dot below).
    # Without COMMON: the latin face comes first in every face chain and
    # draws everything else, so a Vietnamese word is runs of the latin and
    # this face (fonts.ts faceChain, metrics.ts measureText). Inside the
    # 600 KB latin budget it would cost every Latin user ~62 KB.
    "vietnamese": parse_ranges("U+0300-0301,U+0303,U+0309,U+0323,U+01A0-01A1,U+01AF-01B0,U+1EA0-1EF9"),
}
# The last resort's two files (Font.last): the signs (sub- and superscripts,
# fractions, currencies, arrows, mathematics), which stand in a word of any
# face; and all its letters, with COMMON, so that a word drawn in it is one
# run. Neither has the emoji and dingbats (category So) that captions leave
# out where the style's own faces lack them (fonts.ts stripUndrawable): a
# caption exported without one keeps its look.
LAST_SUBSETS: dict[str, list[tuple[int, int]]] = {
    "signs": parse_ranges("U+00A1-00BF,U+00D7,U+00F7,U+2010-206F,U+2070-209F,U+20A0-20CF,U+2100-218F,U+2190-22FF,"
                          "U+27C0-27FF,U+2980-2AFF,U+2E00-2E7F"),
    "letters": parse_ranges(COMMON + ",U+0041-005A,U+0061-007A,U+00C0-052F,U+1C80-1C8F,U+1D00-1FFF,"
                            "U+2C60-2C7F,U+2DE0-2DFF,U+A640-A69F,U+A720-A7FE,U+AB30-AB6F"),
}
# The layout features a shaper applies by itself, without the contextual
# alternates (arrows and signs between digits, of other widths than the
# tables say); the optional ones (figures, stylistic sets) only add weight.
LAST_FEATURES = ("ccmp", "locl", "kern", "mark", "mkmk")

# Subsets that extend another one rather than a script of their own: their
# letters don't change the letter classes of the ink table (ink_table
# `extensions`), so adding one leaves every other letter's box as it was.
EXTENSIONS = ("vietnamese",)
# Every Vietnamese letter (all of them precomposed in NFC, which the
# engine draws): the ones in the latin subset too, so a font without one of
# them gets no Vietnamese subset (its styles list "vi" under "gaps").
VIETNAMESE = ("ĂăÂâĐđÊêÔôƠơƯư" + "".join(chr(cp) for cp in range(0x1EA0, 0x1EFA)))

# A font gets a script's subset only if it has every one of these letters:
# a partial alphabet would put fallback glyphs in the middle of words.
REQUIRED = {
    "latin": "AaBbCcÄäÖöÜüßÉéÈèÊêÇçÑñÃãÕõÀàÌìÒòÙùĞğİıŞşĄąĆćĘęŁłŃńŚśŹźŻż",
    "cyrillic": "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯабвгдеёжзийклмнопрстуфхцчшщъыьэюя",
    "devanagari": "अआइईउऊएऐओऔकखगघचछजझटठडढणतथदधनपफबभमयरलवशषसहािीुूेैोौंँः्",
    "vietnamese": VIETNAMESE,
}


def in_ranges(cp: int, ranges: list[tuple[int, int]]) -> bool:
    return any(a <= cp <= b for a, b in ranges)


def subsets_of(f: Font, cmap: dict[int, str]) -> dict[str, list[int]]:
    """{subset: its codepoints} of a font with the character map `cmap`."""
    if f.last:
        return {name: sorted(cp for cp in cmap if in_ranges(cp, ranges) and (
                    in_ranges(cp, COMMON_RANGES)
                    or unicodedata.category(chr(cp)) not in ("So", "Co", "Cn", "Cc", "Cf", "Me")))
                for name, ranges in LAST_SUBSETS.items()}
    return {script: sorted(cp for cp in cmap if in_ranges(cp, ranges)) for script, ranges in SUBSETS.items()
            if all(ord(c) in cmap for c in REQUIRED[script])}


# ---------------------------------------------------------------- build

def build(ttf_dir: str = TTF_DIR) -> tuple[dict, dict[str, bytes], dict[str, str]]:
    """Returns (fonts.json object, {web file name: bytes},
    {face-metrics file name: text})."""
    manifest: dict = {
        "version": 2,
        "generator": "scripts/build-caption-fonts.py",
        "baseUrl": WEB_FONT_URL,
        "defaultFont": DEFAULT_FONT,
        "fonts": {},
        "deferred": {},
    }
    files: dict[str, bytes] = {}
    metrics: dict[str, str] = {}
    for f in FONTS:
        path = os.path.join(ttf_dir, f.file)
        with open(path, "rb") as fh:
            data = fh.read()
        font = TTFont(io.BytesIO(data))
        cmap = font.getBestCmap()
        cps_by_subset = subsets_of(f, cmap)
        drop = tuple(t for t in layout_feature_tags(font) if t not in LAST_FEATURES) if f.last else f.drop_features
        subsets = {}
        for script, cps in cps_by_subset.items():
            src = data
            if f.spdx in MARK_MODIFIED:
                # Apache-2.0 §4(b): a modified file carries a notice that it was changed
                src = TTFont(io.BytesIO(data), recalcTimestamp=False)
                mark_modified(src)
            # Devanagari and every subset of a shaped font feed HarfBuzz: TrueType
            sfnt = script == "devanagari" or f.shaped
            blob = make_subset(src, cps, None if sfnt else "woff2", drop)
            ext = "ttf" if sfnt else "woff2"
            name = f"{f.id}.{script}.{ext}"
            files[name] = blob
            subsets[script] = {
                "family": f"cc-{f.id}-{script}",
                "file": name,
                "bytes": len(blob),
                "sha256": sha256(blob),
                "unicodeRange": range_string(cps),
            }
            if f.shaped:
                subsets[script]["shaped"] = True
        hmtx = font["hmtx"]
        advances = {cp: hmtx[cmap[cp]][0] for cps in cps_by_subset.values() for cp in cps}
        if f.last:
            # a mark takes no room, as shapers place it (Inter's own table
            # gives the dot below a width)
            advances = {cp: 0 if unicodedata.category(chr(cp)) == "Mn" else a for cp, a in advances.items()}
        kern = kerning_classes(flatten_kerning(font, cps_by_subset))
        entry = {
            "name": f.name,
            "weight": f.weight,
            "italic": f.italic,
            "ttf": f.file,
            "ttfBytes": len(data),
            "ttfSha256": sha256(data),
            "version": font["name"].getDebugName(5),
            "license": f.spdx,
            **vertical_metrics(font),
            "subsets": subsets,
        }
        ink = ink_table(font, cps_by_subset, extensions=EXTENSIONS)
        tables = dump_json({"advances": runs(advances), "kerning": kern, "ink": ink}) + "\n"
        metrics_file = f"{f.id}.json"
        metrics[metrics_file] = tables
        entry["metrics"] = metrics_file
        entry["metricsSha256"] = sha256(tables.encode("utf-8"))
        manifest["fonts"][f.id] = entry
    for fid, d in DEFERRED.items():
        manifest["deferred"][fid] = {
            "name": d["name"],
            "family": f"cc-{fid}",
            "weight": d["weight"],
            "lang": d["lang"],
            "unitsPerEm": 1000,
            "source": d["source"],
            "note": "per-job subset (UT3); metrics arrive with the subset",
        }
    metrics[METRICS_INDEX] = metrics_index(manifest)
    for name in license_files():
        with open(os.path.join(LICENSE_DIR, name), "rb") as fh:
            files[f"LICENSES/{name}"] = fh.read()
    files[NOTICE] = notice(manifest, ttf_dir).encode("utf-8")
    return manifest, files, metrics


# Licences whose modified files must say so in the file itself (Apache-2.0
# §4(b)): the served subsets get MODIFIED_NOTE after their version string.
MARK_MODIFIED = ("Apache-2.0",)
MODIFIED_NOTE = "modified: subset, see LICENSES/NOTICE.txt"
NOTICE = "LICENSES/NOTICE.txt"


def mark_modified(font: TTFont) -> None:
    """Append MODIFIED_NOTE to the version string (name ID 5) of `font`."""
    name = font["name"]
    for rec in list(name.names):
        if rec.nameID == 5:
            name.setName(f"{rec.toUnicode()}; {MODIFIED_NOTE}", 5, rec.platformID, rec.platEncID, rec.langID)


def notice(manifest: dict, ttf_dir: str = TTF_DIR) -> str:
    """LICENSES/NOTICE.txt: per served font its files, upstream font,
    copyright line (name ID 0), licence file, and what this build changed
    (OFL and Apache-2.0 both ask that a modified version says so)."""
    lines = [
        "Caption fonts: what each font file in this folder is, and how it was changed.",
        "Generated by scripts/build-caption-fonts.py; the licence texts are next to this file.",
        "Every file below is a modified version of the upstream font: subset to the characters",
        "listed in its @font-face unicode-range, and converted to WOFF2 (Devanagari subsets, and those of fonts",
        "laid out with HarfBuzz widths, stay TrueType).",
        "",
    ]
    for f in FONTS:
        e = manifest["fonts"][f.id]
        font = TTFont(os.path.join(ttf_dir, f.file), lazy=True)
        name = font["name"]
        upstream = f.original or name.getDebugName(16) or name.getDebugName(1)
        changes = [f"subset to {', '.join(e['subsets'])}"]
        if f.instance:
            changes.append("instanced from the variable font at " + ", ".join(f"{k} {v}" for k, v in f.instance.items()))
        if f.names and f.renamed:
            reserved = " (a Reserved Font Name of its licence)" if "Reserved" in f.renamed else ""
            changes.append(f"renamed from {upstream}{reserved} to {f.names[0]}")
        elif f.names:
            changes.append(f"named {f.names[0]} by this build")
        if f.bake_rvrn:
            changes.append("variation alternates (rvrn) applied to the character map")
        if f.drop_features:
            changes.append(f"layout features {', '.join(f.drop_features)} removed")
        if f.last:
            changes.append(f"layout features other than {', '.join(LAST_FEATURES)} removed")
        if f.spdx in MARK_MODIFIED:
            changes.append(f"version string marked \"{MODIFIED_NOTE}\"")
        lines += [
            f"{f.id}: {', '.join(s['file'] for s in e['subsets'].values())}",
            f"  Font: {f.name}, from {upstream} ({e['version']})",
            f"  Copyright: {name.getDebugName(0)}",
            f"  Licence: {f.spdx}, {f.license_file}",
            f"  Modified: {'; '.join(changes)}",
            "",
        ]
    for fid, d in DEFERRED.items():
        with open(os.path.join(LICENSE_DIR, d["license_file"]), encoding="utf-8-sig") as fh:
            copyright_line = fh.readline().strip()
        lines += [
            f"{fid}: not in this folder; subset per caption job to its characters (backend/font_subset.py)",
            f"  Font: {d['name']}, from {d['source']}",
            f"  Copyright: {copyright_line}",
            f"  Licence: OFL-1.1, {d['license_file']}",
            f"  Modified: instanced from the variable font at wght {d['weight']}; subset per job",
            "",
        ]
    return "\n".join(lines)


def license_files() -> list[str]:
    """The licence of every shipped and deferred font, once each."""
    names = [f.license_file for f in FONTS] + [d["license_file"] for d in DEFERRED.values()]
    return sorted(set(names))


def metrics_index(manifest: dict) -> str:
    """face-metrics/index.ts: one static import() per font (a template
    literal would make the bundlers guess, or bundle every file)."""
    lines = [
        "// Generated by scripts/build-caption-fonts.py; do not edit.",
        "// One loader per caption font: its metric tables (advances, kerning),",
        "// split from fonts.json so a caption loads only the fonts it can use.",
        "export const FACE_METRICS: Record<string, () => Promise<unknown>> = {",
    ]
    for fid, e in manifest["fonts"].items():
        lines.append(f'  "{fid}": () => import("./{e["metrics"]}"),')
    lines.append("};")
    return "\n".join(lines) + "\n"


def dump_json(obj, depth: int = 0) -> str:
    """Stable JSON: objects on separate lines down to depth 3, lists inline."""
    pad = "  " * depth
    if isinstance(obj, dict) and depth < 3 and obj:
        items = [f'{pad}  {json.dumps(k, ensure_ascii=False)}: {dump_json(v, depth + 1)}' for k, v in obj.items()]
        return "{\n" + ",\n".join(items) + "\n" + pad + "}"
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def budgets(manifest: dict) -> list[str]:
    errors = []
    default = manifest["fonts"][DEFAULT_FONT]["subsets"]["latin"]["bytes"]
    if default > BUDGET_DEFAULT_FONT:
        errors.append(f"default style font {DEFAULT_FONT} latin = {default} B > {BUDGET_DEFAULT_FONT} B")
    latin = sum(e["subsets"]["latin"]["bytes"] for e in manifest["fonts"].values() if "latin" in e["subsets"])
    if latin > BUDGET_LATIN_TILES:
        errors.append(f"latin tile fonts = {latin} B > {BUDGET_LATIN_TILES} B")
    for f in FONTS:
        size = sum(s["bytes"] for s in manifest["fonts"][f.id]["subsets"].values())
        if f.last and size > BUDGET_LAST:
            errors.append(f"last resort {f.id} = {size} B > {BUDGET_LAST} B")
    return errors


def report(manifest: dict) -> None:
    total_latin = 0
    for fid, e in manifest["fonts"].items():
        parts = []
        for script, s in e["subsets"].items():
            parts.append(f"{script} {s['bytes'] / KB:.1f} KB")
            if script == "latin":
                total_latin += s["bytes"]
        print(f"  {fid:24s} {', '.join(parts)}")
    d = manifest["fonts"][DEFAULT_FONT]["subsets"]["latin"]["bytes"]
    print(f"  default font ({DEFAULT_FONT}, latin): {d / KB:.1f} KB (budget {BUDGET_DEFAULT_FONT // KB} KB)")
    print(f"  all latin subsets: {total_latin / KB:.1f} KB (budget {BUDGET_LATIN_TILES // KB} KB)")


def served_files() -> set[str]:
    """The files under web/public/fonts/captions/, as paths relative to it."""
    out = set()
    for root, _dirs, names in os.walk(WEB_FONT_DIR):
        for name in names:
            out.add(os.path.relpath(os.path.join(root, name), WEB_FONT_DIR).replace(os.sep, "/"))
    return out


def write_outputs(manifest: dict, files: dict[str, bytes], metrics: dict[str, str]) -> None:
    os.makedirs(WEB_FONT_DIR, exist_ok=True)
    for old in served_files() - set(files):
        os.remove(os.path.join(WEB_FONT_DIR, old))
    for name, blob in files.items():
        path = os.path.join(WEB_FONT_DIR, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(blob)
    os.makedirs(os.path.dirname(FONTS_JSON), exist_ok=True)
    with open(FONTS_JSON, "w", encoding="utf-8") as fh:
        fh.write(dump_json(manifest) + "\n")
    os.makedirs(METRICS_DIR, exist_ok=True)
    for old in os.listdir(METRICS_DIR):
        if old not in metrics:
            os.remove(os.path.join(METRICS_DIR, old))
    for name, text in metrics.items():
        with open(os.path.join(METRICS_DIR, name), "w", encoding="utf-8") as fh:
            fh.write(text)


def check(manifest: dict, files: dict[str, bytes], metrics: dict[str, str]) -> list[str]:
    errors = []
    expected_json = dump_json(manifest) + "\n"
    try:
        with open(FONTS_JSON, encoding="utf-8") as fh:
            committed = fh.read()
    except FileNotFoundError:
        committed = ""
    if committed != expected_json:
        errors.append(f"{os.path.relpath(FONTS_JSON, ROOT)} is stale (TTF, metrics or tool versions changed)")
    on_disk = served_files() if os.path.isdir(WEB_FONT_DIR) else set()
    for name, blob in files.items():
        p = os.path.join(WEB_FONT_DIR, name)
        if name not in on_disk:
            errors.append(f"missing {os.path.relpath(p, ROOT)}")
            continue
        with open(p, "rb") as fh:
            if sha256(fh.read()) != sha256(blob):
                errors.append(f"{os.path.relpath(p, ROOT)} differs from a rebuild")
    for extra in sorted(on_disk - set(files)):
        errors.append(f"unexpected file web/public/fonts/captions/{extra}")
    metrics_on_disk = set(os.listdir(METRICS_DIR)) if os.path.isdir(METRICS_DIR) else set()
    for name, text in metrics.items():
        p = os.path.join(METRICS_DIR, name)
        try:
            with open(p, encoding="utf-8") as fh:
                same = fh.read() == text
        except FileNotFoundError:
            errors.append(f"missing {os.path.relpath(p, ROOT)}")
            continue
        if not same:
            errors.append(f"{os.path.relpath(p, ROOT)} is stale (TTF, metrics or tool versions changed)")
    for extra in sorted(metrics_on_disk - set(metrics)):
        errors.append(f"unexpected file {os.path.relpath(os.path.join(METRICS_DIR, extra), ROOT)}")
    return (errors + check_sources() + budgets(manifest) + reserved_name_fonts() + unlicensed_fonts()
            + drift_problems(files))


# What the browser and the render worker draw (the served subsets, shaped
# with their default features) must be what the metric tables say (single
# advances + flattened kerning), or line breaks and word positions drift
# from the layout. Width-changing features are dropped from the served
# subsets (Font.drop_features), except where a face keeps one: its worst
# relative drift on drift_words() is bounded here, a little above the
# measured value (Dec 2026, fontTools 4.66.0 / uharfbuzz 0.56.2). A new face
# with an undeclared width-changing feature fails --check.
SHAPED_DRIFT = {
    # "fi"/"ffi" ligatures ("office"; Luckiest Guy "fi" in "fifty"), kept
    # since the launch; changing them would move the shipped styles
    "montserrat-900": 0.007,  # measured 0.64 %
    "montserrat-800": 0.005,  # 0.46 %
    "luckiest-guy-400": 0.009,  # 0.87 %
    "rubik-800": 0.04,  # 3.87 %
    "elegant-serif-800i": 0.04,  # 3.76 %
    "baloo-2-800": 0.004,  # 0.33 %
    "montserrat-300": 0.002,  # 0.11 %, like the other Montserrats
    # Pacifico (calt + liga, 10.84 % on "où,") is not here: a shaped font
    # (Font.shaped) is laid out with HarfBuzz widths, so the tables' drift
    # doesn't reach the layout.
}
DRIFT_LATIN = ["Nobody", "WAITS", "Tomorrow", "AVATAR", "Yesterday", "PRÄSIDENT", "Straße", "façon", "Gdańsk",
               "ZAŻÓŁĆ", "İSTANBUL", "Ağaç", "10%", "$5,000", "\u201cquotes\u201d", "it's", "L'année",
               "office", "fifty", "fluffy", "Añade", "così?"]
DRIFT_CYRILLIC = ["Привет,", "дела?", "ТЕЛЕВИЗОР", "съешь", "ещё", "«Да»", "Юля:"]
# the last resort: Greek, the wider Latin and Cyrillic, marks on their own
# (o with a dot below and an accent has no letter of its own); and signs
DRIFT_LETTERS = ["Καλημέρα,", "ΤΑΒΕΡΝΑ", "Ἀθῆναι", "Əliyev", "gələcək", "ọ̀rọ̀", "Ẹ̀kọ́", "ɛlɔngɔ́", "Қазақстан",
                 "Монгол", "үйлдвэр", "Тоҷикистон", "GROẞ", "Nguyễn", "10×20", "1:30", "3-4", "->", "№5"]
DRIFT_SIGNS = ["₂", "₁₀", "⁻³", "≥", "≠≈", "√", "∞", "⅓⅔", "→→", "⇒", "€₿₹", "←→"]
DRIFT_SAMPLE_LANGS = {"latin": ("en", "de", "es", "fr", "pt", "it", "tr", "pl", "nl", "id"), "cyrillic": ("ru",)}


def drift_words(script: str) -> list[str]:
    """The fixed words (DRIFT_LATIN / DRIFT_CYRILLIC …) and every word of the
    script's sample lines (web/src/lib/captions/samples.json)."""
    if script == "signs":
        return DRIFT_SIGNS
    if script == "letters":
        return sorted({*DRIFT_LETTERS, *drift_words("latin"), *drift_words("cyrillic")})
    with open(os.path.join(os.path.dirname(FONTS_JSON), "samples.json"), encoding="utf-8") as fh:
        samples = json.load(fh)["samples"]
    words = list(DRIFT_LATIN if script == "latin" else DRIFT_CYRILLIC)
    for lang in DRIFT_SAMPLE_LANGS.get(script, ()):
        words += samples[lang].split()
    return sorted(set(words))


def shaped_drift(files: dict[str, bytes], ttf_dir: str = TTF_DIR) -> dict[str, tuple[float, str]]:
    """Per font: the worst relative difference between HarfBuzz shaping a
    word with the served subset's default features and the metric tables,
    over its latin and cyrillic subsets, and both of the last resort
    (Devanagari is shaped in the engine itself); with the word. Needs
    uharfbuzz."""
    import uharfbuzz as hb

    out: dict[str, tuple[float, str]] = {}
    for f in FONTS:
        if f.shaped:  # laid out with HarfBuzz widths: no table drift reaches the layout
            continue
        src = TTFont(os.path.join(ttf_dir, f.file))
        cmap = src.getBestCmap()
        hmtx = src["hmtx"]
        worst = (0.0, "")
        for script in LAST_SUBSETS if f.last else ("latin", "cyrillic"):
            name = f"{f.id}.{script}.woff2"
            if name not in files:
                continue
            served = TTFont(io.BytesIO(files[name]))
            served.flavor = None
            buf = io.BytesIO()
            served.save(buf)
            font = hb.Font(hb.Face(hb.Blob(buf.getvalue())))
            cps = set(served.getBestCmap())
            kern = flatten_kerning(src, {script: sorted(cps)})
            for word in drift_words(script):
                if not all(ord(c) in cps for c in word):
                    continue
                table = sum(0 if f.last and unicodedata.category(c) == "Mn" else hmtx[cmap[ord(c)]][0] for c in word) + \
                    sum(kern.get((ord(a), ord(b)), 0) for a, b in zip(word, word[1:]))
                b = hb.Buffer()
                b.add_str(word)
                b.guess_segment_properties()
                hb.shape(font, b)
                drawn = sum(p.x_advance for p in b.glyph_positions)
                rel = abs(drawn - table) / table
                if rel > worst[0]:
                    worst = (rel, word)
        out[f.id] = worst
    return out


def drift_problems(files: dict[str, bytes], ttf_dir: str = TTF_DIR) -> list[str]:
    try:
        drift = shaped_drift(files, ttf_dir)
    except ImportError:
        return ["uharfbuzz is missing (scripts/requirements-caption-fonts.txt): served widths not checked"]
    errors = []
    for fid, (rel, word) in drift.items():
        bound = SHAPED_DRIFT.get(fid, 0.0)
        if rel > bound:
            errors.append(f"{fid}: drawn width of {word!r} differs from the metric tables by {rel:.2%} "
                          f"(allowed {bound:.1%}): drop the feature (Font.drop_features) or bound it in SHAPED_DRIFT")
    return errors


def sources_rows(text: str) -> dict[str, tuple[str, str]]:
    """SOURCES.md table rows: {file: (licence file, sha256 prefix of the file)}."""
    rows = {}
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 8 or not cells[0].startswith("`"):
            continue
        lic = cells[3].split("`LICENSES/")[-1].split("`")[0] if "`LICENSES/" in cells[3] else ""
        rows[cells[0].strip("`")] = (lic, cells[7].strip("`").rstrip("…"))
    return rows


def check_sources(sources_md: str = SOURCES_MD, ttf_dir: str = TTF_DIR) -> list[str]:
    """SOURCES.md (written by --fetch) still describes the TTFs on disk:
    every shipped and deferred font has a row, the row's file hash is the
    file's, and its licence file is in LICENSES/. A TTF changed or added
    by hand (not by --fetch) fails here."""
    errors = []
    try:
        with open(sources_md, encoding="utf-8") as fh:
            rows = sources_rows(fh.read())
    except FileNotFoundError:
        return [f"missing {os.path.relpath(sources_md, ROOT)}"]
    expected = [(f.file, f.license_file) for f in FONTS] + \
        [(f"cjk/{d['file']}", d["license_file"]) for d in DEFERRED.values()]
    for file, lic in expected:
        row = rows.get(file)
        if not row:
            errors.append(f"SOURCES.md has no row for {file} (run --fetch)")
            continue
        if row[0] != lic:
            errors.append(f"SOURCES.md names licence {row[0]!r} for {file}, the build {lic!r}")
        path = os.path.join(ttf_dir, file)
        if not os.path.exists(path):
            errors.append(f"missing {os.path.relpath(path, ROOT)}")
        else:
            with open(path, "rb") as fh:
                if not row[1] or not sha256(fh.read()).startswith(row[1]):
                    errors.append(f"{file} differs from SOURCES.md (sha256 {row[1]}…): run --fetch")
        if not os.path.exists(os.path.join(ttf_dir, "LICENSES", lic)):
            errors.append(f"missing licence LICENSES/{lic}")
    for file in sorted(set(rows) - {f for f, _ in expected}):
        errors.append(f"SOURCES.md lists {file}, which the build doesn't use")
    return errors


# Where a font may be committed or embedded (data: URIs in mockups, pages,
# styles): each of them is a modified version (a subset) of one of our fonts,
# so each must carry its licence records and none a Reserved Font Name.
SCAN_DIRS = ("docs", os.path.join("web", "src"), os.path.join("web", "public"))
FONT_EXT = (".woff2", ".woff", ".ttf", ".otf")
TEXT_EXT = (".html", ".htm", ".css", ".svg", ".md", ".ts", ".tsx", ".js", ".mjs")
DATA_FONT = re.compile(rb"data:(?:font/[a-z0-9.+-]+|application/(?:x-)?font-[a-z0-9.+-]+);base64,([A-Za-z0-9+/=]+)")
# name IDs that name a font (family, unique id, full name, PostScript, typographic family)
NAMING_IDS = (1, 3, 4, 6, 16)
# name IDs every font in the repo keeps: copyright, licence description, licence URL
LICENCE_IDS = (0, 13, 14)


def reserved_names() -> tuple[str, ...]:
    return tuple(f.original for f in FONTS if f.original and "Reserved" in f.renamed)


def embedded_fonts(root: str = ROOT, dirs: tuple[str, ...] = SCAN_DIRS):
    """Every font in `dirs` under `root` that fontTools can read: font files,
    and data: URIs in text files. Yields (path relative to `root`, True for a
    font file or False for a data: URI, TTFont)."""
    for d in dirs:
        for base, subdirs, names in os.walk(os.path.join(root, d)):
            subdirs[:] = [s for s in subdirs if s not in ("node_modules", ".next")]
            for name in sorted(names):
                path = os.path.join(base, name)
                rel = os.path.relpath(path, root).replace(os.sep, "/")
                ext = os.path.splitext(name)[1].lower()
                if ext in FONT_EXT:
                    with open(path, "rb") as fh:
                        blobs = [(True, fh.read())]
                elif ext in TEXT_EXT:
                    with open(path, "rb") as fh:
                        text = fh.read()
                    if b"base64," not in text:
                        continue
                    blobs = [(False, base64.b64decode(m.group(1))) for m in DATA_FONT.finditer(text)]
                else:
                    continue
                for is_file, blob in blobs:
                    try:
                        font = TTFont(io.BytesIO(blob), lazy=True)
                        font["name"]
                    except Exception:  # not a font fontTools can read: nothing to check
                        continue
                    yield rel, is_file, font


def _squash(text: str) -> str:
    return text.replace(" ", "").replace("-", "").lower()


def reserved_name_fonts(root: str = ROOT, dirs: tuple[str, ...] = SCAN_DIRS) -> list[str]:
    """Fonts in the repo (files, or data: URIs in text files) whose name
    records 1, 3, 4, 6 or 16 carry a Reserved Font Name (OFL condition 3: a
    modified version, such as a subset, may not use it)."""
    banned = [_squash(n) for n in reserved_names()]
    errors = []
    for rel, is_file, font in embedded_fonts(root, dirs):
        for rec in font["name"].names:
            if rec.nameID in NAMING_IDS and any(b in _squash(rec.toUnicode()) for b in banned):
                what = "is named" if is_file else "embeds a font named"
                errors.append(f"{rel} {what} {rec.toUnicode()!r}, a Reserved Font Name")
                break
    return errors


def unlicensed_fonts(root: str = ROOT, dirs: tuple[str, ...] = SCAN_DIRS) -> list[str]:
    """Fonts in the repo (files, or data: URIs in text files) without their
    licence records: every one is a modified version (a subset) and keeps the
    copyright line and licence description and URL (name IDs 0, 13, 14; OFL
    condition 2), and an Apache-licensed one says in its version string that
    it was changed (MODIFIED_NOTE, Apache-2.0 4(b)), as the served subsets."""
    apache = [_squash(f.original or f.name) for f in FONTS if f.spdx in MARK_MODIFIED]
    errors = []
    for rel, is_file, font in embedded_fonts(root, dirs):
        where = rel if is_file else f"{rel}: an embedded font"
        name = font["name"]
        ids = {rec.nameID for rec in name.names}
        missing = [i for i in LICENCE_IDS if i not in ids]
        if missing:
            errors.append(f"{where} lacks name ID {', '.join(map(str, missing))} (copyright, licence)")
        licence = " ".join(rec.toUnicode() for rec in name.names if rec.nameID in (13, 14))
        named = [_squash(rec.toUnicode()) for rec in name.names if rec.nameID in NAMING_IDS]
        if "apache" in licence.lower() or any(a in n for a in apache for n in named):
            versions = [rec.toUnicode() for rec in name.names if rec.nameID == 5]
            if not versions or not all(v.endswith(MODIFIED_NOTE) for v in versions):
                errors.append(f"{where} is Apache-licensed and modified, but its version string "
                              f"(name ID 5) doesn't say so")
    return errors


# ---------------------------------------------------------------- fetch

def _download(path: str, cache: str) -> bytes:
    dst = os.path.join(cache, GF_COMMIT, path)
    if os.path.exists(dst):
        with open(dst, "rb") as fh:
            return fh.read()
    url = GF_RAW + urllib.parse.quote(path)
    cafile = os.environ.get("SSL_CERT_FILE")
    ctx = ssl.create_default_context(cafile=cafile) if cafile else ssl.create_default_context()
    with urllib.request.urlopen(url, context=ctx, timeout=120) as r:
        data = r.read()
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with open(dst, "wb") as fh:
        fh.write(data)
    return data


def set_names(font: TTFont, family: str, style: str) -> None:
    """Name a static instance by hand (RIBBI family + style)."""
    name = font["name"]
    version = name.getDebugName(5) or ""
    ps = f"{family.replace(' ', '')}-{style.replace(' ', '')}"
    for nid in (16, 17, 21, 22, 25):
        name.removeNames(nameID=nid)
    records = {1: family, 2: style, 3: f"{version.split(';')[0].replace('Version ', '')};{ps}",
               4: f"{family} {style}", 6: ps}
    for nid, text in records.items():
        name.setName(text, nid, 3, 1, 0x409)
        name.removeNames(nameID=nid, platformID=1)
    bold = style.lower().startswith("bold")
    italic = "italic" in style.lower()
    os2 = font["OS/2"]
    os2.fsSelection = (os2.fsSelection & ~0b1100001) | (0b100000 if bold else 0) | (1 if italic else 0)
    if not (bold or italic):
        os2.fsSelection |= 0b1000000
    font["head"].macStyle = (1 if bold else 0) | (2 if italic else 0)


def bake_rvrn(font: TTFont) -> int:
    """Apply a static instance's 'rvrn' feature to its character map.

    fontTools' instancer turns the FeatureVariations that hold at the
    instance's location into a plain 'rvrn' feature, which every shaper
    applies (it is required) but the metric tables (cmap advances + kerning)
    don't see. Every lookup of that feature must be a single substitution:
    each cmap entry then points at its substitute, and the feature is
    removed, so the tables and the drawn glyphs are the same (chained
    lookups compose: the cmap points at the glyph the last one gives).
    Anything else raises: such an instance can't be baked and needs a decision.
    Returns the number of cmap entries changed."""
    if "GSUB" not in font:
        return 0
    gsub = font["GSUB"].table
    records = gsub.FeatureList.FeatureRecord if gsub.FeatureList else []
    keep = [i for i, r in enumerate(records) if r.FeatureTag != "rvrn"]
    rvrn = [r for r in records if r.FeatureTag == "rvrn"]
    if not rvrn:
        return 0
    if getattr(gsub, "FeatureVariations", None):
        raise ValueError("bake_rvrn: the font still has FeatureVariations (not a static instance)")
    # A shaper applies the feature's lookups one after the other, in
    # LookupList order (whichever feature record lists them), and within a
    # lookup the first subtable that covers a glyph: so a -> b in one lookup
    # and b -> c in a later one draws c. The map is their composition.
    subst: dict[str, str] = {}
    for li in sorted({li for rec in rvrn for li in rec.Feature.LookupListIndex}):
        lookup = gsub.LookupList.Lookup[li]
        step: dict[str, str] = {}
        for st in lookup.SubTable:
            kind = lookup.LookupType
            if kind == 7:  # extension: look through it
                kind, st = st.ExtensionLookupType, st.ExtSubTable
            if kind != 1:
                raise ValueError(f"bake_rvrn: rvrn lookup {li} is type {kind}, not a single substitution")
            for a, b in st.mapping.items():
                step.setdefault(a, b)
        subst = {a: step.get(b, b) for a, b in subst.items()} | {a: b for a, b in step.items() if a not in subst}
    changed = 0
    for table in font["cmap"].tables:
        for cp, g in list(table.cmap.items()):
            if g in subst and subst[g] != g:
                table.cmap[cp] = subst[g]
                changed += 1
    # remove the feature records and renumber every LangSys's indices
    new_index = {old: new for new, old in enumerate(keep)}
    gsub.FeatureList.FeatureRecord = [records[i] for i in keep]
    gsub.FeatureList.FeatureCount = len(keep)
    for srec in gsub.ScriptList.ScriptRecord:
        langsys = [srec.Script.DefaultLangSys] if srec.Script.DefaultLangSys else []
        langsys += [lr.LangSys for lr in srec.Script.LangSysRecord]
        for ls in langsys:
            if ls.ReqFeatureIndex != 0xFFFF:
                ls.ReqFeatureIndex = new_index.get(ls.ReqFeatureIndex, 0xFFFF)
            ls.FeatureIndex = [new_index[i] for i in ls.FeatureIndex if i in new_index]
            ls.FeatureCount = len(ls.FeatureIndex)
    return changed


def fetch(cache: str) -> None:
    import fontTools
    from fontTools.varLib import instancer

    os.makedirs(os.path.join(TTF_DIR, "LICENSES"), exist_ok=True)
    rows = []
    done = set()
    for f in FONTS:
        if f.file in done:  # two fonts served from one file (the last resort is Inter Display Bold too)
            continue
        done.add(f.file)
        src = _download(f.source, cache)
        lic = _download(f.license, cache)
        font = TTFont(io.BytesIO(src), recalcTimestamp=False)
        if f.instance:
            font = instancer.instantiateVariableFont(font, dict(f.instance), updateFontNames=f.names is None)
            if f.names:
                set_names(font, *f.names)
        if f.bake_rvrn and not bake_rvrn(font):
            raise ValueError(f"{f.id}: bake_rvrn is set but the instance has no rvrn alternates")
        buf = io.BytesIO()
        font.save(buf)
        out = buf.getvalue() if f.instance else src  # static upstream files are copied byte for byte
        with open(os.path.join(TTF_DIR, f.file), "wb") as fh:
            fh.write(out)
        with open(os.path.join(TTF_DIR, "LICENSES", f.license_file), "wb") as fh:
            fh.write(lic)
        version = TTFont(io.BytesIO(out))["name"].getDebugName(5)
        how = ("instance " + ", ".join(f"{k}={v}" for k, v in f.instance.items())) if f.instance else "copied as is"
        if f.renamed:
            how += f", {f.renamed} ({f.names[0]})"
        if f.bake_rvrn:
            how += "; rvrn alternates applied to the cmap"
        if f.drop_features:
            how += f"; served subsets without {', '.join(f.drop_features)}"
        rows.append((f, sha256(src), sha256(out), version, how))
    os.makedirs(CJK_DIR, exist_ok=True)
    cjk_rows = []
    for d in DEFERRED.values():
        src = _download(d["source"], cache)
        lic = _download(d["license"], cache)
        font = instancer.instantiateVariableFont(TTFont(io.BytesIO(src), recalcTimestamp=False),
                                                 {"wght": d["weight"]}, updateFontNames=True)
        buf = io.BytesIO()
        font.save(buf)
        out = buf.getvalue()
        with open(os.path.join(CJK_DIR, d["file"]), "wb") as fh:
            fh.write(out)
        with open(os.path.join(TTF_DIR, "LICENSES", d["license_file"]), "wb") as fh:
            fh.write(lic)
        version = TTFont(io.BytesIO(out))["name"].getDebugName(5)
        cjk_rows.append((d, sha256(src), sha256(out), version))
    lines = [
        "# Caption fonts: sources",
        "",
        "Generated by `scripts/build-caption-fonts.py --fetch`; do not edit by hand.",
        "",
        f"- Upstream: [google/fonts](https://github.com/google/fonts) at commit `{GF_COMMIT}`",
        "  (files under `https://raw.githubusercontent.com/google/fonts/<commit>/<path>`).",
        "- Variable fonts are instantiated to the static weight with fontTools "
        f"{fontTools.version} (`varLib.instancer`, `updateFontNames=True`, or named by the script where the "
        "notes say so); static upstream files are copied byte for byte.",
        "- A font whose name is a Reserved Font Name of its licence is renamed in the instance (name IDs 1-4, "
        "6); its copyright line (name ID 0) stays. Every served subset keeps name IDs 0-6, 13 and 14 "
        "(licence description and URL), and `web/public/fonts/captions/LICENSES/` serves the licence files and "
        "`NOTICE.txt` (each served file's upstream font, copyright line and what the build changed).",
        "- The web subsets in `web/public/fonts/captions/`, the manifest `web/src/lib/captions/fonts.json` and "
        "the metric tables in `web/src/lib/captions/face-metrics/` are generated from these TTFs by the same "
        "script.",
        "- Each family's upstream project and commit are in `METADATA.pb` next to the source file at that commit.",
        "- CJK fallbacks (Noto Sans JP/KR/SC ExtraBold) are in `cjk/`: never served whole, the backend subsets "
        "them per job to the transcript's characters (`backend/font_subset.py`, UT3).",
        "",
        "| File | Font | Version | Licence | google/fonts source | How | sha256 (source) | sha256 (file) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for f, src_sha, out_sha, version, how in rows:
        lines.append(
            f"| `{f.file}` | {f.name} | {version} | {f.spdx} (`LICENSES/{f.license_file}`) | `{f.source}` | {how} | "
            f"`{src_sha[:16]}…` | `{out_sha[:16]}…` |")
    for d, src_sha, out_sha, version in cjk_rows:
        lines.append(
            f"| `cjk/{d['file']}` | {d['name']} | {version} | OFL-1.1 (`LICENSES/{d['license_file']}`) | "
            f"`{d['source']}` | instance wght={d['weight']} | `{src_sha[:16]}…` | `{out_sha[:16]}…` |")
    notes = [f for f in FONTS if f.note]
    if notes:
        lines += ["", "Notes:", ""]
        lines += [f"- `{f.file}`: {f.note}" for f in notes]
    with open(os.path.join(TTF_DIR, "SOURCES.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print(f"fetched {len(FONTS) + len(DEFERRED)} fonts into {os.path.relpath(TTF_DIR, ROOT)}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true", help="verify committed outputs and budgets (CI)")
    ap.add_argument("--fetch", action="store_true", help="download + instantiate the TTFs (network)")
    ap.add_argument("--cache", default=os.path.join(tempfile.gettempdir(), "cleocuts-caption-fonts"),
                    help="download cache for --fetch")
    args = ap.parse_args()
    if args.fetch:
        fetch(args.cache)
    manifest, files, metrics = build()
    if args.check:
        errors = check(manifest, files, metrics)
        report(manifest)
        if errors:
            print("caption fonts check FAILED:\n  " + "\n  ".join(errors), file=sys.stderr)
            return 1
        print("caption fonts check ok")
        return 0
    errors = budgets(manifest)
    write_outputs(manifest, files, metrics)
    report(manifest)
    if errors:
        print("budget exceeded:\n  " + "\n  ".join(errors), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
