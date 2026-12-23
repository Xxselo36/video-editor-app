"""Deleting an account from the dashboard (ORDERS; design 18), instead of
the SQL in OPERATIONS.md, which would leave the subscription running.

    POST /admin/accounts/delete   {user_id, confirm: true}
"""
from __future__ import annotations

from typing import Any

from fastapi import Depends, Request
from fastapi.concurrency import run_in_threadpool

from backend import contract_deps, orders
from backend.admin_api import require_owner
from backend.auth import User

router = contract_deps.router()


@router.post("/admin/accounts/delete")
async def delete_account(request: Request, who: User = Depends(require_owner)
                         ) -> dict[str, Any]:
    """End the subscription, delete the sign-in at Clerk and the address on
    the beta list, then the data → {done, subscriptions, projects, uploads,
    running} (orders.delete_account; `done` false: ask again when the
    `running` projects are finished). 400 invalid_payload {field} · 404
    not_found · 409 not_deletable {reason: "owner" | "test"} · 502
    bad_gateway (Stripe) or clerk_unavailable {subscriptions}: one of them
    doesn't answer, and nothing was deleted; so many subscriptions ended."""
    body = await contract_deps.json_body(request)
    user_id = body.get("user_id")
    if not isinstance(user_id, str) or not user_id:
        raise contract_deps.bad_field("user_id")
    if body.get("confirm") is not True:
        raise contract_deps.bad_field("confirm")
    return await run_in_threadpool(orders.delete_account, user_id)
