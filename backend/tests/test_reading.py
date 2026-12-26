"""What reading a project takes (backend/main.py "Answers that hold a
project"): an hour's talk has 12 000 words, and one process answers
everybody. A route reads what it answers with and no more, and writes its
answer once, in its own thread. The answers stay byte for byte what they
are when the whole project is read."""
from __future__ import annotations

import asyncio
import json
import random
from dataclasses import asdict

import pytest

import backend.main as M
from backend import doc as D
from backend import jobs, pg
from backend.jobs import TRANSCRIPT, store, transcript_but
from storage_project import analysed, export, reopen


@pytest.fixture(autouse=True)
def no_previews(monkeypatch):
    """No preview is encoded for the saves here."""
    monkeypatch.setattr(M, "_rebuild_preview", lambda *a, **k: None)


def _exported(**fields):
    """A project with everything one can have: words, captions, lines
    edited as sentences, and what an export drew of them."""
    job = export(analysed(files=False).id, files=False)
    store.update(job.id, spec={
        "gen": 1, "status": "done", "state": "x", "units": ["a"],
        "output_keys": {"primary": "x"},
        "export_captions": {"units": [["Hallo", 0.2, 0.6]]}}, **fields)
    return job.id


def _in_review(**fields):
    return reopen(_exported(**fields)).id


def _parts(job) -> set[str]:
    """Which parts of the transcript are there in what was read."""
    there = set()
    for name in TRANSCRIPT:
        field, _, part = name.partition(".")
        value = getattr(job, field)
        if part:
            value = (value or {}).get(part)
        if value:
            there.add(name)
    return there


@pytest.fixture
def reads(monkeypatch):
    """Of every project read from now on: the parts of its transcript that
    came along. (A save reads it whole once more, under its lock.)"""
    seen: list[set[str]] = []
    real = store.get

    def get(job_id, *a, **kw):
        job = real(job_id, *a, **kw)
        if job is not None:
            seen.append(_parts(job))
        return job
    monkeypatch.setattr(store, "get", get)
    return seen


# ── the store ────────────────────────────────────────────────────────


def test_a_project_can_be_read_without_its_words():
    job_id = _exported()
    whole = store.get(job_id)
    assert _parts(whole) == set(TRANSCRIPT)
    for needed in [(), *((name,) for name in TRANSCRIPT),
                   ("subtitles", "edited_phrases")]:
        got = store.get(job_id, transcript_but(*needed))
        assert _parts(got) == set(needed)
        # Everything else is there as ever.
        for name in set(TRANSCRIPT) - set(needed):
            field, _, part = name.partition(".")
            want = getattr(whole, field)
            setattr(got, field, {**getattr(got, field), part: want[part]}
                    if part else want)
        assert got == whole
    assert store.get(job_id) == whole
    assert store.get("000000000000", TRANSCRIPT) is None
    assert store.get("not\x00an id", TRANSCRIPT) is None


@pytest.mark.parametrize("fields", [
    {"doc": None, "export_captions": None, "render_doc": None, "spec": None,
     "edited_phrases": None, "subtitles": []},
    {"doc": {}, "export_captions": {}, "spec": {}, "edited_phrases": []}])
def test_a_project_without_them_reads_the_same(fields):
    job = analysed(files=False, **fields)
    got = store.get(job.id, TRANSCRIPT)
    for name in ("doc", "export_captions", "spec"):
        assert getattr(got, name) == getattr(job, name)
    assert got.edited_phrases is None and got.subtitles == []


def test_a_row_is_written_without_copying_the_project():
    job = store.get(_exported())
    d = jobs.job_to_dict(job)
    assert d["doc"] is job.doc and d["subtitles"] is job.subtitles
    # … and is the same as from a copy.
    copied = asdict(job)
    copied.pop("_extras")
    copied.pop("processing_warnings")
    assert json.dumps(d) == json.dumps(copied)
    assert pg.load_job(pg.dump_job(job)) == job


# ── the routes ───────────────────────────────────────────────────────

# What GETs answer with; nothing: no part of the transcript.
GETS = {"": (), "/doc": ("doc.words",),
        "/subtitles": ("subtitles", "edited_phrases"),
        "/captions.srt": ("export_captions.units",),
        "/captions.vtt": ("export_captions.units",),
        "/poster": (), "/thumbnail": (), "/peaks": (), "/filmstrip?meta=1": (),
        "/watch": (), "/download": (), "/preview-video": (),
        "/proxy-video": (), "/fonts/a.woff2": ()}


@pytest.mark.parametrize("path", GETS)
def test_a_route_reads_only_what_it_answers_with(client, reads, monkeypatch,
                                                 path):
    monkeypatch.setenv("CLEO_PROXY_VIDEO", "direct")
    job_id = _in_review()
    reads.clear()
    r = client.get(f"/jobs/{job_id}{path}", follow_redirects=False)
    assert r.status_code in (200, 307, 404, 409), r.text
    assert reads == [set(GETS[path])]


WORD = {"id": "w0001", "text": "Hallo!", "start": 0.2, "end": 0.6}
CLIP = [{"start": 0, "end": 3}]
SAVES = {
    "doc": ("PATCH", "/doc", {"base_rev": 0, "rev": 1,
                              "words": {"upsert": [WORD], "delete": []}}),
    "title": ("PATCH", "", {"title": "Neu"}),
    "timeline": ("POST", "/edit-segments",
                 {"segments": CLIP, "base_rev": 0, "rev": 5}),
    "timeline, an editor from before": ("POST", "/edit-segments",
                                        {"segments": CLIP}),
    "lines": ("POST", "/phrases",
              {"phrases": [{"start": 0, "end": 1, "text": "Hallo"}],
               "rev": 5}),
    "post text": ("POST", "/social-caption", {"text": "Hi"}),
    "preview": ("POST", "/preview", None),
    "reopen": ("POST", "/reopen", None),
}


@pytest.mark.parametrize("save", SAVES)
def test_a_save_looks_and_answers_without_the_words(client, reads, save):
    job_id = _in_review(edit_rev=0)
    reads.clear()
    method, path, body = SAVES[save]
    r = client.request(method, f"/jobs/{job_id}{path}", json=body)
    assert r.status_code == 200, r.text
    assert reads and all(parts == set() for parts in reads)


def test_the_words_are_counted_only_where_their_number_decides(client, reads):
    """More lines than fit the video, but no more than the document has
    words (doc.max_words): only then somebody has to look."""
    words = [{**WORD, "id": f"w{i}"} for i in range(2300)]
    job_id = _in_review(doc={"v": 3, "language": "de", "words": words,
                             "clips": None, "style": {"presetId": "power"},
                             "format": {"aspect": "9:16"}})
    fits = D.max_words(10.0)
    assert fits < 2300
    for n, looked, status in ((fits, False, 200), (2300, True, 200),
                              (2301, True, 400)):
        reads.clear()
        r = client.post(f"/jobs/{job_id}/phrases",
                        json={"phrases": [{"text": "a"}] * n})
        assert r.status_code == status, r.text
        assert ({"doc.words"} in reads) == looked
    assert r.json() == {"detail": "too_many_words", "code": "too_many_words",
                        "max": 2300, "params": {"max": 2300}}


@pytest.fixture
def written(monkeypatch):
    """Where answers are written as JSON; and nothing goes through FastAPI's
    own way of doing it, value by value on the event loop."""
    import fastapi.routing as routing
    from fastapi.responses import JSONResponse
    on_the_loop: list[bool] = []
    render = JSONResponse.render

    def seen(self, content):
        try:
            asyncio.get_running_loop()
            on_the_loop.append(True)
        except RuntimeError:
            on_the_loop.append(False)
        return render(self, content)
    monkeypatch.setattr(JSONResponse, "render", seen)

    def taken_apart(content, *a, **kw):
        raise AssertionError("value by value, on the event loop")
    monkeypatch.setattr(routing, "jsonable_encoder", taken_apart)
    return on_the_loop


UPLOAD = "uploads/a.mp4"


@pytest.fixture
def uploaded(monkeypatch):
    """The projects of this test were made of the upload UPLOAD."""
    real = store.create
    monkeypatch.setattr(store, "create", lambda *a, **kw: real(
        *a, **{**kw, "idempotency_key": UPLOAD}))


def test_an_upload_sent_again_gets_its_project_without_the_words(
        client, uploaded, reads, written):
    """The browser asks again when an answer got lost; by then the project
    may be a long one."""
    job_id = _in_review()
    reads.clear()
    r = client.post("/jobs", data={"storage_key": UPLOAD})
    assert r.status_code == 200, r.text
    assert (reads, written) == ([set()], [False])
    assert r.content == json.dumps(
        {"job_id": job_id, **store.get(job_id).to_dict()},
        ensure_ascii=False, separators=(",", ":")).encode()
    assert store.find_by_key("uploads/b.mp4") is None


@pytest.mark.parametrize("what", [
    "", "/doc", "/subtitles", "list", "title", "timeline",
    "timeline, an editor from before", "commands", "preview", "reopen"])
def test_an_answer_with_a_project_is_written_in_its_own_thread(
        client, written, what):
    job_id = _in_review()
    if what == "list":
        M.app.dependency_overrides[M.require_user] = lambda: M.auth.SERVICE_USER
        try:
            r = client.get("/jobs")
        finally:
            M.app.dependency_overrides.clear()
    elif what == "commands":
        r = client.post(f"/jobs/{job_id}/recompute-scenes", json={"events": [
            {"type": "restart", "start": 6.0, "end": 6.4}]})
    elif what in SAVES:
        method, path, body = SAVES[what]
        r = client.request(method, f"/jobs/{job_id}{path}", json=body)
    else:
        r = client.get(f"/jobs/{job_id}{what}")
    assert r.status_code == 200, r.text
    assert written == [False]


# ── the answers stay what they are ───────────────────────────────────


def _made_up(rnd: random.Random) -> dict:
    """The fields of a project that differ from one to the next, each now
    and then empty or missing, with texts of every kind."""
    def time() -> float:
        return rnd.choice([0, 5e-7, round(rnd.uniform(0, 10), 3),
                           rnd.uniform(0, 10)])
    text = ["Hallo", "Welt.", "äh", "…", "我们", "สวัสดี", "مرحبا", "🎬",
            'a "b" \\ c', "\u2028", "<i>&amp;"]
    words = [{"id": f"w{i}", "text": rnd.choice(text), "start": time(),
              "end": time(), **({"cut": "filler"} if i % 3 else {
                  "filler": True, "hidden": True})}
             for i in range(rnd.choice([0, 1, 30]))]
    units = [{"start": time(), "end": time(), "text": rnd.choice(text)}
             for _ in range(rnd.choice([0, 1, 30]))]
    segments = [(a, a + rnd.uniform(0.1, 4)) for a in
                (time() for _ in range(rnd.choice([0, 1, 2, 9])))]
    style = rnd.choice(["none", "mega", "clean", None, {
        "presetId": "power", "overrides": {
            "y": 0.3, "captions": {"w1": {"y": 0.1}}}}])
    fields = {
        "status": rnd.choice(["awaiting_review", "awaiting_review", "done",
                              "processing", "error"]),
        "error": rnd.choice([None, "ffmpeg /tmp/x failed"]),
        "error_code": rnd.choice([None, "render_failed"]),
        "subtitles": units, "segments": segments,
        "preview_segments": rnd.choice([[], segments]),
        "edited_phrases": rnd.choice([None, [], units]),
        "edited_phrases_rev": rnd.choice([0, 1766600000001.0]),
        "doc": rnd.choice([None, {
            "v": rnd.choice([2, 3]), "words": words, "clips": None,
            "language": rnd.choice(["de", "ja", "th", "ar", ""]),
            "style": style, "format": rnd.choice([None, {"aspect": "16:9"}])},
        ]) if rnd.random() < 0.3 else {
            "v": 3, "language": "de", "words": words, "clips": None,
            "style": style, "format": {"aspect": "original"}},
        "doc_rev": rnd.choice([0, 5.0]), "language": rnd.choice(["de", None]),
        "settings": {"style": rnd.choice(["none", "tight"]),
                     "caption_preset": rnd.choice(["clean", None]),
                     "segment_effects": [{"speed": 1.5} for _ in segments]},
        "output_keys": rnd.choice([{}, {"primary": "a", "1:1": "b"}]),
        "export_captions": rnd.choice([None, {
            "v": 1, "units": [[u["text"], u["start"], u["end"]]
                              for u in units],
            "clips": [[a, b, 1.0] for a, b in segments], "offset_ms": 0}]),
        "render_doc": rnd.choice([None, {"words": words}]),
        "spec": rnd.choice([None, {
            "status": rnd.choice(["done", "promoted"]), "gen": 1,
            "output_keys": {"primary": "a"}, "state": "x"}]),
        "title": rnd.choice([None, rnd.choice(text)]),
        "caption_engine": rnd.choice([None, "v1", "v2"]),
        "video_size": rnd.choice([None, [1080, 1920]]),
    }
    for name in rnd.sample(sorted(fields), 2):
        if name != "status":
            fields.pop(name)
    return fields


def test_the_answers_are_those_of_the_whole_project(client, monkeypatch):
    monkeypatch.setenv("CLEO_PROXY_VIDEO", "direct")
    rnd = random.Random(20261225)
    made = [_exported(), _in_review()] + [
        analysed(files=False, **_made_up(rnd)).id for _ in range(60)]

    def answers() -> dict[str, tuple]:
        out = {}
        for job_id in made:
            for path in GETS:
                r = client.get(f"/jobs/{job_id}{path}", follow_redirects=False)
                out[job_id + path] = (r.status_code, r.content)
        return out
    # (Twice: what the first look at a project brings up to date.)
    answers()
    now = answers()
    real = store.get
    monkeypatch.setattr(store, "get", lambda job_id, without=(): real(job_id))
    assert now == answers()
    # Plain JSON, as an answer always was.
    seen = 0
    for status, body in now.values():
        if status == 200 and body[:1] == b"{":
            assert body == json.dumps(json.loads(body), ensure_ascii=False,
                                      separators=(",", ":")).encode()
            seen += 1
    assert seen > 100


# ── what hasn't changed isn't read again ─────────────────────────────


@pytest.mark.parametrize("path", ["/doc", "/subtitles"])
def test_who_has_the_answer_already_gets_an_empty_304(client, reads, path):
    job_id = _in_review(edit_rev=0)
    url = f"/jobs/{job_id}{path}"
    first = client.get(url)
    # (The browser keeps it, and asks each time whether it still holds.)
    assert first.headers["cache-control"] == "private, no-cache"
    has = {"If-None-Match": first.headers["etag"]}
    reads.clear()
    r = client.get(url, headers=has)
    assert (r.status_code, r.content) == (304, b"")
    assert r.headers["etag"] == first.headers["etag"]
    assert reads == [set()]
    # Whatever is written, by whomever: the answer as it is now.
    def by_the_server():
        store.modify(job_id, lambda cur: {"updated_at": cur.updated_at,
                                          "media_bytes": {"x": 1}})
    for save in ("doc", "title", "timeline", "lines", "post text",
                 by_the_server):
        if callable(save):
            save()
        else:
            method, more, body = SAVES[save]
            assert client.request(method, f"/jobs/{job_id}{more}",
                                  json=body).status_code == 200
        r = client.get(url, headers=has)
        assert r.status_code == 200, save
        assert r.headers["etag"] != has["If-None-Match"]
        has = {"If-None-Match": r.headers["etag"]}
        assert client.get(url, headers=has).status_code == 304
    assert r.content == client.get(url).content != first.content
    # No longer in review: said as ever.
    store.update(job_id, status="done")
    assert client.get(url, headers=has).status_code == (
        200 if path == "/doc" else 409)


def test_another_start_of_the_server_answers_anew(client, monkeypatch):
    url = f"/jobs/{_in_review()}/doc"
    has = {"If-None-Match": client.get(url).headers["etag"]}
    assert client.get(url, headers=has).status_code == 304
    monkeypatch.setattr(M, "_ETAG_START", "another1")
    assert client.get(url, headers=has).status_code == 200


def test_nobody_else_is_told_that_nothing_has_changed(client, auth_on,
                                                      bearer):
    url = f"/jobs/{_in_review(owner_id='user_a')}/doc"
    has = {"If-None-Match": client.get(url, headers=bearer("user_a")
                                       ).headers["etag"]}
    assert client.get(url, headers={**bearer("user_a"), **has}
                      ).status_code == 304
    assert client.get(url, headers={**bearer("user_b"), **has}
                      ).status_code == 404
    assert client.get(url, headers=has).status_code == 401
