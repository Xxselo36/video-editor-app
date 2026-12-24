"""Stripe subscriptions with Managed Payments (Stripe is the merchant of
record): checkout, customer portal, webhooks and reconciliation. Plain
urllib against the Stripe REST API — no SDK.

OFF until all of these are set (and auth is on, see backend/auth.py):

    STRIPE_SECRET_KEY        secret (sk_…) or restricted (rk_…) API key.
                             A sandbox key (sk_test_… / rk_test_…) puts
                             the deployment in test mode
                             (accounts.test_mode()).
    STRIPE_WEBHOOK_SECRET    signing secret of the webhook destination
                             (whsec_…); a comma list while a secret is
                             being rolled ("whsec_new,whsec_old")
    STRIPE_PRICE_STARTER     price id per plan; at least one. A comma
    STRIPE_PRICE_PRO         list keeps older prices mapped (the first
    STRIPE_PRICE_STUDIO      one is sold): "price_new,price_old"

    STRIPE_PORTAL_CONFIGURATION  optional: the customer-portal
                                 configuration (bpc_…) to open

The key alone is enough: on the production server what isn't set here is
made at Stripe by the server itself and kept (backend/stripe_setup.py
install, stripe_store.py). What is set here wins.

Billing is refused (logged, GET /billing/config says why) while the SQLite
DB is on /tmp, where subscriptions and the minutes ledger would vanish on
the next deploy. Billing on only means checkout / portal / usage display
work; uploads are refused without a plan only with CLEO_BILLING_ENFORCE=1.
And before the owner has started the sale (sale_switch.py) it is on for the
testers only (enabled_for).

State is kept in backend/accounts.py, in the status words the web app
reads (active, on_trial, cancelled, past_due, unpaid, paused, expired —
_sub_row maps Stripe's onto them). Every webhook re-reads the
subscription from the API and stores the API's answer (Stripe doesn't
deliver events in order, and the payload of a retried event can be days
old); an hourly loop re-syncs everything, because webhooks sent while
the backend redeploys can be lost for good. A full refund or a lost
dispute of a subscription payment (charge.refunded,
charge.dispute.closed) cancels the subscription in Stripe at once: a
refund alone keeps it running.

Subscriptions that came from an order (their metadata names it) have a
contract row (backend/contracts.py): it is made and followed in the
transaction that stores the subscription (_store, process_event), and it
says what they grant. The parts that sell, end and change contracts
(backend/orders.py, declarations.py, refunds.py, plan_change.py) are only
woken by events (_wake): they read Stripe themselves, and the minute loop
does what an event didn't bring.

Imported by backend/main.py, access.py and the modules above; calls block
(urllib), so they run in FastAPI's threadpool.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from backend import accounts, contracts, identity, sale_switch, stripe_store
from backend.accounts import PLAN_MINUTES, PLAN_ORDER
from backend.auth import User, auth_enabled
from backend.jobs import edit_days, keep_days, retention_days, storage_rule

API_BASE = "https://api.stripe.com"
# Pinned so the objects keep the shape this module reads (e.g. the period
# dates on the subscription items, the invoice's `parent`). The webhook
# destination is set to the same version (DEPLOY.md §7.2).
STRIPE_API_VERSION = "2026-11-18.endive"
PLAN_NAMES = {"starter": "Starter", "pro": "Pro", "studio": "Studio"}

SUBSCRIPTION_EVENTS = {
    "customer.subscription.created", "customer.subscription.updated",
    "customer.subscription.deleted", "customer.subscription.paused",
    "customer.subscription.resumed",
    # A change of plan whose payment waited for the bank's approval.
    "customer.subscription.pending_update_applied",
    "customer.subscription.pending_update_expired",
}
INVOICE_EVENTS = {"invoice.paid", "invoice.payment_failed",
                  "invoice.payment_action_required"}
CHECKOUT_EVENTS = {"checkout.session.completed"}
# Nothing about a subscription to store: they only wake the part that
# waits for them (_wake).
WAKE_EVENTS = {"checkout.session.expired", "refund.created",
               "refund.updated", "refund.failed"}
# Money that comes back: a full refund (Link support approves "cooling
# off period" refunds by default and may refund within 60 days whatever
# our policy says) or a lost dispute ends the subscription at once; a
# refund alone doesn't cancel it in Stripe. charge.dispute.created is
# only logged (Stripe may still win it).
RISK_EVENTS = {"charge.refunded", "charge.dispute.closed",
               "charge.dispute.created"}
# All that the webhook has to be sent.
EVENTS = (SUBSCRIPTION_EVENTS | INVOICE_EVENTS | CHECKOUT_EVENTS
          | WAKE_EVENTS | RISK_EVENTS)
# What nothing but an event says: Link's support or somebody in the
# Dashboard gave money back, a bank took it, a refund came back. Orders and
# subscriptions are asked for anyway (orders.run_due, reconcile).
ONLY_EVENTS = RISK_EVENTS | {"refund.created", "refund.updated",
                             "refund.failed"}
# Invoices that start a new quota period: the first one and the renewals
# (not subscription_update = proration after a plan switch).
_PERIOD_REASONS = ("subscription_create", "subscription_cycle")
# Stripe-Signature timestamps older (or newer) than this are replays.
_SIGNATURE_TOLERANCE_S = 300

_SYNC_EVERY_S = 3600
# GET /me re-reads stale subscriptions from Stripe: at most once per this
# many seconds per subscription (successful or not), and a page waits no
# longer than this for all that it asks — /me gates the editor's media token.
_REFRESH_EVERY_S = 300
_REFRESH_TIMEOUT_S = 5.0
# With less than this left of it no further call is worth it.
_LEAST_S = 1.0
# How many pages wait for Stripe at one time. Each holds one of the server's
# 40 threads; the others are for everybody who doesn't wait for it.
LOOKS_AT_ONCE = 8
# reconcile: pages of 100 subscriptions at most (10 000 subscriptions).
_RECONCILE_PAGES = 100
# catch_up: how far back without a last time (as long as Stripe itself
# tries again), how much earlier than the last time, and how many pages of
# 100 events.
_MISSED_S = 3 * 86400.0
_OVERLAP_S = 900.0
_EVENT_PAGES = 20


class BillingProviderError(Exception):
    """A failed Stripe call. status 0 = network failure (no answer),
    >= 500 = Stripe outage, otherwise Stripe's HTTP status."""

    def __init__(self, status: int, detail: str):
        detail = _redact(detail)
        super().__init__(f"Stripe HTTP {status}: {detail[:300]}")
        self.status = status
        self.detail = detail

    @property
    def outage(self) -> bool:
        """Stripe didn't answer, is down, or has had too many calls of ours:
        nothing is decided and nobody else gets an answer now either. The
        minute loop stops asking for this round (contract_loop.py)."""
        return self.status in (0, 429) or self.status >= 500


def _code(e: Exception) -> str:
    """What a log line may say of a failed call: Stripe's status or the
    exception's class. Stripe's messages quote ids of customers; an event
    is named by its own id, which finds the rest in the Dashboard."""
    return (f"Stripe {e.status}" if isinstance(e, BillingProviderError)
            else type(e).__name__)


# (o'brien@… is an address; the quote after one isn't part of it.)
_EMAIL_RE = re.compile(r"[^\s@\"<>(),;:]+@[^\s@'\"<>(),;:]+")
_KEY_RE = re.compile(r"\b(?:sk|rk|pk|whsec)_[A-Za-z0-9_*]+")


def _redact(text: str) -> str:
    """No e-mail addresses or keys in exception texts (they end up in the
    log): Stripe's error messages can quote the parameters we sent."""
    return _KEY_RE.sub("<key>", _EMAIL_RE.sub("<email>", text))


# ── configuration ────────────────────────────────────────────────────


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def _price_ids() -> dict[str, list[str]]:
    """plan → its Stripe price ids (comma list; the first one is sold,
    the others are older prices whose subscribers keep the plan — e.g.
    after a price change, which in Stripe is always a new price). Without
    any STRIPE_PRICE_… those the server made (stripe_store)."""
    out = {}
    for plan in PLAN_ORDER:
        ids = [v.strip() for v in
               _env(f"STRIPE_PRICE_{plan.upper()}").split(",") if v.strip()]
        if ids:
            out[plan] = ids
    return out or stripe_store.prices()


def prices() -> dict[str, str]:
    """plan → the price new checkouts use, for the configured plans."""
    return {plan: ids[0] for plan, ids in _price_ids().items()}


def plan_for_price(price_id: Any) -> str | None:
    for plan, ids in _price_ids().items():
        if str(price_id) in ids:
            return plan
    return None


def _webhook_secrets() -> list[str]:
    ours = _env("STRIPE_WEBHOOK_SECRET") or stripe_store.webhook_secret() or ""
    return [s.strip() for s in ours.split(",") if s.strip()]


def owed() -> bool:
    """Has anybody ordered, ever? From then on somebody may cancel or
    withdraw at any time. Asked of the database; while that is silent we
    can't know, and say yes."""
    try:
        return contracts.any_order(any_mode=True)
    except Exception:
        return True


def status() -> tuple[bool, str | None]:
    """(enabled, reason it isn't). May read the database: not on the event
    loop.

    With a new key the server has to find its prices and make a webhook
    first (stripe_setup.py). Once somebody has ordered, billing stays on
    meanwhile, however long that takes: cancelling, withdrawing and the
    contracts' files have to work, and only the sale waits
    (orders.sale_problem, "stripe")."""
    from backend import stripe_setup
    if not auth_enabled():
        return False, "auth_disabled"
    if not (_webhook_secrets() and prices()) and (
            stripe_setup.wanted() and owed()):
        return True, None
    missing = [k for k, there in (
        ("STRIPE_SECRET_KEY", _env("STRIPE_SECRET_KEY")),
        ("STRIPE_WEBHOOK_SECRET", _webhook_secrets())) if not there]
    if missing:
        return False, "missing " + ", ".join(missing)
    if not _env("STRIPE_SECRET_KEY").startswith(("sk_", "rk_")):
        # e.g. the publishable key (pk_…) pasted by mistake
        return False, "invalid STRIPE_SECRET_KEY (sk_… or rk_…)"
    if not prices():
        return False, "missing STRIPE_PRICE_<PLAN>"
    if not accounts.db_is_persistent():
        return False, "db_not_persistent"
    return True, None


def enabled() -> bool:
    return status()[0]


def testers_only() -> bool:
    """Are plans for the billing testers alone? While a sandbox key is set,
    and with a live key until the owner has started the sale
    (sale_switch.py, DEPLOY.md 7.9). For everybody else nothing is sold
    then, and all of it stays as it is without billing."""
    return accounts.test_mode() or not sale_switch.started()


def enabled_for(user_id: str) -> bool:
    """Is billing on for this account (testers_only)? From the cached
    identity only (accounts.is_billing_tester). Whoever has ordered keeps
    their contract in sight, also when they are no tester any more, or when
    the sale's row got lost: they are charged."""
    if not enabled():
        return False
    if not testers_only() or accounts.is_billing_tester(user_id):
        return True
    return contracts.ever_ordered(user_id)


def enforce() -> bool:
    """CLEO_BILLING_ENFORCE=1: uploads need a plan with minutes left."""
    return enabled() and _env("CLEO_BILLING_ENFORCE").lower() in (
        "1", "true", "yes")


def log_status() -> None:
    """Called at startup. Loud when keys are set but billing is refused.
    Never prints a key. Then the access settings' line (backend/access.py
    log_status: numbers only, silent while all of it is off)."""
    on, reason = status()
    if auth_enabled() and not _env("CLERK_SECRET_KEY") and any(
            "@" in _env(k) for k in ("CLEO_COMP_USERS",
                                     "CLEO_BILLING_TESTERS")):
        print("[billing] WARNING: CLEO_COMP_USERS / CLEO_BILLING_TESTERS "
              "list emails, but CLERK_SECRET_KEY is not set — only a "
              "verified address read from Clerk matches one, so those "
              "entries never match. Set CLERK_SECRET_KEY or list Clerk "
              "user ids.", flush=True)
    _log_access()
    if any(not s.startswith("whsec_") for s in _webhook_secrets()):
        print("[billing] WARNING: STRIPE_WEBHOOK_SECRET should be the "
              "destination's signing secret (whsec_…) — webhooks will be "
              "refused.", flush=True)
    if on:
        print(f"[billing] enabled (Stripe) — enforce={enforce()}, "
              f"test_mode={accounts.test_mode()}, "
              f"plans={sorted(prices())}", flush=True)
        if accounts.test_mode():
            print("[billing] TEST MODE (sandbox key): only sandbox "
                  "subscriptions count and only CLEO_BILLING_TESTERS / "
                  "CLEO_COMP_USERS / the owner may check out.", flush=True)
        elif testers_only():
            print("[billing] the sale isn't started: only the owner and "
                  "CLEO_BILLING_TESTERS / CLEO_COMP_USERS see plans",
                  flush=True)
    elif reason == "db_not_persistent":
        print("[billing] !!! BILLING DISABLED: the job DB is on /tmp "
              f"({accounts.db_path()}), subscriptions and minutes would be "
              "wiped on every deploy. Mount a volume at /data or set "
              "CLEO_JOB_DB to a persistent path. !!!", flush=True)
    elif _env("STRIPE_SECRET_KEY"):
        from backend import stripe_setup
        print(f"[billing] disabled: {reason}" + (
            " (the server makes it at Stripe within a minute)"
            if stripe_setup.wanted() else ""), flush=True)


def _log_access() -> None:
    """The access settings' startup line (backend/access.py imports this
    module, so it is imported here, at call time). Never fails the
    start."""
    try:
        from backend import access
        access.log_status()
    except Exception as e:
        print(f"[access] status not logged: {type(e).__name__}", flush=True)


# ── HTTP ─────────────────────────────────────────────────────────────


def _form_pairs(params: Any, prefix: str = "") -> list[tuple[str, str]]:
    """Stripe's form encoding of nested parameters:
    {"a": {"b": [{"c": 1}]}} → a[b][0][c]=1. None values are left out,
    booleans are "true" / "false"."""
    out: list[tuple[str, str]] = []
    if isinstance(params, dict):
        for k, v in params.items():
            out += _form_pairs(v, f"{prefix}[{k}]" if prefix else str(k))
    elif isinstance(params, (list, tuple)):
        for i, v in enumerate(params):
            out += _form_pairs(v, f"{prefix}[{i}]")
    elif params is None:
        pass
    elif isinstance(params, bool):
        out.append((prefix, "true" if params else "false"))
    else:
        out.append((prefix, str(params)))
    return out


def _form_encode(params: dict[str, Any] | None) -> str:
    return urllib.parse.urlencode(_form_pairs(params or {}))


def _api_url(path: str) -> str:
    """Full URL of an API path ('/v1/…'); refuses anything that isn't
    https://api.stripe.com."""
    url = path if "://" in path else API_BASE + path
    parts = urllib.parse.urlsplit(url)
    if (parts.scheme != "https" or parts.netloc != "api.stripe.com"
            or not parts.path.startswith("/v1/")):
        raise BillingProviderError(0, f"refusing non-API URL {url[:80]}")
    return url


def _stripe_request(method: str, path: str,
                    params: dict[str, Any] | None = None,
                    timeout: float = 15.0,
                    key: str | None = None,
                    strange: bool = False) -> dict[str, Any]:
    """One Stripe API call: params go into the query string (GET) or the
    form body (POST); POSTs carry an Idempotency-Key, so a network retry
    never creates a second object. Raises BillingProviderError.

    With a key that isn't known to be our account's, or that Stripe refuses
    (stripe_setup.strange), Stripe counts as silent: whatever is due waits,
    instead of believing another account that it knows none of our
    contracts. `strange`: the set-up itself, which finds that out.

    `key` (request_key): for a call that may be repeated later; without
    one every call has a fresh key. Stripe keeps the first answer to a key
    for at least 24 hours, a 500 included, and refuses the key with other
    parameters (docs.stripe.com/api/idempotent_requests). So: no answer
    (status 0), or 409 because the first call is still running → repeat
    with the same key; any other error → look whether the object exists,
    then the next key."""
    from backend import stripe_setup
    if not strange and stripe_setup.strange():
        raise BillingProviderError(0, "not with this key")
    url = _api_url(path)
    method = method.upper()
    headers = {
        "Authorization": f"Bearer {_env('STRIPE_SECRET_KEY')}",
        "Stripe-Version": STRIPE_API_VERSION,
        "Accept": "application/json",
        "User-Agent": identity.USER_AGENT,
    }
    data = None
    if method == "POST":
        data = _form_encode(params).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        headers["Idempotency-Key"] = key or str(uuid.uuid4())
    elif params:
        url += ("&" if "?" in url else "?") + _form_encode(params)
    req = urllib.request.Request(url, data=data, method=method,
                                 headers=headers)
    wait = patience(timeout)
    if not wait:
        raise BillingProviderError(0, "no time left")
    try:
        out = json.loads(_send(req, wait) or b"{}")
    except urllib.error.HTTPError as e:
        if e.code == 401 and not strange:
            _guarded("the key", stripe_setup.look_again)
        raise BillingProviderError(e.code, _error_detail(e.read()[:2000])
                                   ) from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise BillingProviderError(0, str(e)) from None
    if not isinstance(out, dict):
        raise BillingProviderError(0, "unexpected answer")
    return out


def request_key(what: str, own_id: str, attempt: int = 1) -> str:
    """The Idempotency-Key of a call that may be repeated: what it does,
    for which of our own rows, and the how-manieth attempt (count up only
    after Stripe answered). Never anything personal."""
    return f"cleo-{what}-{own_id}-{attempt}"


# When the page that waits for this has waited long enough (monotonic).
_enough: ContextVar[float] = ContextVar("enough", default=float("inf"))
_looks = threading.BoundedSemaphore(LOOKS_AT_ONCE)


@contextmanager
def in_a_hurry(since: float | None = None) -> Iterator[None]:
    """A page waits for this, from `since` on (monotonic; None: now): all
    that is asked in here, of Stripe and of the mail service
    (mailer.deliver), has _REFRESH_TIMEOUT_S together, however many calls it
    is. What there is no time for counts as not answered, or stays in the
    outbox: the minute loop goes on with it."""
    since = time.monotonic() if since is None else since
    before = _enough.set(min(_enough.get(), since + _REFRESH_TIMEOUT_S))
    try:
        yield
    finally:
        _enough.reset(before)


@contextmanager
def a_look() -> Iterator[bool]:
    """Around what a page asks of Stripe, in a hurry: may it? False when it
    has no time left, or LOOKS_AT_ONCE others are at it: then it says what
    our own copy says, at once. Else a crowd that comes back from paying
    would, while Stripe is slow, keep even those waiting who have ordered
    nothing."""
    if (not patience(_REFRESH_TIMEOUT_S)
            or not _looks.acquire(blocking=False)):
        yield False
        return
    try:
        with in_a_hurry():
            yield True
    finally:
        _looks.release()


def patience(timeout: float) -> float:
    """How long a call may take: `timeout`, or what the page has left of its
    time; 0.0 when that isn't worth a call any more."""
    left = _enough.get() - time.monotonic()
    return min(timeout, left) if left >= _LEAST_S else 0.0


def _send(req: urllib.request.Request, timeout: float) -> bytes:
    """The network call (tests replace it with a fake Stripe)."""
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _error_detail(body: bytes) -> str:
    """Stripe's error object, short: "type/code: message (param p)"
    (redacted by BillingProviderError)."""
    try:
        err = json.loads(body).get("error") or {}
        param = f" (param {err['param']})" if err.get("param") else ""
        return (f"{err.get('type') or '?'}/{err.get('code') or '-'}: "
                f"{err.get('message') or ''}{param}")
    except (ValueError, AttributeError):
        return body[:300].decode(errors="replace")


def clerk_email(user_id: str) -> str | None:
    """Primary email from the Clerk Backend API (backend/identity.py
    lookup; needs CLERK_SECRET_KEY) — verified or not: the checkout's
    prefill and the stored address. Session tokens don't carry one.
    Access never reads this (identity.resolve does, verified only)."""
    got = identity.lookup(user_id)
    return got[0] if got is not None else None


def user_email(user: User, client_email: str | None = None) -> str | None:
    """Stored email, else the token's, else Clerk's (then stored), else
    what the client sent."""
    row = accounts.ensure_user(user.id, user.email)
    if row.get("email"):
        return row["email"]
    email = clerk_email(user.id)
    if email:
        accounts.ensure_user(user.id, email)
        return email
    return client_email or None


# ── subscriptions ────────────────────────────────────────────────────


def _obj_id(value: Any) -> str:
    """An id field that may also come expanded into its object."""
    if isinstance(value, dict):
        value = value.get("id")
    return str(value) if value else ""


def _first_item(sub: dict[str, Any]) -> dict[str, Any]:
    items = (sub.get("items") or {}).get("data") or []
    return items[0] if items and isinstance(items[0], dict) else {}


def _sub_price_id(sub: dict[str, Any]) -> str:
    return _obj_id(_first_item(sub).get("price"))


def _sub_status(sub: dict[str, Any]) -> tuple[Any, float | None,
                                              float | None]:
    """(our status, renews_at, ends_at) of a Stripe subscription, in the
    words accounts.py and the web app use:

        active                               → active
        trialing                             → on_trial (renews at trial_end)
        active / trialing, cancel scheduled  → cancelled (ends_at = cancel_at
          (cancel_at_period_end or cancel_at)   or the period end)
        past_due, unpaid, paused             → unchanged
        canceled                             → expired (ended_at)
        incomplete (first payment pending)   → unpaid: no access, but it
                                               blocks a second checkout
        incomplete_expired                   → expired
    """
    st = sub.get("status")
    period_end = accounts.parse_ts(
        _first_item(sub).get("current_period_end")
        or sub.get("current_period_end"))
    cancel_at = accounts.parse_ts(sub.get("cancel_at"))
    ended = accounts.parse_ts(sub.get("ended_at") or sub.get("canceled_at"))
    if st in ("active", "trialing"):
        renews = period_end
        if st == "trialing":
            renews = accounts.parse_ts(sub.get("trial_end")) or period_end
        if sub.get("cancel_at_period_end") or cancel_at:
            return "cancelled", renews, cancel_at or period_end or renews
        return ("on_trial" if st == "trialing" else "active"), renews, None
    if st in contracts.UNPAID:
        return st, period_end, None
    if st == "incomplete":
        return "unpaid", period_end, None
    if st in ("canceled", "incomplete_expired"):
        return "expired", period_end, ended
    return st, period_end, None


def _sub_row(sub: dict[str, Any], user_id: str,
             fetched_at: float) -> dict[str, Any]:
    """accounts.subscriptions row from a Stripe Subscription object (as
    the API returned it). fetched_at: when the read that returned `sub`
    STARTED (time.time() taken before the request), never when it
    answered — see ls_updated_at below."""
    status_, renews, ends = _sub_status(sub)
    price_id = _sub_price_id(sub)
    return {
        "id": str(sub.get("id")),
        "user_id": user_id,
        "variant_id": price_id,          # the column holds the price id
        "plan": plan_for_price(price_id),
        "status": status_,
        "test_mode": 0 if sub.get("livemode") else 1,
        "customer_id": _obj_id(sub.get("customer")),
        "renews_at": renews,
        "ends_at": ends,
        # Stripe portal sessions are made per request (portal_url()).
        "portal_url": None,
        "update_payment_url": None,
        "raw_json": accounts.dump_json(sub),
        "created_at": accounts.parse_ts(sub.get("created")),
        # Stripe subscriptions have no "updated" time: every row is
        # written from a fresh API read, so the time that read started
        # orders them (upsert_subscription_tx skips a write older than
        # the stored one). The start, not the answer: of two overlapping
        # reads, the one that started first may have seen the older
        # state and still answer last — stamped with its answer time it
        # would win. A row is never newer than the start of its read.
        "ls_updated_at": fetched_at,
    }


def fetch_subscription(sub_id: str, timeout: float = 15.0) -> dict[str, Any]:
    return _stripe_request(
        "GET", f"/v1/subscriptions/{urllib.parse.quote(sub_id, safe='')}",
        timeout=timeout)


def _sync_known(row: dict[str, Any], prev: dict[str, Any] | None) -> bool:
    """Store a fresh copy of a subscription we already track. Its price
    may no longer map to a plan (switched in the portal, or a
    STRIPE_PRICE_* changed): it is stored anyway, with plan None, so
    status changes (cancel, expiry, pause, failed payment) still apply
    and it stops granting the old plan instead of keeping it forever."""
    if row["plan"] is None and (prev or {}).get("plan"):
        print("[billing] a subscription: price "
              f"{row['variant_id']} is not mapped to a plan "
              "(STRIPE_PRICE_*) — it no longer grants "
              f"{prev['plan']}", flush=True)
    return _store(row)


def _store(row: dict[str, Any], why: str | None = None) -> bool:
    """Store a fresh copy of a subscription and, in the same transaction,
    what it means for its contract (contracts.follow_tx): one that came
    from an order is never there without its contract row, which grants
    nothing until the order is unlocked. False when a newer copy is
    stored already."""
    def _do(conn: Any) -> bool:
        if not accounts.upsert_subscription_tx(conn, row):
            return False
        contracts.follow_tx(conn, row, why=why)
        return True
    return accounts._tx(_do)


def _ensure_account(user_id: str) -> None:
    """The account's row, made when something of Stripe's is the first we
    hear of it: but never again for an account that was deleted
    (backend/account_deletion.py). Its orders are still there, and whoever
    orders has a row; the last events about its subscription come after the
    deletion."""
    if accounts.get_user(user_id) is None and contracts.orders_of(user_id):
        return
    try:
        accounts.ensure_user(user_id)
    except accounts.AccountGone:
        pass


def store_subscription(sub: dict[str, Any], user_id: str,
                       fetched_at: float) -> bool:
    """Store a Subscription object that came with something else (an
    expanded checkout session, the answer to an update). `fetched_at`:
    when that call STARTED (_sub_row)."""
    _ensure_account(user_id)
    return _store(_sub_row(sub, user_id, fetched_at))


def _invoice_subscription(inv: dict[str, Any]) -> str:
    """The subscription an invoice bills (since the basil API version in
    parent.subscription_details; `subscription` before)."""
    parent = inv.get("parent") or {}
    details = parent.get("subscription_details") or {}
    return _obj_id(details.get("subscription") or inv.get("subscription"))


def _invoice_period_start(inv: dict[str, Any]) -> float | None:
    """Start of the period a first / renewal invoice paid for: the
    subscription line's period.start (the latest one: a renewal invoice
    can also carry proration lines for the previous period, which are
    skipped), else when the invoice was created. Never the
    subscription's current_period_start: Stripe moves that when it
    creates the renewal invoice, paid or not, which would reset a
    past_due user's minutes."""
    return (_line_time(_month_line(inv), "start")
            or accounts.parse_ts(inv.get("created")))


def _month_line(inv: dict[str, Any]) -> dict[str, Any]:
    """The invoice's line for a full month: the latest one that is no
    proration ({} without one). A change of plan that starts a new month
    has one too; Stripe calls only the credit for the old one a proration
    (docs.stripe.com/billing/subscriptions/prorations)."""
    best: dict[str, Any] = {}
    for line in (inv.get("lines") or {}).get("data") or []:
        if not isinstance(line, dict):
            continue
        item = (line.get("parent") or {}).get("subscription_item_details") or {}
        if line.get("proration") or item.get("proration"):
            continue
        start = _line_time(line, "start")
        if start and start > (_line_time(best, "start") or 0.0):
            best = line
    return best


def _line_time(line: dict[str, Any], which: str) -> float | None:
    return accounts.parse_ts((line.get("period") or {}).get(which))


@dataclass(frozen=True)
class InvoiceFacts:
    """What an invoice of a subscription says
    (docs.stripe.com/api/invoices/object). start / end: the full month it
    pays for, None when it pays for none (only the rest of one); price_id,
    plan and amount: what that month is."""
    id: str
    subscription_id: str
    reason: str                 # billing_reason
    status: str                 # "paid", "open", …
    start: float | None
    end: float | None
    price_id: str
    plan: str | None
    amount: int | None          # the month's price in cents
    amount_paid: int
    currency: str
    paid_at: float | None = None


def invoice_facts(inv: dict[str, Any]) -> InvoiceFacts:
    line = _month_line(inv)
    reason = str(inv.get("billing_reason") or "")
    start = (_invoice_period_start(inv) if reason in _PERIOD_REASONS
             else _line_time(line, "start"))
    price = _obj_id(((line.get("pricing") or {}).get("price_details")
                     or {}).get("price") or line.get("price"))
    amount = line.get("amount")
    return InvoiceFacts(
        id=_obj_id(inv), subscription_id=_invoice_subscription(inv),
        reason=reason, status=str(inv.get("status") or "paid"), start=start,
        end=_line_time(line, "end") if start else None, price_id=price,
        plan=plan_for_price(price) if price else None,
        amount=amount if isinstance(amount, int) else None,
        amount_paid=int(inv.get("amount_paid") or 0),
        currency=str(inv.get("currency") or "").upper(),
        paid_at=accounts.parse_ts((inv.get("status_transitions") or {}
                                   ).get("paid_at")))


def _period_invoice(inv: dict[str, Any]) -> bool:
    return (inv.get("billing_reason") in _PERIOD_REASONS
            and inv.get("status", "paid") == "paid")


def refresh_period(sub_id: str, timeout: float = 15.0) -> None:
    """Period start from the latest paid first / renewal invoice."""
    resp = _stripe_request("GET", "/v1/invoices", {
        "subscription": sub_id, "status": "paid", "limit": 10},
        timeout=timeout)
    invoices = [inv for inv in resp.get("data") or []
                if isinstance(inv, dict) and _period_invoice(inv)
                and _invoice_period_start(inv)]
    if not invoices:
        return
    newest = max(invoices, key=lambda inv: _invoice_period_start(inv) or 0.0)
    accounts.set_period_start(sub_id, _invoice_period_start(newest) or 0.0)
    # The contract's month too: the event that said it was paid was lost.
    facts = invoice_facts(newest)
    _give_back(accounts._tx(lambda conn: _month_tx(conn, sub_id, facts)))


def heard_all(contract: dict[str, Any] | None) -> dict[str, Any] | None:
    """A contract as it is, its month asked of Stripe when it is over by our
    books: the next one can be paid, and the event about it late or lost.
    Whoever ends, changes or undoes something about a contract asks this
    before deciding, or the month somebody has just paid is taken for an
    unpaid one. Raises BillingProviderError while Stripe doesn't answer."""
    if (contract is None or contract["ended_at"] is not None
            or (contract["period_end"] or 0) > time.time()):
        return contract
    refresh_period(contract["subscription_id"])
    return contracts.contract_get(contract["subscription_id"])


def _month_tx(conn: Any, sub_id: str, facts: InvoiceFacts) -> str | None:
    """contracts.paid_month_tx with what a paid invoice says. Money that
    came after a declared end has to go back: written down in the same
    transaction, as the case charged_after_end with the invoice in its
    numbers. The id of that case, else None."""
    moved = contracts.paid_month_tx(
        conn, sub_id, reason=facts.reason, start=facts.start, end=facts.end,
        plan=facts.plan, price_id=facts.price_id, amount=facts.amount,
        paid_at=facts.paid_at)
    if moved != "after_end":
        return None
    contract = contracts.contract_get(sub_id, conn) or {}
    contracts.case_add(
        "charged_after_end", key=facts.id, user_id=contract.get("user_id"),
        order_id=contract.get("order_id"), subscription_id=sub_id,
        numbers={"invoice_id": facts.id, "amount": facts.amount_paid,
                 "currency": facts.currency}, todo=True, conn=conn)
    case = contracts.case_get("charged_after_end", facts.id, conn)
    return case["id"] if case else None


def _give_back(case_id: str | None) -> None:
    """After that transaction: do it now; what fails the minute loop
    repeats (backend/declarations.py apply)."""
    if case_id is not None:
        from backend import declarations
        _guarded("declarations", lambda: declarations.apply(case_id))


def _period_stale(sub: dict[str, Any], now: float) -> bool:
    start = sub.get("period_start")
    return not start or accounts.add_months(start, 1) <= now


# Somebody whose payment is open and who opens the app has probably just made
# up for it: read again this soon, not after _REFRESH_EVERY_S.
_REFRESH_UNPAID_S = 20

_refresh_lock = threading.Lock()
_refresh_tried: dict[str, float] = {}  # subscription id → last attempt
_REFRESH_OUTAGE = "*"  # key in _refresh_tried: Stripe last found unreachable


def silent(now: float, for_s: float = _REFRESH_EVERY_S) -> bool:
    """Did a page wait for Stripe in vain in the last `for_s` seconds? Then
    the next one doesn't try."""
    with _refresh_lock:
        return now - _refresh_tried.get(_REFRESH_OUTAGE, 0.0) < for_s


def note_silence(now: float) -> None:
    with _refresh_lock:
        _refresh_tried[_REFRESH_OUTAGE] = now


def refresh_user(user_id: str, now: float | None = None) -> None:
    """Re-read a user's subscriptions from Stripe when the local copy
    looks stale (renewal/end date passed, its paid month over, a payment
    open, or last sync > 1 h) — covers lost webhooks. Never raises; the
    local state is used on errors.

    Runs inside GET /me, so it is cheap to call: each subscription is
    tried at most every _REFRESH_EVERY_S (_REFRESH_UNPAID_S) whether the
    call worked or not (a failure bumps no `updated_at`), only while few
    others are at it and for a short time (a_look), and a Stripe outage
    pauses all refreshes for _REFRESH_EVERY_S."""
    now = time.time() if now is None else now
    if silent(now):
        return
    mode = accounts.test_mode()
    for sub in accounts.subscriptions_for(user_id):
        if bool(sub.get("test_mode")) != mode or str(sub["id"]).isdigit():
            # A key sees one mode only, and Lemon Squeezy rows (numeric
            # ids) aren't Stripe's: the read would 404 every time.
            continue
        synced = now - (sub.get("updated_at") or 0)
        with _refresh_lock:
            tried = now - _refresh_tried.get(sub["id"], 0.0)
        unpaid = sub.get("status") in contracts.UNPAID
        passed = sub.get("status") != "expired" and (
            unpaid or bool(sub.get("period_start")) and _period_stale(
                sub, now) or any((sub.get(k) or now + 1) < now
                                 for k in ("renews_at", "ends_at")))
        every = _REFRESH_UNPAID_S if unpaid else _REFRESH_EVERY_S
        if (min(synced, tried) < every
                or not (passed or synced > _SYNC_EVERY_S)):
            continue
        with a_look() as may:
            if not may or not _read_again(sub, user_id, now):
                break


def _read_again(sub: dict[str, Any], user_id: str, now: float) -> bool:
    """One subscription for refresh_user. False when Stripe can't be
    reached: don't wait for the others (or for other users' subscriptions)
    too."""
    with _refresh_lock:
        _refresh_tried[sub["id"]] = now
    try:
        started = time.time()
        row = _sub_row(fetch_subscription(sub["id"]), user_id, started)
        _sync_known(row, sub)
        cur = accounts.get_subscription(sub["id"]) or sub
        if accounts.grants_access(cur, now) and _period_stale(cur, now):
            refresh_period(sub["id"])
    except (BillingProviderError, KeyError, TypeError, AttributeError) as e:
        print(f"[billing] refresh of a subscription failed: {_code(e)}",
              flush=True)
        if isinstance(e, BillingProviderError) and (
                e.status == 0 or e.status >= 500):
            note_silence(now)
            return False
    return True


def reconcile(now: float | None = None) -> int:
    """Re-sync every subscription of the account (hourly). Known ones are
    stored again whatever their price (so a switch to an unmapped price
    stops granting the plan); unknown ones only when their price is one
    of ours (current or retired) and their metadata carries our signed
    user id. Returns how many rows were written."""
    now = time.time() if now is None else now
    known = accounts.all_subscription_ids()
    ours = {pid for ids in _price_ids().values() for pid in ids}
    written = 0
    after: str | None = None
    for _ in range(_RECONCILE_PAGES):
        params: dict[str, Any] = {"status": "all", "limit": 100}
        if after:
            params["starting_after"] = after
        fetched = time.time()  # before the read (see _sub_row)
        resp = _stripe_request("GET", "/v1/subscriptions", params)
        data = [d for d in resp.get("data") or [] if isinstance(d, dict)]
        for sub in data:
            sid = str(sub.get("id"))
            prev = accounts.get_subscription(sid) if sid in known else None
            if prev is not None:
                user_id = prev["user_id"]
            else:
                if _sub_price_id(sub) not in ours:
                    continue  # another product of the account
                user_id = _signed_user_id(sub.get("metadata"))
                if not user_id:
                    continue
                _ensure_account(user_id)
                print("[billing] reconcile: attached a subscription to its "
                      "account (signed metadata)", flush=True)
            row = _sub_row(sub, user_id, fetched)
            if _sync_known(row, prev):
                written += 1
            cur = accounts.get_subscription(sid)
            if cur and accounts.grants_access(cur, now) and _period_stale(cur, now):
                try:
                    refresh_period(sid)
                except BillingProviderError as e:
                    print(f"[billing] a subscription's invoices: {_code(e)}",
                          flush=True)
        if not resp.get("has_more") or not data:
            break
        after = str(data[-1].get("id"))
    return written


def reconcile_loop() -> None:
    """Daemon thread started by main.lifespan (like _retention_loop)."""
    time.sleep(60)
    while True:
        try:
            if enabled():
                n = reconcile()
                if n:
                    print(f"[billing] reconcile updated {n} subscription(s)",
                          flush=True)
        except Exception as e:
            print(f"[billing] reconcile failed: {_code(e)}", flush=True)
        time.sleep(_SYNC_EVERY_S)


# ── webhook ──────────────────────────────────────────────────────────


def verify_signature(raw: bytes, header: str,
                     now: float | None = None) -> bool:
    """Stripe-Signature: "t=<unix>,v1=<hex>[,v1=<hex>…]" plus entries we
    ignore (v0, and the unsigned debug entries). v1 = hex HMAC-SHA256 of
    f"{t}.{raw body}" with the destination's secret; any configured
    secret (STRIPE_WEBHOOK_SECRET may list the old one while rolling) and
    any v1 may match. Timestamps more than 5 min off are refused
    (replays). Compared as bytes: compare_digest on str raises TypeError
    for non-ASCII input. Never raises: anyone can send this header."""
    secrets = _webhook_secrets()
    if not secrets or not header:
        return False
    t = ""
    v1: list[bytes] = []
    for part in header.split(","):
        key, sep, value = part.strip().partition("=")
        if not sep:
            continue
        if key == "t" and not t:
            t = value.strip()
        elif key == "v1":
            v1.append(value.strip().encode("latin-1", "replace"))
    # 12 digits cover Unix seconds for thousands of years; longer ones
    # would make int() refuse (> 4300 digits) or the float math overflow.
    if not (t.isascii() and t.isdigit()) or len(t) > 12 or not v1:
        return False
    now = time.time() if now is None else now
    try:
        if abs(now - int(t)) > _SIGNATURE_TOLERANCE_S:
            return False
    except (ValueError, OverflowError):
        return False
    signed = t.encode() + b"." + raw
    ok = False
    for secret in secrets:
        expected = hmac.new(secret.encode(), signed,
                            hashlib.sha256).hexdigest().encode()
        for sig in v1:
            ok |= hmac.compare_digest(expected, sig)
    return ok


_unsigned_said = 0.0


def unsigned(now: float | None = None) -> None:
    """A webhook call was refused: said once an hour at most, because
    anybody can send one. Stripe's own ones look like this when the webhook
    was made with another secret; the hourly look puts that right
    (stripe_setup.run_due)."""
    global _unsigned_said
    now = time.time() if now is None else now
    if 0 <= now - _unsigned_said < 3600.0:
        return
    _unsigned_said = now
    print("[billing] a webhook call without our signature was refused",
          flush=True)


def checkout_signature(user_id: str) -> str:
    """Goes into our checkout sessions' metadata (and the subscription's)
    next to the user id: proof that this backend created the checkout for
    that user. Payment Links and dashboard-made subscriptions let anyone
    put any user id into metadata / client_reference_id, and Clerk ids
    aren't secret."""
    key = accounts.checkout_secret().encode()
    return hmac.new(key, f"checkout:{user_id}".encode(),
                    hashlib.sha256).hexdigest()


def _signed_user_id(metadata: Any) -> str:
    """The signed user id from Stripe metadata, else ""."""
    if not isinstance(metadata, dict):
        return ""
    user_id = str(metadata.get("user_id") or "")
    sig = str(metadata.get("sig") or "")
    if not user_id:
        return ""
    if sig and hmac.compare_digest(sig.encode("latin-1", "replace"),
                                   checkout_signature(user_id).encode()):
        return user_id
    print("[billing] metadata user_id without a valid signature ignored",
          flush=True)
    return ""


def _risk_revokes(etype: str, obj: dict[str, Any]) -> str:
    """Why a risk event ends the subscription ("" = it doesn't): a fully
    refunded charge, or a dispute closed as lost."""
    if etype == "charge.refunded":
        amount = obj.get("amount")
        refunded = obj.get("amount_refunded")
        full = obj.get("refunded") is True or (
            isinstance(amount, int) and isinstance(refunded, int)
            and amount > 0 and refunded >= amount)
        return "refunded" if full else ""
    if etype == "charge.dispute.closed":
        return "dispute_lost" if obj.get("status") == "lost" else ""
    return ""


def fetch_invoice(invoice_id: str, timeout: float = 15.0) -> dict[str, Any]:
    return _stripe_request(
        "GET", f"/v1/invoices/{urllib.parse.quote(invoice_id, safe='')}",
        timeout=timeout)


def _charge_period_invoice(payment_intent: str, changes: bool = False
                           ) -> dict[str, Any] | None:
    """The first / renewal invoice a payment paid, else None; with
    `changes` also the invoice of a change of plan of a contract. On the
    pinned API version a charge has no `invoice`: the invoice comes from
    the invoice payments of its PaymentIntent."""
    resp = _stripe_request("GET", "/v1/invoice_payments", {
        "payment": {"type": "payment_intent",
                    "payment_intent": payment_intent},
        "limit": 10})
    for pay in resp.get("data") or []:
        if not isinstance(pay, dict):
            continue
        inv = pay.get("invoice")
        if not isinstance(inv, dict):
            inv_id = _obj_id(inv)
            if not inv_id:
                continue
            inv = fetch_invoice(inv_id)
        sub_id = _invoice_subscription(inv)
        if sub_id and (_period_invoice(inv) or (
                changes and inv.get("billing_reason") == "subscription_update"
                and contracts.contract_get(sub_id) is not None)):
            return inv
    return None


def older_month(inv: dict[str, Any], contract: dict[str, Any]) -> bool:
    """Did this invoice pay a month before the one that runs? Money that
    comes back of it says nothing about the month that is paid now."""
    start = invoice_facts(inv).start
    return bool(start and contract["period_start"]
                and start < contract["period_start"] - 3600)


def _runs_on(etype: str, inv: dict[str, Any], sub_id: str, revoke: str
             ) -> bool:
    """A payment of a contract's went back whole. Does the contract go on
    all the same? Yes when a later month is paid (Link's support may give
    money back for 60 days), or when only the rest of a month was billed:
    then it is a case for the owner, who can end it. For the running month
    it ends, as for a subscription without an order."""
    contract = contracts.contract_get(sub_id)
    if contract is None or contract["ended_at"] is not None:
        return False
    # The event about a renewal can have been lost.
    refresh_period(sub_id)
    contract = contracts.contract_get(sub_id) or contract
    facts = invoice_facts(inv)
    if facts.start and not older_month(inv, contract):
        return False
    order = next((o for o in contracts.orders_of(contract["user_id"])
                  if o["invoice_id"] == facts.id), None)
    contracts.case_add(
        "foreign_refund" if revoke == "refunded" else "dispute_lost",
        key=facts.id, user_id=contract["user_id"],
        order_id=order["id"] if order else contract["order_id"],
        subscription_id=sub_id,
        numbers={"amount": facts.amount_paid, "currency": facts.currency,
                 "paid": facts.amount_paid})
    print(f"[billing] {etype}: not the month that runs, so the contract goes "
          "on (on the owner's list)", flush=True)
    return True


def cancel_subscription(sub_id: str) -> dict[str, Any]:
    """End a subscription now (no proration credit); returns the
    canceled Subscription. Managed Payments allows this through the API."""
    return _stripe_request(
        "DELETE", f"/v1/subscriptions/{urllib.parse.quote(sub_id, safe='')}")


# ── what the contracts' parts ask of Stripe ──────────────────────────
# Each may be repeated. All raise BillingProviderError while Stripe
# doesn't answer or says no.

_OVER = ("canceled", "incomplete_expired")


def end_now(sub_id: str, why: str | None = None) -> None:
    """End a subscription at once and store that: a withdrawal, a payment
    that came too late, a deleted account. No credit and no last invoice
    (docs.stripe.com/api/subscriptions/cancel: prorate and invoice_now are
    off unless asked for). One that is over already, or that Stripe no
    longer knows (a customer had their data deleted), is only stored as
    over."""
    known = accounts.get_subscription(sub_id)
    started = time.time()
    sub: dict[str, Any] | None
    try:
        sub = cancel_subscription(sub_id)
    except BillingProviderError as refused:
        if refused.status not in (400, 404):
            raise
        started = time.time()
        try:
            sub = fetch_subscription(sub_id)
        except BillingProviderError as e:
            if e.status != 404:
                raise
            sub = None
        if sub is not None and sub.get("status") not in _OVER:
            raise
    if known is None:
        return
    _store(_sub_row(sub, known["user_id"], started) if sub is not None
           else {**known, "status": "expired", "ends_at": started,
                 "ls_updated_at": started}, why)


def end_at(sub_id: str, at: float | None, key: str) -> None:
    """Let a subscription end with its paid month (`at` None:
    cancel_at_period_end), or at the end of a later one (cancel_at: a
    month's end to the second, contract_math.month_end, so there is no
    broken month to bill), and store that. Both keep it running until
    then and can be taken back in the portal
    (docs.stripe.com/billing/subscriptions/cancel)."""
    params: dict[str, Any] = (
        {"cancel_at_period_end": True} if at is None
        else {"cancel_at": int(at), "proration_behavior": "none"})
    started = time.time()
    sub = _stripe_request(
        "POST", f"/v1/subscriptions/{urllib.parse.quote(sub_id, safe='')}",
        params, key=key)
    known = accounts.get_subscription(sub_id)
    if known is not None:
        _store(_sub_row(sub, known["user_id"], started))


def cycle_anchor(sub_id: str) -> float | None:
    """The moment Stripe counts a subscription's months from
    (billing_cycle_anchor, in our stored copy): with it contract_math.
    month_end finds the end of a later month to the second, also for a
    contract that began on a 31st."""
    sub = accounts.get_subscription(sub_id)
    try:
        raw = json.loads((sub or {}).get("raw_json") or "{}")
        return accounts.parse_ts(raw.get("billing_cycle_anchor"))
    except (ValueError, AttributeError):
        return None


def session_get(session_id: str, timeout: float = 15.0) -> dict[str, Any]:
    """A checkout session with its subscription and invoice as objects.
    status "open" / "complete" / "expired"; payment_status "paid"."""
    return _stripe_request(
        "GET", "/v1/checkout/sessions/"
               + urllib.parse.quote(session_id, safe=""),
        {"expand": ["subscription", "invoice"]}, timeout=timeout)


def session_expire(session_id: str, key: str) -> dict[str, Any]:
    """End a checkout session so that nobody can pay it any more. Stripe
    refuses (400) one that isn't open: paid, or over already
    (docs.stripe.com/api/checkout/sessions/expire): read it then."""
    return _stripe_request(
        "POST", "/v1/checkout/sessions/"
                + urllib.parse.quote(session_id, safe="") + "/expire",
        {}, key=key)


def invoices_of(sub_id: str, status: str | None = None
                ) -> list[dict[str, Any]]:
    """A subscription's invoices, newest first, of one status or of any
    (docs.stripe.com/api/invoices/list)."""
    resp = _stripe_request("GET", "/v1/invoices", {
        "subscription": sub_id, "status": status, "limit": 100})
    return [i for i in resp.get("data") or [] if isinstance(i, dict)]


def void_invoice(invoice_id: str, key: str) -> dict[str, Any]:
    """Withdraw an open invoice, so that it is never collected: a change of
    plan that isn't wanted any more (this drops the pending update too), a
    renewal nobody paid before the contract ended."""
    return _stripe_request(
        "POST", f"/v1/invoices/{urllib.parse.quote(invoice_id, safe='')}/void",
        {}, key=key)


# What can still be paid, and voided (docs.stripe.com/invoicing/overview). A
# draft can be neither: nobody has a page to pay it on.
PAYABLE = ("open", "uncollectible")


def void_open(sub_id: str, own_id: str, attempt: int = 1) -> list[str]:
    """A subscription is over, but what it still had to bill can be paid on:
    Stripe only stops collecting it (docs.stripe.com/billing/subscriptions/
    cancel), and the page in its mails goes on taking money for a month
    nobody gets. Voids all of it; the invoices Stripe keeps open all the
    same (whether Managed Payments lets us, its documents don't say).
    Raises BillingProviderError while Stripe doesn't answer."""
    left = []
    for inv in invoices_of(sub_id):
        if inv.get("status") not in PAYABLE:
            continue
        inv_id = _obj_id(inv)
        try:
            void_invoice(inv_id, request_key("void", f"{own_id}-{inv_id}",
                                             attempt))
        except BillingProviderError as e:
            if e.outage:
                raise
            if fetch_invoice(inv_id).get("status") in PAYABLE:
                left.append(inv_id)     # (else: just paid, or void by now)
    return left


def paid_after_end(sub_id: str) -> None:
    """What was paid on an ended contract's invoices after its end, or for a
    month beyond it, goes back (_month_tx): also when the event about it got
    lost. What is on its way back already stays as it is."""
    contract = contracts.contract_get(sub_id)
    if contract is None:
        return
    back = {r["invoice_id"] for o in contracts.orders_of(contract["user_id"])
            if o["subscription_id"] == sub_id
            for r in contracts.refunds_of(o["id"])}
    for inv in invoices_of(sub_id, "paid"):
        facts = invoice_facts(inv)
        if facts.id not in back:
            _give_back(accounts._tx(
                lambda conn, f=facts: _month_tx(conn, sub_id, f)))


@dataclass(frozen=True)
class Payment:
    """How an invoice was paid: what a refund needs."""
    payment_intent: str
    amount: int
    currency: str


def invoice_payment(invoice_id: str) -> Payment | None:
    """The payment that settled an invoice (docs.stripe.com/api/
    invoice-payment/list); None while there is none."""
    resp = _stripe_request("GET", "/v1/invoice_payments", {
        "invoice": invoice_id, "status": "paid", "limit": 10})
    for pay in resp.get("data") or []:
        intent = _obj_id(((pay or {}).get("payment") or {}
                          ).get("payment_intent"))
        if intent:
            return Payment(intent, int(pay.get("amount_paid") or 0),
                           str(pay.get("currency") or "").upper())
    return None


def process_event(event: dict[str, Any]) -> dict[str, Any]:
    """Apply one verified Stripe event. Returns a small result for the
    log / response; raises when Stripe should retry (→ HTTP 500): also
    when the subscription can't be re-read — the payload is never
    applied, it can be older than what we stored.

    Idempotent on event.id, recorded in the same transaction as the
    change (accounts.apply_event), so a failed write is retried in full.

    Risk events (RISK_EVENTS): a full refund or a lost dispute of a
    first / renewal payment cancels the subscription in Stripe at once
    and stores the canceled state (no access); of a contract only when it
    was the running month's, also one that began with a change of plan and
    whose payment was disputed (_runs_on). A partial refund, a won
    dispute or a refunded proration payment changes nothing.

    A subscription that came from an order: its contract follows in the
    same transaction, and what sells, ends and changes contracts is woken
    afterwards (_wake).
    """
    etype = str(event.get("type") or "")
    event_id = str(event.get("id") or "")
    obj = (event.get("data") or {}).get("object") or {}
    if etype not in EVENTS:
        return {"ignored": f"event {etype or '?'}"}
    if not event_id or not isinstance(obj, dict):
        return {"ignored": "invalid event"}
    if bool(event.get("livemode")) == accounts.test_mode():
        # A sandbox event on the live deployment or the other way round
        # (a destination sending both modes): not this deployment's.
        print(f"[billing] webhook {etype} {event_id} from the other mode "
              "ignored", flush=True)
        return {"ignored": "other mode"}
    if etype in WAKE_EVENTS:
        if not _wake(etype, obj, ""):
            # Nothing of it is stored: a refund that failed weeks later is
            # only known from here. Stripe sends it again (up to 3 days).
            raise RuntimeError(f"{etype}: a part failed")
        return {"woke": etype}

    signed = ""
    revoke = ""
    if etype in RISK_EVENTS:
        if etype == "charge.dispute.created":
            print(f"[billing] {event_id}: a dispute was opened (reason "
                  f"{obj.get('reason') or '?'}) — access ends only if it "
                  "is lost", flush=True)
            return {"ignored": "dispute opened (logged)"}
        revoke = _risk_revokes(etype, obj)
        if not revoke:
            return {"ignored": "partial refund" if etype == "charge.refunded"
                    else f"dispute {obj.get('status') or '?'}"}
        if accounts.event_seen(event_id):
            return {"duplicate": True}
        pi = _obj_id(obj.get("payment_intent"))
        # A change to a bigger plan pays a whole new month. (Money Link
        # gives back for one is a case: refunds.on_event.)
        inv = (_charge_period_invoice(pi, changes=revoke == "dispute_lost")
               if pi else None)
        if inv is None:
            # A one-off payment, another product, or a proration payment
            # (plan switch): the subscription itself stays.
            print(f"[billing] {etype} {event_id}: no first / renewal "
                  "invoice — nothing to revoke", flush=True)
            return {"ignored": "no subscription payment"}
        sub_id = _invoice_subscription(inv)
        if _runs_on(etype, inv, sub_id, revoke):
            return {"ignored": "not the running month (listed)"}
    elif etype in CHECKOUT_EVENTS:
        sub_id = _obj_id(obj.get("subscription"))
        signed = _signed_user_id(obj.get("metadata"))
        ref = str(obj.get("client_reference_id") or "")
        if signed and ref and ref != signed:
            print(f"[billing] {etype} {event_id}: client_reference_id "
                  "doesn't match the signed user id — ignored", flush=True)
            signed = ""
    elif etype in INVOICE_EVENTS:
        sub_id = _invoice_subscription(obj)
    else:
        sub_id = _obj_id(obj)
    if not sub_id:
        return {"ignored": "no subscription id"}
    if accounts.event_seen(event_id):
        return {"duplicate": True}

    existing = accounts.get_subscription(sub_id)
    # The API's answer, not the payload (events arrive out of order and
    # retries can be days old). A failed read raises → Stripe retries.
    # Stamped with the time the read started (see _sub_row).
    fetched = time.time()
    fresh = fetch_subscription(sub_id)
    if existing is not None:
        user_id = existing["user_id"]  # a subscription never changes owner
    else:
        user_id = signed or _signed_user_id(fresh.get("metadata"))
    if not user_id:
        # Other products of the account, purchases through Payment Links
        # or the dashboard (no signed user id): not ours.
        print(f"[billing] webhook {etype} {event_id} without user_id ignored",
              flush=True)
        return {"ignored": "no user_id"}

    row = _sub_row(fresh, user_id, fetched)
    if row["plan"] is None:
        if existing is None:
            print(f"[billing] webhook {etype} {event_id}: unknown price "
                  f"{row['variant_id']} ignored", flush=True)
            return {"ignored": "unknown price"}
        # A subscription we track moved to an unmapped price: still
        # apply it (plan None), or it would keep its old plan for good.
        print(f"[billing] webhook {etype} {event_id}: price "
              f"{row['variant_id']} is not mapped to a plan — it no longer "
              f"grants {existing.get('plan')}", flush=True)

    if revoke and fresh.get("status") not in ("canceled",
                                              "incomplete_expired"):
        # The money went back: end the subscription now, or it keeps
        # granting (and renewing) — a refund doesn't cancel it. A failed
        # call raises → Stripe retries the event; the retry finds it
        # canceled and only stores that.
        fetched = time.time()
        fresh = cancel_subscription(sub_id)
        print(f"[billing] {etype} {event_id}: the subscription is ended "
              f"({revoke})", flush=True)
        row = _sub_row(fresh, user_id, fetched)

    period = None
    if etype == "invoice.paid" and _period_invoice(obj):
        period = _invoice_period_start(obj)

    _ensure_account(user_id)
    facts = invoice_facts(obj) if etype == "invoice.paid" else None
    after_end: list[str | None] = []

    def _apply(conn):
        if accounts.upsert_subscription_tx(conn, row):
            contracts.follow_tx(conn, row, why=revoke or None)
        if period:
            accounts.set_period_start_tx(conn, sub_id, period)
        if facts is not None and facts.status == "paid":
            after_end.append(_month_tx(conn, sub_id, facts))

    applied = accounts.apply_event(event_id, _apply)
    if applied:
        for case_id in after_end:
            _give_back(case_id)
        _wake(etype, obj, sub_id)
    out = {"applied": applied, "subscription": sub_id,
           "status": row["status"]}
    if revoke:
        out["revoked"] = revoke
    return out


def catch_up(now: float) -> int:
    """ONLY_EVENTS that never reached us, because the webhook was gone,
    switched off or another process's, or this one was away: asked for once
    an hour (stripe_setup.run_due), oldest first. How many said something
    new.

    docs.stripe.com/api/events/list: 30 days back at most, each in the
    account's API version, not in ours; what process_event reads of a
    charge, a dispute and a refund is the same in both."""
    last = stripe_store.read().get("events_until")
    since = last - _OVERLAP_S if last else now - _MISSED_S
    found: list[dict[str, Any]] = []
    for _ in range(_EVENT_PAGES):
        page = _stripe_request("GET", "/v1/events", {
            "types": sorted(ONLY_EVENTS), "created": {"gte": int(since)},
            "limit": 100,
            "starting_after": found[-1]["id"] if found else None})
        data = [e for e in page.get("data") or [] if isinstance(e, dict)]
        found += data
        if not page.get("has_more") or not data:
            break
    else:
        print(f"[billing] more than {len(found)} missed events: the older "
              "ones weren't looked at", flush=True)
    new = 0
    whole = True
    for event in reversed(found):
        etype = event.get("type")
        try:
            result = process_event(event)
        except BillingProviderError:
            raise
        except Exception as e:
            print(f"[billing] missed event {etype} FAILED: {_code(e)}",
                  flush=True)
            whole = False          # asked for again
            continue
        if result.get("applied"):
            new += 1
            print(f"[billing] a missed {etype} was made up for", flush=True)
    if whole:
        stripe_store.write(events_until=now)
    return new


def _wake(etype: str, obj: dict[str, Any], sub_id: str) -> bool:
    """Tell the parts that something happened at Stripe; False when one of
    them failed (the others still hear of it). An event is only a hint:
    they look at Stripe and their own rows themselves. What an order
    waits for the minute loop does as well, so an event about a
    subscription isn't sent again for a part's failure."""
    from backend import orders, plan_change, refunds

    def tell(part: Any) -> bool:
        part.on_event(etype, obj, sub_id)
        return True
    return all([_guarded(part.__name__.rpartition(".")[2],
                         lambda part=part: tell(part))
                for part in (orders, plan_change, refunds)])


def _guarded(what: str, fn: Any) -> Any:
    """fn(); a failure is one ERROR line: what it was about and the
    exception's class, never its text (None then)."""
    try:
        return fn()
    except Exception as e:
        line = f"[contracts] {what} failed: {type(e).__name__}" + (
            f" (Stripe {e.status})" if isinstance(e, BillingProviderError)
            else "")
        print(line, flush=True)
        logging.getLogger("backend.contracts").error(line)
        return None


# ── checkout / portal / config ───────────────────────────────────────


def _app_url() -> str:
    return (_env("CLEO_APP_URL") or "https://cleocuts.com").rstrip("/")


def webhook_url() -> str:
    """Where Stripe tells us what happened (POST /billing/webhook)."""
    base = _env("CLEO_API_URL") or "https://api.cleocuts.com"
    return f"{base.rstrip('/')}/billing/webhook"


def _customer_id(user_id: str,
                 sub: dict[str, Any] | None = None) -> str | None:
    """The user's Stripe customer (cus_…): of `sub`, else of their
    subscriptions in the configured mode, newest first."""
    if sub is not None:
        subs = [sub]
    else:
        mode = accounts.test_mode()
        subs = [s for s in accounts.subscriptions_for(user_id)
                if bool(s.get("test_mode")) == mode]
    for s in subs:
        cid = str(s.get("customer_id") or "")
        if cid.startswith("cus_"):
            return cid
    return None


def portal_url(user_id: str, sub: dict[str, Any] | None = None
               ) -> str | None:
    """A fresh customer-portal session URL (they expire within minutes)
    for the customer of `sub`, else of the user's subscriptions. None
    without a customer; BillingProviderError when Stripe refuses."""
    customer = _customer_id(user_id, sub)
    if not customer:
        return None
    params: dict[str, Any] = {"customer": customer,
                              "return_url": f"{_app_url()}/app/account"}
    configuration = (_env("STRIPE_PORTAL_CONFIGURATION")
                     or stripe_store.read().get("portal"))
    if configuration:
        params["configuration"] = configuration
    return _stripe_request("POST", "/v1/billing_portal/sessions",
                           params)["url"]


def payment_page(plan: str, price_id: str, amount: int, until: float
                 ) -> dict[str, Any]:
    """What every payment page of `plan` is, whoever orders it (also the one
    that only tries whether Stripe makes any: stripe_setup.py)."""
    from backend import contract_texts
    from backend.operator_data import ORDER_PATH
    params: dict[str, Any] = {
        "mode": "subscription",
        "managed_payments": {"enabled": True},
        "line_items": [{"price": price_id, "quantity": 1}],
        "locale": "de",
        "expires_at": int(until),
        "success_url": f"{_app_url()}/app/account?billing=success",
        "cancel_url": f"{_app_url()}{ORDER_PATH}/{plan}",
    }
    if _env("CLEO_CHECKOUT_TERMS_BOX") not in ("0", "false", "no", "off"):
        # A second net: the order once more, beside a tick box right above
        # Stripe's button (docs.stripe.com/payments/checkout/
        # custom-components; needs the terms' address in the Dashboard).
        params["consent_collection"] = {"terms_of_service": "required"}
        params["custom_text"] = {"terms_of_service_acceptance": {
            "message": contract_texts.stripe_terms_box(plan, amount)}}
    return params


def create_checkout(order: dict[str, Any]) -> dict[str, Any]:
    """Stripe's payment page (Managed Payments) for an order that was just
    placed (backend/orders.py place, which has refused everybody who may
    not order); the Checkout Session, its address in "url". It can be paid
    until the order's pay_until (docs.stripe.com/api/checkout/sessions/
    create: expires_at, 30 minutes to 24 hours after its creation).
    BillingProviderError when Stripe makes none: nobody ever saw the
    address of one whose answer got lost, so nothing can be paid.

    Managed Payments forbids automatic_tax, tax_id_collection,
    payment_method_types / _configuration, customer_update[name|address],
    shipping options, invoice_creation, subscription_data[default_tax_rates],
    custom_text[submit] and adaptive_pricing: Stripe decides those itself
    (docs.stripe.com/payments/managed-payments/update-checkout)."""
    user_id = order["user_id"]
    # The order's id beside our signature: with it the subscription finds
    # its contract, whoever hears of it first (contracts.follow_tx).
    ours = {"user_id": user_id, "sig": checkout_signature(user_id),
            "order": order["id"]}
    params = {**payment_page(order["plan"], order["price_id"],
                             order["amount"], order["pay_until"]),
              "client_reference_id": user_id, "metadata": ours,
              "subscription_data": {"metadata": ours}}
    customer = _customer_id(user_id)
    if customer:
        # A returning customer: the same Stripe customer, so the portal
        # shows all of their subscriptions (customer and customer_email
        # exclude each other).
        params["customer"] = customer
    else:
        params["customer_email"] = order["email"]
    attempt, repeated = 1, False
    while True:
        try:
            return _stripe_request("POST", "/v1/checkout/sessions", params,
                                   key=request_key("order", order["id"],
                                                   attempt))
        except BillingProviderError as e:
            if e.status in (0, 409) and not repeated:
                # No answer, or the first call still runs: the same key
                # gives the session that may have been made.
                repeated = True
                continue
            if "customer" in params and _customer_missing(e):
                # The stored customer is gone (deleted in the Dashboard, or
                # by a customer data-deletion request): as a new customer.
                # Logged without Stripe's message, which quotes the id.
                print("[billing] checkout: stored Stripe customer no longer "
                      "exists — retrying with the e-mail", flush=True)
                del params["customer"]
                params["customer_email"] = order["email"]
            elif ("expires_at" in params and e.status == 400
                    and "(param expires_at)" in e.detail):
                # Our clock is ahead of Stripe's: 24 hours is its default,
                # and the minute loop ends the page at pay_until anyway.
                del params["expires_at"]
            else:
                raise
            attempt, repeated = attempt + 1, False


def _customer_missing(e: BillingProviderError) -> bool:
    """Stripe refused the request because the customer doesn't exist."""
    return (e.status in (400, 404)
            and e.detail.startswith("invalid_request_error/resource_missing")
            and ("(param customer)" in e.detail
                 or "no such customer" in e.detail.lower()))


_CURRENCY_SYMBOLS = {"USD": "$", "EUR": "€", "GBP": "£"}
_price_lock = threading.Lock()
_price_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def format_price(cents: int, currency: str | None) -> str:
    amount = f"{cents / 100:.2f}"
    sym = _CURRENCY_SYMBOLS.get((currency or "").upper())
    return f"{sym}{amount}" if sym else f"{amount} {currency or ''}".strip()


def _cached(key: str, fetch) -> dict[str, Any]:
    """1 h cache for price lookups (5 min for failures)."""
    now = time.time()
    with _price_lock:
        hit = _price_cache.get(key)
    if hit and now - hit[0] < (_SYNC_EVERY_S if hit[1] else 300):
        return hit[1]
    try:
        value = fetch()
    except (BillingProviderError, KeyError, TypeError, ValueError,
            AttributeError) as e:
        print(f"[billing] {key} lookup failed: {e}", flush=True)
        value = {}
    with _price_lock:
        _price_cache[key] = (now, value)
    return value


def _price_info(price_id: str) -> dict[str, Any]:
    """Amount, currency and interval of a Stripe price, formatted."""
    def fetch():
        p = _stripe_request(
            "GET", f"/v1/prices/{urllib.parse.quote(price_id, safe='')}",
            timeout=5)
        cents = int(p["unit_amount"])
        currency = str(p["currency"]).upper()
        recurring = p.get("recurring") or {}
        return {"price": cents, "currency": currency,
                "price_formatted": format_price(cents, currency),
                "interval": recurring.get("interval"),
                "interval_count": recurring.get("interval_count") or 1,
                "tax_behavior": p.get("tax_behavior")}
    return _cached(f"price:{price_id}", fetch)


def price_problem(plan: str) -> str | None:
    """Why `plan` must not be sold with the price it has at Stripe, or None:
    price_missing (no STRIPE_PRICE_<PLAN>), price_unknown (Stripe didn't
    say), price_tax (tax_behavior isn't "inclusive": Stripe would put the
    VAT on top of the price our page names, docs.stripe.com/payments/
    managed-payments/update-checkout), price_currency (not EUR),
    price_interval (not one month). Every order and change of plan asks
    (backend/orders.py sale_problem)."""
    price_id = prices().get(plan)
    if not price_id:
        return "price_missing"
    info = _price_info(price_id)
    if not info:
        return "price_unknown"
    if info["tax_behavior"] != "inclusive":
        return "price_tax"
    if info["currency"] != "EUR":
        return "price_currency"
    if (info["interval"], info["interval_count"]) != ("month", 1):
        return "price_interval"
    return None


def price_cents(plan: str) -> int | None:
    """What a month of `plan` costs, from Stripe: the texts and the charge
    can't differ. None while Stripe didn't say."""
    price_id = prices().get(plan)
    return _price_info(price_id).get("price") if price_id else None


def config() -> dict[str, Any]:
    """GET /billing/config (public): whether billing is on and the plans."""
    on, reason = status()
    configured = prices()
    # The storage rule keeps every plan's projects alike. retention_days
    # (older web apps show it) is what holds for each of them: one never
    # exported goes after the edit days.
    kept = ({} if storage_rule() == "off" else
            {"retention_days": edit_days(), "edit_days": edit_days(),
             "keep_days": keep_days()})
    plans = []
    for plan in PLAN_ORDER:
        pid = configured.get(plan)
        price = _price_info(pid) if on and pid else {}
        plans.append({
            "id": plan,
            "name": PLAN_NAMES[plan],
            "minutes": PLAN_MINUTES[plan],
            "retention_days": retention_days(plan),
            **kept,
            "price_formatted": price.get("price_formatted"),
            "price": price.get("price"),
            "currency": price.get("currency"),
            "interval": price.get("interval"),
            "available": bool(on and pid),
        })
    out: dict[str, Any] = {"enabled": on, "enforce": enforce(),
                           "test_mode": accounts.test_mode(), "plans": plans}
    if reason:
        out["reason"] = reason
    if on:
        out["testers_only"] = testers_only()
        # What the pages that sell need (backend/orders.py).
        from backend import orders
        out.update(_guarded("config", orders.config_fields) or {})
    return out
