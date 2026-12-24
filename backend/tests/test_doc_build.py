"""The edit document built at analysis end (UT3): words before the
caption-unit gluing, filler flags, the LLM cleanup applied as a token
diff (testdata/text_edit_vectors.json, shared with the web's
state/textEdit.ts), style precedence incl. the review-D11 paths, and the
tables shared with the web caption engine."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from backend import doc as D

REPO = Path(__file__).resolve().parents[2]
EDITS = json.loads((REPO / "testdata" / "text_edit_vectors.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("v", EDITS["vectors"], ids=[v["name"] for v in EDITS["vectors"]])
def test_text_edit_vectors(v):
    out = D.apply_text_edit(v["words"], v["text"], v.get("taken"))
    strip = [{k: x for k, x in w.items() if k not in ("start", "end")} for w in out]
    assert strip == [{k: x for k, x in w.items() if k not in ("start", "end")}
                     for w in v["expected"]]
    for w, e in zip(out, v["expected"]):
        assert w["start"] == pytest.approx(e["start"], abs=1e-6)
        assert w["end"] == pytest.approx(e["end"], abs=1e-6)


def test_text_edit_keeps_input_and_order():
    words = [{"id": f"w{i}", "text": t, "start": i * 0.3, "end": i * 0.3 + 0.25}
             for i, t in enumerate(["so", "we", "are", "gonna", "win", "this"])]
    before = json.loads(json.dumps(words))
    for text in ["so we will win", "we are going to win this one", "", "gonna gonna gonna", "this so"]:
        out = D.apply_text_edit(words, text)
        assert [w["text"] for w in out] == D.tokenize(text)
        assert len({w["id"] for w in out}) == len(out)
        for i, w in enumerate(out):
            assert 0 <= w["start"] <= w["end"] <= 1.75
            assert i == 0 or w["start"] >= out[i - 1]["start"]
    assert words == before


# ── tables shared with web/src/lib/captions ──────────────────────────


def test_preset_order_matches_the_web():
    # the ids live in presetIds.ts (catalogue v2: the landing loads them
    # without the looks); the web's default live list is every one of them
    ts = (REPO / "web/src/lib/captions/presetIds.ts").read_text()
    block = ts[ts.index("export const LAUNCH_PRESETS"):]
    block = block[:block.index("]")]
    assert tuple(re.findall(r'"([a-z]+)"', block)) == D.LAUNCH_PRESETS
    assert tuple(D.support()["presets"]) == D.LAUNCH_PRESETS
    assert f'DEFAULT_PRESET: PresetId = "{D.DEFAULT_PRESET}"' in ts
    assert "DEFAULT_LIVE_PRESETS: string = LAUNCH_PRESETS.join(\",\")" in ts
    assert D.DEFAULT_LIVE_PRESETS == ",".join(D.LAUNCH_PRESETS)


def test_catalogue_v2_wave1_presets(monkeypatch):
    new = ("edge", "extrude", "marker", "underline", "metal", "glitch")
    assert D.LAUNCH_PRESETS[12:18] == new
    assert "cyber" not in D.PRESET_IDS
    # an unset (or empty) CLEO_CAPTION_PRESETS_LIVE offers them; a narrowed one doesn't
    monkeypatch.delenv("CLEO_CAPTION_PRESETS_LIVE", raising=False)
    assert D.live_presets() == list(D.PRESET_IDS)
    monkeypatch.setenv("CLEO_CAPTION_PRESETS_LIVE", "")
    assert set(new) <= set(D.live_presets())
    assert D.live_presets("power,marker") == ["power", "marker", "none"]
    # the shared script table: Anton has no Cyrillic, Marker falls back to Montserrat
    assert D.support_level("edge", "ru") == "unavailable"
    assert D.support_level("marker", "ru") == "fallback"
    assert D.support_level("marker", "hi") == "native"
    assert D.support_level("glitch", "hi") == "unavailable"
    assert all(D.support_level(p, "ja") == "fallback" for p in new)
    # Hindi still starts with Karaoke (the shipped order breaks the tie)
    assert D.recommended("hi")[0] == "karaoke"


WAVE2 = ("headline", "sticker", "banner", "comic", "pills", "scribble", "card",
         "chat", "news", "cinema")


def test_catalogue_v2_wave2_presets(monkeypatch):
    # wave 3a appended nine presets after these ten; Cyber is dropped for good
    assert D.LAUNCH_PRESETS[18:28] == WAVE2
    assert "cyber" not in D.PRESET_IDS
    monkeypatch.delenv("CLEO_CAPTION_PRESETS_LIVE", raising=False)
    assert set(WAVE2) <= set(D.live_presets())
    assert D.live_presets("power,news") == ["power", "news", "none"]
    # catalogue §10: own face, a same-weight fallback, or greyed
    assert D.support_level("sticker", "ru") == "fallback"     # Baloo 2: no Cyrillic
    assert D.support_level("sticker", "hi") == "native"
    assert D.support_level("card", "hi") == "fallback"        # Poppins for Devanagari
    assert D.support_level("chat", "uk") == "native"
    assert D.support_level("comic", "ru") == "unavailable"    # Bangers
    assert D.support_level("cinema", "ru") == "unavailable"   # Instrument Serif
    assert D.support_level("headline", "ja") == "unavailable"  # the condensed face is the look
    assert all(D.support_level(p, "ja") == "fallback" for p in WAVE2 if p != "headline")
    # Vietnamese: only the faces without its letters are greyed (Poppins, Instrument Serif)
    assert D.support_level("pills", "vi") == "unavailable"
    assert D.support_level("cinema", "vi") == "unavailable"
    assert D.support_level("pills", "ro") == "native"
    assert D.support_level("news", "vi") == "native"
    # wave 3b: Poppins has no Vietnamese letters, the Vietnamese subsets made that visible
    assert D.support_level("karaoke", "vi") == "unavailable"
    assert "pills" not in D.recommended("vi")
    assert D.recommended("hi")[0] == "karaoke"


def test_v1_aliases_match_migrate_ts():
    ts = (REPO / "web/src/lib/captions/migrate.ts").read_text()
    rows = re.findall(r'^\s+(\w+): \{ presetId: "(\w+)", overrides: (\{[^}]*\}) \},', ts, re.M)
    web = {k: {"presetId": p, "overrides": json.loads(re.sub(r"(\w+):", r'"\1":', o))}
           for k, p, o in rows}
    assert web == D.V1_PRESETS


def test_live_list():
    assert D.live_presets("clipper,power") == ["clipper", "power", "none"]
    assert D.live_presets("all") == list(D.PRESET_IDS)
    assert D.live_presets(" Neon, bogus ") == ["neon", "none"]


# ── style precedence ─────────────────────────────────────────────────


def test_new_user_gets_power():
    # review D11: no caption_preset / hint / prefs → power (caption_preset
    # of the v1 upload screen is not read)
    s = D.resolve_style({"caption_preset": "clipper"}, None, "de", "9:16")
    assert s == {"presetId": "power", "overrides": {}}


def test_precedence_order():
    prefs = {"caption_style_by_aspect": {"9:16": {"presetId": "neon", "overrides": {"y": 0.6}},
                                         "16:9": {"presetId": "subtitle", "overrides": {}}}}
    settings = {"caption_style_hint": "clipper"}
    assert D.resolve_style(settings, prefs, "en", "9:16")["presetId"] == "neon"
    assert D.resolve_style(settings, prefs, "en", "9:16")["overrides"] == {"y": 0.6}
    assert D.resolve_style(settings, prefs, "en", "16:9")["presetId"] == "subtitle"
    # no prefs for this aspect → the hint (a browser with local jobs)
    assert D.resolve_style(settings, prefs, "en", "original")["presetId"] == "clipper"
    # picked while waiting beats everything
    picked = {**settings, "caption_style": {"presetId": "karaoke", "overrides": {}}}
    assert D.resolve_style(picked, prefs, "en", "9:16")["presetId"] == "karaoke"
    # v1 ids are migrated
    assert D.resolve_style({"caption_style_hint": "classic"}, None, "en", "9:16") == {
        "presetId": "power", "overrides": {"highlightColor": "#FFFFFF"}}
    # junk is skipped, not fatal
    assert D.resolve_style({"caption_style": "bogus", "caption_style_hint": 5}, None, "en",
                           "9:16")["presetId"] == "power"


def test_script_unavailable_takes_first_recommended():
    # clipper has no Cyrillic: ru gets a native preset, live first
    s = D.resolve_style({"caption_style_hint": "clipper"}, None, "ru", "9:16",
                        live=["clipper", "power", "none"])
    assert s["presetId"] == "power"
    # Hindi: power can't; karaoke is the first native Devanagari preset
    assert D.resolve_style({}, None, "hi", "9:16", live=D.PRESET_IDS)["presetId"] == "karaoke"
    # CJK: power has a fallback font, so it stays
    assert D.resolve_style({}, None, "ja", "9:16")["presetId"] == "power"
    assert D.resolve_style({"caption_style_hint": "mega"}, None, "ja", "9:16",
                           live=D.PRESET_IDS)["presetId"] == "power"
    # RTL: no preset at launch
    assert D.resolve_style({}, None, "ar", "9:16")["presetId"] == "none"


def test_every_language_we_offer_has_a_style_it_can_be_exported_with():
    """GET /config offers these languages for a video. One that the table
    doesn't name counts as Latin, gets any style, and its export stops at
    the first letter the style lacks: 27 of them did."""
    from backend.whisper_groq import SPOKEN_LANGUAGES
    table = D.support()["languages"]
    assert [lang for lang in SPOKEN_LANGUAGES if lang not in table] == []
    without = [lang for lang in SPOKEN_LANGUAGES if not D.has_captions(lang)]
    # In a script that is read from the right, or that no font of ours has.
    assert sorted(without) == sorted(
        ["ar", "he", "ur", "fa", "yi", "ps", "sd",
         "th", "ta", "ml", "te", "bn", "kn", "hy", "pa", "si", "km", "ka", "gu", "am",
         "lo", "my", "bo", "as"])
    for lang in SPOKEN_LANGUAGES:
        rec = D.recommended(lang, doc_version=D.DOC_VERSION)
        for picked in D.LAUNCH_PRESETS:
            got = D.resolve_style({"caption_style": picked}, None, lang, "9:16",
                                  live=D.PRESET_IDS)["presetId"]
            assert D.support_level(got, lang, D.DOC_VERSION) != "unavailable", (lang, picked)
            assert (got == "none") == (lang in without), (lang, picked)
        assert (rec == ["none"]) == (lang in without) and (len(rec) >= 8 or rec == ["none"]), lang


def test_a_wide_alphabet_is_offered_the_styles_that_stay_themselves_in_a_plain_sans():
    """Greek, Azeri, Kazakh …: letters no style's font has. Drawn in the
    last resort's, by the styles CJK is drawn by; the others are greyed."""
    rows = D.support()["presets"]
    for lang in ("el", "az", "kk", "mn", "tg", "tt", "ba", "yo", "ln", "ha"):
        assert D.script_of_lang(lang) == "wide"
        for p in D.LAUNCH_PRESETS:
            for v in (2, 3):
                assert D.support_level(p, lang, v) == rows[p]["cjk"], (p, lang)
    assert D.resolve_style({"caption_style": "clipper"}, None, "el", "9:16",
                           live=D.PRESET_IDS)["presetId"] == "power"
    assert D.resolve_style({"caption_style": "neon"}, None, "el", "9:16",
                           live=D.PRESET_IDS)["presetId"] == "neon"


def test_recommended_rules():
    # catalogue v2 §9 (owner-approved): 16:9 → Subtitle Bar, Cinema, News Bar;
    # slow talkers → Karaoke, Follow Along, Minimal (were Subtitle Bar, Minimal
    # and Karaoke, Subtitle Bar); fast talkers unchanged
    assert D.recommended("en", "16:9")[:3] == ["subtitle", "cinema", "news"]
    # Cinema can't caption Cyrillic: a Russian 16:9 video gets the others
    assert D.recommended("ru", "16:9")[:2] == ["subtitle", "news"]
    assert "cinema" not in D.recommended("ru", "16:9")
    assert D.recommended("en", "9:16", words_per_s=3.5)[:3] == ["power", "punch", "edge"]
    # Color Edge can't caption Cyrillic: a fast Russian talker gets the next ones
    assert "edge" not in D.recommended("ru", "9:16", words_per_s=3.5)
    assert D.recommended("en", "9:16", words_per_s=1.5)[:3] == ["karaoke", "card", "minimal"]
    # Hindi: Follow Along only by its Poppins fallback, so native Karaoke stays first
    assert D.recommended("hi", "9:16", words_per_s=1.5)[0] == "karaoke"
    assert "clipper" not in D.recommended("ru")
    assert D.recommended("he") == ["none"]


def test_aspect():
    assert D.aspect_of({"target_aspect": "16:9"}) == "16:9"
    assert D.aspect_of({"smartcam_enabled": True, "smartcam_format": "portrait"}) == "9:16"
    assert D.aspect_of({"smartcam_enabled": False, "smartcam_format": "landscape"}) == "original"


# ── words ────────────────────────────────────────────────────────────


RAW = [  # Whisper words, before src/audio.py glues "so" + "we"
    {"word": " So", "start": 0.5, "end": 0.7, "probability": 0.91},
    {"word": " äh,", "start": 0.7, "end": 1.1, "probability": 0.5},
    {"word": " we", "start": 1.2, "end": 1.35, "probability": 1.0},
    {"word": " gonna", "start": 1.35, "end": 1.7},
    {"word": " you", "start": 1.8, "end": 1.9},
    {"word": " know", "start": 1.9, "end": 2.1},
    {"word": "...", "start": 2.2, "end": 2.6},
    {"word": " win.", "start": 2.7, "end": 3.0},
]


def test_words_keep_every_token_and_flag_fillers():
    words = D.words_from_transcript(RAW, fillers=[{"start": 1.8, "end": 2.1, "word": "you know"}])
    assert [w["text"] for w in words] == ["So", "äh,", "we", "gonna", "you", "know", "...", "win."]
    assert [w["id"] for w in words][:3] == ["w0001", "w0002", "w0003"]
    flagged = [w["text"] for w in words if w.get("filler")]
    assert flagged == ["äh,", "..."]
    assert all(w.get("hidden") for w in words if w.get("filler"))
    # UX10: the words of a filler range that are no filler sound are cut
    # (why), not hidden: a restored range gets its captions back
    assert [(w["text"], w.get("cut"), w.get("hidden")) for w in words if w.get("cut")] == [
        ("you", "filler", None), ("know", "filler", None)]
    assert words[0]["conf"] == 0.91 and "conf" not in words[2]   # 1.0 = no real value


def test_sentence_punctuation_tokens_stay_visible():
    words = D.words_from_transcript([{"word": "晴れ", "start": 0, "end": 0.4},
                                     {"word": "。", "start": 0.4, "end": 0.45},
                                     {"word": "…", "start": 0.5, "end": 0.9}])
    assert [bool(w.get("hidden")) for w in words] == [False, False, True]


def test_cleanup_diff_keeps_timing():
    words = D.words_from_transcript(RAW)
    # the caption units of src/audio.py (fillers dropped, <= 3 chars glued)
    units = [{"text": "So we", "original_start": 0.5, "original_end": 1.35},
             {"text": "gonna", "original_start": 1.35, "original_end": 1.7},
             {"text": "you know", "original_start": 1.8, "original_end": 2.1},
             {"text": "... win.", "original_start": 2.2, "original_end": 3.0}]
    out = D.apply_cleanup(words, units, {0: "So we", 1: "going to", 3: "win."})
    by_text = {w["text"]: w for w in out}
    assert [w["text"] for w in out] == ["So", "äh,", "we", "going", "to", "you", "know", "win."]
    assert (by_text["So"]["start"], by_text["we"]["end"]) == (0.5, 1.35)
    assert by_text["äh,"]["start"] == 0.7            # the filler sound is left alone
    assert by_text["going"]["start"] == 1.35 and by_text["to"]["end"] == 1.7
    assert by_text["going"]["end"] == pytest.approx(1.35 + 0.35 * 5 / 7, abs=1e-3)
    assert by_text["to"]["id"].startswith(by_text["going"]["id"] + ".")
    # "..." deleted: its time went to the word after it
    assert by_text["win."]["start"] == 2.2


def test_cleanup_boundary_word_belongs_to_the_next_unit():
    words = D.words_from_transcript([{"word": "so", "start": 1.0, "end": 1.2},
                                     {"word": "good", "start": 1.25, "end": 1.6},
                                     {"word": "yes", "start": 1.6, "end": 1.6}])
    units = [{"text": "so good", "original_start": 1.0, "original_end": 1.6},
             {"text": "yes", "original_start": 1.6, "original_end": 1.6}]
    out = D.apply_cleanup(words, units, {0: "So good", 1: "Yes."})
    assert [(w["id"], w["text"], w["start"], w["end"]) for w in out] == [
        ("w0001", "So", 1.0, 1.2), ("w0002", "good", 1.25, 1.6), ("w0003", "Yes.", 1.6, 1.6)]
    # only the first unit rewritten: "yes" is left alone, not deleted
    out = D.apply_cleanup(words, units, {0: "so good!"})
    assert [w["text"] for w in out] == ["so", "good!", "yes"]


def test_cleanup_many_units_in_one_pass():
    raw = [{"word": f"w{i}", "start": i * 0.5, "end": i * 0.5 + 0.4} for i in range(3000)]
    units = [{"text": f"w{i}", "original_start": i * 0.5, "original_end": i * 0.5 + 0.4}
             for i in range(3000)]
    out = D.apply_cleanup(D.words_from_transcript(raw), units,
                          {i: f"x{i} y{i}" for i in range(0, 3000, 2)})
    assert len(out) == 4500
    assert [w["text"] for w in out[:4]] == ["x0", "y0", "w1", "x2"]
    D.check_words(out)


def test_words_from_units_fallback():
    units = [{"text": "Hi there", "start": 0.0, "end": 1.0, "original_start": 2.0, "original_end": 3.0},
             {"text": "Hi there", "start": 1.0, "end": 1.2, "original_start": 2.0, "original_end": 3.0}]
    words = D.words_from_units(units)
    assert [(w["text"], w["start"], w["end"]) for w in words] == [("Hi", 2.0, 2.5), ("there", 2.5, 3.0)]


def test_build_doc_shape():
    words = D.words_from_transcript(RAW)
    doc = D.build_doc(words, "en", {"smartcam_enabled": True, "smartcam_format": "portrait"},
                      segments=[(0.4, 3.1)])
    assert doc["v"] == 3 and doc["clips"] is None and doc["rev"] == 0   # wave 3b: DOC_VERSION 3
    assert doc["language"] == "en" and doc["format"] == {"aspect": "9:16"}
    assert doc["style"] == {"presetId": "power", "overrides": {}}
    assert len(doc["words"]) == len(RAW)
    json.dumps(doc)  # storable as is


def test_commit_change_reads_the_style_picked_while_processing():
    class J:
        status = "processing"
        settings = {"caption_style": "neon"}
    res = {"doc": D.build_doc(D.words_from_transcript(RAW), "en", {}), "segments": []}
    change = D.commit_change({"status": "awaiting_review"}, res)
    out = change(J())
    assert out["doc"]["style"]["presetId"] == "neon" and out["doc_rev"] == 0
    assert res["doc"]["style"]["presetId"] == "power"   # the result isn't changed
    J.status = "error"
    assert change(J()) is None


WAVE3A = ("lightbold", "serifmix", "magazine", "script", "notes", "retro",
          "typewriter", "pixel", "terminal")


def test_catalogue_v2_wave3a_presets(monkeypatch):
    assert D.LAUNCH_PRESETS[28:] == WAVE3A
    assert len(D.LAUNCH_PRESETS) == 37
    monkeypatch.delenv("CLEO_CAPTION_PRESETS_LIVE", raising=False)
    assert set(WAVE3A) <= set(D.live_presets())
    assert D.live_presets("power,typewriter") == ["power", "typewriter", "none"]
    # catalogue §10: a level holds for both faces of a spoken-word-face look
    rows = D.support()["presets"]
    assert rows["lightbold"]["highlightFont"] == "montserrat-800"
    assert rows["serifmix"]["highlightFont"] == "oswald-700"
    assert rows["magazine"]["highlightFont"] == "elegant-serif-800i"
    for p in ("lightbold", "magazine", "script"):
        assert D.support_level(p, "ru") == "native"
        assert D.support_level(p, "uk") == "native"
    for p in ("serifmix", "notes", "retro", "typewriter", "pixel", "terminal"):
        assert D.support_level(p, "ru") == "unavailable"
    assert all(D.support_level(p, "hi") == "unavailable" for p in WAVE3A)
    # Typewriter and Terminal keep their look in CJK with the Noto fallback; the rest need their face
    assert D.support_level("typewriter", "ja") == "fallback"
    assert D.support_level("terminal", "ko") == "fallback"
    assert D.support_level("lightbold", "ja") == "unavailable"
    assert D.support_level("magazine", "zh") == "unavailable"
    # gaps: Vietnamese where a face lacks its letters (the other five draw them from their
    # Vietnamese subsets since wave 3b), Gloria Hallelujah without Ț ț
    for p in WAVE3A:
        vi = "unavailable" if p in ("serifmix", "notes", "typewriter", "pixel") else "native"
        assert D.support_level(p, "vi") == vi, p
    assert D.support_level("notes", "ro") == "unavailable"
    assert D.support_level("notes", "de") == "native"
    assert D.support_level("typewriter", "ro") == "native"
    # no recommendation rule names them: the first picks are unchanged
    assert D.recommended("en", "16:9")[:3] == ["subtitle", "cinema", "news"]
    assert D.recommended("en", None, 4.0)[:3] == ["power", "punch", "edge"]
    assert D.recommended("hi")[0] == "karaoke"
    assert D.recommended("ar") == ["none"]


def test_doc_version_picks_the_rules():
    """Wave 3b (catalogue v2 §4): new docs are version 3; a doc's `v` picks
    the support levels (script-support.json "v3"), version 2 keeps today's."""
    assert D.DOC_VERSION == 3 and D.LEGACY_DOC_VERSION == 2
    assert [D.doc_version(d) for d in (None, {}, {"v": 2}, {"v": "3"}, {"v": True}, {"v": 3}, {"v": 4})] \
        == [2, 2, 2, 2, 2, 3, 3]
    # One Word and Color Edge caption Cyrillic in Oswald, in version-3 docs only
    for p in ("punch", "edge"):
        for lang in ("ru", "uk"):
            assert D.support_level(p, lang) == "unavailable"
            assert D.support_level(p, lang, 2) == "unavailable"
            assert D.support_level(p, lang, 3) == "fallback"
    assert D.support()["v3"]["fallbacks"] == {"anton-400": {"cyrillic": "oswald-700"}}
    # every other preset and language: the same level in both versions
    for p in D.LAUNCH_PRESETS:
        for lang in ("en", "de", "ru", "uk", "hi", "ja", "vi", "ro", "ar"):
            if p in ("punch", "edge") and lang in ("ru", "uk"):
                continue
            assert D.support_level(p, lang, 3) == D.support_level(p, lang, 2), (p, lang)
    # a fast Russian talker: One Word and Color Edge only where the doc is version 3,
    # as the first fallbacks (after every native preset)
    old = D.recommended("ru", "9:16", words_per_s=3.5)
    assert "edge" not in old and "punch" not in old
    rec = D.recommended("ru", "9:16", words_per_s=3.5, doc_version=3)
    natives = [p for p in rec if D.support_level(p, "ru", 3) == "native"]
    assert rec[:len(natives)] == natives and rec[len(natives):len(natives) + 2] == ["punch", "edge"]
    assert [p for p in rec if p not in ("punch", "edge")] == old


def test_new_docs_resolve_their_style_with_version_3_rules():
    # One Word for a Russian transcript: a new doc keeps it (Oswald fallback) ...
    doc = D.build_doc(D.words_from_transcript(RAW), "ru", {"caption_style": "punch"}, live=D.PRESET_IDS)
    assert doc["v"] == 3 and doc["style"]["presetId"] == "punch"
    # ... the rules of version 2 would replace it
    assert D.resolve_style({"caption_style": "punch"}, None, "ru", "9:16", live=D.PRESET_IDS,
                           doc_version=2)["presetId"] == "power"

    # the commit keeps the analysed doc's version
    class J:
        status = "processing"
        settings = {"caption_style": "edge"}
    res = {"doc": doc, "segments": []}
    out = D.commit_change({"status": "awaiting_review"}, res)(J())
    assert out["doc"]["v"] == 3 and out["doc"]["style"]["presetId"] == "edge"


def test_a_doc_keeps_its_version_when_edited():
    for v in (2, 3):
        doc = {**D.build_doc(D.words_from_transcript(RAW), "en", {}), "v": v}
        new, rev = D.apply_patch(doc, 0, {"base_rev": 0, "rev": 5, "style": {"presetId": "minimal",
                                                                             "overrides": {"highlightColor": "#FF5CA8"}}})
        assert new["v"] == v and rev == 5 and new["style"]["presetId"] == "minimal"
    # a PATCH cannot carry `v`
    with pytest.raises(D.DocError) as e:
        D.apply_patch(doc, 0, {"base_rev": 0, "rev": 1, "v": 3})
    assert (e.value.status, e.value.code) == (400, "unknown_field")


def test_script_support_remainders():
    """Wave 3b (catalogue v2 §10): Mega greyed for Romanian and Vietnamese,
    the Poppins and Rubik looks for Vietnamese (their faces lack the
    letters), the five wave-3a looks whose faces have them offered."""
    rows = D.support()["presets"]
    assert rows["mega"]["gaps"] == ["ro", "vi"]
    for p in ("karaoke", "reveal", "neon", "gradient", "extrude", "marker", "metal"):
        assert rows[p]["gaps"] == ["vi"], p
        assert D.support_level(p, "vi") == "unavailable", p
        assert D.support_level(p, "ro") == "native", p
    for p in ("lightbold", "magazine", "script", "retro", "terminal", "power", "elegant", "subtitle"):
        assert "vi" not in rows[p].get("gaps", []), p
        assert D.support_level(p, "vi") == "native", p
    assert D.support_level("mega", "ro") == "unavailable"
    assert D.support_level("mega", "de") == "native"
    # Ukrainian follows Russian's levels (every Cyrillic face has Ґ Є І Ї: font-coverage.py)
    for p in D.LAUNCH_PRESETS:
        for v in (2, 3):
            assert D.support_level(p, "uk", v) == D.support_level(p, "ru", v), (p, v)
