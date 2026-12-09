"""Font subsets and metric tables for the caption engine (UT2 / UT3).

The caption engine (web/src/lib/captions/) measures text from metric
tables, never from the canvas: advances per codepoint and GPOS pair
kerning flattened to the shipped codepoints (fonts.json, one entry per
font, see web/src/lib/captions/metrics.ts FontJson). These helpers make
the tables and the subset files; scripts/build-caption-fonts.py uses them
for the shipped fonts and backend/font_subset.py for a job's CJK subset,
so both produce the same format.

Needs fontTools (and Brotli for woff2) — imported by the callers only.
"""
from __future__ import annotations

import hashlib
import io
import math
import unicodedata

from fontTools import subset as ft_subset
from fontTools.ttLib import TTFont


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def range_string(cps: list[int]) -> str:
    """unicode-range descriptor for a sorted codepoint list."""
    parts, i = [], 0
    while i < len(cps):
        j = i
        while j + 1 < len(cps) and cps[j + 1] == cps[j] + 1:
            j += 1
        parts.append(f"U+{cps[i]:04X}" if i == j else f"U+{cps[i]:04X}-{cps[j]:04X}")
        i = j + 1
    return ",".join(parts)


def runs(values: dict[int, int]) -> list[list[int]]:
    """{cp: v} -> [[firstCp, v0, v1, ...], ...] over consecutive codepoints."""
    out: list[list[int]] = []
    for cp in sorted(values):
        if out and out[-1][0] + len(out[-1]) - 1 == cp:
            out[-1].append(values[cp])
        else:
            out.append([cp, values[cp]])
    return out


# ---------------------------------------------------------------- metrics

def kern_lookup_indices(font: TTFont) -> list[int]:
    if "GPOS" not in font or not font["GPOS"].table.FeatureList:
        return []
    idx: set[int] = set()
    for rec in font["GPOS"].table.FeatureList.FeatureRecord:
        if rec.FeatureTag == "kern":
            idx.update(rec.Feature.LookupListIndex)
    return sorted(idx)


def pair_subtables(lookup):
    for st in lookup.SubTable:
        if lookup.LookupType == 9:
            if st.ExtensionLookupType != 2:
                continue
            st = st.ExtSubTable
        elif lookup.LookupType != 2:
            continue
        yield st


def x_adv(value) -> int:
    return getattr(value, "XAdvance", 0) or 0 if value is not None else 0


def flatten_kerning(font: TTFont, cps_by_subset: dict[str, list[int]]) -> dict[tuple[int, int], int]:
    """GPOS 'kern' pair adjustments between codepoints of the same subset.

    Follows OpenType/HarfBuzz semantics: within one lookup the first
    subtable that applies wins (format 1 applies when the pair is listed,
    format 2 as soon as the first glyph is covered, even with a zero
    value); the lookups of the feature add up. Only XAdvance changes the
    width. Only pairs inside one subset are kept: a word is drawn with
    the subset family of its script first, so letters of two scripts
    are never in one font run (the browser splits them).
    """
    cmap = font.getBestCmap()
    lookups = [font["GPOS"].table.LookupList.Lookup[i] for i in kern_lookup_indices(font)]
    result: dict[tuple[int, int], int] = {}
    if not lookups:
        return result
    prepared = []
    covered: set[str] = set()
    for lk in lookups:
        subs = []
        for st in pair_subtables(lk):
            cov = {g: i for i, g in enumerate(st.Coverage.glyphs)}
            covered.update(cov)
            if st.Format == 1:
                sets = []
                for ps in st.PairSet:
                    sets.append({r.SecondGlyph: x_adv(r.Value1) + x_adv(getattr(r, "Value2", None))
                                 for r in ps.PairValueRecord})
                subs.append((1, cov, sets))
            else:
                c1 = st.ClassDef1.classDefs if st.ClassDef1 else {}
                c2 = st.ClassDef2.classDefs if st.ClassDef2 else {}
                matrix = [[x_adv(r.Value1) + x_adv(getattr(r, "Value2", None)) for r in rec.Class2Record]
                          for rec in st.Class1Record]
                subs.append((2, cov, (c1, c2, matrix)))
        prepared.append(subs)
    for cps in cps_by_subset.values():
        glyphs = [(cp, cmap[cp]) for cp in cps]
        for cp1, g1 in glyphs:
            if g1 not in covered:  # no subtable applies: no kerning
                continue
            for cp2, g2 in glyphs:
                total = 0
                for subs in prepared:
                    for fmt, cov, data in subs:
                        if g1 not in cov:
                            continue
                        if fmt == 1:
                            v = data[cov[g1]].get(g2)
                            if v is None:
                                continue
                            total += v
                            break
                        c1, c2, matrix = data
                        k1, k2 = c1.get(g1, 0), c2.get(g2, 0)
                        if k1 < len(matrix) and k2 < len(matrix[k1]):
                            total += matrix[k1][k2]
                        break
                if total:
                    result[(cp1, cp2)] = total
    return result


def kerning_classes(pairs: dict[tuple[int, int], int]) -> dict:
    """Exact class compression of a flattened pair table.

    Left codepoints with identical rows share a left class, right
    codepoints with identical columns share a right class. Class 0 is
    "no kerning"; values[(l - 1) * nRight + (r - 1)] for l, r >= 1.
    """
    if not pairs:
        return {"left": [], "right": [], "nRight": 0, "values": []}
    lefts = sorted({a for a, _ in pairs})
    rights = sorted({b for _, b in pairs})
    col_key = {b: tuple(pairs.get((a, b), 0) for a in lefts) for b in rights}
    right_class: dict[int, int] = {}
    col_ids: dict[tuple, int] = {}
    for b in rights:
        right_class[b] = col_ids.setdefault(col_key[b], len(col_ids) + 1)
    # rows over right classes (one representative per class)
    reps = {}
    for b in rights:
        reps.setdefault(right_class[b], b)
    row_key = {a: tuple(pairs.get((a, reps[c]), 0) for c in range(1, len(col_ids) + 1)) for a in lefts}
    left_class: dict[int, int] = {}
    row_ids: dict[tuple, int] = {}
    for a in lefts:
        left_class[a] = row_ids.setdefault(row_key[a], len(row_ids) + 1)
    values: list[int] = []
    for row in row_ids:  # insertion order == class order
        values.extend(row)
    return {"left": runs(left_class), "right": runs(right_class), "nRight": len(col_ids), "values": values}


def vertical_metrics(font: TTFont) -> dict:
    os2 = font["OS/2"]
    glyf = font["glyf"] if "glyf" in font else None
    cmap = font.getBestCmap()

    def glyph_top(ch: str) -> int:
        if glyf is None or ord(ch) not in cmap:
            return 0
        g = glyf[cmap[ord(ch)]]
        g.recalcBounds(glyf)
        return int(getattr(g, "yMax", 0) or 0)

    cap = getattr(os2, "sCapHeight", 0) or glyph_top("H")
    xh = getattr(os2, "sxHeight", 0) or glyph_top("x")
    return {
        "unitsPerEm": font["head"].unitsPerEm,
        "ascender": font["hhea"].ascent,
        "descender": font["hhea"].descent,
        "capHeight": cap,
        "xHeight": xh,
    }


# ---------------------------------------------------------------- ink

# Combining marks that sit BELOW their base letter (cedilla, ogonek, comma
# and dot below ...). Same list as web/src/lib/captions/metrics.ts MARK_BELOW.
MARKS_BELOW = (set(range(0x0316, 0x031A)) | set(range(0x031C, 0x0334)) | set(range(0x0339, 0x033D))
               | {0x0345, 0x0347, 0x0348, 0x0349, 0x034D, 0x034E, 0x0353, 0x0354, 0x0355, 0x0356, 0x0359,
                  0x035A})
DEVANAGARI = [(0x0900, 0x097F), (0xA8E0, 0xA8FF), (0x1CD0, 0x1CFF)]
CJK = [(0x1100, 0x11FF), (0x2E80, 0x2FDF), (0x3000, 0x30FF), (0x3130, 0x318F), (0x31F0, 0x31FF),
       (0x3400, 0x4DBF), (0x4E00, 0x9FFF), (0xAC00, 0xD7AF), (0xF900, 0xFAFF), (0xFF00, 0xFFEF),
       (0x20000, 0x3FFFF)]
# share of a class's letters whose ink sets the class value; the rest are
# listed one by one ("x"), so one rare tall letter (Å, Ø) doesn't size every box
INK_PERCENTILE = 0.85


def letter_class(ch: str) -> str | None:
    """Letter class of the ink tables: "U" / "L" (case) + marks above (0, 1,
    2 = two or more) + "b" when a mark sits below, by the letter's NFD; None
    for anything that is not a cased letter. Same rule as the engine's
    inkClass (web/src/lib/captions/metrics.ts)."""
    lower = ch.lower()
    if lower == ch.upper():
        return None
    marks = [ord(m) for m in unicodedata.normalize("NFD", ch)[1:] if 0x0300 <= ord(m) <= 0x036F]
    above = sum(1 for m in marks if m not in MARKS_BELOW)
    below = any(m in MARKS_BELOW for m in marks)
    if ch in "Ґґ":  # the upturn is a stroke, not a mark: it rises like one
        above = max(above, 1)
    return ("U" if ch != lower else "L") + str(min(above, 2)) + ("b" if below else "")


def ink_up(v: float) -> float:
    """Rounded UP to 0.005 em (a box may be a hair too big, never too small)."""
    return math.ceil(v * 200 - 1e-9) / 200


def glyph_bounds(font: TTFont):
    """name -> (yMin, yMax) in font units, None for an empty glyph."""
    from fontTools.pens.boundsPen import BoundsPen

    glyphs = font.getGlyphSet()
    cache: dict[str, tuple[int, int] | None] = {}

    def bounds(name: str):
        if name not in cache:
            pen = BoundsPen(glyphs)
            glyphs[name].draw(pen)
            cache[name] = (pen.bounds[1], pen.bounds[3]) if pen.bounds else None
        return cache[name]
    return bounds


def _in(cp: int, ranges) -> bool:
    return any(a <= cp <= b for a, b in ranges)


def ink_table(font: TTFont, cps_by_subset: dict[str, list[int]],
              extensions: tuple[str, ...] = ()) -> dict:
    """Ink extents (em) of a font's served letters, for boxes sized from the
    real ink (style.boxFit "ink"): per letter class (letter_class) the
    INK_PERCENTILE value of [top above the baseline, bottom below it];
    "x": [codepoint, top, bottom] of every letter beyond its class value by
    more than 0.01 em; "deva": the bounds of the Devanagari subset (with
    every glyph its shaping can reach), used until HarfBuzz is loaded.
    The letters of `extensions` (subsets that extend another, Vietnamese)
    never change a class the other subsets have: they are listed in "x"
    where they reach beyond it, and only classes no other letter has are
    made from them. Values rounded up to 0.005 em."""
    upm = font["head"].unitsPerEm
    cmap = font.getBestCmap()
    bounds = glyph_bounds(font)

    def classes(cps) -> dict[str, list[tuple[int, float, float]]]:
        by_class: dict[str, list[tuple[int, float, float]]] = {}
        for cp in sorted(cps):
            k = letter_class(chr(cp))
            b = bounds(cmap[cp]) if k else None
            if b:
                by_class.setdefault(k, []).append((cp, b[1] / upm, max(0.0, -b[0] / upm)))
        return by_class

    base = {cp for script, cps in cps_by_subset.items()
            if script != "devanagari" and script not in extensions for cp in cps}
    ext = {cp for script, cps in cps_by_subset.items() if script in extensions for cp in cps} - base
    by_class = classes(base)
    ext_by_class = classes(ext)
    out: dict = {}
    extra = []
    for k in sorted(set(by_class) | set(ext_by_class)):
        letters = by_class.get(k) or ext_by_class[k]
        q = min(len(letters) - 1, int(round(INK_PERCENTILE * (len(letters) - 1))))
        top = sorted(t for _, t, _ in letters)[q]
        bottom = sorted(b for _, _, b in letters)[q]
        out[k] = [ink_up(top), ink_up(bottom)]
        if k in by_class:
            letters = letters + ext_by_class.get(k, [])
        extra += [[cp, ink_up(t), ink_up(b)] for cp, t, b in letters if t > top + 0.01 or b > bottom + 0.01]
    out["x"] = sorted(extra)
    deva = [cp for cp in cps_by_subset.get("devanagari", []) if _in(cp, DEVANAGARI)]
    if deva:
        sub = TTFont(io.BytesIO(_sfnt(font)))
        opts = ft_subset.Options()
        opts.layout_features = ["*"]
        opts.notdef_outline = False
        s = ft_subset.Subsetter(opts)
        s.populate(unicodes=cps_by_subset["devanagari"])
        s.subset(sub)
        sb = glyph_bounds(sub)
        ys = [b for b in (sb(g) for g in sub.getGlyphOrder() if g != ".notdef") if b]
        out["deva"] = [ink_up(max(b[1] for b in ys) / upm), ink_up(max(-b[0] for b in ys) / upm)]
    return out


def cjk_ink(font: TTFont, cps: list[int]) -> list[float] | None:
    """[top, bottom] (em) over the CJK glyphs of `cps` (a job's CJK subset):
    ideographs, kana and hangul reach past the Latin cap band."""
    upm = font["head"].unitsPerEm
    cmap = font.getBestCmap()
    bounds = glyph_bounds(font)
    ys = [b for b in (bounds(cmap[cp]) for cp in cps if cp in cmap and _in(cp, CJK)) if b]
    if not ys:
        return None
    return [ink_up(max(b[1] for b in ys) / upm), ink_up(max(-b[0] for b in ys) / upm)]


def _sfnt(font: TTFont) -> bytes:
    buf = io.BytesIO()
    flavor = font.flavor
    font.flavor = None
    try:
        font.save(buf)
    finally:
        font.flavor = flavor
    return buf.getvalue()


# ---------------------------------------------------------------- subsets

# Name records every subset keeps: family and style names, version, and
# the licence description and URL (13, 14), which travel with each served
# file (OFL / Apache: the notice goes with the font).
SUBSET_NAME_IDS = [0, 1, 2, 3, 4, 5, 6, 13, 14]


def layout_feature_tags(font: TTFont) -> list[str]:
    """Every GSUB and GPOS feature tag of a font, sorted."""
    tags: set[str] = set()
    for table in ("GSUB", "GPOS"):
        if table in font and font[table].table.FeatureList:
            tags.update(r.FeatureTag for r in font[table].table.FeatureList.FeatureRecord)
    return sorted(tags)


def subset_options(flavor: str | None, features: list[str] | None = None) -> ft_subset.Options:
    """`flavor`: "woff2" for the browser, None for sfnt (.ttf: the render
    worker, and HarfBuzz shaping in the browser). `features`: the layout
    features to keep (default: all of them)."""
    opts = ft_subset.Options()
    # Keep every layout feature: the browser draws with the subset, the
    # render worker with the full TTF, and both must shape identically.
    # Fonts whose ligatures change word widths against the metric tables
    # name the features to drop (make_subset `drop`).
    opts.layout_features = list(features) if features is not None else ["*"]
    opts.layout_scripts = ["*"]
    opts.hinting = False  # captions are large; saves ~30 %
    opts.desubroutinize = True
    opts.name_IDs = list(SUBSET_NAME_IDS)
    opts.name_languages = [0x409]
    opts.notdef_outline = True
    opts.glyph_names = False
    opts.legacy_kern = False
    opts.drop_tables += ["DSIG", "STAT", "meta"]
    opts.flavor = flavor
    return opts


def make_subset(ttf: bytes | TTFont, cps: list[int], flavor: str | None,
                drop: tuple[str, ...] | list[str] = ()) -> bytes:
    """The subset of a font (TTF bytes, or a loaded TTFont — then it is
    changed in place) with the glyphs of `cps`, without the layout
    features in `drop` (e.g. "liga")."""
    font = ttf if isinstance(ttf, TTFont) else TTFont(io.BytesIO(ttf), recalcTimestamp=False)
    features = [t for t in layout_feature_tags(font) if t not in set(drop)] if drop else None
    sub = ft_subset.Subsetter(subset_options(flavor, features))
    sub.populate(unicodes=cps)
    sub.subset(font)
    font.flavor = flavor
    buf = io.BytesIO()
    font.save(buf, reorderTables=True)
    return buf.getvalue()
