"""The routes of changing the plan (CHANGE; design 11). What they do is in
backend/plan_change.py.

    GET  /billing/change?plan=studio   the change page with today's amounts
    POST /billing/change               "Zahlungspflichtig bestellen"

Afterwards a change is an order like any other: GET /billing/orders/current
and the PDF (backend/orders_api.py) work for it, too.
"""
from __future__ import annotations

from typing import Any

from fastapi import Depends, Request
from fastapi.concurrency import run_in_threadpool

from backend import contract_deps, plan_change
from backend.auth import User
from backend.contract_deps import json_body, signed_in

router = contract_deps.router()


@router.get("/billing/change")
def change_page(plan: str = "", user: User = Depends(signed_in)
                ) -> dict[str, Any]:
    """The page (contract_texts.upgrade_page / downgrade_page). 400
    unknown_plan · 409 no_contract · 409 same_plan · 409 change_blocked
    {reason} · 409 order_pause {until} · 502 change_failed · 503
    sale_closed {reason}."""
    return plan_change.page(user, plan)


@router.post("/billing/change")
async def change_plan(request: Request, user: User = Depends(signed_in)
                      ) -> dict[str, Any]:
    """{plan, version, ticks, token} → {order, url}: `url` is null unless
    the bank wants an approval. As the page's refusals, and 400
    tick_missing {tick} · 409 texts_changed · 409 email_missing · 409
    order_busy."""
    body = await json_body(request)
    return await run_in_threadpool(plan_change.place, user, body)
