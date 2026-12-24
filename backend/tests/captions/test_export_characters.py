"""An export of captions with a character the style's font hasn't got, as a
person meets it: POST /render, rendered for real (the caption layer and
ffmpeg), and what the project then says.

"CO₂" stopped every export of such a video, in every style, for good. Now
the last resort draws it; what even that lacks (a Hebrew word) ends the
export with a code of its own that names the characters, in no log line, and
the export goes through once the word is hidden.

Skipped without node and the built layer, as test_captions_v2_render.py.
"""
from __future__ import annotations

import json
import time

import pytest

import backend.main as M
import caption_media as cm
from backend import doc as edit_doc
from backend import media, pipeline
from backend.jobs import store
from test_captions_v2_render import layer  # noqa: F401  (fixture)


@pytest.fixture(scope="module")
def mezz(tmp_path_factory):
    return cm.make_source(tmp_path_factory.mktemp("m") / "mezz.mp4", w=360, h=640,
                          fps=25, seconds=3.0)


@pytest.fixture
def project(client, mezz, monkeypatch):
    """project(lang, text): a video in review, spoken `text`."""
    monkeypatch.setattr(M, "_social_caption", lambda *a, **k: (dict(M._NO_SOCIAL), {}))
    monkeypatch.setattr(pipeline, "detect_hooks", lambda *a, **k: [])

    def make(lang: str, text: str, preset: str = "power"):
        job = store.create(None, {"caption_style": {"presetId": preset, "overrides": {}},
                                  "style": "balanced", "output_formats": []})
        key = media.job_prefix(job.id) + "mezz.mp4"
        media.put_file(str(mezz), key, content_type="video/mp4")
        words = [{"text": t, "start": .1 + i * .4, "end": .45 + i * .4}
                 for i, t in enumerate(text.split())]
        doc = edit_doc.build_doc(edit_doc.words_from_transcript(words), lang,
                                 job.settings)
        store.update(job.id, status="awaiting_review", segments=[(0.0, 2.8)],
                     duration=3.0, language=lang, doc=doc, mezz_key=key,
                     mezz_fps=25.0, mezz_cfr=True, media_store=media.backend())
        return job.id
    return make


def export(client, job_id: str, texts: list[str]) -> dict:
    """The export the editor asks for (its shown words); the job after it."""
    units = [{"start": .1 + i * .4, "end": .45 + i * .4, "original_start": .1 + i * .4,
              "original_end": .45 + i * .4, "text": t}
             for i, t in enumerate(texts) if t]
    r = client.post(f"/jobs/{job_id}/render",
                    content=json.dumps({"subtitles": units, "client": "v2"}),
                    headers={"Content-Type": "application/json"})
    assert r.status_code == 200, r.text
    until = time.time() + 60
    while time.time() < until:
        out = client.get(f"/jobs/{job_id}").json()
        if out["status"] != "processing":
            return out
        time.sleep(.1)
    raise AssertionError("the export didn't end")


@pytest.mark.parametrize("lang, text", [
    ("de", "Weniger CO₂ ab ≥18"), ("en", "The number π is"), ("de", "Καλημέρα an alle"),
    ("el", "Καλημέρα κόσμε"), ("az", "Salam gələcək"), ("sd", "سلام دوستو"),
])
def test_an_export_with_a_sign_the_style_lacks_goes_through(client, project, lang, text):
    """(Sindhi, like every right-to-left language, without captions.)"""
    out = export(client, project(lang, text), text.split())
    assert (out["status"], out["error_code"]) == ("done", None)
    assert out["has_output"]


@pytest.mark.parametrize("word", ["it\x92s", "\x93ja\x94", "das\x85", "\x96", "\x85",
                                  "a\x07b", "a\x7f\x80b"], ids=ascii)
def test_a_character_nobody_sees_stops_no_export(client, project, word):
    """Pasted from an old Windows subtitle file: U+0092 where the apostrophe
    was. The message named it, and nobody could see what."""
    text = ["Heute", word, "gut"]
    out = export(client, project("de", "Heute ist gut"), text)
    assert (out["status"], out["error_code"], out["error"]) == ("done", None, None)
    assert out["has_output"]


@pytest.mark.parametrize("lang, text", [
    ("th", "สวัสดี ทุกคน"), ("ka", "გამარჯობა ყველას"), ("ta", "வணக்கம் நண்பர்களே"),
])
def test_a_script_no_font_has_is_exported_without_captions(client, project, lang, text):
    """Also a project from before those languages had their scripts, which
    still has the style of any other."""
    job_id = project(lang, text)
    doc = store.get(job_id).doc
    assert doc["style"]["presetId"] == "none"
    store.update(job_id, doc={**doc, "style": {"presetId": "power", "overrides": {}}})
    shown = client.get(f"/jobs/{job_id}/doc").json()
    assert (shown["doc"]["style"]["presetId"], shown["caption_engine"]) == ("none", "v2")
    assert shown["recommended"] == []
    out = export(client, job_id, text.split())
    assert (out["status"], out["error_code"]) == ("done", None)


def test_what_no_font_has_is_named_and_hiding_the_word_is_the_way_out(client, project, capfd):
    text = "Das heißt שלום auf Deutsch"
    job_id = project("de", text)
    out = export(client, job_id, text.split())
    assert (out["status"], out["error_code"]) == ("awaiting_review", "caption_characters")
    assert out["error_params"] == {"chars": "שלום"}
    assert out["error"].startswith("Our captions can't draw שלום. Please change")
    log = "".join(capfd.readouterr())
    assert "caption_characters" in log and not set("שלום") & set(log)
    # Hidden in the editor: the words around it are exported.
    out = export(client, job_id, [t if t != "שלום" else "" for t in text.split()])
    assert (out["status"], out["error_code"]) == ("done", None)
