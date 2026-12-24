"""Minutes and exports the owner gives back (CHANGE; texts-rules.md 7, no. 2
and 5): after an outage, or for a finished video with a fault of ours.

    POST /admin/credits/minutes   {user_id, minutes, period, reason, token?}
    POST /admin/credits/export    {job_id, token?}

Minutes add to the plan's month (accounts.charge and minutes_summary count
them); they aren't money, and nothing is taken back with them. An export
adds to those of one video (exports.exports_allowed). The dashboard's forms
have a token each (orders.page_token): when an answer got lost and the
button is pressed again, nothing is given twice.
"""
from __future__ import annotations

import math
from typing import Any

from fastapi import Depends, Request
from fastapi.concurrency import run_in_threadpool

from backend import accounts, contract_deps, contracts, exports, orders
from backend.admin_api import require_owner
from backend.auth import User
from backend.jobs import Job, store

router = contract_deps.router()

# More than any plan has in a month: a slip of the keyboard.
MAX_MINUTES = 1000.0
MAX_REASON = 200
# Exports the owner can give one video back.
MAX_EXTRA = 20


@router.post("/admin/credits/minutes")
async def credit_minutes(request: Request, who: User = Depends(require_owner)
                         ) -> dict[str, Any]:
    """Minutes for an account, in the month that runs ("now") or in its next
    paid one ("next") → the account's credits. 400 invalid_payload
    {field} · 404 not_found · 409 no_contract: they count in a plan's
    month, and this account has no plan (a beta grant has its own)."""
    body = await contract_deps.json_body(request)
    user_id = contract_deps.text_field(body, "user_id", limit=200)
    minutes = body.get("minutes")
    if (isinstance(minutes, bool) or not isinstance(minutes, (int, float))
            or not math.isfinite(minutes) or not 0 < minutes <= MAX_MINUTES):
        raise contract_deps.bad_field("minutes", max=MAX_MINUTES)
    period = body.get("period")
    if period not in ("now", "next"):
        raise contract_deps.bad_field("period")
    reason = contract_deps.text_field(body, "reason", limit=MAX_REASON)
    return await run_in_threadpool(_give, user_id, float(minutes), period,
                                   reason, who.id, _token(body))


def _token(body: dict[str, Any]) -> str | None:
    return None if body.get("token") is None else orders.page_token(body)


def _give(user_id: str, minutes: float, period: str, reason: str, by: str,
          token: str | None) -> dict[str, Any]:
    if accounts.get_user(user_id) is None:
        raise contract_deps.refuse(404, "not_found")
    ent = accounts.entitlement(user_id)
    if ent is None or not ent.plan:
        raise contract_deps.refuse(409, "no_contract")
    contracts.credit_add(user_id, minutes * 60, period=period, reason=reason,
                         created_by=by, token=token)
    return {"credits": [{
        "id": c["id"], "minutes": round(c["seconds"] / 60, 1),
        "period": c["period"], "reason": c["reason"],
        "created_at": accounts.iso(c["created_at"]),
        "applied_at": accounts.iso(c["applied_at"])}
        for c in contracts.credits_of(user_id)]}


@router.post("/admin/credits/export")
async def credit_export(request: Request, who: User = Depends(require_owner)
                        ) -> dict[str, Any]:
    """One more export for a video → {exports_left} (null: exports aren't
    limited). 400 invalid_payload · 404 not_found · 409 conflict: it has
    had MAX_EXTRA back."""
    body = await contract_deps.json_body(request)
    job_id = contract_deps.text_field(body, "job_id", limit=100)
    return await run_in_threadpool(_one_export_more, job_id, _token(body))


def _one_export_more(job_id: str, token: str | None) -> dict[str, Any]:
    def more(job: Job) -> dict[str, Any] | None:
        extra = int(job.exports_extra or 0)
        if token is not None and job.exports_extra_token == token:
            return {}
        return {"exports_extra": extra + 1, "exports_extra_token": token
                } if extra < MAX_EXTRA else None
    done = store.modify(job_id, more)
    job = store.get(job_id)
    if job is None:
        raise contract_deps.refuse(404, "not_found")
    if done is None:
        raise contract_deps.refuse(409, "conflict")
    limit = exports.exports_per_video()
    return {"exports_left": max(0, exports.exports_allowed(job, limit)
                                - exports.exports_done(job)) if limit
            else None}
