"""Ordering a plan: the click, the payment, the unlocking, the end of what
nobody paid.

The customer orders on our page ("Zahlungspflichtig bestellen"): that click
makes the contract, and the row in `orders` is its record. Stripe's page
after it only takes the payment. So:

    open    ordered; can be paid until pay_until (24 hours)
    paid    Stripe has the money; the contract mail is on its way
    done    the customer has the contract with the withdrawal notice (the
            mail service took the mail, or they saved the whole PDF): only
            then is the plan unlocked
    closed  over: unpaid, replaced, cancelled, withdrawn, failed, …

    open ──paid──▶ paid ──notice──▶ done ──▶ closed

What is paid and hasn't started after a week never will by itself: it is
closed, and everything goes back (GIVE_BACK_S). So nobody pays for a second
month of a plan they never had.

Who moves what, and what happens when two do it at once: design 4 and 6.
Every step reads Stripe itself and moves the order by compare-and-set
(contracts.order_move); an event, the return page and the minute loop may
all start the same step.

    place → create the checkout session → mail "order received"
    sync → _paid → contract mail → unlock (or the whole PDF: saved)
    sync → _money_back, when the order was over by then
    close (after 24 hours, or for a newer order) / shut (closed by a
    declaration)

The parts of a change of plan are in backend/plan_change.py; it shares the
helpers at the top of this file.
"""
from __future__ import annotations

import base64
import logging
import os
import re
import threading
import time
from collections.abc import Iterator
from datetime import date
from typing import Any

from fastapi import HTTPException

from backend import (accounts, billing, contract_deps, contract_math,
                     contract_pdf, contract_texts, contracts, identity,
                     mail_texts, mailer, operator_data, refunds, sale_switch,
                     terms_text)
from backend.accounts import Entitlement
from backend.admin_api import NO_STORE
from backend.auth import User

# Why an order was closed (orders.end_reason).
END_REASONS = (
    "unpaid",          # 24 hours without a payment
    "replaced",        # the customer ordered anew
    "cancelled",       # cancelled before the payment
    "withdrawn",       # withdrawn, before the payment or after it
    "failed",          # Stripe made no payment page: nothing was ordered
    "double_order",    # paid although another contract runs: money back
    "contract_over",   # the contract it belongs to ended first
    "not_started",     # paid, and over before the plan started: money back
    "refunded", "dispute_lost")      # the money went back (contracts.UNDONE)


# ── shared with changing the plan (done) ─────────────────────────────


def sale_problem(plan: str | None = None) -> str | None:
    """Why nothing may be sold now (or not `plan`), else None. Asked for the
    page and again at the click; the sentences we show must be true for
    whoever orders:

        paused      the owner's switch (set_sale), or CLEO_SALE_PAUSED=1.
                    Only this stops selling; billing itself stays on as
                    long as anybody has a contract
        operator    our name, address or phone is still a placeholder (a
                    sandbox key may sell with placeholders)
        mail        no mail service: no plan could ever start
        rules       a setting gives less than the page promises
                    (contract_texts.rules_broken)
        terms       our terms aren't finished (terms_text.unfinished; a
                    sandbox key may sell with them)
        stripe      Stripe makes no payment page yet (stripe_setup.problem)
        price_…     the price at Stripe (billing.price_problem)
    """
    found = next(_problems(), None)
    return found or (billing.price_problem(plan) if plan else None)


def _problems() -> Iterator[str]:
    live = not accounts.test_mode()
    if os.environ.get("CLEO_SALE_PAUSED", "").strip().lower() in (
            "1", "true", "yes", "on") or live and sale_switch.paused():
        yield "paused"
    if live and operator_data.missing():
        yield "operator"
    if not mailer.configured():
        yield "mail"
    from backend import main, stripe_setup  # both import this module
    if contract_texts.rules_broken(main._web_upload_cap_gb()):
        yield "rules"
    if live and terms_text.unfinished():
        yield "terms"
    if stripe_setup.problem():
        yield "stripe"


# All that sale_block's `missing` can say; the dashboard has words for each
# (web/src/features/admin/types.ts).
SALE_MISSING = (
    "operator", "mail", "rules", "terms", "stripe_setting_up", "stripe_key",
    "stripe_other", "stripe_rights", "stripe_managed", "stripe_terms",
    "stripe_account", "stripe_page", "stripe_prices", "stripe_webhook",
    "stripe_settings",
    "price_missing", "price_unknown", "price_tax", "price_currency",
    "price_interval")


def sale_block() -> dict[str, Any] | None:
    """GET /admin/overview `sale`, once there is a key of Stripe's:
    {mode: "test" | "live", state, started, missing, since}.

    state: "missing" (what of `missing` is still to be done, SALE_MISSING:
    sale_problem's reasons, Stripe's as "stripe_" and stripe_setup.problem,
    stripe_settings when the key is none or only half of it is set by hand),
    "ready" (the owner can start), "open", "paused"; with a sandbox key
    "test" (nothing to start: only testers buy). started: it was, so with
    something missing the sale stands still for everybody. since: when it
    was started or paused."""
    if not billing._env("STRIPE_SECRET_KEY"):
        return None
    from backend import stripe_setup
    missing = [f"stripe_{stripe_setup.problem()}" if p == "stripe" else p
               for p in _problems() if p != "paused"]
    if stripe_setup.problem():
        pass                    # the prices come after that
    elif billing.enabled():
        missing += sorted({p for p in map(billing.price_problem,
                                          billing.prices()) if p})
    elif not stripe_setup.wanted():
        missing.append("stripe_settings")
    test = accounts.test_mode()
    switch = sale_switch.read()
    return {
        "mode": "test" if test else "live",
        "state": ("missing" if missing else "test" if test
                  else "ready" if not sale_switch.started()
                  else "open" if sale_problem() is None else "paused"),
        "started": not test and sale_switch.started(),
        "missing": missing,
        "since": accounts.iso(switch.get("changed_at")),
    }


def set_sale(on: bool, by: str) -> dict[str, Any]:
    """POST /admin/sale {open}: start the sale for everybody, pause it, go on
    with it; sale_block then. 409 conflict {missing} while something is
    missing, and with a sandbox key: there is nothing to start."""
    block = sale_block()
    if block is None or on and block["state"] not in (
            "ready", "paused", "open") or accounts.test_mode():
        raise contract_deps.refuse(409, "conflict",
                                   missing=(block or {}).get("missing", []))
    sale_switch.put(on, time.time(), by)
    print(f"[billing] the sale is {'open' if on else 'paused'}", flush=True)
    return sale_block() or {}


def refuse_sale(plan: str) -> None:
    """503 sale_closed with the reason, when `plan` can't be sold now."""
    problem = sale_problem(plan)
    if problem is not None:
        raise contract_deps.refuse(503, "sale_closed", reason=problem)


def pause_days() -> float:
    """CLEO_REORDER_PAUSE_DAYS: how long an account can't order again after
    it withdrew something that had started. 0, the default, is no pause:
    the owner hasn't decided it (decisions.md L5; proposed are 30). A
    value that is no number reads as 0."""
    try:
        days = float(os.environ.get("CLEO_REORDER_PAUSE_DAYS") or 0)
    except ValueError:
        return 0.0
    return days if 0 < days < 3660 else 0.0


def refuse_pause(user_id: str) -> None:
    """409 order_pause with `until` while that pause runs. Without it one
    could use up a big plan's minutes every day and withdraw for
    nothing."""
    days = pause_days()
    undone = contracts.last_undone(user_id) if days else None
    if undone is None:
        return
    until = undone + days * 86400
    if time.time() < until:
        raise contract_deps.refuse(409, "order_pause",
                                   until=accounts.iso(until))


_TOKEN = re.compile(r"[A-Za-z0-9_-]{16,64}")


def page_token(body: dict[str, Any]) -> str:
    """The page's one-time token (made anew for every view of it): a double
    tap or a repeated request sends the same one and gets the same
    order."""
    token = body.get("token")
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        raise contract_deps.bad_field("token")
    return token


def check_click(page: dict[str, Any], version: Any, ticks: Any
                ) -> dict[str, str]:
    """May this click count? `page`: the page as it is now, `version` and
    `ticks` ({key: true}) as sent. What the order stores of the ticks: key
    → the sentence that was ticked.

    409 texts_changed: another page was shown (a price, a text or our
    address changed meanwhile, or a day's amount): the web loads the page
    again, with empty boxes. 400 tick_missing names the first box that
    isn't ticked."""
    if version != page["version"]:
        raise contract_deps.refuse(409, "texts_changed")
    ticked = ticks if isinstance(ticks, dict) else {}
    for tick in page["ticks"]:
        if ticked.get(tick["key"]) is not True:
            raise contract_deps.refuse(400, "tick_missing", tick=tick["key"])
    return {tick["key"]: tick["text"] for tick in page["ticks"]}


def mail_address(user: User) -> str:
    """Where our mails to this account go: its verified address at Clerk.
    409 email_missing without one: a contract we can't confirm must not
    come about, and an address nobody proved may be a stranger's, who
    would get mail after mail about orders. Without Clerk's key nothing
    can be looked up (no deployment that sells): the address we know."""
    ident = identity.resolve(user)
    if ident.verified:
        known = ident.email
    elif ident.checked_at is None and not identity.can_look_up():
        known = billing.user_email(user)
    else:
        known = None
    address = mailer.address(known or "")
    if address is None:
        raise contract_deps.refuse(409, "email_missing")
    return address


# The mail that carries the contract of an order.
CONTRACT_MAIL = {"new": "contract", "upgrade": "plan_change",
                 "downgrade": "plan_change"}


def public(order: dict[str, Any] | None) -> dict[str, Any] | None:
    """An order as the browser gets it: nothing of Stripe's, no address, not
    the stored page. `notice`: how the customer got the contract ("mail" /
    "pdf"); `mail`: where the mail with it is (_mail_state); `start_by`: a
    paid order starts by then, or everything goes back; `back`: the cents
    that go back because it never started; `unpaid`: Stripe has just said
    that nobody has paid an open one, and `texts` the sentences of "Bestellt,
    noch nicht bezahlt" while that is so. An open order without that may be
    paid: nobody is told that it isn't."""
    if order is None:
        return None
    unpaid = order["state"] == "open" and _unpaid(order["id"])
    return {
        "id": order["id"], "kind": order["kind"], "state": order["state"],
        "plan": order["plan"],
        "plan_name": contract_texts.PLAN_NAMES[order["plan"]],
        "amount": order["amount"], "currency": order["currency"],
        "due": order["due"],
        "ordered_at": accounts.iso(order["ordered_at"]),
        "pay_until": accounts.iso(order["pay_until"]),
        "effective_at": accounts.iso(order["effective_at"]),
        "notice": order["notice_how"],
        "mail": _mail_state(order),
        "start_by": accounts.iso(start_by(order)),
        "back": (order["paid_amount"] if order["end_reason"]
                 == contracts.NEVER_STARTED else None),
        "unpaid": unpaid,
        "texts": (contract_texts.open_order(
                      order["plan"], order["ordered_at"], order["pay_until"])
                  if unpaid and order["kind"] == "new"
                  and order["pay_until"] else None),
    }


def start_by(order: dict[str, Any] | None) -> float | None:
    """Until when a paid order waits for its start: after that everything
    goes back. None for one that isn't waiting."""
    waits = order is not None and order["state"] == "paid"
    return order["paid_at"] + GIVE_BACK_S if waits and order[
        "paid_at"] else None


def _mail_state(order: dict[str, Any]) -> str | None:
    """Where the mail with an order's contract is: "accepted" by the service,
    "queued": out in a moment, "failed": not, though it is tried on and on
    as long as the order waits for it. None before there can be one."""
    mail = contracts.mail_for(CONTRACT_MAIL[order["kind"]],
                              order_id=order["id"])
    if mail is None:
        # Paid, and it couldn't even be written.
        return "failed" if order["state"] in ("paid", "booked") else None
    if mail["state"] == "accepted":
        return "accepted"
    return "queued" if mailer.coming(mail, time.time()) else "failed"


# ── the order page and the click ─────────────────────────────────────

# A double tap waits this long for the first tap's payment page.
_TWIN_WAIT_S = 8.0
# When the loop first looks at an order: a process that died before Stripe
# answered has left it without a payment page.
_FIRST_LOOK_S = 120.0


def _refuse_buyer(user: User) -> None:
    """Who can't order now: everybody but the testers before the sale has
    started or with a sandbox key (a plan for the public test card number),
    and whoever has a contract or has just paid for one: a second would be
    paid twice."""
    if billing.testers_only():
        # A tester named by address matches the verified primary address
        # only (accounts._listed): looked up now when stale.
        identity.resolve(user)
        if not accounts.is_billing_tester(user.id, user.email):
            raise HTTPException(403, {"code": "test_mode_testers_only"},
                                headers=dict(NO_STORE))
    sub = accounts.open_subscription(user.id)
    pending = contracts.order_pending(user.id)
    if sub is None and (pending is None or pending["state"] == "open"):
        return
    url = None
    if sub is not None:
        try:
            url = billing.portal_url(user.id, sub)
        except (billing.BillingProviderError, KeyError, TypeError) as e:
            print("[billing] portal session failed: "
                  f"status={getattr(e, 'status', None)}", flush=True)
    raise contract_deps.refuse(409, "already_subscribed", portal_url=url)


def page(user: User, plan: str) -> dict[str, Any]:
    """GET /billing/order: the order page of `plan`
    (contract_texts.order_page at Stripe's price)."""
    return _offer(user, plan)[0]


def _offer(user: User, plan: str) -> tuple[dict[str, Any], str, int]:
    """The page, and the Stripe price and the cents it names; refused when
    `user` can't order `plan` now."""
    if plan not in billing.prices():
        raise contract_deps.refuse(400, "unknown_plan")
    _refuse_buyer(user)
    refuse_pause(user.id)
    refuse_sale(plan)
    amount = billing.price_cents(plan)
    if amount is None:          # its cache ran out since refuse_sale
        raise contract_deps.refuse(503, "sale_closed", reason="price_unknown")
    return (contract_texts.order_page(plan, amount), billing.prices()[plan],
            amount)


def texts_to_store(shown: dict[str, Any], conn: Any = None
                   ) -> dict[str, Any]:
    """What an order keeps as `texts`: the page as it was shown, and with
    it ("legal") the hash of the notice, the form and the terms of that
    day (contract_pdf.keep_legal). For a change of plan, too."""
    return {**shown, "legal": contract_pdf.keep_legal(conn)}


def place(user: User, body: dict[str, Any]) -> dict[str, Any]:
    """POST /billing/orders: the click. {order, url}: the order (public) and
    Stripe's page to pay it (None once it is paid). The mail "order
    received" is queued with it; the route sends it after the answer
    (send_received)."""
    token = page_token(body)
    twin = contracts.order_by_token(user.id, token)
    if twin is not None:
        return _same_order(twin["id"])
    plan = body.get("plan")
    shown, price_id, price = _offer(user, plan if isinstance(plan, str)
                                    else "")
    ticks = check_click(shown, body.get("version"), body.get("ticks"))
    email = mail_address(user)
    contract_deps.check_orders(user.id)
    # The account's row is there from here on: later its absence says that
    # the account was deleted (billing._ensure_account).
    accounts.ensure_user(user.id)
    texts = texts_to_store(shown)
    for _ in range(2):
        older = contracts.order_pending(user.id)
        # Asked again, and after the older order was read: the same request
        # can arrive twice at once, and must not end itself, or what another
        # tab has ordered since.
        twin = contracts.order_by_token(user.id, token)
        if twin is not None:
            return _same_order(twin["id"])
        if older is not None:
            _replace(older)
        now = time.time()
        order = _store({
            "user_id": user.id, "kind": "new", "plan": shown["plan"],
            "price_id": price_id, "amount": price,
            "currency": "EUR", "due": price, "email": email,
            "email_norm": identity.normalize_email(email), "token": token,
            "texts": texts, "texts_version": shown["version"],
            "ticks": ticks, "ordered_at": now,
            "pay_until": now + contract_math.PAY_WINDOW_S,
            "next_at": now + _FIRST_LOOK_S})
        if order is not None:
            return _to_payment(order)
        # Somebody was faster: the same tap (its order then), or another
        # tab's order, which this one replaces.
        twin = contracts.order_by_token(user.id, token)
        if twin is not None:
            return _same_order(twin["id"])
    raise contract_deps.refuse(409, "order_busy")


def _store(row: dict[str, Any]) -> dict[str, Any] | None:
    """contracts.order_add, but not beside a plan: it may have started since
    _refuse_buyer looked, when another tab's payment came in just now. Asked
    under the account's lock, which every start of a plan takes too
    (unlock)."""
    def _do(conn: Any) -> dict[str, Any] | None:
        contracts.lock_tx(conn, user_id=row["user_id"])
        if accounts.open_subscription(row["user_id"], conn=conn) is not None:
            raise contract_deps.refuse(409, "already_subscribed",
                                       portal_url=None)
        return contracts.order_add(row, conn)
    return accounts._tx(_do)


def _replace(older: dict[str, Any]) -> None:
    """Who orders anew wants only the new one: end the older order first,
    and stop here while it might still be paid."""
    got = "paid" if older["kind"] != "new" else close(older["id"], "replaced")
    if got == "paid":
        raise contract_deps.refuse(409, "already_subscribed", portal_url=None)
    if got != "closed":
        raise contract_deps.refuse(502, "checkout_failed")


def _same_order(order_id: str) -> dict[str, Any]:
    """The answer to a repeated click: the order it made, however often it
    was sent. While the first tap still waits for Stripe: wait for it a
    little, then 409 order_busy."""
    until = time.monotonic() + _TWIN_WAIT_S
    while True:
        order = contracts.order_get(order_id)
        if order is None or order["end_reason"] == "failed":
            raise contract_deps.refuse(502, "checkout_failed")
        if order["state"] == "closed":
            raise contract_deps.refuse(409, "order_ended")
        if order["state"] != "open":
            return {"order": public(order), "url": None}
        if order["pay_url"]:
            return {"order": public(order), "url": order["pay_url"]}
        if time.monotonic() >= until:
            raise contract_deps.refuse(409, "order_busy")
        time.sleep(0.2)


def _to_payment(order: dict[str, Any]) -> dict[str, Any]:
    """Stripe's page for an order that was just stored, and the mail that
    says so. Fails → the order is closed: nobody saw a page to pay it on,
    so nothing was ordered and nothing is owed."""
    try:
        session = billing.create_checkout(order)
        paying = {"checkout_session": str(session["id"]),
                  "pay_url": str(session["url"])}
        heard(order["id"], _standing(session) == "open")
    except (billing.BillingProviderError, KeyError, TypeError) as e:
        # (never the message: Stripe's answer about a page that carries the
        # customer's address)
        print(f"[orders] {order['id']} no payment page: {type(e).__name__} "
              f"status={getattr(e, 'status', None)}", flush=True)
        contracts.order_move(order["id"], "open", "closed",
                             end_reason="failed", session_over=True)
        if isinstance(e, billing.BillingProviderError) and not e.outage:
            # Something was switched off at Stripe, or it is this order's.
            from backend import stripe_setup  # imports this module
            billing._guarded("set-up", stripe_setup.look_again)
        raise contract_deps.refuse(502, "checkout_failed") from None

    def _do(conn: Any) -> dict[str, Any] | None:
        contracts.lock_tx(conn, user_id=order["user_id"])
        got = contracts.order_note(
            order["id"], conn=conn,
            where={"state": "open", "checkout_session": None}, **paying)
        if got is not None:
            mailer.enqueue_tx(
                conn, "order_received", got["email"],
                mail_texts.order_received(got),
                key=f"received:{got['id']}", user_id=got["user_id"],
                order_id=got["id"])
        return got
    try:
        got = accounts._tx(_do)
    except mailer.MailRefused as e:
        # Without this mail the contract may not come about (§ 312i BGB).
        _error(f"{order['id']}: the mail order_received can't be sent ({e})")
        contracts.order_move(order["id"], "open", "closed",
                             end_reason="failed", session_over=True)
        got = None
    if got is None:
        # Cancelled, withdrawn or replaced while Stripe was working. Its
        # address stays here, so nobody can pay it; ended all the same.
        billing._guarded("expire", lambda: billing.session_expire(
            paying["checkout_session"],
            billing.request_key("expire", order["id"])))
        ended = contracts.order_get(order["id"]) or {}
        if ended.get("end_reason") == "failed":
            raise contract_deps.refuse(502, "checkout_failed")
        raise contract_deps.refuse(409, "order_ended")
    return {"order": public(got), "url": got["pay_url"]}


def send_received(order_id: str) -> None:
    """Send the mail "order received" now: right after the answer to the
    click, which doesn't wait for the mail service."""
    mail = contracts.mail_for("order_received", order_id=order_id)
    if mail is not None and mail["state"] == "queued":
        mailer.deliver(mail["id"])


# ── the order in the account ─────────────────────────────────────────

# How often pages may make us ask Stripe about one order.
_ASK_EVERY_S = 5.0
# How long its "nobody has paid" holds: until the next page asks. And how long
# GET /me doesn't ask again after it had no answer.
_KNOWN_S = 10.0
_SILENT_S = 60.0
# How long an order that is settled still counts as the current one.
_SETTLED_S = 15 * 60.0
# A bigger plan nobody approved in time ends by itself and without a mail:
# the account says so for some days. What was paid and never started, until
# the money has arrived.
_LAPSED_S = 3 * 86400.0
_BACK_S = 14 * 86400.0
_asked_lock = threading.Lock()
# order id → when it was asked about (monotonic), and whether that is over
_asked: dict[str, tuple[float, threading.Event]] = {}
# order id → when Stripe answered (monotonic), and whether nobody had paid
_heard: dict[str, tuple[float, bool]] = {}


def _turn(order_id: str) -> tuple[bool, threading.Event]:
    """(may this request ask Stripe, that look): else somebody has just
    asked, or is at it."""
    now = time.monotonic()
    with _asked_lock:
        for old in [k for k, (at, _) in _asked.items() if now - at > 60.0]:
            del _asked[old]
        at, look = _asked.get(order_id) or (float("-inf"), None)
        if look is not None and now - at < _ASK_EVERY_S:
            return False, look
        look = threading.Event()
        _asked[order_id] = now, look
        return True, look


def heard(order_id: str, unpaid: bool) -> None:
    """Stripe has just said how an open order stands (sync, plan_change.
    settle). `unpaid`: nobody has paid it. Else it is paid or over, or the
    money is on its way."""
    now = time.monotonic()
    with _asked_lock:
        for old in [k for k, (at, _) in _heard.items() if now - at > 60.0]:
            del _heard[old]
        _heard[order_id] = now, unpaid


def _unpaid(order_id: str) -> bool:
    """Has nobody paid it, as Stripe said when it was asked last, a moment
    ago? False when it didn't answer then: we don't know."""
    now = time.monotonic()
    with _asked_lock:
        asked = _asked.get(order_id, (float("-inf"),))[0]
        at, unpaid = _heard.get(order_id, (float("-inf"), False))
    return unpaid and at >= asked and now - at < _KNOWN_S


def _look(order: dict[str, Any]) -> None:
    """Read an unsettled order at Stripe, at most every few seconds. Who
    asks while another request is at it waits for the same answer. Raises
    BillingProviderError while Stripe doesn't answer."""
    mine, look = _turn(order["id"])
    if not mine:
        look.wait(billing.patience(15.0))
        return
    from backend import plan_change
    try:
        (sync if order["kind"] == "new" else plan_change.settle)(order["id"])
        if order["state"] == "paid":
            mailer.unlock(order["id"])
    finally:
        look.set()


def _looked_up(order: dict[str, Any]) -> dict[str, Any]:
    """The order after a look at Stripe; as it is stored while Stripe
    doesn't answer."""
    if order["state"] in contracts.PENDING:
        billing._guarded("orders", lambda: _look(order))
    return contracts.order_get(order["id"]) or order


def look_again(user_id: str) -> None:
    """GET /me: an order that isn't settled, read from Stripe before anything
    is said about it: the event about its payment may be lost, and whatever
    page somebody opens asks GET /me. As billing.refresh_user does it for
    what runs: in a hurry, and not again for a minute after there was no
    answer."""
    order, now = contracts.order_pending(user_id), time.time()
    if order is None or billing.silent(now, _SILENT_S):
        return
    try:
        with billing.in_a_hurry():
            _look(order)
    except billing.BillingProviderError as e:
        print(f"[orders] an order couldn't be read again: Stripe {e.status}",
              flush=True)
        if e.status == 0 or e.status >= 500:
            billing.note_silence(now)


def current(user_id: str) -> dict[str, Any] | None:
    """GET /billing/orders/current: the account's order that isn't settled,
    read from Stripe first (at most every 5 seconds); else the one settled
    in the last minutes, so that the page after Stripe sees it become
    "done", or a change that lapsed in the last days. public()."""
    order = contracts.order_pending(user_id)
    if order is not None:
        return public(_looked_up(order))
    newest = next(iter(contracts.orders_of(user_id)), None)
    if newest is None:
        return None
    settled = max(newest[k] or 0.0 for k in ("active_at", "ended_at",
                                             "notice_at", "ordered_at"))
    if time.time() - settled < _SETTLED_S:
        return public(newest)
    return public(_lapsed([newest]))


def _lapsed(mine: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The newest of the account's orders, when it ended by itself in the
    last days: a change nobody approved the payment of, or whatever was paid
    and never started."""
    o = next(iter(mine), None)
    if o is None or o["state"] != "closed":
        return None
    shown = (_BACK_S if o["end_reason"] == contracts.NEVER_STARTED
             else _LAPSED_S if o["kind"] == "upgrade"
             and o["end_reason"] == "unpaid" else 0.0)
    return o if time.time() - (o["ended_at"] or 0.0) < shown else None


def pay_again(user_id: str) -> str:
    """POST /billing/orders/pay: the address of the same Stripe page. 404
    no_order; 409 order_ended when it can't be paid any more, order_busy
    while it is being made."""
    order = contracts.order_pending(user_id)
    if order is None:
        raise contract_deps.refuse(404, "no_order")
    order = _looked_up(order)
    if order["state"] != "open" or (order["pay_until"] or 0) <= time.time():
        raise contract_deps.refuse(409, "order_ended")
    if not order["pay_url"]:
        raise contract_deps.refuse(409, "order_busy")
    return order["pay_url"]


# ── the contract as a file ───────────────────────────────────────────


def _own_contract(user_id: str, order_id: str) -> dict[str, Any]:
    """The account's order whose contract can be had: paid, or a change
    that is booked, also long after it ended. 404 no_order for any other,
    whoever's it is."""
    order = contracts.order_get(order_id)
    if (order is None or order["user_id"] != user_id
            or order["test_mode"] != accounts.test_mode()
            or not _has_contract(order)):
        raise contract_deps.refuse(404, "no_order")
    return order


def _has_contract(order: dict[str, Any]) -> bool:
    return bool(order["paid_at"] or order["pdf_sha256"]
                or order["state"] in ("booked", "done"))


def _contract_row(order: dict[str, Any]) -> dict[str, Any]:
    return contracts.contract_get(order["subscription_id"]) or {}


def _stored_file(order: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """The contract's PDF as it was made when the order was paid or booked,
    made and noted now if it isn't there: (document, its hash)."""
    digest = order["pdf_sha256"]
    kept = contracts.document_get(digest) if digest else None
    if kept is None:
        name, content = contract_pdf.contract(order, _contract_row(order))

        def _do(conn: Any) -> str:
            made = contracts.document_put(content, name, conn=conn)
            contracts.order_note(order["id"], conn=conn,
                                 where={"pdf_sha256": digest},
                                 pdf_sha256=made)
            return made
        accounts._tx(_do)
        # Somebody may have been faster: theirs is the one that counts.
        digest = (contracts.order_get(order["id"]) or order)["pdf_sha256"]
        kept = contracts.document_get(digest)
    assert kept is not None and digest
    return kept, digest


def contract_file(user_id: str, order_id: str) -> dict[str, Any]:
    """GET /billing/orders/{id}/contract.pdf: the contract as one PDF, as it
    was made when the order was paid or booked, for as long as we have the
    order: also after the contract has ended. {filename, content, sha256}.
    404 no_order for somebody else's or one that was never paid."""
    kept, digest = _stored_file(_own_contract(user_id, order_id))
    return {"filename": kept["filename"], "sha256": digest,
            "content": base64.b64decode(kept["content_b64"])}


def saved(user_id: str, order_id: str, sha256: Any) -> dict[str, Any]:
    """POST /billing/orders/{id}/saved: the browser has the whole file and
    says its hash. The same as orders.pdf_sha256 → the customer has the
    contract (contracts.notice_tx "pdf"), then mailer.unlock: also for a
    change of plan. 409 file_mismatch otherwise: a download that broke off
    unlocks nothing."""
    order = _own_contract(user_id, order_id)
    if (not isinstance(sha256, str) or not order["pdf_sha256"]
            or sha256.lower() != order["pdf_sha256"]):
        raise contract_deps.refuse(409, "file_mismatch")
    if order["state"] in ("paid", "booked"):
        def _do(conn: Any) -> None:
            contracts.notice_tx(conn, order_id, time.time(), "pdf")
            contracts.mails_settled(order_id, conn)
        accounts._tx(_do)
        mailer.unlock(order_id)
    out = public(contracts.order_get(order_id))
    assert out is not None
    return out


# ── paid ─────────────────────────────────────────────────────────────


def _standing(session: dict[str, Any]) -> str:
    """What a checkout session says (docs.stripe.com/api/checkout/sessions/
    object): "open", "over" (expired: nobody can pay it any more), "paid",
    or "waiting": complete, but the money isn't there yet
    (payment_status "unpaid"). Nothing is decided then."""
    status = session.get("status")
    if status == "complete":
        return "paid" if session.get("payment_status") == "paid" else "waiting"
    return "over" if status == "expired" else "open"


def sync(order_id: str) -> dict[str, Any] | None:
    """Read the order's checkout session at Stripe and do what follows:
    paid → the order is paid, its contract mail goes out and the plan
    starts; over → closed. The order as it is then. Called by the event,
    the return page, the loop, and by a declaration before it decides (a
    payment made a second ago counts). May be repeated and run twice at
    once. Raises BillingProviderError while Stripe doesn't answer."""
    order = contracts.order_get(order_id)
    if (order is None or order["kind"] != "new" or order["session_over"]
            or not order["checkout_session"]):
        return order
    started = time.time()
    session = billing.session_get(order["checkout_session"])
    standing = _standing(session)
    heard(order_id, standing == "open")
    if standing == "paid":
        _paid(order, session, started)
    elif standing == "over":
        # Whoever ended it early has written down why (close).
        if contracts.order_move(
                order_id, "open", "closed", session_over=True,
                end_reason=order["end_reason"] or "unpaid") is None:
            contracts.order_note(order_id, where={"state": "closed"},
                                 session_over=True, next_at=None)
    return contracts.order_get(order_id)


def _paid(order: dict[str, Any], session: dict[str, Any],
          started: float) -> None:
    """Stripe has the money: store the subscription (which makes the
    contract row, granting nothing), move the order to "paid" and queue
    the contract mail with it, in one transaction, then send it. The mail
    service's yes is what unlocks (mailer._accepted → unlock)."""
    order_id, user_id = order["id"], order["user_id"]
    sub, invoice = session.get("subscription"), session.get("invoice")
    if not isinstance(sub, dict) or not isinstance(invoice, dict):
        raise RuntimeError("a paid session without its subscription")
    sub_id = str(sub["id"])
    billing.store_subscription(sub, user_id, started)
    facts = billing.invoice_facts(invoice)
    contract = contracts.contract_get(sub_id)
    fresh = contracts.order_get(order_id)
    if contract is None or fresh is None:
        raise RuntimeError("a paid session without its contract")
    if fresh["session_over"]:
        return                  # another worker was here in the meantime
    if (fresh["state"] == "closed" or contract["ended_at"] is not None
            or accounts.get_user(user_id) is None):
        # (No account any more: it was deleted while this was paid, and
        # nobody could use or cancel the plan.)
        _money_back(fresh, sub_id, facts, "late_payment")
        return
    if _has_other_plan(user_id, sub_id):
        _money_back(fresh, sub_id, facts, "double_order")
        return
    who = session.get("customer_details") or {}
    now = time.time()
    paid = {"session_over": True, "end_reason": None,
            "subscription_id": sub_id,
            "customer_id": billing._obj_id(session.get("customer")) or None,
            "invoice_id": facts.id, "paid_at": now,
            "paid_amount": facts.amount_paid,
            "paid_currency": facts.currency}
    buyer = {"buyer_name": _line(who.get("name")),
             "buyer_email": _line(who.get("email")) or order["email"]}
    buyer["email_norm"] = (identity.normalize_email(buyer["buyer_email"])
                           or order["email_norm"])
    made = papers({**fresh, **paid, "state": "paid"}, {
        **contract, **buyer, "period_start": facts.start,
        "period_end": facts.end})

    def _do(conn: Any) -> dict[str, Any] | None:
        contracts.lock_tx(conn, user_id=user_id, sub_id=sub_id)
        if (contracts.contract_get(sub_id, conn) or {}).get("ended_at"):
            return None
        got = contracts.order_move(order_id, "open", "paid", conn=conn,
                                   next_at=now + 60.0, tries=0, **paid)
        if got is None:
            return None
        contracts.contract_note(sub_id, conn=conn, **buyer)
        contracts.paid_month_tx(
            conn, sub_id, reason=facts.reason, start=facts.start,
            end=facts.end, plan=facts.plan, price_id=facts.price_id,
            amount=facts.amount, now=now)
        papers_tx(conn, got, made)
        return got
    if accounts._tx(_do) is None:
        # Closed, or its contract ended, in the last moment: the money goes
        # back. (Already "paid": another worker was faster.)
        fresh = contracts.order_get(order_id)
        if fresh is not None and fresh["state"] in ("open", "closed") and (
                not fresh["session_over"]):
            _money_back(fresh, sub_id, facts, "late_payment")
        return
    send_contract(order_id)


def _line(value: Any) -> str | None:
    """A name or address as Stripe got it, on one line."""
    return (contract_deps.clean_text(str(value))[:200] or None) if value \
        else None


def _has_other_plan(user_id: str, sub_id: str) -> bool:
    """Does another subscription of the account run already?"""
    mode = accounts.test_mode()
    for sub in accounts.subscriptions_for(user_id):
        if (sub["id"] == sub_id or bool(sub.get("test_mode")) != mode
                or not accounts.grants_access(sub)):
            continue
        other = contracts.contract_get(sub["id"])
        if other is None or other["ended_at"] is None:
            return True
    return False


# ── the contract mail and its PDF (shared with changing the plan) ────

# The mail and the contract's PDF, as far as they could be made.
Papers = tuple[mailer.Mail | None, tuple[str, bytes] | None]


def papers(order: dict[str, Any], contract: dict[str, Any]) -> Papers:
    """Made before the transaction (it takes half a second). One that can't
    be made is an ERROR line and the loop's to repeat (make_papers): that
    somebody paid is written down whatever happens."""
    write = (mail_texts.contract if order["kind"] == "new"
             else mail_texts.plan_change)
    return (billing._guarded("contract mail", lambda: write(order, contract)),
            billing._guarded("contract PDF",
                             lambda: contract_pdf.contract(order, contract)))


def papers_tx(conn: Any, order: dict[str, Any], made: Papers) -> None:
    """Keep the PDF and queue the mail, in the transaction that says the
    order is paid (or a smaller plan booked). Once, however often."""
    mail, pdf = made
    if pdf is not None and order["pdf_sha256"] is None:
        contracts.order_note(
            order["id"], conn=conn, where={"pdf_sha256": None},
            pdf_sha256=contracts.document_put(pdf[1], pdf[0], conn=conn))
    if mail is not None:
        try:
            mailer.enqueue_tx(
                conn, CONTRACT_MAIL[order["kind"]], order["email"] or "",
                mail, key=("contract:" if order["kind"] == "new"
                           else "change:") + order["id"],
                user_id=order["user_id"], order_id=order["id"])
        except mailer.MailRefused as e:
            # Refused before anything was written. The customer paid all
            # the same: the page offers the PDF, and after an hour the case
            # not_unlocked is on the owner's list.
            _error(f"{order['id']}: the contract mail can't be sent ({e})")


def send_contract(order_id: str) -> None:
    """Send an order's contract mail now, if it still has to go."""
    order = contracts.order_get(order_id)
    mail = order and contracts.mail_for(CONTRACT_MAIL[order["kind"]],
                                        order_id=order_id)
    if mail and mail["state"] in ("queued", "sending"):
        mailer.deliver(mail["id"])


def make_papers(order_id: str) -> bool:
    """The mail or the PDF of a paid or booked order couldn't be made, or
    the mail was refused before it was queued: make what is missing and
    send it. True when both are there. For the loop, and the owner's
    "retry"."""
    order = contracts.order_get(order_id)
    if order is None or order["state"] not in ("paid", "booked"):
        return True

    def missing() -> bool:
        return (contracts.mail_for(CONTRACT_MAIL[order["kind"]],
                                   order_id=order_id) is None
                or (contracts.order_get(order_id) or order)["pdf_sha256"]
                is None)
    if not missing():
        return True
    made = papers(order, _contract_row(order))
    accounts._tx(lambda conn: papers_tx(conn, order, made))
    send_contract(order_id)
    return not missing()


def unlock(order_id: str) -> bool:
    """Start the plan: `paid` → `done` with contracts.grant_tx in one
    transaction, only when the customer has the contract (notice_at).
    True when the order is done (now or before). Called after the
    contract mail was taken (mailer.unlock), after the PDF was saved, and
    by the loop."""
    order = contracts.order_get(order_id)
    if order is None or order["state"] == "done":
        return order is not None
    if order["state"] != "paid" or order["notice_at"] is None:
        return False
    sub_id = order["subscription_id"]
    now = time.time()

    def _do(conn: Any) -> bool:
        contracts.lock_tx(conn, user_id=order["user_id"], sub_id=sub_id)
        contract = contracts.contract_get(sub_id, conn)
        if contract is None or contract["ended_at"] is not None:
            return False
        got = contracts.order_move(order_id, "paid", "done", conn=conn,
                                   active_at=now)
        if got is None:
            return False
        contracts.grant_tx(conn, sub_id, got, at=now)
        # It was on the owner's list for being late: settled by itself.
        contracts.case_settled("not_unlocked", order_id, conn=conn)
        return True
    if accounts._tx(_do):
        print(f"[orders] {order_id} unlocked ({order['notice_how']})",
              flush=True)
        return True
    return (contracts.order_get(order_id) or {}).get("state") == "done"


# ── an order that is over ────────────────────────────────────────────


def _end_session(order: dict[str, Any]) -> str:
    """Make an order's payment page unpayable: "over", "paid" (somebody was
    faster), or "retry" (Stripe doesn't answer, or the money is still on
    its way)."""
    session_id = order["checkout_session"]
    try:
        billing.session_expire(session_id, billing.request_key(
            "expire", order["id"], (order["tries"] or 0) + 1))
        return "over"
    except billing.BillingProviderError as e:
        if e.status in (0, 429):
            return "retry"      # nobody has decided anything: the same key
    # Stripe said no: paid, or over already
    # (docs.stripe.com/api/checkout/sessions/expire). Its answer is kept
    # with the key, a 500 too: the next try has another one.
    contracts.order_note(order["id"], tries=(order["tries"] or 0) + 1)
    try:
        standing = _standing(billing.session_get(session_id))
    except billing.BillingProviderError:
        return "retry"
    return standing if standing in ("over", "paid") else "retry"


def close(order_id: str, reason: str) -> str:
    """End an unpaid order: make Stripe's session unpayable first, then
    `open` → `closed`. "closed"; "paid" when it was paid in time (it goes
    on as paid); "retry" when Stripe didn't answer (the order stays
    open): nobody is told "not paid" about something they just paid."""
    order = contracts.order_get(order_id)
    if order is not None and order["state"] == "open" and (
            not order["checkout_session"]):
        user_id = order["user_id"]

        def _do(conn: Any) -> None:
            # Under the lock _to_payment stores the page with: either it is
            # there by now, or it comes too late and is ended there.
            contracts.lock_tx(conn, user_id=user_id)
            now = contracts.order_get(order_id, conn)
            if now is not None and not now["checkout_session"]:
                contracts.order_move(order_id, "open", "closed", conn=conn,
                                     end_reason=reason, session_over=True)
        accounts._tx(_do)
        order = contracts.order_get(order_id)
    if order is None or order["state"] == "closed":
        return "closed"
    if order["state"] != "open":
        return "paid"
    # Why, before Stripe is asked: its event about the end may come in
    # before this goes on (sync).
    contracts.order_note(order_id, where={"state": "open"}, end_reason=reason)
    got = _end_session(order)
    if got == "over":
        moved = contracts.order_move(order_id, "open", "closed",
                                     end_reason=reason, session_over=True)
        if moved is None:       # the event was here first, or it is paid
            state = (contracts.order_get(order_id) or {}).get("state")
            return "closed" if state in (None, "closed") else "paid"
        return "closed"
    if got == "paid":
        try:
            sync(order_id)
        except billing.BillingProviderError:
            pass                # the event and the loop go on with it
        return "paid"
    return "retry"


def shut(order_id: str) -> bool:
    """An order was closed by somebody else before it was paid as far as we
    knew (a declaration, contracts.end_tx): make sure nobody can pay it any
    more, and if somebody did in the same moment, end the subscription and
    give everything back (design 6.5). True when that is settled
    (orders.session_over); else the loop goes on with it. For a change of
    plan: plan_change.shut. An order that was paid is only looked after here
    when its plan never started; else its money is dealt with by whatever
    closed it."""
    order = contracts.order_get(order_id)
    if (order is None or order["session_over"] or order["paid_at"]
            and order["end_reason"] != contracts.NEVER_STARTED):
        return True
    if order["state"] != "closed":
        return False
    if order["paid_at"]:
        _all_back(order)
        return True
    got = _end_session(order) if order["checkout_session"] else "over"
    if got == "over":
        contracts.order_note(order_id, session_over=True, next_at=None)
        return True
    if got == "paid":
        try:
            sync(order_id)
        except billing.BillingProviderError:
            pass
    order = contracts.order_get(order_id)
    if order is None or order["session_over"]:
        return True
    contracts.order_note(order_id, next_at=time.time() + _again_after(order))
    return False


def _all_back(order: dict[str, Any]) -> None:
    """Paid, and over before it started: the subscription ends, and whatever
    was paid for it goes back, a renewal too. Repeated in full until all of
    it is done (session_over)."""
    sub_id = order["subscription_id"]
    billing.end_now(sub_id, contracts.NEVER_STARTED)
    paid = [billing.invoice_facts(inv)
            for inv in billing.invoices_of(sub_id, "paid")]

    def _do(conn: Any) -> None:
        for facts in paid:
            refunds.rest_tx(conn, order, facts.id, facts.amount_paid)
    accounts._tx(_do)
    for refund in contracts.refunds_of(order["id"]):
        if refund["state"] == "waiting":
            refunds.release(refund["id"])
    # (And once more: for an invoice that is still open, nothing_to_pay.)
    contracts.order_note(order["id"], where={"state": "closed"},
                         session_over=True, next_at=time.time())


def nothing_to_pay(order_id: str) -> bool:
    """The contract of this founding order is over. Its last invoice can
    still be open, and its page goes on taking money for a month nobody
    gets: voided, and what was paid after the end goes back. True when
    nothing of it can be paid any more. What Stripe keeps open is on the
    owner's list, once, and looked at again every day: as long as somebody
    can pay it, that money has to come back by itself."""
    order = contracts.order_get(order_id)
    contract = contracts.contract_get((order or {}).get("subscription_id"))
    if (order is None or contract is None or contract["ended_at"] is None
            or contract["order_id"] != order_id):
        contracts.order_note(order_id, next_at=None)
        return True
    sub_id, tries = contract["subscription_id"], (order["tries"] or 0) + 1
    left = billing.void_open(sub_id, order_id, tries)
    billing.paid_after_end(sub_id)
    if not left:
        contracts.case_settled("invoice_open", sub_id)
        contracts.order_note(order_id, next_at=None)
        return True
    now = time.time()
    if contracts.case_add(
            "invoice_open", key=sub_id, user_id=contract["user_id"],
            order_id=order_id, subscription_id=sub_id,
            numbers={"invoices": left}):
        _error(f"{order_id} is over, but Stripe keeps {len(left)} invoice(s) "
               "of it open")
    late = now - contract["ended_at"] > _LINK_LIVES_S
    contracts.order_note(order_id, tries=tries,
                         next_at=now + 86400.0 * (7 if late else 1))
    return False


# How long the page of an invoice works at the most (docs.stripe.com/
# invoicing/hosted-invoice-page), unless somebody asks for a new address.
_LINK_LIVES_S = 120 * 86400.0


def _money_back(order: dict[str, Any], sub_id: str,
                facts: billing.InvoiceFacts, reason: str) -> None:
    """Paid, but the order is over ("late_payment") or another contract
    runs ("double_order"): everything goes back. Written down first, then
    the subscription ends, then the refund goes. Nothing is granted and no
    contract mail goes out. Repeated in full until all of it is done
    (session_over)."""
    def _do(conn: Any) -> dict[str, Any] | None:
        contracts.lock_tx(conn, user_id=order["user_id"], sub_id=sub_id)
        contracts.order_move(order["id"], "open", "closed", conn=conn,
                             end_reason=("double_order" if reason ==
                                         "double_order" else "contract_over"))
        got = contracts.order_note(
            order["id"], conn=conn, where={"state": "closed"},
            subscription_id=sub_id, invoice_id=facts.id,
            paid_amount=facts.amount_paid, paid_currency=facts.currency,
            next_at=time.time() + 60.0)
        return got and refunds.plan_tx(
            conn, order=got, amount=facts.amount_paid, reason=reason,
            wait=True)
    refund = accounts._tx(_do)
    if (contracts.order_get(order["id"]) or {}).get("state") != "closed":
        return                  # it became a good order in the meantime
    billing.end_now(sub_id, reason)
    if refund is not None:
        refunds.release(refund["id"])
    contracts.order_note(order["id"], where={"state": "closed"},
                         session_over=True, next_at=None)
    print(f"[orders] {order['id']} was paid after it was over: "
          f"{facts.amount_paid} {facts.currency} go back ({reason})",
          flush=True)


# ── hooks ────────────────────────────────────────────────────────────


def on_event(etype: str, obj: dict[str, Any], sub_id: str) -> None:
    """An event of Stripe's (billing._wake), after what it says of the
    subscription is stored. checkout.session.completed / expired carry
    our order's id in metadata["order"]: sync() it. Anything else is not
    ours. May take a few seconds (the contract mail goes out in here);
    Stripe sends the event again if it gives up waiting, and then nothing
    is left to do."""
    if not etype.startswith("checkout.session."):
        return
    order_id = (obj.get("metadata") or {}).get("order")
    if isinstance(order_id, str):
        sync(order_id)


# When the loop asks about an unpaid order: seconds after the click, then
# every hour, and when its time is up. (The event and the page after
# Stripe are faster; this is for when both are lost.)
_LOOK_S = (120.0, 300.0, 600.0, 1800.0, 3600.0)
# A paid order that hasn't started after this long is on the owner's list.
_LATE_S = 3600.0
# After this long nobody waits any more: it is over, and everything goes back,
# whatever became of the owner's row.
GIVE_BACK_S = 7 * 86400.0


def _next_look(order: dict[str, Any], now: float) -> float:
    age = now - order["ordered_at"]
    after = next((s for s in _LOOK_S if s > age),
                 3600.0 * (int(age // 3600) + 1))
    at = order["ordered_at"] + after
    until = order["pay_until"] or at
    return max(min(at, until) if now < until else now + _again_after(order),
               now + 1.0)


def _again_after(order: dict[str, Any]) -> float:
    """How long to wait after a try that decided nothing."""
    return min(60.0 * 2 ** min(order["tries"] or 0, 6), 3600.0)


def _do_due(order: dict[str, Any], now: float) -> None:
    order_id, state = order["id"], order["state"]
    if state == "open":
        if not order["checkout_session"]:
            close(order_id, "failed")
        elif now >= (order["pay_until"] or 0):
            close(order_id, "unpaid")
        else:
            sync(order_id)
        left = contracts.order_get(order_id)
        if left is not None and left["state"] == "open":
            contracts.order_note(order_id, where={"state": "open"},
                                 next_at=_next_look(left, now))
    elif state == "paid":
        waited = now - (order["paid_at"] or now)
        if order["notice_at"] is not None and unlock(order_id):
            return
        if waited >= GIVE_BACK_S and _give_up(order):
            shut(order_id)
            return
        if order["notice_at"] is None:
            make_papers(order_id)
        if waited >= _LATE_S:
            late_case(order, now)
        contracts.order_note(order_id, where={"state": "paid"},
                             next_at=now + 60.0)
    elif state == "closed" and not order["session_over"]:
        shut(order_id)
    else:
        nothing_to_pay(order_id)


def late_case(order: dict[str, Any], now: float) -> None:
    """Paid for an hour, or a change of plan for longer than that, and not
    started: on the owner's list, once. It takes the place of the row about
    its mail (mailer.deliver): this one can give the money back, too."""
    def _do(conn: Any) -> bool:
        if (contracts.order_get(order["id"], conn) or order)["state"] != (
                "paid"):
            return False
        contracts.mails_settled(order["id"], conn)
        return contracts.case_add(
            "not_unlocked", key=order["id"], user_id=order["user_id"],
            order_id=order["id"], subscription_id=order["subscription_id"],
            now=now, conn=conn)
    if accounts._tx(_do):
        _error(f"{order['id']} is paid for an hour and has not started: its "
               "contract mail isn't out")


def _give_up(order: dict[str, Any]) -> bool:
    """Paid for a week, and the plan never started: the contract ends, and
    that everything goes back is written down with it (shut does it). False
    when it has started or ended in this moment."""
    contract = _contract_row(order)
    now = time.time()

    def _do(conn: Any) -> bool:
        contracts.lock_tx(conn, user_id=order["user_id"],
                          sub_id=order["subscription_id"])
        fresh = contracts.order_get(order["id"], conn)
        if (fresh is None or fresh["state"] != "paid"
                or fresh["notice_at"] != order["notice_at"]):
            return False
        if contracts.end_tx(conn, order["subscription_id"], at=now,
                            reason=contracts.NEVER_STARTED) is None:
            contracts.never_started_tx(conn, fresh, at=now)
        if fresh["invoice_id"]:
            refunds.rest_tx(conn, fresh, fresh["invoice_id"],
                            fresh["paid_amount"] or 0)
        tell_back_tx(conn, fresh, contract)
        return True
    if not accounts._tx(_do):
        return False
    print(f"[orders] {order['id']} never started: everything goes back",
          flush=True)
    return True


def tell_back_tx(conn: Any, order: dict[str, Any], contract: dict[str, Any]
                 ) -> None:
    """The customer hears why nothing started, and that the money comes
    back. The account says so as well (_lapsed): a mail is what didn't get
    through."""
    mail = billing._guarded(
        "mail", lambda: mail_texts.not_started(order, contract))
    if mail is None:
        return
    try:
        mailer.enqueue_tx(conn, "not_started", order["email"] or "", mail,
                          key=f"not_started:{order['id']}",
                          user_id=order["user_id"], order_id=order["id"])
    except mailer.MailRefused as e:
        _error(f"{order['id']}: the mail not_started can't be sent ({e})")


def run_due(now: float, until: float) -> int:
    """The minute loop (contract_loop.py): asks Stripe about unpaid orders,
    ends those whose 24 hours are over, unlocks what has its notice, gives
    back what never started, and makes sure that nobody pays an order that
    is closed or a contract that is over. Then the ended contracts' projects
    (_keep_projects)."""
    done = 0
    for order in contracts.orders_due(now, ("new",)):
        if time.monotonic() >= until:
            return done
        try:
            _do_due(order, now)
            done += 1
        except billing.BillingProviderError as e:
            contracts.order_note(
                order["id"], next_at=now + _again_after(order))
            if e.outage:
                raise
            contracts.order_note(order["id"], tries=(order["tries"] or 0) + 1)
            _error(f"{order['id']} failed: Stripe {e.status}")
        except Exception as e:
            contracts.order_note(order["id"],
                                 next_at=now + _again_after(order),
                                 tries=(order["tries"] or 0) + 1)
            _error(f"{order['id']} failed: {type(e).__name__}")
    for contract in contracts.contracts_ended():
        if time.monotonic() >= until:
            break
        if billing._guarded("projects after the end",
                            lambda c=contract: _keep_projects(c)):
            done += 1
    return done


# What the terms promise (section 7): nothing of an account's goes earlier
# than this after its contract ended.
_AFTER_END_S = 30 * 86400.0


def _keep_projects(contract: dict[str, Any]) -> bool:
    """A contract ended: none of the account's projects goes earlier than 30
    days after that. Every one is asked once; a date is only ever moved
    back (jobs.storage_dates takes the later of its own and this one)."""
    from backend.jobs import Job, store
    keep = contract["ended_at"] + _AFTER_END_S

    def lift(cur: Job) -> dict[str, Any] | None:
        dates = cur.storage_dates()
        # Its recording is gone already: only the finished video counts.
        ends = [dates.expires_at] + ([] if cur.edit_ended_at
                                     else [dates.edit_until])
        if not any(at is not None and at < keep for at in ends):
            return None
        promised = (dates.expires_at or 0.0 if cur.promised_until is None
                    else cur.promised_until)
        return {"promised_until": max(promised, keep),
                "updated_at": cur.updated_at}
    for job in store.list_by_owner(contract["user_id"], summary=True):
        if job.promised_until is None:
            # From before the storage rule: any write notes what it was
            # promised until then (jobs._note_storage).
            store.modify(job.id, lambda cur: {"updated_at": cur.updated_at})
        store.modify(job.id, lift)
    return contracts.contract_note(contract["subscription_id"],
                                   files_until=keep) is not None


# ── what the web app is told ─────────────────────────────────────────


def me_fields(user: User, ent: Entitlement | None) -> dict[str, Any]:
    """What GET /me says of orders and contracts while billing is on
    (design 13): legal_buttons, order, contract, documents, new_minutes.
    `order` isn't settled, or has just ended by itself (_lapsed).
    `ent`: the account's entitlement (None: nothing grants access)."""
    mine = contracts.orders_of(user.id)
    # (Paid, and it hasn't started: when new minutes come depends on that.)
    new = None if _changing(mine) else new_minutes(user.id, ent)
    return {
        "legal_buttons": any(o["kind"] == "new" for o in mine),
        "order": public(next((o for o in mine
                              if o["state"] in contracts.PENDING),
                             None) or _lapsed(mine)),
        "contract": _contract_view(user.id, mine),
        "documents": _documents(mine),
        "new_minutes": new,
    }


def _changing(mine: list[dict[str, Any]]) -> bool:
    """A bigger plan is paid and hasn't started. The plan before it isn't
    charged any more, unless the change is given back: what is paid next, and
    when, nobody can say until then."""
    return any(o["state"] == "paid" and o["kind"] == "upgrade" for o in mine)


def _documents(orders: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The contracts that can be had as a file, newest first."""
    return [{"order_id": o["id"], "label": contract_texts.order_label(o),
             "ordered_at": accounts.iso(o["ordered_at"])}
            for o in orders if _has_contract(o)]


def _contract_view(user_id: str, mine: list[dict[str, Any]]
                   ) -> dict[str, Any] | None:
    """The account's running contract, also one that waits for its notice
    (its order is "paid" then). None when there is none, or when its end
    has come."""
    contract, now = contracts.contract_of(user_id), time.time()
    if contract is None or (contract["ends_at"] or now + 1) <= now:
        return None
    founding = next((o for o in mine if o["id"] == contract["order_id"]), None)
    if founding is None:
        return None             # case order_lost: nothing true to show
    plan = contract["plan"] or founding["plan"]
    of_it = [o for o in mine
             if o["subscription_id"] == contract["subscription_id"]]
    sub = accounts.get_subscription(contract["subscription_id"]) or {}
    unpaid = contracts.overdue(contract, sub.get("status"), now)
    booked = next((o for o in of_it if o["state"] == "booked"), None)
    withdrawal, gone = _being_checked(contract, of_it)
    return {
        "order_id": founding["id"],
        "plan_order_id": contracts.in_force(contract, mine)["id"],
        "plan": plan, "plan_name": contract_texts.PLAN_NAMES[plan],
        "amount": (contract["amount"] if contract["amount"] is not None
                   else founding["amount"]),
        "currency": contract["currency"] or founding["currency"],
        "status": ("unpaid" if unpaid else
                   "ending" if contract["ends_at"] else "active"),
        "ordered_at": accounts.iso(founding["ordered_at"]),
        "active_at": accounts.iso(contract["active_at"]),
        "next_payment_at": (None if unpaid or _changing(of_it)
                            or accounts.ends_with_month(
            contract["ends_at"], contract["period_end"])
            else accounts.iso(contract["period_end"])),
        "ends_at": accounts.iso(contract["ends_at"]),
        "name": contract["buyer_name"],
        "email": contract["buyer_email"] or founding["email"],
        "change": booked and {
            "order_id": booked["id"], "plan": booked["plan"],
            "plan_name": contract_texts.PLAN_NAMES[booked["plan"]],
            "amount": booked["amount"],
            # None: the contract ends before.
            "starts_at": None if contracts.never_begins(
                booked, contract["ends_at"])
            else accounts.iso(booked["effective_at"]),
            "minutes": contract_texts.plan_minutes(booked["plan"])},
        "withdrawal": withdrawal,
        "withdraw": [w for w in map(_withdraw_view, of_it)
                     if w is not None and w["order_id"] not in gone],
        "documents": _documents(of_it),
    }


def _being_checked(contract: dict[str, Any], of_it: list[dict[str, Any]]
                   ) -> tuple[dict[str, Any] | None, set[str]]:
    """The withdrawal of a contract that the owner still has to look at, or
    of a change of it (`order_id` says which), as GET /me names it; and
    which of its orders `of_it` are withdrawn with that already. `ends`: the
    contract only ends because of this withdrawal, nobody has cancelled
    it."""
    sub_id = contract["subscription_id"]
    said = [d for d in contracts.declarations_of(contract["user_id"])
            if d["subscription_id"] == sub_id]
    waiting = [d for d in said if d["kind"] == "withdraw"
               and d["effect"] == "check" and d["handled_at"] is None]
    whole = [d for d in waiting if d["needs"] != "change_withdrawn"]
    if not waiting:
        return None, set()
    shown = (whole or waiting)[0]
    ends = any(sub_id in (d["numbers"] or {}).get("ended", ())
               for d in whole)
    cancelled = any(d["kind"] == "cancel" and d["received_at"]
                    >= shown["received_at"] for d in said)
    # Signed out anybody can declare it. Signed in it does more: that stays
    # open.
    sure = [d for d in waiting if d["via"] != "web"]
    gone = {o["id"] for o in of_it} if any(d in whole for d in sure) else {
        d["order_id"] for d in sure}
    return {"order_id": contract["order_id"] if whole else shown["order_id"],
            "received_at": accounts.iso(shown["received_at"]),
            "ends": ends and not cancelled}, gone


def last_day(order: dict[str, Any]) -> date | None:
    """The last day to withdraw an order, None while the 14 days
    haven't begun: the notice, or the start, is still to come."""
    moments = [order["ordered_at"], order["notice_at"]]
    if order["kind"] != "downgrade":
        moments.append(order["active_at"])
    return contract_math.last_withdraw_day(*moments)


def _withdraw_view(order: dict[str, Any]) -> dict[str, Any] | None:
    if order["state"] not in ("paid", "booked", "done"):
        return None
    until = last_day(order)
    if not contract_math.in_time(time.time(), until):
        return None
    return {"order_id": order["id"],
            "label": contract_texts.order_label(order),
            "until": until.isoformat() if until else None}


def new_minutes(user_id: str, ent: Entitlement | None
                ) -> dict[str, Any] | None:
    """When the account gets new minutes and how many; None when none come:
    after a cancellation, while a payment is open, in the beta's last
    month, for the owner. The same rule as accounts.renews_at, which the
    refusals' resets_at follows."""
    if ent is None:
        return None
    coming = accounts.renewals(ent)
    if not coming:
        return None
    at = min(coming.values())
    minutes = 0.0
    if coming.get("beta") == at and ent.beta is not None:
        minutes += ent.beta.minutes
    if coming.get("plan") == at and ent.plan:
        booked = (contracts.order_booked(user_id)
                  if ent.source == "subscription" else None)
        minutes += accounts.PLAN_MINUTES[booked["plan"] if booked
                                         else ent.plan]
    return {"at": accounts.iso(at),
            "minutes": int(minutes) if minutes == int(minutes) else minutes}


def config_fields() -> dict[str, Any]:
    """What GET /billing/config says while billing is on (design 13): sale,
    notes, operator, order_hours. On sale while at least one plan is;
    `reason` says why none is."""
    reason = sale_problem()
    if reason is None:
        problems = [billing.price_problem(p) for p in accounts.PLAN_ORDER]
        reason = None if None in problems else problems[0]
    me = operator_data.operator()
    return {
        "sale": {"open": reason is None, "reason": reason},
        "notes": contract_texts.price_page_notes(),
        "operator": {"name": me.name, "address": me.address,
                     "phone": me.phone, "hours": me.hours,
                     "email": me.email},
        "order_hours": int(contract_math.PAY_WINDOW_S // 3600),
    }


# ── deleting an account ──────────────────────────────────────────────


def delete_account(user_id: str) -> dict[str, Any]:
    """Delete an account (the owner, for somebody who asked): first nobody
    may be charged any more, then nobody can sign in with it any more
    (Clerk), then its address on the beta list and the data go. {done,
    subscriptions, projects, uploads, running}: how much went. `done`
    False: Cleo is still working on `running` projects; what can go has
    gone, the account itself waits, ask again when they are finished.

    What stays: orders, contracts, declarations, refunds, mails and
    documents, which prove the contract and are the tax office's, and the
    subscription's row, by which later events of Stripe's are recognised
    (billing: they never make the account anew).

    404 for an account we don't know; 409 not_deletable (_must_stay); 502
    while somebody else doesn't answer, and then nothing of ours is deleted
    yet: bad_gateway (Stripe), clerk_unavailable (`subscriptions`: how many
    have ended by then)."""
    from backend import main, prefs
    user = accounts.get_user(user_id)
    if user is None:
        raise contract_deps.refuse(404, "not_found")
    reason = _must_stay(user_id)
    if reason is not None:
        raise contract_deps.refuse(409, "not_deletable", reason=reason)
    # Asked before anything ends: a subscription can't be started again, and
    # with a wrong key it would end for nothing.
    if not identity.answers(user_id):
        raise contract_deps.refuse(502, "clerk_unavailable")
    ended = _end_everything(user_id)
    if not identity.delete_user(user_id):
        raise contract_deps.refuse(502, "clerk_unavailable",
                                   subscriptions=ended)
    _off_the_beta_list(user)
    media = main.delete_user_media(user_id)
    out = {"done": not media["running"], "subscriptions": ended,
           "projects": media["jobs"], "uploads": media["uploads"],
           "running": media["running"]}
    if out["done"]:
        prefs.delete(user_id)
        accounts.delete_user(user_id)
    print(f"[orders] account deleted: {out}", flush=True)
    return out


def _must_stay(user_id: str) -> str | None:
    """Why an account can't be deleted here: "owner", it is the owner's own;
    "test", the test sign-in made it (CLEO_AUTH_TEST, never in
    production). Clerk doesn't know that one, whose ids begin with "user_",
    and its next request would make it again."""
    from backend import access, auth
    if access.is_owner_id(user_id):
        return "owner"
    if auth.test_auth_enabled() and not user_id.startswith("user_"):
        return "test"
    return None


def _off_the_beta_list(user: dict[str, Any]) -> None:
    """The rows this account signed in with, and the one of its address
    unless another account uses it (two spellings of one Gmail mailbox).
    Deleted, not only marked as removed: they hold the address."""
    key = identity.normalize_email(user["email"])
    rows = [row["email_norm"] for row in accounts.beta_list()
            if row["user_id"] == user["id"] or (
                row["email_norm"] == key and (
                    row["user_id"] is None
                    or accounts.get_user(row["user_id"]) is None))]
    if rows:
        accounts.beta_remove(rows, forget=True)


def _never_used(order_id: str) -> None:
    """Paid in the very moment its account goes. Nobody was told of a running
    plan, and nobody will ever use it: everything goes back (the
    subscription ends right after this)."""
    order = contracts.order_get(order_id)
    if order is not None and order["invoice_id"] and order["paid_amount"]:
        accounts._tx(lambda conn: refunds.plan_tx(
            conn, order=order, amount=order["paid_amount"],
            reason="late_payment"))


def _end_everything(user_id: str) -> int:
    """No order of the account can be paid any more and no subscription
    runs: how many were ended."""
    from backend import plan_change
    try:
        pending = contracts.order_pending(user_id)
        if pending is not None and pending["state"] == "open":
            if pending["kind"] == "new":
                got = close(pending["id"], "cancelled")
                if got == "paid":
                    _never_used(pending["id"])
            else:
                contracts.order_move(pending["id"], "open", "closed",
                                     end_reason="cancelled",
                                     next_at=time.time())
                closed = contracts.order_get(pending["id"])
                assert closed is not None
                got = "closed" if plan_change.shut(closed) else "retry"
            # "paid" may only mean that Stripe said so: as long as we haven't
            # read which subscription it made, it would run on for an
            # account that is gone.
            settled = contracts.order_get(pending["id"]) or pending
            if got == "retry" or (pending["kind"] == "new"
                                  and not settled["session_over"]):
                raise contract_deps.refuse(502, "bad_gateway")
        ended = 0
        mode = accounts.test_mode()
        for sub in accounts.subscriptions_for(user_id):
            if (bool(sub.get("test_mode")) == mode
                    and str(sub["id"]).startswith("sub_")
                    and sub.get("status") != "expired"):
                billing.end_now(sub["id"], "account_deleted")
                ended += 1
        return ended
    except billing.BillingProviderError as e:
        print(f"[orders] an account isn't deleted yet: Stripe {e.status}",
              flush=True)
        raise contract_deps.refuse(502, "bad_gateway") from None


# ── log ──────────────────────────────────────────────────────────────


def _error(line: str) -> None:
    """Our own ids and codes; never an address, a text or a message of
    Stripe's."""
    print(f"[orders] {line}", flush=True)
    logging.getLogger("backend.orders").error(f"[orders] {line}")


def _reset_for_tests() -> None:
    with _asked_lock:
        _asked.clear()
        _heard.clear()
