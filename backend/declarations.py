"""Cancelling and withdrawing: what a customer declares, what follows from
it, and the list of what needs the owner's hand (design 8 and 16).

A declaration counts the moment it arrives. So it is stored with everything
that can be decided here in one transaction, before Stripe or the mail
service is asked for anything (declare); what they have to do follows
after the answer (apply) and is repeated by the minute loop until it is
done. A crash, an outage or a wrong setting can delay the rest, never lose
the declaration.

Both forms work without signing in (§ 312k, § 356a BGB). Signed out the
answer is the same whether or not we found a contract, and says so little
that nobody learns who is a customer.

What a declaration still has to do stands in its `numbers["todo"]`, a list
of steps that are taken off one by one (_step):

    ["shut", order]          an unpaid order was closed: nobody may be
                             able to pay it any more
    ["end", sub, at]         the subscription ends with the paid month
                             (at null) or with a later one
    ["stop", sub, since]     the paid month was over and the next one isn't
                             paid: the subscription ends now, the open
                             invoice goes, what was paid since goes back
    ["over", sub]            withdrawn: the subscription ends now
    ["renewals", sub, since] every month charged from `since` on goes back
    ["undo", order]          a booked smaller plan is taken back
    ["refund", refund]       the money may go (it waited for "over")

Logs name a declaration by our own id, never what was typed.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import threading
import time
import unicodedata
from dataclasses import asdict
from datetime import date, datetime, timezone
from functools import lru_cache
from typing import Any, Callable

from backend import (accounts, billing, contract_deps, contract_math,
                     contract_pdf, contracts, identity, lost_sign_ins,
                     mail_texts, mailer, operator_data, refunds)
from backend.auth import User

KINDS = ("cancel", "withdraw")
LANGS = ("de", "en")
CANCEL_TYPES = ("ordinary", "extraordinary")

# What the answer says will happen (`effect.code`); the texts are the web's
# and mail_texts'.
EFFECTS = (
    "order_over",     # an order nobody had paid: over, nothing is owed
    "ends",           # ends at ends_at, nothing more is charged
    "ends_latest",    # the same at the latest; the reason is looked at
    "refund",         # withdrawn: over now, `back` goes back
    "change_undone",  # a booked smaller plan withdrawn: the plan stays
    "check",          # we look at it and write
    "none",           # signed in, no contract
    "in_mail")        # signed out: always this one
# Why something is on the owner's list (declarations.needs; design 16).
NEEDS = (
    "signed_out", "late", "after_change", "several", "similar", "no_contract",
    "extraordinary", "change_withdrawn", "refund_failed", "stripe_failed",
    "mail_failed", "mail_held", "not_unlocked", "order_lost",
    "foreign_refund", "dispute_lost", "sign_in_gone", "outside_change",
    "charged_after_end", "invoice_open", "guard_stopped", "portal_open",
    "price_wrong", "stripe_broken")

NAME_MAX, REASON_MAX = 100, 1000
# The same declaration again within this time is the same one.
_TWIN_S = 600.0
# How long a declaration waits for a payment that may just have been made.
_SETTLE_S = 5.0
# After the first try, which comes with the answer; then hourly, for ever.
_REPEAT_S = (60.0, 120.0, 300.0, 900.0)
_ALARM_S = 3600.0
_NOTICE_EVERY_S = 600.0
_STRANGERS_EVERY_S = 6 * 3600.0


# ── the form ─────────────────────────────────────────────────────────


_TOKEN = re.compile(r"[A-Za-z0-9_-]{16,64}")


def read_form(kind: str, body: dict[str, Any], *, signed_in: bool = False
              ) -> dict[str, Any]:
    """A form as it was sent, checked and cleaned; 400 invalid_payload names
    the field. {name, email, lang, token, order, cancel_type, reason,
    wish}: `wish` a date from today on, wherever the person is, or None for
    "as soon as possible".

    Refused is only what the person can put right in the form. A missing
    token or an unknown language is our own page's mistake and must not
    keep anybody from cancelling. Signed in the name may be missing: the
    account says who it is, and the page then asks for none (ui-plan.md
    D)."""
    text = contract_deps.text_field
    email = mailer.address(body.get("email"))
    form: dict[str, Any] = {
        "name": text(body, "name", limit=NAME_MAX, required=not signed_in)}
    if email is None:
        raise contract_deps.bad_field("email")
    token, lang, order = (body.get(k) for k in ("token", "lang", "order"))
    form.update(
        email=email, lang=lang if lang in LANGS else "de",
        token=(token if isinstance(token, str) and _TOKEN.fullmatch(token)
               else None),
        order=order if isinstance(order, str) and order else None,
        cancel_type=None, reason=None, wish=None)
    if kind == "cancel":
        kind_of = body.get("type", "ordinary")
        if kind_of not in CANCEL_TYPES:
            raise contract_deps.bad_field("type", choices=list(CANCEL_TYPES))
        form["cancel_type"] = kind_of
        if kind_of == "extraordinary":
            form["reason"] = text(body, "reason", limit=REASON_MAX,
                                  lines=True)
        form["wish"] = _wish(body.get("end", "soon"))
    return form


def _wish(end: Any) -> date | None:
    if end in (None, "", "soon"):
        return None
    now = time.time()
    # (Their own today may be yesterday in Germany: that is as soon as
    # possible, too.)
    first, today = contract_math.earliest_today(now), contract_math.day_of(now)
    # Stripe takes no end further away than we can promise anything for.
    last = date(today.year + 5, today.month, min(today.day, 28))
    day = _date(end)
    if day is None or not first <= day <= last:
        raise contract_deps.bad_field("end", min=first.isoformat(),
                                      max=last.isoformat())
    return day


def _date(value: Any) -> date | None:
    if (not isinstance(value, str)
            or not re.fullmatch(r"\d{4}-\d\d-\d\d", value)):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def received_on(value: Any) -> float:
    """The day a letter or a mail arrived (the dashboard's /enter): that
    day's noon, or now for today. 400 for a day to come, or one more than
    a year ago (a typing mistake)."""
    day, now = _date(value), time.time()
    today = contract_math.day_of(now)
    if day is None or not 0 <= (today - day).days <= 366:
        raise contract_deps.bad_field("received_on")
    return (now if day == today else datetime(
        day.year, day.month, day.day, 12, tzinfo=timezone.utc).timestamp())


# ── declaring ────────────────────────────────────────────────────────


def declare(kind: str, form: dict[str, Any], user: User | None, *,
            via: str = "web", received_at: float | None = None,
            about: str | None = None,
            also: Callable[[Any], Any] | None = None) -> dict[str, Any]:
    """Store a declaration and decide it. `via`: "account" (signed in),
    "web" (signed out), "owner" (came by letter, e-mail or through Link's
    support and is entered on the dashboard: with the day it arrived).
    The answer of design 11.1, with `id` for the caller to apply(). A
    typed address that has had too many receipts today
    (contract_deps.receipt_allowed) gets none, and the owner sees it
    (mail_held); the declaration counts all the same. `about`: the account
    it is about, whatever address was typed, because the owner said so
    (_assign); `also`: done with it, in the same transaction."""
    now = time.time()
    received = now if received_at is None else received_at
    typed = identity.normalize_email(form["email"]) or form["email"]
    if user is not None and _somebody_else(user.id, typed):
        user, via = None, "web"
    if about is not None:
        users, settled = [about], _settle(about)
    elif user is not None:
        users, settled = [user.id], _settle(user.id)
    else:
        users, settled = _users_with(form["email"], typed), False
    own = _own_addresses(users)
    who = (f"for:{about}" if about else f"user:{user.id}" if user
           else f"decl:{typed}")
    key = _dedupe_key(kind, form, who)

    def _do(conn: Any) -> dict[str, Any]:
        if also is not None:
            also(conn)
        if user is None:
            accounts._xact_lock(conn, who)
        for uid in sorted(users):
            contracts.lock_tx(conn, user_id=uid)
        twin = _twin(conn, kind, form, key, who, users, received)
        if twin is not None:
            return twin
        case = _Case(conn, kind, form, who, users, received, now, settled,
                     trusted=via != "web")
        got = case.decide()
        row, _ = contracts.declaration_add_tx(conn, {
            "id": case.id, "kind": kind, "via": via, "received_at": received,
            "name": form["name"] or None, "email": form["email"],
            "lang": form["lang"], "cancel_type": form["cancel_type"],
            "reason": form["reason"],
            "wish_day": form["wish"].isoformat() if form["wish"] else None,
            "dedupe_key": key,
            # The first try comes right after the answer; the loop only if
            # that one was lost.
            "next_at": now + _REPEAT_S[0], "updated_at": now, **got})
        return _receipts(conn, row, typed, own, stranger=not users or (
            user is not None and not _theirs(conn, user.id, typed)))
    decl = accounts._tx(_do)
    return _answer(decl)


def _somebody_else(user_id: str, typed: str) -> bool:
    """Signed in with an account that never ordered, and the address of
    another one typed: the contract is probably that one's. It counts as
    declared without signing in, answer included, whether or not there is
    such a contract."""
    if contracts.orders_of(user_id) or contracts.contracts_of(user_id):
        return False
    return typed not in {identity.normalize_email(a)
                         for a in _own_addresses([user_id]).values()}


def _theirs(conn: Any, user_id: str, typed: str) -> bool:
    """Is a typed address one this account goes by: its own, or one it
    ordered or paid with?"""
    known = {identity.normalize_email(a)
             for a in _own_addresses([user_id]).values()}
    known |= {o["email_norm"] for o in contracts.orders_of(user_id, conn)}
    known |= {c["email_norm"] for c in contracts.contracts_of(user_id, conn)}
    return typed in known


def _settle(user_id: str) -> bool:
    """A payment made a second ago counts: read once at Stripe the order
    that isn't settled, and whether the month after one that is over has
    been paid. Not longer than a few seconds, and never a reason to
    refuse: what comes later is given back (orders.shut, the step
    "stop"). True when nothing is in doubt about the order."""
    from backend import orders, plan_change
    order = contracts.order_pending(user_id)
    waits = order is not None and order["state"] == "open"
    over = [c["subscription_id"] for c in contracts.contracts_of(user_id)
            if c["ended_at"] is None and c["ends_at"] is None
            and c["period_end"] and c["period_end"] <= time.time()]
    if not waits and not over:
        return True
    ok: list[bool] = []

    def look() -> None:
        if waits:
            (orders.sync if order["kind"] == "new"
             else plan_change.settle)(order["id"])
            ok.append(True)
        for sub_id in over:
            billing.refresh_period(sub_id, timeout=_SETTLE_S)
    thread = threading.Thread(
        target=lambda: billing._guarded("settle", look), daemon=True)
    thread.start()
    thread.join(_SETTLE_S)
    return bool(ok) or not waits


def _users_with(email: str, typed: str) -> list[str]:
    """The accounts a declaration made without signing in can be about: by
    their own address, by the one they ordered with, by the one they gave
    Stripe."""
    found = {o["user_id"] for o in contracts.orders_by_email(typed)}
    found |= {c["user_id"] for c in contracts.contracts_by_email(typed)}
    for address in {email, typed}:
        found |= {u["id"] for u in accounts.users_by_email(address)
                  if _may_be_theirs(u)}
    return sorted(found)


# How long after its end a contract can still be withdrawn in time, with
# some to spare; and how many a hint names.
_STILL_S = 30 * 86400.0
_SIMILAR_MAX = 10


def _similar(conn: Any, kind: str, form: dict[str, Any], received: float
             ) -> list[str]:
    """The contracts (their founding orders) that a declaration may be about
    although its address fits none: bought with the same address but for
    its "+…", or by somebody of that name. Whoever bought with a hidden or
    a tagged address and declares with their own one would go on paying
    until they answer our mail. A hint for the owner: nothing is decided by
    it, and nobody else learns of it."""
    typed = identity.untagged(identity.normalize_email(form["email"]) or "")
    name, near, named = _words(form["name"]), [], []
    for c in contracts.buyers(received - _STILL_S, conn):
        known = {c["email_norm"], c["ordered_with"],
                 identity.normalize_email(c["account"])} - {None}
        if typed in map(identity.untagged, known):
            near.append(c)
        elif name and name == _words(c["buyer_name"]):
            named.append(c)
    return [c["order_id"] for c in near + named
            if _open_to(kind, c, received, conn)][:_SIMILAR_MAX]


def _words(name: str | None) -> list[str]:
    """A name to compare: "Beispiel, Lena" is "lena  beispiel"."""
    return sorted(re.findall(r"\w+", unicodedata.normalize(
        "NFKC", name or "").casefold()))


def _open_to(kind: str, contract: dict[str, Any], received: float,
             conn: Any = None) -> bool:
    """Would a declaration still change something about a contract? One that
    runs on would end; one that ends anyway or has ended can be withdrawn,
    in time."""
    if contract["ended_at"] is None and contract["ends_at"] is None:
        return True
    order = contracts.order_get(contract["order_id"], conn)
    return (kind == "withdraw" and _can_undo(order)
            and _in_time(order, received))


def _may_be_theirs(user: dict[str, Any]) -> bool:
    """An account's address, unless Clerk says nobody proved it is theirs."""
    return user.get("email_verified") in (None, 1, True)


def _own_addresses(users: list[str]) -> dict[str, str]:
    """Where a stranger's declaration is noticed: each account's own
    address, else (none, or not a verified one) the one it ordered
    with."""
    out = {}
    for uid in users:
        user = accounts.get_user(uid) or {}
        orders = contracts.orders_of(uid)
        address = (mailer.address(user.get("email") or "")
                   if _may_be_theirs(user) else None) or (
            orders[0]["email"] if orders else None)
        if address:
            out[uid] = address
    return out


def _dedupe_key(kind: str, form: dict[str, Any], who: str) -> str:
    """The page's token with everything it was sent with: a second tap is
    the same declaration, a corrected form another one."""
    content = json.dumps([who, form["token"] or secrets.token_hex(16),
                          form["order"], _content(form)], ensure_ascii=False)
    return f"{kind}:{hashlib.sha256(content.encode()).hexdigest()}"


def _content(form: dict[str, Any]) -> list[Any]:
    wish = form["wish"]
    return [form["name"] or None, form["email"], form["cancel_type"],
            form["reason"], wish.isoformat() if wish else None]


def _twin(conn: Any, kind: str, form: dict[str, Any], key: str, who: str,
          users: list[str], received: float) -> dict[str, Any] | None:
    """The declaration this one repeats: with the same token, or word for
    word the same within ten minutes. Not if there is something new to
    end since: a cancellation taken back in the portal, a new order."""
    known = contracts.declaration_by_key(key, conn)
    if known is not None:
        return known
    for old in contracts.declarations_since(kind, form["email"],
                                            received - _TWIN_S, conn):
        numbers = old["numbers"] or {}
        if ([old["name"], old["email"], old["cancel_type"], old["reason"],
             old["wish_day"]] != _content(form)
                or numbers.get("who") != _who_mark(who)
                or numbers.get("asked") != form["order"]
                or old["received_at"] > received):
            continue
        for uid in users:
            for o in contracts.orders_of(uid, conn):
                if o["state"] == "closed":
                    continue
                if (o["ordered_at"] > old["received_at"]
                        or (kind == "cancel" and o["state"] == "open"
                            and not o["subscription_id"])):
                    return None
            for c in contracts.contracts_of(uid, conn):
                if c["ended_at"] is None and c["ends_at"] is None and (
                        kind == "cancel" or old["ends_at"]):
                    return None
        return old
    return None


def _who_mark(who: str) -> str:
    return hashlib.sha256(who.encode()).hexdigest()[:16]


class _Case:
    """One declaration being decided inside its transaction: the tables of
    design 8.2 and 8.3. decide() does what can be done here and gives the
    fields of its row."""

    def __init__(self, conn: Any, kind: str, form: dict[str, Any], who: str,
                 users: list[str], received: float, now: float,
                 settled: bool, trusted: bool) -> None:
        self.conn, self.kind, self.form = conn, kind, form
        self.signed_in = who.startswith("user:")
        self.received, self.now, self.settled = received, now, settled
        # Signed in, or entered by the owner. Whoever isn't can end nothing
        # that can't be taken back.
        self.trusted = trusted
        self.id = contracts.new_id("d")
        self.orders = [o for u in users for o in contracts.orders_of(u, conn)]
        self.orders.sort(key=lambda o: -o["ordered_at"])
        # In the order of their locks.
        self.contracts = sorted(
            (c for u in users for c in contracts.contracts_of(u, conn)),
            key=lambda c: c["subscription_id"])
        self.running = [c for c in self.contracts
                        if self._over_since(c) is None]
        self.users = users
        self.todo: list[list[Any]] = []
        self.numbers: dict[str, Any] = {"who": _who_mark(who),
                                        "asked": form["order"]}
        self.fields: dict[str, Any] = {
            "effect": "none", "needs": None, "ends_at": None,
            "user_id": users[0] if len(users) == 1 else None}

    def decide(self) -> dict[str, Any]:
        if self.kind == "cancel":
            self._cancel()
        elif self.signed_in:
            self._withdraw()
        else:
            self._withdraw_unknown()
        return {**self.fields, "numbers": {**self.numbers,
                                           "todo": self.todo}}

    def _over_since(self, contract: dict[str, Any]) -> float | None:
        """When a contract ended, also if Stripe hasn't said so yet."""
        ends = contract["ends_at"]
        return contract["ended_at"] or (
            ends if ends and ends <= self.now else None)

    # ── what both do ──

    def _say(self, effect: str, needs: str | None = None, **fields: Any
             ) -> None:
        self.fields.update(effect=effect, needs=needs, **fields)

    def _about(self, order: dict[str, Any] | None,
               contract: dict[str, Any] | None = None) -> None:
        self.fields.update(
            order_id=order["id"] if order else None,
            user_id=(contract or order or {}).get("user_id")
            or self.fields["user_id"],
            subscription_id=(contract["subscription_id"] if contract
                             else order["subscription_id"] if order
                             else None))

    def _order(self, order_id: str | None) -> dict[str, Any] | None:
        return next((o for o in self.orders if o["id"] == order_id), None)

    def _founding(self, contract: dict[str, Any]) -> dict[str, Any] | None:
        return self._order(contract["order_id"])

    def _unpaid_orders(self) -> list[dict[str, Any]]:
        """Clicks that nobody paid as far as we know."""
        running = {c["subscription_id"] for c in self.running}
        return [o for o in self.orders if o["state"] == "open"
                and o["kind"] == "new"
                and o["subscription_id"] not in running]

    def _close(self, order: dict[str, Any], reason: str) -> None:
        """End an order that waits for its payment. The loop makes sure as
        well that nobody can pay it (contracts.orders_due)."""
        if contracts.order_move(order["id"], "open", "closed", conn=self.conn,
                                ended_at=self.now, end_reason=reason,
                                next_at=self.now) is not None:
            self.todo.append(["shut", order["id"]])

    def _month(self, contract: dict[str, Any]) -> tuple[float, float, bool]:
        """Start and end of the last month that was paid as far as we know,
        and whether it still runs. False: it is over, and the next one's
        payment failed, waits (Stripe leaves a renewal's invoice alone for
        about an hour before it charges it, docs.stripe.com/billing/
        invoices/subscription) or we haven't heard of it."""
        sub_id = contract["subscription_id"]
        sub = self._sub(sub_id)
        status = sub.get("status")
        start = contract["period_start"] or contract["created_at"]
        end = contract["period_end"] or accounts.add_months(start, 1)
        for o in self.orders:       # paid, but its month starts with the mail
            if (o["subscription_id"] == sub_id and o["kind"] == "upgrade"
                    and o["state"] == "paid" and o["effective_at"]):
                start = o["effective_at"]
                end = accounts.add_months(start, 1)
        day = contract_math.day_of
        first = contract["period_start"] or 0
        by_change = any(
            o["kind"] == "upgrade" and o["subscription_id"] == sub_id
            and abs((o[at] or 0) - first) < 86400
            for o in self.orders for at in ("effective_at", "ended_at"))
        if (day(self.received) < day(first) and not by_change
                and first > contract["created_at"] + 86400):
            # A letter from before the renewal: the month that ran then.
            # (A month that began with a change of plan was ordered after
            # it.)
            return accounts.add_months(first, -1), first, True
        if (end <= self.received
                or contracts.overdue(contract, status, self.received)):
            return start, end, False
        renews = accounts.parse_ts(sub.get("renews_at"))
        if renews and renews > end + 1 and status not in contracts.UNPAID:
            start, end = end, renews        # a change we haven't heard of
        return start, end, True

    def _end_with_month(self, contract: dict[str, Any],
                        wish: date | None = None) -> float:
        """The contract ends with its paid month, or with the first one on or
        after `wish`. When the running one isn't paid it ends now, and
        nobody pays for it any more; declared signed out it only doesn't
        renew: ending it now can't be taken back, and anybody can type an
        address. The owner does that then (needs "signed_out"). When it
        ends."""
        sub_id = contract["subscription_id"]
        start, end, paid = self._month(contract)
        ends = contract_math.month_end(start, end, wish, self._anchor(sub_id))
        later = ends > end + 1
        if not paid and not later:
            if self.trusted:
                contracts.ending_tx(self.conn, sub_id, self.received)
                self.todo.append(["stop", sub_id, end])
                self.numbers["unpaid" if self._status(sub_id)
                             in contracts.UNPAID else "month_over"] = True
                return self.received
            self.numbers.update(open_month=True, since={
                **self.numbers.get("since", {}), sub_id: end})
            ends = self._month_that_runs(sub_id, start, end)
        before = contract["ends_at"]
        contracts.ending_tx(self.conn, sub_id, ends)
        if before is not None and before <= ends:
            # Ending already, and not later: that stays, whoever set it.
            return before
        self.todo.append(["end", sub_id, ends if later else None])
        self.numbers["ended"] = [*self.numbers.get("ended", []), sub_id]
        self.numbers["later"] = later or bool(self.numbers.get("later"))
        if ends <= self.now:
            self.numbers.update(over=True, second_month=True)
        return ends

    def _month_that_runs(self, sub_id: str, start: float, end: float
                         ) -> float:
        """The end of the month after the paid one, at Stripe the running
        one already."""
        anchor, n = self._anchor(sub_id) or start, 0
        while end <= self.received:
            n += 1
            end = max(end, accounts.add_months(anchor, n))
        return end

    def _sub(self, sub_id: str) -> dict[str, Any]:
        got = self.conn.execute("SELECT * FROM subscriptions WHERE id = ?",
                                (sub_id,)).fetchone()
        return dict(got) if got is not None else {}

    def _status(self, sub_id: str) -> str | None:
        return self._sub(sub_id).get("status")

    def _anchor(self, sub_id: str) -> float | None:
        return _anchor(self._sub(sub_id))

    def _nothing_runs(self) -> None:
        """No contract and no order: say what became of the last one, or
        that we don't know any."""
        last = max(self.contracts, key=lambda c: self._over_since(c) or 0,
                   default=None)
        order = self._founding(last) if last else None
        if last is not None and self.kind == "cancel":
            self._about(order, last)
            self.numbers["over"] = True
            self._say("ends", ends_at=self._over_since(last))
        elif last is None and self.orders:
            newest = self.orders[0]
            self._about(newest)
            self.numbers["unsure"] = _maybe_paid(newest)
            self._say("order_over")
        else:
            self._nobody()

    def _nobody(self) -> None:
        """Fits no contract we know; but whose it may be, the owner hears."""
        found = _similar(self.conn, self.kind, self.form, self.received)
        if found:
            self.numbers["similar"] = found
        self._say("none", "similar" if found else "no_contract")

    # ── cancelling (design 8.2) ──

    def _cancel(self) -> None:
        for order in self._unpaid_orders():
            self._about(order)
            self._close(order, "cancelled")
            self.numbers["unsure"] = not self.settled
            self._say("order_over")
        if not self.running:
            if self.fields["effect"] == "none":
                self._nothing_runs()
            return
        special = self.form["cancel_type"] == "extraordinary"
        # For good cause nothing more is charged, whatever day was wished:
        # it ends with the paid month, or earlier once the owner has looked
        # at the reason (ui-plan.md D). The day stays with what was
        # declared.
        wish = None if special else self.form["wish"]
        ends = [(self._end_with_month(c, wish), c) for c in self.running]
        ends_at, contract = ends[0]
        self._about(contracts.in_force(contract, self.orders), contract)
        ended = self.numbers.get("unpaid") or self.numbers.get("month_over")
        self._say("ends_latest" if special and not ended else "ends",
                  "extraordinary" if special else "signed_out"
                  if self.numbers.get("open_month") else None,
                  ends_at=ends_at)
        # A change that waits for the bank isn't wanted any more; a booked
        # smaller plan that would begin after the end never does.
        drops = []
        for o in self.orders:
            if o["kind"] == "upgrade" and o["state"] == "open":
                self._close(o, "cancelled")
                drops.append(o["plan"])
            elif (o["state"] == "booked"
                    and contracts.never_begins(o, ends_at)):
                drops.append(o["plan"])
        self.numbers["drops"] = drops
        from backend import orders
        by = orders.start_by(self._founding(contract))
        if by is not None:
            # Paid, and nothing of it can be used yet: until then it starts,
            # or everything goes back.
            self.numbers["start_by"] = by
        if len(self.running) > 1:
            self.numbers["several"] = True
            self.fields["needs"] = "several"

    # ── withdrawing (design 8.3) ──

    def _withdraw_unknown(self) -> None:
        """Signed out: an unpaid order is over; a contract ends with its paid
        month at the latest and the owner looks at it, or a stranger could
        take somebody's plan away with a name and an address."""
        for order in self._unpaid_orders():
            self._about(order)
            self._close(order, "withdrawn")
            self.numbers["unsure"] = True
            self._say("order_over")
        if not self.running:
            if self.fields["effect"] != "none":
                return
            self._nothing_runs()
            if self.contracts:
                # One that is over already can still be withdrawn in time.
                last = max(self.contracts,
                           key=lambda c: self._over_since(c) or 0)
                self._about(self._founding(last), last)
                self.numbers["over"] = True
                self._say("check", "signed_out")
            return
        ends = [self._end_with_month(c) for c in self.running]
        first = self.running[0]
        self._about(contracts.in_force(first, self.orders), first)
        self._say("check", "signed_out", ends_at=ends[0])
        if len(self.running) > 1:
            self.numbers["several"] = True
            self.fields["needs"] = "several"

    def _withdraw(self) -> None:
        live = [o for o in self.orders if o["state"] != "closed"]
        if self.form["order"]:
            order = self._order(self.form["order"])
            if order is None:
                # The page names one of the account's own orders. Refused
                # aloud: guessing could end another contract.
                raise contract_deps.bad_field("order")
        else:
            order = next((o for o in live if _in_time(o, self.received)),
                         live[0] if live else None)
        if order is None:
            order = self.orders[0] if self.orders else None
        if order is None:
            # A contract whose order we lost, or nothing at all.
            if self.running:
                self._about(None, self.running[0])
                self._say("check", "order_lost", ends_at=self._end_with_month(
                    self.running[0]))
            else:
                self._nobody()
            return
        contract = next((c for c in self.contracts if c["subscription_id"]
                         == order["subscription_id"]), None)
        self._about(order, contract)
        if order["state"] == "closed":
            self._again(order)
        elif order["kind"] == "downgrade" and order["state"] != "done":
            # Nothing of it has begun, so taking it back costs nobody
            # anything, however late.
            if order["state"] == "booked":
                self.todo.append(["undo", order["id"]])
            else:
                self._close(order, "withdrawn")
            # (The plan stays, but not for longer than it would have.)
            self._say("change_undone",
                      ends_at=contract["ends_at"] if contract else None)
        elif order["state"] == "open" and contract is None or (
                order["state"] == "open" and order["kind"] == "upgrade"):
            self._close(order, "withdrawn")
            self.numbers["unsure"] = not self.settled
            self._say("order_over")
        elif not _in_time(order, self.received) or contract is None:
            self._look(contract, "late" if contract else "order_lost")
        elif order["kind"] != "new":
            # The old plan has to come back: by hand at first (decisions
            # 2.1). Until then the new one goes on.
            self._say("check", "change_withdrawn")
        elif contracts.has_changed(order["subscription_id"], self.orders):
            self._look(contract, "after_change")
        else:
            self._undo_contract(order, contract)

    def _look(self, contract: dict[str, Any] | None, needs: str) -> None:
        ends = None
        if contract is not None and contract in self.running:
            ends = self._end_with_month(contract)
        else:
            self.numbers["over"] = True
        self._say("check", needs, ends_at=ends)

    def _again(self, order: dict[str, Any]) -> None:
        """An order that is over already: say what became of it."""
        first = next((d for d in contracts.declarations_of(
            order["user_id"], self.conn) if d["order_id"] == order["id"]
            and d["kind"] == "withdraw" and d["effect"] == "refund"), None)
        if first is not None:
            kept = first["numbers"] or {}
            self.numbers.update({k: v for k, v in kept.items() if k not in
                                 ("who", "asked", "todo", "mails", "held")})
            self._say("refund", refund_id=first["refund_id"])
        elif order["paid_at"] is None:
            self.numbers["unsure"] = _maybe_paid(order)
            self._say("order_over")
        else:                                 # e.g. Link gave it all back
            self.numbers["over"] = True
            self._say("check", "late")

    def _undo_contract(self, order: dict[str, Any], contract: dict[str, Any]
                       ) -> None:
        self.fields.update(undo_contract_tx(
            self.conn, self.id, order, contract, received=self.received,
            now=self.now, todo=self.todo, numbers=self.numbers))


def _maybe_paid(order: dict[str, Any]) -> bool:
    """Can somebody have paid a closed order after all?"""
    return not order["session_over"] or bool(order["paid_at"]
                                             or order["paid_amount"])


def _anchor(sub: dict[str, Any]) -> float | None:
    """Stripe's billing_cycle_anchor of a stored subscription (as
    billing.cycle_anchor, from a row that was read here)."""
    try:
        return accounts.parse_ts(json.loads(sub.get("raw_json") or "{}").get(
            "billing_cycle_anchor"))
    except (ValueError, AttributeError):
        return None


def _in_time(order: dict[str, Any], received: float) -> bool:
    from backend import orders
    return contract_math.in_time(received, orders.last_day(order))


def settlement(order: dict[str, Any], contract: dict[str, Any],
               received: float) -> contract_math.Settlement:
    """What withdrawing a contract comes to: counted in its first month,
    from the day the plan started to the withdrawal, or to its end if
    that came first. A share is only kept with the tick "Sofort starten"
    and the notice (decisions.md L5)."""
    paid = order["paid_amount"] if order["paid_amount"] is not None else (
        order["due"])
    began = order["paid_at"] or order["ordered_at"]
    start, end = contract["period_start"], contract["period_end"]
    if not start or not end or abs(start - began) > 2 * contract_math.DAY_S:
        # Renewed or changed since: its own first month.
        start, end = began, accounts.add_months(began, 1)
    return contract_math.withdrawal(
        paid=paid, price=order["amount"], active_at=order["active_at"],
        received_at=min(received, contract["ended_at"] or received),
        period_start=start, period_end=end, may_keep=_may_keep(order))


def _may_keep(order: dict[str, Any]) -> bool:
    return bool((order["ticks"] or {}).get("start_now")
                and order["notice_at"])


def _renewed(order: dict[str, Any], contract: dict[str, Any]) -> bool:
    """Has a month after an order's own been paid?"""
    return (contract["period_start"] or 0) > (
        order["ordered_at"] + 25 * contract_math.DAY_S)


def money_back(order: dict[str, Any], contract: dict[str, Any],
               orders: list[dict[str, Any]], received: float
               ) -> tuple[contract_math.Settlement,
                          list[tuple[dict[str, Any], int]]]:
    """What withdrawing a whole contract comes to, and from which orders'
    payments it goes back. After changes to a bigger plan: everything
    that was paid, less each plan's share for its own days; the newest
    payment goes back first."""
    until = min(received, contract["ended_at"] or received)
    chain = sorted((o for o in orders if o["kind"] != "downgrade"
                    and o["subscription_id"] == contract["subscription_id"]
                    and (o["active_at"] or o["state"] in ("paid", "done"))),
                   key=lambda o: o["ordered_at"])
    if len(chain) < 2:
        money = settlement(order, contract, received)
        return money, [(order, money.back)]
    # Each day belongs to the plan that ran on it: a change takes its days
    # from the one before, and gives the rest back when it is undone.
    days_of = {o["id"]: 0 for o in chain}
    for n, o in enumerate(chain):
        if o["active_at"] is None or o["active_at"] > until:
            continue
        span = contract_math.days_between(
            o["active_at"], min(until, o["ended_at"] or until))
        days_of[o["id"]] += span
        before = next((b for b in reversed(chain[:n]) if b["active_at"] and
                       (b["ended_at"] or until) > o["active_at"]), None)
        if before is not None:
            days_of[before["id"]] -= span
    # What a withdrawn change kept was settled with it.
    chain = [o for o in chain if o["state"] in ("paid", "done")
             and o["paid_amount"] and o["invoice_id"]]
    kept = days = of = 0
    for o in chain:
        began = o["active_at"] or o["ordered_at"]
        of = contract_math.month_days(began, accounts.add_months(began, 1))
        used = min(max(0, days_of[o["id"]]), of)
        days += used
        if _may_keep(o):
            kept += contract_math.share_cents(o["amount"], used, of)
    paid = sum(o["paid_amount"] for o in chain)
    kept = min(kept, paid)
    back, parts = paid - kept, []
    for o in reversed(chain):
        part = min(back, o["paid_amount"])
        parts.append((o, part))
        back -= part
    return contract_math.Settlement(
        paid=paid, price=chain[-1]["amount"], kept=kept, back=paid - kept,
        days=days, month_days=of), parts


def undo_contract_tx(conn: Any, decl_id: str, order: dict[str, Any],
                     contract: dict[str, Any], *, received: float, now: float,
                     todo: list[list[Any]], numbers: dict[str, Any]
                     ) -> dict[str, Any]:
    """A contract is withdrawn: it grants nothing from now on, its refund is
    written down and waits for the subscription's end. Adds the steps and
    the numbers; the fields of the declaration."""
    sub_id = contract["subscription_id"]
    orders = contracts.orders_of(order["user_id"], conn)
    money, parts = money_back(order, contract, orders, received)
    if contracts.end_tx(conn, sub_id, at=now, reason="withdrawn") is None:
        # Over already: its orders are what is left to close.
        for o in orders:
            if o["subscription_id"] == sub_id:
                contracts.order_move(
                    o["id"], ("paid", "done"), "closed", conn=conn,
                    ended_at=now, end_reason="withdrawn")
    todo.append(["over", sub_id])
    # An order Stripe has the money of and we don't know it yet is shut:
    # that gives everything back.
    todo.extend(["shut", o["id"]] for o in orders if o["state"] == "open")
    planned = [refunds.plan_tx(
        conn, order=o, amount=part, reason="withdrawal",
        declaration_id=decl_id, wait=True) for o, part in parts
        if o["invoice_id"]]
    sent = [r["id"] for r in planned if r is not None]
    todo.extend(["refund", r] for r in sent)
    for o in orders:        # what never started needn't any more
        contracts.case_settled("not_unlocked", o["id"], conn=conn)
    if _renewed(order, contract) and _in_time(order, received):
        # Paid again before the withdrawal, which only a notice that came
        # weeks late allows: that month goes back whole.
        todo.append(["renewals", sub_id, accounts.add_months(
            order["paid_at"] or order["ordered_at"], 1)])
        numbers["second_month"] = True
    numbers.update(asdict(money), currency=order["paid_currency"]
                   or order["currency"], several_plans=len(parts) > 1)
    return {"effect": "refund", "needs": None, "ends_at": now,
            "refund_id": sent[0] if sent else None}


# ── the receipts ─────────────────────────────────────────────────────

_MAIL = {"cancel": "cancellation", "withdraw": "withdrawal"}


def _receipts(conn: Any, decl: dict[str, Any], typed: str,
              own: dict[str, str], stranger: bool) -> dict[str, Any]:
    """Queue the receipt to the typed address and, when that isn't the
    account's own, one there too; and note how the declaration names its
    contract. `stranger`: the typed address fits nobody we know."""
    order = contracts.order_get(decl["order_id"], conn)
    contract = contracts.contract_get(decl["subscription_id"], conn)
    write = getattr(mail_texts, _MAIL[decl["kind"]])
    to = [(decl["email"], False)]
    seen = {typed}
    for address in own.values():
        norm = identity.normalize_email(address)
        if norm not in seen:
            seen.add(norm)
            to.append((address, True))
    mails, held = [], False
    for n, (address, copy) in enumerate(to):
        unknown = stranger and not copy and decl["via"] != "owner"
        if not contract_deps.receipt_allowed(
                identity.normalize_email(address) or address,
                stranger=unknown):
            held = True
            continue
        mails.append(mailer.enqueue_tx(
            conn, _MAIL[decl["kind"]], address,
            write(decl, order, contract, copy=copy, stranger=unknown),
            key=f"{decl['kind']}:{decl['id']}" + (f":copy{n}" if copy
                                                  else ""),
            user_id=decl["user_id"], order_id=decl["order_id"],
            declaration_id=decl["id"])["id"])
    if held:
        # Once a day for an address, and once for all that fit nobody, or
        # this were the way to flood the list.
        day = contract_math.day_of(decl["received_at"])
        contracts.case_add(
            "mail_held", conn=conn,
            key=f"{'strangers' if stranger else _who_mark(typed)}:{day}",
            user_id=decl["user_id"], order_id=decl["order_id"],
            subscription_id=decl["subscription_id"],
            numbers={"declaration_id": decl["id"]})
    signed_in = decl["via"] == "account"
    got = contracts.declaration_note(
        decl["id"], conn=conn,
        label=mail_texts.label(order if signed_in else None, decl["lang"]),
        numbers={**decl["numbers"], "mails": mails, "held": held})
    assert got is not None
    return got


def _answer(decl: dict[str, Any]) -> dict[str, Any]:
    """Design 11.1. Signed out nothing of what we found."""
    n = decl["numbers"] or {}
    effect: dict[str, Any] = dict.fromkeys((
        "ends_at", "back", "kept", "price", "days", "month_days",
        "currency", "later", "unsure", "start_by"))
    if decl["via"] == "web":
        effect["code"] = "in_mail"
    else:
        effect.update({k: n.get(k) for k in effect if k in n},
                      code=decl["effect"],
                      ends_at=accounts.iso(decl["ends_at"]),
                      start_by=accounts.iso(n.get("start_by")))
    return {
        "id": decl["id"], "kind": decl["kind"],
        "received_at": accounts.iso(decl["received_at"]),
        "receipt": _receipt_token(decl["id"]),
        "declared": {
            "name": decl["name"], "email": decl["email"],
            "contract": decl["label"], "type": decl["cancel_type"],
            "reason": decl["reason"],
            "end": (decl["wish_day"] or "soon") if decl["kind"] == "cancel"
            else None},
        "effect": effect}


def _receipt_token(decl_id: str) -> str:
    key = accounts.meta_get_or_create("receipt_secret",
                                      lambda: secrets.token_hex(32))
    mark = hmac.new(key.encode(), decl_id.encode(), hashlib.sha256)
    return f"{decl_id}.{mark.hexdigest()[:40]}"


@lru_cache(maxsize=128)
def _receipt_file(title: str, blocks: tuple[tuple[str, ...], ...], lang: str,
                  who: str) -> bytes:
    """Made once, however often it is opened. `who` is in the file, so it is
    part of the key."""
    return contract_pdf.render(title, blocks, lang=lang)


def receipt(token: Any) -> dict[str, Any]:
    """GET /contract/receipt: {filename, content} of the PDF about one
    declaration: what was typed, date and time, nothing we know beyond
    that. `token`: from declare()'s answer (the declaration's id and an
    HMAC). 404 not_found for any other."""
    text = token if isinstance(token, str) and len(token) < 100 else ""
    decl_id = text.partition(".")[0]
    decl = contracts.declaration_get(decl_id) if (
        re.fullmatch(r"d_[0-9a-f]{20}", decl_id)
        and hmac.compare_digest(text.encode(), _receipt_token(decl_id
                                                              ).encode())
        ) else None
    if decl is None or decl["kind"] not in KINDS:
        raise contract_deps.refuse(404, "not_found")
    title, blocks = mail_texts.receipt(decl)
    names = {("cancel", "de"): "Kuendigung", ("cancel", "en"): "Cancellation",
             ("withdraw", "de"): "Widerruf",
             ("withdraw", "en"): "Withdrawal"}
    day = contract_math.day_of(decl["received_at"]).isoformat()
    return {"filename": f"CleoCuts-{names[decl['kind'], decl['lang']]}-"
                        f"{day}.pdf",
            "content": _receipt_file(title, tuple(blocks), decl["lang"],
                                     operator_data.operator().name)}


# ── what Stripe has to do ────────────────────────────────────────────


class _NotYet(Exception):
    """A step another part does isn't done; the message is a code."""


def apply(decl_id: str) -> bool:
    """Do at Stripe what a declaration decided, then let its refund go; its
    receipt is sent as well. True when nothing is left to do. Called right
    after the answer and by the loop; every step may be repeated.

    Also for the one case that has something to do, charged_after_end
    (billing._month_tx: an invoice was paid for a month after a declared
    end): end the subscription and give that whole invoice back. It stays
    on the list for the owner to see."""
    decl = contracts.declaration_get(decl_id)
    for mail_id in ((decl or {}).get("numbers") or {}).get("mails") or []:
        billing._guarded("receipt", lambda m=mail_id: mailer.deliver(m))
    try:
        return _apply(decl_id)
    except billing.BillingProviderError:
        return False


def _apply(decl_id: str) -> bool:
    """apply() without the mails; lets a silent Stripe through
    (BillingProviderError.outage) after writing down when to try again."""
    for _ in range(_ROUNDS):
        decl = contracts.declaration_get(decl_id)
        if decl is None:
            return False
        if decl["state"] == "applied":
            return True
        try:
            if decl["needs"] == "charged_after_end":
                _give_back(decl)
            elif not _step(decl):
                continue            # one step less, or somebody was faster
        except billing.BillingProviderError as e:
            _later(decl, f"stripe_{e.status}")
            if e.outage:
                raise
            return False
        except _NotYet as e:
            _later(decl, str(e))
            return False
        except Exception as e:
            _later(decl, type(e).__name__)
            return False
        if contracts.declaration_note(
                decl_id, where=_as_read(decl), state="applied",
                applied_at=time.time(), next_at=None,
                last_error=None) is not None:
            contracts.case_settled("stripe_failed", decl_id)
            return True
    return False                    # the loop goes on with it


# More than any declaration has steps, with some to spare for the owner's.
_ROUNDS = 100


def _as_read(decl: dict[str, Any]) -> dict[str, Any]:
    """Written is only over what was read: while a step waited for Stripe
    the owner may have decided something, and with it given the
    declaration other steps (_decided)."""
    return {"state": "new", "numbers": decl["numbers"]}


def _later(decl: dict[str, Any], code: str) -> None:
    """Not done: when to try again, and after an hour the owner hears of
    it."""
    now, tries = time.time(), decl["tries"] + 1
    wait = _REPEAT_S[tries - 1] if tries <= len(_REPEAT_S) else 3600.0
    contracts.declaration_note(decl["id"], where=_as_read(decl),
                               tries=tries, next_at=now + wait,
                               last_error=code)
    line = f"[contracts] {decl['kind']} {decl['id']} not done yet: {code}"
    print(f"{line}, again in {wait:.0f} s", flush=True)
    if (tries >= 2 and now - decl["received_at"] >= _ALARM_S
            and contracts.case_add(
                "stripe_failed", key=decl["id"], user_id=decl["user_id"],
                order_id=decl["order_id"],
                subscription_id=decl["subscription_id"],
                numbers={"declaration_id": decl["id"], "why": code})):
        logging.getLogger("backend.contracts").error(line)


def _step(decl: dict[str, Any]) -> bool:
    """Do the first step that is left and take it off. True when there was
    none."""
    numbers = decl["numbers"] or {}
    todo = numbers.get("todo") or []
    if not todo:
        return True
    step, target, *more = todo[0]
    _STEPS[step](decl, target, *more)
    # Not taken off when somebody changed the row meanwhile: every step may
    # be repeated.
    contracts.declaration_note(decl["id"], where=_as_read(decl),
                               numbers={**numbers, "todo": todo[1:]})
    return False


def _shut(decl: dict[str, Any], order_id: str) -> None:
    """Nobody may pay a closed order any more. The order's own part goes on
    with it by itself (contracts.orders_due), so this is only the first,
    quick try."""
    from backend import orders, plan_change
    order = contracts.order_get(order_id)
    if order is not None and not order["session_over"]:
        billing._guarded("shut", lambda: orders.shut(order_id)
                         if order["kind"] == "new"
                         else plan_change.shut(order))


def _end(decl: dict[str, Any], sub_id: str, at: float | None) -> None:
    contract = contracts.contract_get(sub_id)
    if (contract is None or contract["ended_at"] is not None
            or contract["ends_at"] is None):
        return
    declared = contract["ends_at"]
    if declared <= time.time() + 60:
        # Stripe was silent until the month was over: it may have begun
        # the next one.
        _stop(decl, sub_id, declared)
        return
    try:
        billing.end_at(sub_id, at, billing.request_key(
            "end", f"{decl['id']}-{sub_id}", decl["tries"] + 1))
    except billing.BillingProviderError as e:
        if e.outage or not _over_at_stripe(sub_id):
            raise
        billing.end_now(sub_id, "cancelled")        # stores that it is over
        return
    now_ends = (contracts.contract_get(sub_id) or {}).get("ends_at")
    if now_ends and decl["ends_at"] and sub_id == decl["subscription_id"]:
        contracts.declaration_note(decl["id"], ends_at=now_ends)


def _over_at_stripe(sub_id: str) -> bool:
    try:
        return billing.fetch_subscription(sub_id).get("status") in (
            billing._OVER)
    except billing.BillingProviderError as e:
        if e.status == 404:
            return True
        raise


def _stop(decl: dict[str, Any], sub_id: str, since: float) -> None:
    """End a subscription whose running month isn't paid, and the invoice for
    it (billing.void_open; one that Stripe keeps open is orders.
    nothing_to_pay's to look after). What was paid in the same moment goes
    back; a payment that is reported later, too (contracts.
    paid_month_tx)."""
    billing.end_now(sub_id, "cancelled")
    billing.void_open(sub_id, decl["id"], decl["tries"] + 1)
    _renewals(decl, sub_id, since)


def _over(decl: dict[str, Any], sub_id: str) -> None:
    billing.end_now(sub_id, "withdrawn")


def _renewals(decl: dict[str, Any], sub_id: str, since: float) -> None:
    """Every month that was paid although it began at or after `since` goes
    back as a whole."""
    contract = contracts.contract_get(sub_id)
    order = contracts.order_get((contract or {}).get("order_id"))
    if order is None:
        return
    for inv in billing.invoices_of(sub_id, "paid"):
        facts = billing.invoice_facts(inv)
        if (facts.reason != "subscription_cycle" or not facts.start
                or facts.start < since - 3600):
            continue
        refund = accounts._tx(lambda conn, f=facts: refunds.plan_tx(
            conn, order=order, amount=f.amount_paid, reason="after_end",
            invoice_id=f.id))
        if refund is not None:
            refunds.run(refund["id"])


def _undo(decl: dict[str, Any], order_id: str) -> None:
    from backend import plan_change
    if not plan_change.undo_booked(order_id):
        raise _NotYet("undo_booked")


def _refund(decl: dict[str, Any], refund_id: str) -> None:
    refunds.release(refund_id)      # what fails now its own loop repeats


_STEPS = {"shut": _shut, "end": _end, "stop": _stop, "over": _over,
          "renewals": _renewals, "undo": _undo, "refund": _refund}


def _give_back(case: dict[str, Any]) -> None:
    """charged_after_end: written down first, then the subscription ends,
    then the money goes."""
    order = contracts.order_get(case["order_id"])
    numbers = case["numbers"] or {}
    refund = None
    if order is not None:
        refund = accounts._tx(lambda conn: refunds.plan_tx(
            conn, order=order, amount=numbers["amount"], reason="after_end",
            invoice_id=numbers["invoice_id"], wait=True))
    billing.end_now(case["subscription_id"], "cancelled")
    if refund is not None:
        refunds.release(refund["id"])
        contracts.declaration_note(case["id"], refund_id=refund["id"])


# ── the owner's list ─────────────────────────────────────────────────

_ACTIONS = {
    "signed_out": ("withdraw_now",), "late": ("withdraw_now",),
    "after_change": ("withdraw_now",), "several": ("withdraw_now",),
    "similar": ("assign",),
    "no_contract": ("withdraw_now",), "extraordinary": ("end_now",),
    "change_withdrawn": ("undo_change",), "refund_failed": ("retry",),
    "stripe_failed": ("retry",), "mail_failed": ("retry",),
    "not_unlocked": ("retry", "end_now"), "foreign_refund": ("end_now",),
    "dispute_lost": ("end_now",), "sign_in_gone": ("end_now",),
    "invoice_open": ("retry",)}
_RECENT_S = 90 * 86400.0
_NOTE_MAX = 500


def _actions(row: dict[str, Any]) -> list[str]:
    """The buttons of a row, none once it is dealt with."""
    if not row["needs"] or row["handled_at"]:
        return []
    got = [a for a in _ACTIONS.get(row["needs"], ())
           if a != "withdraw_now" or row["kind"] == "withdraw"]
    if "withdraw_now" in got and _long_over(row):
        got = ["end_now"]
    if (row["numbers"] or {}).get("open_month") and "end_now" not in got:
        got.append("end_now")
    if row["needs"] == "similar" and not _meant(row):
        got = []
    if row["needs"] in ("foreign_refund", "dispute_lost", "sign_in_gone"):
        contract = contracts.contract_get(row["subscription_id"])
        if contract is None or contract["ended_at"] is not None:
            got = []
    return [*got, "dismiss"]


def _meant(row: dict[str, Any]) -> list[dict[str, Any]]:
    """The contracts (their founding orders) that a declaration without one
    may still be about (_similar)."""
    out = []
    for order_id in (row["numbers"] or {}).get("similar") or ():
        order = contracts.order_get(order_id)
        contract = contracts.contract_get((order or {}).get(
            "subscription_id"))
        if contract and _open_to(row["kind"], contract, row["received_at"]):
            out.append(order)
    return out


def _long_over(row: dict[str, Any]) -> bool:
    """A withdrawal weeks after the time for it, with another month paid
    since: there is nothing to settle in the first month. What the owner
    can still do is end the month that runs and give some of it back."""
    order = _of_contract(contracts.order_get(row["order_id"]))
    contract = contracts.contract_get((order or {}).get("subscription_id"))
    return (order is not None and contract is not None
            and _renewed(order, contract)
            and not _in_time(order, row["received_at"]))


def cases(view: str) -> dict[str, Any]:
    """GET /admin/contracts: what needs a hand ("open"), or everything of
    the last 90 days ("recent"); the rows of design 16, 200 at most, those
    that fit nobody we know last. `open` and `strangers`: how many wait in
    all (open_cases)."""
    rows = (contracts.cases() if view == "open" else contracts.cases(
        False, since=time.time() - _RECENT_S))
    n = contracts.cases_count()
    return {"cases": [_case_row(r) for r in rows], "open": n["open"],
            "strangers": n["strangers"]}


def _case_row(row: dict[str, Any]) -> dict[str, Any]:
    """A row as the dashboard gets it, with the buttons it may show and
    what withdraw_now, end_now or undo_change would come to."""
    n = row["numbers"] or {}
    about = contracts.declaration_get(n.get("declaration_id")) or row
    order = contracts.order_get(row["order_id"] or about["order_id"])
    contract = contracts.contract_get(row["subscription_id"]
                                      or about["subscription_id"])
    if (contract is not None and contract["ended_at"] is None
            and not row["handled_at"]
            and (contract["period_end"] or 0) <= time.time()):
        # The next month may be paid without our knowing. Which buttons
        # there are, and what they come to, is counted in that one.
        billing.refresh_user(contract["user_id"])
        contract = contracts.contract_get(contract["subscription_id"])
    refund = contracts.refund_get(row["refund_id"] or n.get("refund_id"))
    actions = _actions(row)
    proposal = None
    if set(actions) & {"withdraw_now", "end_now", "undo_change"}:
        proposal = billing._guarded(
            "proposal", lambda: _proposal(row, order, contract))
    user = accounts.get_user(row["user_id"]) if row["user_id"] else None
    from backend import orders
    # What never started: another plan than the contract's.
    waits = order if row["needs"] == "not_unlocked" else None
    return {
        "id": row["id"], "kind": row["kind"], "needs": row["needs"],
        "via": row["via"], "received_at": accounts.iso(row["received_at"]),
        "user_id": row["user_id"], "order_id": order["id"] if order else None,
        "name": about["name"] or (contract or {}).get("buyer_name"),
        "email": about["email"] or (user or {}).get("email")
        or (order or {}).get("email"),
        "buyer": _buyer(order, contract),
        "contract": mail_texts.label(order) if order else None,
        "plan": (waits or contract or {}).get("plan")
        or (order or {}).get("plan") or n.get("plan"),
        "ends_at": accounts.iso(row["ends_at"]
                                or (contract or {}).get("ends_at")),
        "ended_at": accounts.iso((contract or {}).get("ended_at")),
        "declared": {
            "type": about["cancel_type"], "reason": about["reason"],
            "end": about["wish_day"]} if about["kind"] in KINDS else None,
        "effect": row["effect"], "state": row["state"],
        "refund": {"state": refund["state"], "amount": refund["amount"],
                   "currency": refund["currency"],
                   "failure": refund["failure"]} if refund else None,
        "start_by": accounts.iso(orders.start_by(waits)),
        "amount": n.get("amount"), "why": n.get("why") or row["last_error"],
        "receipt_held": bool(n.get("held")),
        "proposal": proposal, "actions": actions,
        "orders": (_choices(row, about) if "withdraw_now" in actions else
                   [_choice(o) for o in _meant(row)] if "assign" in actions
                   else []),
        "handled_at": accounts.iso(row["handled_at"]),
        "handled_by": row["handled_by"], "note": row["note"]}


def _buyer(order: dict[str, Any] | None, contract: dict[str, Any] | None
           ) -> dict[str, Any] | None:
    """Whose contract it is, beside the name and the address somebody typed:
    the owner compares them before money goes back."""
    if order is None and contract is None:
        return None
    return {"name": (contract or {}).get("buyer_name"),
            "email": (contract or {}).get("buyer_email")
            or (order or {}).get("email")}


def _choices(row: dict[str, Any], about: dict[str, Any]
             ) -> list[dict[str, Any]]:
    """The orders withdraw_now can be about: those of the accounts the
    declaration fits to, each with its buyer and what it comes to."""
    if row["user_id"] and row["needs"] != "several":
        users = [row["user_id"]]
    else:
        typed = identity.normalize_email(about["email"] or "")
        users = _users_with(about["email"], typed) if typed else []
    return [_choice(o, mine, row["received_at"]) for mine in map(
                contracts.orders_of, users) for o in mine if _can_undo(o)]


def _choice(order: dict[str, Any], mine: list[dict[str, Any]] | None = None,
            received: float = 0.0) -> dict[str, Any]:
    """`mine`: the account's orders; without them no proposal."""
    contract = contracts.contract_get(order["subscription_id"])
    return {"order_id": order["id"], "label": mail_texts.label(order),
            "user_id": order["user_id"], "buyer": _buyer(order, contract),
            "proposal": billing._guarded("proposal", lambda: asdict(
                money_back(order, contract, mine, received)[0])
                if contract is not None and mine is not None else None)}


def _can_undo(order: dict[str, Any] | None) -> bool:
    return bool(order and order["kind"] == "new" and order["invoice_id"]
                and order["state"] in ("paid", "done")
                and order["subscription_id"])


def _of_contract(order: dict[str, Any] | None) -> dict[str, Any] | None:
    """The founding order of the contract an order belongs to."""
    if order is None or order["kind"] == "new":
        return order
    contract = contracts.contract_get(order["subscription_id"])
    return contracts.order_get((contract or {}).get("order_id"))


def _proposal(row: dict[str, Any], order: dict[str, Any] | None,
              contract: dict[str, Any] | None) -> dict[str, Any] | None:
    """{back, kept, days, month_days, …}: what the row's button comes to by
    our own rules."""
    if order is None:
        return None
    if row["needs"] == "change_withdrawn":
        from backend import plan_change
        return plan_change.undo_quote(order["id"], row["received_at"])
    if contract is None:
        return None
    if row["needs"] == "not_unlocked":       # nothing was ever given
        paid = order["paid_amount"] or 0
        return {"back": paid, "kept": 0, "paid": paid, "days": 0,
                # (Of a change only that falls away: this one goes on.)
                **({} if order["kind"] == "new"
                   else {"plan": order["from_plan"]})}
    n = row["numbers"] or {}
    if n.get("open_month"):
        # What is paid of the new month goes back whole, by itself.
        since = min(n["since"].values()) - 3600
        paid = ((contract["amount"] or order["amount"])
                if (contract["period_start"] or 0) >= since else 0)
        return {"back": paid, "kept": 0, "paid": paid, "days": 0}
    if (row["needs"] in ("extraordinary", "foreign_refund", "dispute_lost",
                         "sign_in_gone") or _long_over(row)):
        if contract["ended_at"] or not contract["period_start"]:
            return None
        start, end = contract["period_start"], contract["period_end"]
        price = contract["amount"] or order["amount"]
        of = contract_math.month_days(start, end)
        days = min(contract_math.days_between(start, time.time()), of)
        kept = contract_math.share_cents(price, days, of)
        return {"back": price - kept, "kept": kept, "days": days,
                "month_days": of, "price": price}
    founding = _of_contract(order)
    if not _can_undo(founding):
        return None
    money, _ = money_back(founding, contract, contracts.orders_of(
        founding["user_id"]), row["received_at"])
    return asdict(money)


def act(case_id: str, action: str, body: dict[str, Any], by: str
        ) -> dict[str, Any]:
    """POST /admin/contracts/act: withdraw_now, end_now, undo_change,
    assign, retry, dismiss (design 16). `by`: the owner's account. The row
    afterwards; 409 conflict when it was dealt with already, sign_in_back
    when there is nothing to end any more (_refuse_if_there). After a
    `retry` that fails again there still is an open row."""
    row = contracts.declaration_get(case_id)
    if (row is None or not row["needs"]
            or row["test_mode"] != accounts.test_mode()):
        raise contract_deps.refuse(404, "not_found")
    if row["handled_at"] is not None:
        raise contract_deps.refuse(409, "conflict")
    note = contract_deps.text_field(body, "note", limit=_NOTE_MAX,
                                    required=False, lines=True) or None
    done = {"handled_at": time.time(), "handled_by": by, "note": note}
    try:
        if action in ("withdraw_now", "end_now", "undo_change"):
            # (As _case_row, but nothing is decided on a guess.)
            billing.heard_all(contracts.contract_get(
                row["subscription_id"] or (contracts.order_get(
                    row["order_id"]) or {}).get("subscription_id")))
        choices = _actions(row)
        if action not in choices:
            raise contract_deps.bad_field("action", choices=choices)
        _ACT[action](row, body, done)
    except billing.BillingProviderError as e:
        print(f"[contracts] {action} {case_id}: Stripe {e.status}",
              flush=True)
        raise contract_deps.refuse(502, "bad_gateway") from None
    fresh = contracts.declaration_get(case_id)
    assert fresh is not None
    return _case_row(fresh)


def _handled(row: dict[str, Any], done: dict[str, Any], conn: Any = None,
             **fields: Any) -> dict[str, Any]:
    """Take a row off the list; whoever comes second gets 409."""
    got = contracts.declaration_note(row["id"], conn=conn,
                                     where={"handled_at": None}, **done,
                                     **fields)
    if got is None:
        raise contract_deps.refuse(409, "conflict")
    return got


def _dismiss(row: dict[str, Any], body: dict[str, Any], done: dict[str, Any]
             ) -> None:
    _handled(row, done)


def _withdraw_now(row: dict[str, Any], body: dict[str, Any],
                  done: dict[str, Any]) -> None:
    """The contract is withdrawn after all: as if signed in and in time, on
    the day it arrived."""
    order = contracts.order_get(body["order_id"] if isinstance(
        body.get("order_id"), str) else row["order_id"])
    order = _of_contract(order)
    if not _can_undo(order) or order["test_mode"] != accounts.test_mode():
        raise contract_deps.bad_field("order_id")
    billing.heard_all(contracts.contract_get(order["subscription_id"]))
    now = time.time()

    def _do(conn: Any) -> None:
        contracts.lock_tx(conn, user_id=order["user_id"],
                          sub_id=order["subscription_id"])
        fresh = contracts.order_get(order["id"], conn)
        contract = contracts.contract_get(order["subscription_id"], conn)
        if not _can_undo(fresh) or contract is None:
            raise contract_deps.refuse(409, "conflict")
        numbers = {k: v for k, v in (row["numbers"] or {}).items()
                   if k in ("who", "asked", "held")}
        todo: list[list[Any]] = []
        fields = undo_contract_tx(
            conn, row["id"], fresh, contract, received=row["received_at"],
            now=now, todo=todo, numbers=numbers)
        fields.pop("needs")         # the list keeps why it was there
        # A month that wasn't paid when it arrived is nobody's to pay.
        todo.extend(["stop", sub_id, since] for sub_id, since in (
            (row["numbers"] or {}).get("since") or {}).items()
            if sub_id == fresh["subscription_id"])
        _decided(conn, row, done, fresh, {**numbers, "todo": todo}, fields)
    accounts._tx(_do)
    apply(row["id"])


def _assign(row: dict[str, Any], body: dict[str, Any], done: dict[str, Any]
            ) -> None:
    """The owner knows which contract is meant: the declaration counts for
    it from the day it arrived, as one that came by letter and was entered
    with the right address. It gets a row of its own, with all that follows
    from it and a receipt to both addresses; this one is dealt with in the
    same transaction."""
    meant = {o["id"]: o["user_id"] for o in _meant(row)}
    order_id = body.get("order_id", next(iter(meant), None)
                        if len(meant) == 1 else None)
    if not isinstance(order_id, str) or order_id not in meant:
        raise contract_deps.bad_field("order_id")
    got = declare(
        row["kind"], {**{k: row[k] for k in (
            "name", "email", "lang", "cancel_type", "reason")},
            "wish": _date(row["wish_day"]), "token": None, "order": None},
        None, via="owner", received_at=row["received_at"],
        about=meant[order_id], also=lambda conn: _handled(
            row, done, conn, numbers={**row["numbers"], "why": "assigned"}))
    apply(got["id"])


def _decided(conn: Any, row: dict[str, Any], done: dict[str, Any],
             order: dict[str, Any], numbers: dict[str, Any],
             fields: dict[str, Any], undone: bool = False) -> None:
    """What the owner decided: noted, work to do again, and the customer
    hears of it ("Wir … schreiben dir")."""
    got = _handled(row, done, conn, numbers=numbers, state="new", tries=0,
                   next_at=time.time() + _REPEAT_S[0],
                   user_id=order["user_id"], order_id=row["order_id"]
                   or order["id"], subscription_id=order["subscription_id"],
                   **fields)
    if got["kind"] not in KINDS:
        return              # nobody declared anything
    to = [got["email"]]
    if identity.normalize_email(order["email"]) != identity.normalize_email(
            got["email"]):
        to.append(order["email"])
    mail = mail_texts.outcome(got, order, undone=undone)
    mails = [mailer.enqueue_tx(
        conn, _MAIL[got["kind"]], address, mail,
        key=f"{got['kind']}:{got['id']}:done{n or ''}",
        user_id=got["user_id"], order_id=order["id"],
        declaration_id=got["id"])["id"] for n, address in enumerate(to)]
    contracts.declaration_note(got["id"], conn=conn,
                               numbers={**numbers, "mails": mails})


def _end_now(row: dict[str, Any], body: dict[str, Any], done: dict[str, Any]
             ) -> None:
    """The contract ends today; `amount` cents of what was paid last go
    back (without it: nothing; everything if the plan never started). Of a
    change of plan that never started only the change falls away."""
    if (row["numbers"] or {}).get("open_month"):
        _end_open(row, done)
        return
    if row["needs"] == "sign_in_gone":
        _refuse_if_there(row)
    order = contracts.order_get(row["order_id"])
    waited = row["needs"] == "not_unlocked"
    if waited and order is not None and order["kind"] != "new":
        _drop_change(row, order, done)
        return
    sub_id = row["subscription_id"] or (order or {}).get("subscription_id")
    founding = _of_contract(order)
    if founding is None or not sub_id:
        raise contract_deps.refuse(409, "conflict")
    amount = body.get("amount")
    if amount is None:
        amount = (order["paid_amount"] or 0) if waited else 0
    if type(amount) is not int or amount < 0:
        raise contract_deps.bad_field("amount", min=0)
    # Which payments that is only Stripe knows (renewals aren't in our
    # rows). Asked before anything is written.
    parts: list[tuple[str, int]] = []
    left = amount
    for inv in billing.invoices_of(sub_id, "paid") if amount else []:
        facts = billing.invoice_facts(inv)
        part = min(left, facts.amount_paid)
        if part > 0:
            parts.append((facts.id, part))
            left -= part
    if left:
        raise contract_deps.bad_field("amount", max=amount - left)
    now = time.time()

    def _do(conn: Any) -> None:
        contracts.lock_tx(conn, user_id=founding["user_id"], sub_id=sub_id)
        by_invoice = {o["invoice_id"]: o for o in contracts.orders_of(
            founding["user_id"], conn) if o["invoice_id"]}
        planned = [refunds.plan_tx(
            conn, order=by_invoice.get(inv, founding), amount=part,
            reason="owner", declaration_id=row["id"], invoice_id=inv,
            wait=True) for inv, part in parts]
        todo = [["over", sub_id], *(["refund", r["id"]] for r in planned
                                    if r is not None)]
        _decided(conn, row, done, founding, {
            **(row["numbers"] or {}), "todo": todo, "back": amount,
            "several_plans": True,          # a sum, no "price minus days"
            "currency": founding["currency"]},
            {"ends_at": now, **({"refund_id": todo[1][1]}
                                if len(todo) > 1 else {})})
        # (After the row is dealt with: with the order it would settle
        # itself.)
        contracts.end_tx(conn, sub_id, at=now, reason="owner")
        if waited:
            orders.tell_back_tx(conn, founding, contracts.contract_get(
                sub_id, conn) or {})
    from backend import orders
    accounts._tx(_do)
    apply(row["id"])


def _refuse_if_there(row: dict[str, Any]) -> None:
    """The row says that nobody can sign in to this account any more, as
    Clerk said some time ago. Asked once more, because the plan ends for
    good: is it there again, 409 sign_in_back, and the row is settled. 502
    clerk_unavailable while Clerk doesn't say."""
    gone = lost_sign_ins.gone(row["user_id"])
    if gone is None:
        raise contract_deps.refuse(502, "clerk_unavailable")
    if not gone:
        lost_sign_ins.back(row)
        raise contract_deps.refuse(409, "sign_in_back")


def _drop_change(row: dict[str, Any], order: dict[str, Any],
                 done: dict[str, Any]) -> None:
    """A paid change that never started: now, what happens by itself after a
    week (plan_change.give_up). The old plan runs on, all that was paid for
    the change goes back, and the customer gets a mail."""
    from backend import plan_change
    if not plan_change.give_up(order):
        raise contract_deps.refuse(409, "conflict")
    refund = next(iter(contracts.refunds_of(order["id"])), None)
    # The row settled itself with the order. That it was the owner stays
    # written.
    contracts.declaration_note(row["id"], where={"handled_by": "system"},
                               **done, refund_id=refund and refund["id"])


def _end_open(row: dict[str, Any], done: dict[str, Any]) -> None:
    """Declared signed out while the running month wasn't paid
    (_end_with_month): it was the customer, so every contract it fits ends
    now, and nobody pays for that month: what was charged goes back
    whole."""
    since = row["numbers"]["since"]
    found = [c for c in map(contracts.contract_get, sorted(since))
             if c is not None]
    founding = contracts.order_get(found[0]["order_id"]) if found else None
    if founding is None:
        raise contract_deps.refuse(409, "conflict")
    now = time.time()

    def _do(conn: Any) -> None:
        for user_id in sorted({c["user_id"] for c in found}):
            contracts.lock_tx(conn, user_id=user_id)
        for c in found:
            contracts.end_tx(conn, c["subscription_id"], at=now,
                             reason="owner")
        _decided(conn, row, done, founding, {
            **row["numbers"], "todo": [["stop", sub_id, at]
                                       for sub_id, at in since.items()]},
                 {"ends_at": now, "effect": "ends"})
    accounts._tx(_do)
    apply(row["id"])


def _undo_change(row: dict[str, Any], body: dict[str, Any],
                 done: dict[str, Any]) -> None:
    from backend import plan_change
    order = contracts.order_get(row["order_id"])
    if order is None:
        raise contract_deps.refuse(409, "conflict")
    numbers = plan_change.undo_upgrade(order["id"], row["received_at"],
                                       row["id"])
    accounts._tx(lambda conn: _decided(
        conn, row, done, order, {**(row["numbers"] or {}), **numbers,
                                 "todo": []},
        {"effect": "change_undone", "refund_id": numbers.get("refund")},
        undone=True))
    apply(row["id"])


def _retry(row: dict[str, Any], body: dict[str, Any], done: dict[str, Any]
           ) -> None:
    """Try again what failed. Done or on its way: off the list. A refund or
    a mail that fails again makes a row of its own, with the new reason (but
    for a contract that is waited for: mailer.waited_for)."""
    from backend import orders, plan_change
    n, needs, ok = row["numbers"] or {}, row["needs"], True
    if needs == "refund_failed":
        refunds.retry(n["refund_id"])
    elif needs == "mail_failed" and n.get("mail_id"):
        state = mailer.retry(n["mail_id"])
        # A contract that isn't out yet stays on the list: it is tried on
        # by itself and gets no second row.
        ok = state == "accepted" or not mailer.waited_for(
            contracts.mail_get(n["mail_id"]) or {"kind": None})
    elif needs == "mail_failed":        # it couldn't even be made
        ok = orders.make_papers(row["order_id"])
    elif needs == "invoice_open":
        ok = orders.nothing_to_pay(row["order_id"])
    elif needs == "stripe_failed" and n.get("declaration_id"):
        ok = apply(n["declaration_id"])
    elif needs == "stripe_failed":      # a change of plan
        order = contracts.order_get(row["order_id"])
        if order is not None:       # Stripe keeps a 500 with its key
            contracts.order_note(order["id"], tries=order["tries"] + 1)
        ok = order is None or bool(billing._guarded(
            "plan_change", lambda: plan_change.shut(order)))
    else:
        order = contracts.order_get(row["order_id"])
        if order is not None and order["notice_at"] is None:
            mail = contracts.mail_for(orders.CONTRACT_MAIL[order["kind"]],
                                      order_id=order["id"])
            if mail is not None:
                mailer.retry(mail["id"])
            else:
                orders.make_papers(order["id"])
        elif order is not None:
            mailer.unlock(order["id"])
        ok = (contracts.order_get(row["order_id"]) or {}).get(
            "state") == "done"
    if ok and contracts.declaration_note(
            row["id"], where={"handled_at": None}, **done) is None:
        # What has worked takes its row off the list by itself
        # (contracts.case_settled). Else somebody else pressed as well.
        left = contracts.declaration_get(row["id"]) or {}
        if left.get("handled_by") != "system" and needs not in (
                "stripe_failed", "not_unlocked"):
            raise contract_deps.refuse(409, "conflict")


_ACT = {"dismiss": _dismiss, "withdraw_now": _withdraw_now,
        "end_now": _end_now, "undo_change": _undo_change,
        "assign": _assign, "retry": _retry}


def open_cases() -> dict[str, Any]:
    """For GET /admin/overview: how many rows wait and since when, and how
    many declarations from the public forms that fit nobody we know."""
    n = contracts.cases_count()
    return {**n, "oldest_at": accounts.iso(n["oldest_at"])}


# ── hooks ────────────────────────────────────────────────────────────


def run_due(now: float, until: float) -> int:
    """The minute loop (contract_loop.py): declarations whose work isn't
    done, and the owner hears of new cases."""
    done = 0
    try:
        for decl in contracts.declarations_due(now):
            if time.monotonic() >= until:
                break
            done += _apply(decl["id"])
    finally:
        _tell_owner(now)
    return done


def _notice_to() -> str | None:
    raw = os.environ.get("CLEO_CONTRACT_NOTICE_TO", "").strip() or (
        os.environ.get("CLEO_OWNER_EMAILS", ""))
    return next((a for a in map(mailer.address, raw.split(",")) if a), None)


def _tell_owner(now: float) -> None:
    """One mail about everything that is new on the list, at most every ten
    minutes: which kinds, and nothing about anybody. Declarations that fit
    nobody we know go along; for themselves they are worth one every few
    hours, or whoever fills in the form all day would fill the mailbox and
    use up the mails of a day."""
    fresh = contracts.cases_unnoticed(strangers=False)
    every = _NOTICE_EVERY_S if fresh else _STRANGERS_EVERY_S
    fresh += contracts.cases_unnoticed(strangers=True)
    if not fresh:
        return
    last = contracts.mail_for("owner_notice")
    if last is not None and now - last["created_at"] < every:
        return
    to = _notice_to()
    if to is None:
        mailer._error("something waits on the contracts' list, but there is "
                      "no address to say so (CLEO_CONTRACT_NOTICE_TO)",
                      every_s=3600.0)
        return
    needs: dict[str, int] = {}
    for c in fresh:
        needs[c["needs"]] = needs.get(c["needs"], 0) + 1

    def _do(conn: Any) -> str:
        mail = mailer.enqueue_tx(conn, "owner_notice", to,
                                 mail_texts.owner_notice(needs),
                                 key=f"notice:{fresh[0]['id']}")
        for c in fresh:
            contracts.declaration_note(c["id"], conn=conn, noticed_at=now)
        return mail["id"]
    mailer.deliver(accounts._tx(_do))
