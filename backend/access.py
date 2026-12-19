"""Who may start paid work: the access gate, the owner, the closed beta's
grants, and how a refusal is answered (phase 2, backend plan §5.2-5.5,
decisions D3, D4, D8, D9).

backend/main.py and backend/worker.py ask this module at every place
paid work starts or a per-account limit holds. This version is the seam
(WP0b) and keeps today's behaviour exactly: the gate is off (gate() is
always "off"; CLEO_ACCESS_GATE is not read yet), there is no owner, and
the check before any bytes move is the minutes paywall of before (moved
here from main._paywall_soft_check: billing enforced, no plan or too
few minutes → 402). The identity lookups, the owner, the beta grants and
the gate's modes (WP1) fill in the bodies behind the same interface:

  gate()                       "off" | "shadow" | "on"
  metered(user)                does this caller's upload count minutes?
  enforced(user)               ... and is that count binding?
  entitled(user)               holds something that grants paid work
  upload_soft_check(user, duration)
                               multipart init / presign, the first check
  check(user, action)          may paid work `action` start now (D9)?
  is_owner(user), is_owner_id(user_id), owner_ids()
  limits_exempt(user)          the per-account limits don't apply (D8)
  job_plan(ent)                the plan a job gets from its charge
  no_access_error(), no_access_code()
                               "signed in, no access" (D3)
  allowance_minutes(user_id)   the cost guard's monthly minutes M (D6)
  me_fields(user)              what GET /me adds (§5.8)
  describe(user_id)            an account's access for the admin rows
  config_problem()             GET /status access_config

Actions (check's `action`, the access_shadow events): "upload" (multipart
init, presign, POST /jobs), "render" (POST /jobs/{id}/render, its
instant export included), "span" (POST /jobs/{id}/transcribe-span). The
speculative render, a background path, asks gate() and describe() from
the cached identity (main._spec_allowed), never check().

Imported by backend/main.py, backend/worker.py (inside the length gate,
in the API process: never on Modal) and the other phase 2 modules
(guard, admin_api). It imports billing, accounts and auth, never the
other way round: auth → access would be a cycle (access → billing →
auth).
"""
from __future__ import annotations

import math
import os
from typing import Any

from fastapi import HTTPException

from backend import accounts, billing
from backend.auth import SERVICE_USER, User
from backend.jobs import DEFAULT_PLAN

# The plan the owner's jobs get (90-day retention, the best queue
# priority; D8).
_OWNER_PLAN = "studio"


def gate() -> str:
    """The access gate (CLEO_ACCESS_GATE): "off" (billing alone decides
    what is metered: today), "shadow" (signed-in uploads are metered,
    would-be refusals recorded, nobody refused) or "on" (paid work needs
    a sign-in and the owner, a plan or an active beta grant). Always
    "off" here: WP1 reads the switch."""
    return "off"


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


def entitled(user: User | None) -> bool:
    """Does `user` hold what grants paid work: the owner, a plan (paid,
    comp, test) or an active beta grant (WP1)? The service user always;
    nobody without a sign-in. Here: a plan (accounts.entitlement).
    Blocking (the accounts database)."""
    if user is None:
        return False
    if user.is_service:
        return True
    return accounts.entitlement(user.id, user.email) is not None


def no_access_code() -> str:
    """The code of "signed in, but nothing grants access" (D3):
    no_access while billing is off; with billing on the paywall's
    subscription_required (the web app opens its plans on a 402)."""
    return "subscription_required" if billing.enabled() else "no_access"


def no_access_error() -> HTTPException:
    """no_access_code() as the HTTP refusal: 403 no_access, or 402
    subscription_required with billing on (the body it always had)."""
    if no_access_code() == "subscription_required":
        return _quota_error("subscription_required")
    return HTTPException(403, "no_access")


def _quota_error(code: str, **extra: Any) -> HTTPException:
    return HTTPException(402, {"code": code, **extra})


def check(user: User | None, action: str) -> None:
    """May paid work `action` (see the module doc) start now for `user`
    (D9)? With the gate on: 401 auth_required without a sign-in (also
    while accounts are off: fail closed, D4), no_access_error() when
    nothing grants access; in shadow the refusal is only recorded (an
    access_shadow event: action, code, who); off: nothing. The service
    user is never refused. Here the gate is off."""
    return None


def upload_soft_check(user: User | None, duration: float) -> None:
    """The first check of a multipart init / presign, before any bytes
    are sent: paid work may start (check), and when the caller's minutes
    are enforced, something grants it (else no_access_error()) and
    enough minutes are left for `duration` (else 402 quota_exceeded with
    remaining_seconds, needed_seconds). The binding check is the charge
    at POST /jobs. Blocking (the accounts database)."""
    check(user, "upload")
    if not enforced(user):
        return
    ent = accounts.entitlement(user.id, user.email)
    if ent is None:
        raise no_access_error()
    remaining = accounts.minutes_summary(user.id, ent)["remaining_seconds"]
    needed = math.ceil(duration)
    if remaining <= 0 or needed > remaining:
        raise _quota_error("quota_exceeded",
                           remaining_seconds=round(remaining),
                           needed_seconds=needed or None)


def is_owner(user: User | None) -> bool:
    """The owner: a signed-in user (not the service user) whose verified
    primary e-mail is listed in CLEO_OWNER_EMAILS (WP1; the identity may
    be looked up: blocking). Nobody here."""
    return False


def is_owner_id(user_id: str | None) -> bool:
    """is_owner from the cached identity only (no network): background
    paths, the admin rows. Nobody here."""
    return False


def owner_ids() -> set[str]:
    """The ids of the accounts that are the owner (cached; the breaker
    leaves their spend out of its sum). None here."""
    return set()


def limits_exempt(user: User | None) -> bool:
    """Exempt from the per-account limits — jobs in progress, upload
    starts per hour, exports at once (D8): the owner. The service user's
    own exemptions stay where they are (backend/main.py checks it
    itself); the per-video exports a day are the owner's only (main
    asks is_owner there). Blocking like is_owner."""
    return is_owner(user)


def job_plan(ent: Any) -> str:
    """The plan a job gets from the entitlement its charge ran under
    (fixed per job: retention, queue priority): its plan; the owner's
    jobs studio (D8); a beta grant alone the default plan (starter:
    the beta's 14-day retention)."""
    plan = getattr(ent, "plan", None)
    if plan:
        return plan
    if getattr(ent, "source", None) == "owner":
        return _OWNER_PLAN
    return DEFAULT_PLAN


def _beta_minutes() -> float:
    """Minutes per beta grant month (CLEO_BETA_MINUTES, default 300)."""
    try:
        minutes = float(os.environ.get("CLEO_BETA_MINUTES", "") or 300)
    except ValueError:
        return 300.0
    return minutes if math.isfinite(minutes) and minutes >= 0 else 300.0


def allowance_minutes(user_id: str) -> float | None:
    """M of the cost guard (D6): the minutes a month this account may
    use: its plan's (plus its beta grant's while that runs, WP1). None =
    unlimited: the owner, the service user's id. With the gate on, 0
    when nothing grants access; while it is not on, an account without a
    plan is budgeted like a beta user (CLEO_BETA_MINUTES, default 300).
    Cached data only, never the network (background paths ask)."""
    if user_id == SERVICE_USER.id or is_owner_id(user_id):
        return None
    ent = accounts.entitlement(user_id)
    if ent is not None:
        return float(accounts.PLAN_MINUTES.get(ent.plan, 0.0))
    return 0.0 if gate() == "on" else _beta_minutes()


def me_fields(user: User) -> dict[str, Any]:
    """What GET /me adds for a signed-in user (§5.8): `access` {gate,
    can_process, sources, owner, beta}, `admin`, the minutes with
    billing off. Nothing yet (WP1): an older backend's /me, which the
    web app reads as "unknown", never as "no access"."""
    return {}


def describe(user_id: str) -> dict[str, Any]:
    """An account's access for the admin rows (§5.9 users[].access):
    `sources` (what grants it: "owner", "plan", "beta") and `beta_until`
    (ISO, while a grant runs). Cached data only."""
    sources: list[str] = []
    if is_owner_id(user_id):
        sources.append("owner")
    ent = accounts.entitlement(user_id)
    if ent is not None and ent.plan:
        sources.append("plan")
    return {"sources": sources, "beta_until": None}


def config_problem() -> str | None:
    """Why the access settings can't work as they are set (GET /status
    access_config; the admin overview's warning), or None: e.g. the gate
    on without CLERK_SECRET_KEY (no verified e-mail, so no owner and no
    beta address can match), or an owner entry that isn't an e-mail
    address. A code, never an address. None here (the gate is off)."""
    return None
