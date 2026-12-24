"""Orders, contracts, declarations, refunds and mails: the rows, and who may
move them (phase 3; empty and never touched while billing is off).

Seven tables next to the accounts' own (backend/accounts.py for SQLite,
backend/pg.py migration v7):

    orders          one row per click on "Zahlungspflichtig bestellen": a
                    new contract or a change of plan, with every sentence
                    the customer saw and ticked
    contracts       one row per Stripe subscription that came from an
                    order: which plan it grants now (`plan`, NULL =
                    nothing) and the paid month its minutes count in
    declarations    every cancellation and withdrawal, and every case that
                    needs the owner's hand (kind "case")
    refunds         money to give back, until Stripe has done it
    mails           the outbox: our copy of every mail, sent or not
    documents       the PDFs they carry, each once (key: SHA-256)
    minute_credits  minutes given back from the dashboard

This module holds rows only: no Stripe, no mail, no texts. What has to
happen in one transaction is a function `…_tx(conn, …)`; the flows call
them (backend/orders.py, plan_change.py, declarations.py, refunds.py,
mailer.py).

Two rules everything rests on:

  * A state changes only by compare-and-set (order_move and the other
    …_move): one UPDATE that names the states it may come from. It gives
    back the new row, or None: somebody else was first, read again.
  * A subscription grants nothing until its order was unlocked: the
    contract row is made with `plan` NULL in the same transaction that
    stores the subscription (follow_tx), and only grant_tx fills it.

Rows are dicts: times Unix seconds, booleans True / False, the JSON
columns (texts, ticks, numbers, attachments) parsed. Reads by account see
the current mode only (accounts.test_mode: a sandbox key's rows stay
apart from the live ones).

Locks, everywhere in this order: user:<id>, then sub:<id>, then rows. A
transaction that moves an order and touches its contract calls lock_tx
first; the other way round two of them can wait for each other.

Nothing here logs: the rows hold names, addresses and what was ordered.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from typing import Any, Iterable

from backend import accounts, contract_math
from backend.db import ts

# ── the tables ───────────────────────────────────────────────────────

COLUMNS: dict[str, tuple[str, ...]] = {
    "orders": (
        "id", "user_id", "test_mode", "kind", "state", "plan", "from_plan",
        "price_id", "amount", "currency", "due", "credit", "credit_days",
        "month_days", "carry_minutes", "proration_at", "email", "email_norm",
        "token", "texts", "texts_version", "ticks", "ordered_at",
        "pay_until", "checkout_session", "pay_url", "session_over",
        "subscription_id", "customer_id", "invoice_id", "paid_at",
        "paid_amount", "paid_currency", "effective_at", "notice_at",
        "notice_how", "pdf_sha256", "active_at", "ended_at", "end_reason",
        "tries", "next_at", "updated_at"),
    "contracts": (
        "subscription_id", "user_id", "order_id", "test_mode",
        "customer_id", "plan", "price_id", "amount", "currency",
        "period_start", "period_end", "buyer_name", "buyer_email",
        "email_norm", "active_at", "ends_at", "ends_confirmed_at",
        "ended_at", "end_reason", "files_until", "created_at",
        "updated_at"),
    "declarations": (
        "id", "kind", "via", "state", "effect", "needs", "received_at",
        "user_id", "order_id", "subscription_id", "test_mode", "name",
        "email", "lang", "cancel_type", "reason", "wish_day", "label",
        "numbers", "ends_at", "refund_id", "dedupe_key", "tries", "next_at",
        "last_error", "applied_at", "noticed_at", "handled_at",
        "handled_by", "note", "updated_at"),
    "refunds": (
        "id", "order_id", "declaration_id", "user_id", "test_mode",
        "reason", "invoice_id", "payment_intent", "amount", "currency",
        "state", "sent_amount", "stripe_refund", "failure", "tries",
        "next_at", "locked_until", "created_at", "settled_at",
        "updated_at"),
    "mails": (
        "id", "kind", "dedupe_key", "order_id", "declaration_id", "user_id",
        "to_addr", "subject", "body_text", "body_html", "attachments",
        "state", "tries", "next_at", "locked_until", "last_error",
        "provider_id", "created_at", "accepted_at", "updated_at"),
    "documents": ("sha256", "filename", "content_type", "content_b64",
                  "created_at"),
    "minute_credits": ("id", "user_id", "seconds", "period", "reason",
                       "created_by", "created_at", "applied_at"),
}
_KEYS = {"contracts": "subscription_id", "documents": "sha256"}
_BOOLS = frozenset({"test_mode", "session_over"})
_JSON = frozenset({"texts", "ticks", "numbers", "attachments"})
_TIMES = frozenset(c for cols in COLUMNS.values() for c in cols
                   if c.endswith("_at")) | {
    "pay_until", "files_until", "locked_until", "period_start", "period_end"}

ORDER_KINDS = ("new", "upgrade", "downgrade")
# An order nobody has settled yet (one per account: the unique index
# orders_one_pending).
PENDING = ("open", "paid")
ORDER_STATES = ("open", "paid", "booked", "done", "closed")
# A renewal this close to a declared end already belongs to the time after
# it (Stripe's own month ends are exact to the second).
_END_SLACK_S = 3600.0
# Stripe's words for a subscription whose renewal didn't go through.
UNPAID = ("past_due", "unpaid", "paused")
# How contracts end that take the paid month with them: what was uploaded
# in it is no longer paid for, and the pause before ordering again counts
# from here.
UNDONE = ("withdrawn", "refunded", "dispute_lost")
# Why a paid order was closed whose plan never started (orders.end_reason).
NEVER_STARTED = "not_started"


def new_id(prefix: str) -> str:
    """Our own ids: "o_…" orders, "d_…" declarations, "r_…" refunds, "m_…"
    mails, "c_…" credits. Random, so they say nothing and can't be
    guessed; they may stand in logs."""
    return f"{prefix}_{secrets.token_hex(10)}"


def _value(column: str, value: Any) -> Any:
    """A field as the databases take it."""
    if value is None:
        return None
    if column in _TIMES:
        return ts(float(value))
    if column in _BOOLS:
        return bool(value)
    if column in _JSON:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return value


def _row(raw: Any) -> dict[str, Any]:
    out = dict(raw)
    for c in out:
        if out[c] is None:
            continue
        if c in _BOOLS:
            out[c] = bool(out[c])
        elif c in _JSON:
            out[c] = json.loads(out[c])
    return out


def _check(table: str, fields: Iterable[str]) -> None:
    unknown = set(fields) - set(COLUMNS[table])
    if unknown:
        raise KeyError(f"{table} has no {', '.join(sorted(unknown))}")


def _where(conditions: dict[str, Any]) -> tuple[str, tuple]:
    """{"state": ("open", "paid"), "checkout_session": None} →
    "state IN (?, ?) AND checkout_session IS NULL"."""
    parts, args = [], []
    for c, v in conditions.items():
        if v is None:
            parts.append(f"{c} IS NULL")
        elif isinstance(v, tuple):
            parts.append(f"{c} IN ({', '.join('?' for _ in v)})")
            args += [_value(c, x) for x in v]
        else:
            parts.append(f"{c} = ?")
            args.append(_value(c, v))
    return " AND ".join(parts), tuple(args)


def _in_tx(conn: Any, fn: Any, lock_key: str | None = None) -> Any:
    """fn(conn) in the caller's transaction, else in one of its own."""
    return fn(conn) if conn is not None else accounts._tx(fn, lock_key)


def _select(table: str, conditions: dict[str, Any], *, conn: Any = None,
            tail: str = "", args: tuple = ()) -> list[dict[str, Any]]:
    _check(table, conditions)
    where, values = _where(conditions)
    sql = (f"SELECT * FROM {table}" + (f" WHERE {where}" if where else "")
           + (f" {tail}" if tail else ""))
    rows = (conn.execute(sql, values + args).fetchall() if conn is not None
            else accounts._read(sql, values + args))
    return [_row(r) for r in rows]


def _one(table: str, conditions: dict[str, Any], *, conn: Any = None,
         tail: str = "") -> dict[str, Any] | None:
    rows = _select(table, conditions, conn=conn, tail=tail)
    return rows[0] if rows else None


def _insert(conn: Any, table: str, row: dict[str, Any]) -> bool:
    """Insert; False when a unique key or index refuses the row (its
    twin is there already). Everything else raises."""
    _check(table, row)
    cols = [c for c in COLUMNS[table] if c in row]
    cur = conn.execute(
        f"INSERT INTO {table} ({', '.join(cols)}) VALUES "
        f"({', '.join('?' for _ in cols)}) ON CONFLICT DO NOTHING",
        tuple(_value(c, row[c]) for c in cols))
    return cur.rowcount == 1


def _update(conn: Any, table: str, key: str, where: dict[str, Any],
            fields: dict[str, Any]) -> dict[str, Any] | None:
    """The compare-and-set: change `fields` of the row `key` if it still
    is as `where` says. The new row, or None (gone, or changed by
    somebody else)."""
    _check(table, fields)
    _check(table, where)
    column = _KEYS.get(table, "id")
    if "updated_at" in COLUMNS[table]:
        fields = {**fields, "updated_at": fields.get("updated_at",
                                                     time.time())}
    guard, args = _where({column: key, **where})
    cur = conn.execute(
        f"UPDATE {table} SET {', '.join(f'{c} = ?' for c in fields)} "
        f"WHERE {guard}",
        tuple(_value(c, v) for c, v in fields.items()) + args)
    if cur.rowcount != 1:
        return None
    return _one(table, {column: key}, conn=conn)


# ── orders ───────────────────────────────────────────────────────────


def order_add(row: dict[str, Any], conn: Any = None) -> dict[str, Any] | None:
    """Store a click. None when the account has another order that isn't
    settled (open or paid), or the page's token was used: read that one."""
    def _do(c: Any) -> dict[str, Any] | None:
        now = float(row.get("updated_at") or time.time())
        full = {"id": new_id("o"), "test_mode": accounts.test_mode(),
                "state": "open", "tries": 0, "updated_at": now, **row}
        return (_one("orders", {"id": full["id"]}, conn=c)
                if _insert(c, "orders", full) else None)
    return _in_tx(conn, _do, f"user:{row['user_id']}")


def order_get(order_id: str | None, conn: Any = None
              ) -> dict[str, Any] | None:
    return _one("orders", {"id": order_id}, conn=conn) if order_id else None


def order_by_token(user_id: str, token: str) -> dict[str, Any] | None:
    return _one("orders", {"user_id": user_id, "token": token})


def orders_of(user_id: str, conn: Any = None) -> list[dict[str, Any]]:
    """The account's orders in this mode, newest first."""
    return _select("orders", {"user_id": user_id,
                              "test_mode": accounts.test_mode()}, conn=conn,
                   tail="ORDER BY ordered_at DESC, id DESC")


def order_pending(user_id: str, conn: Any = None) -> dict[str, Any] | None:
    """The one order that isn't settled: waiting for the payment ("open")
    or paid and waiting for its mail ("paid")."""
    return _one("orders", {"user_id": user_id, "state": PENDING,
                           "test_mode": accounts.test_mode()}, conn=conn)


def orders_by_email(email_norm: str) -> list[dict[str, Any]]:
    """Orders placed with this address (identity.normalize_email), newest
    first: a declaration made without signing in."""
    return _select("orders", {"email_norm": email_norm,
                              "test_mode": accounts.test_mode()},
                   tail="ORDER BY ordered_at DESC, id DESC")


def order_booked(user_id: str, conn: Any = None) -> dict[str, Any] | None:
    """The smaller plan that starts with the next month, if one is."""
    return _one("orders", {"user_id": user_id, "state": "booked",
                           "test_mode": accounts.test_mode()}, conn=conn)


def in_force(contract: dict[str, Any], orders: list[dict[str, Any]]
             ) -> dict[str, Any] | None:
    """The order whose plan a contract has now: the newest of its orders
    that was carried out, else the founding one. `orders`: newest first."""
    return next((o for o in orders if o["state"] == "done" and
                 o["subscription_id"] == contract["subscription_id"]),
                None) or next(
        (o for o in orders if o["id"] == contract["order_id"]), None)


def has_changed(subscription_id: str, orders: list[dict[str, Any]]) -> bool:
    """Has a change of a contract's plan begun? Also one that was withdrawn
    again: its days belong to two plans then, and the owner looks at a
    withdrawal of all of it."""
    return any(o["subscription_id"] == subscription_id and o["kind"] != "new"
               and (o["state"] in ("paid", "done") or o["active_at"])
               for o in orders)


def never_begins(booked: dict[str, Any], ends_at: float | None) -> bool:
    """Would a booked smaller plan only start when its contract is over? (An
    hour is no time between two of Stripe's moments.)"""
    return ends_at is not None and (
        booked["effective_at"] or 0) >= ends_at - 3600


def ever_ordered(user_id: str) -> bool:
    """Has this account ever clicked the order button (paid or not)? From
    then on it sees both legal buttons, for good."""
    return bool(accounts._read(
        "SELECT 1 FROM orders WHERE user_id = ? AND test_mode = ? AND "
        "kind = ? LIMIT 1", (user_id, accounts.test_mode(), "new")))


def any_order(any_mode: bool = False) -> bool:
    """Has anybody ordered in this mode (`any_mode`: or in the other one)?
    From then on our terms are part of somebody's contract and stay
    online."""
    if any_mode:
        return bool(accounts._read("SELECT 1 FROM orders LIMIT 1", ()))
    return bool(accounts._read("SELECT 1 FROM orders WHERE test_mode = ? "
                               "LIMIT 1", (accounts.test_mode(),)))


def orders_due(now: float, kinds: tuple[str, ...] = ORDER_KINDS,
               limit: int = 50) -> list[dict[str, Any]]:
    """Orders the minute loop should look at (next_at has come), the longest
    waiting first. `kinds`: a new contract is backend/orders.py's, a
    change backend/plan_change.py's."""
    return _due("orders", now, limit, kind=tuple(kinds))


def _due(table: str, now: float, limit: int, **conditions: Any
         ) -> list[dict[str, Any]]:
    if table != "mails":
        conditions["test_mode"] = accounts.test_mode()
    where, args = _where(conditions)
    rows = accounts._read(
        f"SELECT * FROM {table} WHERE next_at IS NOT NULL AND next_at <= ?"
        + (f" AND {where}" if where else "")
        + " ORDER BY next_at, updated_at LIMIT ?",
        (ts(now), *args, int(limit)))
    return [_row(r) for r in rows]


def order_move(order_id: str, frm: str | tuple[str, ...], to: str, *,
               conn: Any = None, **fields: Any) -> dict[str, Any] | None:
    """Move an order's state: the only function that writes it. `frm`: the
    state(s) it may come from. None when it is in none of them (any more).
    An order that ends (closed) or takes effect (done) is no longer
    looked at by the loop, unless `next_at` says so."""
    if to not in ORDER_STATES:
        raise ValueError(f"no order state {to!r}")
    frm = (frm,) if isinstance(frm, str) else tuple(frm)
    if to == "closed":
        fields.setdefault("ended_at", time.time())
    if to in ("closed", "done"):
        fields.setdefault("next_at", None)
    return _in_tx(conn, lambda c: _update(
        c, "orders", order_id, {"state": frm}, {"state": to, **fields}))


def order_note(order_id: str, *, conn: Any = None,
               where: dict[str, Any] | None = None,
               **fields: Any) -> dict[str, Any] | None:
    """Write other fields of an order, if it still is as `where` says
    (order_note(id, where={"state": "open", "checkout_session": None},
    checkout_session=…, pay_url=…)). Never the state."""
    if "state" in fields:
        raise ValueError("a state moves by order_move only")
    return _in_tx(conn, lambda c: _update(c, "orders", order_id, where or {},
                                          fields))


def notice_tx(conn: Any, order_id: str, at: float, how: str) -> bool:
    """The customer has the contract with the withdrawal notice: "mail"
    (the mail service took it) or "pdf" (downloaded as a whole). The first
    one counts. True when this was it."""
    return _update(conn, "orders", order_id, {"notice_at": None}, {
        "notice_at": at, "notice_how": how}) is not None


# ── contracts ────────────────────────────────────────────────────────


def contract_get(sub_id: str | None, conn: Any = None
                 ) -> dict[str, Any] | None:
    return (_one("contracts", {"subscription_id": sub_id}, conn=conn)
            if sub_id else None)


def contracts_of(user_id: str, conn: Any = None) -> list[dict[str, Any]]:
    """The account's contracts in this mode, newest first, ended ones too."""
    return _select("contracts", {"user_id": user_id,
                                 "test_mode": accounts.test_mode()},
                   conn=conn, tail="ORDER BY created_at DESC, "
                                   "subscription_id DESC")


def contracts_by_email(email_norm: str) -> list[dict[str, Any]]:
    """Contracts whose buyer gave this address to Stripe."""
    return _select("contracts", {"email_norm": email_norm,
                                 "test_mode": accounts.test_mode()},
                   tail="ORDER BY created_at DESC, subscription_id DESC")


def buyers(since: float, conn: Any = None) -> list[dict[str, Any]]:
    """Whose contracts run or ended after `since`, the newest first: a row
    each of what its customer goes by: buyer_name and email_norm (as given
    to Stripe), ordered_with (the order's email_norm), account (the
    account's address); and how long it runs."""
    sql = """SELECT c.order_id, c.buyer_name, c.email_norm, c.ends_at,
        c.ended_at, o.email_norm AS ordered_with, u.email AS account
        FROM contracts c LEFT JOIN orders o ON o.id = c.order_id
        LEFT JOIN users u ON u.id = c.user_id
        WHERE c.test_mode = ? AND (c.ended_at IS NULL OR c.ended_at >= ?)
        ORDER BY c.created_at DESC, c.subscription_id DESC"""
    args = (accounts.test_mode(), ts(since))
    rows = (conn.execute(sql, args).fetchall() if conn is not None
            else accounts._read(sql, args))
    return [dict(r) for r in rows]


def known_by() -> dict[str, list[dict[str, Any]]]:
    """What the owner may look for a customer by: per account its orders,
    the newest first, each with its numbers (id, subscription_id,
    customer_id, invoice_id), the address it was ordered with (email), and
    buyer_name and buyer_email of the contract it made."""
    out: dict[str, list[dict[str, Any]]] = {}
    for r in accounts._read("""SELECT o.user_id, o.id, o.subscription_id,
            o.customer_id, o.invoice_id, o.email, c.buyer_name, c.buyer_email
            FROM orders o LEFT JOIN contracts c ON c.order_id = o.id
            WHERE o.test_mode = ? ORDER BY o.ordered_at DESC, o.id DESC""",
                            (accounts.test_mode(),)):
        row = dict(r)
        out.setdefault(row.pop("user_id"), []).append(row)
    return out


def contract_of(user_id: str, conn: Any = None) -> dict[str, Any] | None:
    """The account's running contract: not ended, unlocked or still
    waiting for its notice."""
    return next((c for c in contracts_of(user_id, conn)
                 if c["ended_at"] is None), None)


def contracts_running() -> list[dict[str, Any]]:
    """Every contract of this mode that hasn't ended, the oldest first."""
    return _select("contracts", {"ended_at": None,
                                 "test_mode": accounts.test_mode()},
                   tail="ORDER BY created_at, subscription_id")


def overdue(contract: dict[str, Any], status: str | None, at: float) -> bool:
    """Did the payment for the month that runs at `at` fail? `status` is our
    copy of what Stripe says of the subscription, and can be from before the
    customer made up for it: a month we know to be paid (paid_month_tx)
    outweighs it."""
    return status in UNPAID and not (contract["period_end"]
                                     and contract["period_end"] > at)


def _sub_lock(conn: Any, sub_id: str) -> None:
    accounts._xact_lock(conn, f"sub:{sub_id}")


def lock_tx(conn: Any, *, user_id: str | None = None,
            sub_id: str | None = None) -> None:
    """Take an account's and a contract's lock for this transaction, in the
    one order that can't deadlock. First thing in every transaction that
    moves an order and its contract together. (Postgres; SQLite writes
    one transaction at a time anyway.)"""
    if user_id:
        accounts._xact_lock(conn, f"user:{user_id}")
    if sub_id:
        _sub_lock(conn, sub_id)


def follow_tx(conn: Any, row: dict[str, Any], *, why: str | None = None,
              now: float | None = None) -> dict[str, Any] | None:
    """What a fresh copy of a subscription (billing._sub_row, just stored in
    this transaction) means for its contract; the contract row, or None
    when the subscription came without an order of ours.

      * first seen, with an order of ours in its signed metadata: the
        contract row is made, granting nothing yet. An order this
        account doesn't have (a restored backup): the same, and a case
        for the owner.
      * over ("expired"): the contract ends, for `why` or "stripe".
      * an end is set at Stripe: noted, whoever set it (we, the portal,
        link.com). Taken back there: cleared, if this copy was read after
        Stripe had ours.
    """
    now = time.time() if now is None else now
    sub_id = row["id"]
    raw = _raw(row)
    _sub_lock(conn, sub_id)
    contract = contract_get(sub_id, conn)
    if contract is None:
        # The account was matched by our signature before
        # (billing._signed_user_id).
        order_id = str((raw.get("metadata") or {}).get("order") or "")
        if not order_id:
            return None
        order = order_get(order_id, conn)
        if order is not None and order["user_id"] != row["user_id"]:
            order = None
        _insert(conn, "contracts", {
            "subscription_id": sub_id, "user_id": row["user_id"],
            "order_id": order_id, "test_mode": bool(row.get("test_mode")),
            "customer_id": row.get("customer_id"),
            "created_at": now, "updated_at": now})
        if order is None:
            case_add("order_lost", key=sub_id, user_id=row["user_id"],
                     subscription_id=sub_id, conn=conn, now=now)
        else:
            _update(conn, "orders", order_id, {"subscription_id": None}, {
                "subscription_id": sub_id,
                "customer_id": row.get("customer_id")})
        contract = contract_get(sub_id, conn)
    if row.get("status") == "expired":
        return end_tx(conn, sub_id, at=row.get("ends_at") or now,
                      reason=why or "stripe") or contract
    if contract["ended_at"] is not None:
        return contract
    # Read from Stripe's own fields: a past-due subscription can have an
    # end too, but isn't called "cancelled" (billing._sub_status).
    if raw.get("cancel_at") or raw.get("cancel_at_period_end"):
        ends_at = accounts.parse_ts(raw.get("cancel_at")) or row.get(
            "ends_at") or row.get("renews_at")
        if ends_at and (contract["ends_at"] != ends_at
                        or contract["ends_confirmed_at"] is None):
            return _update(conn, "contracts", sub_id, {}, {
                "ends_at": ends_at, "ends_confirmed_at": now})
    elif (contract["ends_confirmed_at"] is not None
          and (row.get("ls_updated_at") or 0) > contract["ends_confirmed_at"]):
        return _update(conn, "contracts", sub_id, {}, {
            "ends_at": None, "ends_confirmed_at": None})
    return contract


def _raw(row: dict[str, Any]) -> dict[str, Any]:
    """The Stripe object a subscription row was made from."""
    try:
        raw = json.loads(row.get("raw_json") or "{}")
    except (TypeError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def grant_tx(conn: Any, sub_id: str, order: dict[str, Any], *, at: float,
             start: float | None = None, end: float | None = None
             ) -> dict[str, Any] | None:
    """Unlock: from now on the subscription grants the order's plan, for the
    month from `start` to `end` (None: the month that is stored). In the
    transaction that moves the order to "done". None when there is no such
    contract or it has ended: then nothing may be unlocked."""
    _sub_lock(conn, sub_id)
    contract = contract_get(sub_id, conn)
    if contract is None or contract["ended_at"] is not None:
        return None
    fields: dict[str, Any] = {
        "plan": order["plan"], "price_id": order.get("price_id"),
        "amount": order["amount"], "currency": order["currency"],
        "active_at": contract["active_at"] or at}
    if start is not None:
        fields["period_start"] = start
        fields["period_end"] = end or accounts.add_months(start, 1)
    return _update(conn, "contracts", sub_id, {"ended_at": None}, fields)


def paid_month_tx(conn: Any, sub_id: str, *, reason: str,
                  start: float | None, end: float | None = None,
                  plan: str | None = None, price_id: str | None = None,
                  amount: int | None = None, paid_at: float | None = None,
                  now: float | None = None) -> str:
    """A paid invoice of the subscription (billing.InvoiceFacts): the first
    one fills the empty month, a renewal moves it on: never back, so late
    and repeated events change nothing. With a renewal the plan of the
    price that was paid counts (that is how a booked smaller plan takes
    effect), and credits for the next month start.

    Returns "moved", "same" (nothing to do), "after_end" (charged although
    an end was declared, or for a month nobody can use any more: the month
    doesn't move, the money goes back) or "none" (no contract, or it has
    ended)."""
    now = time.time() if now is None else now
    _sub_lock(conn, sub_id)
    contract = contract_get(sub_id, conn)
    if contract is None:
        return "none"
    if start is None or reason not in ("subscription_create",
                                       "subscription_cycle"):
        return "none" if contract["ended_at"] is not None else "same"
    end = end or accounts.add_months(start, 1)
    if contract["ended_at"] is not None:
        # Ended before we heard of this payment (it was on its way when the
        # subscription ended). A renewal that runs past the end was for
        # nothing, and so was one that was only paid after it. Not after Link
        # or a bank gave the money back.
        late = (end > contract["ended_at"] + _END_SLACK_S
                or (paid_at or 0) > contract["ended_at"])
        return ("after_end" if late and reason == "subscription_cycle"
                and contract["end_reason"] not in ("refunded", "dispute_lost")
                and start > (contract["period_start"] or start) + _END_SLACK_S
                else "none")
    if reason == "subscription_create":
        if contract["period_start"] is not None:
            return "same"
        _update(conn, "contracts", sub_id, {}, {"period_start": start,
                                                "period_end": end})
        return "moved"
    if (contract["ends_at"] is not None
            and start >= contract["ends_at"] - _END_SLACK_S):
        return "after_end"
    if (contract["period_start"] is not None
            and start <= contract["period_start"]):
        return "same"
    fields: dict[str, Any] = {"period_start": start, "period_end": end}
    if contract["plan"] is not None and plan:
        fields.update(plan=plan, price_id=price_id)
        if amount is not None:
            fields["amount"] = amount
    _update(conn, "contracts", sub_id, {}, fields)
    booked = _one("orders", {"subscription_id": sub_id, "state": "booked"},
                  conn=conn)
    if booked is not None and contract["plan"] and booked["plan"] == plan:
        order_move(booked["id"], "booked", "done", conn=conn, active_at=now)
    credits_apply_tx(conn, contract["user_id"], start)
    return "moved"


def ending_tx(conn: Any, sub_id: str, ends_at: float
              ) -> dict[str, Any] | None:
    """An end was declared to us: the contract shows it at once, before
    Stripe has it (follow_tx confirms it). An earlier end that was set
    before stays. The contract row, None when it has ended."""
    _sub_lock(conn, sub_id)
    contract = contract_get(sub_id, conn)
    if contract is None or contract["ended_at"] is not None:
        return None
    if contract["ends_at"] is not None and contract["ends_at"] <= ends_at:
        return contract
    return _update(conn, "contracts", sub_id, {"ended_at": None}, {
        "ends_at": ends_at, "ends_confirmed_at": None})


def end_tx(conn: Any, sub_id: str, *, at: float, reason: str
           ) -> dict[str, Any] | None:
    """The contract is over at `at`, and with it what hangs on it:

      * it grants nothing any more; a change that was booked or waits for
        the bank falls away;
      * when the paid month is undone with it (UNDONE), its orders are
        closed for the same reason;
      * an order that never started is closed whatever the reason, or it
        would keep the account from ordering again. Its money goes back,
        all of it, by the loop (orders.shut, plan_change.shut): nobody pays
        for a plan they never had. Known to us ("paid") → NEVER_STARTED,
        not yet ("open") → it looks first;
      * the loop sees to it that nobody can pay its last invoice any more
        (orders.nothing_to_pay): it looks at the founding order;
      * what the owner's list says of its mails is off it: nobody needs that
        contract any more.

    None when the contract was over already: the first reason stays."""
    _sub_lock(conn, sub_id)
    contract = _update(conn, "contracts", sub_id, {"ended_at": None}, {
        "plan": None, "ended_at": at, "end_reason": reason})
    if contract is None:
        return None
    undone = reason in UNDONE
    for order in _select("orders", {"subscription_id": sub_id}, conn=conn):
        mails_settled(order["id"], conn)
        state = order["state"]
        if state == "closed" or (state == "done" and not undone):
            continue
        if state == "paid" and not undone:
            never_started_tx(conn, order, at=at)
            continue
        why = (reason if undone and (state in ("paid", "done")
                                     or order["kind"] == "new")
               else "contract_over")
        order_move(order["id"], state, "closed", conn=conn,
                   ended_at=at, end_reason=why,
                   next_at=time.time() if state == "open" else None)
    order_note(contract["order_id"], conn=conn, where={"next_at": None},
               next_at=time.time(), tries=0)
    return contract


def never_started_tx(conn: Any, order: dict[str, Any], *, at: float) -> bool:
    """A paid order is over before its plan (or its change) has started. That
    everything goes back is written down with it: closed, and not settled
    until that is done (session_over). It is off the owner's list. False
    when it isn't "paid" any more."""
    if order_move(order["id"], "paid", "closed", conn=conn, ended_at=at,
                  end_reason=NEVER_STARTED, session_over=False, tries=0,
                  next_at=time.time()) is None:
        return False
    case_settled("not_unlocked", order["id"], conn=conn)
    mails_settled(order["id"], conn)
    return True


def contract_note(sub_id: str, *, conn: Any = None,
                  where: dict[str, Any] | None = None,
                  **fields: Any) -> dict[str, Any] | None:
    """Write other fields of a contract (the buyer, files_until, …), if it
    still is as `where` says. What it grants moves by grant_tx,
    paid_month_tx and end_tx only."""
    for name in ("plan", "ended_at", "end_reason"):
        if name in fields:
            raise ValueError(f"{name} isn't written by contract_note")
    return _in_tx(conn, lambda c: _update(c, "contracts", sub_id, where or {},
                                          fields))


def contracts_ended(limit: int = 50) -> list[dict[str, Any]]:
    """Ended contracts whose projects haven't been told yet how long they
    stay (files_until)."""
    return _select("contracts", {"files_until": None,
                                 "test_mode": accounts.test_mode()},
                   tail="AND ended_at IS NOT NULL ORDER BY ended_at LIMIT ?",
                   args=(int(limit),))


def last_undone(user_id: str, email_norm: str | None = None) -> float | None:
    """When this person last had a contract or a change to a bigger plan
    undone after it had started (withdrawn, or paid back in full): the
    pause before ordering again counts from here. The person: this account
    and whichever ordered with its verified address (`email_norm`, its
    matching key), also one that was deleted since. A withdrawal that came in
    time and waits for the owner counts from the day it came. An order that
    was never paid and a smaller plan that hadn't begun don't count."""
    people = {user_id} | {o["user_id"] for o in (
        orders_by_email(email_norm) if email_norm else ())}
    ends = [c["ended_at"] for one in people for c in contracts_of(one)
            if c["ended_at"] and c["end_reason"] in UNDONE]
    begun = {o["id"]: o for one in people for o in orders_of(one)
             if o["kind"] != "downgrade" and o["active_at"]}
    # (Also one withdrawn after its contract had ended with the account.)
    ends += [o["ended_at"] for o in begun.values()
             if o["ended_at"] and o["end_reason"] in UNDONE]
    waiting = _select("declarations", {
        "kind": "withdraw", "order_id": tuple(begun), "handled_at": None},
        tail="AND needs IS NOT NULL") if begun else []
    for d in waiting:
        o = begun[d["order_id"]]
        last_day = contract_math.last_withdraw_day(
            o["ordered_at"], o["notice_at"], o["active_at"])
        if contract_math.in_time(d["received_at"], last_day):
            ends.append(d["received_at"])
    return max(ends, default=None)


# ── declarations and cases ───────────────────────────────────────────


def declaration_add_tx(conn: Any, row: dict[str, Any]
                       ) -> tuple[dict[str, Any], bool]:
    """Store a declaration, or find its twin (the same dedupe_key: a double
    tap, a repeated request). (row, stored now?)"""
    now = float(row.get("received_at") or time.time())
    full = {"id": new_id("d"), "state": "new", "tries": 0,
            "test_mode": accounts.test_mode(), "received_at": now,
            "updated_at": now, **row}
    fresh = _insert(conn, "declarations", full)
    got = _one("declarations", {"dedupe_key": full["dedupe_key"]}, conn=conn)
    assert got is not None
    return got, fresh


def declaration_get(decl_id: str | None, conn: Any = None
                    ) -> dict[str, Any] | None:
    return (_one("declarations", {"id": decl_id}, conn=conn) if decl_id
            else None)


def declarations_of(user_id: str, conn: Any = None) -> list[dict[str, Any]]:
    return _select("declarations", {"user_id": user_id,
                                    "test_mode": accounts.test_mode()},
                   conn=conn, tail="ORDER BY received_at DESC, id DESC")


def declaration_by_key(key: str, conn: Any = None) -> dict[str, Any] | None:
    return _one("declarations", {"dedupe_key": key}, conn=conn)


def declarations_since(kind: str, email: str, since: float,
                       conn: Any = None) -> list[dict[str, Any]]:
    """The declarations of one kind with this typed address that arrived
    from `since` on, newest first: a double tap comes with a new token
    when the page was loaded again."""
    return _select("declarations", {"kind": kind, "email": email,
                                    "test_mode": accounts.test_mode()},
                   conn=conn, tail="AND received_at >= ? ORDER BY "
                                   "received_at DESC, id DESC LIMIT 200",
                   args=(ts(since),))


def declaration_note(decl_id: str, *, conn: Any = None,
                     where: dict[str, Any] | None = None,
                     **fields: Any) -> dict[str, Any] | None:
    """Write a declaration's progress, if it still is as `where` says."""
    return _in_tx(conn, lambda c: _update(
        c, "declarations", decl_id, where or {}, fields))


def declarations_due(now: float, limit: int = 50) -> list[dict[str, Any]]:
    return _due("declarations", now, limit)


def case_add(needs: str, *, key: str, user_id: str | None = None,
             order_id: str | None = None, subscription_id: str | None = None,
             numbers: dict[str, Any] | None = None, todo: bool = False,
             conn: Any = None, now: float | None = None) -> bool:
    """Something the owner has to look at, on the same list as the
    declarations. `key` names the event (an order, a refund and its try):
    the same one is listed once, also after it was dealt with. True when
    it is new. `todo`: something has to be done about it as well, by
    declarations.apply, which the minute loop repeats until it is."""
    now = time.time() if now is None else now
    return _in_tx(conn, lambda c: declaration_add_tx(c, {
        "kind": "case", "via": "system", "needs": needs,
        "received_at": now, "user_id": user_id, "order_id": order_id,
        "subscription_id": subscription_id, "numbers": numbers,
        "dedupe_key": f"case:{needs}:{key}",
        **({"state": "new", "next_at": now} if todo
           else {"state": "applied", "applied_at": now})})[1])


def case_get(needs: str, key: str, conn: Any = None) -> dict[str, Any] | None:
    """The case that case_add(needs, key=key) made."""
    return _one("declarations", {"dedupe_key": f"case:{needs}:{key}"},
                conn=conn)


def case_settled(needs: str, key: str, *, conn: Any = None) -> bool:
    """What a case was about has settled itself: off the list, unless the
    owner was faster."""
    case = case_get(needs, key, conn)
    return case is not None and declaration_note(
        case["id"], conn=conn, where={"handled_at": None},
        handled_at=time.time(), handled_by="system") is not None


def cases_settled(needs: str, *, order_id: str | None = None,
                  conn: Any = None, **numbers: Any) -> int:
    """case_settled for every open case of this kind, or only for those of
    an order whose numbers say the same (refund_id=…; a tuple: one of
    these); how many."""
    rows = _select("declarations", {
        "kind": "case", "needs": needs, "handled_at": None,
        "test_mode": accounts.test_mode(),
        **({"order_id": order_id} if order_id else {})}, conn=conn)
    return sum(declaration_note(
        row["id"], conn=conn, where={"handled_at": None},
        handled_at=time.time(), handled_by="system") is not None
        for row in rows if all((row["numbers"] or {}).get(k) in (
            v if isinstance(v, tuple) else (v,)) for k, v in numbers.items()))


def mails_settled(order_id: str, conn: Any = None) -> int:
    """An order's contract is out, or nobody needs it any more: the rows
    about its mails that didn't get out are off the owner's list. (A
    receipt for a cancellation keeps its own.)"""
    return cases_settled("mail_failed", order_id=order_id, conn=conn,
                         kind=("order_received", "contract", "plan_change"))


# Declarations from the public forms that fit nobody we know. Anybody can
# send them by the hundred, so they never stand in the way of the rest.
_STRANGERS = "(needs = 'no_contract' AND via = 'web')"


def cases(open_only: bool = True, since: float | None = None,
          limit: int = 200) -> list[dict[str, Any]]:
    """The dashboard's list: what needs a hand and hasn't had one, oldest
    first; or everything since `since`, newest first. What fits nobody we
    know (_STRANGERS) comes after all of it."""
    mode = {"test_mode": accounts.test_mode()}
    last = f"ORDER BY CASE WHEN {_STRANGERS} THEN 1 ELSE 0 END, "
    if open_only:
        return _select("declarations", {**mode, "handled_at": None},
                       tail=f"AND needs IS NOT NULL {last}received_at, id "
                            "LIMIT ?", args=(int(limit),))
    return _select("declarations", mode,
                   tail=f"AND received_at >= ? {last}received_at DESC, "
                        "id DESC LIMIT ?",
                   args=(ts(since or 0.0), int(limit)))


def cases_unnoticed(strangers: bool, limit: int = 200
                    ) -> list[dict[str, Any]]:
    """Open cases the owner has had no mail about, oldest first: those that
    fit nobody we know, or all others."""
    return _select("declarations", {
        "test_mode": accounts.test_mode(), "handled_at": None,
        "noticed_at": None}, tail=f"""AND needs IS NOT NULL AND
        {'' if strangers else 'NOT '}{_STRANGERS}
        ORDER BY received_at, id LIMIT ?""", args=(int(limit),))


def cases_count() -> dict[str, Any]:
    """{open, oldest_at, strangers}: how many cases wait and since when,
    and how many declarations that fit nobody we know."""
    [row] = accounts._read(
        f"""SELECT SUM(CASE WHEN {_STRANGERS} THEN 0 ELSE 1 END) AS n,
        SUM(CASE WHEN {_STRANGERS} THEN 1 ELSE 0 END) AS strangers,
        MIN(CASE WHEN {_STRANGERS} THEN NULL ELSE received_at END) AS oldest
        FROM declarations WHERE needs IS NOT NULL AND handled_at IS NULL
        AND test_mode = ?""", (accounts.test_mode(),))
    return {"open": int(row["n"] or 0), "oldest_at": row["oldest"],
            "strangers": int(row["strangers"] or 0)}


# ── refunds ──────────────────────────────────────────────────────────


def refund_add_tx(conn: Any, row: dict[str, Any]) -> dict[str, Any]:
    now = float(row.get("created_at") or time.time())
    full = {"id": new_id("r"), "state": "planned", "tries": 0,
            "test_mode": accounts.test_mode(), "next_at": now,
            "created_at": now, "updated_at": now, **row}
    if int(full["amount"]) <= 0:
        raise ValueError("a refund needs an amount above 0")
    _insert(conn, "refunds", full)
    got = _one("refunds", {"id": full["id"]}, conn=conn)
    assert got is not None
    return got


def refund_get(refund_id: str | None, conn: Any = None
               ) -> dict[str, Any] | None:
    return _one("refunds", {"id": refund_id}, conn=conn) if refund_id else None


def refund_by_stripe(stripe_refund: str) -> dict[str, Any] | None:
    return (_one("refunds", {"stripe_refund": stripe_refund})
            if stripe_refund else None)


def refunds_of(order_id: str, conn: Any = None) -> list[dict[str, Any]]:
    """What goes back or went back of an order's payments, oldest first."""
    return _select("refunds", {"order_id": order_id}, conn=conn,
                   tail="ORDER BY created_at, id")


def refund_move(refund_id: str, frm: str | tuple[str, ...], to: str, *,
                conn: Any = None, where: dict[str, Any] | None = None,
                **fields: Any) -> dict[str, Any] | None:
    """As order_move: the only way a refund's state changes. `where`: only
    if the row still is as it says."""
    frm = (frm,) if isinstance(frm, str) else tuple(frm)
    return _in_tx(conn, lambda c: _update(
        c, "refunds", refund_id, {**(where or {}), "state": frm},
        {"state": to, **fields}))


def refund_claim(refund_id: str, now: float, lock_s: float = 120.0
                 ) -> dict[str, Any] | None:
    """Take a refund to send it: one worker at a time. One that was taken
    longer ago than its lock lasts (its process died) is taken again."""
    return _claim("refunds", refund_id, "planned", now, lock_s)


def refunds_due(now: float, limit: int = 50) -> list[dict[str, Any]]:
    return _due("refunds", now, limit)


def refunds_waiting(before: float, limit: int = 50) -> list[dict[str, Any]]:
    """Refunds decided before `before` that still wait for somebody to let
    them go."""
    return _select("refunds", {"state": "waiting",
                               "test_mode": accounts.test_mode()},
                   tail="AND created_at <= ? ORDER BY created_at LIMIT ?",
                   args=(ts(before), int(limit)))


def _claim(table: str, row_id: str, waiting: str, now: float, lock_s: float
           ) -> dict[str, Any] | None:
    def _do(conn: Any) -> dict[str, Any] | None:
        cur = conn.execute(
            f"UPDATE {table} SET state = ?, locked_until = ?, next_at = ?, "
            "tries = tries + 1, updated_at = ? WHERE id = ? AND (state = ? "
            "OR (state = ? AND locked_until < ?))",
            ("sending", ts(now + lock_s), ts(now + lock_s), ts(now), row_id,
             waiting, "sending", ts(now)))
        return (_one(table, {"id": row_id}, conn=conn) if cur.rowcount == 1
                else None)
    return accounts._tx(_do)


# ── the outbox ───────────────────────────────────────────────────────


def mail_add_tx(conn: Any, row: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Queue a mail, or find the one with the same dedupe_key: an event
    has one mail, however often it is reported. (row, queued now?)"""
    now = float(row.get("created_at") or time.time())
    full = {"id": new_id("m"), "state": "queued", "tries": 0, "next_at": now,
            "created_at": now, "updated_at": now, **row}
    fresh = _insert(conn, "mails", full)
    got = _one("mails", {"dedupe_key": full["dedupe_key"]}, conn=conn)
    assert got is not None
    return got, fresh


def mail_get(mail_id: str | None, conn: Any = None) -> dict[str, Any] | None:
    return _one("mails", {"id": mail_id}, conn=conn) if mail_id else None


def mail_for(kind: str, *, order_id: str | None = None,
             declaration_id: str | None = None) -> dict[str, Any] | None:
    """The newest mail of this kind for an order or a declaration."""
    of = ({"order_id": order_id} if order_id
          else {"declaration_id": declaration_id})
    return _one("mails", {"kind": kind, **of},
                tail="ORDER BY created_at DESC, id DESC")


def mail_claim(mail_id: str, now: float, lock_s: float = 60.0
               ) -> dict[str, Any] | None:
    """Take a queued mail to send it (as refund_claim)."""
    return _claim("mails", mail_id, "queued", now, lock_s)


def mail_move(mail_id: str, frm: str | tuple[str, ...], to: str, *,
              conn: Any = None, **fields: Any) -> dict[str, Any] | None:
    frm = (frm,) if isinstance(frm, str) else tuple(frm)
    return _in_tx(conn, lambda c: _update(
        c, "mails", mail_id, {"state": frm}, {"state": to, **fields}))


def mail_note(mail_id: str, *, where: dict[str, Any] | None = None,
              **fields: Any) -> dict[str, Any] | None:
    """Write other fields of a mail (as order_note). Never the state."""
    if "state" in fields:
        raise ValueError("a state moves by mail_move only")
    return accounts._tx(lambda c: _update(c, "mails", mail_id, where or {},
                                          fields))


def mails_due(now: float, limit: int = 20,
              kinds: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
    """What has to be sent by now ("sending": its worker may have died)."""
    return _due("mails", now, limit, state=("queued", "sending"),
                **({"kind": kinds} if kinds else {}))


def mails_to_follow(now: float, limit: int = 20) -> list[dict[str, Any]]:
    """Mails the service took and may have more to say about (next_at)."""
    return _due("mails", now, limit, state="accepted")


# ── documents ────────────────────────────────────────────────────────


def document_put(content: bytes, filename: str,
                 content_type: str = "application/pdf",
                 conn: Any = None) -> str:
    """Keep a file (a PDF a mail carries); the same bytes are kept once.
    Its SHA-256."""
    digest = hashlib.sha256(content).hexdigest()
    _in_tx(conn, lambda c: _insert(c, "documents", {
        "sha256": digest, "filename": filename, "content_type": content_type,
        "content_b64": base64.b64encode(content).decode("ascii"),
        "created_at": time.time()}))
    return digest


def document_get(digest: str) -> dict[str, Any] | None:
    """{filename, content_type, content_b64, …} of a kept file."""
    return _one("documents", {"sha256": digest}) if digest else None


# ── minutes given back ───────────────────────────────────────────────


def credit_add(user_id: str, seconds: float, *, period: str, reason: str,
               created_by: str, now: float | None = None,
               token: str | None = None) -> dict[str, Any]:
    """Minutes for an account: "now" counts in the month that runs,
    "next" from the next paid month on (paid_month_tx starts it). The same
    ones with the same `token` are given once."""
    if period not in ("now", "next") or seconds <= 0:
        raise ValueError("a credit is above 0 and for now or next")
    now = time.time() if now is None else now
    same = token and hashlib.sha256(json.dumps(
        [token, user_id, float(seconds), period, reason]).encode()
        ).hexdigest()[:20]
    row = {"id": f"c_{same}" if same else new_id("c"),
           "user_id": user_id, "seconds": float(seconds),
           "period": period, "reason": reason, "created_by": created_by,
           "created_at": now, "applied_at": now if period == "now" else None}

    def _do(conn: Any) -> dict[str, Any]:
        _insert(conn, "minute_credits", row)
        got = _one("minute_credits", {"id": row["id"]}, conn=conn)
        assert got is not None
        return got
    return accounts._tx(_do, f"user:{user_id}")


def credits_apply_tx(conn: Any, user_id: str, start: float) -> int:
    """A new paid month began at `start`: the credits waiting for it count
    in it. How many."""
    return int(conn.execute(
        "UPDATE minute_credits SET applied_at = ? WHERE user_id = ? AND "
        "applied_at IS NULL", (ts(start), user_id)).rowcount)


def credit_seconds_tx(conn: Any, user_id: str, since: float) -> float:
    """What credits add to the month that began at `since`."""
    row = conn.execute(
        "SELECT COALESCE(SUM(seconds), 0) AS s FROM minute_credits WHERE "
        "user_id = ? AND applied_at IS NOT NULL AND applied_at >= ?",
        (user_id, ts(since))).fetchone()
    return float(row["s"] or 0)


def credits_of(user_id: str) -> list[dict[str, Any]]:
    return _select("minute_credits", {"user_id": user_id},
                   tail="ORDER BY created_at DESC, id DESC")
