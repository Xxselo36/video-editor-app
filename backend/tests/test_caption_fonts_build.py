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
