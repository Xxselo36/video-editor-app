"""The owner's list of declarations and cases that need a hand (ENDING;
design 16), beside backend/admin_api.py and behind the same door
(require_owner). What it does is in backend/declarations.py.

    GET  /admin/contracts?view=open|recent
    POST /admin/contracts/act      {id, action, …}
    POST /admin/contracts/enter    a declaration that came by letter,
                                   e-mail or through Link's support
    POST /admin/sale               {open}: start the sale, pause it, go on
"""
from __future__ import annotations

from typing import Any

from fastapi import BackgroundTasks, Depends, Request
from fastapi.concurrency import run_in_threadpool

from backend import billing, contract_deps, declarations, orders
from backend.admin_api import require_owner
from backend.auth import User

router = contract_deps.router()


@router.get("/admin/contracts")
def contract_cases(view: str = "open", who: User = Depends(require_owner)
                   ) -> dict[str, Any]:
    """{cases: […]}: what needs a hand, oldest first; "recent": everything
    of the last 90 days. 400 invalid_payload {field: "view"}."""
    if view not in ("open", "recent"):
        raise contract_deps.bad_field("view", choices=["open", "recent"])
    return declarations.cases(view)


@router.post("/admin/contracts/act")
async def contract_act(request: Request, who: User = Depends(require_owner)
                       ) -> dict[str, Any]:
    """{id, action: withdraw_now | end_now | undo_change | assign | retry |
    dismiss, order_id?, amount?, note?} → the case as it is then. 400
    invalid_payload {field} · 404 not_found · 409 conflict (dealt with
    already), sign_in_back (end_now, but the customer can sign in again) ·
    502 bad_gateway (Stripe), clerk_unavailable: nothing was done."""
    body = await contract_deps.json_body(request)
    case_id, action = body.get("id"), body.get("action")
    if not isinstance(case_id, str):
        raise contract_deps.bad_field("id")
    if not isinstance(action, str):
        raise contract_deps.bad_field("action")
    return await run_in_threadpool(declarations.act, case_id, action, body,
                                   who.id)


@router.post("/admin/contracts/enter")
async def contract_enter(request: Request, after: BackgroundTasks,
                         who: User = Depends(require_owner)
                         ) -> dict[str, Any]:
    """{kind: "cancel" | "withdraw", received_on: "2026-12-22", … the
    form's fields} → as the public forms, signed out: it lands on the list
    with the day it arrived. A withdrawal may be sent by letter or
    e-mail, too, and one at Link's support counts as ours of that day
    (texts-order.md 8, no. 10). 400 invalid_payload {field}."""
    body = await contract_deps.json_body(request)
    kind = body.get("kind")
    if kind not in declarations.KINDS:
        raise contract_deps.bad_field("kind", choices=list(declarations.KINDS))
    received_at = declarations.received_on(body.get("received_on"))
    form = declarations.read_form(kind, body)
    got = await run_in_threadpool(declarations.declare, kind, form, None,
                                  via="owner", received_at=received_at)
    decl_id = got.pop("id")
    after.add_task(billing._guarded, "declaration",
                   lambda: declarations.apply(decl_id))
    return got


@router.post("/admin/sale")
async def sale(request: Request, who: User = Depends(require_owner)
               ) -> dict[str, Any]:
    """{open: true | false} → the overview's `sale` as it is then
    (orders.set_sale). 400 invalid_payload {field} · 409 conflict {missing}:
    what has to be done first, or nothing to start (a sandbox key)."""
    body = await contract_deps.json_body(request)
    if not isinstance(body.get("open"), bool):
        raise contract_deps.bad_field("open")
    return await run_in_threadpool(orders.set_sale, body["open"], who.id)
