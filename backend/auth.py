"""Sign-in for the web backend: Clerk session JWTs, job ownership and
tokens for media URLs.

OFF until CLERK_ISSUER is set (e.g. https://clerk.cleocuts.com, the
Clerk Frontend API URL = the `iss` of its session tokens). While off,
every dependency here returns None and the backend behaves exactly as
before accounts existed (anonymous; a job id is all it takes).

When on:
  * `Authorization: Bearer <Clerk session token>` (RS256). Keys come from
    CLERK_JWT_KEY (PEM, networkless — recommended for production) or
    `<CLERK_ISSUER>/.well-known/jwks.json` (key set cached 5 min, so a key
    Clerk removes stops working; the last good set is kept while the
    endpoint is down). exp/nbf get 60 s leeway — a legacy upload can take longer
    than the token's 60 s lifetime and FastAPI only runs dependencies
    after the whole body has arrived. `azp` must be one of
    CLERK_AUTHORIZED_PARTIES (comma list of the web app's origins).
  * `X-Admin-Token: <CLEO_ADMIN_TOKEN>` → service user `svc:admin`: sees
    every job, no quota, may tag jobs `_cost_test` (cost_test.py).
  * <video>/<img>/<a> can't send headers, so the media routes also take
    `?t=<media token>` (GET /me hands it out): HMAC of the user id and
    the UTC day, valid that day and the next, so a player's src never
    changes during an editing session. The addresses of a finished video
    (its player's, /watch, and those of what one takes away: /download, the
    caption files) are ones that people copy and pass on: they carry the
    project's own token (`download_token`, with the project in GET
    /jobs/{id}, GET /jobs and GET /jobs/status), which has the project in
    the HMAC and is good for its files alone.

The dependencies are async: they run on the event loop instead of
taking one of the 40 threadpool tokens per request, so a starved
threadpool (preview rebuilds, downloads) can't freeze authenticated
traffic. Verifying a JWT is ~70 µs of CPU; the key comes from
CLERK_JWT_KEY or the cached key set. Only a JWKS fetch (cache expired
or unknown `kid`, every ~5 min) runs in a small thread pool of its own.

PyJWT is imported lazily: with auth off the backend runs without it.
Only backend/main.py imports this module.

Test auth (CLEO_AUTH_TEST=1, for the e2e suites and staging only):
`X-Test-User: <id>[;plan=<plan>][;email=<address>]` signs a request in
as that user — the same User a Clerk token gives, without Clerk; `plan`
(starter, pro, studio or none) overrides the user's plan; `email` is
the account's primary address, taken as verified (backend/identity.py:
it can match the owner list and the beta list, as a Clerk-verified
address would). A malformed header (bad id, unknown plan, an `email`
that isn't an address) is a 401. It turns accounts on like CLERK_ISSUER
does. Anyone could sign in as anyone with it, so it is refused where
that matters: with CLEO_ENV=production, in Railway's production
environment, or next to a live Clerk secret (sk_live_…) the API does not
start (check_test_auth in main.lifespan) and the header is ignored.

Projects of the anonymous open beta (no owner) are claimed by the first
signed-in user who opens them, until CLEO_ANON_CLAIM_UNTIL (an ISO date
or date and time, UTC unless it says otherwise, or Unix seconds; unset =
forever): after it they are missing to everyone but the service user
(anon_claims_open). A value that can't be read closes the window (and
GET /status says access_config).
"""
from __future__ import annotations

import asyncio
import functools
import hashlib
import hmac
import json
import logging
import math
import os
import re
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Mapping

from fastapi import HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from backend import accounts, gone_accounts, limits
from backend.identity import USER_AGENT, normalize_email
from backend.jobs import Job, store

DEFAULT_AUTHORIZED_PARTIES = "https://cleocuts.com,https://www.cleocuts.com"
# ... and, anywhere but in production, the web app on this machine.
_LOCAL_PARTY = "http://localhost:3000"
# Clerk tokens live 60 s; the upload body is read before we check it.
_LEEWAY_S = 60
# Media tokens: one window per UTC day, current + previous accepted.
_MEDIA_WINDOW_S = 86400
# JWKS: fetch timeout; after a failed fetch, requests fail fast for this
# long instead of each waiting out another timeout (the client holds a
# lock while fetching, so they would queue up); the last good key set
# is still served for up to _JWKS_STALE_S while the endpoint is down.
_JWKS_TIMEOUT_S = 5
_JWKS_RETRY_S = 30
_JWKS_STALE_S = 6 * 3600


@dataclass(frozen=True)
class User:
    """A signed-in caller. `email`: what the credential says — a Clerk
    token's claim (normally absent; never trusted for access) or test
    auth's `email=`. `email_verified`: True only for test auth's address
    (backend/identity.py takes it as the verified one); None otherwise —
    the access decisions read the Clerk Backend API's answer instead.
    `by_link`: known by a project's own token alone (download_user), which
    may be anybody its owner gave the address of a file to: where from
    (limits.visitor). `at_his`: the owner himself is signed in there, too
    (_SIGNED_IN_AT)."""
    id: str
    email: str | None = None
    is_service: bool = False
    email_verified: bool | None = None
    by_link: str | None = None
    at_his: bool = False


SERVICE_USER = User(id="svc:admin", is_service=True)


def issuer() -> str:
    return os.environ.get("CLERK_ISSUER", "").strip().rstrip("/")


def auth_enabled() -> bool:
    return bool(issuer()) or test_auth_enabled()


# ── test auth (CLEO_AUTH_TEST) ───────────────────────────────────────

TEST_USER_HEADER = "x-test-user"
_TEST_USER_ID = re.compile(r"^[A-Za-z0-9_.:@-]{1,128}$")
TEST_PLANS = ("starter", "pro", "studio", "none")


class TestAuthRefused(RuntimeError):
    """CLEO_AUTH_TEST=1 where it must never run (the API won't start)."""


def _test_auth_requested() -> bool:
    return os.environ.get("CLEO_AUTH_TEST", "").strip().lower() in (
        "1", "true", "yes")


def production() -> str | None:
    """Why this is the production deployment — CLEO_ENV=production, or
    Railway's production environment (RAILWAY_ENVIRONMENT_NAME, which
    Railway sets itself) — or None. Test auth is refused there, and the
    API serves no /docs, /redoc or /openapi.json (backend/main.py)."""
    if os.environ.get("CLEO_ENV", "").strip().lower() in ("production",
                                                           "prod"):
        return "CLEO_ENV=production"
    for k in ("RAILWAY_ENVIRONMENT_NAME", "RAILWAY_ENVIRONMENT"):
        if os.environ.get(k, "").strip().lower() == "production":
            return f"{k}=production"
    return None


def test_auth_refusal() -> str | None:
    """Why test auth must not run in this environment, or None."""
    why = production()
    if why:
        return why
    if os.environ.get("CLERK_SECRET_KEY", "").strip().startswith("sk_live_"):
        return "a live Clerk secret (CLERK_SECRET_KEY=sk_live_…)"
    return None


def test_auth_enabled() -> bool:
    """CLEO_AUTH_TEST=1 and not refused here (see test_auth_refusal)."""
    return _test_auth_requested() and test_auth_refusal() is None


def check_test_auth() -> None:
    """At startup: refuse to start with CLEO_AUTH_TEST=1 in production or
    next to a live Clerk secret — test auth lets anyone sign in as
    anyone. Raises TestAuthRefused."""
    if not _test_auth_requested():
        return
    why = test_auth_refusal()
    if why:
        raise TestAuthRefused(
            f"CLEO_AUTH_TEST=1 is refused with {why}: test auth lets anyone "
            "sign in as anyone. Remove CLEO_AUTH_TEST.")
    print("[auth] TEST AUTH ON — requests sign in with X-Test-User; never "
          "use this outside tests / staging", flush=True)


def _test_user(request: Request) -> User | None:
    """The user an `X-Test-User: <id>[;plan=<plan>][;email=<address>]`
    header names (test auth only; else None): `email` as the verified
    primary address (backend/identity.py). A malformed header — a bad
    id, an unknown plan, an `email` that isn't an address — is a 401."""
    raw = request.headers.get(TEST_USER_HEADER, "").strip()
    if not raw or not test_auth_enabled():
        return None
    user_id, *params = [p.strip() for p in raw.split(";")]
    opts = {k: v.strip() for k, v in
            (p.split("=", 1) for p in params if "=" in p)}
    plan = opts.get("plan", "").lower() or None
    email = opts.get("email") or None
    if (not _TEST_USER_ID.match(user_id)
            or (plan and plan not in TEST_PLANS)
            or (email is not None and normalize_email(email) is None)):
        raise _auth_required()
    accounts.set_test_plan(user_id, plan)
    return User(id=user_id, email=email,
                email_verified=True if email else None)


def authorized_parties() -> set[str]:
    """The origins whose session tokens count (`azp`):
    CLERK_AUTHORIZED_PARTIES, else the live site's, and a local web app's
    too outside production()."""
    raw = os.environ.get("CLERK_AUTHORIZED_PARTIES", "").strip()
    if not raw:
        raw = DEFAULT_AUTHORIZED_PARTIES
        if production() is None:
            raw += "," + _LOCAL_PARTY
    return {p.strip().rstrip("/") for p in raw.split(",") if p.strip()}


# ── JWT ──────────────────────────────────────────────────────────────

_jwks_lock = threading.Lock()
_jwks: tuple[str, Any] | None = None  # (url, PyJWKClient)
# JWKS fetches (network, up to _JWKS_TIMEOUT_S) run here, off the event
# loop and off the request threadpool.
_JWKS_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="jwks")


def _make_jwks_client(url: str):
    """PyJWKClient without its per-kid LRU cache (`cache_keys`): that one
    never expires, so a key Clerk removed from its JWKS (rotation after a
    leak) stayed trusted until the process restarted. Only the key set
    is cached (5 min). To not trade that for outages, the last good set
    is served while the endpoint fails, and after a failure requests
    fail fast for _JWKS_RETRY_S instead of queueing on the fetch lock."""
    import jwt

    class _Client(jwt.PyJWKClient):
        _last_good: tuple[float, Any] | None = None
        _failed_at = float("-inf")

        def _stale(self, now: float):
            if self._last_good and now - self._last_good[0] < _JWKS_STALE_S:
                return self._last_good[1]
            return None

        def fetch_data(self):
            now = time.monotonic()
            if now - self._failed_at < _JWKS_RETRY_S:
                stale = self._stale(now)
                if stale is not None:
                    return stale
                raise jwt.PyJWKClientConnectionError(
                    "JWKS unreachable (retrying shortly)")
            try:
                data = super().fetch_data()
            except jwt.PyJWKClientConnectionError:
                self._failed_at = now
                stale = self._stale(now)
                if stale is not None:
                    print("[auth] JWKS fetch failed — using the last good "
                          "key set", flush=True)
                    return stale
                raise
            self._last_good = (now, data)
            return data

    return _Client(url, cache_keys=False, lifespan=300,
                   headers={"User-Agent": USER_AGENT},
                   timeout=_JWKS_TIMEOUT_S)


def _jwks_client(url: str):
    global _jwks
    with _jwks_lock:
        if _jwks is None or _jwks[0] != url:
            _jwks = (url, _make_jwks_client(url))
        return _jwks[1]


@functools.lru_cache(maxsize=1)
def _read_pem(pem: str):
    import jwt
    return jwt.get_algorithm_by_name("RS256").prepare_key(pem)


def _pem_key():
    pem = os.environ.get("CLERK_JWT_KEY", "").strip()
    # Env UIs often keep the PEM on one line with literal "\n".
    return _read_pem(pem.replace("\\n", "\n")) if pem else None


def _signing_key(token: str):
    pem = _pem_key()
    if pem:
        return pem
    url = f"{issuer()}/.well-known/jwks.json"
    return _jwks_client(url).get_signing_key_from_jwt(token).key


def _checked_header(token: str) -> dict[str, Any]:
    import jwt
    header = jwt.get_unverified_header(token)
    if header.get("typ", "JWT") != "JWT":  # e.g. OAuth "at+jwt"
        raise jwt.InvalidTokenError("wrong token type")
    if header.get("cat") == "cl_B7d4PD333AAA":  # Clerk M2M token
        raise jwt.InvalidTokenError("machine token")
    return header


def _cached_signing_key(header: dict[str, Any], expired: bool = False):
    """The key for a token with this header if it is at hand without any
    I/O — CLERK_JWT_KEY, or the `kid` in the unexpired cached key set
    (`expired`: in the last one, however old) — else None (then
    verify_token fetches, in _JWKS_POOL). Reads the cache directly:
    PyJWKClient holds its lock during a fetch, which must not block the
    event loop."""
    pem = _pem_key()
    if pem:
        return pem
    url = f"{issuer()}/.well-known/jwks.json"
    with _jwks_lock:
        entry = _jwks
    if entry is None or entry[0] != url:
        return None
    cache = getattr(entry[1], "jwk_set_cache", None)
    jwk_set = cache.get() if cache is not None else None
    if jwk_set is None and expired:
        last = getattr(cache, "jwk_set_with_timestamp", None)
        jwk_set = last and last.get_jwk_set()
    if jwk_set is None:
        return None
    if isinstance(jwk_set, dict):  # older PyJWT caches the raw payload
        try:
            import jwt
            jwk_set = jwt.PyJWKSet.from_dict(jwk_set)
        except Exception:
            return None
    kid = header.get("kid")
    for key in getattr(jwk_set, "keys", ()):
        if (key.key_id and key.key_id == kid
                and getattr(key, "public_key_use", None) in ("sig", None)):
            return key.key
    return None


def verify_token(token: str) -> dict[str, Any]:
    """Claims of a valid Clerk session token; raises jwt.InvalidTokenError
    (or PyJWKClientError when the keys can't be fetched). Blocking: may
    fetch the JWKS."""
    _checked_header(token)
    return _decode(token, _signing_key(token))


async def verify_token_async(token: str) -> dict[str, Any]:
    """verify_token for the event loop: on the loop when the key is
    cached (the normal case), otherwise in _JWKS_POOL."""
    key = _cached_signing_key(_checked_header(token))
    if key is None:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(_JWKS_POOL, verify_token, token)
    return _decode(token, key)


def _decode(token: str, key) -> dict[str, Any]:
    import jwt
    claims = jwt.decode(
        token,
        key,
        algorithms=["RS256"],
        issuer=issuer(),
        leeway=_LEEWAY_S,
        options={"require": ["exp", "iat", "sub", "iss", "sid"],
                 "verify_aud": False},
    )
    azp = (claims.get("azp") or "").rstrip("/")
    if not azp or azp not in authorized_parties():
        raise jwt.InvalidTokenError(f"azp {claims.get('azp')!r} not allowed")
    if claims.get("sts") == "pending":
        raise jwt.InvalidTokenError("session pending")
    if not isinstance(claims.get("sub"), str) or not claims["sub"]:
        raise jwt.InvalidTokenError("no subject")
    return claims


def _auth_required() -> HTTPException:
    # Always 401 for credential problems — the frontend treats 404 as
    # "project gone" and would drop it.
    return HTTPException(401, "auth_required")


def _admin_user(request: Request) -> User | None:
    expected = os.environ.get("CLEO_ADMIN_TOKEN", "")
    got = request.headers.get("x-admin-token", "")
    if expected and got and hmac.compare_digest(
            got.encode("latin-1", "replace"), expected.encode()):
        return SERVICE_USER
    return None


def admin_request(request: Request) -> bool:
    """The request carries the right X-Admin-Token — also while accounts
    are off, where the token signs nobody in (current_user is None): the
    cost test's job tag and its job check (backend/main.py)."""
    return _admin_user(request) is not None


async def _bearer_user(request: Request) -> User | None:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        return None
    try:
        claims = await verify_token_async(token)
    except Exception as e:  # invalid, expired, JWKS unreachable, ...
        if type(e).__name__ != "ExpiredSignatureError":
            # repr + cut: messages can quote the token's (unverified)
            # header, e.g. a `kid` with newlines forging log lines.
            print(f"[auth] token rejected: {type(e).__name__}: "
                  f"{str(e)[:120]!r}", flush=True)
        raise _auth_required() from None
    email = claims.get("email")
    return User(id=claims["sub"],
                email=email if isinstance(email, str) else None)


def log_status() -> None:
    """Called at startup: recommend the networkless key, and warm the
    JWKS cache in the background so the first request doesn't wait.
    (Test auth announces itself in check_test_auth.)"""
    if not issuer():
        return
    if os.environ.get("CLERK_JWT_KEY", "").strip():
        print("[auth] on — tokens verified with CLERK_JWT_KEY", flush=True)
        return
    url = f"{issuer()}/.well-known/jwks.json"
    print(f"[auth] on — tokens verified with keys from {url}. Recommended "
          "for production: set CLERK_JWT_KEY (Clerk Dashboard → API Keys → "
          "JWT public key), then sign-in doesn't depend on reaching Clerk.",
          flush=True)

    def warm():
        try:
            _jwks_client(url).get_jwk_set()
        except Exception as e:
            print(f"[auth] JWKS prefetch failed: {str(e)[:120]!r}",
                  flush=True)
    threading.Thread(target=warm, daemon=True).start()


# ── FastAPI dependencies (async, see the module docstring) ───────────


async def _refuse_gone(user: User) -> None:
    """401 account_deleted for an account whose deletion has begun
    (backend/gone_accounts.py). A token outlives the sign-in by up to a
    minute, and _LEEWAY_S; a page left open goes on asking. A code of its
    own, so that the page can say why it is signed out."""
    if gone_accounts.time_to_read():
        await run_in_threadpool(gone_accounts.refresh)
    if gone_accounts.known(user.id):
        raise HTTPException(401, "account_deleted")


# Where accounts were signed in: (account, limits.visitor), those not seen for
# longest forgotten first. A player and a download link have the project's
# token alone, the owner's as anybody else's; this tells his apart.
_SIGNED_IN_AT: OrderedDict[tuple[str, str], None] = OrderedDict()


def _note_where(user: User, request: Request) -> None:
    where = (user.id, limits.visitor(request.scope) or "-")
    _SIGNED_IN_AT[where] = None
    _SIGNED_IN_AT.move_to_end(where)
    while len(_SIGNED_IN_AT) > limits.MAX_KEYS:
        _SIGNED_IN_AT.popitem(last=False)


async def current_user(request: Request) -> User | None:
    """The caller. None only while auth is off (anonymous, as before
    accounts); otherwise a verified user or 401 auth_required (401
    account_deleted: _refuse_gone)."""
    if not auth_enabled():
        return None
    user = (_admin_user(request) or _test_user(request)
            or await _bearer_user(request))
    if user is None:
        raise _auth_required()
    await _refuse_gone(user)
    _note_where(user, request)      # (always on the event loop: no lock)
    return user


async def require_user(request: Request) -> User:
    """For routes that only exist with accounts: 404 not_available while
    auth is off (the frontend then keeps using localStorage)."""
    if not auth_enabled():
        raise HTTPException(404, "not_available")
    return await current_user(request)


async def media_user(request: Request) -> User | None:
    """current_user, or the `t` media token for <video>/<img>/<a> URLs."""
    return await _media_user(request)


async def download_user(job_id: str, request: Request) -> User | None:
    """media_user for a project's finished video (/watch) and the files one
    takes away of it (/download, the caption files): `t` may also be this
    project's download token."""
    return await _media_user(request, job_id)


async def _media_user(request: Request,
                      job_id: str | None = None) -> User | None:
    if not auth_enabled():
        return None
    user = _admin_user(request) or _test_user(request)
    if user is None:
        try:
            user = await _bearer_user(request)
        except HTTPException:
            if not request.query_params.get("t"):
                raise
    if user is None and request.query_params.get("t"):
        # The media secret may have to be read from the accounts DB.
        user = await run_in_threadpool(_media_token_user, request, job_id)
    if user is None:
        raise _auth_required()
    await _refuse_gone(user)
    return user


# ── media tokens ─────────────────────────────────────────────────────


def _window(now: float | None = None) -> int:
    return int((time.time() if now is None else now) // _MEDIA_WINDOW_S)


# The secret as last read from the accounts DB (who_asks).
_media_key: str | None = None


def _media_secret() -> str:
    global _media_key
    _media_key = accounts.media_secret()
    return _media_key


def _media_sig(user_id: str, window: int, job_id: str | None = None,
               key: str | None = None) -> str:
    msg = f"u={user_id}&w={window}"
    if job_id is not None:
        msg = f"download={job_id}&{msg}"
    return hmac.new((key or _media_secret()).encode(), msg.encode(),
                    hashlib.sha256).hexdigest()


def media_token(user_id: str, now: float | None = None) -> str:
    """Token for the media routes: `<user id>.<day>.<hmac>`. The same all
    UTC day, so the URL of a playing <video> never has to change."""
    w = _window(now)
    return f"{user_id}.{w}.{_media_sig(user_id, w)}"


def download_tokens(user_id: str, job_ids: list[str],
                    now: float | None = None) -> dict[str, str]:
    """{job id: the token in the addresses of its files}: a media token
    that opens these files of this project and nothing else
    (download_user)."""
    if not job_ids:
        return {}
    w, key = _window(now), _media_secret()
    return {job_id: f"{user_id}.{w}.{_media_sig(user_id, w, job_id, key)}"
            for job_id in job_ids}


def verify_media_token(token: str, now: float | None = None,
                       job_id: str | None = None,
                       key: str | None = None) -> str | None:
    """User id of a valid media token (issued today or yesterday); with
    `job_id` also of that project's download token. `key`: the media
    secret, else it is read."""
    try:
        user_id, w_str, sig = token.rsplit(".", 2)
        w = int(w_str)
    except ValueError:
        return None
    if not user_id or w not in (_window(now), _window(now) - 1):
        return None
    given, key = sig.encode("latin-1", "replace"), key or _media_secret()
    if not any(hmac.compare_digest(
            given, _media_sig(user_id, w, of, key).encode())
            for of in {None, job_id}):      # None: the account's
        return None
    return user_id


def _media_token_user(request: Request,
                      job_id: str | None = None) -> User | None:
    token = request.query_params.get("t")
    if not token:
        return None
    key = _media_secret()
    user_id = verify_media_token(token, job_id=job_id, key=key)
    if user_id is None:
        raise _auth_required()
    if verify_media_token(token, key=key) is not None:
        return User(id=user_id)
    where = limits.visitor(request.scope) or "-"
    return User(id=user_id, by_link=where,
                at_his=(user_id, where) in _SIGNED_IN_AT)


# ── who asks, in front of everything ─────────────────────────────────


# No session token is longer: it has to fit into a cookie.
_MAX_TOKEN = 4096


@functools.lru_cache(maxsize=2048)
def _session(token: str) -> tuple[str, float]:
    """The account of a valid session token, and until when it is one.
    Raises for every other: only what is valid is remembered. Its signature
    is checked before anything else, and a forged one costs no more."""
    import jwt
    from jwt.utils import base64url_decode
    signed, _, signature = token.rpartition(".")
    if len(token) > _MAX_TOKEN:
        raise ValueError("too long")
    header = json.loads(base64url_decode(signed.partition(".")[0]))
    key = _cached_signing_key(header, expired=True)
    if key is None or not jwt.get_algorithm_by_name("RS256").verify(
            signed.encode(), key, base64url_decode(signature)):
        raise ValueError("forged, or its key would have to be fetched")
    _checked_header(token)
    claims = _decode(token, key)
    return claims["sub"], float(claims["exp"]) + _LEEWAY_S


def who_asks(scope: Mapping[str, Any]) -> str | None:
    """The account a request's token names, for limits.RequestCeiling. It
    asks on the event loop, before anything else is known of the request:
    so nothing is fetched and no database asked, and None is also a token
    that can't be told without. Whoever comes with a project's own token,
    which its owner may have given to anybody, is told apart from him."""
    if not auth_enabled():
        return None
    request = Request(scope)
    try:
        user = _test_user(request)
        if user is not None:
            return user.id
        scheme, _, token = request.headers.get("authorization", ""
                                               ).partition(" ")
        if scheme.lower() == "bearer":
            user_id, until = _session(token.strip())
            if time.time() < until:
                return user_id
    except Exception:
        pass        # not a valid one
    token = request.query_params.get("t")
    if not token or _media_key is None:
        return None
    user_id = verify_media_token(token, key=_media_key)
    if user_id is None:
        job_id = str(scope.get("path") or "").split("/")[2:3]
        user_id = verify_media_token(token, job_id="".join(job_id),
                                     key=_media_key)
        user_id = user_id and f"link:{user_id}"
    return user_id


# ── job ownership ────────────────────────────────────────────────────


def anon_claim_until() -> tuple[float | None, bool]:
    """CLEO_ANON_CLAIM_UNTIL as (Unix seconds, readable): (None, True)
    when unset or empty (claims stay open), (None, False) when it can't
    be read. An ISO date ("2027-01-02": its midnight) or date and time,
    UTC unless it carries an offset ("Z", "+01:00"), or Unix seconds."""
    raw = os.environ.get("CLEO_ANON_CLAIM_UNTIL", "").strip()
    if not raw:
        return None, True
    try:
        seconds = float(raw)
    except ValueError:
        seconds = None
    if seconds is not None:
        return (seconds, True) if math.isfinite(seconds) else (None, False)
    try:
        at = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None, False
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return at.timestamp(), True


def anon_claims_open(now: float | None = None) -> bool:
    """May a signed-in user still claim a job without an owner (a project
    of the anonymous open beta: get_owned_job, GET /jobs/status, POST
    /me/claim in backend/main.py)? Until CLEO_ANON_CLAIM_UNTIL (unset:
    always); from then on such jobs are missing to everyone but the
    service user. A value that can't be read closes the window (fail
    closed; GET /status access_config says so). Claiming never grants
    paid work (backend/access.py)."""
    until, readable = anon_claim_until()
    if not readable:
        return False
    if until is None:
        return True
    return (time.time() if now is None else now) < until


def get_owned_job(job_id: str, user: User | None,
                  without: Iterable[str] = (),
                  read: Callable[[Job], None] | None = None) -> Job:
    """The job if `user` may see it, else 404 (same as a missing job, so
    ids of other people's projects don't leak). Beta jobs without an
    owner are claimed by the first signed-in user who opens them — the
    job id was the only key to them until now — while anon_claims_open().
    `without`: what of it needn't be read (jobs.TRANSCRIPT). `read` is
    told of the job that was read, also if it isn't the user's."""
    job = store.get(job_id, without)
    if job is None:
        raise HTTPException(404, "job not found")
    if read is not None:
        read(job)
    if user is None or user.is_service:
        return job
    if job.owner_id is None:
        if not anon_claims_open():
            raise HTTPException(404, "job not found")
        owner = store.claim(job_id, user.id)
        if owner == user.id:
            job.owner_id = owner
            print(f"[auth] {user.id} claimed beta job {job_id}", flush=True)
            return job
        raise HTTPException(404, "job not found")
    if job.owner_id == user.id:
        return job
    raise HTTPException(404, "job not found")


def upload_prefix(user: User | None) -> str:
    """R2 key prefix for a caller's uploads (`uploads/<user id>/`)."""
    if user is None:
        return "uploads/"
    return "uploads/" + re.sub(r"[^A-Za-z0-9_-]", "-", user.id) + "/"


# ── logging ──────────────────────────────────────────────────────────

_TOKEN_RE = re.compile(r"([?&]t=)[^&\s\"]*")


class RedactMediaTokens(logging.Filter):
    """Blank `t=` query values in uvicorn access-log lines, so media
    tokens don't end up in Railway's logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and record.args:
            record.args = tuple(
                _TOKEN_RE.sub(r"\1[redacted]", a) if isinstance(a, str) else a
                for a in record.args)
        elif isinstance(record.msg, str) and "t=" in record.msg:
            record.msg = _TOKEN_RE.sub(r"\1[redacted]", record.msg)
        return True


def install_log_filter() -> None:
    logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, RedactMediaTokens) for f in logger.filters):
        logger.addFilter(RedactMediaTokens())
