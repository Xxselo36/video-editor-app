"""The storage rule (CLEO_STORAGE_RULE, backend/jobs.py storage_dates): a
project can be edited for 30 days after its upload, its finished video
stays 90 days after the last successful export. Here: the switch, the two
dates and what moves them, what a project from before the switch keeps,
the answers that carry the dates (GET /jobs/{id}, the status rows, the
list, /config, the plans) and the 410 of reopening and exporting. What
the sweep does with the dates: test_storage_sweep.py."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

import backend.main as M
from backend import exports, jobs, pipeline
from backend.jobs import store
from conftest import pg_server_or_skip
from storage_project import analysed, export, fail_export, reopen

DAY = 86400.0
# 30 and 90 days, and the hour that a night has too many when the clocks go
# back (jobs.CLOCKS_GO_BACK_S).
EDIT, KEEP = 30 * DAY + 3600, 90 * DAY + 3600
RULES = ("report", "on")
# As it is in the code: conftest's clean_state sets it for the tests.
LIVE_DEFAULT = jobs.STORAGE_RULE_DEFAULT

# The projects are made by hand: a queue's leader would settle one that is
# processing without a task.
pytestmark = pytest.mark.no_task_leader


@pytest.fixture
def rule(monkeypatch):
    """rule("on"): CLEO_STORAGE_RULE from now on."""
    def _set(value: str) -> None:
        monkeypatch.setenv("CLEO_STORAGE_RULE", value)
    return _set


@pytest.fixture(params=["active", "postgres"])
def both_stores(request, monkeypatch):
    """`store` on the suite's database, and on a Postgres one of its own
    (skipped without pgserver)."""
    if request.param == "active":
        yield
        return
    pg = pytest.importorskip("backend.pg")
    database = pg.Database(pg_server_or_skip().fresh(), max_size=4)
    database.apply_schema()
    monkeypatch.setattr(jobs, "_store_impl", pg.PgJobStore(database))
    try:
        yield
    finally:
        database.close()


def _dates(job_id: str) -> tuple[float | None, float | None, float | None]:
    return tuple(store.get(job_id).storage_dates())


# ── the switch and its days ──────────────────────────────────────────


@pytest.mark.parametrize("value,rule_is", [
    (None, "off"), ("", "off"), ("off", "off"), (" OFF ", "off"),
    ("report", "report"), ("on", "on"), (" On ", "on"),
    # Anything else: the dates hold, nothing is deleted.
    ("onn", "report"), ("1", "report"), ("0", "report"), ("true", "report"),
    ("false", "report"), ("delete", "report")])
def test_the_switch(monkeypatch, value, rule_is):
    if value is not None:
        monkeypatch.setenv("CLEO_STORAGE_RULE", value)
    assert jobs.storage_rule() == rule_is


def test_what_holds_in_production_while_nothing_is_set(monkeypatch):
    """Each step of switching the rule on (DEPLOY.md 14.1) is one word in
    backend/jobs.py and here."""
    monkeypatch.setattr(jobs, "STORAGE_RULE_DEFAULT", LIVE_DEFAULT)
    assert jobs.storage_rule() == "on"
    monkeypatch.setenv("CLEO_STORAGE_RULE", "report")
    assert jobs.storage_rule() == "report"


def test_no_deletion_at_all_stays_no_deletion_at_all(monkeypatch, rule, clock):
    """CLEO_RETENTION_DAYS=0 stops every deletion, the storage rule's too:
    no project has a date then."""
    rule("on")
    made_before = export(analysed(files=False).id, files=False)
    monkeypatch.setenv("CLEO_RETENTION_DAYS", "0")
    assert jobs.storage_rule() == "off"
    assert _dates(made_before.id) == (None, None, None)
    clock.forward(days=1000)
    assert M.sweep_storage() is None and M.purge_expired_jobs() == 0


@pytest.mark.parametrize("value,days", [
    (None, 30.0), ("", 30.0), ("45", 45.0), (" 7.5 ", 7.5),
    # A slip must not delete everything at the next sweep.
    ("0", 30.0), ("-3", 30.0), ("soon", 30.0), ("nan", 30.0), ("inf", 30.0)])
def test_days_from_the_environment(monkeypatch, value, days):
    assert (jobs.edit_days(), jobs.keep_days()) == (30.0, 90.0)
    if value is not None:
        monkeypatch.setenv("CLEO_EDIT_DAYS", value)
        monkeypatch.setenv("CLEO_KEEP_DAYS", value)
    assert jobs.edit_days() == days
    assert jobs.keep_days() == (90.0 if days == 30.0 else days)


# ── the two dates ────────────────────────────────────────────────────


@pytest.mark.parametrize("mode", RULES)
def test_dates_of_a_new_project(both_stores, rule, clock, mode):
    """Never exported: one date, 30 days after the upload, whatever is
    changed meanwhile."""
    rule(mode)
    made = clock.now
    job = analysed(files=False)
    assert _dates(job.id) == (made + EDIT, None, made + EDIT)
    for change in ({"title": "Neuer Name"}, {"segments": [(0.0, 3.0)]},
                   {"edited_phrases": []}):
        clock.forward(days=3)
        store.update(job.id, **change)
        assert store.get(job.id).updated_at == clock.now
        assert _dates(job.id) == (made + EDIT, None, made + EDIT)


@pytest.mark.parametrize("plan", ["starter", "pro", "studio"])
def test_the_rule_is_the_same_for_every_plan(rule, clock, plan):
    rule("on")
    job = export(analysed(plan=plan, files=False).id, files=False)
    assert _dates(job.id) == (clock.now + EDIT, clock.now + KEEP,
                              clock.now + KEEP)


def test_every_successful_export_moves_the_videos_date(both_stores, rule,
                                                       clock):
    """One export, three exports; reopening, an edit and a failed export
    move nothing."""
    rule("on")
    made = clock.now
    job = analysed(files=False)
    edit = made + EDIT
    for wait in (0, 5, 20):
        clock.set(made + wait * DAY)
        export(job.id, files=False)
        last = clock.now
        assert _dates(job.id) == (edit, last + KEEP, last + KEEP)
        clock.forward(days=1)
        reopen(job.id)
        store.update(job.id, segments=[(0.0, 2.0)])
        assert _dates(job.id) == (edit, last + KEEP, last + KEEP)
        clock.forward(3600)
        fail_export(job.id)
        assert _dates(job.id) == (edit, last + KEEP, last + KEEP)
    assert store.get(job.id).renders_ok == 3


def test_an_instant_export_counts(client, rule, clock, monkeypatch):
    """The finished speculative render taken as the export (POST /render
    of the untouched project)."""
    rule("on")
    monkeypatch.setattr(exports, "spec_ready", lambda job, style: True)
    job = analysed(files=False)
    p = f"jobs/{job.id}/r1/"
    store.update(job.id, spec={
        "gen": 1, "status": "done", "units": ["u"],
        "output_keys": {"primary": p + "primary.mp4"},
        "thumb_key": p + "thumb.jpg", "media_bytes": {}})
    clock.forward(days=2)
    assert M._promote_spec(job.id, "u", None, M._ExportRules(None))
    assert store.get(job.id).exported_at == clock.now
    assert _dates(job.id)[1] == clock.now + KEEP


def test_a_failed_analysis_has_the_uploads_date(rule, clock):
    rule("on")
    made = clock.now
    job = store.create(None, {})
    clock.forward(120)
    store.update(job.id, status="error", error="No speech detected",
                 error_code="no_speech")
    assert _dates(job.id) == (made + EDIT, None, made + EDIT)


def test_other_days(rule, clock, monkeypatch):
    """CLEO_EDIT_DAYS / CLEO_KEEP_DAYS. Shorter days for the video than
    for editing: it stays as long as the project can be edited."""
    rule("on")
    monkeypatch.setenv("CLEO_EDIT_DAYS", "10")
    monkeypatch.setenv("CLEO_KEEP_DAYS", "20")
    made = clock.now
    job = export(analysed(files=False).id, files=False)
    ten, twenty = made + 10 * DAY + 3600, made + 20 * DAY + 3600
    assert _dates(job.id) == (ten, twenty, twenty)
    monkeypatch.setenv("CLEO_KEEP_DAYS", "3")
    assert _dates(job.id) == (ten, ten, ten)


def test_nothing_expires_while_cleo_works_on_it(client, rule, clock):
    """An export that runs over the date: the whole project has no date
    until it is done (the web shows a project past its expires_at as
    gone)."""
    rule("on")
    made = clock.now
    job = analysed(files=False)
    store.update(job.id, status="processing")
    assert _dates(job.id) == (made + EDIT, None, made + EDIT)
    clock.set(made + EDIT)
    assert _dates(job.id) == (made + EDIT, None, None)
    [row] = client.get(f"/jobs/status?ids={job.id}").json()["jobs"]
    assert (row["edit_until"], row["expires_at"]) == (made + EDIT, None)
    export(job.id, files=False)
    assert _dates(job.id)[1:] == (made + EDIT + KEEP, made + EDIT + KEEP)


# ── across the year's end and the clock change ───────────────────────

BERLIN = ZoneInfo("Europe/Berlin")


@pytest.mark.parametrize("made,edit,keep", [
    # over the year's end
    ("2026-12-19 18:30", "2027-01-18 19:30", "2027-03-19 19:30"),
    # over the clock change in spring (28 March 2027): 30 times 24 hours
    # and one
    ("2027-03-10 12:00", "2027-04-09 14:00", "2027-06-08 14:00"),
    # … and in autumn (31 October 2027): the 14th of November is 30 days
    # later, not the 13th
    ("2027-10-15 00:30", "2027-11-14 00:30", "2028-01-13 00:30"),
    # over 29 February
    ("2028-02-10 08:00", "2028-03-11 09:00", "2028-05-10 10:00"),
])
def test_dates_in_local_time(rule, clock, made, edit, keep):
    rule("on")

    def local(text: str) -> float:
        return datetime.fromisoformat(text).replace(tzinfo=BERLIN).timestamp()
    clock.set(local(made))
    job = export(analysed(files=False).id, files=False)
    assert _dates(job.id) == (local(edit), local(keep), local(keep))


@pytest.mark.parametrize("zone", [
    "Etc/GMT+12", "America/Los_Angeles", "America/New_York", "UTC",
    "Europe/Berlin", "Australia/Lord_Howe", "Pacific/Chatham",
    "Pacific/Kiritimati"])
def test_the_grace_covers_the_shown_day_everywhere(zone):
    """A date is shown as a day; nothing goes before that day is over
    where the customer lives: whatever the hour, the zone and the clock
    change in between, the sweep's time comes after its midnight."""
    tz = ZoneInfo(zone)
    start = datetime(2027, 1, 1, tzinfo=timezone.utc)
    for hours in range(0, 366 * 24, 5):
        until = start + timedelta(hours=hours)
        shown = until.astimezone(tz).date()
        midnight = datetime.combine(shown + timedelta(days=1),
                                    datetime.min.time(), tzinfo=tz)
        assert until.timestamp() + jobs.STORAGE_GRACE_S >= midnight.timestamp()


# ── projects from before the switch ──────────────────────────────────


@pytest.mark.parametrize("plan,days", [("starter", 14), ("pro", 30),
                                       ("studio", 90)])
@pytest.mark.parametrize("mode", RULES)
def test_nobody_loses_time_at_the_switch(both_stores, rule, clock, plan,
                                         days, mode):
    """The later of the date promised until then (last change + the
    plan's days) and the new one, for editing and for the video."""
    made = clock.now
    old, done = analysed(plan=plan, files=False), analysed(plan=plan,
                                                           files=False)
    export(done.id, files=False)
    clock.set(made + 25 * DAY)
    for job in (old, done):
        store.update(job.id, title="Zuletzt geändert")
    promised = clock.now + days * DAY
    assert store.get(old.id).expires_at() == promised
    clock.forward(days=1)
    rule(mode)
    edit = max(made + EDIT, promised)
    keep = max(made + KEEP, promised)
    # The export's time is noted from this release on.
    assert store.get(done.id).exported_at == made
    assert _dates(old.id) == (edit, None, edit)
    assert _dates(done.id) == (edit, keep, keep)


def test_the_promise_is_the_one_of_the_switch(both_stores, rule, clock):
    """From the switch on changes start no days again: what was promised
    at the switch holds, neither more nor less."""
    made = clock.now
    job = analysed(files=False)
    clock.set(made + 25 * DAY)
    store.update(job.id, title="Zuletzt geändert")
    promised = clock.now + 14 * DAY
    rule("report")
    assert _dates(job.id)[0] == promised
    for _ in range(3):
        clock.forward(days=2)
        store.update(job.id, segments=[(0.0, 1.0 + _)])
        assert _dates(job.id) == (promised, None, promised)
    rule("on")
    export(job.id, files=False)
    assert _dates(job.id) == (promised, clock.now + KEEP,
                              clock.now + KEEP)


def test_the_first_write_after_the_switch_is_a_progress_tick(both_stores,
                                                             rule, clock):
    """patch_status (on Postgres a merge into the row, not a rewrite) of
    an export that ran while the rule was switched on."""
    made = clock.now
    job = export(analysed(files=False).id, files=False)
    clock.set(made + 25 * DAY)
    reopen(job.id)
    store.update(job.id, status="processing")
    promised = clock.now + 14 * DAY
    rule("on")
    clock.forward(60)
    assert store.patch_status(job.id, "processing", progress=40.0)
    store.update(job.id, status="awaiting_review", error_code="render_failed")
    edit, keep, _end = _dates(job.id)
    # Never less than promised; at most the minute the export ran on.
    assert promised <= edit <= promised + 60
    assert keep == made + KEEP


def test_an_export_from_before_its_time_was_noted(both_stores, rule, clock):
    """Exported by an earlier release: its last change stands in for the
    export's time (never earlier than it), and stays that."""
    job = export(analysed(files=False).id, files=False)
    store.update(job.id, exported_at=None, updated_at=clock.now)
    last_change = clock.now
    clock.forward(days=4)
    rule("on")
    assert _dates(job.id)[1] == last_change + KEEP
    clock.forward(days=4)
    store.update(job.id, title="Neu")
    assert _dates(job.id)[1] == last_change + KEEP


def test_a_plan_that_never_deletes_keeps_its_old_projects(rule, clock,
                                                          monkeypatch):
    """CLEO_RETENTION_DAYS_STUDIO=0 promised "never": the projects made
    under it stay, new ones follow the rule."""
    monkeypatch.setitem(jobs.PLAN_RETENTION_DAYS, "studio", 0.0)
    old = analysed(plan="studio", files=False)
    rule("on")
    clock.forward(days=1)
    store.update(old.id, title="Neu")
    assert _dates(old.id) == (None, None, None)
    new = analysed(plan="studio", files=False)
    assert _dates(new.id)[0] == clock.now + EDIT
    rule("off")
    assert _dates(new.id) == (None, None, None)


def test_a_legacy_project_without_dates_waits_for_its_stamp(rule, clock):
    """No upload time, no last change: no date until the sweep stamps it,
    then the full time from there."""
    job = store.create(None, {})
    store.update(job.id, status="done", created_at=0.0, updated_at=0.0)
    rule("on")
    assert _dates(job.id) == (None, None, None)
    clock.forward(days=400)
    M.sweep_storage()
    assert store.get(job.id).updated_at == clock.now
    assert _dates(job.id)[0] == clock.now + EDIT


# ── and back ─────────────────────────────────────────────────────────


def test_switched_off_again_no_date_comes_earlier(both_stores, rule, clock):
    """The variable gone (by hand or by accident): the plan rule for new
    projects, but the ones the storage rule held for keep the dates they
    were shown — also one nothing was written to since. The plan's days
    would delete a finished video after 14 instead of 90."""
    before = export(analysed(files=False).id, files=False)
    rule("report")
    under = export(analysed(files=False).id, files=False)
    M.sweep_storage()       # (the hourly sweep notes the promise of each)
    shown = {j.id: _dates(j.id) for j in (before, under)}
    clock.forward(days=1)
    rule("off")
    assert {i: _dates(i) for i in shown} == shown
    after = analysed(files=False)
    assert _dates(after.id) == (clock.now + 14 * DAY, None,
                                clock.now + 14 * DAY)
    clock.forward(days=60)
    # Only the new one is over.
    assert M.purge_expired_jobs() == 1
    assert store.get(after.id) is None
    # Theirs too, once its day is over everywhere.
    clock.set(max(d[2] for d in shown.values()) + jobs.STORAGE_GRACE_S - 1)
    assert M.purge_expired_jobs() == 0
    clock.forward(2)
    assert M.purge_expired_jobs() == 2


def test_a_change_while_it_is_off_starts_the_plans_days(both_stores, rule,
                                                        clock):
    """… and holds when the rule comes back on: nobody loses time at the
    second switch either."""
    rule("on")
    made = clock.now
    job = analysed(files=False)
    clock.set(made + 28 * DAY)
    rule("off")
    store.update(job.id, title="Während der Pause geändert")
    promised = clock.now + 14 * DAY
    assert _dates(job.id) == (promised, None, promised)
    rule("on")
    clock.forward(days=1)
    store.update(job.id, title="Danach")
    assert _dates(job.id) == (promised, None, promised)


# ── the answers ──────────────────────────────────────────────────────


@pytest.fixture
def signed_in(bearer):
    """signed_in(): user_a's header with a token of the real time (what
    the JWT library checks), wherever the test's clock is."""
    def _headers() -> dict[str, str]:
        now = time.time_ns() // 10**9
        return bearer(iat=now, nbf=now, exp=now + 60)
    return _headers


def _answers(client, job_id: str, headers=None) -> list[dict]:
    """The project in every answer that carries its dates."""
    h = headers or {}
    out = [client.get(f"/jobs/{job_id}", headers=h).json()]
    [row] = client.get(f"/jobs/status?ids={job_id}", headers=h).json()["jobs"]
    out.append(row)
    if headers:
        for url in ("/jobs", "/jobs?fields=summary"):
            [listed] = [r for r in client.get(url, headers=h).json()
                        if r["id"] == job_id]
            out.append(listed)
    return out


@pytest.mark.parametrize("mode", RULES)
def test_every_answer_has_the_same_dates(client, auth_on, signed_in, rule,
                                         clock, mode):
    rule(mode)
    h = signed_in()
    job = analysed(owner="user_a", files=False)
    edit = clock.now + EDIT
    for body in _answers(client, job.id, h):
        assert (body["edit_until"], body["keep_until"],
                body["expires_at"]) == (edit, None, edit)
    clock.forward(3600)
    export(job.id, files=False)
    keep = clock.now + KEEP
    for body in _answers(client, job.id, h):
        assert (body["edit_until"], body["keep_until"],
                body["expires_at"]) == (edit, keep, keep)
    # … and the actions that answer with the job.
    r = client.patch(f"/jobs/{job.id}", json={"title": "x"}, headers=h).json()
    assert (r["edit_until"], r["keep_until"]) == (edit, keep)
    r = client.post(f"/jobs/{job.id}/reopen", headers=h).json()
    assert (r["status"], r["edit_until"], r["keep_until"]) == (
        "awaiting_review", edit, keep)


def test_off_answers_as_before(client, auth_on, signed_in, clock):
    """No new field in any answer about a project, its date as ever: the
    last change + the plan's days."""
    job = export(analysed(owner="user_a", plan="pro", files=False).id,
                 files=False)
    clock.forward(days=2)
    store.update(job.id, title="x")
    for body in _answers(client, job.id, signed_in()):
        assert "edit_until" not in body and "keep_until" not in body
        assert body["expires_at"] == clock.now + 30 * DAY


def test_config_says_whether_the_rule_holds(client, rule, monkeypatch):
    assert client.get("/config").json()["storage"] is None
    for mode in RULES:
        rule(mode)
        assert client.get("/config").json()["storage"] == {
            "edit_days": 30, "keep_days": 90}
    monkeypatch.setenv("CLEO_EDIT_DAYS", "7.5")
    monkeypatch.setenv("CLEO_KEEP_DAYS", "60")
    assert client.get("/config").json()["storage"] == {
        "edit_days": 7.5, "keep_days": 60}
    rule("off")
    assert client.get("/config").json()["storage"] is None


def test_the_plans_have_the_rules_days(client, billing_on, rule):
    """GET /billing/config: 30 and 90 for every plan. retention_days
    stays for older web apps ("projects kept for N days") and is what
    holds for a project that was never exported too."""
    plans = client.get("/billing/config").json()["plans"]
    assert [(p["id"], p["retention_days"]) for p in plans] == [
        ("starter", 14), ("pro", 30), ("studio", 90)]
    assert not any("edit_days" in p or "keep_days" in p for p in plans)
    rule("on")
    plans = client.get("/billing/config").json()["plans"]
    assert [(p["id"], p["retention_days"], p["edit_days"], p["keep_days"])
            for p in plans] == [(plan, 30, 30, 90)
                                for plan in ("starter", "pro", "studio")]


# ── reopening and exporting after the 30 days ────────────────────────
#
# Until the day a screen names is over where the customer is: OPEN after
# the upload the server refuses, 26 hours after edit_until.
OPEN = EDIT + jobs.EDIT_GRACE_S


@pytest.fixture
def started(monkeypatch):
    """Renders that never start: the ids POST /render took."""
    ids: list[str] = []
    monkeypatch.setattr(M, "_run_render",
                        lambda job_id, *a: ids.append(job_id))
    monkeypatch.setattr(pipeline, "render_to_keys", lambda **kw: None)
    return ids


def _refusal(r) -> tuple[int, str]:
    return r.status_code, r.json()["code"]


@pytest.mark.parametrize("mode", RULES)
def test_reopen_until_the_day_is_over_410_from_then_on(client, rule, clock,
                                                        mode):
    rule(mode)
    made = clock.now
    job = export(analysed(files=False).id, files=False)
    clock.set(made + OPEN - 1)
    r = client.post(f"/jobs/{job.id}/reopen")
    assert (r.status_code, r.json()["status"]) == (200, "awaiting_review")
    # The date itself stays the one every screen names.
    assert r.json()["edit_until"] == made + EDIT
    # Open for editing: reopening it again answers it as it is …
    assert client.post(f"/jobs/{job.id}/reopen").status_code == 200
    clock.set(made + OPEN)
    # … until that day is over, whether it is open or finished.
    assert _refusal(client.post(f"/jobs/{job.id}/reopen")) == (
        410, "media_expired")
    store.update(job.id, status="done")
    assert _refusal(client.post(f"/jobs/{job.id}/reopen")) == (
        410, "media_expired")
    assert store.get(job.id).status == "done"


@pytest.mark.wp1_only("the render thread is stubbed")
@pytest.mark.parametrize("mode", RULES)
def test_export_until_the_day_is_over_410_from_then_on(client, rule, clock,
                                                       started, mode):
    rule(mode)
    made = clock.now
    body = {"client": "v2", "source": "stored"}
    in_time, late = analysed(files=False), analysed(files=False)
    clock.set(made + OPEN - 1)
    assert client.post(f"/jobs/{in_time.id}/render",
                       json=body).status_code == 200
    clock.set(made + OPEN)
    assert _refusal(client.post(f"/jobs/{late.id}/render", json=body)) == (
        410, "media_expired")
    assert started == [in_time.id]
    assert store.get(late.id).status == "awaiting_review"
    # Running: busy, as ever; it is left alone until it is done.
    assert _refusal(client.post(f"/jobs/{in_time.id}/render", json=body)) == (
        409, "not_in_review")
    assert _refusal(client.post(f"/jobs/{in_time.id}/reopen")) == (409, "busy")


@pytest.mark.wp1_only("the render thread is stubbed")
@pytest.mark.parametrize("mode", RULES)
def test_an_export_that_broke_off_may_start_again(client, rule, clock,
                                                  started, mode):
    """Begun in time, ended without a video (a restart of ours): it starts
    again until the sweep comes, 36 hours after the date. Only that one:
    not a project nobody exported in time, nor one whose export succeeded
    since."""
    rule(mode)
    made = clock.now
    body = {"client": "v2", "source": "stored"}

    def post(job):
        return client.post(f"/jobs/{job.id}/render", json=body)

    def breaks_off(job):
        store.update(job.id, status="awaiting_review",
                     error="container_restart",
                     error_code="container_restart")
    job, late = analysed(files=False), analysed(files=False)
    clock.set(made + OPEN - 60)
    assert post(job).status_code == 200
    breaks_off(job)
    for hour in (27, 35):
        clock.set(made + EDIT + hour * 3600)
        assert post(job).status_code == 200, hour
        breaks_off(job)
        breaks_off(late)        # an error, but no export in time
        assert _refusal(post(late)) == (410, "media_expired")
    # The last one succeeded: finished, and over.
    done = export(job.id, files=False)
    reopen(done.id)
    assert _refusal(post(job)) == (410, "media_expired")


def test_the_day_is_over_everywhere_before_the_server_refuses():
    """edit_until just after midnight on the day the clocks go back (25
    hours long): the last minute of that day is still in time, and the
    sweep comes after the last refusal."""
    assert 25 * 3600 < jobs.EDIT_GRACE_S < jobs.STORAGE_GRACE_S


def test_an_open_editor_saves_until_the_end(client, rule, clock):
    """Between the last day and the sweep an edit is still stored (the
    web's autosave of an open tab): only a new export and reopening are
    over."""
    rule("on")
    job = analysed(files=False)
    clock.forward(days=31, seconds=3 * 3600)
    r = client.patch(f"/jobs/{job.id}/doc", json={
        "base_rev": 0, "rev": 1, "format": {"aspect": "16:9"}})
    assert (r.status_code, r.json()) == (200, {"rev": 1})
    assert store.get(job.id).doc["format"]["aspect"] == "16:9"


def test_the_other_refusals_stay(client, rule, clock):
    """A failed analysis was never editable, a source that is missing
    before the date is that."""
    rule("on")
    failed = store.create(None, {})
    store.update(failed.id, status="error")
    assert _refusal(client.post(f"/jobs/{failed.id}/reopen")) == (
        409, "not_editable")
    gone = export(analysed(files=False).id, files=False)
    store.update(gone.id, mezz_key=None)
    assert _refusal(client.post(f"/jobs/{gone.id}/reopen")) == (
        409, "media_unavailable")
    clock.forward(days=32)
    assert _refusal(client.post(f"/jobs/{failed.id}/reopen")) == (
        409, "not_editable")


@pytest.mark.wp1_only("the render thread is stubbed")
def test_off_reopens_and_exports_as_before(client, clock, started):
    """The plan rule: reopening a finished project ends with its one date,
    exporting an open one never does (the sweep takes it)."""
    job = export(analysed(files=False).id, files=False)
    open_ = analysed(files=False)
    clock.forward(days=14, seconds=1)
    assert _refusal(client.post(f"/jobs/{job.id}/reopen")) == (
        410, "media_expired")
    assert client.post(f"/jobs/{open_.id}/reopen").status_code == 200
    assert client.post(f"/jobs/{open_.id}/render", json={
        "client": "v2", "source": "stored"}).status_code == 200
    assert started == [open_.id]


def test_a_real_clock_moves_the_dates_too(rule):
    """(Without the fixture: the stores read time.time() themselves.)"""
    rule("on")
    t0 = time.time()
    job = analysed(files=False)
    edit, keep, end = _dates(job.id)
    assert t0 + EDIT <= edit == end <= time.time() + EDIT
    assert keep is None
