"""A provider that is away costs nobody a video.

Hours of a busy day in seconds: the real leader (dispatcher, finalizer,
reaper), the real worker with the code that calls Modal
(backend/executor_modal.py, backend/pipeline.py) and the real task stores.
Pretended are only the time and the world outside: Modal (a module `modal`
that takes calls or refuses them) and Groq (what an analysis on Modal comes
back with). Every test runs on both databases, each on one of its own; on
Postgres the statements' now() is the test's clock too.

What is not here: how long Modal and Groq really take to fail. The tests take
5, 60 and 130 s, the three ways a call that Modal doesn't take ends (its API
unreachable, throttled for a minute, a call never started). And nobody here
hears of a call before it ends: that Modal and Groq are at work on it is known
sooner in truth (worker.Attempt.served; test_wp4_modal_ingest.py and
test_wp4_queue.py).
"""
from __future__ import annotations

import collections
import heapq
import itertools
import sys
import time
import types

import pytest

import backend.main as M
from backend import (accounts, executor_modal, jobs, leader as task_leader,
                     pipeline, taskq, worker)
from backend.jobs import store
from conftest import R2_ENV

pytestmark = pytest.mark.no_task_leader

MIN = 60.0
HOUR = 3600.0
# An analysis of ten minutes of video, measured live (Dec 2026).
WORK_S = 162.0
EXPORT_S = 81.0


# ── the time, on both databases ──────────────────────────────────────


class Time:
    """The test's clock: time.time() here, now() in Postgres."""

    def __init__(self, clock, pg=None) -> None:
        self._clock, self._pg = clock, pg
        self.start = clock.now
        self._tell()

    def _tell(self) -> None:
        if self._pg is not None:
            self._pg.execute("UPDATE fake.clock SET t = %s",
                             (self._clock.now,))

    @property
    def now(self) -> float:
        """Seconds since the test began."""
        return self._clock.now - self.start

    def forward(self, seconds: float) -> None:
        self._clock.forward(seconds)
        self._tell()


@pytest.fixture(params=["sqlite", "postgres"])
def day(request, clock, monkeypatch, tmp_path):
    """A database of the test's own (what backend.jobs.store and
    task_store() use from here on) and its Time."""
    if request.param == "sqlite":
        monkeypatch.setenv("CLEO_JOB_DB", str(tmp_path / "jobs.db"))
        monkeypatch.setattr(jobs, "_store_impl", jobs.JobStore())
        yield Time(clock)
        return
    import psycopg
    from backend import pg
    url = request.getfixturevalue("pg_server").fresh()
    with psycopg.connect(url, autocommit=True) as c:
        # now() is looked up in fake before Postgres' own: in every
        # statement, and in the defaults of the tables made from here on.
        c.execute("CREATE SCHEMA fake")
        c.execute("CREATE TABLE fake.clock (t float8)")
        c.execute("INSERT INTO fake.clock VALUES (%s)", (clock.now,))
        c.execute("CREATE FUNCTION fake.now() RETURNS timestamptz LANGUAGE "
                  "sql STABLE AS 'SELECT to_timestamp(t) FROM fake.clock'")
        c.execute(f'ALTER DATABASE "{c.info.dbname}" SET search_path = '
                  "public, fake, pg_catalog")
    with psycopg.connect(url, autocommit=True) as c:
        database = pg.Database(url, max_size=4)
        try:
            database.apply_schema()
            monkeypatch.setattr(jobs, "_store_impl", pg.PgJobStore(database))
            yield Time(clock, c)
        finally:
            database.close()


# ── Modal and Groq ───────────────────────────────────────────────────


class ConnectionError(Exception):  # noqa: A001 (the name is the point)
    """Same class name as modal.exception.ConnectionError: Modal's API
    can't be reached, after the client's own retries."""


class ResourceExhaustedError(Exception):
    """Same class name as modal.exception.ResourceExhaustedError: a spend
    limit, a quota, or throttled for longer than MODAL_MAX_THROTTLE_WAIT."""


class ExecutionError(Exception):
    """Same class name as modal.exception.ExecutionError: the container
    is gone."""


class AtSpawn:
    """Modal doesn't take the call: spawn() raises."""

    def __init__(self, exc: BaseException) -> None:
        self.exc = exc


NEVER = "never started"

# How a call that Modal doesn't take ends, by how long that takes.
REFUSALS = {
    5: lambda: AtSpawn(ConnectionError("api.modal.com: unreachable")),
    60: lambda: AtSpawn(ResourceExhaustedError("throttled")),
    130: lambda: NEVER,
}


class FakeModal:
    """`modal`, one call at a time: `outcomes` are what the next ones come
    to, the last one from then on (AtSpawn, NEVER, an exception get()
    raises, or the call's result)."""

    def __init__(self) -> None:
        self.outcomes: list = []
        self.channel: dict = {}
        self.calls: collections.Counter = collections.Counter()
        fake = self

        class _Call:
            object_id = "fc-day"

            def __init__(self, outcome=None):
                self.outcome = outcome

            def get(self, timeout=None):
                if self.outcome == NEVER:
                    time.sleep(timeout)
                    raise TimeoutError()
                if isinstance(self.outcome, BaseException):
                    raise self.outcome
                return self.outcome

            def cancel(self):
                pass

            def get_call_graph(self):
                return []

        class _Fn:
            def spawn(self, **kw):
                outcome = (fake.outcomes.pop(0) if len(fake.outcomes) > 1
                           else fake.outcomes[0])
                if isinstance(outcome, AtSpawn):
                    raise outcome.exc
                if outcome != NEVER:
                    fake.calls[kw["job_id"]] += 1
                return _Call(outcome)

            def get_current_stats(self):
                return types.SimpleNamespace(num_total_runners=0, backlog=1)

        self.module = types.SimpleNamespace(
            Function=types.SimpleNamespace(from_name=lambda app, name: _Fn()),
            FunctionCall=types.SimpleNamespace(from_id=lambda i: _Call()),
            Dict=types.SimpleNamespace(
                from_name=lambda name, create_if_missing=False: self))

    # (modal.Dict: the analysis' channel)
    def get(self, key, default=None):
        return self.channel.get(key, default)

    def put(self, key, value, skip_if_exists=False):
        self.channel[key] = value
        return True

    def pop(self, key, default=None):
        return self.channel.pop(key, default)


class Away:
    """When somebody is away: from … to (seconds of the test), and how
    long an attempt takes to find out."""

    def __init__(self, start: float, end: float, after: float) -> None:
        self.start, self.end, self.after = start, end, after

    def __contains__(self, at: float) -> bool:
        return self.start <= at < self.end


NOBODY = Away(0.0, 0.0, 0.0)


# ── the day ──────────────────────────────────────────────────────────


class Day:
    """Uploads and exports through the real queue. The leader's executors
    are replaced by a list of what ends when: an attempt holds its slot
    until then, and then the real worker runs it at once, against a Modal
    that says what the world says at that time."""

    def __init__(self, t: Time, modal: FakeModal) -> None:
        self.t, self.modal = t, modal
        self.modal_away = self.groq_away = NOBODY
        self.groq_retry_after: float | None = None
        self.crashes: set[str] = set()       # videos no container survives
        self.refused: set[str] = set()       # videos Groq never takes
        self.containers_live_on = False      # … while Modal is away
        self.modal_mute = NOBODY     # takes calls, and no word comes back
        self.lost_calls = 0          # … of the first ones once it is back
        self.claude = lambda now: {}         # what its steps ran into
        self.handed: list[tuple[float, str]] = []
        self.arrivals: list[tuple] = []
        self.seconds: dict[str, float] = {}  # job id → its video's length
        self.jobs: dict[str, str] = {}       # job id → kind
        self.born: dict[str, float] = {}
        self.ended: dict[str, float] = {}
        self.flying: list[tuple] = []
        self.owner: str | None = None
        self._n = itertools.count()
        self._reaped = self._beaten = 0.0
        self.new_leader()

    def new_leader(self) -> None:
        """A process that starts: the one before is gone, and what it was
        working on with it (their leases run out)."""
        self.flying.clear()
        self.leader = task_leader.Leader(M._QueueOps(periodic=False))
        self.leader._executors = {k: self for k in task_leader.KINDS}

    # what the leader hands out

    def spawn(self, task: taskq.Task) -> None:
        now = self.t.now
        self.handed.append((now, task.job_id))
        jobs.task_store().worker_claim(task.id, task.attempts, "fc-day",
                                       taskq.lease_s())
        length = (EXPORT_S if task.kind == "render" else WORK_S) * (
            self.seconds[task.job_id] / 600.0)
        after, *outcomes = self._what_happens(task, now, length)
        heapq.heappush(self.flying, (now + after, task.id, task, outcomes))

    def _what_happens(self, task, now: float, length: float):
        if now in self.modal_away:
            return self.modal_away.after, REFUSALS[self.modal_away.after]()
        if (now < self.modal_away.start < now + length
                and not self.containers_live_on):
            # Its container went with it: silent for three minutes. (An
            # export then asks again itself, and is refused.)
            return (self.modal_away.start - now + 180.0,
                    ExecutionError("the container is gone"),
                    REFUSALS[self.modal_away.after]())
        lost = self.lost_calls > 0 and now >= self.modal_away.end
        self.lost_calls -= lost
        if lost or now in self.modal_mute:
            return self._silence(task)
        if task.job_id in self.crashes:
            return 30.0, ExecutionError("out of memory")
        if task.kind == "ingest" and (
                now + self.groq_away.after in self.groq_away
                or task.job_id in self.refused):
            return self.groq_away.after or 60.0, {"error": {
                "type": "GroqTranscriptionError",
                "message": "transcription_unavailable: Groq failed",
                "retry_after_s": self.groq_retry_after}}
        return length, self._result(task)

    def _silence(self, task):
        """Modal took the call and nobody hears of it again, until we give
        it up: an analysis after seven minutes, an export at its deadline
        (an hour, for ten minutes of video)."""
        if task.kind == "ingest":
            return executor_modal.life_limits()[0], pipeline._ModalGiveUp(
                "render_unavailable", "no sign of life")
        return (pipeline._modal_deadline_s([(0.0, self.seconds[task.job_id])]),
                pipeline._ModalGiveUp("render_timeout", "no result"))

    def _result(self, task) -> dict:
        prefix = f"jobs/{task.job_id}/"
        if task.kind == "ingest":
            return {"res": {"segments": [[0.0, 600.0]], "subtitles": [],
                            "duration": 600.0, "language": "de"},
                    "stored": {"mezz_key": prefix + "mezz.mp4",
                               "media_bytes": {prefix + "mezz.mp4": 1}},
                    "obs": self.claude(self.t.now)}
        gen = task.payload.get("gen") or 1
        return {"outputs": {"primary": {
            "key": f"{prefix}r{gen}/primary.mp4", "size": 1}},
            "thumb": None, "hooks": []}

    # the people

    def upload(self, at: float, seconds: float = 600.0,
               crashes: bool = False, refused: bool = False) -> None:
        self._later(at, "ingest", seconds, self.crashes if crashes else
                    self.refused if refused else None)

    def export(self, at: float, seconds: float = 600.0) -> None:
        self._later(at, "render", seconds, None)

    def _later(self, at: float, *what) -> None:
        heapq.heappush(self.arrivals, (at, next(self._n), *what))

    def _arrive(self, kind: str, seconds: float, fate: set | None) -> None:
        ts = jobs.task_store()
        if kind == "ingest":
            job = store.create(None, {}, owner_id=self.owner,
                               source_key=f"uploads/{len(self.jobs):032x}.mp4",
                               media_store="r2")
            if self.owner:
                accounts.charge(job.id, self.owner, seconds, enforce=False)
            payload = {"v": taskq.WORKER_PROTOCOL, "job_id": job.id,
                       "charged_s": seconds,
                       "est_audio_s": taskq.est_audio_s(seconds)}
            change = dict(status="processing", message="queued")
        else:
            job = store.create(None, {}, media_store="r2")
            store.update(job.id, status="awaiting_review",
                         segments=[(0.0, seconds)], duration=seconds,
                         mezz_key=f"jobs/{job.id}/mezz.mp4")
            payload = {"v": taskq.WORKER_PROTOCOL, "job_id": job.id,
                       "gen": 1, "subtitles": [], "disabled_cuts": []}
            change = dict(status="processing", render_gen=1)
        ts.enqueue(job.id, kind, payload, owner_id=self.owner,
                   max_attempts=taskq.max_attempts(), job_change=change)
        self.jobs[job.id], self.seconds[job.id] = kind, seconds
        self.born[job.id] = self.t.now
        if fate is not None:
            fate.add(job.id)

    # the clock

    def run(self, until: float, step: float = 15.0) -> "Day":
        """Until everybody is served or given up, at most `until`."""
        ts = jobs.task_store()
        while True:
            now = self.t.now
            while self.arrivals and self.arrivals[0][0] <= now:
                self._arrive(*heapq.heappop(self.arrivals)[2:])
            while self.flying and self.flying[0][0] <= now:
                _at, _id, task, self.modal.outcomes = heapq.heappop(
                    self.flying)
                worker.run(task.kind, task.id, task.job_id, task.attempts,
                           task.payload.get("v"))
            if now - self._beaten >= 60.0:
                self._beaten = now
                for _at, _id, task, _o in self.flying:
                    ts.heartbeat(task.id, task.attempts, taskq.lease_s())
            self.leader.finalize_once()
            self.leader.dispatch_once()
            if now - self._reaped >= 15.0:
                self._reaped = now
                self.leader.reap_once(force=True)
                self.leader.finalize_once()
            for job_id, job in store.status_many(
                    list(self.jobs.keys() - self.ended.keys())).items():
                if job["status"] != "processing":
                    self.ended[job_id] = now
            if not self.arrivals and len(self.ended) == len(self.jobs):
                return self
            if now >= until:
                return self
            ahead = [now + step]
            ahead += [self.flying[0][0]] if self.flying else []
            ahead += [self.arrivals[0][0]] if self.arrivals else []
            self.t.forward(max(1.0, min(ahead) - now))

    # what became of them

    def lost(self) -> list[str]:
        """Videos that must be uploaded again, exports to press again, and
        whoever still waits."""
        good = {"ingest": "awaiting_review", "render": "done"}
        return [i for i, kind in self.jobs.items()
                if store.get(i).status != good[kind]]

    def longest(self, since: float = 0.0) -> float:
        """The longest time from somebody's upload or press to its end;
        `since`: of those who came then or later."""
        return max(self.ended.get(i, self.t.now) - at
                   for i, at in self.born.items() if at >= since)

    def looks(self, job_id: str) -> int:
        """How often this video was handed out."""
        return sum(i == job_id for _at, i in self.handed)

    def sent(self) -> set[float]:
        """The bytes from Modal to our storage each of them is charged
        (one a call, _result). Asked for again and again, it pays for the
        call that was served, and for that one only."""
        return {store.get(i).costs.get("modal_egress_bytes", 0)
                for i in self.jobs}


@pytest.fixture
def world(day, monkeypatch):
    """A Day as in production: the queue, analyses and exports on Modal,
    40 analyses at once."""
    for k, v in {"CLEO_TASK_QUEUE": "1", "CLEO_EXECUTOR_INGEST": "modal",
                 "MODAL_TOKEN_ID": "tok", "CLEO_MODAL_RENDER_FN": "render_r2",
                 **R2_ENV,
                 # (real seconds: how long a poll waits, when a call
                 # counts as not started, and between two renders' calls)
                 "CLEO_MODAL_POLL_S": "0.01",
                 "CLEO_MODAL_START_TIMEOUT_S": "0.01",
                 "CLEO_MODAL_RETRY_DELAYS": "0,0"}.items():
        monkeypatch.setenv(k, v)
    for k in ("CLEO_MAX_RUNNING_INGEST", "CLEO_MAX_RUNNING_RENDER",
              "CLEO_MAX_RENDER", "CLEO_PROVIDER_HOLD_S", "CLEO_RENDER_HOLD_S",
              "CLEO_LLM_HOLD_S", "CLEO_GROQ_ASH_BUDGET",
              "CLEO_TASK_MAX_ATTEMPTS", "CLEO_TASK_RETRY_BACKOFF_S",
              "CLEO_PROVIDER_RETRY_MIN_S", "CLEO_LOCAL_RENDER_FALLBACK"):
        monkeypatch.delenv(k, raising=False)
    fake = FakeModal()
    monkeypatch.setitem(sys.modules, "modal", fake.module)
    from backend import executor_modal, llm
    monkeypatch.setattr(executor_modal, "_missing_until", 0.0)
    monkeypatch.setattr(llm, "_client", lambda: None)
    # (The upload's object: there is no R2 here.)
    monkeypatch.setattr(M, "_discard_upload", lambda *a: None)
    return Day(day, fake)


# ── 20 minutes without Modal or Groq ─────────────────────────────────


@pytest.mark.parametrize("after", [5, 60, 130])
@pytest.mark.parametrize("who", ["modal", "groq"])
def test_twenty_minutes_away_cost_nobody_a_video(world, who, after):
    """100 videos of ten minutes in work, Modal or Groq gone for 20
    minutes. (Before: up to all 100 lost, each to be uploaded again: with
    Modal the three attempts were used up within minutes, one video after
    the other; with Groq all were given up at minute 30, ten minutes
    after it was back.)"""
    setattr(world, f"{who}_away", Away(MIN, 21 * MIN, after))
    for _ in range(100):
        world.upload(0.0)
    world.run(6 * HOUR)
    assert world.lost() == []
    # The outage, and what 100 videos take at 40 at once (8 min), and no
    # long time until somebody notices that it is over.
    assert world.longest() < 45 * MIN
    assert world.sent() == {1}


def test_exports_wait_while_modal_is_away(world):
    """Exports pressed before and during the 20 minutes: none fails and
    has to be pressed again (before: each that was handed out)."""
    world.modal_away = Away(5 * MIN, 25 * MIN, 5)
    for i in range(60):
        world.export(i * 20.0)
    world.run(3 * HOUR)
    assert world.lost() == []
    assert world.longest() < 30 * MIN
    assert world.sent() == {1}


# ── a long line ──────────────────────────────────────────────────────


def test_forty_analyses_and_forty_exports_run_beside_each_other(world):
    """200 videos of ten minutes and 60 exports come in the same minute."""
    most = {"ingest": 0, "render": 0}
    real = world.leader.dispatch_once

    def dispatch() -> dict:
        n = real()
        for kind in most:
            most[kind] = max(most[kind],
                             jobs.task_store().active_count(kind))
        return n
    world.leader.dispatch_once = dispatch
    for i in range(200):
        world.upload(i * 0.3)
    for i in range(60):
        world.export(i)
    world.run(3 * HOUR)
    assert world.lost() == []
    assert most == {"ingest": 40, "render": 40}
    # Five rounds of under three minutes. (Before, ten.)
    assert world.longest() < 17 * MIN


def test_five_hundred_may_wait_behind_the_forty(client, monkeypatch, world):
    """… and whoever comes then is told before a byte is sent."""
    counts = [0, 500, 39]
    monkeypatch.setattr(M._tasks(), "admission_counts",
                        lambda owner: tuple(counts), raising=False)
    monkeypatch.setattr(M, "_tasks", lambda ts=M._tasks(): ts)
    body = {"filename": "a.mp4", "content_type": "video/mp4", "size": 1e6}
    assert client.post("/uploads/presign", json=body).status_code == 200
    counts[2] = 40
    r = client.post("/uploads/presign", json=body)
    assert (r.status_code, r.json()["code"]) == (503, "server_busy")
    assert int(r.headers["retry-after"]) > 0


@pytest.mark.parametrize("who", ["modal", "groq"])
def test_time_in_our_own_line_is_no_wait_for_a_provider(world, who,
                                                        monkeypatch):
    """A line of an hour and a half, and three minutes of refusals an
    hour in. (Before: whoever had been in the line for half an hour was
    given up, also those that nobody had ever refused.)"""
    monkeypatch.setenv("CLEO_MAX_RUNNING_INGEST", "2")
    setattr(world, f"{who}_away", Away(65 * MIN, 68 * MIN,
                                       5 if who == "modal" else 60))
    world.groq_retry_after = 120.0
    for _ in range(70):
        world.upload(0.0)
    world.run(6 * HOUR)
    assert world.lost() == []
    assert 90 * MIN < world.longest() < 115 * MIN


# ── somebody away for good ───────────────────────────────────────────


@pytest.mark.parametrize("who", ["modal", "groq"])
def test_away_for_good_each_analysis_ends_after_its_own_hold(world, who,
                                                             auth_on):
    """Nobody comes back: every video waits its two hours (from its
    upload, or from when the outage began), then it ends and its minutes
    go back."""
    world.owner = "user_a"
    setattr(world, f"{who}_away", Away(30 * MIN, 1e9, 5))
    for i in range(24):
        world.upload(i * 5 * MIN)            # until minute 115
    world.run(8 * HOUR)
    ended = {i: at / MIN for i, at in world.ended.items()}
    assert len(ended) == 24
    for job_id, born in world.born.items():
        job, usage = store.get(job_id), accounts.get_usage(job_id)
        if born < 27 * MIN:
            assert job.status == "awaiting_review" and not usage["refunded"]
            continue
        assert (job.status, job.error_code) == ("error",
                                                "processing_interrupted")
        assert job.refunded is True and usage["refunded"]
        since = max(born / MIN, 30.0)
        assert since + 120 <= ended[job_id] <= since + 130, (born, ended)


def test_away_for_good_each_export_ends_after_its_own_hold(world):
    """An export waits half an hour, then the project is back in review
    as today: nothing is lost, it can be pressed again."""
    world.modal_away = Away(0.0, 1e9, 5)
    for i in range(12):
        world.export(i * 5 * MIN)
    world.run(3 * HOUR)
    for job_id, born in world.born.items():
        job = store.get(job_id)
        assert (job.status, job.error_code) == ("awaiting_review",
                                                "render_unavailable")
        waited = (world.ended[job_id] - born) / MIN
        assert 30 <= waited <= 38, waited


# ── what is no outage ────────────────────────────────────────────────


def test_a_video_no_container_survives_ends_after_three_attempts(world):
    """Modal takes its calls and its container dies each time: three
    attempts as ever, never a free wait, and nobody else is held up."""
    for i in range(6):
        world.upload(0.0, crashes=i == 3)
    world.run(2 * HOUR)
    [crasher] = world.crashes
    assert world.lost() == [crasher]
    [t] = jobs.task_store().for_job(crasher)
    assert (t.state, t.error_code, t.attempts, t.provider_waits) == (
        "dead", taskq.ATTEMPTS_EXHAUSTED, 3, 0)
    assert world.modal.calls[crasher] == 3
    assert world.ended[crasher] < 10 * MIN
    assert jobs.task_store().breaker("modal").opens == 0


def test_a_video_groq_never_takes_ends_and_blocks_nobody(world):
    """Groq is gone for 20 minutes, and one video, the oldest of all, it
    takes at no time. The others go on when Groq is back: somebody else
    asks whether it is (before the oldest did, again and again, so the
    breaker stayed open for everybody). That one ends after its hold."""
    world.groq_away = Away(MIN, 21 * MIN, 60)
    world.upload(0.0, refused=True)
    for _ in range(40):
        world.upload(1.0)
    for i in range(30):
        world.upload(HOUR + i * 5 * MIN)
    world.run(8 * HOUR)
    [bad] = world.refused
    assert world.lost() == [bad]
    assert 120 <= world.ended[bad] / MIN <= 126
    assert max(world.ended[i] - at for i, at in world.born.items()
               if i != bad) < 35 * MIN


# ── who looks whether it is over ─────────────────────────────────────


@pytest.mark.parametrize("after", [60, 130])
def test_one_call_at_a_time_asks_whether_modal_is_back(world, after):
    """Once the breaker is open Modal gets one call after each open time,
    an analysis or an export, never one of each and never a whole batch.
    Also where it takes longest to hear that Modal is still away."""
    world.modal_away = Away(MIN, 21 * MIN, after)
    for _ in range(40):
        world.upload(0.0)
        world.export(0.0)
    real, asked = world.spawn, []

    def spawn(task):
        if jobs.task_store().breaker("modal").opens:
            at_work = {(t.id, t.attempts) for _at, _id, t, _o in world.flying}
            assert not at_work & set(asked), "two calls ask at once"
            asked.append((task.id, task.attempts))
        real(task)
    world.leader._executors = {k: types.SimpleNamespace(spawn=spawn)
                               for k in task_leader.KINDS}
    world.run(3 * HOUR)
    assert world.lost() == []
    assert 4 <= len(asked) <= 8, asked


@pytest.mark.parametrize("who", ["modal", "groq"])
def test_a_long_analysis_keeps_nobody_waiting(world, who):
    """Modal takes no new calls for three minutes and works on what it
    has, or Groq nothing new: a video of an hour goes on, for another
    quarter of an hour. The others follow once somebody has found out, not
    when that one is done."""
    world.containers_live_on = True
    setattr(world, f"{who}_away", Away(MIN, 4 * MIN, 5))
    world.upload(0.0, seconds=3600.0)
    for _ in range(6):
        world.upload(2 * MIN)
    world.run(2 * HOUR)
    assert world.lost() == []
    long, *others = world.jobs
    assert world.ended[long] > 16 * MIN
    assert max(world.ended[i] for i in others) < 12 * MIN


def test_a_lost_call_keeps_nobody_waiting(world):
    """Modal is back after four minutes, and the call that asks first gets
    lost: an export's, given up after an hour. The next one asks after three
    minutes. (Before: whoever came after the outage waited 67 minutes for
    the end of that one export, analyses too.)"""
    world.modal_away = Away(0.0, 4 * MIN, 5)
    world.lost_calls = 1
    for i in range(6):
        world.export(i)
    for i in range(20):
        world.upload(8 * MIN + i)
        world.export(8 * MIN + i)
    world.run(3 * HOUR)
    [lost] = world.lost()
    assert store.get(lost).error_code == "render_timeout"
    assert world.longest(since=8 * MIN) < 11 * MIN


def test_an_hour_long_video_asks_groq_and_keeps_nobody_waiting(world):
    """Groq is back after four minutes, and the video that asks first is an
    hour long: nobody hears for a quarter of an hour what came of it. The
    next one asks after three minutes (before: ten short ones waited 18
    minutes; three without the outage)."""
    world.groq_away = Away(0.0, 4 * MIN, 5)
    for i in range(6):
        world.upload(i)
    world.upload(5 * MIN, seconds=3600.0)
    for i in range(10):
        world.upload(8 * MIN + i)
    world.run(3 * HOUR)
    assert world.lost() == []
    assert world.longest(since=8 * MIN) < 9 * MIN


def test_a_refused_analysis_used_no_transcription(world):
    """20 videos of an hour, refused by Modal: Groq has heard none of
    their audio, so the budget of the hour lets all of them go on
    together (before: the first two, the others an hour later)."""
    world.modal_away = Away(0.0, 10 * MIN, 5)
    for _ in range(20):
        world.upload(0.0, seconds=3600.0)
    world.run(3 * HOUR)
    assert world.lost() == []
    assert world.longest() < 45 * MIN


def test_a_lone_video_looks_every_four_minutes(world, auth_on):
    """One video at night and Groq gone: no breaker opens for it alone, and
    each look costs a container that gets as far as the transcription. 1,
    2, then 4 minutes apart it is at most 30 of them in its two hours."""
    world.owner = "user_a"
    world.groq_away = Away(0.0, 1e9, 60)
    world.upload(0.0)
    world.run(5 * HOUR)
    [job_id] = world.jobs
    assert 20 <= world.looks(job_id) <= 30
    assert 120 <= world.ended[job_id] / MIN <= 126
    assert accounts.get_usage(job_id)["refunded"]


# ── an outage that goes on in another way ────────────────────────────


@pytest.mark.parametrize("who", ["modal", "groq"])
def test_calls_nobody_answers_after_an_outage_end_with_the_hold(world, who,
                                                                auth_on):
    """Ten minutes of refusals by Modal or Groq; then Modal takes every
    call, and no word comes back from any. That is no refusal, so no breaker
    opens again, and none closes either: one after the other asks. The two
    hours go on meanwhile, for those behind it too (before: they stood
    still, and the last of the 60 videos ended after 21 hours)."""
    world.owner = "user_a"
    setattr(world, f"{who}_away", Away(0.0, 10 * MIN, 5))
    world.modal_mute = Away(10 * MIN, 1e9, 0)
    for _ in range(60):
        world.upload(0.0)
    world.run(6 * HOUR)
    assert len(world.lost()) == 60
    assert world.longest() <= 130 * MIN
    assert all(accounts.get_usage(i)["refunded"] for i in world.jobs)


def test_exports_nobody_answers_after_an_outage_end_with_the_hold(world):
    """The same for exports: whoever still waits after half an hour gets the
    project back (before: one an hour, the last after 40 hours). Those that
    asked wait for their own call, as without the outage."""
    world.modal_away = Away(0.0, 5 * MIN, 5)
    world.modal_mute = Away(5 * MIN, 1e9, 0)
    for i in range(40):
        world.export(i)
    world.run(6 * HOUR)
    codes = collections.Counter(store.get(i).error_code for i in world.jobs)
    assert codes["render_timeout"] < 10
    assert codes["render_timeout"] + codes["render_unavailable"] == 40
    waited = [world.ended[i] - at for i, at in world.born.items()
              if store.get(i).error_code == "render_unavailable"]
    assert 30 * MIN <= min(waited) and max(waited) <= 32 * MIN
    assert world.longest() <= 100 * MIN


def test_who_waits_while_calls_go_unanswered_is_not_lost(world):
    """That goes on for an hour, then all is well. Whoever only waited is
    served, and no video uses up its three attempts by asking again and
    again: each time it is another one's turn."""
    world.modal_away = Away(0.0, 10 * MIN, 5)
    world.modal_mute = Away(10 * MIN, 70 * MIN, 0)
    for _ in range(60):
        world.upload(0.0)
    world.run(6 * HOUR)
    assert world.lost() == []
    assert world.longest() < 95 * MIN


def test_claudes_other_troubles_hold_up_nobody_for_long(world):
    """Anthropic's limit is reached, and after it was raised one step or
    another fails in every analysis: no reason to wait, each comes out all
    the same. One at a time asks, and who has waited half an hour goes on
    (before: one after the other, 160 minutes for the last of 60)."""
    world.claude = lambda now: ({"spend_limit": True} if now < 50 * MIN else
                                {"failed": [["cleanup", "unavailable"]]})
    for i in range(5):
        world.upload(i)
    for i in range(60):
        world.upload(80 * MIN + i)
    world.run(8 * HOUR)
    assert world.lost() == []
    assert world.longest(since=80 * MIN) < 45 * MIN


def test_the_time_without_modal_does_not_count_for_groq(world):
    """Groq is away for an hour, and before it is back Modal goes, for
    longer. Nobody can ask Groq then, so its two hours stand still, and
    Modal's own would end 20 minutes after it is back."""
    world.groq_away = Away(0.0, 60 * MIN, 5)
    world.modal_away = Away(30 * MIN, 130 * MIN, 5)
    for i in range(30):
        world.upload(i)
    world.run(8 * HOUR)
    assert world.lost() == []
    assert world.longest() < 150 * MIN


def test_back_when_the_two_hours_are_just_over(world):
    """Groq is back after two hours less three minutes, and the video that
    asks is an hour long. Those that have waited since the beginning are
    past their two hours before anybody knows, and are served all the
    same."""
    world.groq_away = Away(0.0, 117 * MIN, 5)
    for i in range(25):
        world.upload(i)
    world.upload(116 * MIN, seconds=3600.0)
    world.run(8 * HOUR)
    long = list(world.jobs)[-1]
    assert [at for at, i in world.handed if i == long][0] > 117 * MIN
    assert world.lost() == []
    assert max(world.ended[i] for i in world.jobs if i != long) > 2 * HOUR


@pytest.mark.parametrize("who", ["groq", "modal"])
def test_nobody_is_given_up_while_a_long_video_finds_out(world, who):
    """Nothing but hour-long videos in line, and the provider is back a few
    minutes before their time is over. The first to ask is an analysis, and
    at worst nobody hears of it before all of its work is done, after 17
    minutes. The others wait for that, the exports too."""
    if who == "groq":
        world.groq_away = Away(0.0, 110 * MIN, 5)
    else:
        world.modal_away = Away(0.0, 21 * MIN, 5)
    for i in range(25):
        world.upload(i, seconds=3600.0)
        if who == "modal":
            world.export(i, seconds=3600.0)
    world.run(10 * HOUR)
    assert world.lost() == []


def test_two_outages_at_once(world):
    """Anthropic is at its limit all day, and Groq is away for 50 minutes on
    top. Only who has waited half an hour goes on without Claude, and one of
    those asks Groq (before: the video uploaded last was to ask, as nobody
    had refused it yet, and wasn't allowed to go: all stood behind it until
    it had waited its half hour)."""
    now = time.time()
    jobs.task_store().update_breaker("anthropic", lambda b: taskq.Breaker(
        "anthropic", open_until=now + 9 * HOUR, opens=1, window_start=now,
        updated_at=now))
    world.groq_away = Away(20 * MIN, 70 * MIN, 5)
    for i in range(6):
        world.upload(i)
    world.upload(HOUR)
    world.run(8 * HOUR)
    assert world.lost() == []
    old = list(world.jobs)[:6]
    assert max(world.ended[i] for i in old) < 80 * MIN


# ── a deploy in the middle ───────────────────────────────────────────


@pytest.mark.parametrize("back", [True, False])
def test_a_new_leader_in_the_middle_of_an_outage(world, auth_on, back):
    """The process goes and another one leads: what waits is in the
    database, with since when. Nothing is lost, and nobody's two hours
    begin again."""
    world.owner = "user_a"
    world.modal_away = Away(0.0, 40 * MIN if back else 1e9, 5)
    for i in range(20):
        world.upload(i * MIN)
    world.run(25 * MIN)
    world.new_leader()
    world.run(60 * MIN)
    if back:
        world.run(3 * HOUR)
        assert world.lost() == []
        assert world.longest() < 60 * MIN
        return
    world.new_leader()
    world.run(5 * HOUR)
    for job_id, born in world.born.items():
        assert accounts.get_usage(job_id)["refunded"]
        assert 120 <= (world.ended[job_id] - born) / MIN <= 130
