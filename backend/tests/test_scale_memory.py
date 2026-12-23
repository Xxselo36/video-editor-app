"""How much memory and disk the API needs doesn't grow with the projects.

A finished project is about 2 MB of Python objects once it is read
(measured Dec 2026: 1,000 of them 2.2 GB). The start, the hour and the
owner's pages used to read all of them at once: from about 3,700 projects
on, the container (8 GB) died while it started, and again at every
restart. So whatever goes through all projects, or all of a status, holds
a few at a time (store.each, store.scan) or asks for ids. Runs on the
suite's database: SQLite, or Postgres with CLEO_TEST_DB=postgres.

And the disk: the cache of editor proxies stays well below the size of the
disk it is on, makes room before it fetches, and gets out of a full disk
by itself.
"""
from __future__ import annotations

import errno
import os
import re
import time
import weakref
from pathlib import Path

import pytest

import backend.main as M
from backend import admin_api, jobs, orders, r2_backfill
from backend.auth import SERVICE_USER
from backend.jobs import store

N = 12                  # finished projects in the store
# … and how many of them may be in memory together: the one looked at, the
# next one, the row as it is written back.
AT_ONCE = 4
DAY = 86400.0


def _finished(i: int = 0, **fields) -> str:
    """A finished project as the server stores one: with its edit doc, its
    captions and its timeline. Returns its id."""
    job = store.create(None, {"style": "clean"}, owner_id="user_a",
                       plan="studio", filename=f"IMG_{i}.MOV")
    words = [{"id": f"w{n}", "text": "Wort", "s": n, "e": n + 0.5}
             for n in range(20)]
    prefix = f"jobs/{job.id}/"
    store.update(job.id, **{
        "status": "done", "doc": {"words": words}, "duration": 60.0,
        "subtitles": [{"text": "Wort", "start": 0.0, "end": 1.0}],
        "segments": [(0.0, 30.0), (35.0, 60.0)], "media_store": "r2",
        "mezz_key": prefix + "mezz.mp4",
        "output_keys": {"primary": prefix + "r1/primary.mp4"},
        "media_bytes": {prefix + "mezz.mp4": 900,
                        prefix + "r1/primary.mp4": 400},
        "costs": {"usd_total": 0.01, "usd_groq": 0.01}, "renders_ok": 1,
        **fields})
    return job.id


class _Whole:
    """The whole projects (those with an edit doc) that are in memory."""

    def __init__(self) -> None:
        self.alive: dict[int, weakref.ref] = {}
        self.most = 0           # at the same time
        self.read: list[str] = []

    def note(self, job) -> None:
        if job.doc is None:
            return
        key = id(job)
        self.alive[key] = weakref.ref(
            job, lambda _r: self.alive.pop(key, None))
        self.most = max(self.most, len(self.alive))
        self.read.append(job.id)

    def from_here(self) -> None:
        """What a test prepared doesn't count."""
        self.most = 0
        self.read.clear()


@pytest.fixture
def whole(monkeypatch):
    """Watches every project the store reads from now on."""
    seen = _Whole()
    real = jobs.job_from_dict

    def job_from_dict(d):
        job = real(d)
        seen.note(job)
        return job
    monkeypatch.setattr(jobs, "job_from_dict", job_from_dict)
    if not hasattr(store, "_conn"):
        from backend import pg
        monkeypatch.setattr(pg, "job_from_dict", job_from_dict)
    return seen


# ── the start and every hour ─────────────────────────────────────────


def test_the_start_reads_only_the_renders_a_restart_cut_off(whole):
    """The dangerous one: before the server answers, and hourly, for a
    feature that is off."""
    for i in range(N):
        _finished(i)
    _finished(97, spec={"gen": 1, "status": "done", "at": 5.0})
    old = time.time() - M._render_gc_delay_s() - 60
    cut_off = _finished(98, status="awaiting_review", render_gen=1,
                        output_keys={}, renders_ok=0,
                        spec={"gen": 1, "status": "running", "at": old})
    young = _finished(99, status="awaiting_review", render_gen=1,
                      spec={"gen": 1, "status": "running",
                            "at": time.time()})
    whole.from_here()
    M._exports_maintenance(boot=True)
    assert set(whole.read) <= {cut_off, young}
    assert store.get(cut_off).spec["status"] == "failed"
    if M.taskq.enabled():        # (at a WP1 start no render survived)
        assert store.get(young).spec["status"] == "running"
    whole.from_here()
    M._exports_maintenance()
    assert set(whole.read) <= {young}


def _hour(whole, monkeypatch):
    M._hourly()


def _plan_rule(whole, monkeypatch):
    """Idle for longer than the shortest plan's days, kept by its own."""
    monkeypatch.setenv("CLEO_STORAGE_RULE", "off")
    for job in store.list_all():
        store.update(job.id, updated_at=time.time() - 20 * DAY)
    whole.from_here()
    assert M.purge_expired_jobs() == 0
    assert len(whole.read) >= N


def _orphans(whole, monkeypatch):
    M.sweep_media_orphans()


def _backfill(whole, monkeypatch):
    from backend import storage
    monkeypatch.setattr(storage, "r2_available", lambda: True)
    assert r2_backfill.run(limit=5, echo=lambda _line: None) == {
        "jobs": 0, "bytes": 0, "failed": 0, "skipped": 0,
        "egress_usd_est": 0.0, "local_only_left": 0}


def _wp1_start(whole, monkeypatch):
    """The scans of a start without the task queue, over projects whose
    analysis or export the last restart cut off."""
    for i, job in enumerate(store.list_all()):
        store.update(job.id, **({"status": "processing"} if i % 2 else {
            "status": "error", "error": "container_restart"}))
    whole.from_here()
    M._mark_stuck()
    M._refund_interrupted()
    M._clean_interrupted()
    M._sweep_orphaned_jobs(now=time.time() + 7200)
    M._sweep_stale_claims()


@pytest.mark.parametrize("path", [_hour, _plan_rule, _orphans, _backfill,
                                  _wp1_start])
def test_what_runs_by_itself_holds_few_projects(whole, monkeypatch, path):
    for i in range(N):
        _finished(i)
    monkeypatch.setattr(M, "_backup_tick", lambda: None)
    whole.from_here()
    path(whole, monkeypatch)
    assert whole.most <= AT_ONCE


# ── one customer's request, the owner's pages ────────────────────────


def _delete_the_account(whole, client, monkeypatch):
    assert M.delete_user_media("user_a")["jobs"] == N
    assert store.job_ids() == []


def _the_contract_ended(whole, client, monkeypatch):
    monkeypatch.setattr(orders.contracts, "contract_note",
                        lambda *a, **k: {})
    assert orders._keep_projects({"user_id": "user_a", "ended_at": 5.0,
                                  "subscription_id": "sub_1"})


def _projects_page(whole, client, monkeypatch):
    rows = M._owner_jobs("user_a")
    assert len(rows) == N and rows[0].filename.startswith("IMG_")


def _the_admins_list(whole, client, monkeypatch):
    rows = client.get("/jobs", headers={"X-Admin-Token": "s3cret"}).json()
    assert [r["filename"] for r in rows] == [
        f"IMG_{i}.MOV" for i in reversed(range(N))]
    assert all(r["has_output"] and r["duration"] == 60.0 for r in rows)


def _the_costs(whole, client, monkeypatch):
    body = client.get("/admin/costs",
                      headers={"X-Admin-Token": "s3cret"}).json()
    assert (body["jobs"], body["video_minutes"]) == (N, N)
    assert {r["owner_id"] for r in body["rows"]} == {"user_a"}
    assert all(r["files_mb"] and not r["test"] for r in body["rows"])


def _the_users_page(whole, client, monkeypatch):
    assert admin_api.job_counts(["user_a", "user_b"], time.time()) == {
        "user_a": {"total": N, "running": 0, "failed_7d": 0},
        "user_b": {"total": 0, "running": 0, "failed_7d": 0}}


def _exports_under_way(whole, client, monkeypatch):
    """240 at once are possible: 40 running, 200 waiting."""
    for job in store.list_all():
        store.update(job.id, status="processing", stage="render.encode")
    whole.from_here()
    now = time.time()
    assert admin_api.jobs_block(now)["running"] == N
    assert admin_api.job_counts(["user_a"], now)["user_a"]["running"] == N
    body = admin_api.running_report(now)
    assert body["counts"] == {"analysis": 0, "render": N, "waiting": 0}


@pytest.mark.parametrize("page", [
    _delete_the_account, _the_contract_ended, _projects_page,
    _the_admins_list, _the_costs, _the_users_page, _exports_under_way])
def test_no_page_holds_all_projects(client, whole, monkeypatch, page,
                                    auth_on):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    at = time.time() - 3600
    for i in range(N):
        store.update(_finished(i), created_at=at + i)
    whole.from_here()
    page(whole, client, monkeypatch)
    assert whole.most <= AT_ONCE


def test_the_server_never_asks_for_all_projects_at_once():
    """store.list_all / list_by_status hold what they find all together:
    for the tests. (_running_renders_of asks for one account's exports;
    it may count them in the database instead.)"""
    found = []
    for path in sorted(Path(M.__file__).parent.glob("*.py")):
        inside = "?"
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"\s*(?:async )?def (\w+)", line)
            if m:
                inside = m.group(1)
            if re.search(r"\b(store|self|_store)\.(list_all|list_by_status)\(",
                         line):
                found.append(f"{path.name}:{inside}")
    assert set(found) <= {"main.py:_running_renders_of"}


# ── the store's two ways through many projects ───────────────────────


def test_each_reads_them_whole_one_by_one(whole):
    ids = [_finished(i) for i in range(4)]
    store.update(ids[1], status="error", error="container_restart")
    store.update(ids[2], status="error", error="other")
    whole.from_here()
    assert sorted(j.id for j in store.each()) == sorted(ids)
    assert whole.most <= 2
    assert {j.id for j in store.each("error")} == {ids[1], ids[2]}
    assert [j.id for j in store.each("error", error="container_restart")] \
        == [ids[1]]
    assert sorted(store.job_ids("done")) == sorted([ids[0], ids[3]])
    # What happens to them meanwhile: one is gone, one has moved on.
    seen = []
    for job in store.each("done"):
        assert job.doc["words"]
        seen.append(job.id)
        for other in {ids[0], ids[3]} - {job.id}:
            store.update(other, status="processing")
    assert len(seen) == 1
    for job in store.each("error"):
        store.delete(ids[1])
        store.delete(ids[2])
    assert list(store.each("error")) == []


def test_scan_leaves_out_what_is_big(monkeypatch):
    """All of them, over the edge of every query, without the transcript
    and the captions; an unreadable row holds up none of the others."""
    from test_wp3_rollout import _drop_row, _unreadable_row
    monkeypatch.setattr(jobs, "SCAN_ROWS", 2)
    ids = [_finished(i, render_doc={"words": [1]}, edit_ended_at=None,
                     export_captions={"units": [1]}) for i in range(5)]
    _unreadable_row("cccccccccccc")
    try:
        rows = list(store.scan())
        assert sorted(j.id for j in rows) == sorted(ids)
        for job in rows:
            assert (job.doc, job.render_doc, job.subtitles,
                    job.export_captions) == (None, None, [], None)
            assert job.segments == [(0.0, 30.0), (35.0, 60.0)]
            assert job.costs["usd_total"] == 0.01 and job.finished_keys()
        assert store.get(ids[0]).doc["words"]       # the row has it still
        for id_ in ids[1:]:
            store.delete(id_)
        assert [j.id for j in store.scan()] == [ids[0]]
        store.delete(ids[0])
        assert list(store.scan()) == []
    finally:
        _drop_row("cccccccccccc")


def test_counts_per_account():
    for i, owner in enumerate(("user_a", "user_a", "user_b", None)):
        store.update(_finished(i), owner_id=owner)
    assert store.count_by_owner(["user_a", "user_b", "user_c"]) == {
        "user_a": 2, "user_b": 1}
    assert store.count_by_owner([]) == {}


def test_the_admins_list_is_what_it_was(client, auth_on, monkeypatch):
    """Nothing the list shows comes from what scan leaves out."""
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    _finished(1, social_caption="Text", social_hashtags=["#a"],
              hook_clips=[{"key": "hook_1", "title": "T",
                           "object_key": "jobs/x/r1/hook_1.mp4"}])
    legacy = _finished(2, created_at=0.0, title="Alt")
    want = sorted((j.to_dict(admin=True) for j in store.list_all()),
                  key=lambda d: d["created_at"] or d["updated_at"],
                  reverse=True)
    for query, fields in (("", M._LIST_FIELDS),
                          ("?fields=summary", M._SUMMARY_FIELDS)):
        rows = client.get("/jobs" + query,
                          headers={"X-Admin-Token": "s3cret"}).json()
        assert rows == [{k: d.get(k) for k in fields} for d in want]
    assert legacy in {d["id"] for d in want}
    assert SERVICE_USER.is_service


# ── the disk: the cache of editor proxies ────────────────────────────


KB = 1000


class _Disk:
    """A disk of `total` bytes with `other` in use beside the proxy cache.
    Fetching a proxy (media.get_file) writes `size` bytes, and fails as a
    full disk does once they don't fit."""

    def __init__(self, monkeypatch, total: int, other: int = 0,
                 size: int = 150 * KB) -> None:
        self.total, self.other, self.size = total, other, size
        self.fetched: list[int] = []    # what the cache held each time
        self.cache = M._proxy_cache_dir()
        self.cache.mkdir(parents=True, exist_ok=True)
        real = M.shutil.disk_usage
        monkeypatch.setattr(M.shutil, "disk_usage", lambda path: real(
            path)._replace(total=self.total, used=self.used(),
                           free=max(0, self.total - self.used())))
        monkeypatch.setattr(M.media, "get_file", self.get_file)

    def held(self) -> int:
        return sum(p.stat().st_size for p in self.cache.iterdir())

    def used(self) -> int:
        return self.other + self.held()

    def get_file(self, key, path, *, store=None) -> None:
        self.fetched.append(self.held())
        room = self.total - self.used()
        Path(path).write_bytes(b"x" * min(self.size, max(0, room)))
        if room < self.size:
            raise OSError(errno.ENOSPC, "No space left on device", str(path))


def _with_proxy(size: int | None = 150 * KB):
    job = store.create(None, {}, media_store="r2")
    key = f"jobs/{job.id}/proxy.mp4"
    store.update(job.id, proxy_key=key,
                 media_bytes={key: size} if size else {})
    return store.get(job.id)


def test_the_proxy_cache_is_smaller_than_its_disk(monkeypatch):
    """The setting of the live server (5 GB on a disk of 4.8), a thousand
    times smaller: at the 33rd project it was full, and every further
    preview failed from then on."""
    monkeypatch.setenv("CLEO_PROXY_CACHE_GB", "0.005")
    disk = _Disk(monkeypatch, total=4800 * KB)
    for _ in range(40):
        job = _with_proxy()
        assert Path(M._cached_proxy(job)).stat().st_size == disk.size
    assert len(disk.fetched) == 40          # nothing was tried twice
    # 40 % of the disk, with the one being fetched: room is made first.
    assert max(disk.fetched) + disk.size <= 0.4 * disk.total
    assert disk.held() > 0.4 * disk.total - 2 * disk.size
    # GET /admin/capacity shows the limit that holds.
    assert M.limits_in_effect()["CLEO_PROXY_CACHE_GB"] == \
        pytest.approx(0.4 * disk.total / 1e9, abs=5e-4)
    disk.total = 10**12                     # on a big disk: the setting's
    assert M._proxy_cache_limit() == 5_000_000


def test_the_size_is_asked_for_where_the_project_doesnt_know_it(monkeypatch):
    disk = _Disk(monkeypatch, total=1000 * KB)
    monkeypatch.setattr(M.media, "size", lambda key, *, store: disk.size)
    for _ in range(5):
        M._cached_proxy(_with_proxy(size=None))
    assert max(disk.fetched) + disk.size <= 0.4 * disk.total


def test_a_full_disk_empties_the_cache_once(monkeypatch, capsys):
    """Something else fills the disk: the whole cache gives way (but for
    what is being read) and the fetch is tried once more."""
    disk = _Disk(monkeypatch, total=2000 * KB)
    reading, *others = [_with_proxy() for _ in range(3)]
    for job in (reading, *others):
        M._cached_proxy(job)
    disk.other = 1500 * KB                  # 50 KB left, 450 in the cache
    with M._proxy_in_use(reading.id):
        job = _with_proxy()
        assert Path(M._cached_proxy(job)).is_file()
        assert sorted(p.name for p in disk.cache.iterdir()) == sorted(
            [f"{reading.id}.mp4", f"{job.id}.mp4"])
    assert len(disk.fetched) == 5
    assert "disk full" in capsys.readouterr().out
    # Full for good: tried twice, not for ever, and nothing half is left.
    disk.other = disk.total
    with pytest.raises(OSError) as e:
        M._cached_proxy(_with_proxy())
    assert e.value.errno == errno.ENOSPC
    assert len(disk.fetched) == 7 and disk.held() == 0
    # Nothing in the cache to give way: not fetched a second time.
    with pytest.raises(OSError):
        M._cached_proxy(_with_proxy())
    assert len(disk.fetched) == 8


def test_another_failure_is_not_tried_again(monkeypatch):
    disk = _Disk(monkeypatch, total=1000 * KB)
    M._cached_proxy(_with_proxy())
    tried = []

    def refused(key, path, *, store=None):
        tried.append(key)
        raise ConnectionError("down")
    monkeypatch.setattr(M.media, "get_file", refused)
    with pytest.raises(ConnectionError):
        M._cached_proxy(_with_proxy())
    assert len(tried) == 1 and disk.held() == disk.size


def test_the_start_clears_what_a_killed_fetch_left(monkeypatch):
    cache = M._proxy_cache_dir()
    cache.mkdir(parents=True, exist_ok=True)
    before = M._PROCESS_START - 60
    # (.part.1a2B3c4D: boto3 writes beside its target, too.)
    for name, at in (("aaaaaaaaaaaa.mp4", before),
                     ("bbbbbbbbbbbb.0f0f0f0f.part", before),
                     ("bbbbbbbbbbbb.0f0f0f0f.part.1a2B3c4D", before),
                     ("cccccccccccc.1f1f1f1f.part", time.time())):
        (cache / name).write_bytes(b"x")
        os.utime(cache / name, (at, at))
    M._clean_workspaces()
    assert sorted(p.name for p in cache.iterdir()) == [
        "aaaaaaaaaaaa.mp4", "cccccccccccc.1f1f1f1f.part"]
