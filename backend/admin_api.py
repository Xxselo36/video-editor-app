"""The owner's admin API (phase 2, backend plan §5.9): the dashboard's
overview, the beta list, the accounts and the running / failed videos,
on `router`, which backend/main.py includes in the app.

    GET  /admin/overview?tz=Europe/Berlin   the dashboard's first screen
    GET  /admin/beta                        the beta list
    POST /admin/beta         {emails, note?}          approve addresses
    POST /admin/beta/remove  {emails, forget?}        take them off
    GET  /admin/users?limit=&offset=&sort=&access=&tz=
    POST /admin/users/search  {q}  (and the parameters of the list)
    GET  /admin/jobs?view=running|failed&limit=

Who may call (require_owner): the X-Admin-Token of CLEO_ADMIN_TOKEN
(scripts, CI, and the bootstrap before the owner's sign-in is
recognized) — compared as bytes (auth.admin_request) — or the owner's
own sign-in (access.is_owner: a verified e-mail in CLEO_OWNER_EMAILS).
With accounts off everyone else gets 404; with them on, a request
without a valid sign-in 401 auth_required and anyone who isn't the
owner 404 (as if the routes weren't there). The token-only /admin/*
routes of before (costs, metrics, queue, capacity, sentry-test) stay in
backend/main.py.

What is sent, and what never is:
  * every answer, errors included, says Cache-Control: no-store
    (_NoStore);
  * e-mail addresses travel in JSON bodies only, never in a path or a
    query string (Railway's access log prints URLs);
  * rows are built from allow-lists of fields (never Job.to_dict or a
    whole database row), and every payload passes a deny-list on its way
    out (_clean): no secret or env value (only booleans such as
    "owner configured"; the owner list itself is never echoed), no media
    token, presigned URL, upload ticket or storage key, no IP address or
    `who` hash, nothing of a video's content (edit doc, segments, words,
    subtitles, post text, hashtags, title, file name), no raw error
    text, no settings;
  * the log says counts and exception classes only — never an address.

Where the numbers come from: costs from the spend ledger (the `spend`
table, booked by costs.tracking per stage: provider USD apart from the
Railway estimate) — never by walking the jobs; the per-account guard's
budgets and breaker from backend/guard.py; who has access from
backend/access.py (describe, owner_ids, config_problem); the beta rows,
accounts and minutes from backend/accounts.py; failures from the
job_events log (kept EVENTS_KEEP_DAYS, so deleted videos count); GET
/status's codes from backend/main.py (status_report, cached a minute).
The overview and the lists read each accounts table once per request
(accounts.preloaded), however many accounts there are; a page of the
users list reads the ledger once more per row on it (its budget).
"""
from __future__ import annotations

import bisect
import math
import os
import re
import sys
import time
import unicodedata
from collections import Counter
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Any, Callable
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend import (access, accounts, auth, billing, contracts, costs, errors,
                     gone_accounts, guard, identity)
from backend.auth import User
from backend.db import ts
from backend.jobs import RUNNING_STATUSES, store

DAY = 86400.0
NO_STORE = {"Cache-Control": "no-store"}

# Request limits.
MAX_EMAILS = 50                 # addresses per POST
SEARCH_MAX = 200                # characters somebody looks for
TZ_MAX_MIN = 840                # tz_offset_min: UTC-14 … UTC+14
USERS_MAX_LIMIT = 500
JOBS_MAX_LIMIT = 500

USER_SORTS = ("usd_30d", "last_seen", "minutes", "created")
ACCESS_FILTERS = ("all", "owner", "plan", "beta", "none")
ACCESS_SOURCES = ("owner", "plan", "beta")
JOB_VIEWS = ("running", "failed")

# The failure events of the videos view (job_events kinds).
_FAILURE_KINDS = ("analysis_failed", "analysis_refused", "render_failed")
# A refusal of the account, not of the file or of us: no access, no
# minutes left, the per-account cost guard (deferred charges refused by
# the length gate, backend/main.py _length_gate).
_ACCOUNT_CODES = frozenset({"no_access", "subscription_required",
                            "quota_exceeded", "usage_limit"})

# How loud a warning is: "danger" — something is broken or everyone is
# held back; "warn" — worth a look. GET /status's codes first, then the
# dashboard's own; within a level in this order.
_WARNING_LEVELS: dict[str, str] = {
    "status_error": "danger", "spend_cap": "danger",
    "breaker_open": "danger", "analyses_failing": "danger",
    "access_config": "danger", "groq_key": "danger",
    "modal_high": "danger",
    "backup_stale": "danger", "cleanup_failing": "danger",
    "groq_low": "warn", "ears_failed": "warn", "modal_half": "warn",
    "spend_high": "warn", "anthropic_key": "warn",
    "user_at_limit": "warn", "user_near_limit": "warn",
    "identity_lookup_failing": "warn", "shadow_refusals": "warn",
    "guard_off": "warn", "contract_cases": "warn",
}
_WARNING_ORDER = tuple(_WARNING_LEVELS)


# ── what never leaves (backend plan §5.9) ───────────────────────────

# Keys no payload may carry, at any depth: a video's content, files and
# keys of storage, secrets, tokens, tickets, addresses of the network,
# the beta rows' internals. The payloads are built from allow-lists, so
# one of these can only come from a bug: _clean refuses the answer.
# (Maps keyed by data — codes, stages — are sent as lists of objects,
# so no stored value ever becomes a key.)
_DENY_KEYS = frozenset({
    "doc", "segments", "words", "subtitles", "edited_phrases", "phrases",
    "transcript", "text", "social_caption", "social_caption_edited",
    "social_hashtags", "hashtags", "hook_clips", "filename", "title",
    "error", "message", "settings", "input_path", "output_path",
    "normalized_path", "preview_path", "outputs", "output_keys", "url",
    "urls", "media_token", "ticket", "tickets", "token", "secret",
    "password", "raw_json", "portal_url", "update_payment_url", "ip",
    "who", "grant_id", "added_by", "email_norm",
})
_DENY_SUFFIXES = ("_key", "_keys", "_url", "_urls", "_path", "_token",
                  "_secret", "_ticket")
# Values that look like a secret (as backend/observability.py scrubs
# them for Sentry): Stripe keys and webhook secrets, Anthropic / Groq /
# OpenAI keys, AWS access keys, JWTs, presigned URLs.
_SECRET_VALUE = re.compile(
    r"\b(?:(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{8,}"
    r"|whsec_[A-Za-z0-9+/=_-]{8,}|sk-ant-[A-Za-z0-9_-]{8,}"
    r"|sk-[A-Za-z0-9_-]{16,}|gsk_[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16})"
    r"|\beyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\."
    r"|X-Amz-(?:Signature|Credential)=")
# Env values that are never echoed, whatever they look like.
_SECRET_ENV = ("CLEO_ADMIN_TOKEN", "CLERK_SECRET_KEY", "CLERK_JWT_KEY",
               "STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET",
               "CLEO_MEDIA_SECRET", "DATABASE_URL", "R2_SECRET_ACCESS_KEY",
               "R2_ACCESS_KEY_ID", "ANTHROPIC_API_KEY", "GROQ_API_KEY",
               "MODAL_TOKEN_ID", "MODAL_TOKEN_SECRET", "SENTRY_DSN")
FILTERED = "[filtered]"


class _Leak(Exception):
    """A payload carried a key the deny-list refuses (a bug in a
    serializer): the request fails instead of sending it."""


def denied_key(key: str) -> bool:
    k = key.lower()
    return k in _DENY_KEYS or k.endswith(_DENY_SUFFIXES)


def secret_value(value: str, secrets_: set[str] | None = None) -> bool:
    """Is `value` a secret env value of this server, or does it look like
    a secret (an address — the payloads' only free text besides the
    owner's notes — never does)?"""
    if secrets_ is None:
        secrets_ = _env_secrets()
    if value in secrets_:
        return True
    return "@" not in value and bool(_SECRET_VALUE.search(value))


def _env_secrets() -> set[str]:
    return {v for v in (os.environ.get(k, "").strip() for k in _SECRET_ENV)
            if len(v) >= 6}


def _clean(payload: Any) -> Any:
    """`payload` after a walk through all of it: a key of the deny-list
    raises _Leak; a string value that is or looks like a secret is
    replaced by FILTERED (a note the owner typed could look like one;
    counted in the log, never shown)."""
    secrets_ = _env_secrets()
    filtered = 0

    def walk(value: Any, depth: int) -> Any:
        nonlocal filtered
        if depth > 12:
            raise _Leak("nested too deep")
        if isinstance(value, dict):
            out = {}
            for k, v in value.items():
                if not isinstance(k, str) or denied_key(k):
                    raise _Leak(f"key {k!r}")
                out[k] = walk(v, depth + 1)
            return out
        if isinstance(value, (list, tuple)):
            return [walk(v, depth + 1) for v in value]
        if isinstance(value, str) and secret_value(value, secrets_):
            filtered += 1
            return FILTERED
        return value
    out = walk(payload, 0)
    if filtered:
        print(f"[admin] {filtered} secret-looking value(s) filtered",
              flush=True)
    return out


def _send(payload: Any) -> Any:
    """The answer of a route, through the deny-list (_clean): a key it
    refuses is a 500 server_error (the key in the log, never a value)."""
    try:
        return _clean(payload)
    except _Leak as e:
        print(f"[admin] answer refused by the deny-list: {e}", flush=True)
        raise HTTPException(500, "server_error") from None


# ── routes: no-store everywhere, the owner or the token ─────────────


class _NoStore(APIRoute):
    """Every answer of these routes says Cache-Control: no-store — the
    refusals (401, 404, 400, 422) too: they come from the same URLs."""

    def get_route_handler(self) -> Callable:
        handler = super().get_route_handler()

        async def no_store(request: Request):
            try:
                response = await handler(request)
            except StarletteHTTPException as e:
                e.headers = {**(e.headers or {}), **NO_STORE}
                raise
            except RequestValidationError as e:
                raise HTTPException(422, jsonable_encoder(e.errors()),
                                    headers=NO_STORE) from None
            response.headers.update(NO_STORE)
            return response
        return no_store


router = APIRouter(route_class=_NoStore)


def _not_found() -> HTTPException:
    return HTTPException(404, "not_found", headers=NO_STORE)


async def require_owner(request: Request) -> User:
    """The caller of an owner route, or the refusal (backend plan §5.9):
    the right X-Admin-Token (bytes compare, auth.admin_request) → the
    service user, also while accounts are off; else accounts off → 404;
    no or a bad sign-in → 401 auth_required (auth.current_user); the
    owner (access.is_owner, in the threadpool: it may ask Clerk) → the
    user; anyone else → 404, as if the route weren't there."""
    if auth.admin_request(request):
        return auth.SERVICE_USER
    if not auth.auth_enabled():
        raise _not_found()
    user = await auth.current_user(request)
    if (user is not None and not user.is_service
            and await run_in_threadpool(access.is_owner, user)):
        return user
    raise _not_found()


def _bad(field: str, **params: Any) -> HTTPException:
    """400 invalid_payload naming the field (and its limit)."""
    return HTTPException(400, {"code": "invalid_payload", "field": field,
                               **params}, headers=NO_STORE)


def _int_param(request: Request, name: str, default: int, lo: int,
               hi: int) -> int:
    raw = request.query_params.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        raise _bad(name, min=lo, max=hi) from None
    if not lo <= value <= hi:
        raise _bad(name, min=lo, max=hi)
    return value


def _choice_param(request: Request, name: str, default: str,
                  choices: tuple[str, ...]) -> str:
    raw = (request.query_params.get(name) or "").strip().lower()
    if not raw:
        return default
    if raw not in choices:
        raise _bad(name, choices=list(choices))
    return raw


def _tz_param(request: Request) -> tzinfo:
    """Whose midnight "today" starts at. `tz`: the dashboard's time zone by
    its name ("Europe/Berlin"), so that a day in which the clocks change
    begins at its own midnight, too. Without a name we know, a fixed
    offset beside it, tz_offset_min: minutes east of UTC (UTC+1 → 60; the
    negated JavaScript getTimezoneOffset())."""
    offset = _int_param(request, "tz_offset_min", 0, -TZ_MAX_MIN, TZ_MAX_MIN)
    name = (request.query_params.get("tz") or "").strip()
    if name:
        try:
            return ZoneInfo(name)
        except (KeyError, ValueError, OSError):  # unknown, a path, too long
            pass
    return timezone(timedelta(minutes=offset))


async def _json_body(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400, "invalid_json", headers=NO_STORE) from None
    if not isinstance(body, dict):
        raise _bad("body")
    return body


def _emails_field(body: dict[str, Any]) -> list[Any]:
    """body["emails"]: a list of 1 … MAX_EMAILS entries (an entry that is
    no address is an outcome of its own, not a refusal of the request)."""
    emails = body.get("emails")
    if not isinstance(emails, list) or not 1 <= len(emails) <= MAX_EMAILS:
        raise _bad("emails", min=1, max=MAX_EMAILS)
    return emails


def _by(who: User) -> str:
    """Who changed the list (beta_emails.added_by): the owner's account,
    or the token's service user."""
    return who.id


@router.get("/admin/overview")
def admin_overview(request: Request, who: User = Depends(require_owner)):
    """The dashboard's first screen in one answer: switches, identity,
    costs (today since the reader's midnight: _tz_param, 7 and 30
    days, the 30-day series), the cost guard, the gate's would-be
    refusals, videos, beta and account counts, warnings, revenue."""
    return _send(overview(time.time(), _tz_param(request)))


@router.get("/admin/beta")
def admin_beta(request: Request, who: User = Depends(require_owner)):
    """The beta list: every address with its state and, while its grant
    runs, the current grant month's minutes."""
    return _send(beta_report(time.time()))


@router.post("/admin/beta")
async def admin_beta_add(request: Request,
                         who: User = Depends(require_owner)):
    """Approve addresses: {"emails": [...], "note": "..."} → per address
    (by its position) added / reactivated / already / invalid."""
    body = await _json_body(request)
    emails = _emails_field(body)
    note = body.get("note")
    if note is not None and (not isinstance(note, str)
                             or len(note) > accounts.BETA_NOTE_MAX):
        raise _bad("note", max=accounts.BETA_NOTE_MAX)
    return _send(await run_in_threadpool(beta_add, emails, note, _by(who)))


@router.post("/admin/beta/remove")
async def admin_beta_remove(request: Request,
                            who: User = Depends(require_owner)):
    """Take addresses off: {"emails": [...], "forget": false} → per
    address removed / forgotten (the row deleted: a deletion request) /
    not_found. New uploads stop at once; running work finishes."""
    body = await _json_body(request)
    emails = _emails_field(body)
    forget = body.get("forget", False)
    if not isinstance(forget, bool):
        raise _bad("forget")
    return _send(await run_in_threadpool(beta_remove, emails, forget,
                                         _by(who)))


@router.get("/admin/users")
def admin_users(request: Request, who: User = Depends(require_owner)):
    """The accounts with their access, minutes, provider spend against
    the cost guard's budgets and videos; filtered (access), sorted and
    paged."""
    return _users(request)


@router.post("/admin/users/search")
async def admin_users_search(request: Request,
                             who: User = Depends(require_owner)):
    """The same list, of the accounts that somebody's address, name or
    number leads to (_finder): {"q": "…"}. In the body, for it is an
    address most of the time. Each row says whose contract it has
    (`buyer`), or the owner would not know why it is there."""
    q = (await _json_body(request)).get("q")
    if (not isinstance(q, str) or len(q) > SEARCH_MAX
            or not identity.as_typed(q)):
        raise _bad("q", min=1, max=SEARCH_MAX)
    return await run_in_threadpool(_users, request, q)


def _users(request: Request, q: str | None = None) -> Any:
    limit = _int_param(request, "limit", 100, 1, USERS_MAX_LIMIT)
    offset = _int_param(request, "offset", 0, 0, 10**9)
    sort = _choice_param(request, "sort", "usd_30d", USER_SORTS)
    which = _choice_param(request, "access", "all", ACCESS_FILTERS)
    return _send(users_report(time.time(), limit=limit, offset=offset,
                              sort=sort, access_filter=which,
                              tz=_tz_param(request), q=q))


@router.get("/admin/jobs")
def admin_jobs(request: Request, who: User = Depends(require_owner)):
    """The videos being worked on now (view=running) or that failed in
    the last 7 days, deleted ones included (view=failed)."""
    view = _choice_param(request, "view", "running", JOB_VIEWS)
    limit = _int_param(request, "limit", 50, 1, JOBS_MAX_LIMIT)
    now = time.time()
    if view == "running":
        return _send(running_report(now, limit))
    return _send(failed_report(now, limit))


# ── small helpers ────────────────────────────────────────────────────


def _iso(t: Any) -> str | None:
    v = _num(t)
    return accounts.iso(v) if v and v > 0 else None


def _num(value: Any) -> float | None:
    """A finite number as float, else None (also for bools)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _usd(value: Any) -> float | None:
    v = _num(value)
    return None if v is None else round(v, 4)


def _count(value: Any) -> int | None:
    v = _num(value)
    return None if v is None else int(v)


def _text(value: Any, choices: tuple[str, ...] | frozenset[str]
          | dict | None = None) -> str | None:
    if not isinstance(value, str):
        return None
    if choices is not None and value not in choices:
        return None
    return value


def _midnight(day: date, tz: tzinfo) -> float:
    """When a day begins there (also one that begins at 01:00, or has its
    first hour twice)."""
    return datetime(day.year, day.month, day.day, tzinfo=tz).timestamp()


def _local_midnight(now: float, tz: tzinfo) -> float:
    """The start of the day `now` is in there."""
    return _midnight(datetime.fromtimestamp(now, tz).date(), tz)


def _main() -> Any:
    """backend.main, when the app is loaded (always, where these routes
    run): GET /status's checks and its classification of failures live
    there. Never imported from here (main imports this module)."""
    return sys.modules.get("backend.main")


def _file_failure_codes() -> frozenset[str]:
    """The failure codes that are the upload's doing, not ours — as GET
    /status counts them (main._CONTENT_FAILURES)."""
    return frozenset(getattr(_main(), "_CONTENT_FAILURES", ()) or ())


def _fault(code: Any, infra: Any) -> str:
    """Whose failure: "account" (refused for no access, no minutes or the
    cost guard), "ours" (our side or a provider: what GET /status's
    analyses_failing counts) or "file" (the upload can't be used)."""
    if code in _ACCOUNT_CODES:
        return "account"
    if infra:
        return "ours"
    return "file" if code in _file_failure_codes() else "ours"


def _put(out: dict[str, Any], unavailable: list[str], name: str,
         fn: Callable[[], Any]) -> None:
    """out[name] = fn(); a block that fails is None and listed in
    `unavailable` (its exception's class in the log): one broken source
    never blanks the dashboard."""
    try:
        out[name] = fn()
    except Exception as e:
        print(f"[admin] {name}: {type(e).__name__}", flush=True)
        out[name] = None
        unavailable.append(name)


def _real_users(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Account rows, without the service user's (never one in practice)."""
    return [u for u in rows if isinstance(u.get("id"), str)
            and not u["id"].startswith("svc:")]


def _emails_of(user_ids: set[str]) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for uid in sorted(i for i in user_ids if i):
        row = accounts.get_user(uid)
        out[uid] = (row or {}).get("email") or None
    return out


def _owner(user_id: str | None,
           emails: dict[str, str | None]) -> dict[str, Any] | None:
    if not user_id:
        return None
    return {"id": user_id, "email": emails.get(user_id)}


def _access_of(user_id: str) -> dict[str, Any]:
    """access.describe's answer, allow-listed: sources (owner, plan,
    beta), beta_until (ISO, while a grant runs)."""
    d = access.describe(user_id) or {}
    sources = [s for s in (d.get("sources") or ()) if s in ACCESS_SOURCES]
    return {"sources": list(dict.fromkeys(sources)),
            "beta_until": _text(d.get("beta_until"))}


def _owner_ids() -> set[str]:
    return {i for i in (access.owner_ids() or ()) if isinstance(i, str)}


# ── the overview ─────────────────────────────────────────────────────


def overview(now: float, tz: tzinfo = timezone.utc) -> dict[str, Any]:
    """GET /admin/overview's body (see the route). The accounts' tables
    are read once for all of it (accounts.preloaded), not per account."""
    with accounts.preloaded(now):
        return _overview(now, tz)


def _offset_min(now: float, tz: tzinfo) -> int:
    offset = datetime.fromtimestamp(now, tz).utcoffset() or timedelta()
    return int(offset.total_seconds() // 60)


def _overview(now: float, tz: tzinfo) -> dict[str, Any]:
    out: dict[str, Any] = {
        "as_of": _iso(now), "tz_offset_min": _offset_min(now, tz),
        "today_start": _iso(_local_midnight(now, tz)),
    }
    unavailable: list[str] = []
    _put(out, unavailable, "switches", switches)
    _put(out, unavailable, "identity", lambda: identity_block(now))
    _put(out, unavailable, "costs", lambda: costs_block(now, tz))
    _put(out, unavailable, "guard", lambda: guard_block(now))
    _put(out, unavailable, "access", lambda: access_block(now))
    _put(out, unavailable, "jobs", lambda: jobs_block(now))
    _put(out, unavailable, "beta", lambda: beta_counts(now))
    _put(out, unavailable, "users", lambda: users_counts(now))
    from backend import declarations, orders  # they import this module
    if billing.enabled():
        _put(out, unavailable, "contracts", declarations.open_cases)
    if os.environ.get("STRIPE_SECRET_KEY", "").strip():
        _put(out, unavailable, "sale", orders.sale_block)
    out["warnings"] = warnings(out)
    out["revenue"] = revenue()
    out["unavailable"] = unavailable
    return out


def switches() -> dict[str, Any]:
    """The phase 2 switches as they hold: auth ("clerk" | "test" |
    "off"), the access gate and the cost guard ("off" | "shadow" | "on"),
    billing ("off" | "on" | "enforced")."""
    return {
        "auth": ("clerk" if auth.issuer()
                 else "test" if auth.test_auth_enabled() else "off"),
        "access_gate": _text(access.gate(), ("off", "shadow", "on")),
        "cost_guard": _text(guard.mode(), ("off", "shadow", "on")),
        "billing": ("enforced" if billing.enforce()
                    else "on" if billing.enabled() else "off"),
    }


def _identity_ttl_s() -> float:
    try:
        ttl = float(os.environ.get("CLEO_IDENTITY_TTL_S", "") or 21600)
    except ValueError:
        return 21600.0
    return ttl if math.isfinite(ttl) and ttl > 0 else 21600.0


def owner_configured() -> bool:
    """CLEO_OWNER_EMAILS names at least one e-mail address (the list
    itself is never sent or logged)."""
    raw = os.environ.get("CLEO_OWNER_EMAILS", "")
    return any(identity.normalize_email(e) for e in raw.split(","))


def identity_block(now: float,
                   users: list[dict[str, Any]] | None = None
                   ) -> dict[str, Any]:
    """How sign-ins are matched to the owner and the beta list: `source`
    — "clerk" (CLERK_SECRET_KEY: verified addresses from Clerk's API),
    "test" (test auth) or "none" (no address can be verified);
    `owner_configured`; `lookup_failures_1h` — accounts seen in the last
    hour whose address couldn't be looked up: at their last sign-in the
    cached identity was older than CLEO_IDENTITY_TTL_S (or there was
    none) and no lookup has succeeded since. Counted only where GET /me
    looks addresses up (Clerk, and the gate on or an owner configured);
    else 0."""
    source = ("clerk" if os.environ.get("CLERK_SECRET_KEY", "").strip()
              else "test" if auth.test_auth_enabled() else "none")
    configured = owner_configured()
    failures = 0
    if source == "clerk" and (access.gate() != "off" or configured):
        ttl = _identity_ttl_s()
        rows = _real_users(accounts.list_users() if users is None
                           else users)
        for u in rows:
            seen = _num(u.get("last_seen_at"))
            checked = _num(u.get("email_checked_at"))
            if seen is None or seen < now - 3600:
                continue
            if checked is None or checked < seen - ttl:
                failures += 1
    return {"source": source, "owner_configured": configured,
            "lookup_failures_1h": failures}


def _cost_window() -> dict[str, float]:
    return {"providers": 0.0, "railway_est": 0.0, "owner": 0.0, "tests": 0.0}


def costs_block(now: float, tz: tzinfo = timezone.utc) -> dict[str, Any]:
    """Provider spend from the ledger: per window (today since the local
    midnight, the last 24 h, 7 and 30 days) `providers` — what Groq,
    Claude and Modal cost, everything included — and of it `owner` (the
    owner's accounts) and `tests` (the cost tests'); `railway_est` beside
    it (an estimate of this server's share, in no total). by_stage_30d:
    the providers' 30 days per stage (analyze, render, span,
    spec_render); daily: the last 30 local days, oldest first;
    ledger_since: the ledger's first booking (none yet: null);
    modal_month: {usd, limit_usd}, our estimate of this calendar month (UTC)
    at Modal and its limit there (costs.modal_month; null: not watched)."""
    owners = _owner_ids()
    today = datetime.fromtimestamp(now, tz).date()
    days = [today - timedelta(days=n) for n in range(29, -1, -1)]
    starts = [_midnight(day, tz) for day in days]
    windows = {"today": starts[-1], "last_24h": now - DAY,
               "last_7d": now - 7 * DAY, "last_30d": now - 30 * DAY}
    sums = {name: _cost_window() for name in windows}
    by_stage: dict[str, float] = {}
    daily = [0.0] * 30
    # (With a day of 25 hours among them the 30 days can be the longer.)
    since_all = min(starts[0], windows["last_30d"])
    for row in store.spend_rows(since_all, include_tests=True):
        at = float(row["at"])
        usd = float(row["usd_providers"] or 0.0)
        railway = float(row["usd_railway"] or 0.0)
        test = bool(row.get("test"))
        for name, since in windows.items():
            if at < since:
                continue
            w = sums[name]
            w["providers"] += usd
            w["railway_est"] += railway
            if test:
                w["tests"] += usd
            elif row.get("owner_id") in owners:
                w["owner"] += usd
        i = bisect.bisect_right(starts, at) - 1
        if i >= 0:
            daily[i] += usd
        if at >= windows["last_30d"]:
            stage = str(row.get("stage") or "other")[:32]
            by_stage[stage] = by_stage.get(stage, 0.0) + usd
    oldest = store.spend_rows(0, include_tests=True, limit=1)
    out: dict[str, Any] = {name: {k: round(v, 4) for k, v in w.items()}
                           for name, w in sums.items()}
    out["by_stage_30d"] = [{"stage": k, "providers": round(v, 4)}
                           for k, v in sorted(by_stage.items(),
                                              key=lambda kv: (-kv[1], kv[0]))]
    out["daily"] = [{"date": day.isoformat(), "providers": round(usd, 4)}
                    for day, usd in zip(days, daily)]
    out["ledger_since"] = _iso(oldest[0]["at"]) if oldest else None
    modal = costs.modal_month(now)
    out["modal_month"] = ({k: round(v, 4) for k, v in modal.items()}
                          if modal["limit_usd"] > 0 else None)
    return out


def guard_block(now: float) -> dict[str, Any]:
    """The cost guard's own numbers (guard.snapshot): its mode, the
    breaker (state, provider USD of 24 h without the owner and the tests,
    its level), the accounts over half of a budget and at one, its
    would-be refusals of 24 h in shadow mode. None where it measures
    nothing (off)."""
    snap = guard.snapshot(now) or {}
    breaker = snap.get("breaker") or {}
    return {
        "mode": _text(snap.get("mode"), ("off", "shadow", "on"))
        or _text(guard.mode(), ("off", "shadow", "on")),
        "breaker": {
            "state": _text(breaker.get("state"), ("open", "uploads", "all")),
            "usd_24h": _usd(breaker.get("usd_24h")),
            "level_usd": _usd(breaker.get("level_usd")),
        },
        "users_over_half": _count(snap.get("users_over_half")),
        "users_at_limit": _count(snap.get("users_at_limit")),
        "shadow_refusals_24h": _count(snap.get("shadow_refusals_24h")),
    }


def access_block(now: float) -> dict[str, Any]:
    """The access gate: its mode and, in shadow mode, whom it would have
    refused in the last 24 h (the access_shadow events, per code)."""
    by_code = store.event_counts(now - DAY, "access_shadow", "code")
    return {"gate": _text(access.gate(), ("off", "shadow", "on")),
            "shadow_refusals_24h": sum(by_code.values()),
            "shadow_by_code_24h": _code_counts(by_code)}


def _code_counts(counts: dict[Any, int]) -> list[dict[str, Any]]:
    """{code: n} as [{code, count}], the most frequent first."""
    return [{"code": str(code)[:64], "count": int(n)}
            for code, n in sorted(counts.items(),
                                  key=lambda kv: (-kv[1], str(kv[0])))]


def _waiting(stage: Any, position: Any) -> bool:
    return stage == "queued" or position is not None


def _running_rows() -> dict[str, dict[str, Any]]:
    """The status rows (store.status_many) of the videos being worked on
    or waiting: hundreds, with an edit doc each once they are exported."""
    return store.status_many(store.job_ids(*RUNNING_STATUSES))


def jobs_block(now: float) -> dict[str, Any]:
    """Videos: being worked on, waiting in line, and the failures of the
    last 24 h / 7 days (cost tests left out) and how many of them were
    ours."""
    running = _running_rows()
    waiting = sum(_waiting(r["stage"], r["queue_position"])
                  for r in running.values())
    fails = [f for f in _failures(now - 7 * DAY) if not f["test"]]
    day = [f for f in fails if f["at"] >= now - DAY]
    return {"running": len(running) - waiting, "queued": waiting,
            "failed_24h": len(day), "failed_7d": len(fails),
            "ours_24h": sum(f["fault"] == "ours" for f in day),
            "ours_7d": sum(f["fault"] == "ours" for f in fails)}


def beta_counts(now: float) -> dict[str, Any]:
    """The beta list by state (pending: approved, not signed in with it
    yet — its months haven't started), and how many addresses on it
    have signed in."""
    counts = {"active": 0, "pending": 0, "expired": 0, "removed": 0}
    signed_in = 0
    for row in accounts.beta_list():
        state = accounts.beta_status(row, now)
        counts[state] = counts.get(state, 0) + 1
        if state in ("active", "expired"):
            signed_in += 1
    return {**counts, "signed_in": signed_in,
            "minutes_per_month": accounts.beta_minutes(),
            "months": accounts.beta_months()}


def users_counts(now: float) -> dict[str, Any]:
    """Accounts: all, seen (GET /me) in 7 days, holding access now."""
    users = _real_users(accounts.list_users())
    seen = sum((_num(u.get("last_seen_at")) or 0) >= now - 7 * DAY
               for u in users)
    with_access = sum(bool(_access_of(u["id"])["sources"]) for u in users)
    return {"total": len(users), "seen_7d": seen, "with_access": with_access}


def _status_codes() -> list[str]:
    """GET /status's codes now (its checks, at most a minute old)."""
    report = getattr(_main(), "status_report", None)
    if report is None:
        raise RuntimeError("no status report")
    alerts = (report() or {}).get("alerts") or []
    return [c for c in alerts if isinstance(c, str)]


def warnings(out: dict[str, Any]) -> list[dict]:
    """GET /status's codes plus the dashboard's own: access_config (with
    its detail code), user_at_limit / user_near_limit (accounts at / over
    half of a budget), shadow_refusals (what the gate and the guard would
    have refused in 24 h), identity_lookup_failing, guard_off (the gate
    on, the guard off). Each {code, level, count?, detail?}, the
    "danger" ones first."""
    found: dict[str, dict[str, Any]] = {}

    def add(code: str, **extra: Any) -> None:
        found.setdefault(code, {"code": code,
                                "level": _WARNING_LEVELS.get(code, "danger"),
                                **extra})
    try:
        codes = _status_codes()
    except Exception as e:
        print(f"[admin] status: {type(e).__name__}", flush=True)
        codes = ["status_error"]
    try:
        problem = access.config_problem()
    except Exception as e:
        print(f"[admin] access config: {type(e).__name__}", flush=True)
        problem = None
    if isinstance(problem, str) and problem:
        add("access_config", detail=problem[:64])
    for code in codes:
        add(code)
    g = out.get("guard") or {}
    if g.get("users_at_limit"):
        add("user_at_limit", count=g["users_at_limit"])
    if g.get("users_over_half"):
        add("user_near_limit", count=g["users_over_half"])
    shadow = ((out.get("access") or {}).get("shadow_refusals_24h") or 0) + (
        g.get("shadow_refusals_24h") or 0)
    if shadow:
        add("shadow_refusals", count=shadow)
    failing = (out.get("identity") or {}).get("lookup_failures_1h") or 0
    if failing:
        add("identity_lookup_failing", count=failing)
    sw = out.get("switches") or {}
    if sw.get("access_gate") == "on" and sw.get("cost_guard") == "off":
        add("guard_off")
    contracts = out.get("contracts") or {}
    waiting = (contracts.get("open") or 0) + (contracts.get("strangers") or 0)
    if waiting:
        add("contract_cases", count=waiting)

    def order(w: dict[str, Any]) -> tuple:
        code = w["code"]
        rank = (_WARNING_ORDER.index(code) if code in _WARNING_ORDER
                else len(_WARNING_ORDER))
        return (w["level"] != "danger", rank, code)
    return sorted(found.values(), key=order)


def revenue() -> dict[str, Any]:
    """Revenue comes with paid plans (phase 3): a placeholder until
    then."""
    return {"enabled": False,
            "reason": "billing_off" if not billing.enabled()
            else "not_available_yet"}


# ── the beta list ────────────────────────────────────────────────────


def grant_month(activated_at: float, until: float | None,
                now: float) -> tuple[float, float]:
    """The grant month `now` is in (the owner's D1): month k runs from
    add_months(activated_at, k) to add_months(activated_at, k + 1) —
    both counted from the activation, so the day is clamped per month
    and never drifts (activated Jan 31: Feb 28/29 → Mar 31, not Mar 28)
    — and ends with the grant at the latest."""
    act = float(activated_at)
    d0 = datetime.fromtimestamp(act, tz=timezone.utc)
    d1 = datetime.fromtimestamp(now, tz=timezone.utc)
    k = max(0, (d1.year - d0.year) * 12 + d1.month - d0.month)
    while k > 0 and accounts.add_months(act, k) > now:
        k -= 1
    start = accounts.add_months(act, k)
    end = accounts.add_months(act, k + 1)
    return start, (min(end, until) if until else end)


def grant_used(starts: dict[str, float]) -> dict[str, float]:
    """Seconds charged to each grant (grant id → its month's start) since
    that start, refunds left out: the beta part (usage.beta_seconds) of
    the usage rows pointing at it."""
    if not starts:
        return {}
    rows = accounts._read(
        "SELECT grant_id, created_at, beta_seconds FROM usage "
        "WHERE grant_id IS NOT NULL AND refunded = ? AND created_at >= ?",
        (False, ts(min(starts.values()))))
    used = {g: 0.0 for g in starts}
    for r in rows:
        grant = r["grant_id"]
        start = starts.get(grant)
        if start is not None and float(r["created_at"] or 0) >= start:
            used[grant] += float(r["beta_seconds"] or 0.0)
    return used


def beta_report(now: float) -> dict[str, Any]:
    """GET /admin/beta: every address, newest added first, with its
    state ("pending": not signed in with it yet; "active"; "expired":
    its months are over; "removed"), when it was added, activated (its
    first sign-in: the months start), removed, when the grant ends
    (`until`, null while pending), the owner's note, the first / last
    sign-in with it, and while active the current grant month: start,
    end, the seconds used and the month's allowance."""
    rows = accounts.beta_list()
    limit_s = accounts.beta_minutes() * 60
    months: dict[str, tuple[float, float]] = {}
    states: dict[str, str] = {}
    for r in rows:
        states[r["email_norm"]] = state = accounts.beta_status(r, now)
        if state == "active":
            months[r["grant_id"]] = grant_month(
                r["activated_at"], accounts.beta_until(r), now)
    used = grant_used({g: m[0] for g, m in months.items()})
    out = []
    counts = {"active": 0, "pending": 0, "expired": 0, "removed": 0}
    for r in rows:
        state = states[r["email_norm"]]
        counts[state] = counts.get(state, 0) + 1
        month = None
        if r["grant_id"] in months:
            start, end = months[r["grant_id"]]
            spent = round(used.get(r["grant_id"], 0.0), 1)
            month = {"start": _iso(start), "end": _iso(end),
                     "used_seconds": spent, "limit_seconds": limit_s,
                     "remaining_seconds": max(0.0, limit_s - spent)}
        out.append({
            "email": r.get("email"),
            "status": state,
            "added_at": _iso(r.get("added_at")),
            "activated_at": _iso(r.get("activated_at")),
            "removed_at": _iso(r.get("removed_at")),
            "until": _iso(accounts.beta_until(r)),
            "note": r.get("note"),
            "signed_in": r.get("activated_at") is not None,
            "first_seen_at": _iso(r.get("first_seen_at")),
            "last_seen_at": _iso(r.get("last_seen_at")),
            "month": month,
        })
    return {"emails": out, "counts": counts,
            "minutes_per_month": accounts.beta_minutes(),
            "months": accounts.beta_months(), "as_of": _iso(now)}


def _outcomes(n: int, got: dict[str, list[int]],
              names: tuple[str, ...]) -> list[dict[str, Any]]:
    """[{index, result}] for positions 0 … n-1 of a request."""
    result: dict[int, str] = {}
    for name in names:
        for i in got.get(name) or ():
            result.setdefault(int(i), name)
    return [{"index": i, "result": result.get(i, names[-1])}
            for i in range(n)]


def _db_write(what: str, fn: Callable[[], Any]) -> Any:
    """A write of the beta list; its failure is a 500 without the
    exception's text (a database error can quote the address it
    refused), its class in the log."""
    try:
        return fn()
    except Exception as e:
        print(f"[admin] {what} failed: {type(e).__name__}", flush=True)
        raise HTTPException(500, "server_error", headers=NO_STORE) from None


def _record(kind: str, **data: Any) -> None:
    """A job event of the change (counts and who: owner or token), never
    an address. Never raises."""
    try:
        store.record_event(kind, None, data)
    except Exception as e:
        print(f"[admin] {kind} not recorded: {type(e).__name__}", flush=True)


def beta_add(emails: list[Any], note: str | None, added_by: str,
             now: float | None = None) -> dict[str, Any]:
    """POST /admin/beta: accounts.beta_upsert (an entry that is no string
    or no address is "invalid"; a second spelling of an address in the
    same request is "already") → counts, invalid [{index}] and every
    position's result."""
    got = _db_write("beta add", lambda: accounts.beta_upsert(
        emails, note=note, added_by=added_by, now=now))
    names = ("added", "reactivated", "already", "invalid")
    n = {k: len(got.get(k) or ()) for k in names}
    print(f"[admin] beta: {n['added']} added, {n['reactivated']} "
          f"reactivated, {n['already']} already, {n['invalid']} invalid",
          flush=True)
    _record("admin_beta_change", **n, by=_role(added_by))
    return {**{k: n[k] for k in names[:3]},
            "invalid": [{"index": int(i)} for i in got.get("invalid") or ()],
            "results": _outcomes(len(emails), got, names)}


def beta_remove(emails: list[Any], forget: bool = False,
                by: str = "svc:admin",
                now: float | None = None) -> dict[str, Any]:
    """POST /admin/beta/remove: accounts.beta_remove → counts and every
    position's result."""
    got = _db_write("beta remove", lambda: accounts.beta_remove(
        emails, forget=forget, now=now))
    names = ("removed", "forgotten", "not_found")
    n = {k: len(got.get(k) or ()) for k in names}
    print(f"[admin] beta: {n['removed']} removed, {n['forgotten']} "
          f"forgotten, {n['not_found']} not found", flush=True)
    _record("admin_beta_change", **n, by=_role(by))
    return {**n, "results": _outcomes(len(emails), got, names)}


def _role(user_id: str) -> str:
    return "token" if user_id.startswith("svc:") else "owner"


# ── the accounts ─────────────────────────────────────────────────────


def _usd_windows() -> dict[str, float]:
    return {"today": 0.0, "last_24h": 0.0, "last_7d": 0.0, "last_30d": 0.0}


def spend_by_owner(now: float, tz: tzinfo = timezone.utc
                   ) -> dict[str, dict[str, float]]:
    """Each account's provider USD (the cost tests' left out): today
    since the local midnight, the rolling 24 h, 7 and 30 days — one read
    of the ledger's 30 days."""
    since = {"today": _local_midnight(now, tz), "last_24h": now - DAY,
             "last_7d": now - 7 * DAY, "last_30d": now - 30 * DAY}
    out: dict[str, dict[str, float]] = {}
    for row in store.spend_rows(now - 30 * DAY):
        owner = row.get("owner_id")
        if not owner:
            continue
        w = out.setdefault(owner, _usd_windows())
        for name, t in since.items():
            if row["at"] >= t:
                w[name] += float(row["usd_providers"] or 0.0)
    return out


def minutes_of(user_id: str, now: float) -> dict[str, Any] | None:
    """The account's minutes as GET /me counts them (accounts.entitlement
    + minutes_summary): used / limit / remaining seconds of the period
    that renews first, its start and end, unlimited (the owner), and the
    buckets (beta, plan) where there are some. None without anything
    that grants minutes."""
    ent = accounts.entitlement(user_id, now=now)
    if ent is None:
        return None
    s = accounts.minutes_summary(user_id, ent, now) or {}
    unlimited = bool(s.get("unlimited") or getattr(ent, "unlimited", False))
    buckets = []
    for b in s.get("buckets") or ():
        if isinstance(b, dict):
            buckets.append({
                "kind": _text(b.get("kind")),
                "limit_seconds": _num(b.get("limit_seconds")),
                "used_seconds": _num(b.get("used_seconds")),
                "remaining_seconds": _num(b.get("remaining_seconds")),
                "period_start": _text(b.get("period_start")),
                "period_end": _text(b.get("period_end"))})
    return {"unlimited": unlimited,
            "used_seconds": _num(s.get("used_seconds")),
            "limit_seconds": (None if unlimited
                              else _num(s.get("limit_seconds"))),
            "remaining_seconds": (None if unlimited
                                  else _num(s.get("remaining_seconds"))),
            "period_start": _text(s.get("period_start")),
            "period_end": _text(s.get("period_end")),
            "buckets": buckets}


def budget_of(user_id: str, now: float) -> dict[str, Any]:
    """The cost guard's budgets of the account and how much of them its
    spend uses (guard.user_spend: the rolling 24 h and 30 days; None
    where the guard knows none, e.g. the owner's), and until when the
    guard refuses it, at a budget or a ceiling (`limited_until`; None: it
    doesn't, as while the guard isn't on)."""
    s = guard.user_spend(user_id, now) or {}
    until = s.get("limited_until") if guard.mode() == "on" else None
    return {"day_usd": _usd(s.get("day_budget_usd")),
            "month_usd": _usd(s.get("month_budget_usd")),
            "day_pct": _num(s.get("day_pct")),
            "month_pct": _num(s.get("month_pct")),
            "limited_until": _iso(until)}


def _failures(since: float) -> list[dict[str, Any]]:
    """The failure events at or after `since` (analysis failed or refused,
    export failed), newest first: {at, job_id, kind, code, infra, fault,
    refused, refunded, test}."""
    out = []
    for e in store.events(since, kinds=_FAILURE_KINDS):
        data = e.get("data") or {}
        code = _text(data.get("code")) or "unknown"
        infra = data.get("infra")
        out.append({
            "at": float(e["at"]), "job_id": e.get("job_id"),
            "kind": "render" if e["kind"] == "render_failed" else "analysis",
            "code": code[:64],
            "infra": infra if isinstance(infra, bool) else None,
            "fault": _fault(code, infra is True),
            "refused": e["kind"] == "analysis_refused",
            "refunded": (data.get("refunded")
                         if isinstance(data.get("refunded"), bool) else None),
            "test": bool(data.get("test")),
        })
    out.sort(key=lambda f: -f["at"])
    return out


def _owners_of(job_ids: list[str], since: float
               ) -> tuple[dict[str, str | None], set[str]]:
    """(job id → owner, the ids still stored): the stored job's owner,
    else — a deleted job — the one its spend was booked under."""
    owners: dict[str, str | None] = {}
    ids = [i for i in dict.fromkeys(job_ids) if i]
    if not ids:
        return owners, set()
    wanted = set(ids)
    for row in store.spend_rows(since, include_tests=True):
        if row.get("job_id") in wanted and row.get("owner_id"):
            owners.setdefault(row["job_id"], row["owner_id"])
    live = store.status_many(ids)
    for job_id, row in live.items():
        owners[job_id] = row.get("owner_id") or owners.get(job_id)
    return owners, set(live)


def job_counts(user_ids: list[str], now: float) -> dict[str, dict]:
    """Per account: its stored videos (total), those being worked on, and
    its failures of the last 7 days (cost tests left out)."""
    wanted = set(user_ids)
    running = Counter(r["owner_id"] for r in _running_rows().values()
                      if r["owner_id"] in wanted)
    fails = [f for f in _failures(now - 7 * DAY) if not f["test"]]
    owners, _ = _owners_of([f["job_id"] for f in fails], now - 8 * DAY)
    failed = Counter(owners.get(f["job_id"]) for f in fails)
    totals = store.count_by_owner(user_ids)
    return {u: {"total": int(totals.get(u, 0)),
                "running": int(running.get(u, 0)),
                "failed_7d": int(failed.get(u, 0))} for u in user_ids}


def _guarded_row(what: str, fn: Callable[[], Any], default: Any) -> Any:
    try:
        return fn()
    except Exception as e:
        print(f"[admin] users {what}: {type(e).__name__}", flush=True)
        return default


def _plain(text: str) -> str:
    """To compare what people type: without capitals, accents, and the
    invisible signs that come along when an address is copied."""
    s = unicodedata.normalize("NFKD", identity.as_typed(text)).casefold()
    return "".join(c for c in s if unicodedata.category(c)
                   not in ("Mn", "Cf"))


def _finder(q: str) -> Callable[[list[str]], bool]:
    """Does what an account is known by fit to `q`? Each word of it is a
    part of that; or an address in it is the account's, written another way
    (identity.normalize_email) or with a "+…" more or less."""
    typed = [w for w in re.split(r'[\s,;<>"]+', q) if w]
    words = [_plain(w) for w in typed]

    def boxes(texts: list[str]) -> set[str]:
        return {identity.untagged(key) for key in (
            identity.normalize_email(t) for t in texts if "@" in t) if key}
    typed_boxes = boxes(typed)

    def fits(known: list[str]) -> bool:
        text = "\n".join(map(_plain, known))
        return all(w in text for w in words) or bool(
            typed_boxes and typed_boxes & boxes(known))
    return fits


def _buyer(orders: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Whose name and address the account's newest contract has; without
    one, what its newest order was placed with."""
    for o in orders:
        if o["buyer_name"] or o["buyer_email"]:
            return {"name": o["buyer_name"],
                    "email": o["buyer_email"] or o["email"]}
    return {"name": None, "email": orders[0]["email"]} if orders else None


def users_report(now: float, *, limit: int = 100, offset: int = 0,
                 sort: str = "usd_30d", access_filter: str = "all",
                 tz: tzinfo = timezone.utc, q: str | None = None
                 ) -> dict[str, Any]:
    """GET /admin/users: the accounts that hold `access_filter` ("all";
    "owner", "plan", "beta": what grants their access; "none": nothing
    does), sorted (usd_30d: the most expensive 30 days first; last_seen;
    minutes: the most used minutes of the current period first; created:
    the newest account first; ties newest account first) and paged. Each
    row: id, e-mail (as Clerk gave it, verified or not), created /
    last seen, access {sources, beta_until}, minutes (minutes_of), usd
    {today, last_24h, last_7d, last_30d}, budget (budget_of), jobs
    (job_counts), deleting (its deletion has begun and ends by itself,
    account_deletion.py). `total`: the accounts that match; `counts`: all
    accounts per access source ("none": without access). The accounts'
    tables are read once (accounts.preloaded); the ledger once, and once
    more per row of the page (its budget).

    With `q` all of it is about the accounts that fit to it (_finder: their
    addresses, the buyer's name and the numbers of their orders), and each
    row has its `buyer` {name, email}, None without an order."""
    with accounts.preloaded(now):
        return _users_report(now, limit=limit, offset=offset, sort=sort,
                             access_filter=access_filter, tz=tz, q=q)


def _users_report(now: float, *, limit: int, offset: int, sort: str,
                  access_filter: str, tz: tzinfo, q: str | None
                  ) -> dict[str, Any]:
    users = _real_users(accounts.list_users())
    gone_accounts.refresh()
    orders: dict[str, list[dict[str, Any]]] = {}
    if q is not None:
        orders = contracts.known_by() if billing.enabled() else {}
        fits = _finder(q)
        users = [u for u in users if fits([v for v in (
            u["id"], u.get("email"),
            *(v for o in orders.get(u["id"], ()) for v in o.values())) if v])]
    spend = spend_by_owner(now, tz)
    described = {u["id"]: _guarded_row(
        "access", lambda uid=u["id"]: _access_of(uid),
        {"sources": [], "beta_until": None}) for u in users}
    counts = {"all": len(users), "owner": 0, "plan": 0, "beta": 0, "none": 0}
    for d in described.values():
        for s in d["sources"]:
            counts[s] += 1
        if not d["sources"]:
            counts["none"] += 1

    def matches(uid: str) -> bool:
        sources = described[uid]["sources"]
        if access_filter == "all":
            return True
        if access_filter == "none":
            return not sources
        return access_filter in sources

    picked = [u for u in users if matches(u["id"])]
    minutes: dict[str, Any] = {}
    if sort == "minutes":
        for u in picked:
            minutes[u["id"]] = _guarded_row(
                "minutes", lambda uid=u["id"]: minutes_of(uid, now), None)

    def newest(u: dict[str, Any]) -> tuple:
        return (-(_num(u.get("created_at")) or 0.0), u["id"])

    def key(u: dict[str, Any]) -> tuple:
        uid = u["id"]
        if sort == "usd_30d":
            value = spend.get(uid, {}).get("last_30d", 0.0)
        elif sort == "last_seen":
            value = _num(u.get("last_seen_at"))
        elif sort == "minutes":
            value = (minutes.get(uid) or {}).get("used_seconds")
        else:
            value = _num(u.get("created_at"))
        return (value is None, -(value or 0.0), *newest(u))

    picked.sort(key=key)
    page = picked[offset:offset + limit]
    ids = [u["id"] for u in page]
    jobs = _guarded_row("jobs", lambda: job_counts(ids, now), {})
    rows = []
    for u in page:
        uid = u["id"]
        if uid not in minutes:
            minutes[uid] = _guarded_row(
                "minutes", lambda uid=uid: minutes_of(uid, now), None)
        usd = spend.get(uid) or _usd_windows()
        rows.append({
            "id": uid,
            "email": u.get("email") or None,
            "email_verified": (u.get("email_verified")
                               if isinstance(u.get("email_verified"), bool)
                               else None),
            "created_at": _iso(u.get("created_at")),
            "last_seen_at": _iso(u.get("last_seen_at")),
            "access": described[uid],
            "deleting": gone_accounts.known(uid),
            "minutes": minutes[uid],
            "usd": {k: round(v, 4) for k, v in usd.items()},
            "budget": _guarded_row(
                "budget", lambda uid=uid: budget_of(uid, now),
                {"day_usd": None, "month_usd": None, "day_pct": None,
                 "month_pct": None, "limited_until": None}),
            "jobs": jobs.get(uid) or {"total": None, "running": None,
                                      "failed_7d": None},
            **({} if q is None else {"buyer": _buyer(orders.get(uid, []))}),
        })
    return {"users": rows, "total": len(picked), "counts": counts,
            "limit": limit, "offset": offset, "sort": sort,
            "access": access_filter, "tz_offset_min": _offset_min(now, tz),
            "as_of": _iso(now)}


# ── the videos ───────────────────────────────────────────────────────


def _running_kind(job: Any) -> str:
    """"render" for an export, "analysis" for an upload's analysis: by
    the stage, else (waiting in line) by whether the video was analysed
    already (it has its timeline)."""
    stage = job.stage or ""
    if stage.startswith("render."):
        return "render"
    if stage.startswith("analyze."):
        return "analysis"
    return "render" if (job.segments or job.doc) else "analysis"


def _since(job: Any, kind: str, waiting: bool) -> float | None:
    """When the work the row shows began: an export from its start (or
    its request while it waits), an analysis from its start (or the
    upload while it waits)."""
    if kind == "render":
        asked = [t for t in (job.render_times or ()) if _num(t)]
        started = None if waiting else _num(job.render_started_at)
        return started or (max(asked) if asked else None) or _num(
            job.updated_at)
    started = None if waiting else _num(job.analysis_started_at)
    return started or _num(job.created_at) or _num(job.updated_at)


def running_report(now: float, limit: int = 50) -> dict[str, Any]:
    """GET /admin/jobs?view=running: the videos being analysed or
    exported, the ones at work first (oldest first), then those waiting
    in line. Each: id, owner {id, e-mail} (null: anonymous), status,
    kind, waiting, stage (a code), progress, queue_position, since / age
    of the work, the video's minutes (and the export's), test."""
    running = _running_rows()
    with accounts.preloaded(now):
        emails = _emails_of({r["owner_id"] for r in running.values()
                             if r["owner_id"]})
    rows = []
    for job in store.each(*RUNNING_STATUSES):
        kind = _running_kind(job)
        position = running.get(job.id, {}).get("queue_position",
                                               job.queue_position)
        waiting = _waiting(job.stage, position)
        since = _since(job, kind, waiting)
        out_s = _num(job.output_seconds)
        rows.append({
            "id": job.id,
            "owner": _owner(job.owner_id, emails),
            "status": _text(job.status, RUNNING_STATUSES),
            "kind": kind,
            "waiting": waiting,
            "stage": _text(job.stage, errors.STAGES),
            "progress": round(_num(job.progress) or 0.0, 1),
            "queue_position": _count(position),
            "since": _iso(since),
            "age_s": round(max(0.0, now - since)) if since else None,
            "video_minutes": (round(job.duration / 60, 2)
                              if _num(job.duration) else None),
            "output_minutes": (round(out_s / 60, 2)
                               if kind == "render" and out_s else None),
            "test": bool((job.settings or {}).get("_cost_test")),
        })
    rows.sort(key=lambda r: (r["waiting"],
                             r["queue_position"] or 0,
                             -(r["age_s"] or 0), r["id"]))
    counts = {"analysis": sum(r["kind"] == "analysis" for r in rows),
              "render": sum(r["kind"] == "render" for r in rows),
              "waiting": sum(r["waiting"] for r in rows)}
    return {"view": "running", "jobs": rows[:limit], "total": len(rows),
            "counts": counts, "as_of": _iso(now)}


def failed_report(now: float, limit: int = 50) -> dict[str, Any]:
    """GET /admin/jobs?view=failed: the failures of the last 7 days from
    the job_events log — deleted videos included — newest first: at,
    job_id, kind, code, infra (the worker's "ours" flag, analyses only),
    fault (ours / file / account), refused (a refusal before the
    analysis), refunded, owner, test, deleted. Counted (cost tests left
    out): per window and fault, per code, and the last 24 h grouped by
    code with its latest time and owner."""
    since = now - 7 * DAY
    fails = _failures(since)
    owners, live = _owners_of([f["job_id"] for f in fails], since - DAY)
    with accounts.preloaded(now):
        emails = _emails_of({o for o in owners.values() if o})
    rows = []
    for f in fails:
        rows.append({
            "at": _iso(f["at"]), "job_id": f["job_id"], "kind": f["kind"],
            "code": f["code"], "infra": f["infra"], "fault": f["fault"],
            "refused": f["refused"], "refunded": f["refunded"],
            "owner": _owner(owners.get(f["job_id"]), emails),
            "test": f["test"], "deleted": f["job_id"] not in live,
        })
    real = [(f, r) for f, r in zip(fails, rows) if not f["test"]]

    def tally(window: float) -> dict[str, int]:
        picked = [f for f, _ in real if f["at"] >= window]
        return {"total": len(picked),
                **{k: sum(f["fault"] == k for f in picked)
                   for k in ("ours", "file", "account")}}

    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for f, r in real:
        if f["at"] < now - DAY:
            continue
        g = groups.setdefault((f["kind"], f["code"]), {
            "code": f["code"], "kind": f["kind"], "fault": f["fault"],
            "count": 0, "last_at": r["at"], "last_owner": r["owner"]})
        g["count"] += 1   # newest first: the first row is the latest
    by_code_7d = Counter(f["code"] for f, _ in real)
    by_code_24h = Counter(f["code"] for f, _ in real if f["at"] >= now - DAY)
    return {
        "view": "failed", "failures": rows[:limit], "total": len(rows),
        "counts": {"24h": tally(now - DAY), "7d": tally(since)},
        "failure_codes_24h": _code_counts(by_code_24h),
        "failure_codes_7d": _code_counts(by_code_7d),
        "groups_24h": sorted(groups.values(),
                             key=lambda g: (-g["count"], g["code"])),
        "as_of": _iso(now),
    }
