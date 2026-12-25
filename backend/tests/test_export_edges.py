"""What an account's export may cost us (backend/exports.py, main.py
_ExportRules and _check_export, backend/worker.py): a failed export
doesn't count towards the limit (test_export_limit.py), so nobody may
fail one on purpose — and one that ended must not come back as another:

- a timeline slowed down until its export plays for hours;
- an export made to fail by its own request, some only once the video and
  the LLM calls were paid for; one render per result that can't be saved;
- what a failed export used is booked; how much text the hook search
  reads;
- an export started while the last one's thread clears up;
- a process that boots while another still renders, and that one's late
  save; a finalizer that settles an old export while the next one runs.

As test_export_limit.py: through the HTTP API with test auth, a faked
pipeline.render_to_keys around the real render paths (the WP1 thread, or
the queue's worker with CLEO_TEST_QUEUE=1), on the suite's database.
Placeholder addresses only."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import types
from concurrent.futures import Future

import pytest

import backend.main as M
from backend import accounts, costs, exports, jobs, llm, pipeline, taskq
from backend import worker as task_worker
from backend.jobs import store
from conftest import OWNER_EMAIL, TEST_QUEUE
from test_export_limit import (  # noqa: F401  (fixtures)
    _accounts_on, _closed, _drive, _look, _post, _shadow_events, _video,
    leader, left, queue_on, who)
from test_ux11_exports import (  # noqa: F401  (fixtures)
    UNITS, _env, _export, _reopen, _review_job, _settled, _wait_for, render)


def _raw(client, job_id: str, h: dict, /, **body):
    """POST /render as a client may write it by hand (NaN, half an
    emoji: what json= doesn't send)."""
    return client.post(
        f"/jobs/{job_id}/render", content=json.dumps({"client": "v2", **body}),
        headers={**h, "Content-Type": "application/json"})


def _untouched(render, job) -> None:
    """Nothing of an export started: `job` is what it was (as the test
    read it before)."""
    assert store.get(job.id) == job and job.status == "awaiting_review"
    assert store.tasks.for_job(job.id) == [] and render.calls == []


@pytest.fixture
def texts(monkeypatch) -> list[str]:
    """The transcripts a post text was written for: each one is paid."""
    paid: list[str] = []
    monkeypatch.setattr(
        llm, "generate_social_caption", lambda text, language=None: (
            paid.append(text), {"caption": "x", "hashtags": []})[1])
    return paid


# ── how long a finished video may be ─────────────────────────────────

# 3 s of upload: its timeline may be 2 x 3 + 60 = 66 s long. Slowed to a
# quarter it plays 264 s.
TOO_LONG = {"detail": "timeline_too_long", "max_seconds": 66,
            "code": "timeline_too_long", "params": {"max_seconds": 66}}


def _timeline(client, h, job_id: str, *clips: dict) -> None:
    rev = float(store.get(job_id).edit_rev or 0)
    r = client.post(f"/jobs/{job_id}/edit-segments", headers=h, json={
        "segments": list(clips), "base_rev": rev, "rev": rev + 1})
    assert r.status_code == 200, r.text


def _short(client, h, speed: float, clips: int = 22, done: int = 0, **fields):
    """A 3 s upload, all of it `clips` times over at `speed`."""
    job = _video(done, **{"duration": 3.0, "segments": [(0.0, 3.0)],
                          **fields})
    _timeline(client, h, job.id, *[{"start": 0, "end": 3, "speed": speed}]
              * clips)
    M._settle_preview_builds(15)        # (there is no video to build it from)
    return store.get(job.id)


@pytest.mark.parametrize("limit", ["3", "0"], ids=["limited", "unlimited"])
def test_a_slowed_down_timeline_makes_no_hours_of_video(
        client, render, gate, left, monkeypatch, limit):
    """What an export plays is held to the timeline's limit, not only the
    source seconds a save counts: 3 s of upload are no 4 minutes and 24
    seconds of video — however many exports a video gets."""
    monkeypatch.setenv("CLEO_EXPORTS_PER_VIDEO", limit)
    gate("on")
    h = left(beta=1000)
    job = _short(client, h, 0.25)
    assert job.output_seconds == 264.0
    r = _post(client, job.id, h)
    assert (r.status_code, r.json()) == (400, TOO_LONG)
    _untouched(render, job)


@pytest.mark.parametrize("speed,clips", [(1.0, 22), (0.5, 11)])
def test_a_video_as_long_as_a_timeline_may_be_is_exported(
        client, render, gate, left, speed, clips):
    """66 s of video from 3 s of upload. A tenth of a second more isn't."""
    gate("on")
    h = left(beta=0)
    job = _short(client, h, speed, clips)
    assert job.output_seconds == 66.0
    _export(client, job.id, headers=h)
    _reopen(client, job.id, headers=h)
    _timeline(client, h, job.id,
              *[{"start": 0, "end": 3, "speed": 0.5}] * 11,
              {"start": 0, "end": 0.1})
    assert _post(client, job.id, h).json() == TOO_LONG
    assert _look(client, job.id, h) == (3, 2)


def test_the_cuts_switched_back_on_count_for_the_length(client, render, gate,
                                                        left):
    """`disabled_cuts` puts cut parts back into this one export: half the
    upload at a quarter speed fits (240 of 300 s), all of it doesn't."""
    gate("on")
    h = left(beta=0)
    job = _video(segments=[(0.0, 60.0)],
                 cut_ranges=[{"id": 0, "start": 60.0, "end": 120.0}],
                 settings={"segment_effects": [
                     dict(pipeline._DEFAULT_FX, speed=0.25)]})
    r = _post(client, job.id, h, disabled_cuts=[0])
    assert (r.status_code, r.json()["params"]) == (400, {"max_seconds": 300})
    _untouched(render, job)
    _export(client, job.id, headers=h)


@pytest.mark.parametrize("minutes,clips,longest", [
    (60, [3600.0, 3600.0], 4000), (60, [3600.0, 401.0], 4000),
    (40, [2400.0, 2400.0], 4000), (90, [5400.0, 61.0], 5460)])
def test_a_video_no_render_can_finish_isnt_started(client, render, gate, left,
                                                   minutes, clips, longest):
    """Modal stops a render after an hour. The export would fail, not
    count, and start again: refused, however long a timeline may be."""
    gate("on")
    h = left(beta=0)
    job = _video(duration=minutes * 60.0, segments=[(0.0, c) for c in clips])
    r = _post(client, job.id, h)
    assert (r.status_code, r.json()["code"], r.json()["params"]) == (
        400, "timeline_too_long", {"max_seconds": longest})
    _untouched(render, job)


@pytest.mark.parametrize("minutes,clips", [
    (60, [3600.0]), (60, [3600.0, 400.0]), (90, [5400.0, 60.0]),
    (30, [1800.0, 1800.0, 60.0])])
def test_a_long_upload_can_be_exported_whole(client, render, gate, left,
                                             minutes, clips):
    gate("on")
    h = left(beta=0)
    job = _video(duration=minutes * 60.0, segments=[(0.0, c) for c in clips])
    _export(client, job.id, headers=h)


def test_the_longest_video_follows_modals_limit():
    """With a fifth to spare over the 45 s a finished minute takes."""
    longest = pipeline.longest_render_s()
    assert 15 + longest * 0.75 * 1.19 < pipeline._MODAL_FUNCTION_TIMEOUT_S


def test_in_shadow_a_too_long_video_is_only_recorded(client, render, gate,
                                                     left):
    gate("shadow")
    h = left(beta=1000)
    _export(client, _short(client, h, 0.25).id, headers=h)
    assert _shadow_events() == [("render", "timeline_too_long", 400)]


def test_the_length_is_no_limit_where_exports_have_none(
        client, render, gate, left, owner_email, monkeypatch, request):
    """The gate off, the owner, the service user, billing without
    enforcement, accounts off: as before."""
    gate("off")
    h = left(beta=0)

    def exported(job, headers):
        _export(client, job.id, headers=headers)
    exported(_short(client, h, 0.25), h)
    gate("on")
    owner = who("user_o", OWNER_EMAIL)
    exported(_short(client, owner, 0.25, owner="user_o"), owner)
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    exported(_short(client, h, 0.25), {"X-Admin-Token": "s3cret"})
    gate("off")
    request.getfixturevalue("billing_on")
    exported(_short(client, h, 0.25), h)
    for name in ("CLEO_AUTH_TEST", "CLERK_SECRET_KEY", "CLERK_ISSUER",
                 "STRIPE_SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert not M.auth.auth_enabled()
    exported(_short(client, {}, 0.25, owner=None), {})
    assert _shadow_events() == []


def test_a_timeline_save_still_counts_source_seconds(client, gate, left):
    """POST /edit-segments as before: 66 s of source fit, whatever they
    play; a clip more doesn't."""
    gate("on")
    h = left(beta=0)
    job = _short(client, h, 0.25)
    clip = {"start": 0, "end": 3, "speed": 4}
    r = client.post(f"/jobs/{job.id}/edit-segments", headers=h, json={
        "segments": [clip] * 23, "base_rev": job.edit_rev,
        "rev": job.edit_rev + 1})
    assert (r.status_code, r.json()) == (400, TOO_LONG)


def test_the_length_is_the_one_the_export_starts_with(client, render, gate,
                                                      left, monkeypatch):
    """A save from another tab between this request's look at the project
    and the compare-and-set that starts the export."""
    gate("on")
    h = left(beta=0)
    job = _short(client, h, 1.0, clips=2)
    real = M._render_caps

    def then_saved(*a):
        real(*a)
        _timeline(client, h, job.id,
                  *[{"start": 0, "end": 3, "speed": 0.25}] * 22)
    monkeypatch.setattr(M, "_render_caps", then_saved)
    r = _post(client, job.id, h)
    assert (r.status_code, r.json()) == (400, TOO_LONG)
    assert store.get(job.id).render_gen == 0 and render.calls == []


@pytest.mark.parametrize("path,body", [
    ("edit-segments", {"segments": [{"start": 0, "end": 120}]}),
    ("recompute-scenes", {"events": [{"type": "finish", "start": 2.0,
                                      "end": 2.2}]}),
], ids=["timeline", "scenes"])
def test_a_timeline_save_cant_slip_into_an_export(
        client, render, gate, left, monkeypatch, path, body):
    """A save that read the project before the export started: refused
    like one that comes a moment later, so the video rendered is the one
    that was checked."""
    gate("on")
    h = left(beta=100)
    job = _video(segments=[(0.0, 4.0)])
    render.gate = threading.Event()
    real = M.get_owned_job
    started: list[int] = []

    def read_then_exported(job_id, user):
        got = real(job_id, user)
        if not started:
            started.append(0)
            started[0] = _post(client, job.id, h).status_code
        return got
    monkeypatch.setattr(M, "get_owned_job", read_then_exported)
    r = client.post(f"/jobs/{job.id}/{path}", headers=h, json=body)
    assert started == [200]
    assert (r.status_code, r.json()["code"]) == (409, "not_in_review")
    assert store.get(job.id).segments == [(0.0, 4.0)]
    render.gate.set()
    assert _settled(job.id, "done")
    assert [c["segments"] for c in render.calls] == [[(0.0, 4.0)]]


# ── requests an export would fail on ─────────────────────────────────

OK_UNIT = {"start": 2.0, "end": 2.5, "text": "ok"}


@pytest.mark.parametrize("unit", [
    # No word for the v2 captions, a time without milliseconds: such an
    # export failed once its video was made, when the captions were saved.
    {"start": 1e306, "end": 1e307, "text": "\ufeff"},
    {**OK_UNIT, "start": 10 ** 400},
    {**OK_UNIT, "end": float("nan")},
    {**OK_UNIT, "original_end": float("inf")},
    {**OK_UNIT, "end": 86401},
    {**OK_UNIT, "start": "2"},
    {**OK_UNIT, "start": None},
    {**OK_UNIT, "start": True},
    {"text": "ok"},
    {**OK_UNIT, "text": 5},
    "ok",
], ids=["no milliseconds", "a huge integer", "nan", "inf", "days away",
        "a string", "null", "a bool", "no times", "text a number",
        "no object"])
def test_captions_no_export_can_use_are_refused_first(
        client, render, gate, left, texts, unit):
    """A failed export doesn't count, so its own request must not be able
    to fail it: 400, before the video, the LLM, the daily cap."""
    gate("on")
    h = left(beta=0)
    job = _video()
    r = _raw(client, job.id, h, subtitles=[*UNITS, unit])
    assert (r.status_code, r.json()["code"]) == (400, "invalid_payload")
    assert r.json()["detail"].startswith("payload.subtitles: ")
    _untouched(render, job)
    assert texts == []


@pytest.mark.parametrize("cuts", [["x"], [7], [True], [0.0], [None], [[0]],
                                  [0, "x"]])
def test_cuts_the_video_doesnt_have_are_refused_first(
        client, render, gate, left, texts, cuts):
    gate("on")
    h = left(beta=0)
    job = _video(cut_ranges=[{"id": 0, "start": 20.0, "end": 40.0}])
    r = _post(client, job.id, h, disabled_cuts=cuts)
    assert (r.status_code, r.json()["detail"], r.json()["code"]) == (
        400, "payload.disabled_cuts must be ids of the video's cuts",
        "invalid_payload")
    _untouched(render, job)
    assert texts == []
    assert _export(client, job.id, headers=h, subtitles=UNITS)["gen"] == 1


@pytest.mark.parametrize("segments", [
    [(0.0, float("nan"))], [(0.0, 60.0), (float("nan"), 61.0)], [],
    [(5.0, 5.0)]], ids=["nan", "a nan clip", "none", "no length"])
def test_a_timeline_without_a_length_starts_no_export(client, render, gate,
                                                      left, segments):
    """What such a clip plays nobody knows, and the render failed on it."""
    gate("on")
    h = left(beta=100)
    job = _video(segments=segments)
    r = _post(client, job.id, h)
    assert (r.status_code, r.json()["code"]) == (400, "invalid_segments")
    assert render.calls == []
    assert store.get(job.id).status == "awaiting_review"


def test_every_caption_an_editor_sends_goes_through(client, render, gate,
                                                    left):
    """Words before the video's start (a delay), one that ends where it
    starts, one without text; both clocks, as the v1 editor sends them."""
    gate("on")
    h = left(beta=0)
    job = _video()
    units = [{"start": -0.4, "end": 0.1, "text": "um"},
             {"start": 1, "end": 1, "text": "", "original_start": 1.5,
              "original_end": 1.5, "confidence": 0.4},
             {"start": 5.0, "end": 4.0, "text": None}, *UNITS]
    out = _raw(client, job.id, h, subtitles=units)
    assert out.status_code == 200 and _settled(job.id, "done")
    [sent] = [c["subtitles"] for c in render.calls]
    assert sent == [{**u, "text": u["text"] or ""} for u in units]


@pytest.mark.parametrize("source", ["request", "stored"])
def test_half_an_emoji_doesnt_fail_an_export(client, render, gate, left,
                                             source):
    """A browser that cuts a text in the middle of an emoji leaves half of
    it, which no file and no fingerprint can hold: the export is made
    without it (the save failed after the render)."""
    gate("on")
    h = left(beta=0)
    units = [{**UNITS[0], "text": "Hi \ud83d"}, {**UNITS[1], "text":
                                                 "\x00world \U0001f44b."},
             *UNITS[2:]]
    job = _video(subtitles=units)
    body = {"subtitles": units} if source == "request" else {
        "source": "stored"}
    r = _raw(client, job.id, h, **body)
    assert r.status_code == 200 and _settled(job.id, "done")
    cur = store.get(job.id)
    assert (cur.renders_ok, len(render.calls)) == (1, 1)
    said = [u["text"].strip("\ufffd ") for u in render.calls[0]["subtitles"]]
    assert said[:2] == ["Hi", "world \U0001f44b."]
    assert "world \U0001f44b." in str(cur.export_captions)


@pytest.mark.parametrize("source", ["request", "stored"])
def test_a_caption_has_a_length(client, render, gate, left, source):
    """One caption is drawn up to 2000 characters, as many as a saved
    sentence keeps, and a word in it up to 200, as a document's: a longer
    one goes on as the next word. More would be off the frame."""
    gate("on")
    h = left(beta=0)
    units = [{**UNITS[0], "text": "a" * 450 + " b"},
             {**UNITS[1], "text": "word " * 1000},
             {**UNITS[2], "text": "x" * 200 + " " + "y" * 199}, *UNITS[3:]]
    job = _video(subtitles=units)
    body = {"subtitles": units} if source == "request" else {
        "source": "stored"}
    assert _raw(client, job.id, h, **body).status_code == 200
    assert _settled(job.id, "done")
    long, much, just = [u["text"]
                        for u in render.calls[0]["subtitles"]][:3]
    assert long.split() == ["a" * 200, "a" * 200, "a" * 50, "b"]
    assert much == "word " * 400
    assert just == units[2]["text"]


def test_with_accounts_off_such_a_request_starts_and_fails_as_before(
        client, render, texts, monkeypatch):
    """No export is counted there: 200, then back in review — only without
    an LLM call for cuts no render can read, and with one render of a
    result that can't be saved."""
    monkeypatch.delenv("CLEO_AUTH_TEST")
    job = _video(owner=None, cut_ranges=[
        {"id": 0, "start": 20.0, "end": 40.0}])
    r = _post(client, job.id, disabled_cuts=["x"])
    assert (r.status_code, r.json()["gen"]) == (200, 1)
    assert _settled(job.id, "awaiting_review")
    assert store.get(job.id).error_code == "render_failed"
    assert texts == [] and render.calls == []
    r = _raw(client, job.id, {}, subtitles=[
        *UNITS, {**OK_UNIT, "start": 10 ** 400}])
    assert (r.status_code, r.json()["gen"]) == (200, 2)
    assert _settled(job.id, "awaiting_review")
    assert store.get(job.id).error_code == (
        "render_unavailable" if TEST_QUEUE else "render_failed")
    assert (len(texts), len(render.calls)) == (1, 1)


# ── one render per export that can't be saved ────────────────────────


def test_a_result_that_cant_be_saved_is_rendered_once(
        client, render, gate, left, monkeypatch):
    """What is wrong with it is so again the next time: no attempts of
    the queue on the way."""
    monkeypatch.setenv("CLEO_TASK_RETRY_BACKOFF_S", "0,0,0")
    gate("on")
    h = left(beta=0)
    job = _video(2)

    def commit(*a, **k):
        raise ValueError("the result makes no sense")
    with monkeypatch.context() as m:
        m.setattr(M, "_render_commit", commit)
        m.setattr(task_worker, "render_commit", commit)
        _export(client, job.id, headers=h, status="awaiting_review")
    assert len(render.calls) == 1
    cur = store.get(job.id)
    assert (cur.renders_ok, cur.error_code) == (
        2, "render_unavailable" if TEST_QUEUE else "render_failed")
    assert [r["prefix"] for r in store.gc_all()] == [f"jobs/{job.id}/r1/"]
    assert _look(client, job.id, h) == (3, 1)
    _export(client, job.id, headers=h)


@pytest.mark.no_task_leader
def test_a_database_that_fails_the_save_is_tried_again(
        client, render, gate, left, leader, monkeypatch):
    """The database's own trouble is over the next time: another attempt
    of the same export, which counts once."""
    gate("on")
    h = left(beta=0)
    job = _video()
    real, failed = store.tasks.commit_success, []

    def commit(*a, **k):
        if not failed:
            failed.append(1)
            raise sqlite3.OperationalError("disk I/O error")
        return real(*a, **k)
    monkeypatch.setattr(jobs.task_store(), "commit_success", commit)
    assert _post(client, job.id, h).status_code == 200
    _drive(leader, job.id)
    [task] = store.tasks.for_job(job.id)
    assert (task.state, task.attempts, len(render.calls)) == (
        "succeeded", 2, 2)
    assert (store.get(job.id).status, _look(client, job.id, h)) == (
        "done", (3, 2))


@pytest.mark.parametrize("error,ours", [
    (sqlite3.OperationalError("database is locked"), True),
    (sqlite3.DatabaseError("malformed"), True),
    (sqlite3.DataError("string or blob too big"), False),
    (OverflowError("cannot convert float infinity to integer"), False),
    (UnicodeEncodeError("utf-8", "\ud83d", 0, 1, "surrogates"), False),
    (KeyError("text"), False), (OSError("disk"), False)])
def test_which_errors_are_the_databases(error, ours):
    assert M.db.is_database_error(error) is ours


def test_which_errors_are_postgres_own():
    psycopg = pytest.importorskip("psycopg")
    for error, ours in (
            (psycopg.OperationalError("the connection is lost"), True),
            (psycopg.errors.UndefinedColumn("not migrated yet"), True),
            (psycopg.DataError("text fields cannot contain NUL"), False)):
        assert M.db.is_database_error(error) is ours


# ── what a failed export used is booked ──────────────────────────────

TEXT_USD = 1000 * 3e-6 + 100 * 15e-6


def _paid_text(monkeypatch, hold: threading.Event | None = None) -> list:
    """llm.generate_social_caption as a call that costs TEXT_USD; `hold`
    keeps it running."""
    calls: list[str] = []

    def text(full, language=None):
        calls.append(full)
        if hold is not None:
            assert hold.wait(20)
        costs.record_claude("claude-sonnet-4-6", types.SimpleNamespace(
            input_tokens=1000, output_tokens=100))
        return {"caption": "x", "hashtags": []}
    monkeypatch.setattr(llm, "generate_social_caption", text)
    return calls


def _provider_usd(owner: str = "user_a") -> float:
    return round(sum(r["usd_providers"] for r in store.spend_rows(
        0, owner_ids=[owner])), 6)


def test_the_post_text_of_a_failed_export_is_booked(client, render, gate,
                                                    left, monkeypatch):
    """The render failed, the post text written next to it is paid for:
    in the job's costs and the account's spend — the cost guard's sum —,
    once, also when it ends after the export; nothing waits for it."""
    gate("on")
    h = left(beta=0)
    job = _video()
    hold, render.gate = threading.Event(), threading.Event()
    calls = _paid_text(monkeypatch, hold)
    render.fail = True
    assert _post(client, job.id, h).status_code == 200
    assert _wait_for(lambda: len(calls) == len(render.calls) == 1)
    render.gate.set()
    assert _settled(job.id, "awaiting_review") and _provider_usd() == 0
    hold.set()
    assert _wait_for(lambda: _provider_usd() > 0)
    assert _provider_usd() == pytest.approx(TEXT_USD)
    assert store.get(job.id).costs["usd_claude"] == pytest.approx(TEXT_USD)
    # A successful one books its text with the render, as before.
    render.fail = False
    _export(client, job.id, headers=h)
    assert _wait_for(lambda: _provider_usd() > 1.5 * TEXT_USD)
    assert _provider_usd() == pytest.approx(2 * TEXT_USD)


def test_the_post_text_that_came_too_late_is_booked(client, render, gate,
                                                    left, monkeypatch):
    """The export didn't wait longer for it (_SOCIAL_WAIT_S)."""
    monkeypatch.setattr(M, "_SOCIAL_WAIT_S", 0.05)
    monkeypatch.setattr(task_worker, "_SOCIAL_WAIT_S", 0.05)
    gate("on")
    h = left(beta=0)
    job = _video()
    hold = threading.Event()
    _paid_text(monkeypatch, hold)
    _export(client, job.id, headers=h)
    assert store.get(job.id).social_caption == "" and _provider_usd() == 0
    hold.set()
    assert _wait_for(lambda: _provider_usd() > 0)
    assert _provider_usd() == pytest.approx(TEXT_USD)


def test_a_helper_that_never_ran_or_failed_books_nothing(gate, capsys):
    job = _review_job(owner="user_a")
    costs.book_helper(job, "render", None)
    waiting: Future = Future()
    costs.book_helper(job, "render", waiting)
    assert waiting.cancelled()                  # it never starts now
    failed: Future = Future()
    failed.set_running_or_notify_cancel()
    costs.book_helper(job, "render", failed)
    failed.set_exception(RuntimeError("no result"))
    unused: Future = Future()
    unused.set_running_or_notify_cancel()
    costs.book_helper(job, "render", unused)
    unused.set_result(({"caption": ""}, {}))    # no API key: no usage
    assert store.spend_rows(0) == [] and store.get(job.id).costs == {}


# ── the text in the hook search ──────────────────────────────────────


@pytest.fixture
def paid_calls(monkeypatch, render) -> dict[str, int]:
    """How often an export asked the model for bonus clips and for a post
    text (the render fake with the hook search around it)."""
    n = {"hooks": 0, "text": 0}

    def hooks(lines, language=None):
        n["hooks"] += 1
        return []

    def text(full, language=None):
        n["text"] += 1
        return {"caption": "Post", "hashtags": []}
    monkeypatch.setattr(llm, "detect_hook_moments", hooks)
    monkeypatch.setattr(llm, "generate_social_caption", text)

    def with_hooks(**kw):
        pipeline.detect_hooks(kw["subtitles"], kw["settings"], 180.0,
                              kw["language"])
        return render(**kw)
    monkeypatch.setattr(pipeline, "render_to_keys", with_hooks)
    return n


WORDS_60 = [{"start": i * 0.5, "end": i * 0.5 + 0.4,
             "text": f"wort{i}" + ("." if i % 6 == 5 else "")}
            for i in range(120)]


def _twice(client, h, /, **body) -> None:
    """A minute of upload, played three times, exported twice."""
    job = _video(owner="user_a" if h else None, duration=60.0,
                 segments=[(0.0, 60.0)] * 3, subtitles=WORDS_60,
                 analysis_segments_hash=exports.segments_hash([(0.0, 60.0)]))
    for n in range(2):
        if n:
            assert client.post(f"/jobs/{job.id}/reopen",
                               headers=h).status_code == 200
        r = client.post(f"/jobs/{job.id}/render", headers=h,
                        json={"subtitles": WORDS_60, **body})
        assert r.status_code == 200, r.text
        assert _settled(job.id, "done")


@pytest.mark.parametrize("marker", [{}, {"client": "v2"}],
                         ids=["no marker", "v2"])
def test_without_the_marker_no_paid_call_more(client, gate, left, paid_calls,
                                              marker):
    """Bonus clips only from the analysis' own timeline, the post text once
    for the same words and cut — whether or not the request says which
    editor it comes from."""
    gate("on")
    _twice(client, left(beta=0), **marker)
    assert paid_calls == {"hooks": 0, "text": 1}


def test_with_accounts_off_no_marker_is_as_before(client, paid_calls,
                                                  monkeypatch):
    monkeypatch.delenv("CLEO_AUTH_TEST")
    _twice(client, {})
    assert paid_calls == {"hooks": 2, "text": 2}


def _hook_prompt(monkeypatch, units: list, duration: float) -> list[dict]:
    seen: list[dict] = []
    monkeypatch.setattr(llm, "detect_hook_moments",
                        lambda lines, language=None: seen.extend(lines) or [])
    pipeline.detect_hooks(units, {}, duration, "en")
    return seen


def test_the_hook_search_reads_no_more_than_the_video_can_hold(monkeypatch):
    """The transcript comes with the request, and the LLM is paid by its
    length: 5,600 long sentences for a 2-minute video are cut where two
    minutes of speech, played twice, would be long over."""
    text = "This is sentence number %d of a text the caller sends along."
    units = [{"start": i * .02, "end": i * .02 + .01, "text": text % i}
             for i in range(5600)]
    lines = _hook_prompt(monkeypatch, units, 120.0)
    assert 100 < len(lines) < 200
    assert [ln["text"] for ln in lines] == [u["text"] for u in units][
        :len(lines)]
    assert len(json.dumps(lines)) < 120 * 250
    # One endless word: nothing to search in.
    assert _hook_prompt(monkeypatch, [
        {**units[i], "text": "x" * 100_000} for i in range(9)], 120.0) == []


def test_the_hook_search_reads_a_fast_speaker_whole(monkeypatch):
    """4 words a second (240 a minute) in short sentences for 10 minutes,
    every part played twice."""
    words = ["So", "this", "is", "really", "important."]
    units = [{"start": i * .25, "end": i * .25 + .2, "text": words[i % 5]}
             for i in range(4 * 600)]
    units += [{**u, "start": u["start"] + 600, "end": u["end"] + 600}
              for u in units]
    lines = _hook_prompt(monkeypatch, units, 600.0)
    assert len(lines) == len(units) / 5
    assert lines[-1]["end"] == units[-1]["end"]


# ── an export right after the last one ───────────────────────────────


@pytest.mark.parametrize("accounts_on", [False, True])
def test_an_export_tried_again_at_once_runs(client, render, gate, left,
                                            monkeypatch, accounts_on):
    """The failed one is back in review while its thread still clears up
    (its files, its slot): the next one waits for it and runs — it had
    ended without a word, "processing" until the hourly sweep."""
    if accounts_on:
        gate("on")
        h = left(beta=0)
    else:
        monkeypatch.delenv("CLEO_AUTH_TEST")
        h = {}
    job = _video(owner="user_a" if accounts_on else None)
    real = M._drop_workspace
    clearing = threading.Event()

    def slow(ws):
        clearing.wait(20)
        real(ws)
    monkeypatch.setattr(M, "_drop_workspace", slow)
    render.fail = True
    assert _post(client, job.id, h).status_code == 200
    assert _wait_for(lambda: store.get(job.id).status == "awaiting_review")
    render.fail = False
    r = _post(client, job.id, h)
    assert (r.status_code, r.json()["gen"]) == (200, 2)
    # It counts as running: the sweep of lost exports leaves it alone.
    if not TEST_QUEUE:
        assert job.id in M._INFLIGHT.job_ids()
        assert M._sweep_orphaned_jobs(now=time.time() + 7200) == 0
    clearing.set()
    assert _settled(job.id, "done")
    assert store.get(job.id).renders_ok == 1


def _in_thread(fn) -> threading.Thread:
    t = threading.Thread(target=fn, daemon=True)
    t.start()
    return t


def test_the_slot_of_a_jobs_next_run():
    """_SlotQueue: a place taken while the job's last worker holds its
    slot starts once that let go — not next to it, though a slot is
    free —, others go on; deleted meanwhile, it never starts."""
    slots = M._SlotQueue(lambda: 3)
    assert slots.acquire("a") is True
    got: list = []

    def start(job_id, on_wait=None):
        t = threading.Thread(target=lambda: got.append(
            (job_id, slots.acquire(job_id, on_wait=on_wait))), daemon=True)
        assert slots.enqueue(job_id, t) is None     # nobody is ahead of it
        t.start()
        return t
    again = start("a", on_wait=lambda pos: got.append(("a waits", pos)))
    start("b").join(5)
    assert got == [("b", True)] and again.is_alive()
    slots.release("a")
    again.join(5)
    assert got == [("b", True), ("a", True)]
    assert slots._running == {"a", "b"} and slots._waiting == []
    # Not enqueued for this thread: as before, one at a time.
    assert slots.acquire("a") is False
    gone = start("a")
    assert _wait_for(lambda: not slots._owners)
    assert slots.withdraw("a") is True
    gone.join(5)
    assert got[-1] == ("a", False) and slots._running == {"a", "b"}


def test_only_its_own_entry_is_released():
    """_Inflight: a worker that ends leaves the entry of the job's next
    run alone."""
    flight = M._Inflight()
    stop = threading.Event()
    first, second = (_in_thread(lambda: stop.wait(10)) for _ in range(2))
    flight.track("j", None, "render", first)
    flight.track("j", None, "render", second)
    flight.release("j", first)
    assert flight.job_ids() == {"j"}
    flight.release("j", second)
    assert flight.job_ids() == set()
    stop.set()


# ── a process that boots next to a running export ────────────────────

_THREADS = pytest.mark.wp1_only(
    "the boot scan and the save of the path without the task queue")


def _quiet(job_id: str) -> None:
    """Nothing has written to the job for longer than a render is quiet."""
    store.update(job_id, updated_at=time.time() - M._ORPHAN_STALE_S - 1)


def _held(client, render, h, job) -> None:
    """An export of `job` that renders until render.gate opens."""
    render.gate = render.gate or threading.Event()
    n = len(render.calls)
    assert _post(client, job.id, h).status_code == 200
    assert _wait_for(lambda: len(render.calls) == n + 1)


@_THREADS
def test_a_boot_leaves_an_export_that_still_runs_alone(
        client, render, gate, left, monkeypatch):
    """A deploy overlaps: the process before this one still renders. Its
    export goes on and counts; an analysis is over with its process, as
    ever, and so is an export nothing has written to for a while."""
    gate("on")
    monkeypatch.setenv("CLEO_MAX_RENDERS_PER_USER", "0")
    h = left(beta=0)
    job, lost, analysis = _video(2), _video(
        1, status="processing", render_gen=3), _video(
        status="processing", segments=[], mezz_key=None)
    _held(client, render, h, job)
    _quiet(lost.id)
    assert M._mark_stuck() == 2
    assert [store.get(j.id).status for j in (job, lost, analysis)] == [
        "processing", "awaiting_review", "error"]
    assert (store.get(lost.id).error_code, _look(client, lost.id, h)) == (
        "render_failed", (3, 2))
    render.gate.set()
    assert _settled(job.id, "done")
    _closed(client, job.id, h)


@pytest.mark.no_task_leader
def test_what_the_boot_left_alone_is_settled_by_the_sweep(client, gate, left,
                                                          monkeypatch):
    """The process was gone after all: back in review once nothing has
    written to it for ten minutes, looked at every five."""
    monkeypatch.delenv("CLEO_TASK_QUEUE", raising=False)
    gate("on")
    h = left(beta=0)
    job = _video(1, status="processing", render_gen=1)
    assert M._mark_stuck() == 0
    ticks: list[float] = []
    monkeypatch.setattr(M, "run_media_gc", lambda: 0)
    monkeypatch.setattr(M, "_hourly", lambda: None)

    def tick(s):
        ticks.append(s)
        if len(ticks) == 2:
            assert store.get(job.id).status == "processing"
            _quiet(job.id)
        if len(ticks) == 3:
            raise SystemExit
    monkeypatch.setattr(M.time, "sleep", tick)
    with pytest.raises(SystemExit):
        M._retention_loop()
    assert ticks == [300.0] * 3
    cur = store.get(job.id)
    assert (cur.status, cur.error_code) == ("awaiting_review",
                                            "render_failed")
    assert _look(client, job.id, h) == (3, 2)


@pytest.mark.no_task_leader
@pytest.mark.parametrize("queue", ["", "1"], ids=["threads", "queue"])
def test_an_accounts_running_exports_are_counted_in_the_database(
        monkeypatch, queue):
    """One export at a time: every POST /render counted them by loading all
    projects in work whole, captions and timelines. The same count
    without one: processing with a timeline (an analysis has none yet), of
    this account, not this video, not what the boot left alone."""
    monkeypatch.setenv("CLEO_TASK_QUEUE", queue)
    work = dict(status="processing", render_gen=1)
    mine = [_video(**work), _video(**{**work, "render_gen": 4}),
            _video(**{**work, "segments": [(0.0, 1.5), (2.0, 3.0)]})]
    lost = _video(**{**work, "render_gen": 2})
    for fields in (dict(segments=[]), dict(segments=None),
                   dict(status="pending"), dict(status="awaiting_review"),
                   dict(status="done"), dict(owner_id="user_b"),
                   dict(owner_id=None)):
        _video(**{**work, **fields})
    monkeypatch.setattr(M, "_LEFT_BY_BOOT", {(lost.id, 2), (mine[1].id, 3)})

    def by_hand(owner, exclude):
        return sum(1 for j in store.list_by_status("processing")
                   if j.owner_id == owner and j.id != exclude and j.segments
                   and (j.id, int(j.render_gen or 0)) not in M._LEFT_BY_BOOT)
    asked = [("user_a", ""), ("user_a", mine[0].id), ("user_a", lost.id),
             ("user_b", ""), ("user_c", "")]
    want = [by_hand(*a) for a in asked]
    assert want == [3, 2, 3, 1, 0]

    def whole(*a, **kw):
        raise AssertionError("a whole project was loaded")
    for name in ("list_by_status", "list_all", "list_by_owner", "get"):
        monkeypatch.setattr(store, name, whole)
    assert [M._running_renders_of(*a) for a in asked] == want


@_THREADS
def test_an_export_the_boot_left_alone_holds_up_no_other_video(
        client, render, gate, left):
    """One export at a time: not the one whose process is most likely
    gone. This process' own count, that project's next one too."""
    gate("on")
    h = left(beta=0)
    lost = _video(1, status="processing", render_gen=2)
    other, third = _video(), _video()
    assert M._mark_stuck() == 0
    _held(client, render, h, other)
    assert _post(client, third.id, h).json()["code"] == "too_many_renders"
    render.gate.set()
    assert _settled(other.id, "done")
    _quiet(lost.id)
    assert M._sweep_orphaned_jobs() == 1
    render.gate = threading.Event()
    _held(client, render, h, lost)
    assert _post(client, third.id, h).json()["code"] == "too_many_renders"
    render.gate.set()
    assert _settled(lost.id, "done")


@pytest.mark.no_task_leader
def test_with_accounts_off_a_boot_ends_every_export_as_before(client,
                                                              monkeypatch):
    """... and lost ones in between are looked for once an hour."""
    monkeypatch.delenv("CLEO_AUTH_TEST")
    monkeypatch.delenv("CLEO_TASK_QUEUE", raising=False)
    job = _video(owner=None, status="processing", render_gen=1)
    assert M._mark_stuck() == 1
    assert store.get(job.id).status == "awaiting_review"
    swept: list = []
    monkeypatch.setattr(M, "run_media_gc", lambda: 0)
    monkeypatch.setattr(M, "_hourly", lambda: None)
    monkeypatch.setattr(M, "_sweep_orphaned_jobs", lambda: swept.append(1))
    ticks = iter([None, None])
    monkeypatch.setattr(M.time, "sleep", lambda s: next(ticks))
    with pytest.raises(StopIteration):
        M._retention_loop()
    assert swept == []


@_THREADS
def test_a_late_video_of_a_settled_export_isnt_kept(client, render, gate,
                                                    left, capsys):
    """An export that was quiet for too long was handed back while its
    process still rendered it. Its video comes too late: kept, it would
    be one of the counted ones after the project was open again."""
    gate("on")
    h = left(beta=0)
    job = _video(1, output_keys={"primary": "jobs/x/r0/primary.mp4"})
    _held(client, render, h, job)
    _quiet(job.id)
    assert M._mark_stuck() == 1
    assert store.get(job.id).status == "awaiting_review"
    render.gate.set()
    assert _wait_for(lambda: job.id not in M._active_jobs)
    cur = store.get(job.id)
    assert (cur.status, cur.renders_ok, cur.output_keys) == (
        "awaiting_review", 1, job.output_keys)
    assert [r["prefix"] for r in store.gc_all()] == [f"jobs/{job.id}/r1/"]
    assert store.events(0, ["render_done"]) == []
    assert (f"[job {job.id}] export r1 finished, but was settled meanwhile"
            in capsys.readouterr().out)
    # The next one is an export like any other.
    _export(client, job.id, headers=h)
    cur = store.get(job.id)
    assert (cur.renders_ok, cur.output_keys["primary"]) == (
        2, f"jobs/{job.id}/r2/primary.mp4")


@_THREADS
@pytest.mark.parametrize("fails", [False, True])
def test_the_next_export_isnt_ended_by_the_settled_one(client, render, gate,
                                                       left, fails):
    """The settled export is started again before its old render ended:
    that one's video — or its failure — is nobody's business any more,
    the new one is made and counts. (Two processes: the old one's thread
    holds no slot here.)"""
    gate("on")
    h = left(beta=0)
    job = _video(2)
    _held(client, render, h, job)
    _quiet(job.id)
    assert M._mark_stuck() == 1
    old, render.gate = render.gate, threading.Event()
    real = render.__class__.__call__
    if fails:
        def call(self, **kw):
            out = real(self, **kw)
            if kw["gen"] == 1:
                raise RuntimeError("the old one's")
            return out
        type(render).__call__, undo = call, real
    try:
        assert _post(client, job.id, h).json()["gen"] == 2
        old.set()
        assert _wait_for(lambda: len(render.calls) == 2)
        assert store.get(job.id).status == "processing"
        render.gate.set()
        assert _settled(job.id, "done")
    finally:
        if fails:
            type(render).__call__ = undo
    cur = store.get(job.id)
    assert (cur.renders_ok, cur.output_keys["primary"]) == (
        3, f"jobs/{job.id}/r2/primary.mp4")
    _closed(client, job.id, h)


@_THREADS
def test_an_export_settled_in_line_isnt_rendered(client, render, gate, left,
                                                 monkeypatch, capsys):
    gate("on")
    monkeypatch.setenv("CLEO_MAX_RENDER", "1")
    monkeypatch.setenv("CLEO_MAX_RENDERS_PER_USER", "0")
    h = left(beta=0)
    first, second = _video(), _video()
    _held(client, render, h, first)
    assert _post(client, second.id, h).json()["queue_position"] == 1
    _quiet(second.id)
    assert M._mark_stuck() == 1
    render.gate.set()
    assert _wait_for(lambda: not M._INFLIGHT.job_ids())
    assert len(render.calls) == 1
    assert (f"[job {second.id}] export r1 was settled while it waited — "
            "not rendered\n") in capsys.readouterr().out
    cur = store.get(second.id)
    assert (cur.status, cur.renders_ok) == ("awaiting_review", 0)
    assert store.get(first.id).status == "done"


@_THREADS
def test_with_accounts_off_a_late_video_is_kept_as_before(client, render,
                                                          monkeypatch):
    monkeypatch.delenv("CLEO_AUTH_TEST")
    job = _video(3, owner=None)
    _held(client, render, {}, job)
    assert M._mark_stuck() == 1
    assert store.get(job.id).status == "awaiting_review"
    render.gate.set()
    assert _settled(job.id, "done")
    assert store.get(job.id).renders_ok == 4


class Away(Exception):
    """The database is unreachable (db.is_transient)."""


@pytest.fixture
def lost_answers(monkeypatch):
    """lost_answers(reopened=False, reads=0): the save of an export gets
    through, its answer is lost (Away) — and so is every answer after it
    while `tries` lasts; `reads`: how many reads of the job fail then.
    Returns the counters."""
    monkeypatch.setattr(M, "_DB_RETRY_DELAY_S", 0.01)
    monkeypatch.setattr(M.db, "is_transient", lambda e: isinstance(e, Away))
    impl = jobs._open_store()
    modify_, get_ = impl.modify, impl.get

    def arm(tries: int = 1, reopened: bool = False, reads: int = 0) -> dict:
        box = {"saved": 0, "tries": tries, "reads": reads}

        def modify(job_id, fn, *a, **k):
            out = modify_(job_id, fn, *a, **k)
            box["saved"] += bool(out and out.get("status") == "done")
            if box["saved"] and box["tries"] > 0:
                box["tries"] -= 1
                if reopened:
                    modify_(job_id, lambda cur: {"status": "awaiting_review"})
                raise Away()
            return out

        def get(job_id):
            if box["saved"] and not box["tries"] and box["reads"] > 0:
                box["reads"] -= 1
                raise Away()
            return get_(job_id)
        monkeypatch.setattr(impl, "modify", modify)
        monkeypatch.setattr(impl, "get", get)
        return box
    return arm


@_THREADS
@pytest.mark.parametrize("reopened", [False, True])
def test_a_save_whose_answer_got_lost_counts_once(client, render, gate, left,
                                                  lost_answers, reopened):
    """The video is saved, the connection breaks on the answer, the save
    is tried again: it finds its own work — also when the user opened
    the project again in between."""
    gate("on")
    h = left(beta=0)
    job = _video(1)
    box = lost_answers(reopened=reopened)
    _export(client, job.id, headers=h,
            status="awaiting_review" if reopened else "done")
    assert (box["saved"], box["tries"]) == (1, 0)
    cur = store.get(job.id)
    assert (cur.renders_ok, cur.error_code) == (2, None)
    assert cur.output_keys["primary"] == f"jobs/{job.id}/r1/primary.mp4"
    assert store.gc_all() == []
    assert len(store.events(0, ["render_done"])) == 1


@_THREADS
@pytest.mark.parametrize("reads", [0, 1], ids=["told", "can't tell"])
def test_a_saved_video_stays_when_no_answer_came(client, render, gate, left,
                                                 lost_answers, monkeypatch,
                                                 reads):
    """... and the retries ran out: the export is done and counts, so its
    files must not be deleted as a failed one's — also when the job can't
    even be read right then."""
    monkeypatch.setattr(M, "_DB_RETRY_S", 0.0)          # no second try
    gate("on")
    h = left(beta=0)
    job = _video(1)
    lost_answers(reads=reads)
    _export(client, job.id, headers=h)
    cur = store.get(job.id)
    assert (cur.renders_ok, cur.error_code) == (2, None)
    assert cur.output_keys["primary"] == f"jobs/{job.id}/r1/primary.mp4"
    assert store.gc_all() == [] and _look(client, job.id, h) == (3, 1)
    assert [e["kind"] for e in store.events(
        0, ["render_done", "render_failed"])] == [
            "render_failed" if reads else "render_done"]


# ── the task queue: one export ended, the next one running ───────────


@pytest.mark.no_task_leader
@pytest.mark.parametrize("accounts_on", [True, False])
def test_an_export_given_up_is_ended_once(client, gate, left, leader,
                                          monkeypatch, accounts_on):
    """Its worker dies every time: dead, back in review, not counted. The
    finalizer that did it dies before it marked the task settled and
    settles it again — by then the next export runs, and goes on. (With
    accounts off it ends that one too, as before.)"""
    if accounts_on:
        gate("on")
        h = left(beta=0)
    else:
        monkeypatch.delenv("CLEO_AUTH_TEST")
        h = {}
    monkeypatch.setenv("CLEO_TASK_MAX_ATTEMPTS", "1")
    job = _video(2, owner="user_a" if accounts_on else None)
    assert _post(client, job.id, h).status_code == 200
    [task] = store.tasks.for_job(job.id)
    store.tasks.claim_for_dispatch("render", 1, "L", 0.01, "local")
    time.sleep(0.03)
    assert leader.reap_once(force=True) == 1
    dead = store.tasks.get(task.id)
    assert (dead.state, dead.error_code) == ("dead",
                                             taskq.ATTEMPTS_EXHAUSTED)
    M._QueueOps(periodic=False).finalize_terminal(dead)     # ... died here
    cur = store.get(job.id)
    assert (cur.status, cur.error_code) == ("awaiting_review",
                                            "render_unavailable")
    assert _look(client, job.id, h) == ((3, 1) if accounts_on
                                        else (None, None))
    assert _post(client, job.id, h).json()["gen"] == 2
    leader.finalize_once()
    cur = store.get(job.id)
    assert (cur.status, cur.render_gen, cur.error_code) == (
        ("processing", 2, None) if accounts_on
        else ("awaiting_review", 2, "render_unavailable"))


@pytest.mark.no_task_leader
def test_the_attempts_of_one_export_count_once(client, render, gate, left,
                                               leader, monkeypatch):
    gate("on")
    h = left(beta=0)
    job = _video(2)
    real, failures = render, [OSError("the disk hiccuped")]

    def flaky(**kw):
        if failures:
            raise failures.pop()
        return real(**kw)
    monkeypatch.setattr(pipeline, "render_to_keys", flaky)
    assert _post(client, job.id, h).status_code == 200
    _drive(leader, job.id)
    [task] = store.tasks.for_job(job.id)
    assert (task.attempts, store.get(job.id).status) == (2, "done")
    _closed(client, job.id, h)


def test_no_export_is_in_the_ledger(client, render, gate, left):
    """An export costs no minutes: nothing about it is in the ledger,
    whichever way it ends."""
    gate("on")
    h = left(beta=0)
    job = _video()
    rows = len(accounts._read("SELECT job_id FROM usage"))
    render.fail = True
    _export(client, job.id, headers=h, status="awaiting_review")
    render.fail = False
    _export(client, job.id, headers=h)
    assert client.delete(f"/jobs/{job.id}", headers=h).status_code == 200
    assert len(accounts._read("SELECT job_id FROM usage")) == rows
