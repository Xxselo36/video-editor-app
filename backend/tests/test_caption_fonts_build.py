"""scripts/build-caption-fonts.py: the licence rules of the caption font
build (catalogue v2 §11). Renamed instances keep their copyright line,
subsets can leave out width-changing ligatures and keep the licence name
records, and --check fails when a TTF no longer matches SOURCES.md."""
from __future__ import annotations

import importlib.util
import io
import shutil
import sys
from pathlib import Path

import pytest

pytest.importorskip("fontTools")
pytest.importorskip("brotli")
from fontTools.ttLib import TTFont  # noqa: E402

from backend import font_metrics as fm  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
ASSETS = REPO / "assets" / "caption-fonts"


@pytest.fixture(scope="module")
def build():
    spec = importlib.util.spec_from_file_location("build_caption_fonts", REPO / "scripts" / "build-caption-fonts.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # dataclasses look their module up
    try:
        spec.loader.exec_module(mod)
    finally:
        del sys.modules[spec.name]
    return mod


def _features(blob: bytes) -> set[str]:
    return set(fm.layout_feature_tags(TTFont(io.BytesIO(blob))))


def test_no_font_id_file_or_family_carries_a_reserved_name(build):
    for f in build.FONTS:
        assert "playfair" not in f.id and "playfair" not in f.file.lower(), f.id
    elegant = next(f for f in build.FONTS if f.id == "elegant-serif-800i")
    assert elegant.names == ("CC Elegant Serif", "ExtraBold Italic")
    font = TTFont(ASSETS / elegant.file)
    names = {r.nameID: r.toUnicode() for r in font["name"].names if r.platformID == 3}
    assert names[1] == "CC Elegant Serif" and names[4] == "CC Elegant Serif ExtraBold Italic"
    assert "Playfair" not in names[6] and "Playfair" not in names[3]
    assert names[0].startswith("Copyright 2017 The Playfair Display Project Authors")  # copyright stays


def test_set_names_renames_but_keeps_the_copyright(build):
    font = TTFont(ASSETS / "Montserrat-ExtraBold.ttf")
    copyright_line = font["name"].getDebugName(0)
    build.set_names(font, "CC Test Sans", "ExtraBold")
    assert font["name"].getDebugName(1) == "CC Test Sans"
    assert font["name"].getDebugName(6) == "CCTestSans-ExtraBold"
    assert font["name"].getDebugName(0) == copyright_line
    assert font["name"].getDebugName(16) is None


def test_subsets_drop_only_the_named_features_and_keep_licence_names():
    data = (ASSETS / "Montserrat-ExtraBold.ttf").read_bytes()
    cps = [cp for cp in TTFont(io.BytesIO(data)).getBestCmap() if cp < 0x250]  # Latin, as served
    every = fm.make_subset(data, cps, None)
    no_liga = fm.make_subset(data, cps, None, ("liga", "dlig", "clig"))
    assert "liga" in _features(every)
    assert "liga" not in _features(no_liga)
    assert _features(every) - _features(no_liga) <= {"liga", "dlig", "clig"}
    assert {"kern", "ccmp"} <= _features(no_liga)
    ids = {r.nameID for r in TTFont(io.BytesIO(no_liga))["name"].names}
    assert {0, 1, 2, 3, 4, 5, 6, 13, 14} <= ids


def test_licences_are_served(build):
    names = build.license_files()
    assert "LuckiestGuy-LICENSE.txt" in names and "PlayfairDisplay-OFL.txt" in names
    for n in names:
        assert (REPO / "web" / "public" / "fonts" / "captions" / "LICENSES" / n).read_bytes() == \
            (ASSETS / "LICENSES" / n).read_bytes()


def test_notice_says_what_each_served_font_is_and_how_it_was_changed(build):
    """LICENSES/NOTICE.txt (OFL, Apache-2.0 §4(b)): one block per font with
    its files, upstream font, copyright line, licence and changes; the
    Apache-licensed subsets also say so in their own version string."""
    served = REPO / "web" / "public" / "fonts" / "captions"
    text = (served / "LICENSES" / "NOTICE.txt").read_text(encoding="utf-8")
    blocks = {b.split(":", 1)[0]: b for b in text.split("\n\n") if b.strip()}
    for f in build.FONTS:
        block = blocks[f.id]
        assert f"Licence: {f.spdx}, {f.license_file}" in block
        assert "Copyright: Copyright" in block
        assert "Modified: subset to latin" in block
    assert "Modified: subset to latin; version string marked" in blocks["luckiest-guy-400"]
    assert "renamed from Playfair Display (a Reserved Font Name of its licence) to CC Elegant Serif" \
        in blocks["elegant-serif-800i"]
    assert "layout features liga, dlig, clig removed" in blocks["oswald-700"]
    # wave 3a: the eight faces of the next styles
    for fid in ("vt323-400", "instrument-serif-400i"):
        assert "layout features liga, dlig, clig removed" in blocks[fid]
    assert "Modified: subset to latin, cyrillic; instanced from the variable font at wght 300" \
        in blocks["montserrat-300"]
    assert "instanced from the variable font at wght 900, SOFT 100, WONK 0, opsz 144; " \
        "variation alternates (rvrn) applied to the character map" in blocks["fraunces-900s"]
    for fid in ("pacifico-400", "gloria-hallelujah-400", "courier-prime-700", "jersey-10-400"):
        assert blocks[fid].rstrip().endswith("Modified: subset to latin, cyrillic" if fid == "pacifico-400"
                                             else "Modified: subset to latin"), fid
    for fid in build.DEFERRED:
        assert "subset per caption job" in blocks[fid]
    lucky = TTFont(served / "luckiest-guy-400.latin.woff2")
    assert lucky["name"].getDebugName(5).endswith("; " + build.MODIFIED_NOTE)
    assert lucky["name"].getDebugName(0).startswith("Copyright (c) 2010 by Brian J. Bonislawsky")
    # an OFL font keeps its version string as it was
    assert TTFont(served / "anton-400.latin.woff2")["name"].getDebugName(5) == \
        TTFont(ASSETS / "Anton-Regular.ttf")["name"].getDebugName(5)


def test_mark_modified_appends_to_every_version_record(build):
    font = TTFont(ASSETS / "LuckiestGuy-Regular.ttf")
    before = [r.toUnicode() for r in font["name"].names if r.nameID == 5]
    build.mark_modified(font)
    after = [r.toUnicode() for r in font["name"].names if r.nameID == 5]
    assert after == [f"{v}; {build.MODIFIED_NOTE}" for v in before] and after


def test_no_font_in_the_repo_carries_a_reserved_name(build, tmp_path):
    """OFL condition 3: no subset (a modified version) in docs/ or web/,
    as a file or a data: URI, is named "Playfair Display"; a planted one
    is found in both forms."""
    import base64

    assert build.reserved_names() == ("Playfair Display",)
    assert build.reserved_name_fonts() == []
    font = TTFont(ASSETS / "ElegantSerif-ExtraBoldItalic.ttf")
    build.set_names(font, "Playfair Display", "ExtraBold Italic")
    buf = io.BytesIO()
    font.save(buf)
    blob = fm.make_subset(buf.getvalue(), [ord(c) for c in "Elegant"], "woff2")
    (tmp_path / "docs" / "mock").mkdir(parents=True)
    (tmp_path / "docs" / "mock" / "a.html").write_text(
        '<style>@font-face{font-family:"X";src:url(data:font/woff2;base64,'
        + base64.b64encode(blob).decode() + ')}</style>', encoding="utf-8")
    (tmp_path / "docs" / "x.woff2").write_bytes(blob)
    (tmp_path / "docs" / "ok.woff2").write_bytes((REPO / "web" / "public" / "fonts" / "captions" /
                                                  "elegant-serif-800i.latin.woff2").read_bytes())
    errors = build.reserved_name_fonts(str(tmp_path), ("docs",))
    assert len(errors) == 2, errors
    assert any(e.startswith("docs/mock/a.html embeds a font named") for e in errors)
    assert any(e.startswith("docs/x.woff2 is named") for e in errors)


def test_check_sources_catches_a_ttf_that_does_not_match(build, tmp_path):
    assert build.check_sources() == []
    ttf_dir = tmp_path / "caption-fonts"
    shutil.copytree(ASSETS, ttf_dir, ignore=shutil.ignore_patterns("cjk"))
    (ttf_dir / "cjk").mkdir()
    for d in build.DEFERRED.values():  # the CJK files are large: link them
        (ttf_dir / "cjk" / d["file"]).symlink_to(ASSETS / "cjk" / d["file"])
    assert build.check_sources(str(ttf_dir / "SOURCES.md"), str(ttf_dir)) == []
    with open(ttf_dir / "Anton-Regular.ttf", "ab") as fh:
        fh.write(b"\0")
    (ttf_dir / "LICENSES" / "Bangers-OFL.txt").unlink()
    errors = build.check_sources(str(ttf_dir / "SOURCES.md"), str(ttf_dir))
    assert any("Anton-Regular.ttf differs from SOURCES.md" in e for e in errors)
    assert any("LICENSES/Bangers-OFL.txt" in e for e in errors)


VECTORS = REPO / "web" / "src" / "lib" / "captions" / "__tests__" / "ink-class-vectors.json"


def test_letter_classes_match_the_engine():
    import json

    for ch, k in json.loads(VECTORS.read_text(encoding="utf-8"))["classes"].items():
        assert fm.letter_class(ch) == k, ch


def test_ink_table_of_montserrat(build):
    font = TTFont(ASSETS / "Montserrat-ExtraBold.ttf")
    cmap = font.getBestCmap()
    latin = sorted(cp for cp in cmap if build.in_ranges(cp, build.SUBSETS["latin"]))
    ink = fm.ink_table(font, {"latin": latin})
    upm = font["head"].unitsPerEm
    cap = font["OS/2"].sCapHeight / upm
    # capitals reach the cap height; one mark above reaches higher; a cedilla goes below
    assert cap - 0.01 <= ink["U0"][0] <= cap + 0.03
    assert ink["U1"][0] > ink["U0"][0] + 0.1
    assert ink["U0b"][1] > ink["U0"][1] + 0.1
    assert ink["L0"][1] > 0.15  # descenders
    for v in ink.values():
        if isinstance(v, list) and v and not isinstance(v[0], list):
            assert all(round(x * 200, 6) == int(round(x * 200)) for x in v)  # 0.005 em steps
    # letters beyond their class are listed one by one
    xs = {row[0] for row in ink["x"]}
    assert ord("Q") in xs or ink["U0"][1] >= 0.1  # Q's tail: listed, or the class covers it
    assert "deva" not in ink


def test_ink_table_bounds_devanagari():
    font = TTFont(ASSETS / "Poppins-ExtraBold.ttf")
    cmap = font.getBestCmap()
    deva = sorted(cp for cp in cmap if 0x0900 <= cp <= 0x097F)
    ink = fm.ink_table(font, {"devanagari": deva})
    top, bottom = ink["deva"]
    assert 0.8 < top < 1.6 and 0.2 < bottom < 1.0


def _gsub_tags(font: TTFont) -> set[str]:
    return {r.FeatureTag for r in font["GSUB"].table.FeatureList.FeatureRecord} if "GSUB" in font else set()


def test_fraunces_alternates_are_in_its_character_map(build):
    """The Fraunces instance (wght 900, SOFT 100) keeps the variable font's
    alternates for that location as a required 'rvrn' feature, which every
    shaper applies; --fetch bakes them into the cmap (bake_rvrn), so the
    committed TTF has no rvrn left and its cmap points at the soft forms."""
    font = TTFont(ASSETS / "Fraunces-SoftBlack.ttf")
    assert "rvrn" not in _gsub_tags(font)
    order = font.getGlyphOrder()
    cmap = font.getBestCmap()
    for ch in "nsñń":
        assert cmap[ord(ch)] != order[0] and cmap[ord(ch)] not in ("n", "s"), ch
    assert next(f for f in build.FONTS if f.id == "fraunces-900s").bake_rvrn
    assert not [f.id for f in build.FONTS if f.bake_rvrn and f.id != "fraunces-900s"]


def _rvrn_font(lookup_type: int, chained: bool = False) -> TTFont:
    """A small font with an 'rvrn' feature of one lookup of `lookup_type`
    (1 = single substitution, 4 = ligature) next to 'liga'; `chained` adds
    a second single-substitution lookup that takes the first one's output
    further (a -> a.alt, then a.alt -> a.alt2 and b -> b.alt)."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    glyphs = [".notdef", "a", "a.alt", "a.alt2", "b", "b.alt", "f", "i", "f_i"]
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(glyphs)
    fb.setupCharacterMap({ord("a"): "a", ord("b"): "b", ord("f"): "f", ord("i"): "i"})
    pen = TTGlyphPen(None)
    pen.moveTo((0, 0)), pen.lineTo((0, 500)), pen.lineTo((400, 0)), pen.closePath()
    glyph = pen.glyph()
    fb.setupGlyf({g: glyph for g in glyphs})
    fb.setupHorizontalMetrics({g: (500 if g != "a.alt" else 520, 0) for g in glyphs})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": "T", "styleName": "Regular"})
    fb.setupOS2()
    fb.setupPost()
    rvrn = "sub a by a.alt;" if lookup_type == 1 else "sub a b by a.alt;"
    if chained:
        rvrn = "lookup one { sub a by a.alt; } one; lookup two { sub a.alt by a.alt2; sub b by b.alt; } two;"
    addOpenTypeFeaturesFromString(fb.font, f"""
        languagesystem DFLT dflt;
        languagesystem latn dflt;
        feature liga {{ sub f i by f_i; }} liga;
        feature rvrn {{ {rvrn} }} rvrn;
    """)
    return fb.font


def test_bake_rvrn_maps_single_substitutions_and_refuses_the_rest(build):
    font = _rvrn_font(1)
    assert build.bake_rvrn(font) == 1
    assert font.getBestCmap()[ord("a")] == "a.alt"
    assert _gsub_tags(font) == {"liga"}
    # the language systems now point at the features that are left
    gsub = font["GSUB"].table
    for srec in gsub.ScriptList.ScriptRecord:
        ls = srec.Script.DefaultLangSys
        assert [gsub.FeatureList.FeatureRecord[i].FeatureTag for i in ls.FeatureIndex] == ["liga"]
    assert build.bake_rvrn(font) == 0  # nothing left to bake
    with pytest.raises(ValueError, match="not a single substitution"):
        build.bake_rvrn(_rvrn_font(4))


def test_bake_rvrn_composes_chained_lookups(build):
    """Lookups apply one after the other: a -> a.alt in the first and
    a.alt -> a.alt2 in the second draws a.alt2, so the cmap must point there
    (not at the first lookup's output)."""
    font = _rvrn_font(1, chained=True)
    gsub = font["GSUB"].table
    rvrn = next(r for r in gsub.FeatureList.FeatureRecord if r.FeatureTag == "rvrn")
    assert len(rvrn.Feature.LookupListIndex) == 2
    assert build.bake_rvrn(font) == 2
    cmap = font.getBestCmap()
    assert (cmap[ord("a")], cmap[ord("b")], cmap[ord("f")]) == ("a.alt2", "b.alt", "f")
    assert _gsub_tags(font) == {"liga"}


def test_served_subsets_draw_words_at_the_table_widths(build):
    """The contract of the metric tables (catalogue v2 §11): a served
    subset, shaped with its default features (what Chromium and the render
    worker draw), measures every test word like the tables do — exactly,
    except the faces that keep a width-changing feature (SHAPED_DRIFT),
    whose worst drift stays within its measured bound. A new face with an
    undeclared ligature or contextual form fails here."""
    pytest.importorskip("uharfbuzz")
    served = REPO / "web" / "public" / "fonts" / "captions"
    files = {p.name: p.read_bytes() for p in served.glob("*.woff2")}
    drift = build.shaped_drift(files)
    assert set(drift) == {f.id for f in build.FONTS}
    for fid, (rel, word) in drift.items():
        assert rel <= build.SHAPED_DRIFT.get(fid, 0.0), (fid, word, rel)
    exact = {fid for fid, (rel, _) in drift.items() if rel == 0}
    # the faces of wave 3a without a kept feature draw exactly like their tables
    assert {"instrument-serif-400i", "gloria-hallelujah-400", "fraunces-900s", "courier-prime-700",
            "jersey-10-400", "vt323-400"} <= exact
    # Pacifico keeps calt on purpose: the drift is real, and bounded
    assert 0.09 < drift["pacifico-400"][0] <= build.SHAPED_DRIFT["pacifico-400"]
    assert build.drift_problems(files) == []
    # VT323 with its ligatures would fail: "fluffy" is a third narrower
    vt = next(f for f in build.FONTS if f.id == "vt323-400")
    data = (ASSETS / vt.file).read_bytes()
    cps = sorted(cp for cp in TTFont(io.BytesIO(data)).getBestCmap() if build.in_ranges(cp, build.SUBSETS["latin"]))
    files["vt323-400.latin.woff2"] = fm.make_subset(data, cps, "woff2")
    assert any(p.startswith("vt323-400: drawn width of") for p in build.drift_problems(files))
