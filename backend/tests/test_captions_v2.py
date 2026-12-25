"""UT4: caption engine v2 on the render (backend/captions_v2.py) — the
switch, the engine pinned at a job's first render, the style and words a
v2 render draws, the clip plan and filter graph, and how a v2 spec
travels (render_r2's spawn, the local path, the volume path). The real
render (Node layer + ffmpeg) is in captions/test_captions_v2_render.py.
"""
from __future__ import annotations

import subprocess
import sys
import time
import types
from fractions import Fraction

import pytest

import backend.main as M
from backend import captions_v2 as C
from backend import doc as edit_doc
from backend import errors, media, pipeline, storage
from backend.jobs import store

DOC_WORDS = [
    {"id": "w0001", "text": "Nobody", "start": 0.00, "end": 0.34},
    {"id": "w0002", "text": "waits", "start": 0.37, "end": 0.66},
    {"id": "w0003", "text": "äh", "start": 0.70, "end": 0.90, "filler": True, "hidden": True},
    {"id": "w0004", "text": "ten", "start": 0.95, "end": 1.10},
    {"id": "w0005", "text": "seconds.", "start": 1.12, "end": 1.50},
    {"id": "w0006", "text": "Really", "start": 2.00, "end": 2.40},
    {"id": "w0007", "text": "never.", "start": 2.45, "end": 2.90},
]
# The v1 editor's payload: word units with their source times (UX2).
UNITS = [
    {"start": 0.0, "end": 0.66, "text": "Nobody waits", "original_start": 0.0, "original_end": 0.66},
    {"start": 0.7, "end": 1.5, "text": "ten seconds.", "original_start": 0.95, "original_end": 1.50},
    # the same unit again (it spans a cut): taken once
    {"start": 0.9, "end": 1.5, "text": "ten seconds.", "original_start": 0.95, "original_end": 1.50},
    # edited in review: "Really never." → "Really never ever."
    {"start": 1.6, "end": 2.5, "text": "Really never ever.", "original_start": 2.0, "original_end": 2.9},
]


def _doc(style=None, words=None, lang="en"):
    return {"v": 2, "language": lang, "words": list(words or DOC_WORDS), "clips": None,
            "style": style or {"presetId": "power", "overrides": {}},
            "format": {"aspect": "9:16"}, "rev": 0}


def _job(**fields):
    job = store.create(None, {}, owner_id=None)
    base = dict(status="awaiting_review", mezz_key=f"jobs/{job.id}/mezz.mp4",
                segments=[(0.0, 1.5), (2.0, 3.0)], duration=3.0, language="en",
                settings={"caption_preset": "clipper", "style": "balanced",
                          "output_formats": []},
                doc=_doc(), mezz_fps=30.0, mezz_cfr=True)
    base.update(fields)
    store.update(job.id, **base)
    return store.get(job.id)


# ── switch and pinning ───────────────────────────────────────────────


def test_v1_without_an_opt_in_and_pinned_at_the_first_render(monkeypatch):
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "optin")
    job = _job()
    assert C.engine_default() == "optin"      # who asks gets v2
    assert C.prepare_render(store, job.id, job, UNITS) is None
    assert store.get(job.id).caption_engine == "v1"
    # The switch flips later: this project keeps v1 (review F11).
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "v2")
    assert C.prepare_render(store, job.id, store.get(job.id), UNITS) is None
    assert store.get(job.id).caption_engine == "v1"
    assert store.get(job.id).render_doc is None


@pytest.mark.parametrize("mode", ["v2", None])   # None: unset, the default
def test_v2_pins_and_snapshots(monkeypatch, mode):
    if mode:
        monkeypatch.setenv("CLEO_CAPTION_ENGINE", mode)
    else:
        monkeypatch.delenv("CLEO_CAPTION_ENGINE", raising=False)
    job = _job()
    spec = C.prepare_render(store, job.id, job, UNITS)
    assert spec is not None and spec["engine"] == "v2"
    assert spec["style"] == {"presetId": "clipper", "overrides": {}}
    assert spec["language"] == "en" and spec["fps"] == 30.0 and spec["cfr"] is True
    assert "loudness" not in spec
    got = store.get(job.id)
    assert got.caption_engine == "v2"
    assert got.render_doc["style"] == spec["style"]
    assert got.render_doc["words"] == spec["words"]
    # Back to v1 on the server: this project stays v2.
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "v1")
    assert C.prepare_render(store, job.id, got, UNITS)["engine"] == "v2"


@pytest.mark.parametrize("fields, why", [
    ({"doc": None}, "no edit document (analysed before UT3)"),
    ({"settings": {"caption_preset": "clean"}}, "minimal is not in this live list"),
    ({"language": "ru", "doc": _doc(lang="ru")}, "Clipper can't caption Cyrillic"),
])
def test_v2_only_for_docs_with_a_live_supported_style(monkeypatch, fields, why):
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "v2")
    monkeypatch.setenv("CLEO_CAPTION_PRESETS_LIVE", "clipper,power")
    job = _job(**fields)
    assert C.prepare_render(store, job.id, job, UNITS) is None, why
    assert store.get(job.id).caption_engine == "v1"


@pytest.mark.parametrize("fields", [
    {"output_keys": {"primary": "jobs/x/r1/primary.mp4"}},
    {"render_gen": 2},                                   # this is its 2nd render
    {"outputs": {"primary": "/data/old/cleo_output.mp4"}},   # legacy local job
    {"output_path": "/data/old/cleo_output.mp4"},
])
def test_projects_exported_before_ut4_stay_v1(monkeypatch, fields):
    """Exported with v1 before engines were pinned (caption_engine None):
    the switch must not change their look (DEPLOY.md §12)."""
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "v2")
    job = _job(**fields)
    assert C.prepare_render(store, job.id, job, UNITS) is None
    assert store.get(job.id).caption_engine == "v1"
    # its first render after POST /render bumped render_gen to 1: v2
    fresh = _job(render_gen=1)
    assert C.prepare_render(store, fresh.id, fresh, UNITS)["engine"] == "v2"


@pytest.mark.parametrize("value, mode", [
    (None, "v2"), ("", "v2"), (" ", "v2"), ("optin", "optin"), ("OPTIN", "optin"),
    ("v1", "v1"), ("off", "v1"), ("Off", "v1"), ("v2", "v2"), ("bogus", "v1"),
])
def test_engine_mode_values(monkeypatch, value, mode):
    if value is not None:
        monkeypatch.setenv("CLEO_CAPTION_ENGINE", value)
    assert C.engine_default() == mode


def test_live_list_opens_more_presets(monkeypatch):
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "v2")
    monkeypatch.setenv("CLEO_CAPTION_PRESETS_LIVE", "all")
    job = _job(settings={"caption_preset": "clean"})
    spec = C.prepare_render(store, job.id, job, UNITS)
    assert spec["style"] == {"presetId": "minimal", "overrides": {"y": 0.70}}


def test_all_twelve_presets_are_live_by_default(monkeypatch):
    """UT5: every launch preset is in the parity suite, so all go live;
    CLEO_CAPTION_PRESETS_LIVE still narrows the list."""
    monkeypatch.delenv("CLEO_CAPTION_PRESETS_LIVE", raising=False)
    assert edit_doc.live_presets() == list(edit_doc.PRESET_IDS)
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "v2")
    job = _job(settings={"caption_preset": "clean"})
    assert C.decide(job) == ("v2", "v2:minimal")
    monkeypatch.setenv("CLEO_CAPTION_PRESETS_LIVE", "power")
    assert C.decide(_job(settings={"caption_preset": "clean"})) == ("v1", "preset_not_live:minimal")


def test_per_caption_overrides_reach_the_layer():
    """UT5: the layer gets every override, the per-caption position and
    size (overrides.captions) included, and the words keep the doc ids
    the captions are keyed by."""
    over = {"y": 0.6, "captions": {"w0004": {"y": 0.3, "sizeScale": 1.2}}}
    spec = {"style": {"presetId": "power", "overrides": over}, "language": "en",
            "words": C.source_words(UNITS, DOC_WORDS)}
    mapped = C.output_words(spec, [{"start": 0.0, "end": 3.0, "speed": 1.0}])
    inp = C._layer_input(spec, mapped, {"W": 540, "H": 960, "fps": 30.0}, 90, [])
    assert inp["style"] == {"presetId": "power", "overrides": over}
    assert "w0004" in [w["id"] for w in inp["words"]]


def test_editor_engine(monkeypatch):
    assert C.editor_engine(_job()) == "v2"            # unset: the default
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "optin")
    assert C.editor_engine(_job()) == "optin"
    assert C.editor_engine(_job(caption_engine="v2")) == "v2"
    assert C.editor_engine(_job(caption_engine="v1")) == "v1"
    assert C.editor_engine(_job(doc=None)) == "v1"
    assert C.editor_engine(_job(render_gen=2)) == "v1"
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "v2")
    assert C.editor_engine(_job()) == "v2"
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "off")
    assert C.editor_engine(_job()) == "v1"
    assert C.editor_engine(_job(caption_engine="v2")) == "v2"


@pytest.mark.parametrize("mode", ["v2", "optin", None])
def test_editor_engine_says_v1_where_decide_would(monkeypatch, mode):
    """Review 12: the editor previews what the export draws — a style that
    isn't live, or can't caption the script, exports with v1."""
    if mode:
        monkeypatch.setenv("CLEO_CAPTION_ENGINE", mode)
    ru = _job(language="ru", doc=_doc(lang="ru"))            # clipper can't do Cyrillic
    assert C.editor_engine(ru) == "v1"
    assert C.decide(ru)[0] == "v1"
    monkeypatch.setenv("CLEO_CAPTION_PRESETS_LIVE", "power,karaoke")
    narrowed = _job()                                        # clipper not live
    assert C.editor_engine(narrowed) == "v1"
    monkeypatch.setenv("CLEO_CAPTION_PRESETS_LIVE", "clipper,power")
    ok = _job()
    assert C.editor_engine(ok) == (mode or "v2")


def test_a_broken_setup_renders_v1(monkeypatch):
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "v2")
    job = _job()
    monkeypatch.setattr(C, "build_spec", lambda *a: 1 / 0)
    assert C.prepare_render(store, job.id, job, UNITS) is None
    # … but a job pinned to v2 fails loudly instead of changing its look
    pinned = _job(caption_engine="v2")
    with pytest.raises(ZeroDivisionError):
        C.prepare_render(store, pinned.id, pinned, UNITS)


# ── style and words ──────────────────────────────────────────────────


def test_style_precedence():
    def j(**kw):
        return types.SimpleNamespace(**{"language": "en", **kw})
    doc = _doc(style={"presetId": "karaoke", "overrides": {"y": 0.6}})
    # a style picked for this job (PATCH /jobs) or an editor-saved doc
    assert C.style_for(j(doc=doc, doc_rev=0, settings={"caption_style": "karaoke",
                                                         "caption_preset": "clean"})
                       )["presetId"] == "karaoke"
    assert C.style_for(j(doc=doc, doc_rev=3.0, settings={"caption_preset": "clean"})
                       ) == {"presetId": "karaoke", "overrides": {"y": 0.6}}
    # otherwise the v1 preset's alias where the v1 export drew it (= UT1 preview)
    assert C.style_for(j(doc=doc, doc_rev=0, settings={"caption_preset": "classic"})
                       ) == {"presetId": "power",
                             "overrides": {"highlightColor": "#FFFFFF", "y": 0.72}}
    assert C.style_for(j(doc=doc, doc_rev=0, settings={"caption_preset": "clipper"})
                       ) == {"presetId": "clipper", "overrides": {}}
    assert C.style_for(j(doc=doc, doc_rev=0, settings={}))["presetId"] == "karaoke"
    assert C.style_for(j(doc=None, doc_rev=0, settings={}))["presetId"] == "power"


def test_source_words_from_units_and_doc():
    words = C.source_words(UNITS, DOC_WORDS)
    assert [w["text"] for w in words] == ["Nobody", "waits", "ten", "seconds.",
                                          "Really", "never", "ever."]
    # unchanged units keep the doc's own words (ids, timings); the hidden
    # filler between them isn't drawn
    assert words[:4] == [{k: w[k] for k in ("id", "text", "start", "end")}
                         for w in (DOC_WORDS[0], DOC_WORDS[1], DOC_WORDS[3], DOC_WORDS[4])]
    # an edited unit spreads its time over its tokens by length
    edited = words[4:]
    assert [w["id"] for w in edited] == ["u2w0", "u2w1", "u2w2"]
    assert edited[0]["start"] == 2.0 and edited[-1]["end"] == 2.9
    assert edited[0]["end"] == edited[1]["start"]
    assert all(a["end"] <= b["start"] + 1e-9 for a, b in zip(edited, edited[1:]))
    # no doc words at all: every unit split
    assert [w["id"] for w in C.source_words(UNITS[:1], [])] == ["u0w0", "u0w1"]
    assert C.source_words([], DOC_WORDS) == []


def test_units_over_many_words_are_edited_ones():
    """A unit takes the doc's words in its span when they are its tokens;
    one that lies over many more has text of its own, and isn't held
    against all of them."""
    words = [{"id": f"w{i}", "text": "word", "start": i * 0.1, "end": i * 0.1 + 0.09}
             for i in range(10_000)]
    whole = {"start": 0.0, "end": 90.0, "text": " ".join(["word"] * 900)}
    assert [w["id"] for w in C.source_words([whole], words)] == [
        f"w{i}" for i in range(900)]
    over = [{"start": i / 1000, "end": 999.0, "text": "all of it"} for i in range(3000)]
    began = time.process_time()
    out = C.source_words(over, words)
    assert time.process_time() - began < 4
    assert len(out) == 9000 and {w["text"] for w in out} == {"all", "of", "it"}


def test_ux8_payload_maps_onto_the_doc_words_with_forced_breaks():
    """The v2 editor's payload (UX8 captionSource → phrasesToUnits, made
    by the web code: testdata/captions/ux8_payload.json): glued units,
    hidden fillers dropped, forced breaks — on the doc's own words."""
    import json
    from conftest import REPO
    doc = json.loads((REPO / "testdata/captions/ux8_doc.json").read_text())
    payload = json.loads((REPO / "testdata/captions/ux8_payload.json").read_text())
    words = C.source_words(payload["subtitles"], doc["words"])
    shown = [w for w in doc["words"] if not w.get("hidden")]
    assert [w["id"] for w in words] == [w["id"] for w in shown]
    assert [(w["start"], w["end"]) for w in words] == [(w["start"], w["end"]) for w in shown]
    # the break on "you" and the hidden "um"'s break carried to "Show"
    assert [w["id"] for w in words if w.get("breakBefore")] == ["w0008", "w0012"]
    # a unit flagged breakBefore by the client does the same
    units = [dict(u) for u in payload["subtitles"]]
    units[2]["breakBefore"] = True                       # "ten seconds"
    flagged = C.source_words(units, doc["words"])
    assert next(w for w in flagged if w["id"] == "w0005").get("breakBefore")


def test_cjk_spec_carries_the_job_font_subset(monkeypatch):
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "v2")
    words = [{"id": "w0001", "text": "結果", "start": 0.0, "end": 0.5}]
    subsets = {"noto-sans-jp-800": {"family": "cc-noto-sans-jp-800-abcd1234",
                                    "rev": "abcd1234", "chars": "結果",
                                    "json": "jobs/x/fonts/a.json",
                                    "ttf": "jobs/x/fonts/a.ttf",
                                    "woff2": "jobs/x/fonts/a.woff2"}}
    job = _job(language="ja", doc=_doc(lang="ja", words=words),
               settings={"caption_preset": "classic"}, font_subsets=subsets)
    spec = C.prepare_render(store, job.id, job,
                            [{"text": "結果", "original_start": 0.0, "original_end": 0.5}])
    assert spec["language"] == "ja"
    assert spec["fonts"] == [{"id": "noto-sans-jp-800", "json": "jobs/x/fonts/a.json",
                              "ttf": "jobs/x/fonts/a.ttf"}]


JA_WORDS = [{"id": "w0001", "text": "結果", "start": 0.0, "end": 0.5},
            {"id": "w0002", "text": "です", "start": 0.6, "end": 1.0}]
# Edited in the v1 editor: "結果" → "成果" (成 isn't in the analysis subset).
JA_UNITS = [{"text": "成果", "original_start": 0.0, "original_end": 0.5},
            {"text": "です", "original_start": 0.6, "original_end": 1.0}]


def _ja_job(**fields):
    return _job(language="ja", doc=_doc(lang="ja", words=JA_WORDS),
                settings={"caption_preset": "classic"}, **fields)


def test_cjk_subset_is_remade_for_edited_text(monkeypatch):
    """The subset was made from the doc's words; an edit in the v1 editor
    adds a character: the render re-subsets (as /fonts/refresh) instead of
    drawing tofu."""
    pytest.importorskip("fontTools")
    from backend import font_subset
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "v2")
    job = _ja_job()
    import tempfile
    made = font_subset.make("noto-sans-jp-800", "結果です", tempfile.mkdtemp())
    subsets, _ = font_subset.store({"noto-sans-jp-800": made}, f"jobs/{job.id}/",
                                   lambda p, k, ct: media.put_file(p, k, content_type=ct))
    store.update(job.id, font_subsets=subsets)
    job = store.get(job.id)
    assert not font_subset.covers(subsets["noto-sans-jp-800"], "成果です")
    spec = C.prepare_render(store, job.id, job, JA_UNITS)
    got = store.get(job.id)
    entry = got.font_subsets["noto-sans-jp-800"]
    assert "成" in entry["chars"] and "結" in entry["chars"]   # doc text kept too
    assert spec["fonts"] == [{"id": "noto-sans-jp-800", "json": entry["json"],
                              "ttf": entry["ttf"]}]
    assert entry["ttf"] != subsets["noto-sans-jp-800"]["ttf"]
    assert got.caption_engine == "v2"
    # the old files are queued for deletion, their bytes no longer counted
    assert subsets["noto-sans-jp-800"]["ttf"] not in (got.media_bytes or {})


def test_emoji_dont_need_a_font_but_an_uncovered_kanji_does(monkeypatch):
    """Emoji are left out of the drawn text (fonts.ts stripUndrawable):
    they never trigger a re-subset; a kanji the subset lacks still does."""
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "v2")
    from backend import font_subset
    calls = []

    def refresh(st, job_id, job, text, ws):
        calls.append(text)
        return {"noto-sans-jp-800": {"chars": "成果結です", "json": "b.json", "ttf": "b.ttf"}}
    monkeypatch.setattr(font_subset, "refresh", refresh)
    covered = {"noto-sans-jp-800": {"chars": "結果です", "json": "a.json", "ttf": "a.ttf"}}
    emoji_units = [{"text": "結果🎉", "original_start": 0.0, "original_end": 0.5},
                   {"text": "です👍🏽", "original_start": 0.6, "original_end": 1.0}]
    job = _ja_job(font_subsets=covered)
    spec = C.prepare_render(store, job.id, job, emoji_units)
    assert calls == [] and spec["fonts"][0]["ttf"] == "a.ttf"
    job2 = _ja_job(font_subsets=covered)
    spec2 = C.prepare_render(store, job2.id, job2, [{**emoji_units[0], "text": "成果🎉"}])
    assert len(calls) == 1 and "成" in calls[0] and "🎉" not in calls[0]
    assert spec2["fonts"][0]["ttf"] == "b.ttf"
    assert C.drawable_text("ok👨‍👩‍👧1️⃣🇩🇪") == "ok1"


def test_cjk_without_any_subset_makes_one(monkeypatch):
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "v2")
    calls = []

    def refresh(st, job_id, job, text, ws):
        calls.append((job.font_subsets, text))
        return {"noto-sans-jp-800": {"chars": "成果結です", "json": "a.json", "ttf": "a.ttf"}}
    from backend import font_subset
    monkeypatch.setattr(font_subset, "refresh", refresh)
    job = _ja_job()
    spec = C.prepare_render(store, job.id, job, JA_UNITS)
    assert spec["fonts"] == [{"id": "noto-sans-jp-800", "json": "a.json", "ttf": "a.ttf"}]
    assert calls and "成" in calls[0][1] and "結" in calls[0][1]


def test_cjk_font_failure_renders_v1_or_fails_a_pinned_job(monkeypatch):
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "v2")
    from backend import errors, font_subset

    def broken(*a, **k):
        raise OSError("R2 down")
    monkeypatch.setattr(font_subset, "refresh", broken)
    job = _ja_job()
    # never exported: this render (and the project) stays v1
    assert C.prepare_render(store, job.id, job, JA_UNITS) is None
    assert store.get(job.id).caption_engine == "v1"
    # pinned to v2: no silent change of look, no tofu — the render fails
    pinned = _ja_job(caption_engine="v2")
    with pytest.raises(C.CaptionFontError) as e:
        C.prepare_render(store, pinned.id, pinned, JA_UNITS)
    assert errors.render_error_code(e.value) == "render_failed"


def test_loudness_rides_along_only_when_switched_on(monkeypatch):
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "v2")
    loud = {"I": -20.1, "TP": -3.0, "LRA": 5.0, "thresh": -30.4, "offset": 0.2}
    job = _job(audio_loudness=loud)
    assert "loudness" not in C.build_spec(job, UNITS, C.style_for(job))
    monkeypatch.setenv("CLEO_LOUDNORM", "1")
    assert C.build_spec(job, UNITS, C.style_for(job))["loudness"] == loud


# ── clip plan and filter graph ───────────────────────────────────────


def test_clip_plan_snaps_to_the_frame_grid():
    clips = C.clip_plan([(0.01, 1.01), (1.01, 2.0), (3.333, 4.0), (5.0, 5.01)],
                        [{"speed": 1.0}, {"speed": 2.0}, {}, {}], 30.0)
    assert [(c["start"], c["end"]) for c in clips] == [
        (0.0, 1.0), (1.0, 2.0), (100 / 30, 4.0)]   # 10 ms: under a frame, dropped
    assert [c["speed"] for c in clips] == [1.0, 2.0, 1.0]
    # the split at 1.0 continues the source: no fade there; 2.0 → 3.333 is a cut
    assert [(c["cut_before"], c["cut_after"]) for c in clips] == [
        (False, False), (False, True), (True, False)]
    assert C.output_frames(clips, 30.0) == 30 + 15 + 20


@pytest.mark.parametrize("clips, cfr, seg", [
    ([(0, 1), (2, 3)], True, False),
    ([(0, 1), (2, 3)], False, True),                 # VFR source
    ([(2, 3), (0, 1)], True, True),                  # out of source order
])
def test_select_path_needs_cfr_order_and_no_effects(clips, cfr, seg):
    assert C.needs_segment_inputs(C.clip_plan(clips, None, 30.0), cfr) is seg
    plan = C.clip_plan(clips, [{"speed": 1.5}, {}], 30.0)
    assert C.needs_segment_inputs(plan, True) is True
    plan = C.clip_plan(clips, [{}, {"fadeIn": 0.3}], 30.0)
    assert C.needs_segment_inputs(plan, True) is True


SRC = {"W": 1080, "H": 1920, "rate": "30", "fps": 30.0, "cfr": True,
       "audio": True, "start": 0.0}


def test_graph_select_path():
    clips = C.clip_plan([(0.0, 1.0), (1.0, 2.0), (3.0, 4.0)], None, 30.0)
    inputs, graph, audio = C.build_graph(clips, SRC, layer={"top": 1200, "height": 300})
    assert audio and inputs == [[]]
    # the clips' terms summed as a balanced tree (ffmpeg 9's parser
    # refuses a flat sum of ~300: test_ffmpeg_compat.py)
    assert ("select='(gte(t\\,-0.016667)*lt(t\\,0.983333)+"
            "(gte(t\\,0.983333)*lt(t\\,1.983333)+gte(t\\,2.983333)*lt(t\\,3.983333)))'"
            ) in graph
    assert "setpts=N*1/30/TB[vcat]" in graph
    assert "[0:v]trim" not in graph and "concat=n=3:v=1" not in graph
    assert "asplit=3[as0][as1][as2]" in graph
    # 15 ms fades only at the cut (2.0 → 3.0), not at the split at 1.0
    assert graph.count("afade=t=in") == 1 and graph.count("afade=t=out") == 1
    assert ("[as2]atrim=start=3:end=4,asetpts=PTS-STARTPTS,apad=whole_dur=1,atrim=duration=1,"
            "afade=t=in:st=0:d=0.015[a2]") in graph
    assert "concat=n=3:v=0:a=1[aout]" in graph
    assert "[vcat][1:v]overlay=0:1200:alpha=premultiplied:eof_action=pass" in graph
    assert "loudnorm" not in graph


def test_graph_segment_path_with_effects_and_loudnorm():
    clips = C.clip_plan([(0.0, 2.0), (3.0, 5.0)],
                        [{"speed": 1.5, "fadeIn": 0.5, "volume": 0.5}, {"speed": 3.0}], 30.0)
    loud = {"I": -20.0, "TP": -2.0, "LRA": 6.0, "thresh": -30.0, "offset": 0.5}
    inputs, graph, _ = C.build_graph(clips, {**SRC, "rate": "30000/1001", "fps": 29.97},
                                     layer=None, loudness=loud)
    # each input seeked SEEK_PREROLL_S before its clip on the 10 ms grid
    # (not at all at 0), the clip cut out in the graph: its frames as on
    # the select path (half a frame early at both ends), its samples exactly
    assert inputs == [["-t", "2"], ["-ss", "2.8", "-t", "2.2"]]
    # 2 s at 1.5x = 39.96 frames at 29.97 → 40, video and audio alike
    assert ("[0:v]trim=start=0:end=1.983317,setpts=PTS-STARTPTS,setpts=PTS/1.500000,"
            "fps=30000/1001,tpad=stop_mode=clone:stop=1,trim=end_frame=40,"
            "fade=t=in:st=0:d=0.5[v0]") in graph
    assert ("[1:v]trim=start=0.183317:end=2.183317,setpts=PTS-STARTPTS,"
            "setpts=PTS/3.000000,") in graph
    assert "[0:a]atrim=start=0:end=2,asetpts=PTS-STARTPTS," in graph
    assert "[1:a]atrim=start=0.2:end=2.2,asetpts=PTS-STARTPTS," in graph
    assert "apad=whole_dur=1.334667,atrim=duration=1.334667" in graph   # 40 / 29.97
    assert "concat=n=2:v=1:a=0[vcat]" in graph
    assert "atempo=1.500000" in graph and "atempo=2.0,atempo=1.500000" in graph
    assert "volume=0.5000" in graph
    assert ("loudnorm=I=-14:TP=-1:LRA=11:linear=true:measured_I=-20.00:"
            "measured_TP=-2.00:measured_LRA=6.00:measured_thresh=-30.00:offset=0.50") in graph
    assert "[vcat]format=yuv420p[vout]" in graph


@pytest.mark.parametrize("rate", ["25", "30000/1001", "60000/1001", "24000/1001"])
def test_per_clip_seeks_come_early_on_the_10_ms_grid(rate):
    """ffmpeg 9 drops the first audio frame after a seek: every per-clip
    input starts SEEK_PREROLL_S (+ < 10 ms) before its clip, on the 10 ms
    grid (a whole sample at 44.1 and 48 kHz), or at 0 without a seek."""
    fps = float(Fraction(rate))
    for k in range(0, 2000, 7):
        start = k / fps
        seek = C._seek_point(start)
        if seek == 0:
            assert start < C.SEEK_PREROLL_S + 0.01
            continue
        assert round(seek * 100, 6) == round(seek * 100)
        assert C.SEEK_PREROLL_S <= start - seek + 1e-9 < C.SEEK_PREROLL_S + 0.01


def test_graph_without_audio():
    clips = C.clip_plan([(0.0, 1.0)], None, 30.0)
    _inputs, graph, audio = C.build_graph(clips, {**SRC, "audio": False}, layer=None)
    assert not audio and "aout" not in graph and "[0:a]" not in graph


def test_drawing_ends_when_its_time_is_up(monkeypatch):
    """The plan's time and the render's: a code of its own, for the same
    captions would take as long again."""
    slow = [sys.executable, "-c", "import time; time.sleep(30)"]
    monkeypatch.setattr(C, "_node_cmd", lambda mode: slow)
    with pytest.raises(C.CaptionTimeoutError) as e:
        C.layer_plan({"words": []}, timeout=0.5)
    assert errors.render_error_code(e.value) == "render_timeout"
    proc = subprocess.Popen(slow)
    with pytest.raises(C.CaptionTimeoutError):
        C._watch([proc], None, 0.2)
    assert proc.wait(timeout=10) != 0


def test_output_words_map_through_the_snapped_clips():
    spec = {"words": C.source_words(UNITS, DOC_WORDS),
            "style": {"presetId": "power", "overrides": {"offsetMs": 100}}}
    clips = C.clip_plan([(0.0, 1.5), (2.0, 3.0)], None, 30.0)
    out = C.output_words(spec, clips)
    assert out["breaks"] == [1.5]
    first = out["words"][0]
    assert (first["id"], first["start"]) == ("w0001", 0.1)   # +100 ms sync offset
    really = next(w for w in out["words"] if w["text"] == "Really")
    assert really["start"] == pytest.approx(1.5 + 0.1)


# ── how the spec travels ─────────────────────────────────────────────


class _FakeModal:
    """modal.Function.from_name(...).spawn(**kw) → records kw, returns a
    render_r2-shaped result."""

    def __init__(self):
        self.spawns: list[dict] = []
        fake = self

        class _Call:
            def __init__(self, kw):
                self.kw = kw

            def get(self, timeout=None):
                p = self.kw["out_prefix"]
                return {"outputs": {"primary": {"key": p + "primary.mp4", "size": 7}},
                        "thumb": None, "hooks": [],
                        # like render_to_dir: v2 times its plan + encode
                        "timings": ({"captions_plan": 0.3, "encode": 12.0} if self.kw.get("captions")
                                    else {"burn": 40.0, "concat": 9.0})}

            def cancel(self):
                pass

            def get_call_graph(self):
                return []

        class _Fn:
            def spawn(self, **kw):
                fake.spawns.append(kw)
                return _Call(kw)

            def get_current_stats(self):
                return types.SimpleNamespace(num_total_runners=1, backlog=0)

        self.module = types.SimpleNamespace(Function=types.SimpleNamespace(
            from_name=staticmethod(lambda app, name: _Fn())))


@pytest.fixture
def modal_r2(r2, monkeypatch):
    import backend.llm as llm_mod
    monkeypatch.setattr(llm_mod, "detect_hook_moments", lambda items, language=None: [])
    monkeypatch.setattr(llm_mod, "generate_social_caption",
                        lambda text, language=None: {"caption": "", "hashtags": []})
    monkeypatch.setenv("MODAL_TOKEN_ID", "tok")
    monkeypatch.setenv("CLEO_MODAL_RENDER_FN", "render_r2")
    monkeypatch.setenv("CLEO_MODAL_RETRY_DELAYS", "0")
    monkeypatch.setenv("CLEO_MODAL_POLL_S", "0.05")
    fake = _FakeModal()
    monkeypatch.setitem(sys.modules, "modal", fake.module)
    return fake


def _done(job_id: str, timeout=30.0) -> bool:
    """The render settled — a final status AND its thread let go of the
    job (like test_wp3_render._settled) — and it succeeded. The thread
    writes `done` first and leaves _active_jobs only after recording its
    event and queueing media GC: returning at the first `done` raced with
    that on a slow runner."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = store.get(job_id)
        final = j.status in ("done", "error") or (
            j.status == "awaiting_review" and j.error_code)
        if final and job_id not in M._active_jobs:
            return j.status == "done"
        time.sleep(0.02)
    return False


@pytest.mark.parametrize("engine", ["v1", "v2"])
def test_render_r2_gets_captions_only_for_v2(client, modal_r2, monkeypatch, engine):
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", engine)
    job = _job(media_store="r2")
    r = client.post(f"/jobs/{job.id}/render", json={"subtitles": UNITS})
    assert r.status_code == 200
    assert _done(job.id)
    [kw] = modal_r2.spawns
    assert kw["subtitles"] == UNITS and kw["caption_preset"] == "clipper"
    if engine == "v1":
        # a render_r2 deployed before UT4 never sees the new argument
        assert "captions" not in kw
    else:
        cap = kw["captions"]
        assert cap["engine"] == "v2" and cap["style"]["presetId"] == "clipper"
        assert [w["text"] for w in cap["words"]][:2] == ["Nobody", "waits"]
    got = store.get(job.id)
    assert got.caption_engine == engine
    assert got.output_keys["primary"].endswith("r1/primary.mp4")


@pytest.mark.parametrize("mode, field, engine, reason", [
    ("optin", "v2", "v2", "reason=optin:clipper"),
    ("optin", None, "v1", "reason=no_optin"),
    (None, None, "v2", "reason=v2:clipper"),       # unset: the default v2
])
def test_the_engine_is_observable(client, modal_r2, capsys, monkeypatch, mode, field, engine, reason):
    """The live check couldn't tell which captions an export got: the job
    says (GET /jobs/{id} caption_engine), the render logs engine and
    reason, and the render_r2 line says what Modal drew."""
    if mode:
        monkeypatch.setenv("CLEO_CAPTION_ENGINE", mode)
    job = _job(media_store="r2")
    assert client.get(f"/jobs/{job.id}").json()["caption_engine"] is None
    body = {"subtitles": UNITS, **({"caption_engine": field} if field else {})}
    client.post(f"/jobs/{job.id}/render", json=body)
    assert _done(job.id)
    assert client.get(f"/jobs/{job.id}").json()["caption_engine"] == engine
    out = capsys.readouterr().out
    assert f"[captions] job {job.id} r1: engine={engine} {reason} mode={mode or 'v2'}" in out
    assert f"captions={engine} (asked {engine})" in out
    assert "Nobody" not in out   # no caption text in the log


def test_decide_reasons(monkeypatch):
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "v2")
    monkeypatch.setenv("CLEO_CAPTION_PRESETS_LIVE", "clipper,power")
    assert C.decide(_job()) == ("v2", "v2:clipper")
    assert C.decide(_job(doc=None)) == ("v1", "no_doc")
    assert C.decide(_job(render_gen=2)) == ("v1", "exported_before")
    assert C.decide(_job(settings={"caption_preset": "clean"})) == ("v1", "preset_not_live:minimal")
    assert C.decide(_job(language="ru", doc=_doc(lang="ru"))) == (
        "v1", "script_unsupported:clipper/ru")
    assert C.decide(_job(caption_engine="v1")) == ("v1", "pinned")
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "off")
    assert C.decide(_job()) == ("v1", "mode_v1")


@pytest.mark.parametrize("mode, field, want", [
    (None, None, "v2"), (None, "v2", "v2"),          # unset = v2: everyone
    ("optin", None, "v1"), ("optin", "v2", "v2"),    # optin: who asks
    ("optin", "v1", "v1"),
    ("v1", None, "v1"), ("v1", "v2", "v1"),          # v1 / off: nobody
    ("off", "v2", "v1"),
    ("v2", None, "v2"), ("v2", "v2", "v2"),          # everyone (the field is moot)
])
def test_engine_modes_and_the_render_requests_opt_in(client, modal_r2, monkeypatch,
                                                      mode, field, want):
    """CLEO_CAPTION_ENGINE=optin: only a first render whose request says
    {"caption_engine": "v2"} (the owner's browser, ?captions=v2) pins v2;
    v1/off ignore the field, v2 (and unset, the default) doesn't need it."""
    if mode:
        monkeypatch.setenv("CLEO_CAPTION_ENGINE", mode)
    job = _job(media_store="r2")
    body = {"subtitles": UNITS, **({"caption_engine": field} if field else {})}
    assert client.post(f"/jobs/{job.id}/render", json=body).status_code == 200
    assert _done(job.id)
    [kw] = modal_r2.spawns
    assert ("captions" in kw) is (want == "v2")
    got = store.get(job.id)
    assert got.caption_engine == want
    assert (got.settings.get(C.OPTIN_KEY) == "v2") is (mode == "optin" and field == "v2")


def test_optin_still_needs_an_eligible_job_and_keeps_the_pin(client, modal_r2, monkeypatch):
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "optin")
    # not eligible (no edit document): v1 despite the opt-in
    old = _job(media_store="r2", doc=None)
    client.post(f"/jobs/{old.id}/render", json={"subtitles": UNITS, "caption_engine": "v2"})
    assert _done(old.id) and store.get(old.id).caption_engine == "v1"
    # pinned v1: a later opt-in changes nothing
    store.update(old.id, status="awaiting_review", doc=_doc())
    client.post(f"/jobs/{old.id}/render", json={"subtitles": UNITS, "caption_engine": "v2"})
    assert _done(old.id) and store.get(old.id).caption_engine == "v1"
    assert all("captions" not in kw for kw in modal_r2.spawns)


def test_local_render_draws_v2_with_render_to_dir(tmp_path, monkeypatch):
    calls = {}
    monkeypatch.setattr(pipeline, "_modal_configured", lambda: False)
    monkeypatch.setattr(pipeline, "detect_hooks", lambda *a, **k: [])
    monkeypatch.setattr(media, "get_file", lambda key, path, store=None: (
        open(path, "wb").write(b"mezz")))
    monkeypatch.setattr(media, "put_file", lambda path, key, **kw: 1)
    monkeypatch.setattr(C, "layer_available", lambda: True)

    def render_to_dir(mezz, out, segs, fx, subs, *a, captions=None, fetch=None, **kw):
        calls["captions"], calls["segments"], calls["fetch"] = captions, segs, fetch
        p = tmp_path / "primary.mp4"
        p.write_bytes(b"x")
        return {"primary": str(p), "thumb": None, "formats": {}, "hooks": []}
    monkeypatch.setattr(pipeline, "render_to_dir", render_to_dir)
    monkeypatch.setattr(pipeline, "render_only", lambda **kw: pytest.fail("v1 path"))
    spec = {"engine": "v2", "style": {"presetId": "power", "overrides": {}}, "words": []}
    res = pipeline.render_to_keys(
        job_id="0123456789ab", gen=1, mezz_key="jobs/0123456789ab/mezz.mp4",
        out_prefix="jobs/0123456789ab/r1/", segments=[(0.0, 1.0), (2.0, 3.0)],
        subtitles=[], settings={}, language="en", cut_ranges=None,
        disabled_cuts=None, duration=3.0, workspace=str(tmp_path / "ws"),
        captions=spec)
    assert calls["captions"] is spec and calls["segments"] == [(0.0, 1.0), (2.0, 3.0)]
    assert callable(calls["fetch"])
    assert res["outputs"]["primary"]["key"] == "jobs/0123456789ab/r1/primary.mp4"


@pytest.mark.parametrize("why", ["no layer", "volume path"])
def test_v2_falls_back_to_v1_where_there_is_no_layer(tmp_path, monkeypatch, why):
    monkeypatch.setattr(pipeline, "_modal_configured", lambda: why == "volume path")
    monkeypatch.setattr(pipeline, "detect_hooks", lambda *a, **k: [])
    monkeypatch.setattr(media, "get_file", lambda key, path, store=None: (
        open(path, "wb").write(b"mezz")))
    monkeypatch.setattr(media, "put_file", lambda path, key, **kw: 1)
    monkeypatch.setattr(C, "layer_available", lambda: why != "no layer")
    monkeypatch.setattr(pipeline, "render_to_dir", lambda *a, **k: pytest.fail("v2"))
    seen = {}

    def render_only(**kw):
        seen.update(kw)
        p = tmp_path / "out.mp4"
        p.write_bytes(b"x")
        return {"outputs": {"primary": str(p)}, "hook_clips": []}
    monkeypatch.setattr(pipeline, "render_only", render_only)
    pipeline.render_to_keys(
        job_id="0123456789ab", gen=1, mezz_key="jobs/0123456789ab/mezz.mp4",
        out_prefix="jobs/0123456789ab/r1/", segments=[(0.0, 1.0)],
        subtitles=[], settings={}, language="en", cut_ranges=None,
        disabled_cuts=None, duration=1.0, workspace=str(tmp_path / "ws"),
        captions={"engine": "v2", "style": {"presetId": "power"}, "words": []})
    assert seen["use_modal"] is (why == "volume path")


def test_render_r2_signature_takes_captions_last():
    import ast
    from conftest import REPO
    tree = ast.parse((REPO / "backend" / "modal_render.py").read_text())
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)
              and n.name == "render_r2")
    names = [a.arg for a in fn.args.args]
    # captions, then the export quality's out_short: optional kwargs
    # after the old ones (an API deployed before Modal leaves them out)
    assert names[-2:] == ["captions", "out_short"]
    assert [ast.unparse(d) for d in fn.args.defaults[-2:]] == ["None", "None"]
    src = (REPO / "backend" / "modal_render.py").read_text()
    # the Modal image builds the layer and points captions_v2 at it
    for needle in ("NODE_SHA256", "npm ci", "node build.mjs", "CLEO_CAPTION_LAYER_DIR",
                   '"web/public/fonts/captions"', '"web/src/lib/captions"'):
        assert needle in src, needle
    assert storage is not None


def test_the_doc_version_reaches_the_layer(monkeypatch):
    """Wave 3b: the render draws a doc's style under its own version's
    rules — the spec carries the doc's `v`, the layer input passes it on,
    and a spec of an API before wave 3b (none) means version 2."""
    v3 = _job(doc={**_doc(), "v": 3})
    assert C.build_spec(v3, UNITS, C.style_for(v3))["docVersion"] == 3
    old = _job()                                                     # every doc before: v 2
    spec = C.build_spec(old, UNITS, C.style_for(old))
    assert spec["docVersion"] == 2
    mapped = C.output_words(spec, [{"start": 0.0, "end": 3.0, "speed": 1.0}])
    src = {"W": 540, "H": 960, "fps": 30.0}
    assert C._layer_input({**spec, "docVersion": 3}, mapped, src, 90, [])["docVersion"] == 3
    legacy = {k: v for k, v in spec.items() if k != "docVersion"}
    assert C._layer_input(legacy, mapped, src, 90, [])["docVersion"] == 2


@pytest.mark.parametrize("v, engine", [(2, "v1"), (3, "v2")])
def test_one_word_in_russian_is_v2_only_in_version_3_docs(monkeypatch, v, engine):
    """One Word (Anton, no Cyrillic) draws Russian in Oswald in docs of
    version 3; a version-2 doc keeps today's answer (v1, script_unsupported)."""
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "v2")
    job = _job(language="ru", settings={"caption_style": "punch"},
               doc={**_doc({"presetId": "punch", "overrides": {}}, lang="ru"), "v": v})
    assert C.decide(job)[0] == engine
    assert C.editor_engine(job) == engine


# Wave 3b greyed these pairs (the style's face lacks letters of the
# language) for docs of every version. An existing, not yet exported
# version-2 project in one of them moves to v1 captions in the editor and
# the export (before: v2, whose export stopped on the uncovered letters).
NEWLY_GAPPED = [("karaoke", "vi"), ("reveal", "vi"), ("neon", "vi"), ("gradient", "vi"),
                ("extrude", "vi"), ("marker", "vi"), ("metal", "vi"), ("mega", "vi"),
                ("mega", "ro")]


@pytest.mark.parametrize("pid, lang", NEWLY_GAPPED)
def test_an_old_doc_in_a_newly_gapped_pair_previews_and_exports_v1(monkeypatch, pid, lang):
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "v2")
    monkeypatch.delenv("CLEO_CAPTION_PRESETS_LIVE", raising=False)
    job = _job(language=lang, settings={"caption_style": pid},
               doc=_doc({"presetId": pid, "overrides": {}}, lang=lang))
    assert job.doc["v"] == 2
    assert C.decide(job) == ("v1", f"script_unsupported:{pid}/{lang}")
    assert C.editor_engine(job) == "v1"
    # the same style in a language its face draws stays v2
    ok = _job(language="de", settings={"caption_style": pid},
              doc=_doc({"presetId": pid, "overrides": {}}, lang="de"))
    assert C.decide(ok) == ("v2", f"v2:{pid}") and C.editor_engine(ok) == "v2"


# ── every language we offer can be exported ──────────────────────────


@pytest.mark.parametrize("pinned", [None, "v2"])
def test_a_script_no_font_has_is_exported_without_captions(monkeypatch, pinned):
    """Thai, Georgian …: before, such a project got a style like any other,
    and every export stopped at its first word (which had pinned it to v2).
    Whatever style is stored, the export has no captions, and the editor
    shows none either; never v1, which burns boxes."""
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "v2")
    for lang in ("th", "ka", "ta", "my"):
        job = _job(language=lang, caption_engine=pinned,
                   settings={"caption_style": "clipper", "caption_preset": "clean"},
                   doc=_doc({"presetId": "clipper", "overrides": {"y": 0.6}}, lang=lang))
        assert C.style_for(job) == {"presetId": "none", "overrides": {}}
        assert C.decide(job)[0] == "v2" and C.editor_engine(job) == "v2"
        spec = C.prepare_render(store, job.id, job, UNITS)
        assert spec["style"]["presetId"] == "none"


@pytest.mark.parametrize("pinned", [None, "v2"])
def test_a_wide_alphabet_is_drawn_by_v2_in_any_style(monkeypatch, pinned):
    """Greek, Azeri …: the last resort's face draws every style, also one
    that isn't offered for them and was picked before they had a face."""
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "v2")
    for lang in ("el", "az", "kk"):
        for pid in ("clipper", "power"):
            job = _job(language=lang, caption_engine=pinned, settings={"caption_style": pid},
                       doc=_doc({"presetId": pid, "overrides": {}}, lang=lang))
            assert C.decide(job)[0] == "v2" and C.editor_engine(job) == "v2"
            assert C.style_for(job)["presetId"] == pid
