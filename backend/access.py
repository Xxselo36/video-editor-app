"""Who may start paid work: the access gate, the owner, the closed beta's
grants, and how a refusal is answered (phase 2, backend plan §5.2-5.5,
5.8; decisions D1 as changed by the owner, D3, D4, D8, D9).

The gate (CLEO_ACCESS_GATE, read per call):
  off     today: billing alone decides what is metered and refused
  shadow  signed-in uploads are metered (the usage ledger), nobody is
          refused; what "on" would refuse is recorded as access_shadow
          job events (action, code, who: a keyed hash — never an id or
          an address)
  on      paid work needs a sign-in and the owner, a plan or an active
          beta grant; the minutes are enforced (402 quota_exceeded)
Unset, empty, "off", "0", "false", "no" read as off. Any other value
than off / shadow / on reads as on — fail closed — and GET /status
says access_config (config_problem).

Paid work (D9) is an upload (multipart init, presign, POST /jobs), an
export (POST /jobs/{id}/render, its instant export too) and a span
re-transcription: each needs access when it starts (check). Viewing,
editing, previews and downloads don't. Without a sign-in the gate
answers 401 auth_required — also while accounts are off (CLERK_ISSUER
unset): removing sign-in never reopens free processing (D4, fail
closed). Signed in without access: 403 no_access, or the paywall's 402
subscription_required with billing on (D3).

The accounts whose uploads are metered also have a number of exports per
video (exports_limited; the rule: backend/exports.py) — but not the
owner. It refuses in the same modes as the minutes do, and in shadow is
recorded like them.

What grants access (accounts.entitlement): the owner — a verified
primary address on CLEO_OWNER_EMAILS: unlimited, exempt from the
per-account limits (D8) — a plan (paid, comp, test) or an active beta
grant. A grant runs CLEO_BETA_MONTHS months with CLEO_BETA_MINUTES
minutes a grant month from its activation: the first sign-in with the
approved, verified address (GET /me or a request that starts paid work;
accounts.beta_touch sets activated_at once, atomically). Until then it
is pending and counts nothing; removing the address stops it at once.
Addresses are matched as identity.normalize_email keys against the
verified primary address the Clerk Backend API holds
(backend/identity.py), never a session-token claim.

The interface backend/main.py, backend/worker.py, backend/guard.py and
backend/admin_api.py code against:

  gate()                       "off" | "shadow" | "on"
  metered(user)                does this caller's upload count minutes?
  enforced(user)               ... and is that count binding?
  exports_limited(user)        do the export rules hold for its videos?
  entitled(user)               holds something that grants paid work
  upload_soft_check(user, duration)
                               multipart init / presign, the first check
  check(user, action)          may paid work `action` start now (D9)?
  record_shadow(user, action, status, code)
                               in shadow: another refusal of "on"
  is_owner(user), is_owner_id(user_id), owner_ids()
  limits_exempt(user)          the per-account limits don't apply (D8)
  job_plan(ent)                the plan a job gets from its charge
  no_access_error(user), no_access_code(user_id)
                               "signed in, no access" (D3)
  identity_unknown(user_id)    wanted, but never read yet (Clerk fails)
  allowance_minutes(user_id)   the cost guard's monthly minutes M (D6)
  paid_minutes(user_id)        and how many of them are paid for
  budget_scope(user_id)        whose spend those budgets count (the
                               accounts of one beta grant share them)
  key_accounts(email_norm)     the accounts verified with one address
  sign_in(user)                GET /me: the identity, seen times, the
                               beta grant's activation
  me_fields(user, ent)         what GET /me adds (§5.8)
  describe(user_id)            an account's access for the admin rows
  config_problem()             GET /status access_config
  log_status()                 the startup line (numbers only)

Actions (check's `action`, the access_shadow events): "upload", "render"
(the instant export included), "span"; "reopen" only in the events (the
export limit: record_shadow). The speculative render, a
background path, asks gate() and describe() from the cached identity
(main._spec_allowed), never check().

Blocking: everything that takes a `user` may resolve the identity (the
database; Clerk after CLEO_IDENTITY_TTL_S) — the threadpool. The
`user_id` functions read cached data only. Nothing here logs an address.

Imported by backend/main.py, backend/worker.py (inside the length gate,
in the API process: never on Modal) and the other phase 2 modules
(guard, admin_api). It imports billing, accounts, identity and auth,
never the other way round (billing.log_status imports it inside the
function): auth → access would be a cycle (access → billing → auth).
"""
from __future__ import annotations

import hashlib
import hmac
import math
import os
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException

from backend import accounts, billing, contracts, errors, identity
from backend.accounts import BetaGrant, Entitlement  # noqa: F401 (re-exported)
from backend.auth import (SERVICE_USER, User, anon_claim_until,
                          anon_claims_open, auth_enabled, test_auth_enabled)
from backend.jobs import DEFAULT_PLAN, store

# The plan the owner's jobs get (the best queue priority, 90-day
# retention while the storage rule is off; D8).
_OWNER_PLAN = "studio"

GATE_MODES = ("off", "shadow", "on")
_GATE_OFF = frozenset({"", "off", "0", "false", "no"})
_GATE_ON = frozenset({"on", "1", "true", "yes"})

# access_shadow events: at most this many a minute per process (a
# refusal loop can't flood job_events).
_SHADOW_EVENTS_PER_MIN = 120
# owner_ids(): how long the list of the owner's accounts is reused.
_OWNER_IDS_TTL_S = 300.0
# The oldest answer about an address that keeps somebody out (_signed_in).
_LOOK_AGAIN_S = 30.0


def _gate_raw() -> str:
    return os.environ.get("CLEO_ACCESS_GATE", "").strip().lower()


def gate() -> str:
    """The access gate (CLEO_ACCESS_GATE): "off" (billing alone decides
    what is metered: today), "shadow" (signed-in uploads are metered,
    would-be refusals recorded, nobody refused) or "on" (paid work needs
    a sign-in and the owner, a plan or an active beta grant). Unset is
    off; a value that is none of the three reads as on (fail closed;
    config_problem says gate_invalid)."""
    raw = _gate_raw()
    if raw in _GATE_OFF:
        return "off"
    if raw == "shadow":
        return "shadow"
    return "on"


def metered(user: User | None) -> bool:
    """Does this caller's upload count against minutes (the usage
    ledger)? Signed-in callers only, never the service user, and only
    with the gate not off or billing on (§5.4)."""
    return (user is not None and not user.is_service
            and (gate() != "off" or billing.enabled()))


def enforced(user: User | None) -> bool:
    """...and is the count binding: refused without access, 402 once the
    minutes are used up? With the gate on, or billing enforced
    (CLEO_BILLING_ENFORCE)."""
    return metered(user) and (gate() == "on" or billing.enforce())


def exports_limited(user: User | None) -> bool:
    """Do the rules for an account's exports (backend/exports.py: so many
    per video, none of them endless) hold for this caller's? For everyone
    whose uploads are metered, but not for the owner. Whether they refuse
    or are only recorded: enforced(). Blocking like is_owner: the caller
    is looked up before the rules are applied to it."""
    return metered(user) and not is_owner(user)


def identity_wanted() -> bool:
    """Is a signed-in user's identity looked up (GET /me, sign_in):
    accounts on, and the gate not off or an owner listed. Otherwise GET
    /me shows the stored address as before (billing.user_email) and
    nothing calls Clerk for access."""
    return auth_enabled() and (gate() != "off"
                               or bool(identity.owner_emails()))


def identity_unknown(user_id: str) -> bool:
    """Wanted, but this account's address was never read: every Clerk
    lookup of it failed so far (a wrong CLERK_SECRET_KEY, Clerk down). It
    may be the owner or an approved address, so nothing may read as "not
    in the beta" yet. Cached data only. Test auth (never in production)
    asks nobody: an account without an address is known to have none."""
    return (identity_wanted() and not test_auth_enabled()
            and identity.cached(user_id).checked_at is None)


def _signed_in(user: User, now: float | None = None) -> identity.Identity:
    """The identity of `user`, resolved (cached, or looked up once
    CLEO_IDENTITY_TTL_S has passed), and — a verified address on the
    beta list — the sighting of its row (accounts.beta_touch: first /
    last seen, the account) with the grant's activation on its first
    sign-in. Whom nothing lets in is looked up again after _LOOK_AGAIN_S:
    they may have made the approved address their main one since."""
    ident = identity.resolve(user, now=now)
    _sighted(user, ident, now)
    if gate() == "on" and accounts.entitlement(user.id, None, now) is None:
        known, ident = ident, identity.resolve(user, now=now,
                                               max_age=_LOOK_AGAIN_S)
        if ident.email_norm != known.email_norm:
            _sighted(user, ident, now)
    return ident


def _sighted(user: User, ident: identity.Identity, now: float | None
             ) -> None:
    if ident.verified and ident.email_norm:
        accounts.beta_touch(ident.email_norm, user.id, now=now,
                            activate=True)


def _entitlement_of(user: User,
                    now: float | None = None) -> Entitlement | None:
    """What grants `user` paid work right now, from its identity resolved
    on this request (the background paths read accounts.entitlement from
    the cache instead)."""
    _signed_in(user, now)
    return accounts.entitlement(user.id, None, now)


def entitled(user: User | None) -> bool:
    """Does `user` hold what grants paid work: the owner, a plan (paid,
    comp, test) or an active beta grant (its activation on this sign-in
    included)? The service user always; nobody without a sign-in.
    Blocking (identity, the accounts database)."""
    if user is None:
        return False
    if user.is_service:
        return True
    return _entitlement_of(user) is not None


def no_access_code(user_id: str | None = None) -> str:
    """The code of "signed in, but nothing grants access" (D3):
    no_access while billing is off for this account; with billing on the
    paywall's subscription_required (the web app opens its plans on a
    402)."""
    on = (billing.enabled() if user_id is None
          else billing.enabled_for(user_id))
    return "subscription_required" if on else "no_access"


class IdentityUnknown(HTTPException):
    """503 server_busy, try again once the lookup may run again: it isn't
    known who the caller is (identity_unknown). To the caller the same as
    a full queue, which it is not: the class is for the diagnosis
    (backend/main.py _record_refusal)."""

    def __init__(self) -> None:
        super().__init__(503, "server_busy", headers={
            "Retry-After": str(math.ceil(identity.LOOKUP_BACKOFF_S))})


def no_access_error(user: User | None = None) -> HTTPException:
    """no_access_code() as the HTTP refusal: 403 no_access, or 402
    subscription_required with billing on (the body it always had). While
    it isn't known who `user` is: IdentityUnknown."""
    if no_access_code(user and user.id) == "subscription_required":
        return _quota_error("subscription_required")
    if user is not None and identity_unknown(user.id):
        return IdentityUnknown()
    return HTTPException(403, "no_access")


def _quota_error(code: str, **extra: Any) -> HTTPException:
    return HTTPException(402, {"code": code, **extra})


def _auth_required() -> HTTPException:
    return HTTPException(401, "auth_required")


def _access_refusal(user: User | None) -> HTTPException | None:
    """What the gate (on) answers `user` starting paid work, or None."""
    if user is None:
        return _auth_required()
    if user.is_service:
        return None
    if _entitlement_of(user) is None:
        return no_access_error(user)
    return None


def check(user: User | None, action: str) -> None:
    """May paid work `action` (see the module doc) start now for `user`
    (D9)? With the gate on: 401 auth_required without a sign-in (also
    while accounts are off: fail closed, D4), no_access_error() when
    nothing grants access; in shadow the refusal is only recorded (an
    access_shadow event: action, code, who); off: nothing. The service
    user is never refused. Blocking (identity, accounts database)."""
    mode = gate()
    if mode == "off":
        return
    refusal = _access_refusal(user)
    if refusal is None:
        return
    if mode == "shadow":
        _record_shadow(user, action, refusal.status_code, _code_of(refusal))
        return
    raise refusal


def check_video(user: User | None, action: str, job_id: str) -> None:
    """check() for work on a video that is there already: an export
    ("render") or a span ("span"). Its exports were paid with its upload,
    so with orders and contracts they outlive the plan (terms, section 8);
    an upload doesn't (POST /jobs and the upload routes ask check)."""
    if (user is not None and gate() != "off"
            and _paid_with_upload(user.id, job_id)):
        return
    check(user, action)


def _paid_with_upload(user_id: str, job_id: str) -> bool:
    """Was this video uploaded on a paid plan's minutes? Its exports are
    paid for then, also after the contract has ended, but not when the
    order that was in force was withdrawn or paid back."""
    if not billing.enabled():
        return False
    row = accounts.get_usage(job_id)
    if (row is None or row["user_id"] != user_id or row["refunded"]
            or float(row["seconds_billed"] or 0) <= row["beta_seconds"]):
        return False
    at = float(row["created_at"])
    # The orders that had started by then, the last one first: a change of
    # plan takes the place of what was before it.
    before = [o for o in contracts.orders_of(user_id)
              if o["active_at"] is not None and o["active_at"] <= at]
    if not before:
        return False
    order = max(before, key=lambda o: o["active_at"])
    contract = contracts.contract_get(order["subscription_id"])
    return (order["end_reason"] not in contracts.UNDONE
            and contract is not None
            and contract["end_reason"] not in contracts.UNDONE
            and (contract["ended_at"] is None or at < contract["ended_at"]))


def record_shadow(user: User | None, action: str, status: int,
                  code: str) -> None:
    """A refusal of paid work beyond check() (the export rules,
    backend/main.py _ExportRules), while the gate is in shadow: recorded
    as check() records its own — not on top of it, "on" would have
    refused a caller without access before. Nothing in the other modes.
    Blocking like check()."""
    if gate() == "shadow" and entitled(user):
        _record_shadow(user, action, status, code)


def _minutes_refusal(user: User, duration: float) -> HTTPException | None:
    """No access (no_access_error()), or fewer minutes left than an upload
    of `duration` seconds (0: not known) will be charged
    (accounts.charged_seconds; 402 quota_exceeded: remaining_seconds,
    needed_seconds, resets_at when new minutes come), or None."""
    ent = _entitlement_of(user)
    if ent is None:
        return no_access_error(user)
    if ent.unlimited:
        return None
    now = time.time()
    remaining = accounts.minutes_summary(user.id, ent, now)[
        "remaining_seconds"]
    needed = accounts.charged_seconds(duration)
    if remaining <= 0 or needed > remaining:
        return _quota_error("quota_exceeded",
                            remaining_seconds=round(remaining),
                            needed_seconds=needed or None,
                            **errors.resets_at_param(
                                accounts.renews_at(ent, now)))
    return None


def upload_soft_check(user: User | None, duration: float) -> None:
    """The first check of a multipart init / presign, before any bytes
    are sent: paid work may start (check), and when the caller's minutes
    are enforced, something grants it (else no_access_error()) and
    enough minutes are left for `duration` (else 402 quota_exceeded with
    remaining_seconds, needed_seconds, resets_at). In shadow the minutes
    are looked at too and a would-be refusal recorded. The binding check
    is the charge at POST /jobs. Blocking (identity, accounts
    database)."""
    check(user, "upload")
    binding = enforced(user)
    shadowing = gate() == "shadow" and metered(user)
    if not binding and not shadowing:
        return
    refusal = _minutes_refusal(user, duration)
    if refusal is None:
        return
    if binding:
        raise refusal
    # (No access: check() recorded that one.)
    if _code_of(refusal) == "quota_exceeded":
        _record_shadow(user, "upload", refusal.status_code, _code_of(refusal))


# ── access_shadow events ─────────────────────────────────────────────

_shadow_lock = threading.Lock()
_shadow_times: deque[float] = deque()


def _code_of(exc: HTTPException) -> str:
    return errors.http_code(exc.status_code, exc.detail)[0]


def _shadow_allowed(mono: float) -> bool:
    with _shadow_lock:
        while _shadow_times and _shadow_times[0] <= mono - 60.0:
            _shadow_times.popleft()
        if len(_shadow_times) >= _SHADOW_EVENTS_PER_MIN:
            return False
        _shadow_times.append(mono)
        return True


def _who(user: User | None) -> str:
    """The caller's tag in job events: the keyed hash upload_refused
    rows carry (backend/main.py _who, the same key and message), so the
    admin overview can count accounts without ids."""
    if user is None:
        return "anon"
    if user.is_service:
        return "service"
    try:
        if auth_enabled():
            secret = accounts.media_secret()
        else:
            secret = (os.environ.get("CLEO_MEDIA_SECRET", "").strip()
                      or os.environ.get("R2_SECRET_ACCESS_KEY", "").strip()
                      or "cleo-upload-tickets")
    except Exception:
        secret = "cleo-upload-refusals"
    return hmac.new(secret.encode(), f"refusal:{user.id}".encode(),
                    hashlib.sha256).hexdigest()[:12]


def _record_shadow(user: User | None, action: str, status: int,
                   code: str) -> None:
    """One access_shadow event: what the gate would have refused. Never
    raises (statistics must not fail an upload)."""
    try:
        if not _shadow_allowed(time.monotonic()):
            return
        store.record_event("access_shadow", None, {
            "action": action, "code": code, "status": int(status),
            "who": _who(user), "test": False})
    except Exception as e:
        print(f"[access] access_shadow not recorded: {type(e).__name__}",
              flush=True)


# ── the owner ────────────────────────────────────────────────────────


def is_owner(user: User | None) -> bool:
    """The owner: a signed-in user (not the service user) whose verified
    primary e-mail is listed in CLEO_OWNER_EMAILS. Without an owner
    listed nothing is looked up. Blocking (the identity may be looked
    up)."""
    if user is None or user.is_service or not auth_enabled():
        return False
    owners = identity.owner_emails()
    if not owners:
        return False
    ident = identity.resolve(user)
    return ident.verified and ident.email_norm in owners


def is_owner_id(user_id: str | None) -> bool:
    """is_owner from the cached identity only (no network): background
    paths, the admin rows."""
    if not user_id or user_id == SERVICE_USER.id:
        return False
    if not identity.owner_emails():
        return False
    return identity.is_owner_identity(identity.cached(user_id))


_owner_ids_lock = threading.Lock()
_owner_ids: dict[str, Any] = {"at": float("-inf"), "key": None,
                              "ids": frozenset()}


def owner_ids() -> set[str]:
    """The ids of the accounts that are the owner — a verified cached
    address on the owner list (several if the owner has several
    accounts). Reused for 5 minutes while the list is the same (the
    breaker leaves their spend out of its sum)."""
    owners = identity.owner_emails()
    if not owners:
        return set()
    mono = time.monotonic()
    with _owner_ids_lock:
        if (_owner_ids["key"] == owners
                and mono - _owner_ids["at"] < _OWNER_IDS_TTL_S):
            return set(_owner_ids["ids"])
    ids = frozenset(u["id"] for u in accounts.verified_users()
                    if identity.normalize_email(u.get("email")) in owners)
    with _owner_ids_lock:
        _owner_ids.update(at=mono, key=owners, ids=ids)
    return set(ids)


def limits_exempt(user: User | None) -> bool:
    """Exempt from the per-account limits — jobs in progress, upload
    starts per hour, exports at once (D8): the owner. The service user's
    own exemptions stay where they are (backend/main.py checks it
    itself); the per-video exports a day are the owner's only (main
    asks is_owner there). Blocking like is_owner."""
    return is_owner(user)


def job_plan(ent: Any) -> str:
    """The plan a job gets from the entitlement its charge ran under
    (fixed per job: queue priority and, while the storage rule is off,
    retention): its plan; the owner's jobs studio (D8); a beta grant
    alone the default plan (starter: the beta's 14 days then)."""
    plan = getattr(ent, "plan", None)
    if plan:
        return plan
    if getattr(ent, "source", None) == "owner":
        return _OWNER_PLAN
    return DEFAULT_PLAN


def allowance_minutes(user_id: str) -> float | None:
    """M of the cost guard (D6): the minutes a month this account may
    use: its plan's plus its beta grant's while that runs. None =
    unlimited: the owner, the service user's id. With the gate on, 0
    when nothing grants access; while it is not on, an account without
    anything is budgeted like a beta user: a grant month's minutes
    (accounts.beta_minutes: CLEO_BETA_MINUTES, default 300). Cached data
    only, never the network (background paths ask)."""
    if user_id == SERVICE_USER.id or is_owner_id(user_id):
        return None
    ent = accounts.entitlement(user_id)
    if ent is not None:
        if ent.unlimited:
            return None
        minutes = accounts.PLAN_MINUTES.get(ent.plan, 0.0) if ent.plan else 0.0
        if ent.beta is not None:
            minutes += ent.beta.minutes
        return float(minutes)
    ended = _ended_minutes(user_id)
    return ended if gate() == "on" else max(ended, accounts.beta_minutes())


# How long the videos of an ended contract can still be exported at most:
# 30 days from the upload, and 30 more after the end (texts-rules.md 7,
# no. 3).
_FINISH_DAYS = 60


def _ended_minutes(user_id: str) -> float:
    """The minutes of the plan an ended contract had last, while its videos
    may still be finished (check_video): their exports were paid with the
    upload, and without an allowance the guard would hold them to nothing
    at all or refuse them. 0 when the paid month was undone (withdrawn,
    refunded), and always while billing is off."""
    if not billing.enabled():
        return 0.0
    last = accounts.last_contract(user_id)
    if (last is None or last["ended_at"] is None
            or last["end_reason"] in contracts.UNDONE
            or time.time() - last["ended_at"] > _FINISH_DAYS * 86400):
        return 0.0
    return accounts.PLAN_MINUTES.get(last["plan"] or "", 0.0)


def paid_minutes(user_id: str) -> float:
    """The part of allowance_minutes that is paid for (a subscription's; no
    comp plan, no beta grant): the cost guard holds it to factors of its
    own (backend/guard.py day_factor_paid)."""
    if user_id == SERVICE_USER.id or is_owner_id(user_id):
        return 0.0
    ent = accounts.entitlement(user_id)
    if ent is None:
        return _ended_minutes(user_id)
    if ent.unlimited or ent.source != "subscription" or not ent.plan:
        return 0.0
    return float(accounts.PLAN_MINUTES.get(ent.plan, 0.0))


@dataclass(frozen=True)
class BudgetScope:
    """What an account's fair-use budgets (backend/guard.py, D6) count.

    accounts: whose provider spend — the account first, then every
              other account on its beta grant (budget_scope). The
              accounts of one approved address (its Gmail "+…" and dot
              variants, all verified through one mailbox; one the address
              moved on from; one that was deleted, by its stand-in) share
              the grant's minutes, so they share the budget those minutes
              stand for: one person, one budget, however many accounts.
    grant:    the running beta grant, if any: its months bound the
              budgets' windows (day_from, month_from).
    paid:     the starts of the paid months of the account's running plan,
              oldest first: the one before the month that runs, that one,
              and the next (when none was paid or none comes: left out).
              Empty before the first renewal: a plan bought, withdrawn and
              bought again on one day is no new budget."""
    accounts: tuple[str, ...]
    grant: BetaGrant | None = None
    paid: tuple[float, ...] = ()

    def _starts(self, t: float) -> tuple[float, float | None]:
        """(start of the grant month `t` is in, start of the one before
        it — None in the first)."""
        g = self.grant
        start = g.month(t)[0]
        return start, (g.month(start - 1)[0] if start > g.activated_at
                       else None)

    def day_from(self, t: float) -> float | None:
        """The 24 h budget's window never reaches back before this at
        time `t`: the start of the grant month `t` is in, once the grant
        has renewed (new minutes, a new day: an honest account that used
        a whole month on its last day uses the next one's at once). None
        in the grant's first month and without a grant. A plan's paid months
        do the same: whoever paid for the next month may use it right
        after the last one. With both the later start counts (the
        ceilings hold what that adds)."""
        plan = max((p for p in self.paid[1:] if p <= t), default=None)
        if self.grant is None:
            return plan
        start, _ = self._starts(t)
        beta = start if start > self.grant.activated_at else None
        return max((s for s in (beta, plan) if s is not None), default=None)

    def month_from(self, t: float) -> float | None:
        """The 30-day budget's window never reaches back before this:
        the start of the grant month before `t`'s, from the second month
        on (there: the activation) — at most two grant months count (a
        28-day month would let 30 days hold three; spend from before the
        activation counts in the first month only). None in the first
        month and without a grant. A plan's paid months do the same."""
        began = [p for p in self.paid if p <= t]
        plan = began[-2] if len(began) > 1 else None
        if self.grant is None:
            return plan
        beta = self._starts(t)[1]
        return max((s for s in (beta, plan) if s is not None), default=None)

    def renewals(self, now: float, until: float) -> list[float]:
        """The grant's and the plan's month starts after `now`, up to
        `until` (the windows' starts move there: guard's resets_at)."""
        out = [p for p in self.paid if now < p <= until]
        if self.grant is None:
            return out
        t = now
        while True:
            end = self.grant.month(t)[1]
            if end <= t or end > until or end >= self.grant.until:
                return out
            out.append(end)
            t = end


def budget_scope(user_id: str, now: float | None = None) -> BudgetScope:
    """The scope of `user_id`'s budgets (BudgetScope): with a running
    beta grant, the account and the others on that grant — those that
    drew minutes on it (accounts.grant_accounts), those whose cached,
    verified address has its key now (key_accounts: also before their
    first upload, e.g. with projects taken over from the open beta) and
    what deleted ones left with it (accounts.stand_in; asked for that one,
    the scope is the same) — and the grant, whose months bound the
    windows; else the account alone. Cached data only, never the
    network."""
    grant = accounts.stood_in_for(user_id, now)
    ent = accounts.entitlement(user_id, None, now) if grant is None else None
    if ent is not None and not ent.unlimited:
        grant = ent.beta
    shared: set[str] = set()
    if grant is not None:
        shared.update(accounts.grant_accounts(grant.id))
        shared.update(key_accounts(grant.email_norm))
        shared.add(accounts.stand_in(grant.id))
    shared.discard(user_id)
    paid = (_paid_months(user_id) if ent is not None and ent.plan
            and ent.source == "subscription" and not ent.unlimited else ())
    return BudgetScope((user_id, *sorted(shared)), grant, paid)


def _paid_months(user_id: str) -> tuple[float, ...]:
    """BudgetScope.paid of an account whose plan is in force."""
    last = accounts.last_contract(user_id)
    if last is None or not last["period_start"] or not last["period_end"]:
        return ()
    start, end = last["period_start"], last["period_end"]
    if start <= last["created_at"] + 86400:
        return ()               # the first month
    # The month before began where the contract's months do: one from the
    # 31st began on 31 January, not on the 28th. After a change of plan
    # they begin on another day.
    created, n = last["created_at"], 1
    while accounts.add_months(created, n) < start - 86400:
        n += 1
    before = (accounts.add_months(created, n - 1)
              if abs(accounts.add_months(created, n) - start) <= 86400
              else max(created, accounts.add_months(start, -1)))
    return (before, start, *(() if last["ends_at"] else (end,)))


# key_accounts(): the verified addresses' keys → their accounts, as this
# process last read them; rebuilt after KEY_ACCOUNTS_TTL_S, or at once
# when this process changed a cached identity (accounts.identity_stamp).
KEY_ACCOUNTS_TTL_S = 60.0
_keys_lock = threading.Lock()
_keys: dict[str, Any] = {"at": float("-inf"), "stamp": None, "map": {}}


def key_accounts(email_norm: str | None) -> tuple[str, ...]:
    """The accounts whose cached primary address is verified and has the
    matching key `email_norm` (identity.normalize_email): one mailbox's
    accounts — an address's Gmail variants, an account made again. One
    read of the verified users at most every KEY_ACCOUNTS_TTL_S per
    process (another process's new sign-in shows within that); sorted
    ids. Never logs."""
    if not email_norm:
        return ()
    stamp, mono = accounts.identity_stamp(), time.monotonic()
    with _keys_lock:
        if (_keys["stamp"] == stamp
                and mono - _keys["at"] < KEY_ACCOUNTS_TTL_S):
            return tuple(_keys["map"].get(email_norm, ()))
    by_key: dict[str, list[str]] = {}
    for u in accounts.verified_users():
        key = identity.normalize_email(u.get("email"))
        if key and u.get("id"):
            by_key.setdefault(key, []).append(u["id"])
    built = {k: tuple(sorted(v)) for k, v in by_key.items()}
    with _keys_lock:
        _keys.update(at=mono, stamp=stamp, map=built)
    return built.get(email_norm, ())


def _sources(ent: Entitlement | None) -> list[str]:
    """What grants access: ["owner"], or "plan" and / or "beta"."""
    if ent is None:
        return []
    if ent.unlimited or ent.source == "owner":
        return ["owner"]
    out = []
    if ent.plan:
        out.append("plan")
    if ent.beta is not None:
        out.append("beta")
    return out


def describe(user_id: str) -> dict[str, Any]:
    """An account's access for the admin rows (§5.9 users[].access):
    `sources` (what grants it: "owner", "plan", "beta") and `beta_until`
    (ISO, while a grant runs). Cached data only."""
    ent = accounts.entitlement(user_id)
    return {"sources": _sources(ent),
            "beta_until": (accounts.iso(ent.beta.until)
                           if ent is not None and ent.beta is not None
                           else None)}


# ── GET /me ──────────────────────────────────────────────────────────


def sign_in(user: User, now: float | None = None) -> identity.Identity | None:
    """GET /me for a signed-in user (not the service user): when it was
    last seen (users.last_seen_at, at most hourly) and — while
    identity_wanted() — its identity, resolved (looked up once
    CLEO_IDENTITY_TTL_S has passed), with the beta row's sighting and the
    grant's activation on the first sign-in with the approved address.
    Returns that identity; None when it isn't wanted (GET /me then shows
    the stored address as before). Blocking."""
    if user is None or user.is_service:
        return None
    try:
        accounts.touch_last_seen(user.id, now)
    except Exception as e:  # bookkeeping never fails GET /me
        print(f"[access] last seen not written: {type(e).__name__}",
              flush=True)
    if not identity_wanted():
        return None
    return _signed_in(user, now)


_UNSET: Any = object()


def _beta_view(user_id: str, now: float) -> dict[str, Any] | None:
    """GET /me's access.beta: the grant of the verified address once it
    was activated — active, or over (active false); None when the
    address isn't on the list, was removed (not announced) or hasn't
    signed in yet."""
    ident = identity.cached(user_id)
    if not ident.verified or not ident.email_norm:
        return None
    row = accounts.beta_get(ident.email_norm)
    if row is None:
        return None
    status = accounts.beta_status(row, now)
    if status not in ("active", "expired"):
        return None
    return {"active": status == "active",
            "activated_at": accounts.iso(row.get("activated_at")),
            "until": accounts.iso(accounts.beta_until(row)),
            "minutes_per_month": accounts.beta_minutes()}


def me_fields(user: User, ent: Any = _UNSET) -> dict[str, Any]:
    """What GET /me adds for a signed-in user (§5.8): `access` {gate,
    can_process, sources, owner, beta}, `admin` (the owner) and
    `minutes` — whenever the caller's uploads are metered (the gate not
    off, or billing on) and something grants access; with billing off
    too. `ent`: the entitlement GET /me computed (after sign_in), else
    it is read from the cache. can_process is false only while the gate
    is on and nothing grants access. `access.identity_unknown` (true, else
    left out): the address couldn't be read yet, so neither a no nor "not
    the owner" is final; ask again after LOOKUP_BACKOFF_S."""
    now = time.time()
    if ent is _UNSET:
        ent = accounts.entitlement(user.id, None, now)
    owner = is_owner(user)
    mode = gate()
    return {
        "access": {
            "gate": mode,
            "can_process": mode != "on" or ent is not None,
            "sources": _sources(ent),
            "owner": owner,
            "beta": _beta_view(user.id, now),
            **({"identity_unknown": True} if identity_unknown(user.id)
               else {}),
        },
        "admin": owner,
        "minutes": (accounts.minutes_summary(user.id, ent, now)
                    if ent is not None and metered(user) else None),
    }


# ── configuration ────────────────────────────────────────────────────

# config_problem()'s codes, and what each means (the startup warning).
CONFIG_PROBLEMS = {
    "gate_invalid": "CLEO_ACCESS_GATE is none of off / shadow / on (read "
                    "as on)",
    "owner_invalid": "an entry of CLEO_OWNER_EMAILS is not an e-mail "
                     "address",
    "claim_until_invalid": "CLEO_ANON_CLAIM_UNTIL can't be read (claiming "
                           "anonymous projects is closed)",
    "auth_off": "the gate is on but sign-in is off (CLERK_ISSUER unset): "
                "nobody can process",
    "identity_unavailable": "no way to read verified addresses "
                            "(CLERK_SECRET_KEY unset): no owner and no "
                            "beta address can match",
    "identity_refused": "Clerk refuses the server's requests (a wrong or "
                        "revoked CLERK_SECRET_KEY): no account that isn't "
                        "known yet can match",
}


def config_problem() -> str | None:
    """Why the access settings can't work as they are set (GET /status
    access_config; the admin overview's warning), or None: a gate value
    that is none of the modes, an owner entry that isn't an address, an
    unreadable claim window, the gate on without sign-in, or — the gate
    not off or an owner listed, sign-in on — no way to read verified
    addresses: no key, or Clerk refuses it. A code (CONFIG_PROBLEMS),
    never an address. None with every switch off."""
    raw = _gate_raw()
    if raw not in _GATE_OFF and raw not in _GATE_ON and raw != "shadow":
        return "gate_invalid"
    if identity.owner_entries_invalid():
        return "owner_invalid"
    if not anon_claim_until()[1]:
        return "claim_until_invalid"
    mode = gate()
    if mode == "off" and not identity.owner_emails():
        return None
    if not auth_enabled():
        return "auth_off" if mode == "on" else None
    if not identity.configured():
        return "identity_unavailable"
    if identity.refused():
        return "identity_refused"
    return None


def log_status() -> None:
    """At startup (billing.log_status calls it): the access settings in
    numbers — the gate, how many owner addresses, where identities come
    from, the beta list by state (accounts on only: with accounts off
    the accounts database stays closed), the claim window — and a
    warning for a config_problem(). Never an address. Silent while
    nothing of it is switched on (production today)."""
    mode = gate()
    owners = len(identity.owner_emails())
    until, readable = anon_claim_until()
    if (mode == "off" and not owners and not auth_enabled()
            and until is None and readable
            and not identity.owner_entries_invalid()):
        return
    parts = [f"gate={mode}", f"owner addresses: {owners}",
             f"identity: {identity.summary()['source']}"]
    if auth_enabled():
        try:
            now = time.time()
            counts: dict[str, int] = {}
            for row in accounts.beta_list():
                state = accounts.beta_status(row, now)
                counts[state] = counts.get(state, 0) + 1
            parts.append(
                f"beta: {counts.get('active', 0)} active, "
                f"{counts.get('pending', 0)} not signed in yet, "
                f"{counts.get('expired', 0)} expired, "
                f"{counts.get('removed', 0)} removed")
        except Exception as e:
            parts.append(f"beta: unknown ({type(e).__name__})")
    if not readable:
        parts.append("claim window: closed (unreadable)")
    elif until is None:
        parts.append("claim window: open")
    else:
        parts.append(("claim window: open until " if anon_claims_open()
                      else "claim window: closed since ")
                     + str(accounts.iso(until)))
    print("[access] " + ", ".join(parts), flush=True)
    problem = config_problem()
    if problem:
        print(f"[access] WARNING: access_config {problem}: "
              f"{CONFIG_PROBLEMS[problem]}", flush=True)


def _reset_for_tests() -> None:
    with _shadow_lock:
        _shadow_times.clear()
    with _owner_ids_lock:
        _owner_ids.update(at=float("-inf"), key=None, ids=frozenset())
    with _keys_lock:
        _keys.update(at=float("-inf"), stamp=None, map={})
