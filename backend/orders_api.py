"""The routes of ordering (ORDERS; design 11). What they do is in
backend/orders.py; here only who may ask and what a request holds.

    GET  /billing/order?plan=pro              the order page
    POST /billing/orders                      "Zahlungspflichtig bestellen"
    GET  /billing/orders/current              the order that isn't settled
    POST /billing/orders/pay                  Stripe's page for it, again
    GET  /billing/orders/{id}/contract.pdf    the contract as one file
    POST /billing/orders/{id}/saved           "I have the whole file"
    GET  /billing/terms                       the terms
    GET  /billing/documents/terms.pdf         and as files, for the links
    GET  /billing/documents/withdrawal.pdf    on the order page

404 billing_disabled for all of them while billing is off.
"""
from __future__ import annotations

from typing import Any

from fastapi import BackgroundTasks, Depends, Request, Response
from fastapi.concurrency import run_in_threadpool

from backend import (accounts, billing, contract_deps, contract_pdf, contracts,
                     identity, operator_data, orders, terms_text)
from backend.auth import User
from backend.contract_deps import json_body, signed_in

router = contract_deps.router()


@router.get("/billing/order")
def order_page(plan: str = "", user: User = Depends(signed_in)
               ) -> dict[str, Any]:
    """The page of `plan` as it is to be shown and sent back
    (contract_texts.order_page). 400 unknown_plan · 403
    test_mode_testers_only · 409 already_subscribed {portal_url} ·
    409 order_pause {until} · 503 sale_closed {reason}."""
    return orders.page(user, plan)


@router.post("/billing/orders")
async def place_order(request: Request, after: BackgroundTasks,
                      user: User = Depends(signed_in)) -> dict[str, Any]:
    """{plan, version, ticks: {start_now, exports, deletion}, token} →
    {order, url}. As the page's refusals, and 400 tick_missing {tick} ·
    409 texts_changed (load the page again) · 409 email_missing ·
    409 order_busy · 409 order_ended · 502 checkout_failed (nothing was
    ordered). The mail "order received" goes out after the answer."""
    body = await json_body(request)
    placed = await run_in_threadpool(orders.place, user, body)
    after.add_task(orders.send_received, placed["order"]["id"])
    return placed


@router.get("/billing/orders/current")
def current_order(user: User = Depends(signed_in)) -> dict[str, Any]:
    """{order} (orders.public), null when there is none. The page after
    Stripe asks every 2 seconds."""
    return {"order": orders.current(user.id)}


@router.post("/billing/orders/pay")
def pay_order(user: User = Depends(signed_in)) -> dict[str, Any]:
    """{url}: the same Stripe page. 404 no_order · 409 order_ended."""
    return {"url": orders.pay_again(user.id)}


@router.get("/billing/orders/{order_id}/contract.pdf")
def contract_file(order_id: str, user: User = Depends(signed_in)
                  ) -> Response:
    """The contract with everything in it. 404 no_order."""
    got = orders.contract_file(user.id, order_id)
    return contract_deps.pdf(got["filename"], got["content"])


@router.post("/billing/orders/{order_id}/saved")
async def contract_saved(order_id: str, request: Request,
                         user: User = Depends(signed_in)) -> dict[str, Any]:
    """{sha256}, sent once the browser has the whole file → {order}. 404
    no_order · 409 file_mismatch."""
    body = await json_body(request)
    return {"order": await run_in_threadpool(
        orders.saved, user.id, order_id, body.get("sha256"))}


async def _readable(request: Request) -> None:
    """Who may read the terms and the notice before they are anybody's
    contract. Terms count as used as soon as they stand on the website
    (texts-rules.md 3, LG Düsseldorf 12 O 166/23), so nothing unfinished
    and nothing before the sale is public: 404 not_available.

    Before the sale has started, and with a sandbox key, only the testers,
    signed in (billing.testers_only). Then everybody, once our name and the
    texts are complete and something can be ordered; from the first order on
    for good, also while selling is paused."""
    if await run_in_threadpool(billing.testers_only):
        user = await contract_deps.maybe_user(request)
        if user is None or not await run_in_threadpool(_tester, user):
            raise contract_deps.refuse(404, "not_available")
    elif not await run_in_threadpool(_public):
        raise contract_deps.refuse(404, "not_available")


def _tester(user: User) -> bool:
    identity.resolve(user)
    return accounts.is_billing_tester(user.id, user.email)


def _public() -> bool:
    if operator_data.missing() or terms_text.unfinished():
        return False
    return contracts.any_order() or orders.sale_problem() is None


@router.get("/billing/terms", dependencies=[Depends(_readable)])
def terms() -> dict[str, Any]:
    """{version, sections: [{key, title, blocks}]} (backend/terms_text.py).
    404 not_available before they may be read (_readable)."""
    return {"version": terms_text.VERSION, "sections": terms_text.sections()}


@router.get("/billing/documents/terms.pdf",
            dependencies=[Depends(_readable)])
def terms_file() -> Response:
    return contract_deps.pdf(*contract_pdf.terms(), inline=True)


@router.get("/billing/documents/withdrawal.pdf",
            dependencies=[Depends(_readable)])
def withdrawal_file() -> Response:
    return contract_deps.pdf(*contract_pdf.withdrawal(), inline=True)
