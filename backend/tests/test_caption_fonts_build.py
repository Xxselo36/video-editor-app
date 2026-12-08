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


def test_every_font_in_the_repo_keeps_its_licence_records(build, tmp_path):
    """OFL condition 2, Apache-2.0 4(b): every font in docs/ and web/ (a
    subset, so a modified version), as a file or a data: URI, keeps name IDs
    0, 13 and 14, and an Apache-licensed one says in name ID 5 that it was
    modified. Planted subsets without them are found in both forms."""
    import base64

    from fontTools import subset as ft_subset

    assert build.unlicensed_fonts() == []
    served = REPO / "web" / "public" / "fonts" / "captions"

    def bare(file: str, text: str, flavor: str) -> bytes:
        """A subset as a plain fontTools call makes it: name IDs 0-6 only."""
        font = TTFont(ASSETS / file)
        opts = ft_subset.Options()
        opts.flavor = flavor
        sub = ft_subset.Subsetter(opts)
        sub.populate(unicodes=[ord(c) for c in text])
        sub.subset(font)
        font.flavor = flavor
        buf = io.BytesIO()
        font.save(buf)
        return buf.getvalue()

    no_records = bare("Anton-Regular.ttf", "Hallo", "woff")
    assert {r.nameID for r in TTFont(io.BytesIO(no_records))["name"].names} == {0, 1, 2, 3, 4, 5, 6}
    # Apache-licensed, with its licence records but no modification note
    unmarked = fm.make_subset((ASSETS / "LuckiestGuy-Regular.ttf").read_bytes(), [ord(c) for c in "Hallo"], "woff2")
    assert "apache" in TTFont(io.BytesIO(unmarked))["name"].getDebugName(13).lower()
    # Apache-licensed without any licence record: found by its family name
    lucky_bare = bare("LuckiestGuy-Regular.ttf", "Hallo", "woff")

    def page(*blobs: tuple[str, bytes]) -> str:
        faces = "".join(f'@font-face{{font-family:"X{i}";src:url(data:{mime};base64,'
                        f'{base64.b64encode(b).decode()})}}' for i, (mime, b) in enumerate(blobs))
        return f"<style>{faces}</style>"

    (tmp_path / "docs" / "mock").mkdir(parents=True)
    (tmp_path / "docs" / "mock" / "a.html").write_text(
        page(("font/woff", no_records), ("font/woff2", unmarked), ("font/woff", lucky_bare)), encoding="utf-8")
    (tmp_path / "docs" / "x.woff").write_bytes(no_records)
    (tmp_path / "docs" / "y.woff2").write_bytes(unmarked)
    # the served subsets, as files and embedded, pass
    lucky = (served / "luckiest-guy-400.latin.woff2").read_bytes()
    anton = (served / "anton-400.latin.woff2").read_bytes()
    (tmp_path / "docs" / "ok.woff2").write_bytes(lucky)
    (tmp_path / "docs" / "mock" / "ok.html").write_text(
        page(("font/woff2", lucky), ("font/woff2", anton)), encoding="utf-8")
    errors = build.unlicensed_fonts(str(tmp_path), ("docs",))
    assert sorted(errors) == sorted([
        "docs/mock/a.html: an embedded font lacks name ID 13, 14 (copyright, licence)",
        "docs/mock/a.html: an embedded font is Apache-licensed and modified, but its version string "
        "(name ID 5) doesn't say so",
        "docs/mock/a.html: an embedded font lacks name ID 13, 14 (copyright, licence)",
        "docs/mock/a.html: an embedded font is Apache-licensed and modified, but its version string "
        "(name ID 5) doesn't say so",
        "docs/x.woff lacks name ID 13, 14 (copyright, licence)",
        "docs/y.woff2 is Apache-licensed and modified, but its version string (name ID 5) doesn't say so",
    ]), errors
    # a font without its copyright line is named too
    font = TTFont(io.BytesIO(no_records))
    font["name"].removeNames(nameID=0)
    buf = io.BytesIO()
    font.save(buf)
    (tmp_path / "docs" / "x.woff").write_bytes(buf.getvalue())
    assert "docs/x.woff lacks name ID 0, 13, 14 (copyright, licence)" in build.unlicensed_fonts(str(tmp_path), ("docs",))


def test_mockup_fonts_are_the_source_glyphs(build):
    """The subsets embedded in the design mockups are the faces in
    assets/caption-fonts/: same advances and outlines for every codepoint."""
    import base64
    import re

    from fontTools.pens.recordingPen import DecomposingRecordingPen

    sources = {}
    for f in build.FONTS:
        font = TTFont(ASSETS / f.file)
        sources[font["name"].getDebugName(4)] = font

    def outline(font, glyph):
        glyphs = font.getGlyphSet()
        pen = DecomposingRecordingPen(glyphs)
        glyphs[glyph].draw(pen)
        return pen.value

    seen = 0
    for page in sorted((REPO / "docs" / "mockups").rglob("*.html")):
        for m in re.finditer(r"data:font/[a-z0-9]+;base64,([A-Za-z0-9+/=]+)", page.read_text(encoding="utf-8")):
            sub = TTFont(io.BytesIO(base64.b64decode(m.group(1))))
            src = sources[sub["name"].getDebugName(4)]
            cmap, src_cmap = sub.getBestCmap(), src.getBestCmap()
            for cp, glyph in cmap.items():
                assert sub["hmtx"][glyph][0] == src["hmtx"][src_cmap[cp]][0], (page.name, cp)
                assert outline(sub, glyph) == outline(src, src_cmap[cp]), (page.name, cp)
            seen += 1
    assert seen >= 40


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
