"""The two public forms: "Vertrag kündigen" and "Vertrag widerrufen", and
their receipt (ENDING; design 11). What they do is in
backend/declarations.py.

    POST /contract/cancel       "Jetzt kündigen"
    POST /contract/withdraw     "Widerruf bestätigen"
    GET  /contract/receipt?t=   what was declared, as a PDF

They work signed out and never say whether there is an account or a
contract. Addresses and names are only ever in a body, never in an
address: access logs keep those.
"""
from __future__ import annotations

from typing import Any

from fastapi import BackgroundTasks, Request, Response
from fastapi.concurrency import run_in_threadpool

from backend import billing, contract_deps, declarations

router = contract_deps.router()


async def _declare(kind: str, request: Request, after: BackgroundTasks
                   ) -> dict[str, Any]:
    """Sender's limit, form, declaration, answer; Stripe and the mails come
    after the answer (declarations.apply), the minute loop goes on with
    what fails."""
    user = await contract_deps.maybe_user(request)
    contract_deps.check_sender(request, user)
    form = declarations.read_form(kind, await contract_deps.json_body(request),
                                  signed_in=user is not None)
    got = await run_in_threadpool(
        declarations.declare, kind, form, user,
        via="account" if user else "web")
    decl_id = got.pop("id")
    after.add_task(billing._guarded, "declaration",
                   lambda: declarations.apply(decl_id))
    return got


@router.post("/contract/cancel")
async def cancel(request: Request, after: BackgroundTasks) -> dict[str, Any]:
    """{name, email, type: "ordinary" | "extraordinary", reason?, end: "soon"
    | "2027-01-31", lang, token} → {kind, received_at, receipt, declared,
    effect} (design 11.1). 400 invalid_payload {field} · 429
    too_many_requests."""
    return await _declare("cancel", request, after)


@router.post("/contract/withdraw")
async def withdraw(request: Request, after: BackgroundTasks) -> dict[str, Any]:
    """{name, email, order?, lang, token} → as cancel."""
    return await _declare("withdraw", request, after)


@router.get("/contract/receipt")
def receipt(t: str = "") -> Response:
    """The receipt as a PDF, for whoever has the answer's `receipt` (`t` is
    kept out of the access log, auth.install_log_filter). 404
    not_found."""
    got = declarations.receipt(t)
    return contract_deps.pdf(got["filename"], got["content"])
