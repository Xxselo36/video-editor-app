"""Deleting an account from the dashboard, for somebody who asked; also while
nothing is sold (the customers' own button: POST /me/delete, main.py).

    POST /admin/accounts/delete   {user_id, confirm: true}
"""
from __future__ import annotations

import functools
from typing import Any

from fastapi import BackgroundTasks, Depends, Request
from fastapi.concurrency import run_in_threadpool

from backend import account_deletion, accounts, contract_deps
from backend.admin_api import require_owner
from backend.auth import User

router = contract_deps.router(selling=False)


@router.post("/admin/accounts/delete")
async def delete_account(request: Request, background: BackgroundTasks,
                         who: User = Depends(require_owner)
                         ) -> dict[str, Any]:
    """End the subscription, delete the sign-in at Clerk and the address on
    the beta list, then the data → {done, subscriptions, projects, uploads}
    (backend/account_deletion.py; `done` false: the rest goes by itself).
    400 invalid_payload {field} · 404 not_found · 409 not_deletable
    {reason: "owner"} · 502 bad_gateway (Stripe) or clerk_unavailable: one
    of them doesn't answer, or CLERK_SECRET_KEY is another instance's, and
    nothing has begun."""
    body = await contract_deps.json_body(request)
    user_id = body.get("user_id")
    if not isinstance(user_id, str) or not user_id:
        raise contract_deps.bad_field("user_id")
    if body.get("confirm") is not True:
        raise contract_deps.bad_field("confirm")
    if await run_in_threadpool(accounts.get_user, user_id) is None:
        raise contract_deps.refuse(404, "not_found")
    gone = await run_in_threadpool(functools.partial(
        account_deletion.delete, user_id, end_plan=True, by_owner=True))
    background.add_task(account_deletion.finish, user_id)
    return gone
