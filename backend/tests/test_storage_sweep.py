"""The storage rule's sweep (backend/main.py sweep_storage): 36 hours after
a project's date an exported one loses its recording and everything only
editing needs, and keeps its finished video; one never exported, and one
whose video's days are over, goes whole. The database says so first, in
one step with the media GC's rows, and nothing that began before can
write past it. Report mode counts and deletes nothing.

Every test runs on the suite's database and media store; the ones on
races also on a Postgres of their own. The dates: test_storage_dates.py."""
from __future__ import annotations

import json
import threading
import time
from dataclasses import fields
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

import backend.main as M
from backend import exports, font_subset, jobs, media, pipeline, r2_backfill, storage
from backend.jobs import store
from conftest import pg_server_or_skip
from storage_project import (
    EDIT_BYTES, EDIT_FILES, EXPORT_BYTES, FONT, SECRET, UNITS, analysed,
    export, export_files, fail_export, files_of, put, reopen,
)

DAY = 86400.0
# (With the hour of a night with 25: jobs.CLOCKS_GO_BACK_S.)
EDIT, KEEP = 30 * DAY + 3600, 90 * DAY + 3600
GRACE = jobs.STORAGE_GRACE_S
NOTHING = {"never_exported": [0, 0], "editing_over": [0, 0],
           "video_over": [0, 0]}

# The projects are made by hand: a queue's leader would settle one that is
# processing without a task.
pytestmark = pytest.mark.no_task_leader


@pytest.fixture(autouse=True)
def rule_on(monkeypatch):
    monkeypatch.setenv("CLEO_STORAGE_RULE", "on")


@pytest.fixture(params=["active", "postgres"])
def both_stores(request, monkeypatch):
    """`store` on the suite's database, and on a Postgres one of its own
    (skipped without pgserver)."""
    if request.param == "active":
        yield
        return
    pg = pytest.importorskip("backend.pg")
    database = pg.Database(pg_server_or_skip().fresh(), max_size=6)
    database.apply_schema()
    monkeypatch.setattr(jobs, "_store_impl", pg.PgJobStore(database))
    try:
        yield
    finally:
        database.close()


def counted(**due) -> dict[str, list[int]]:
    return {**NOTHING, **{k: list(v) for k, v in due.items()}}


def _row(job_id: str) -> dict:
    return jobs.job_to_dict(store.get(job_id))


def _exported(clock, after: float = 3 * DAY, **kw):
    """A project exported `after` its upload; (job, when it was uploaded)."""
    made = clock.now
    job = analysed(**kw)
    clock.forward(after)
    return export(job.id), made


# ── the end of editing ───────────────────────────────────────────────


def test_the_recording_goes_36_hours_after_the_date(clock):
    job, made = _exported(clock)
    before = _row(job.id)
    clock.set(made + EDIT + GRACE - 1)
    assert M.sweep_storage() == NOTHING
    assert _row(job.id) == before
    assert files_of(job.id) == {**EDIT_FILES, **export_files()}
    clock.forward(1)
    assert M.sweep_storage() == counted(editing_over=(1, EDIT_BYTES))
    # The finished video and its picture, and nothing else, in any store.
    assert files_of(job.id) == export_files()
    got = store.get(job.id)
    assert (got.status, got.edit_ended_at) == ("done", clock.now)
    assert got.updated_at == before["updated_at"]
    p = f"jobs/{job.id}/r1/"
    assert got.finished_keys() == {p + n for n in ("primary.mp4", "1x1.mp4",
                                                   "hook_1.mp4", "thumb.jpg")}
    assert sum(got.media_bytes.values()) == EXPORT_BYTES
    assert media._job_keys(got) and set(media._job_keys(got)) == got.finished_keys()
    # Its dates stay, and there is nothing left to do until the second.
    assert tuple(got.storage_dates()) == (made + EDIT, made + 3 * DAY + KEEP,
                                          made + 3 * DAY + KEEP)
    clock.forward(days=7)
    assert M.sweep_storage() == NOTHING


@pytest.mark.parametrize("made,ended,gone", [
    # over the year's end
    ("2026-12-19 18:30:00", "2027-01-20 07:30:00", "2027-03-21 07:30:00"),
    # over the clock change in spring (28 March 2027) …
    ("2027-03-10 12:00:00", "2027-04-11 02:00:00", "2027-06-10 02:00:00"),
    # … and in autumn (31 October 2027)
    ("2027-10-15 00:30:00", "2027-11-15 12:30:00", "2028-01-14 12:30:00")])
def test_the_sweep_by_the_customers_clock(clock, made, ended, gone):
    """A second before and after, in Berlin: 30 and 90 days of 24 hours,
    the hour of a night with 25, and 36 hours."""
    def berlin(text: str) -> float:
        return datetime.fromisoformat(text).replace(
            tzinfo=ZoneInfo("Europe/Berlin")).timestamp()
    clock.set(berlin(made))
    kept, never = export(analysed().id), analysed()
    clock.set(berlin(ended) - 1)
    assert M.sweep_storage() == NOTHING
    clock.set(berlin(ended))
    assert M.sweep_storage() == counted(never_exported=(1, EDIT_BYTES),
                                        editing_over=(1, EDIT_BYTES))
    assert store.get(never.id) is None
    clock.set(berlin(gone) - 1)
    assert M.sweep_storage() == NOTHING and store.get(kept.id)
    clock.set(berlin(gone))
    assert M.sweep_storage() == counted(video_over=(1, EXPORT_BYTES))
    assert store.get(kept.id) is None


def test_nothing_of_the_recording_stays_in_the_row(clock):
    """What was said, and what was cut out of it, is gone from the
    database too; what the finished video says stays."""
    job, made = _exported(clock)
    before = _row(job.id)
    clock.set(made + EDIT + GRACE)
    M.sweep_storage()
    row = _row(job.id)
    assert SECRET not in json.dumps(row)
    assert before["export_captions"]["units"][2][0] == SECRET
    blank = jobs.job_to_dict(jobs.Job(id=job.id))
    assert {f: row[f] for f in jobs.EDIT_FIELDS} == {
        f: blank[f] for f in jobs.EDIT_FIELDS}
    assert [u[0] for u in row["export_captions"]["units"]] == [
        u["text"] for u in UNITS]


def test_nothing_of_it_stays_in_the_queue(both_stores, clock):
    """A render's task holds the captions it was given: the rows of a
    project's settled tasks go with its editing, not another's."""
    job, made = _exported(clock)
    other = analysed()
    for one in (job, other):
        task_id, _ = store.tasks.enqueue(
            one.id, "render", {"subtitles": [{"text": SECRET}]})
        store.tasks.requeue(task_id, expect_states=("queued",), attempts=0,
                            error_code="x", dead=True)
        assert store.tasks.mark_finalized(task_id)
    clock.set(made + EDIT + GRACE - 1)
    M.sweep_storage()
    assert len(store.tasks.for_job(job.id)) == 1
    clock.forward(1)
    assert M.sweep_storage()["editing_over"][0] == 1
    assert store.tasks.for_job(job.id) == []
    assert len(store.tasks.for_job(other.id)) == 1


# The fields that stay with the finished video once editing has ended:
# what its page, its downloads, the list and the owner's numbers show.
KEPT_FIELDS = {
    "id", "status", "message", "progress", "input_path", "output_path",
    "outputs", "error", "error_code", "refunded", "error_params", "stage",
    "exports_extra", "exports_extra_token",
    "stage_params", "settings", "segments", "duration", "language",
    "social_caption", "social_hashtags", "hook_clips", "preview_version",
    "edit_rev", "output_seconds", "edited_phrases_rev", "updated_at", "plan",
    "costs", "owner_id", "filename", "preset_id", "preset_label", "title",
    "created_at", "render_started_at", "analysis_started_at",
    "queue_position", "render_gen", "output_keys", "thumb_key",
    "media_bytes", "media_store", "processing_warnings", "format_warning",
    "doc_rev", "mezz_fps", "mezz_cfr", "proxy_fps", "source_size", "video_size",
    "made_square", "poster_key", "filmstrip_meta", "caption_engine",
    "renders_ok",
    "render_times", "social_caption_edited", "export_captions",
    "render_quality", "export_client", "promised_until", "exported_at",
    "edit_ended_at", "_extras"}


def test_every_field_of_a_job_has_a_side():
    """A new Job field: does it go with the recording (jobs.EDIT_FIELDS)
    or stay with the finished video (KEPT_FIELDS here)? Anything that
    holds what was said or a stored file of the recording goes."""
    names = {f.name for f in fields(jobs.Job)}
    assert jobs.EDIT_FIELDS | KEPT_FIELDS == names
    assert not jobs.EDIT_FIELDS & KEPT_FIELDS


@pytest.fixture
def page(client):
    """What a finished project's page and row load, bytes included (an R2
    redirect: the object it names)."""
    def _get(job_id: str, path: str):
        r = client.get(f"/jobs/{job_id}/{path}", follow_redirects=False)
        if r.status_code != 307:
            return r.status_code, r.content
        key = r.headers["location"].split("?")[0].split("/", 4)[-1]
        return 307, storage.get_bytes(key, 10**6)
    return _get


def test_the_finished_video_works_on(client, clock, page):
    """Downloads (their names too), playing, the picture, the caption
    files, the post text and the name, as before the end."""
    job, made = _exported(clock)
    client.post(f"/jobs/{job.id}/social-caption", json={"text": "Mein Text"})
    paths = ("download", "download?name=v2", "download?format=1:1",
             "download?format=hook_1", "watch", "thumbnail", "captions.srt",
             "captions.vtt")
    before = {p: page(job.id, p) for p in paths}
    assert {code for code, body in before.values()} <= {200, 307}
    assert all(body for _code, body in before.values())
    was = client.get(f"/jobs/{job.id}").json()
    clock.set(made + EDIT + GRACE)
    M.sweep_storage()
    assert {p: page(job.id, p) for p in paths} == before
    # The project's picture is the export's now, no frame of the recording.
    assert page(job.id, "poster") == before["thumbnail"]
    now = client.get(f"/jobs/{job.id}").json()
    # (gone or empty: what only the editor reads)
    assert {k for k in was if was[k] != now[k]} == {
        "peaks", "font_subsets", "cut_ranges", "scene_events",
        "cut_suggestions", "audio_warnings", "audio_warning_codes",
        "audio_levels", "has_doc", "has_proxy", "preview_status"}
    assert set(was) == set(now)
    assert now["download_names"]["primary"] == "mein_take_cleocuts_9x16.mp4"
    assert now["social_caption_edited"] == "Mein Text"
    [row] = client.get(f"/jobs/status?ids={job.id}").json()["jobs"]
    assert (row["status"], row["has_output"], row["has_poster"],
            row["output_seconds"]) == ("done", True, True, 7.0)
    # It can still be renamed, its post text still changed.
    assert client.patch(f"/jobs/{job.id}",
                        json={"title": "Neu"}).json()["title"] == "Neu"
    assert client.post(f"/jobs/{job.id}/social-caption",
                       json={"text": "Neuer Text"}).status_code == 200
    assert store.get(job.id).social_caption_edited == "Neuer Text"


def test_editing_routes_after_the_end(client, clock):
    job, made = _exported(clock)
    clock.set(made + EDIT + GRACE)
    M.sweep_storage()

    def refusal(r):
        return r.status_code, r.json()["code"]
    gone = (410, "media_expired")
    j = f"/jobs/{job.id}"
    assert refusal(client.post(f"{j}/reopen")) == gone
    assert refusal(client.post(f"{j}/render", json={
        "client": "v2", "source": "stored"})) == gone
    assert refusal(client.get(f"{j}/doc")) == gone
    assert refusal(client.patch(f"{j}/doc", json={
        "base_rev": 0, "rev": 1, "format": {"aspect": "16:9"}})) == gone
    assert refusal(client.post(f"{j}/transcribe-span", json={
        "start": 4.0, "end": 5.0, "base_rev": 0, "rev": 1})) == gone
    assert refusal(client.post(f"{j}/fonts/refresh")) == gone
    assert refusal(client.post(f"{j}/edit-segments", json={
        "segments": [{"start": 0, "end": 1}]})) == (409, "not_in_review")
    assert client.post(f"{j}/preview").status_code == 409
    for path, code in (("proxy-video", 404), ("preview-video", 409),
                       ("peaks", 404), ("filmstrip", 404),
                       (f"fonts/{FONT}.0123abcd.woff2", 404)):
        assert client.get(f"{j}/{path}",
                          follow_redirects=False).status_code == code, path


@pytest.mark.parametrize("failed", [False, True])
def test_an_open_project_goes_back_to_its_export(client, clock, failed):
    """Reopened (its next export maybe failed) when the 30 days end: it is
    finished again, with the last export that succeeded."""
    job, made = _exported(clock)
    clock.forward(days=1)
    reopen(job.id)
    store.update(job.id, segments=[(0.0, 2.0)], settings={"style": "tight"})
    if failed:
        fail_export(job.id)
    clock.set(made + EDIT + GRACE)
    assert M.sweep_storage() == counted(editing_over=(1, EDIT_BYTES))
    got = store.get(job.id)
    assert (got.status, got.stage, got.progress) == ("done", "render.finish",
                                                     100.0)
    assert (got.error, got.error_code) == (None, None)
    # The export's timeline, not the edit that never became one.
    assert got.edit_segments() == [
        {**s, "speed": v, "fadeIn": 0.0, "fadeOut": 0.0, "volume": 1.0}
        for s, v in (({"start": 0.0, "end": 4.0}, 2.0),
                     ({"start": 5.0, "end": 10.0}, 1.0))]
    assert got.output_seconds == 7.0
    # The failed export asked for 720p, the finished one isn't.
    assert got.render_quality == (None if failed else "1080")
    assert files_of(job.id) == export_files()
    assert client.get(f"/jobs/{job.id}/watch",
                      follow_redirects=False).status_code in (200, 307)
    assert tuple(got.storage_dates()) == (made + EDIT, made + 3 * DAY + KEEP,
                                          made + 3 * DAY + KEEP)


def _after_the_end(client, job, made, clock) -> tuple[dict, dict]:
    """GET /jobs/{id} of a project, before and after its editing ended."""
    before = client.get(f"/jobs/{job.id}").json()
    clock.set(made + EDIT + GRACE)
    assert M.sweep_storage()["editing_over"][0] == 1
    return before, client.get(f"/jobs/{job.id}").json()


def test_the_frame_is_the_exports(client, clock):
    """Reopened, another format picked, not exported again: the finished
    video keeps its own frame and file name."""
    job, made = _exported(clock)
    was = client.get(f"/jobs/{job.id}").json()
    assert was["output_aspect"] == "9:16"
    reopen(job.id)
    store.update(job.id, doc={**job.doc, "format": {"aspect": "16:9"}})
    open_, after = _after_the_end(client, job, made, clock)
    assert open_["output_aspect"] == "16:9"
    assert (after["output_aspect"], after["download_names"]) == (
        "9:16", was["download_names"])
    # An export from before its frame was noted: the project's, as it is.
    old, made = _exported(clock)
    snapshot = dict(old.export_captions)
    del snapshot["aspect"], snapshot["style"]
    store.update(old.id, export_captions=snapshot)
    before, after = _after_the_end(client, old, made, clock)
    assert after["output_aspect"] == before["output_aspect"] == "9:16"
    assert after["captions_off"] is before["captions_off"] is False


@pytest.mark.parametrize("noted", [True, False])
@pytest.mark.parametrize("upload,editor", [("none", "power"),
                                           ("clean", "none")])
def test_whether_it_has_captions_stays(client, clock, upload, editor, noted):
    """The style picked in the editor, not the upload's; of a reopened
    project the export's."""
    made = clock.now
    job = analysed()
    store.update(job.id, settings={**job.settings, "caption_style": upload},
                 doc={**job.doc, "style": {"presetId": editor,
                                           "overrides": {}}})
    job = export(job.id)
    if noted:
        reopen(job.id)
        store.update(job.id, doc={**job.doc, "style": {"presetId": upload,
                                                       "overrides": {}}})
    else:
        store.update(job.id, export_captions={
            k: v for k, v in job.export_captions.items() if k != "style"})
    _before, after = _after_the_end(client, job, made, clock)
    assert after["captions_off"] is (editor == "none")


def test_an_open_project_whose_export_noted_no_timeline(client, clock):
    """An export from before caption files were kept: how long it is can't
    be told from the edit that was open, so nothing is said."""
    job, made = _exported(clock)
    store.update(job.id, export_captions=None)
    reopen(job.id)
    store.update(job.id, segments=[(0.0, 2.0)],
                 settings={**job.settings, "segment_effects": [{"speed": 1}]})
    before, after = _after_the_end(client, job, made, clock)
    assert before["output_seconds"] == 2.0
    assert (after["status"], after["output_seconds"],
            after["edit_segments"]) == ("done", None, [])
    # Finished and never reopened, its timeline is the export's.
    job, made = _exported(clock)
    store.update(job.id, export_captions=None)
    before, after = _after_the_end(client, job, made, clock)
    assert after["output_seconds"] == before["output_seconds"] == 7.0


def test_the_instant_export_stays_counted(client, clock):
    """What its editing leaves behind says how often it was exported."""
    job, made = _exported(clock)
    store.update(job.id, spec={"status": "promoted", "gen": 1,
                               "export_captions": {"units": [[SECRET, 0, 1]]}})
    assert exports.exports_done(store.get(job.id)) == 2
    _after_the_end(client, job, made, clock)
    cur = store.get(job.id)
    assert (exports.exports_done(cur), cur.spec) == (
        2, {"status": "promoted"})
    # One nobody took isn't an export.
    job, made = _exported(clock)
    store.update(job.id, spec={"status": "done", "gen": 1})
    _after_the_end(client, job, made, clock)
    assert store.get(job.id).spec is None


def test_three_exports_the_last_one_stays(clock):
    made = clock.now
    job = analysed()
    for _ in range(3):
        clock.forward(days=2)
        export(job.id)
        reopen(job.id)
    store.update(job.id, status="done")
    clock.set(made + EDIT + GRACE)
    M.run_media_gc()        # (the exports it replaced, a day after)
    M.sweep_storage()
    assert files_of(job.id) == export_files(gen=3)
    assert store.get(job.id).storage_dates().keep_until == made + 6 * DAY + KEEP


def test_an_export_without_a_picture_keeps_the_poster(client, clock, page):
    job, made = _exported(clock)
    thumb = f"jobs/{job.id}/r1/thumb.jpg"
    media.delete(thumb, store=media.store_of(job))
    store.update(job.id, thumb_key=None, media_bytes={
        k: v for k, v in job.media_bytes.items() if k != thumb})
    clock.set(made + EDIT + GRACE)
    assert M.sweep_storage()["editing_over"] == [
        1, EDIT_BYTES - EDIT_FILES["poster.jpg"]]
    left = export_files()
    del left["r1/thumb.jpg"]
    assert files_of(job.id) == {**left, "poster.jpg": EDIT_FILES["poster.jpg"]}
    for path in ("thumbnail", "poster"):
        assert page(job.id, path)[1] == b"g" * EDIT_FILES["poster.jpg"]


# ── whole projects ───────────────────────────────────────────────────


@pytest.mark.parametrize("status", ["awaiting_review", "error", "cancelled"])
def test_a_project_never_exported_goes_whole(clock, status):
    made = clock.now
    job = analysed()
    store.update(job.id, status=status)
    clock.set(made + EDIT + GRACE - 1)
    assert M.sweep_storage() == NOTHING and files_of(job.id) == EDIT_FILES
    clock.forward(1)
    assert M.sweep_storage() == counted(never_exported=(1, EDIT_BYTES))
    assert store.get(job.id) is None and files_of(job.id) == {}


def test_the_finished_video_goes_after_its_days(client, clock):
    """90 days after the last export: the project is deleted completely."""
    job, _made = _exported(clock)
    exported = clock.now
    clock.set(exported + KEEP - DAY)
    M.sweep_storage()
    clock.set(exported + KEEP + GRACE - 1)
    assert M.sweep_storage() == NOTHING
    assert files_of(job.id) == export_files()
    clock.forward(1)
    assert M.sweep_storage() == counted(video_over=(1, EXPORT_BYTES))
    assert store.get(job.id) is None and files_of(job.id) == {}
    assert client.get(f"/jobs/{job.id}").status_code == 404


def test_a_late_first_sweep_takes_both_at_once(clock):
    """The rule switched to on after months of report: a project past
    both dates goes whole."""
    job, _made = _exported(clock)
    clock.forward(days=200)
    assert M.sweep_storage() == counted(
        video_over=(1, EDIT_BYTES + EXPORT_BYTES))
    assert store.get(job.id) is None and files_of(job.id) == {}


# ── work in progress ─────────────────────────────────────────────────


@pytest.mark.parametrize("status", ["pending", "processing"])
def test_a_project_cleo_works_on_is_left_alone(clock, status):
    """… until it is done: an analysis or an export that runs over the
    date."""
    made = clock.now
    first, again = analysed(), analysed()
    export(again.id)
    for job in (first, again):
        store.update(job.id, status=status)
    clock.set(made + EDIT + GRACE + 5 * DAY)
    assert M.sweep_storage() == NOTHING
    assert files_of(first.id) == EDIT_FILES
    assert files_of(again.id) == {**EDIT_FILES, **export_files()}
    # Both exports succeed: exported now, for 90 days; editing is over.
    export(first.id)
    store.update(again.id, render_gen=1)
    export(again.id)
    done = clock.now
    assert M.sweep_storage() == counted(editing_over=(2, 2 * EDIT_BYTES))
    assert files_of(first.id) == export_files()
    for job in (first, again):
        assert store.get(job.id).storage_dates().keep_until == done + KEEP


def test_a_thread_still_on_the_job_is_waited_for(clock):
    """The render thread writes the status first and lets go of the job a
    moment later (main._active_jobs)."""
    job, made = _exported(clock)
    clock.set(made + EDIT + GRACE)
    M._register_active(job.id)
    try:
        assert M.sweep_storage() == NOTHING
    finally:
        M._release_active(job.id)
    assert M.sweep_storage()["editing_over"][0] == 1


def test_a_task_that_isnt_settled_is_waited_for(clock, monkeypatch):
    """The queue: a task the finalizer hasn't settled may still settle
    the job."""
    monkeypatch.setenv("CLEO_TASK_QUEUE", "1")
    job, made = _exported(clock)
    task_id, _ = store.tasks.enqueue(job.id, "render", {})
    clock.set(made + EDIT + GRACE)
    assert M.sweep_storage() == NOTHING
    store.tasks.requeue(task_id, expect_states=("queued",), attempts=0,
                        error_code="x", dead=True)
    assert M.sweep_storage() == NOTHING
    assert store.tasks.mark_finalized(task_id)
    assert M.sweep_storage()["editing_over"][0] == 1


# ── report ───────────────────────────────────────────────────────────


def _everything() -> dict:
    return {"rows": {j.id: jobs.job_to_dict(j) for j in store.list_all()},
            "files": {j.id: files_of(j.id) for j in store.list_all()},
            "gc": store.gc_all()}


def test_report_deletes_nothing_and_says_what_it_would(clock, monkeypatch,
                                                       capsys):
    monkeypatch.setenv("CLEO_STORAGE_RULE", "report")
    made = clock.now
    analysed()
    analysed(plan="studio")
    failed = store.create(None, {})
    store.update(failed.id, status="error")
    export(analysed().id)
    reopen(export(analysed().id).id)
    clock.set(made + EDIT + GRACE)
    was = _everything()
    assert M.sweep_storage() == counted(
        never_exported=(3, 2 * EDIT_BYTES), editing_over=(2, 2 * EDIT_BYTES))
    out = capsys.readouterr().out
    assert out.strip().splitlines() == [
        "[retention] storage rule report: would delete never_exported 3 "
        f"project(s) {2 * EDIT_BYTES} bytes, editing_over 2 project(s) "
        f"{2 * EDIT_BYTES} bytes, video_over 0 project(s) 0 bytes"]
    assert _everything() == was
    # Months later, by either rule: the plan's would have taken them all.
    clock.set(made + 400 * DAY)
    M._hourly()
    M.run_media_gc()
    out = capsys.readouterr().out
    assert ("would delete never_exported 3 project(s) "
            f"{2 * EDIT_BYTES} bytes, editing_over 0 project(s) 0 bytes, "
            f"video_over 2 project(s) {2 * (EDIT_BYTES + EXPORT_BYTES)} bytes"
            ) in out
    assert "expired job(s)" not in out
    assert _everything() == was


def test_report_with_nothing_due_says_so_too(clock, monkeypatch, capsys):
    """Every sweep has its line: the owner sees that it runs."""
    monkeypatch.setenv("CLEO_STORAGE_RULE", "report")
    M.sweep_storage()
    assert capsys.readouterr().out.count("[retention] storage rule report") == 1


def test_the_live_numbers_have_the_last_sweep(clock, monkeypatch):
    """GET /admin/capacity (ops-inspect prints it): what the last sweep
    did, so nobody has to read the server's log for it."""
    M._LAST_STORAGE_SWEEP.clear()
    monkeypatch.setenv("CLEO_STORAGE_RULE", "report")

    def shown():
        return M.capacity_report()["storage_rule"]
    rule = {"rule": "report", "edit_days": 30, "keep_days": 90}
    assert shown() == {**rule, "last_sweep": None}
    export(analysed().id)
    analysed()
    clock.forward(EDIT + GRACE)
    M.sweep_storage()
    clock.forward(600)
    gb = round(EDIT_BYTES / 1e9, 3)
    assert shown() == {**rule, "last_sweep": {
        "rule": "report", "age_s": 600, "failed": 0,
        "never_exported": {"projects": 1, "gb": gb},
        "editing_over": {"projects": 1, "gb": gb},
        "video_over": {"projects": 0, "gb": 0.0}}}
    # Switched off: its old numbers say nothing any more.
    monkeypatch.setenv("CLEO_STORAGE_RULE", "off")
    assert shown() == {**rule, "rule": "off", "last_sweep": None}


def test_report_only_notes_the_promise_of_an_older_project(clock,
                                                           monkeypatch):
    """What the switch does to a project from before it: its row gets the
    date it was promised and the time of its export, nothing else."""
    monkeypatch.setenv("CLEO_STORAGE_RULE", "off")
    made = clock.now
    job = export(analysed().id)
    store.update(job.id, exported_at=None, updated_at=clock.now)
    was = _row(job.id)
    clock.forward(days=2)
    monkeypatch.setenv("CLEO_STORAGE_RULE", "report")
    M.sweep_storage()
    assert _row(job.id) == {**was, "promised_until": made + 14 * DAY,
                            "exported_at": made}


def test_the_hourly_tick_runs_the_rule_that_holds(clock, monkeypatch, capsys):
    """off: the plan rule's purge alone; report and on: the storage rule's
    sweep alone."""
    monkeypatch.setenv("CLEO_STORAGE_RULE", "off")
    old = analysed()
    clock.forward(days=15)
    ran = []
    real = M.purge_expired_jobs
    monkeypatch.setattr(M, "purge_expired_jobs",
                        lambda *a: ran.append("purge") or real(*a))
    monkeypatch.setenv("CLEO_STORAGE_RULE", "report")
    M._hourly()
    monkeypatch.setenv("CLEO_STORAGE_RULE", "on")
    M._hourly()
    assert ran == [] and store.get(old.id) is not None
    monkeypatch.setenv("CLEO_STORAGE_RULE", "off")
    capsys.readouterr()
    M._hourly()
    assert ran == ["purge"] and "storage rule" not in capsys.readouterr().out


def test_on_logs_numbers_only(clock, capsys):
    job, made = _exported(clock, owner="user_secret")
    gone = analysed(owner="user_secret", title="Geheimer Name")
    clock.set(made + EDIT + GRACE + 3 * DAY)
    capsys.readouterr()
    M.sweep_storage()
    [line] = [ln for ln in capsys.readouterr().out.splitlines()
              if "[retention]" in ln]
    assert line == (
        "[retention] storage rule on: deleted never_exported 1 project(s) "
        f"{EDIT_BYTES} bytes, editing_over 1 project(s) {EDIT_BYTES} bytes, "
        "video_over 0 project(s) 0 bytes")
    assert gone.id not in line and job.id not in line
    M.sweep_storage()
    assert "[retention]" not in capsys.readouterr().out     # nothing due


# ── projects on the volume from before the media keys ────────────────

LEGACY_EDIT = {"normalized.mp4": 1000, "normalized_smartcam.mp4": 900,
               "proxy.mp4": 200, "preview.mp4": 300, "sub/scratch.wav": 20}
LEGACY_EXPORT = {"cleo_output.mp4": 500, "cleo_output_1-1.mp4": 400,
                 "cleo_hook_1.mp4": 100, "cleo_thumbnail.jpg": 30}


def _legacy(clock, exported: bool = True):
    """Its files in the work folder, its row with their paths."""
    job = store.create(None, {}, filename="alt.mov")
    d = Path(M._WORK_ROOT) / job.id
    for name, size in {**LEGACY_EDIT,
                       **(LEGACY_EXPORT if exported else {})}.items():
        (d / name).parent.mkdir(parents=True, exist_ok=True)
        (d / name).write_bytes(b"x" * size)
    up = Path(M._WORK_ROOT) / "uploads" / f"{job.id}.mov"
    up.parent.mkdir(parents=True, exist_ok=True)
    up.write_bytes(b"u" * 700)
    out = {}
    if exported:
        # (a format of the same size is a link to the first)
        (d / "cleo_output_9-16.mp4").hardlink_to(d / "cleo_output.mp4")
        out = dict(output_path=str(d / "cleo_output.mp4"),
                   outputs={"primary": str(d / "cleo_output.mp4"),
                            "9:16": str(d / "cleo_output_9-16.mp4"),
                            "1:1": str(d / "cleo_output_1-1.mp4"),
                            "hook_1": str(d / "cleo_hook_1.mp4")},
                   hook_clips=[{"key": "hook_1", "title": "H", "reason": "",
                                "start": 0.0, "end": 1.0,
                                "path": str(d / "cleo_hook_1.mp4")}])
    store.update(job.id, status="done" if exported else "awaiting_review",
                 segments=[(0.0, 4.0)], duration=4.0, input_path=str(up),
                 normalized_path=str(d / "normalized_smartcam.mp4"),
                 preview_path=str(d / "preview.mp4"), preview_version=4,
                 updated_at=clock.now, created_at=clock.now, **out)
    return store.get(job.id), d, up


def _on_disk(d: Path) -> set[str]:
    return {f.relative_to(d).as_posix() for f in d.rglob("*") if f.is_file()}


LEGACY_KEPT = {*LEGACY_EXPORT, "cleo_output_9-16.mp4"}


def test_a_project_on_the_volume_keeps_its_finished_video(client, clock):
    job, d, up = _legacy(clock)
    exported = clock.now
    clock.set(exported + EDIT + GRACE - 1)
    assert M.sweep_storage() == NOTHING and up.exists()
    clock.forward(1)
    assert M.sweep_storage() == counted(
        editing_over=(1, sum(LEGACY_EDIT.values()) + 700))
    assert _on_disk(d) == LEGACY_KEPT and not up.exists()
    got = store.get(job.id)
    assert (got.normalized_path, got.preview_path, got.input_path) == (
        None, None, None)
    for path in ("download", "watch", "thumbnail", "download?format=1:1",
                 "download?format=hook_1"):
        assert client.get(f"/jobs/{job.id}/{path}").status_code == 200, path
    # And whole after its days (the date of its last change stands in for
    # the export's).
    clock.set(exported + KEEP + GRACE)
    assert M.sweep_storage() == counted(
        video_over=(1, sum(LEGACY_EXPORT.values())))
    assert not d.exists() and store.get(job.id) is None


def test_the_finished_video_is_told_by_its_file(clock, tmp_path):
    """Its row may spell the folder differently (the volume mounted
    elsewhere, a link to it): the file counts, not its name."""
    job, d, _up = _legacy(clock)
    other = tmp_path / "volume"
    other.symlink_to(d.parent, target_is_directory=True)

    def spelled(path: str) -> str:
        return path.replace(str(d.parent), str(other))
    store.update(job.id, output_path=spelled(job.output_path),
                 outputs={k: spelled(v) for k, v in job.outputs.items()},
                 hook_clips=[{**c, "path": spelled(c["path"])}
                             for c in job.hook_clips],
                 updated_at=clock.now)
    clock.forward(EDIT + GRACE)
    assert M.sweep_storage()["editing_over"] == [
        1, sum(LEGACY_EDIT.values()) + 700]
    assert _on_disk(d) == LEGACY_KEPT


def test_a_project_on_the_volume_never_exported(clock):
    job, d, up = _legacy(clock, exported=False)
    clock.forward(EDIT + GRACE)
    assert M.sweep_storage() == counted(
        never_exported=(1, sum(LEGACY_EDIT.values()) + 700))
    assert not d.exists() and not up.exists() and store.get(job.id) is None


@pytest.mark.parametrize("cleared", [False, True])
def test_a_finished_video_missing_on_the_volume(client, clock, caplog,
                                                cleared):
    """As in the media store (test_without_the_finished_video_...): its
    recording is all that is left, so it stays and somebody has to look —
    until the finished video's days are over too. `cleared`: only the
    count of its exports still says that there was one."""
    job, d, up = _legacy(clock)
    made = clock.now
    (d / "cleo_output.mp4").rename(d / "elsewhere.mp4")
    store.update(job.id, renders_ok=1, updated_at=made,
                 **(dict(output_path=None, outputs={}) if cleared else {}))
    was = _on_disk(d)
    for body in (client.get(f"/jobs/{job.id}").json(),
                 client.get(f"/jobs/status?ids={job.id}").json()["jobs"][0]):
        assert (body["has_output"], body["edit_until"],
                body["keep_until"]) == (False, made + EDIT, made + KEEP)
    clock.set(made + EDIT + GRACE)
    assert M.sweep_storage() == NOTHING
    assert _on_disk(d) == was and up.exists() and store.get(job.id)
    assert _errors(caplog) == [
        "[retention] storage rule: 1 project(s) failed "
        "(FinishedVideoMissing), tried again at the next sweep"]
    clock.set(made + KEEP + GRACE)
    assert M.sweep_storage()["video_over"][0] == 1
    assert not d.exists() and store.get(job.id) is None


@pytest.mark.local_media_only
def test_a_backfilled_project_loses_its_local_copies_too(r2, clock):
    """In R2 since the backfill, its files on the volume still there
    (--delete-local comes later): the recording goes from both."""
    job, d, _up = _legacy(clock)
    store.update(job.id, input_path=None, updated_at=clock.now)
    made = clock.now
    r2_backfill.run(echo=lambda line: None)
    assert "mezz.mp4" in files_of(job.id, "r2")
    clock.set(made + EDIT + GRACE)
    M.sweep_storage()
    assert set(files_of(job.id)) == {"r1/primary.mp4", "r1/1x1.mp4",
                                     "r1/hook_1.mp4", "r1/thumb.jpg"}
    assert _on_disk(d) == LEGACY_KEPT
    # Nothing is uploaded again, and the local copies can still go.
    assert r2_backfill.run(echo=lambda line: None)["jobs"] == 0
    res = r2_backfill.delete_local(store.get(job.id))
    assert res["status"] == "done", res
    assert not d.exists()
    assert store.get(job.id).output_path is None


# ── a sweep that dies half-way ───────────────────────────────────────


class Killed(BaseException):
    """The process goes away in the middle of the sweep."""


def test_killed_after_the_database_said_so(clock, monkeypatch):
    """The row and the GC's order are one step: the next GC run deletes
    what the killed sweep didn't get to. The finished video is never
    touched."""
    job, made = _exported(clock)
    clock.set(made + EDIT + GRACE)
    with monkeypatch.context() as m:
        m.setattr(M, "_gc_one", lambda *a: (_ for _ in ()).throw(Killed()))
        with pytest.raises(Killed):
            M.sweep_storage()
    got = store.get(job.id)
    assert got.edit_ended_at == clock.now and got.mezz_key is None
    assert files_of(job.id) == {**EDIT_FILES, **export_files()}
    assert M.sweep_storage() == NOTHING
    assert M.run_media_gc() >= 1
    assert files_of(job.id) == export_files()


def test_killed_after_the_row_of_a_whole_project_went(clock, monkeypatch):
    """The queue still knows it: its folder on the volume goes with the
    next GC run, the folder of a project that is still there doesn't."""
    job, d, up = _legacy(clock, exported=False)
    clock.forward(EDIT + GRACE)
    with monkeypatch.context() as m:
        m.setattr(M.shutil, "rmtree",
                  lambda *a, **k: (_ for _ in ()).throw(Killed()))
        with pytest.raises(Killed):
            M.sweep_storage()
    assert store.get(job.id) is None and _on_disk(d) == set(LEGACY_EDIT)
    other, kept, _up = _legacy(clock)
    store.gc_add([media.job_prefix(other.id)], clock.now)
    M.run_media_gc()
    assert not d.exists()
    assert _on_disk(kept) == {*LEGACY_EDIT, *LEGACY_KEPT}
    # (its upload: the next boot)
    monkeypatch.setattr(M, "_PROCESS_START", time.time() + 60)
    M._clean_interrupted()
    assert not up.exists()


def test_killed_before_the_volume_was_cleaned(clock, monkeypatch):
    job, d, up = _legacy(clock)
    clock.forward(EDIT + GRACE)
    with monkeypatch.context() as m:
        m.setattr(M, "_drop_edit_files",
                  lambda *a: (_ for _ in ()).throw(Killed()))
        with pytest.raises(Killed):
            M.sweep_storage()
    assert store.get(job.id).edit_ended_at and up.exists()
    assert "normalized.mp4" in _on_disk(d)
    assert M.sweep_storage() == NOTHING     # (counted when it was due)
    assert _on_disk(d) == LEGACY_KEPT and not up.exists()
    assert store.get(job.id).input_path is None


def test_killed_before_the_database_said_so(clock, monkeypatch):
    """Nothing has happened: the next sweep does all of it."""
    job, made = _exported(clock)
    clock.set(made + EDIT + GRACE)
    with monkeypatch.context() as m:
        m.setattr(M, "end_of_editing",
                  lambda *a: (_ for _ in ()).throw(Killed()))
        with pytest.raises(Killed):
            M.sweep_storage()
    assert store.get(job.id).edit_ended_at is None and store.gc_all() == []
    assert files_of(job.id) == {**EDIT_FILES, **export_files()}
    assert M.sweep_storage()["editing_over"][0] == 1
    assert files_of(job.id) == export_files()


def test_a_store_that_fails_is_tried_again(clock, monkeypatch):
    """R2 down (or a disk error) while the files go: the row says it, the
    GC tries again until they are gone."""
    job, made = _exported(clock)
    clock.set(made + EDIT + GRACE)
    real = media.delete

    def down(key, **kw):
        if key.endswith("mezz.mp4"):
            raise RuntimeError("store down")
        real(key, **kw)
    monkeypatch.setattr(media, "delete", down)
    assert M.sweep_storage()["editing_over"][0] == 1
    assert "mezz.mp4" in files_of(job.id)
    assert any(r["attempts"] for r in store.gc_all())
    monkeypatch.setattr(media, "delete", real)
    clock.forward(jobs.GC_BACKOFF_BASE_S)
    assert M.run_media_gc() >= 1
    assert files_of(job.id) == export_files()


def _errors(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelname == "ERROR"]


@pytest.mark.parametrize("mode", ["report", "on"])
def test_without_the_finished_video_the_recording_stays(clock, monkeypatch,
                                                        caplog, mode):
    """The row says it was exported, but the video isn't in the store:
    nothing is deleted, somebody has to look. The dry run says so too."""
    monkeypatch.setenv("CLEO_STORAGE_RULE", mode)
    job, made = _exported(clock)
    fine = export(analysed().id)
    video = f"jobs/{job.id}/r1/primary.mp4"
    media.delete(video, store=media.store_of(job))
    was = files_of(job.id)
    clock.forward(EDIT + GRACE)
    assert M.sweep_storage() == counted(editing_over=(1, EDIT_BYTES))
    assert files_of(job.id) == was and store.get(job.id).mezz_key
    assert store.get(fine.id).edit_ended_at == (
        clock.now if mode == "on" else None)
    assert _errors(caplog) == [
        "[retention] storage rule: 1 project(s) failed "
        "(FinishedVideoMissing), tried again at the next sweep"]


def test_a_store_that_doesnt_answer_deletes_nothing(clock, monkeypatch,
                                                    caplog):
    """R2 down before the row says anything: whether the finished video is
    there can't be told, so nothing begins."""
    job, made = _exported(clock)
    clock.set(made + EDIT + GRACE)
    before = _row(job.id)

    def down(key, **kw):
        raise ConnectionError("no route")
    with monkeypatch.context() as m:
        m.setattr(media, "size", down)
        assert M.sweep_storage() == NOTHING
    assert _row(job.id) == before and store.gc_all() == []
    assert "1 project(s) failed (ConnectionError)" in _errors(caplog)[0]
    assert M.sweep_storage()["editing_over"][0] == 1


def test_one_project_that_fails_doesnt_hold_up_the_others(clock, monkeypatch,
                                                          caplog):
    a, b = analysed(owner="user_secret"), analysed()
    clock.forward(EDIT + GRACE)
    real = M._delete_job

    def broken(job, **kw):
        if job.id == a.id:
            raise RuntimeError(f"no luck with {job.id} of {job.owner_id}")
        return real(job, **kw)
    monkeypatch.setattr(M, "_delete_job", broken)
    assert M.sweep_storage() == counted(never_exported=(1, EDIT_BYTES))
    assert store.get(b.id) is None and store.get(a.id) is not None
    assert _errors(caplog) == [
        "[retention] storage rule: 1 project(s) failed "
        "(RuntimeError), tried again at the next sweep"]


# ── two sweeps at once, and an export or an edit in between ──────────


def test_two_sweeps_at_the_same_time(both_stores, clock):
    """Two processes (a leader that was replaced, a second replica): each
    project is taken once, by one of them."""
    made = clock.now
    kept = [export(analysed().id).id for _ in range(3)]
    gone = [analysed().id for _ in range(3)]
    clock.set(made + EDIT + GRACE)
    at_once = threading.Barrier(2)
    real = store.storage_candidates

    def listed(before):
        out = real(before)
        at_once.wait(10)        # both hold the same list now
        return out
    results: list = []
    impl = jobs._open_store()
    impl.storage_candidates = listed
    try:
        threads = [threading.Thread(
            target=lambda: results.append(M.sweep_storage()))
            for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
    finally:
        del impl.storage_candidates
    assert len(results) == 2
    total = {k: [sum(r[k][i] for r in results) for i in (0, 1)]
             for k in NOTHING}
    assert total == counted(never_exported=(3, 3 * EDIT_BYTES),
                            editing_over=(3, 3 * EDIT_BYTES))
    M.run_media_gc()
    for job_id in kept:
        assert files_of(job_id) == export_files()
        assert store.get(job_id).edit_ended_at == clock.now
    for job_id in gone:
        assert store.get(job_id) is None and files_of(job_id) == {}


@pytest.mark.parametrize("exported", [True, False])
def test_an_export_that_starts_while_the_sweep_runs(both_stores, clock,
                                                    monkeypatch, exported):
    """The sweep has the project on its list, the export starts, the
    sweep comes to it: left alone, whole, until the export is done."""
    made = clock.now
    job = analysed()
    if exported:
        export(job.id)
        reopen(job.id)
    clock.set(made + EDIT + GRACE)
    due = M._storage_due
    said: list = []

    def then_it_starts(j, now):
        said.append(due(j, now))
        if len(said) == 1:
            store.update_if(job.id, "awaiting_review", status="processing")
        return said[-1]
    was = files_of(job.id)
    with monkeypatch.context() as m:
        m.setattr(M, "_storage_due", then_it_starts)
        assert M.sweep_storage() == NOTHING
    # Due on the list, not any more when it was asked under the row's lock.
    assert said == ["editing_over" if exported else "never_exported", None]
    assert files_of(job.id) == was and store.gc_all() == []
    assert store.get(job.id).status == "processing"
    assert store.get(job.id).mezz_key
    export(job.id)
    assert M.sweep_storage()["editing_over"][0] == 1
    clock.forward(days=1)
    M.run_media_gc()        # (the export it replaced, a day after)
    assert files_of(job.id) == export_files(gen=2 if exported else 1)


@pytest.mark.parametrize("path,body", [
    ("reopen", None), ("render", {"client": "v2", "source": "stored"}),
    ("edit-segments", {"segments": [{"start": 0, "end": 1}]}),
    ("phrases", {"phrases": []}), ("recompute-scenes", {"events": []}),
    ("doc", {"base_rev": 0, "rev": 1, "format": {"aspect": "16:9"}})])
def test_the_sweep_ends_editing_under_a_request(both_stores, client, clock,
                                                monkeypatch, path, body):
    """The request has read the project as editable, the sweep ends its
    editing, the request goes on to write: 410, nothing is written."""
    job, made = _exported(clock)
    if path != "reopen":
        reopen(job.id)
    real = M.get_owned_job
    swept: list = []

    def read_then_swept(*args):
        got = real(*args)
        if not swept:
            swept.append(1)
            clock.set(made + EDIT + GRACE)
            swept.append(M.sweep_storage())
            clock.set(made + EDIT - 1)      # (the request's own checks pass)
        return got
    monkeypatch.setattr(M, "get_owned_job", read_then_swept)
    monkeypatch.setattr(M, "_run_render", lambda *a: swept.append("ran"))
    send = client.patch if path == "doc" else client.post
    r = send(f"/jobs/{job.id}/{path}", json=body)
    assert (r.status_code, r.json()["code"]) == (410, "media_expired"), r.text
    assert swept[1] == counted(editing_over=(1, EDIT_BYTES))
    got = store.get(job.id)
    assert (got.status, got.render_gen, got.doc, got.edited_phrases) == (
        "done", 1, None, None)
    assert got.segments == job.segments and "ran" not in swept
    assert files_of(job.id) == export_files()


# ── files that are stored late ───────────────────────────────────────


def _end(job_id: str, clock) -> None:
    """Editing ends now, whatever the clock says."""
    was = clock.now
    clock.set(store.get(job_id).storage_dates().edit_until + GRACE)
    assert M.sweep_storage()["editing_over"][0] == 1
    clock.set(was)


def test_a_preview_built_over_the_end(clock, monkeypatch):
    job, _made = _exported(clock)
    reopen(job.id)

    def cut(source, segments, out, *effects):
        _end(job.id, clock)
        Path(out).write_bytes(b"late")
    monkeypatch.setattr(pipeline, "_ffmpeg_cuts_preview", cut)
    with pytest.raises(M.PreviewMoved):
        M._rebuild_preview(job.id, None, [(0.0, 1.0)])
    M._note_preview_failure(job.id, "job_changed", None)
    assert store.get(job.id).preview_error is None
    M.run_media_gc()
    assert files_of(job.id) == export_files()


def test_a_filmstrip_made_over_the_end(clock, monkeypatch):
    job, _made = _exported(clock)
    store.update(job.id, filmstrip_key=None, filmstrip_meta=None)

    def make(source, out, duration):
        _end(job.id, clock)
        Path(out).write_bytes(b"late")
        return {"n": 1, "interval": 1.0, "tileW": 50, "tileH": 90}
    monkeypatch.setattr(pipeline, "make_filmstrip", make)
    assert M._filmstrip_lazy(job.id) is False
    M.run_media_gc()
    assert files_of(job.id) == export_files()


def test_a_font_refreshed_over_the_end(clock, monkeypatch, tmp_path):
    job, _made = _exported(clock)
    monkeypatch.setattr(font_subset, "font_for", lambda lang: FONT)

    def make(font_id, text, ws):
        _end(job.id, clock)
        out = {}
        for kind in ("woff2", "ttf", "json"):
            f = tmp_path / f"{FONT}.89abcdef.{kind}"
            f.write_bytes(b"late")
            out[kind] = str(f)
        return {"family": "f", "rev": "89abcdef", "chars": "x", "missing": "",
                "files": out}
    monkeypatch.setattr(font_subset, "make", make)
    got = font_subset.refresh(store, job.id, store.get(job.id), "晴",
                              tmp_path / "ws")
    assert got == {} == store.get(job.id).font_subsets
    # Nobody's files now: the GC's second look at the project takes them.
    ended = store.get(job.id).edit_ended_at
    clock.set(ended + M._late_write_gc_delay_s() - 1)
    M.run_media_gc()
    assert len(files_of(job.id)) == len(export_files()) + 3
    clock.forward(1)
    M.run_media_gc()
    assert files_of(job.id) == export_files()


def test_a_cached_recording_goes_too(clock):
    """The editor's proxy cache holds a copy of the recording on this box:
    it goes with it, and one fetched over the end at the next sweep."""
    job, made = _exported(clock)
    cached = M._proxy_cache_dir() / f"{job.id}.mp4"
    cached.parent.mkdir(parents=True, exist_ok=True)
    cached.write_bytes(b"copy")
    clock.set(made + EDIT + GRACE)
    M.sweep_storage()
    assert not cached.exists()
    cached.write_bytes(b"copy")
    M.sweep_storage()
    assert not cached.exists()


@pytest.mark.local_media_only
@pytest.mark.parametrize("legacy", [True, False])
def test_a_backfill_that_uploads_over_the_end(r2, clock, monkeypatch, legacy):
    """The recording is on its way to R2 when editing ends: the backfill
    can't put it back on the project, and its copy goes as well."""
    monkeypatch.delenv("CLEO_MEDIA_BACKEND")
    if legacy:
        job, d, _up = _legacy(clock)
        store.update(job.id, input_path=None, updated_at=clock.now)
    else:
        job, _made = _exported(clock)
    real = media.put_file

    def put_file(path, key, **kw):
        if key.endswith("proxy.mp4") and store.get(job.id).edit_ended_at is None:
            _end(job.id, clock)
            assert "mezz.mp4" in files_of(job.id, "r2") or not legacy
        return real(path, key, **kw) if Path(path).exists() else 0
    monkeypatch.setattr(media, "put_file", put_file)
    r2_backfill.backfill_job(store.get(job.id))
    got = store.get(job.id)
    assert (got.mezz_key, got.proxy_key, got.status) == (None, None, "done")
    monkeypatch.setattr(media, "put_file", real)
    # The next run moves the finished video alone.
    assert r2_backfill.run(echo=lambda line: None)["failed"] == 0
    clock.forward(days=2)
    M.run_media_gc()
    got = store.get(job.id)
    assert got.media_store == "r2" and got.edit_ended_at
    assert set(files_of(job.id)) == {
        "r1/primary.mp4", "r1/1x1.mp4", "r1/hook_1.mp4", "r1/thumb.jpg"}


# ── the GC's order for the working files ─────────────────────────────


def test_the_order_deletes_only_what_the_project_let_go(clock):
    """The row decides when the GC gets to it, not the order: a project
    that is (again) open for editing — its database was restored from
    before the end — loses nothing."""
    job, _made = _exported(clock)
    entry = media.edit_entry(job.id)
    store.gc_add([entry])
    assert M.run_media_gc() == 1 and store.gc_all() == []
    assert files_of(job.id) == {**EDIT_FILES, **export_files()}


def test_the_order_of_a_project_deleted_meanwhile(clock):
    job, _made = _exported(clock)
    store.gc_add([media.edit_entry(job.id)])
    store.delete(job.id)
    assert M.run_media_gc() == 1
    # (its exports are its delete's)
    assert files_of(job.id) == export_files()


def test_the_order_is_no_ordinary_prefix():
    entry = media.edit_entry("0123456789ab")
    assert entry == "jobs/0123456789ab/edit/" and media.gc_entry_ok(entry)
    assert media.edit_entry_job(entry) == "0123456789ab"
    for other in ("jobs/0123456789ab/", "jobs/0123456789ab/r1/",
                  "jobs/x/edit/", "jobs/0123456789ab/edit/x"):
        assert media.edit_entry_job(other) is None
    # Not without asking the project what it still points to.
    for delete in (media.delete_any, media.delete_prefix):
        with pytest.raises(ValueError):
            delete(entry)


def test_a_row_that_cant_be_read_keeps_its_files(clock, monkeypatch):
    job, _made = _exported(clock)
    store.gc_add([media.edit_entry(job.id)])
    impl = jobs._open_store()
    monkeypatch.setattr(impl, "get", lambda job_id: None)
    assert M.run_media_gc() == 0
    assert store.gc_all()[0]["attempts"] == 1
    assert files_of(job.id) == {**EDIT_FILES, **export_files()}


def test_the_change_and_its_order_are_one_step(both_stores):
    """store.end_editing: both or neither; store.delete(check=): asked on
    the stored row, nothing deleted or queued on a no."""
    job = store.create(None, {})
    p = f"jobs/{job.id}/"
    assert store.end_editing(job.id, lambda cur: None, [p]) is None
    assert store.end_editing("0123456789ab", lambda cur: {"title": "x"},
                             [p]) is None
    assert store.gc_all() == []
    assert store.end_editing(job.id, lambda cur: {"title": "x"},
                             [p, "jobs/"]) == {"title": "x"}
    [row] = store.gc_all()
    assert (row["prefix"], row["store"]) == (p, None)
    store.gc_done(p)
    asked = []
    assert store.delete(job.id, gc=[p], check=lambda cur: asked.append(
        cur.title)) is False
    assert asked == ["x"] and store.get(job.id) and store.gc_all() == []
    assert store.delete("0123456789ab", check=lambda cur: True) is False
    assert store.delete(job.id, gc=[p], check=lambda cur: True) is True
    assert store.get(job.id) is None
    assert [r["prefix"] for r in store.gc_all()] == [p]


def test_a_failing_order_takes_the_change_back(both_stores, monkeypatch):
    job = store.create(None, {})
    impl = jobs._open_store()

    def broken(*a, **k):
        raise RuntimeError("disk full")
    monkeypatch.setattr(impl, "_gc_insert", broken)
    with pytest.raises(RuntimeError):
        store.end_editing(job.id, lambda cur: {"title": "x"},
                          [f"jobs/{job.id}/"])
    monkeypatch.undo()
    assert impl.get(job.id).title is None


# ── the other ways out ───────────────────────────────────────────────


@pytest.fixture
def orphan_sweep(monkeypatch):
    """Run it, on a store that is this database's; the prefixes it queued
    (in R2 the other tests' leftovers are among them: no row, no owner)."""
    def _run(now: float | None = None) -> set[str]:
        for one in media.gc_stores(None):
            media.write_owner(one, M._media_owner_id())
        was = {r["prefix"] for r in store.gc_all()}
        M.sweep_media_orphans(now)
        return {r["prefix"] for r in store.gc_all()} - was
    monkeypatch.setattr(M, "_orphan_max", lambda: 10_000)
    return _run


def test_the_orphan_sweep_knows_the_finished_project(clock, orphan_sweep):
    job, made = _exported(clock)
    clock.set(made + EDIT + GRACE)
    M.sweep_storage()
    orphan = "abcdefabcdef"
    put(orphan, {"mezz.mp4": 5}, media.backend())
    queued = orphan_sweep(now=clock.now + 60 * DAY)
    assert f"jobs/{orphan}/" in queued and f"jobs/{job.id}/" not in queued
    M.run_media_gc()
    assert files_of(orphan) == {}
    assert files_of(job.id) == export_files()


def test_the_orphan_sweep_finds_a_recording_left_behind(clock, orphan_sweep):
    """A file stored after the GC's last look, its order lost: the weekly
    sweep gives the order again. A project open for editing keeps its
    files."""
    job, made = _exported(clock)
    clock.set(made + EDIT + GRACE)
    M.sweep_storage()
    clock.forward(days=1)
    M.run_media_gc()
    assert store.gc_all() == []
    editable = analysed()
    put(job.id, {"mezz.mp4": 5, "preview/v9.mp4": 6}, media.backend())
    queued = orphan_sweep()
    assert media.edit_entry(job.id) in queued
    assert media.edit_entry(editable.id) not in queued
    M.run_media_gc()
    assert files_of(job.id) == export_files()
    assert files_of(editable.id) == EDIT_FILES


def test_deleting_a_finished_project_by_hand(client, clock):
    job, made = _exported(clock)
    clock.set(made + EDIT + GRACE)
    M.sweep_storage()
    assert client.delete(f"/jobs/{job.id}").status_code == 200
    assert store.get(job.id) is None and files_of(job.id) == {}
    clock.forward(days=2)
    M.run_media_gc()
    assert store.gc_all() == [] and files_of(job.id) == {}


def test_deleting_the_account(clock):
    job, made = _exported(clock, owner="user_a")
    clock.set(made + EDIT + GRACE)
    M.sweep_storage()
    fresh = analysed(owner="user_a")
    assert M.delete_user_media("user_a")["jobs"] == 2
    assert store.list_by_owner("user_a") == []
    assert files_of(job.id) == files_of(fresh.id) == {}


def test_switched_off_after_the_end(client, clock, monkeypatch):
    """The plan rule again: the finished video still has its 90 days, and
    the project can't be opened: its recording is gone."""
    job, made = _exported(clock)
    clock.set(made + EDIT + GRACE)
    M.sweep_storage()
    monkeypatch.setenv("CLEO_STORAGE_RULE", "off")
    r = client.post(f"/jobs/{job.id}/reopen")
    assert (r.status_code, r.json()["code"]) == (410, "media_expired")
    # … also after a change, which starts the plan's days anew for others.
    client.patch(f"/jobs/{job.id}", json={"title": "Neu"})
    body = client.get(f"/jobs/{job.id}").json()
    assert body["expires_at"] == made + 3 * DAY + KEEP
    assert store.get(job.id).storage_dates().edit_until == made + EDIT
    clock.set(made + 3 * DAY + KEEP + GRACE - 1)
    assert M.purge_expired_jobs() == 0 and files_of(job.id) == export_files()
    clock.forward(2)
    assert M.purge_expired_jobs() == 1
    assert store.get(job.id) is None and files_of(job.id) == {}


# ── what it costs ────────────────────────────────────────────────────


def _storage_usd(client, monkeypatch, job_id: str) -> tuple[float, dict]:
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    body = client.get("/admin/costs",
                      headers={"X-Admin-Token": "s3cret"}).json()
    [row] = [r for r in body["rows"] if r["job_id"] == job_id]
    return row["usd"]["usd_storage"], row


def test_storage_costs_follow_the_rule(client, clock, monkeypatch):
    """The recording for the edit days, the finished video for its days,
    before and after the end; a video never exported for the edit days."""
    GB = 10**9
    rate = M.costs.RATES["r2_gb_month" if media.is_r2()
                         else "railway_volume_gb_month"]
    made = clock.now
    job = analysed(files=False, costs={"usd_total": 0.1})
    p = f"jobs/{job.id}/"
    store.update(job.id, media_bytes={p + "mezz.mp4": 3 * GB,
                                      p + "proxy.mp4": 1 * GB})
    usd, _row_ = _storage_usd(client, monkeypatch, job.id)
    assert usd == pytest.approx(4 * rate)
    export(job.id)
    cur = store.get(job.id)
    store.update(job.id, media_bytes={
        k: v for k, v in cur.media_bytes.items() if "/r1/" not in k} | {
        p + "r1/primary.mp4": 2 * GB})
    usd, was = _storage_usd(client, monkeypatch, job.id)
    assert usd == pytest.approx(4 * rate + 2 * rate * 3)
    clock.set(made + EDIT + GRACE)
    M.sweep_storage()
    after, row = _storage_usd(client, monkeypatch, job.id)
    assert after == pytest.approx(usd)
    # (what was sent is sent, whatever is stored now)
    assert row["usd"]["usd_egress_est"] == was["usd"]["usd_egress_est"]
    assert row["storage_mb"] == 2000.0      # (what is stored now)
    # Off: everything for the plan's days, as before.
    monkeypatch.setenv("CLEO_STORAGE_RULE", "off")
    other = analysed(files=False, costs={"usd_total": 0.1})
    store.update(other.id, media_bytes={"x": 3 * GB})
    usd, _row_ = _storage_usd(client, monkeypatch, other.id)
    assert usd == pytest.approx(3 * rate * 14 / 30, abs=1e-5)


# ── both rules side by side: what the switch costs nobody ────────────


def test_a_real_sweep_without_a_test_clock(monkeypatch):
    """(time.time() as it is, `now` handed in: the hours are the sweep's
    own.)"""
    job = export(analysed().id)
    due = job.storage_dates().edit_until + GRACE
    assert M.sweep_storage(now=due - 5) == NOTHING
    assert M.sweep_storage(now=due + 5)["editing_over"][0] == 1
    assert files_of(job.id) == export_files()
    assert time.time() < due
