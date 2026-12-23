"""What the routes of ordering, changing, cancelling and withdrawing share.

Used by backend/orders_api.py, change_api.py, contract_api.py and the
owner's admin_accounts.py, admin_contracts.py and admin_credits.py:

    router = contract_deps.router()

gives a router on which

  * every route answers 404 billing_disabled while billing is off, before
    anything else: before the sign-in, before a body is read or a field
    checked (require_billing);
  * every answer says Cache-Control: no-store, refusals too;
  * nothing shows up in /openapi.json.

Handlers take the Request and read the body with json_body, so that a
wrong body is a 400 naming its field and never FastAPI's 422, which
repeats what was sent.

Cancelling and withdrawing work signed out (maybe_user) and are limited
per sender (check_sender); the limit answers before anything is looked up
and says so, it never swallows a declaration.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from backend import auth, billing, uploads
from backend.admin_api import NO_STORE, _NoStore
from backend.auth import User

# Bigger than any form of ours; the app's own limit is 1 MB.
MAX_BODY_BYTES = 64 * 1024
# Declarations an hour of one sender: an account, or the address of the
# connection (a household or an office can share one).
SENDERS = uploads.RateLimit(10, 3600.0)
# Receipts a day to one address that was typed into the public forms,
# whoever sent them.
RECEIPTS = uploads.RateLimit(10, 86400.0)


async def require_billing() -> None:
    """The first thing every route here asks."""
    if not billing.enabled():
        raise refuse(404, "billing_disabled")


def router() -> APIRouter:
    return APIRouter(route_class=_NoStore, include_in_schema=False,
                     dependencies=[Depends(require_billing)])


def refuse(status: int, code: str, **params: Any) -> HTTPException:
    """raise refuse(409, "tick_missing", tick="exports"): the refusal as the
    other routes answer it, `code` from errors.PROTOCOL_CODES and `params`
    beside it."""
    return HTTPException(status, {"code": code, **params} if params else code,
                         headers=dict(NO_STORE))


def bad_field(name: str, **limits: Any) -> HTTPException:
    """400 invalid_payload that names the field, never what was typed."""
    return refuse(400, "invalid_payload", field=name, **limits)


def not_built() -> HTTPException:
    """501 while a part has only its skeleton. Nothing may be on sale before
    the last of these is gone."""
    return refuse(501, "not_available")


def pdf(filename: str, content: bytes, *, inline: bool = False) -> Response:
    """A PDF as an answer. Its name is ours, never typed. The ETag (a header
    the web app may read, main's CORS) is its SHA-256: with it the
    browser can tell whether it has the whole file."""
    return Response(content, media_type="application/pdf", headers={
        **NO_STORE, "ETag": f'"{hashlib.sha256(content).hexdigest()}"',
        "Content-Disposition": f"{'inline' if inline else 'attachment'}; "
                               f'filename="{filename}"'})


async def json_body(request: Request) -> dict[str, Any]:
    """The JSON object a route was sent."""
    raw = await request.body()
    if len(raw) > MAX_BODY_BYTES:
        raise refuse(413, "request_too_large")
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError):
        raise refuse(400, "invalid_json") from None
    if not isinstance(body, dict):
        raise bad_field("body")
    return body


async def signed_in(request: Request) -> User:
    """The caller, or 401 auth_required. The service user (the admin token)
    is no customer: 404, as for a route that isn't there for them."""
    user = await auth.require_user(request)
    if user.is_service:
        raise refuse(404, "not_available")
    return user


async def maybe_user(request: Request) -> User | None:
    """The caller if they are signed in, else None: no sign-in, one that has
    run out, one we can't check right now. Never a refusal, because the
    law wants both forms to work for everybody (§ 312k Abs. 2, § 356a
    BGB)."""
    try:
        user = await auth.current_user(request)
    except HTTPException:
        return None
    return None if user is None or user.is_service else user


def sender(request: Request) -> str:
    """The address the request came from (main._client_ip)."""
    from backend import main  # main imports the routers
    return main._client_ip(request) or "-"


def check_sender(request: Request, user: User | None) -> None:
    """429 when this sender declared too often. Asked before the form is
    read, so it says nothing about whom it is about."""
    if not SENDERS.allow(f"u:{user.id}" if user
                         else f"ip:{sender(request)}"):
        raise HTTPException(429, "too_many_requests", headers={
            **NO_STORE, "Retry-After": str(int(SENDERS.window))})


def receipt_allowed(email_norm: str) -> bool:
    """May one more receipt go to this typed address today? Anybody can
    type a stranger's into the forms again and again. Only the mail is
    held back then, never the declaration: a refusal would let a stranger
    keep a customer from cancelling."""
    return RECEIPTS.allow(email_norm)


# Joiners some scripts need inside a word; every other invisible character
# goes (line breaks stay where a text may have them).
_JOINERS = "\u200c\u200d"


def clean_text(value: str, lines: bool = False) -> str:
    """Typed text without what nobody types on purpose: control and
    direction characters, halves of characters, odd spaces."""
    out = []
    for ch in value.replace("\r\n", "\n").replace("\r", "\n"):
        if ch == "\n":
            out.append("\n" if lines else " ")
        elif ch.isspace():
            out.append(" ")
        elif ch.isprintable() or ch in _JOINERS:
            out.append(ch)
    return "".join(out).strip()


def text_field(body: dict[str, Any], name: str, *, limit: int,
               required: bool = True, lines: bool = False) -> str:
    """A typed line (or, with `lines`, a text of several) of at most
    `limit` characters, cleaned; "" when it may be missing and is. 400
    invalid_payload otherwise."""
    value = body.get(name)
    if value is None and not required:
        return ""
    if not isinstance(value, str):
        raise bad_field(name)
    value = clean_text(value, lines)
    if len(value) > limit:
        raise bad_field(name, max=limit)
    if required and not value:
        raise bad_field(name)
    return value


def _reset_for_tests() -> None:
    for limit in (SENDERS, RECEIPTS):
        with limit._lock:
            limit._events.clear()
