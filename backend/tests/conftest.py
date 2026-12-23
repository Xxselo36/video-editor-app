"""Shared fixtures for the backend tests.

backend.jobs opens its SQLite DB at import, so the throwaway DB and work
dir are set up here, before anything imports backend.*. Every test
starts with auth and billing OFF and empty tables; fixtures switch
features on through env vars, exactly like a deployment would.

Run from the repo root:
    python -m pytest backend/tests -q        (one process)
    python backend/tests/parallel.py         (as many as there are cores, as CI)
(needs fastapi, httpx, PyJWT[crypto] and the pipeline deps of
backend/requirements.txt; no network, no API keys.)

Database: SQLite by default. CLEO_TEST_DB=postgres runs the whole suite
on Postgres instead — an embedded server (pip install pgserver, plus
psycopg[binary] and psycopg_pool) started once for the session, with
DATABASE_URL pointed at a fresh database whose tables are emptied
before every test. Tests marked sqlite_only (SQLite internals: WAL
pragmas, raw rows, the /tmp fallback) are skipped there. The Postgres
tests (test_pg_*.py) run in both modes, each on databases of their own
(fixture pg_server; skipped without pgserver). CLEO_TEST_PG_URL (a
server URL whose user may create databases, e.g. CI's Postgres service)
replaces the embedded server: the suite and the pg_server databases are
made there.

Task queue (WP4): off by default, like a deployment. CLEO_TEST_QUEUE=1
runs the whole suite with CLEO_TASK_QUEUE=1: POST /jobs and POST /render
enqueue tasks, and every test gets a leader of its own (fixture
task_leader: dispatcher + finalizer + the local executor; no reaper
grace, no maintenance loops). Mirroring the WP1 stub of _run_analyze,
it leaves analyses queued unless a test puts the real _run_analyze back;
`clean_state` then lists the jobs whose analysis was enqueued. Tests of
WP1 internals (the slot queue, the in-process admission) are marked
wp1_only and skipped there; tests of the queue itself are marked
no_task_leader (they run leaders of their own).

Media: the local media backend by default (backend/media.py; files
under the test work root). CLEO_TEST_MEDIA=r2 runs the whole suite with
media in R2 (R2_* set and CLEO_MEDIA_BACKEND=r2), faked in-process by moto (pip install "moto[s3]>=5.2",
backend/requirements-dev.txt): R2_* env vars point at a moto bucket for
every test. Tests of local-disk internals are marked local_media_only
and skipped there. The fixture `r2` gives a single test R2 on moto in
either mode (an emptied bucket); `strict_r2_http` R2 over real HTTP on a
moto server that answers CORS by the bucket's rules, as R2 does.
"""
from __future__ import annotations

import atexit
import hashlib
import hmac
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
from pathlib import Path
from typing import NamedTuple

import pytest

_TMP = Path(tempfile.mkdtemp(prefix="cleo-tests-"))
atexit.register(shutil.rmtree, _TMP, ignore_errors=True)
os.environ["CLEO_JOB_DB"] = str(_TMP / "jobs.db")
os.environ["CLEO_WORK_ROOT"] = str(_TMP / "work")
os.environ["CLEO_TMP_ROOT"] = str(_TMP / "tmp")
os.environ["CLEO_MIN_FREE_GB"] = "0"
_OPT_IN_ENV = ("CLEO_MEDIA_BACKEND", "CLEO_UPLOAD_MODE", "CLEO_MODAL_RENDER_FN",
               "CLEO_PROXY_VIDEO", "CLEO_MEDIA_ORPHAN_SWEEP",
               "CLEO_MEDIA_ORPHAN_MAX", "CLEO_MEDIA_PRESIGN",
               "R2_BACKUP_BUCKET", "CLEO_MODAL_R2",
               # UT4: the default (unset = v2 captions) unless a test sets it.
               "CLEO_CAPTION_ENGINE", "CLEO_LOUDNORM",
               # UX11: the defaults unless a test sets them.
               "CLEO_SPECULATIVE_RENDER", "CLEO_EXPORTS_PER_VIDEO",
               "CLEO_MAX_RENDERS_PER_USER", "CLEO_MAX_RENDER_QUEUE",
               "CLEO_MAX_RENDERS_PER_JOB_DAY",
               # The least an upload is charged: the default (a minute)
               # unless a test sets it.
               "CLEO_MIN_CHARGE_SECONDS",
               # The daily spend cap and GET /status's spend alert.
               "CLEO_SPEND_CAP_USD_PER_DAY", "CLEO_SPEND_ALERT_USD_PER_DAY")
for _k in (*_OPT_IN_ENV, "CLEO_MEDIA_ROOT", "CLEO_BACKFILL",
           "R2_ENDPOINT_URL"):
    os.environ.pop(_k, None)
REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

TEST_DB = os.environ.get("CLEO_TEST_DB", "sqlite").strip().lower() or "sqlite"
if TEST_DB not in ("sqlite", "postgres"):
    raise RuntimeError(f"CLEO_TEST_DB={TEST_DB!r}: use sqlite or postgres")
os.environ.pop("CLEO_DB_BACKEND", None)
os.environ.pop("DATABASE_URL", None)
TEST_QUEUE = os.environ.get("CLEO_TEST_QUEUE", "").strip() in ("1", "true")
# A job right after POST /jobs: WP1 leaves it 'pending' until its thread
# starts; the task queue stores it 'processing' / 'queued' (WP4 §3.1).
NEW_JOB_STATUS = "processing" if TEST_QUEUE else "pending"
os.environ.pop("CLEO_TASK_QUEUE", None)


class _PgServer:
    """One embedded Postgres (pgserver) for the session; fresh() makes a
    new empty database on it and returns its URL."""

    def __init__(self) -> None:
        import pgserver
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self._relocate_binaries()
        # cleanup_mode=None + our own stop: pgserver's `pg_ctl stop` runs
        # as its unprivileged user and fails when the tests run as root,
        # leaving the server running.
        self.server = pgserver.get_server(str(_TMP / "pg"),
                                          cleanup_mode=None)
        atexit.register(self.stop)
        self._n = 0

    @staticmethod
    def _relocate_binaries() -> None:
        """As root, pgserver runs postgres as an unprivileged user, which
        must be able to reach the binaries; inside a private parent
        directory (e.g. a venv under a 0700 temp dir) it can't. Use a
        copy under the system temp dir instead (made once, reused)."""
        import pgserver._commands as cmds
        import pgserver.postgres_server as srv
        # site-packages/pgserver/pginstall/bin; the binaries find their
        # libraries in site-packages/pgserver.libs ($ORIGIN/../../..).
        src = Path(cmds.POSTGRES_BIN_PATH).parents[2]
        tag = hashlib.sha1(str(src).encode()).hexdigest()[:10]
        dst = Path(tempfile.gettempdir()) / f"cleo-pgserver-{tag}"
        rel = ("pgserver/pginstall", "pgserver.libs")
        if not (dst / "pgserver/pginstall/bin/pg_ctl").exists():
            tmp = Path(tempfile.mkdtemp(prefix="cleo-pgserver-",
                                        dir=tempfile.gettempdir()))
            os.chmod(tmp, 0o755)
            for part in rel:
                if (src / part).exists():
                    shutil.copytree(src / part, tmp / part)
            try:
                os.rename(tmp, dst)
            except OSError:  # another session made it meanwhile
                shutil.rmtree(tmp, ignore_errors=True)
        for mod in (cmds, srv):
            mod.POSTGRES_BIN_PATH = dst / "pgserver/pginstall/bin"

    def stop(self) -> None:
        """Fast shutdown of the postmaster (SIGINT), waiting up to 10 s."""
        import signal
        pid = self.server.get_pid()
        if not pid:
            return
        try:
            os.kill(pid, signal.SIGINT)
        except OSError:
            return
        for _ in range(100):
            try:
                os.kill(pid, 0)
            except OSError:
                return
            time.sleep(0.1)

    def fresh(self, name: str | None = None) -> str:
        import psycopg
        self._n += 1
        name = name or f"t{os.getpid()}_{self._n}"
        with psycopg.connect(self.server.get_uri(), autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{name}"')
            c.execute(f'CREATE DATABASE "{name}"')
        return self.server.get_uri(name)


class _ExternalPg:
    """A Postgres server the run was given (CLEO_TEST_PG_URL, e.g. the CI
    service container) in place of the embedded one: fresh() makes new
    empty databases on it. Its user needs CREATEDB."""

    def __init__(self, url: str) -> None:
        self.url = url
        self._n = 0

    def stop(self) -> None:
        """Not ours to stop."""

    def fresh(self, name: str | None = None) -> str:
        import psycopg
        from urllib.parse import urlsplit, urlunsplit
        self._n += 1
        name = name or f"t{os.getpid()}_{self._n}"
        with psycopg.connect(self.url, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
            c.execute(f'CREATE DATABASE "{name}"')
        return urlunsplit(urlsplit(self.url)._replace(path=f"/{name}"))


_PG: _PgServer | _ExternalPg | None = None


def pg_server_or_skip() -> _PgServer | _ExternalPg:
    global _PG
    if _PG is None:
        external = os.environ.get("CLEO_TEST_PG_URL", "").strip()
        import warnings
        with warnings.catch_warnings():
            # platformdirs (via pgserver), in containers without a login
            # session.
            warnings.filterwarnings("ignore", "XDG_RUNTIME_DIR is not set")
            try:
                if not external:
                    import pgserver  # noqa: F401
                import psycopg  # noqa: F401
                import psycopg_pool  # noqa: F401
            except ImportError as e:
                pytest.skip(f"Postgres tests need pgserver + psycopg: {e}")
            _PG = _ExternalPg(external) if external else _PgServer()
    return _PG


if TEST_DB == "postgres":
    # (A name per process: several share CI's server, tests/parallel.py.)
    os.environ["DATABASE_URL"] = pg_server_or_skip().fresh(f"cleo_suite_{os.getpid()}")

TEST_MEDIA = os.environ.get("CLEO_TEST_MEDIA", "local").strip().lower() or "local"
if TEST_MEDIA not in ("local", "r2"):
    raise RuntimeError(f"CLEO_TEST_MEDIA={TEST_MEDIA!r}: use local or r2")
R2_BUCKET = "cleo-test-media"
R2_ENV = {"R2_ACCOUNT_ID": "acct0test", "R2_ACCESS_KEY_ID": "AKIATESTKEY",
          "R2_SECRET_ACCESS_KEY": "test-secret", "R2_BUCKET": R2_BUCKET}
R2_ENDPOINT = f"https://{R2_ENV['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com"
# moto answers S3 calls to the R2 endpoint too.
os.environ["MOTO_S3_CUSTOM_ENDPOINTS"] = R2_ENDPOINT
_SESSION_MOTO = None


def _moto_bucket(empty: bool = True):
    """The test bucket on the active moto mock (created once), emptied."""
    import boto3
    s3 = boto3.session.Session().client(
        "s3", endpoint_url=R2_ENDPOINT, region_name="us-east-1",
        aws_access_key_id=R2_ENV["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=R2_ENV["R2_SECRET_ACCESS_KEY"])
    try:
        s3.head_bucket(Bucket=R2_BUCKET)
    except Exception:
        s3.create_bucket(Bucket=R2_BUCKET)
    if empty:
        for page in s3.get_paginator("list_objects_v2").paginate(
                Bucket=R2_BUCKET):
            keys = [{"Key": o["Key"]} for o in page.get("Contents") or []]
            if keys:
                s3.delete_objects(Bucket=R2_BUCKET,
                                  Delete={"Objects": keys, "Quiet": True})
        for up in s3.list_multipart_uploads(
                Bucket=R2_BUCKET).get("Uploads") or []:
            s3.abort_multipart_upload(Bucket=R2_BUCKET, Key=up["Key"],
                                      UploadId=up["UploadId"])
    return s3


if TEST_MEDIA == "r2":
    from moto import mock_aws
    _SESSION_MOTO = mock_aws()
    _SESSION_MOTO.start()
    atexit.register(_SESSION_MOTO.stop)
    os.environ.update(R2_ENV)
    os.environ["CLEO_MEDIA_BACKEND"] = "r2"
    _moto_bucket()

import jwt  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

# Never report test errors to Sentry: empty, not unset, so load_dotenv
# can't fill it in from a local .env.
os.environ["SENTRY_DSN"] = ""
import backend.main as M  # noqa: E402
from backend import accounts, auth, billing, db, provider_keys  # noqa: E402
from backend.jobs import store  # noqa: E402

# The real one (clean_state stubs it per test; a test that puts it back
# wants its analyses to run — with the task queue: to be dispatched).
REAL_RUN_ANALYZE = M._run_analyze
# The provider key check that calls out (clean_state stubs it; its own
# tests call this with a fake urlopen).
REAL_KEY_PROBE = provider_keys.probe

# Hand-built Stripe events (see fixtures/stripe/README.md).
FIXTURES = Path(__file__).parent / "fixtures" / "stripe"

ISSUER = "https://clerk.test.example"
AZP = "http://localhost:3000"
KID = "test-key-1"
# Stripe price per plan (the fixtures' subscription is on the Pro one).
PRICES = {"starter": "price_starter_1", "pro": "price_pro_1",
          "studio": "price_studio_1"}
# Live-shaped dummy key (not a real key): the test deployment runs in live
# mode, so checkouts are open to everyone; tests of test mode set a
# sk_test_ one.
STRIPE_KEY = "sk_live_dummy"
WEBHOOK_SECRET = "whsec_test"
FIXTURE_SUB = "sub_1QcleoFixture0001"   # the subscription in the fixtures

_FEATURE_ENV = (
    "CLERK_ISSUER", "CLERK_JWT_KEY", "CLERK_AUTHORIZED_PARTIES",
    "CLERK_SECRET_KEY", "CLEO_ADMIN_TOKEN", "CLEO_MEDIA_SECRET",
    "CLEO_AUTH_TEST", "CLEO_ENV", "RAILWAY_ENVIRONMENT_NAME",
    "RAILWAY_ENVIRONMENT",
    "CLEO_BILLING_ENFORCE", "CLEO_COMP_USERS", "CLEO_BILLING_TESTERS",
    "CLEO_APP_URL",
    "STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET", "STRIPE_PRICE_STARTER",
    "STRIPE_PRICE_PRO", "STRIPE_PRICE_STUDIO", "STRIPE_PORTAL_CONFIGURATION",
    "R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY", "R2_BUCKET",
    # Phase 2 (closed beta): the access gate, the owner list, the beta
    # grants, the identity cache, the anonymous-claim window, the
    # per-account cost guard and its breaker. Unset: production today.
    "CLEO_ACCESS_GATE", "CLEO_OWNER_EMAILS", "CLEO_BETA_MINUTES",
    "CLEO_BETA_MONTHS", "CLEO_IDENTITY_TTL_S", "CLEO_ANON_CLAIM_UNTIL",
    "CLEO_COST_GUARD", "CLEO_GUARD_USD_PER_MIN", "CLEO_GUARD_DAY_FACTOR",
    "CLEO_GUARD_DAY_CEILING", "CLEO_GUARD_MONTH_FACTOR",
    "CLEO_GUARD_MONTH_CEILING", "CLEO_BREAKER_USD_PER_DAY",
    # How long a project is kept: the plan rule unless a test switches the
    # storage rule on (clean_state).
    "CLEO_STORAGE_RULE", "CLEO_EDIT_DAYS", "CLEO_KEEP_DAYS",
    "CLEO_RETENTION_DAYS",
)

# Phase 2 modules that keep state in the process (identity lookups and
# their back-off, the owner list, the breaker's cached sum, …): clean_state
# calls their _reset_for_tests() before every test — each module that is
# loaded and has one, so a module adds its reset without touching this
# file.
_RESETTABLE = ("backend.identity", "backend.access", "backend.guard",
               "backend.admin_api")


def _reset_phase2_modules() -> None:
    for name in _RESETTABLE:
        reset = getattr(sys.modules.get(name), "_reset_for_tests", None)
        if callable(reset):
            reset()


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "sqlite_only: tests SQLite internals; skipped with "
        "CLEO_TEST_DB=postgres")
    config.addinivalue_line(
        "markers", "local_media_only: tests local-disk media internals; "
        "skipped with CLEO_TEST_MEDIA=r2")
    config.addinivalue_line(
        "markers", "wp1_only(reason): tests internals of the WP1 in-process "
        "path (slot queue, in-process admission); skipped with "
        "CLEO_TEST_QUEUE=1")
    config.addinivalue_line(
        "markers", "no_task_leader: no automatic leader with "
        "CLEO_TEST_QUEUE=1 (the test runs its own)")


def pytest_collection_modifyitems(config, items):
    skip_pg = pytest.mark.skip(reason="SQLite-specific (CLEO_TEST_DB=postgres)")
    skip_r2 = pytest.mark.skip(reason="local media only (CLEO_TEST_MEDIA=r2)")
    for item in items:
        if TEST_DB == "postgres" and "sqlite_only" in item.keywords:
            item.add_marker(skip_pg)
        if TEST_MEDIA == "r2" and "local_media_only" in item.keywords:
            item.add_marker(skip_r2)
        mark = item.get_closest_marker("wp1_only")
        if TEST_QUEUE and mark is not None:
            why = (mark.args[0] if mark.args else "WP1 internals")
            item.add_marker(pytest.mark.skip(
                reason=f"WP1 path only (CLEO_TEST_QUEUE=1): {why}"))


@pytest.fixture(scope="session")
def pg_server():
    """The session's embedded Postgres (see _PgServer); skips the test
    without pgserver / psycopg."""
    return pg_server_or_skip()


@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    for k in _FEATURE_ENV:
        monkeypatch.delenv(k, raising=False)
    for k in _OPT_IN_ENV:
        monkeypatch.delenv(k, raising=False)
    # The default is wherever switching the storage rule on has got to
    # (backend/jobs.py); the tests don't change with it.
    from backend import jobs
    monkeypatch.setattr(jobs, "STORAGE_RULE_DEFAULT", "off")
    if TEST_QUEUE:
        monkeypatch.setenv("CLEO_TASK_QUEUE", "1")
        # WP1's stubbed analysis thread ends at once, so its jobs never
        # count against the per-user limit; queued-forever jobs would.
        # Tests of the limit set it themselves.
        monkeypatch.setenv("CLEO_MAX_ACTIVE_PER_USER", "0")
    else:
        monkeypatch.delenv("CLEO_TASK_QUEUE", raising=False)
    if TEST_MEDIA == "r2":
        for k, v in R2_ENV.items():
            monkeypatch.setenv(k, v)
        monkeypatch.setenv("CLEO_MEDIA_BACKEND", "r2")
    store._truncate_gc_for_tests()
    store._truncate_events_for_tests()
    store._truncate_spend_for_tests()
    shutil.rmtree(M._WORK_ROOT / "media", ignore_errors=True)
    shutil.rmtree(M._TMP_ROOT / "proxy-cache", ignore_errors=True)
    auth._jwks = None
    accounts._TEST_PLANS.clear()
    billing._price_cache.clear()
    billing._refresh_tried.clear()
    for limiter in (M._INIT_RATE, M._CLAIM_RATE, M._REFUSAL_EVENTS):
        with limiter._lock:
            limiter._events.clear()
    # What this process read of the spend ledger (the daily spend cap)
    # and GET /status's checks: each test reads its own.
    M._SPEND.update(at=float("-inf"), usd=None, error=False, state="open")
    M._STATUS.update(at=float("-inf"), alerts=None)
    # The provider key checks never call out of a test (tests of them
    # pass their own check).
    provider_keys._reset_for_tests()
    monkeypatch.setattr(provider_keys, "probe", lambda provider, key: "error")
    _reset_phase2_modules()
    store.tasks._truncate_for_tests()
    if db.active() == "postgres":
        store._truncate_for_tests()
        shutil.rmtree(M._WORK_ROOT / "uploads", ignore_errors=True)
        accounts._db().truncate_for_tests()
    else:
        with store._lock:
            store._conn.execute("DELETE FROM jobs")
            store._conn.commit()
        shutil.rmtree(M._WORK_ROOT / "uploads", ignore_errors=True)
        conn = accounts._db()
        with accounts._lock:
            for table in ("meta", "users", "subscriptions", "usage",
                          "billing_events", "beta_emails"):
                conn.execute(f"DELETE FROM {table}")
    # Never start real analysis threads from POST /jobs.
    started: list[str] = []
    monkeypatch.setattr(M, "_run_analyze", lambda job_id: started.append(job_id))
    yield _QueuedAnalyses() if TEST_QUEUE else started
    # A save's preview build runs in the background (main._submit_build):
    # it ends here, with this test's stand-ins still in place, not in the
    # next test.
    M._settle_preview_builds(15)


class _QueuedAnalyses:
    """clean_state with the task queue: the jobs whose analysis was
    handed over (an ingest task enqueued), in order — read from the
    database each time."""

    def _ids(self) -> list[str]:
        return store.tasks.job_ids("ingest")

    def __eq__(self, other):
        return self._ids() == list(other)

    def __len__(self):
        return len(self._ids())

    def __iter__(self):
        return iter(self._ids())

    def __getitem__(self, i):
        return self._ids()[i]

    def __repr__(self):
        return f"<queued analyses {self._ids()!r}>"


@pytest.fixture(autouse=True)
def task_leader(request, clean_state):
    """CLEO_TEST_QUEUE=1: a leader for this test (see the module doc)."""
    if not TEST_QUEUE or "no_task_leader" in request.keywords:
        yield None
        return
    from backend import leader as task_leader_mod

    def kinds():
        return (("ingest", "render") if M._run_analyze is REAL_RUN_ANALYZE
                else ("render",))
    ops = M._QueueOps(periodic=False)
    on_leadership, took_over = ops.on_leadership, threading.Event()

    def take_over():
        try:
            on_leadership()
        finally:
            took_over.set()
    ops.on_leadership = take_over
    ld = task_leader_mod.Leader(ops, kinds=kinds)
    ld.start()
    # (Not wait_leading: only then it looks for jobs without a task, and
    # one that the test has made meanwhile, by hand, would be failed.)
    assert took_over.wait(10), "the test leader didn't get leadership"
    yield ld
    ld.stop(grace_s=10)


@pytest.fixture
def client():
    # Not a context manager: no lifespan, so no background loops.
    return TestClient(M.app)


class Clock:
    """time.time() of a test (fixture clock): it stands still until the
    test sets it or moves it on."""

    def __init__(self, now: float) -> None:
        self.now = float(now)

    def __call__(self) -> float:
        return self.now

    def set(self, now: float) -> None:
        self.now = float(now)

    def forward(self, seconds: float = 0.0, *, days: float = 0.0) -> None:
        self.now += seconds + days * 86400


@pytest.fixture
def clock(monkeypatch):
    """time.time() under the test's control (Clock), from the real time
    on: dates weeks ahead need no waiting. Threads and timeouts run on
    time.monotonic(), which stays real."""
    fake = Clock(time.time())
    monkeypatch.setattr(time, "time", fake)
    return fake


@pytest.fixture
def no_r2(monkeypatch):
    """A deployment without R2 (also under CLEO_TEST_MEDIA=r2)."""
    for k in R2_ENV:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.delenv("CLEO_MEDIA_BACKEND", raising=False)


@pytest.fixture
def r2(monkeypatch):
    """R2 for this test, faked in-process by moto (the session's mock
    with CLEO_TEST_MEDIA=r2, else one of its own): R2_* env set, new
    jobs' media in R2 (CLEO_MEDIA_BACKEND=r2), bucket emptied. Returns a
    boto3 client on it."""
    for k, v in R2_ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("CLEO_MEDIA_BACKEND", "r2")
    if _SESSION_MOTO is not None:
        yield _moto_bucket()
        return
    from moto import mock_aws
    with mock_aws():
        yield _moto_bucket()


@pytest.fixture
def strict_r2_http(monkeypatch):
    """R2 over real HTTP, as the browser sees it: a moto server of its own
    (R2_* env and R2_ENDPOINT_URL point at it, new jobs' media in R2)
    that answers CORS as R2 does, by the bucket's rules only. moto's
    server otherwise allows every origin itself (flask-cors, unless
    MOTO_DISABLE_GLOBAL_CORS), also a redirect-tainted fetch's Origin:
    null; and it matches a request (not a preflight) to a rule by its
    Origin alone, where R2 also needs the request's method in that rule.
    Returns a boto3 client on it. The bucket's CORS rules go again
    afterwards (moto's server and its in-process mock share their state:
    under CLEO_TEST_MEDIA=r2 the bucket is the session's)."""
    import boto3
    from moto.moto_server import werkzeug_app
    from moto.s3.responses import S3Response
    from moto.server import ThreadedMotoServer
    monkeypatch.setattr(werkzeug_app, "DISABLE_GLOBAL_CORS", True)
    by_origin = S3Response._get_cors_headers_other

    def by_origin_and_method(self):
        headers = by_origin(self)
        methods = str(headers.get("Access-Control-Allow-Methods", ""))
        return headers if self.method in [m.strip() for m in methods.split(",")] else {}
    monkeypatch.setattr(S3Response, "_get_cors_headers_other", by_origin_and_method)
    srv = ThreadedMotoServer(ip_address="127.0.0.1", port=0, verbose=False)
    srv.start()
    endpoint = f"http://127.0.0.1:{srv.get_host_and_port()[1]}"
    for k, v in R2_ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("R2_ENDPOINT_URL", endpoint)
    monkeypatch.setenv("CLEO_MEDIA_BACKEND", "r2")
    s3 = boto3.session.Session().client(
        "s3", endpoint_url=endpoint, region_name="us-east-1",
        aws_access_key_id="AK", aws_secret_access_key="SK")
    try:
        # The server's S3 app is made by its first request: now, patched.
        try:
            s3.create_bucket(Bucket=R2_BUCKET)
        except s3.exceptions.BucketAlreadyOwnedByYou:
            pass
        yield s3
    finally:
        try:
            s3.delete_bucket_cors(Bucket=R2_BUCKET)
        finally:
            srv.stop()


# ── auth ─────────────────────────────────────────────────────────────


@pytest.fixture(scope="session")
def rsa_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="session")
def jwks(rsa_key):
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(rsa_key.public_key()))
    jwk.update({"kid": KID, "use": "sig", "alg": "RS256"})
    return {"keys": [jwk]}


@pytest.fixture
def jwks_calls(monkeypatch, jwks):
    """Stub the JWKS endpoint (no network); records fetched URLs."""
    calls: list[str] = []

    def fetch_data(self):
        calls.append(self.uri)
        return jwks
    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", fetch_data)
    return calls


@pytest.fixture
def auth_on(monkeypatch, jwks_calls):
    monkeypatch.setenv("CLERK_ISSUER", ISSUER)
    return jwks_calls


@pytest.fixture
def make_token(rsa_key):
    def _make(sub="user_a", key=None, headers=None, **overrides):
        now = int(time.time())
        claims = {"iss": ISSUER, "sub": sub, "sid": "sess_1", "azp": AZP,
                  "iat": now, "nbf": now, "exp": now + 60}
        claims.update(overrides)
        claims = {k: v for k, v in claims.items() if v is not None}
        return jwt.encode(claims, key or rsa_key, algorithm="RS256",
                          headers={"kid": KID, **(headers or {})})
    return _make


@pytest.fixture
def bearer(make_token):
    def _h(sub="user_a", **kw):
        return {"Authorization": f"Bearer {make_token(sub, **kw)}"}
    return _h


# ── billing ──────────────────────────────────────────────────────────


class FakeStripe:
    """Stands in for the network under billing._stripe_request (it
    replaces billing._send), so the request building — form encoding,
    headers, the URL guard — runs for real. Serves subscriptions,
    invoices (also by id and through their invoice payments), prices,
    checkout and portal sessions and cancels from dicts and records every
    request in `calls` (form-decoded). `down` makes every call fail with
    503, `offline` with a network error; customers in `deleted_customers`
    make a checkout that names them fail like Stripe (resource_missing)."""

    def __init__(self):
        self.subs: dict[str, dict] = {}
        self.invoices: dict[str, list[dict]] = {}
        self.payments: dict[str, str] = {}  # payment intent → invoice id
        self.deleted_customers: set[str] = set()
        self.prices: dict[str, dict] = {}
        self.calls: list[StripeCall] = []
        self.down = False
        self.offline = False
        self.portal_down = False
        self.page_size = 100  # subscriptions per list page
        self.checkout_url = "https://checkout.stripe.com/c/pay/cs_live_test"

    # ── objects ──

    def sub(self, sid, status="active", price=None, *, user=None,
            signed=True, period_end=None, customer="cus_1", livemode=True,
            **fields):
        """A Subscription object as GET /v1/subscriptions/{id} returns it
        (API version 2026-11-18.endive). user: our signed metadata."""
        price = price or PRICES["pro"]
        created = fields.pop("created", 1788256800)  # 2026-09-01 10:00 UTC
        metadata = {}
        if user is not None:
            metadata["user_id"] = user
            if signed:
                metadata["sig"] = billing.checkout_signature(user)
        sub = {
            "id": sid, "object": "subscription", "livemode": livemode,
            "status": status, "customer": customer, "created": created,
            "start_date": created, "cancel_at": None,
            "cancel_at_period_end": False, "canceled_at": None,
            "ended_at": None, "trial_end": None, "metadata": metadata,
            "managed_payments": {"enabled": True},
            "items": {"object": "list", "has_more": False, "data": [{
                "id": f"si_{sid}", "object": "subscription_item",
                "price": {"id": price, "object": "price",
                          "currency": "eur", "unit_amount": 1900,
                          "recurring": {"interval": "month"}},
                "quantity": 1, "current_period_start": created,
                "current_period_end": (4070908800 if period_end is None
                                       else period_end),  # 2099-01-01
            }]},
        }
        sub.update(fields)
        self.subs[sid] = sub
        return sub

    def invoice(self, sid, reason="subscription_cycle", status="paid",
                period_start=None, created=None, proration_start=None,
                proration_end=None, payment_intent=None):
        """A paid invoice of subscription sid (newest first in lists).
        payment_intent: the PaymentIntent that paid it (GET
        /v1/invoice_payments finds the invoice by it)."""
        lines = []
        if proration_start is not None:
            lines.append({"id": "il_p", "period": {
                              "start": proration_start,
                              "end": (period_start if proration_end is None
                                      else proration_end)},
                          "parent": {"subscription_item_details": {
                              "proration": True, "subscription": sid}}})
        if period_start is not None:
            lines.append({"id": "il_s", "period": {"start": period_start,
                                                   "end": period_start + 1},
                          "parent": {"subscription_item_details": {
                              "proration": False, "subscription": sid}}})
        inv = {"id": f"in_{len(self.invoices.get(sid, []))}_{sid}",
               "object": "invoice", "billing_reason": reason,
               "status": status, "livemode": True,
               "created": created or period_start or 1788256800,
               "lines": {"object": "list", "data": lines},
               "parent": {"type": "subscription_details",
                          "subscription_details": {"subscription": sid}}}
        self.invoices.setdefault(sid, []).insert(0, inv)
        if payment_intent:
            self.payments[payment_intent] = inv["id"]
        return inv

    def _invoice_by_id(self, inv_id):
        for invs in self.invoices.values():
            for inv in invs:
                if inv["id"] == inv_id:
                    return inv
        return None

    # ── transport ──

    def paths(self, method=None):
        return [c.path for c in self.calls
                if method is None or c.method == method]

    def last(self, path):
        """The last request to `path`."""
        return [c for c in self.calls if c.path == path][-1]

    def __call__(self, req, timeout):
        url = urllib.parse.urlsplit(req.full_url)
        method = req.get_method()
        body = req.data.decode() if req.data else url.query
        params = dict(urllib.parse.parse_qsl(body, keep_blank_values=True))
        headers = {k.lower(): v for k, v in req.header_items()}
        self.calls.append(StripeCall(method, url.path, params, headers))
        if self.offline:
            raise urllib.error.URLError("connection refused")
        if self.down:
            raise self._error(req, 503, "api_error", "down")
        path = url.path
        if method == "GET" and path.startswith("/v1/subscriptions/"):
            sid = urllib.parse.unquote(path.split("/")[3])
            if sid not in self.subs:
                raise self._error(req, 404, "invalid_request_error",
                                  f"No such subscription: '{sid}'")
            return self._json(self.subs[sid])
        if method == "DELETE" and path.startswith("/v1/subscriptions/"):
            sid = urllib.parse.unquote(path.split("/")[3])
            if sid not in self.subs:
                raise self._error(req, 404, "invalid_request_error",
                                  f"No such subscription: '{sid}'",
                                  code="resource_missing", param="id")
            sub = self.subs[sid]
            if sub["status"] in ("canceled", "incomplete_expired"):
                raise self._error(req, 400, "invalid_request_error",
                                  "This subscription is already canceled.")
            now = int(time.time())
            sub.update(status="canceled", canceled_at=now, ended_at=now,
                       cancel_at=None, cancel_at_period_end=False)
            return self._json(sub)
        if method == "GET" and path == "/v1/invoice_payments":
            pi = params.get("payment[payment_intent]")
            assert params.get("payment[type]") == "payment_intent", params
            inv_id = self.payments.get(pi)
            data = [{"id": f"inpay_{inv_id}", "object": "invoice_payment",
                     "invoice": inv_id, "is_default": True,
                     "payment": {"type": "payment_intent",
                                 "payment_intent": pi},
                     "status": "paid"}] if inv_id else []
            return self._json({"object": "list", "data": data,
                               "has_more": False})
        if method == "GET" and path.startswith("/v1/invoices/"):
            inv = self._invoice_by_id(urllib.parse.unquote(path.split("/")[3]))
            if inv is None:
                raise self._error(req, 404, "invalid_request_error",
                                  "No such invoice", code="resource_missing",
                                  param="id")
            return self._json(inv)
        if method == "GET" and path == "/v1/subscriptions":
            subs = list(self.subs.values())
            after = params.get("starting_after")
            if after:
                ids = [s["id"] for s in subs]
                subs = subs[ids.index(after) + 1:]
            limit = min(int(params.get("limit", 10)), self.page_size)
            return self._json({"object": "list", "data": subs[:limit],
                               "has_more": len(subs) > limit,
                               "url": "/v1/subscriptions"})
        if method == "GET" and path == "/v1/invoices":
            invs = [i for i in self.invoices.get(params.get("subscription"), [])
                    if i["status"] == params.get("status", i["status"])]
            return self._json({"object": "list",
                               "data": invs[:int(params.get("limit", 10))],
                               "has_more": False})
        if method == "GET" and path.startswith("/v1/prices/"):
            pid = path.split("/")[3]
            if pid not in self.prices:
                raise self._error(req, 404, "invalid_request_error",
                                  f"No such price: '{pid}'")
            return self._json({"id": pid, "object": "price",
                               **self.prices[pid]})
        if method == "POST" and path == "/v1/checkout/sessions":
            if params.get("customer") in self.deleted_customers:
                raise self._error(
                    req, 400, "invalid_request_error",
                    f"No such customer: '{params['customer']}'",
                    code="resource_missing", param="customer")
            return self._json({"id": "cs_live_test",
                               "object": "checkout.session",
                               "url": self.checkout_url})
        if method == "POST" and path == "/v1/billing_portal/sessions":
            if self.portal_down:
                raise self._error(req, 500, "api_error", "portal down")
            return self._json({
                "id": "bps_test", "object": "billing_portal.session",
                "url": f"https://billing.stripe.com/p/session/"
                       f"{params['customer']}"})
        raise self._error(req, 404, "invalid_request_error",
                          f"Unrecognized request URL ({method}: {path})")

    @staticmethod
    def _json(obj) -> bytes:
        return json.dumps(obj).encode()

    @staticmethod
    def _error(req, status, etype, message, code=None, param=None):
        err = {"type": etype, "message": message}
        if code:
            err["code"] = code
        if param:
            err["param"] = param
        body = json.dumps({"error": err})
        return urllib.error.HTTPError(req.full_url, status, message, {},
                                      io.BytesIO(body.encode()))


class StripeCall(NamedTuple):
    method: str
    path: str
    params: dict      # form-decoded body (POST) or query (GET)
    headers: dict     # lower-case names


@pytest.fixture
def stripe_api(monkeypatch):
    fake = FakeStripe()
    monkeypatch.setattr(billing, "_send", fake)
    monkeypatch.setattr(billing, "clerk_email", lambda uid: None)
    return fake


@pytest.fixture
def billing_on(monkeypatch, auth_on, stripe_api):
    monkeypatch.setenv("STRIPE_SECRET_KEY", STRIPE_KEY)
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", WEBHOOK_SECRET)
    for plan, pid in PRICES.items():
        monkeypatch.setenv(f"STRIPE_PRICE_{plan.upper()}", pid)
    return stripe_api


@pytest.fixture
def enforce(monkeypatch, billing_on):
    monkeypatch.setenv("CLEO_BILLING_ENFORCE", "1")
    return billing_on


# ── phase 2: closed beta, owner, cost guard ─────────────────────────

# The owner's placeholder address (fixture owner_email). Never a real one.
OWNER_EMAIL = "owner@example.com"


@pytest.fixture
def gate(monkeypatch):
    """gate(mode="on"): CLEO_ACCESS_GATE (off | shadow | on) for this
    test; returns the mode."""
    def _set(mode: str = "on") -> str:
        monkeypatch.setenv("CLEO_ACCESS_GATE", mode)
        return mode
    return _set


@pytest.fixture
def guard(monkeypatch):
    """guard(mode="on"): CLEO_COST_GUARD (off | shadow | on) for this
    test; returns the mode."""
    def _set(mode: str = "on") -> str:
        monkeypatch.setenv("CLEO_COST_GUARD", mode)
        return mode
    return _set


@pytest.fixture
def owner_email(monkeypatch):
    """CLEO_OWNER_EMAILS = the placeholder OWNER_EMAIL; returns it."""
    monkeypatch.setenv("CLEO_OWNER_EMAILS", OWNER_EMAIL)
    return OWNER_EMAIL


class FakeClerk:
    """Stands in for the Clerk Backend API behind identity.lookup
    (fixture fake_clerk): user id → (primary address, verified). An
    unknown id has no address — (None, False); `down` makes every lookup
    fail (None, as a timeout or a 5xx would); `calls` lists the ids
    asked for (background paths must not ask)."""

    def __init__(self) -> None:
        self.users: dict[str, tuple[str | None, bool]] = {}
        self.calls: list[str] = []
        self.down = False

    def set(self, user_id: str, email: str | None,
            verified: bool = True) -> None:
        self.users[user_id] = (email, verified)

    def lookup(self, user_id: str) -> tuple[str | None, bool] | None:
        self.calls.append(user_id)
        if self.down:
            return None
        return self.users.get(user_id, (None, False))


@pytest.fixture
def fake_clerk(monkeypatch):
    """identity.lookup answered by a FakeClerk (returned), with a
    placeholder CLERK_SECRET_KEY set (the lookup needs one).
    billing.clerk_email is left alone: it reaches the fake once it
    delegates to identity.lookup (backend plan §5.1) — patching it here
    would hide a delegation that doesn't."""
    from backend import identity
    fake = FakeClerk()
    monkeypatch.setenv("CLERK_SECRET_KEY", "clerk-test-key")
    monkeypatch.setattr(identity, "lookup", fake.lookup, raising=False)
    return fake


@pytest.fixture
def beta_add():
    """beta_add(addr, *, now=None, activated_at=None, user_id="user_beta",
    note=None): approve `addr` (accounts.beta_upsert, as the admin API
    does); with `activated_at`, also its first sign-in then (the grant's
    months start). Returns the beta row."""
    from backend import identity

    def _add(addr: str, *, now: float | None = None,
             activated_at: float | None = None,
             user_id: str = "user_beta", note: str | None = None) -> dict:
        got = accounts.beta_upsert([addr], note=note, added_by="svc:admin",
                                   now=now)
        assert not got["invalid"], "beta_add: not an e-mail address"
        key = identity.normalize_email(addr)
        if activated_at is not None:
            accounts.beta_touch(key, user_id, now=activated_at)
        return accounts.beta_get(key)
    return _add


@pytest.fixture
def spent():
    """spent(owner, usd, ago=0, stage="analyze", test=False, *,
    railway=0.0, job_id=None): book `usd` of provider spend for account
    `owner` (None: anonymous) `ago` seconds ago in the spend ledger, as a
    stage would (costs.tracking). Returns the row."""
    def _spent(owner: str | None, usd: float, ago: float = 0.0,
               stage: str = "analyze", test: bool = False, *,
               railway: float = 0.0, job_id: str | None = None) -> dict:
        row_id = store.record_spend({
            "at": time.time() - ago, "owner_id": owner, "job_id": job_id,
            "stage": stage, "usd_providers": usd, "usd_railway": railway,
            "test": test})
        return next(r for r in store.spend_rows(0, include_tests=True)
                    if r["id"] == row_id)
    return _spent


def analysis_result(output_dir, duration: float = 1.0, segments=None,
                    **extra) -> dict:
    """What backend.pipeline.analyze_only returns, with small stand-in
    files in output_dir (the job's workspace): normalized.mp4, the
    editor proxy and the first preview — the worker stores them."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name, body in (("normalized.mp4", b"mezz"), ("proxy.mp4", b"proxy"),
                       ("preview.mp4", b"prev")):
        (out / name).write_bytes(body)
    res = {"normalized_path": str(out / "normalized.mp4"),
           "preview_path": str(out / "preview.mp4"),
           "segments": segments or [(0.0, duration)], "subtitles": [],
           "duration": duration, "language": "en"}
    res.update(extra)
    return res


def stripe_signature(raw: bytes, secret: str = WEBHOOK_SECRET,
                     t: int | None = None, extra: str = "") -> str:
    """A valid Stripe-Signature header for raw (signed at t, default
    now). `extra` is appended as is (more v1 / v0 entries)."""
    t = int(time.time()) if t is None else t
    v1 = hmac.new(secret.encode(), f"{t}.".encode() + raw,
                  hashlib.sha256).hexdigest()
    return f"t={t},v1={v1}" + (f",{extra}" if extra else "")


def event_payload(name: str, user_id: str | None = None,
                  signed: bool = True) -> dict:
    """A fixture event; for user_id, the checkout session's metadata and
    client_reference_id are set like billing.create_checkout does
    (signed unless signed=False)."""
    payload = json.loads((FIXTURES / name).read_text())
    if user_id is not None:
        obj = payload["data"]["object"]
        obj["metadata"] = {"user_id": user_id}
        if signed:
            obj["metadata"]["sig"] = billing.checkout_signature(user_id)
        if obj.get("object") == "checkout.session":
            obj["client_reference_id"] = user_id
    return payload


def add_sub(sid="sub_1", user_id="user_a", plan="pro", status="active",
            **fields):
    """Insert a subscription row directly (entitlement / quota tests)."""
    row = {"id": sid, "user_id": user_id, "variant_id": PRICES[plan],
           "plan": plan, "status": status, "test_mode": 0,
           "customer_id": "cus_1", "renews_at": time.time() + 20 * 86400,
           "ends_at": None, "portal_url": None, "update_payment_url": None,
           "raw_json": "{}", "created_at": time.time() - 10 * 86400,
           "ls_updated_at": time.time() - 10 * 86400}
    period_start = fields.pop("period_start", None)
    row.update(fields)
    accounts.upsert_subscription(row)
    if period_start:  # like an invoice.paid webhook
        accounts.set_period_start(sid, period_start)
    return row
