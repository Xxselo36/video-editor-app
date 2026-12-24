"""Deleting an account: whoever is signed in deletes their own (POST /me/
delete), the owner somebody's who asked (POST /admin/accounts/delete); also
while nothing is sold.

It has to end by itself. Whoever deletes their account can't press again,
their sign-in is gone, and nobody else would notice that half of it is still
there. So first Stripe and Clerk are asked whether they answer; while one of
them doesn't, nothing has begun (502). Then it is written down that the
account goes (gone_accounts.begin): from here on it can't be used and nobody
makes it anew. And then it goes, step by step:

    plan      no order of it can be paid any more, no subscription runs on;
              one mail says so if a plan ended with it
    sign-in   at Clerk
    list      its address on the beta list
    videos    its projects, also one Cleo is working on, and its uploads
    account   minutes, settings, the account's own row: last, when nothing
              else is left

Every step may be repeated, and none waits for another but the last. What
the request doesn't get done follows right after its answer (finish), and
what is left then the minute loop does (run_due, contract_loop.py): this
process ended between two steps, Stripe or Clerk fell silent. For two days
the loop looks again, once an hour, for what was still on its way while the
account went.

What stays: orders, contracts, declarations, refunds, mails and documents,
which prove the contract and are the tax office's, and the subscription's
row, by which later events of Stripe's are recognised. And what its videos
cost, without its id; an entry of the beta list that another account uses, too,
goes on counting that and its minutes (accounts.delete_user). The log names
nobody.
"""
from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from datetime import date
from typing import Any, Iterator

from fastapi import HTTPException

from backend import (access, accounts, auth, billing, contract_deps,
                     contract_math, contracts, declarations, gone_accounts,
                     identity, lost_sign_ins, mail_texts, mailer, orders,
                     plan_change, prefs)

LANGS = ("de", "en")
# How long a request works on it before it answers.
ANSWER_S = 8.0
# When the loop looks first: by then the request and what follows it are done
# or have died.
_FIRST_LOOK_S = 180.0
# After a try that left something; then hourly.
_REPEAT_S = (60.0, 120.0, 300.0, 900.0)
_HOUR_S = 3600.0
_ALARM_EVERY_S = 86400.0


# ── may it, and does it end a plan? ──────────────────────────────────


def running_plan(user_id: str) -> dict[str, Any] | None:
    """The contract a deletion would end at once, for the page that asks
    first; None when there is none. {plan, plan_name, started: else all that
    was paid for it goes back (contracts.never_started_tx); ends_at: its last
    moment if it is cancelled instead (or is already), None while a payment
    is open; cancelled; unpaid: this month isn't paid, and cancelled instead it
    ends at once as well; withdraw: can it still be withdrawn; withdraw_until:
    that day, None while the 14 days haven't begun}."""
    contract = _running(user_id)
    if contract is None:
        return None
    mine = contracts.orders_of(user_id)
    view = orders._contract_view(user_id, mine) or {}
    until = _withdraw_until(contract, mine)
    return {"plan": view.get("plan"), "plan_name": view.get("plan_name"),
            "started": contract["active_at"] is not None,
            "ends_at": view.get("ends_at") or view.get("next_payment_at"),
            "cancelled": contract["ends_at"] is not None,
            "unpaid": view.get("status") == "unpaid",
            "withdraw": until is not None,
            "withdraw_until": None if until == _OPEN else until}


def _running(user_id: str) -> dict[str, Any] | None:
    """The account's contract that hasn't ended: also one that is cancelled
    to a later day, or waits for its mail."""
    contract, now = contracts.contract_of(user_id), time.time()
    if contract is None or (contract["ends_at"] or now + 1) <= now:
        return None
    return contract


# The 14 days to withdraw haven't begun.
_OPEN = "open"


def _withdraw_until(contract: dict[str, Any], mine: list[dict[str, Any]]
                    ) -> str | None:
    """The last day something of this contract can be withdrawn
    ("2026-12-29"), _OPEN, or None: too late. (A change that hasn't started
    ends with the account, and what was paid for it goes back.)"""
    days = [view["until"] or _OPEN for view in (
        orders._withdraw_view(o) for o in mine
        if o["subscription_id"] == contract["subscription_id"]
        and (o["kind"] == "new" or o["state"] == "done"))
        if view is not None]
    return max(days, default=None)      # (_OPEN comes after every date)


def _ask_stripe(user_id: str) -> None:
    """Stripe has to answer before anything begins: what runs there can't be
    ended otherwise. With it an order that was paid a moment ago is paid
    here, too: then there is a plan to ask about. And so is an overdue month:
    its plan goes on until another day, and it isn't one that was charged
    after the end."""
    pending = contracts.order_pending(user_id)
    if pending is not None and pending["state"] == "open":
        (orders.sync if pending["kind"] == "new"
         else plan_change.settle)(pending["id"])
    for sub_id in orders.to_end(user_id):
        try:
            billing.fetch_subscription(sub_id)
        except billing.BillingProviderError as e:
            if e.status != 404:
                raise
    billing.heard_all(contracts.contract_of(user_id))


def _at_clerk(user_id: str) -> bool:
    """Not the accounts of the test sign-in (CLEO_AUTH_TEST, never in
    production): Clerk has none of them."""
    return not auth.test_auth_enabled() or user_id.startswith("user_")


def _clerk_can(user_id: str, by_owner: bool) -> bool:
    """Can the sign-in go as well? Not while Clerk is silent, nor when it
    isn't ours (the key of another instance): everything would go here, and
    the sign-in stay there. Whoever deletes their own account has just used
    it, so ours has it. One that the owner deletes may have lost it before
    (lost_sign_ins.py)."""
    if not _at_clerk(user_id):
        return True
    if by_owner:
        return lost_sign_ins.gone(user_id) is not None
    there = identity.known(user_id)
    if there is False:
        line = ("[accounts] a deletion hasn't begun: Clerk doesn't have an "
                "account that is signed in. Is CLERK_SECRET_KEY another "
                "instance's?")
        print(line, flush=True)
        logging.getLogger("backend.accounts").error(line)
    return there is True


# ── the deletion ─────────────────────────────────────────────────────


def delete(user_id: str, *, end_plan: bool, unstarted: bool = False,
           lang: str = "de", by_owner: bool = False) -> dict[str, Any]:
    """Delete an account now: {done, subscriptions, projects, uploads}, how
    much went. `done` False: the rest goes by itself (finish() after the
    answer, else the loop).

    `end_plan`: also when a plan ends with it, at once and without money
    back; else 409 plan_running with what running_plan says. `unstarted`:
    that yes was to a plan that hadn't started, so that all of the money
    goes back: 409 as well if it has by now. 409
    not_deletable {reason: "owner"}; 502 bad_gateway (Stripe) or
    clerk_unavailable, and nothing has begun. `lang`: of the mail that says
    that the plan has ended. `by_owner`: it isn't the account's own button."""
    if gone_accounts.get(user_id) is None:
        _begin(user_id, end_plan, unstarted, lang if lang in LANGS else "de",
               by_owner)
    # From here on nobody is told that it didn't work, whatever happens.
    return _on(user_id, time.monotonic() + ANSWER_S)


def _to_ask(user_id: str, end_plan: bool, unstarted: bool
            ) -> dict[str, Any] | None:
    """The plan nobody has said yes to: one the page didn't know of, or that
    has started since."""
    plan = running_plan(user_id) if unstarted or not end_plan else None
    return plan if plan and (not end_plan or plan["started"]) else None


def _begin(user_id: str, end_plan: bool, unstarted: bool, lang: str,
           by_owner: bool) -> None:
    """Every refusal, then the row that says that the account goes."""
    if access.is_owner_id(user_id):
        raise contract_deps.refuse(409, "not_deletable", reason="owner")
    try:
        _ask_stripe(user_id)
    except billing.BillingProviderError as e:
        print(f"[accounts] a deletion hasn't begun: Stripe {e.status}",
              flush=True)
        raise contract_deps.refuse(502, "bad_gateway") from None
    plan = _to_ask(user_id, end_plan, unstarted)
    if plan is not None:
        raise contract_deps.refuse(409, "plan_running", **plan)
    if not _clerk_can(user_id, by_owner):
        raise contract_deps.refuse(502, "clerk_unavailable")
    now = time.time()
    gone_accounts.begin(user_id, now, next_at=now + _FIRST_LOOK_S,
                        **_to_confirm(user_id, lang))
    plan = _to_ask(user_id, end_plan, unstarted)
    if plan is not None and gone_accounts.forget(
            user_id, unless=lambda conn: _goes_back(conn, user_id)):
        # Paid in this second, or started. Whoever stores a payment asks for
        # the row after the contract is there (orders._paid), we the other
        # way round: one of us sees the other. (From here on none starts:
        # orders.unlock.)
        raise contract_deps.refuse(409, "plan_running", **plan)


def _goes_back(conn: Any, user_id: str) -> bool:
    """Have we both seen the other, and was the payment faster? Then all of
    it goes back (orders._money_back), there won't be a plan to ask about,
    and the account goes on going. Under the account's lock: a payment that
    is slower finds that the deletion was refused, and is good."""
    contract = contracts.contract_of(user_id, conn)
    if contract is None:
        return True
    order = contracts.order_get(contract["order_id"], conn)
    return order is not None and order["state"] == "closed"


def _to_confirm(user_id: str, lang: str) -> dict[str, Any]:
    """What the mail about a plan that ends with the account needs, noted
    before anything of it is gone."""
    contract = _running(user_id)
    if contract is None:
        return {}
    return {"contract": contract["subscription_id"], "lang": lang,
            "to": declarations._own_addresses([user_id]).get(user_id),
            "withdraw": _withdraw_until(contract,
                                        contracts.orders_of(user_id))}


def finish(user_id: str) -> None:
    """After the answer: what the request had no time for, and the mail."""
    row = gone_accounts.get(user_id)
    if row is not None and not row.get("done_at"):
        _on(user_id)
    for order in contracts.orders_of(user_id):
        mail = contracts.mail_for("account_deleted", order_id=order["id"])
        if mail is not None and mail["state"] == "queued":
            mailer.deliver(mail["id"])


def _on(user_id: str, until: float | None = None) -> dict[str, Any]:
    """_go(), also when our own database falls silent: the loop goes on with
    it, and with the next account now."""
    return billing._guarded("deleting an account",
                            lambda: _go(user_id, until)) or {
        "done": False, **_NOTHING}


def _go(user_id: str, until: float | None = None) -> dict[str, Any]:
    """Once through the steps, until time.monotonic() reaches `until`:
    delete()'s answer. What couldn't be done is tried again later."""
    with _alone(user_id) as mine:
        row = gone_accounts.get(user_id)
        steps = _Steps(row or {"id": user_id}, until)
        if row is not None and mine:
            left = steps.run()
            _note(row, left)
        return {"done": bool(row and mine and not left), **steps.did}


_NOTHING = {"subscriptions": 0, "projects": 0, "uploads": 0}


class _Steps:
    """What a deletion does, each step safe to repeat. `did` counts what
    went, for the answer and the log."""

    def __init__(self, row: dict[str, Any], until: float | None) -> None:
        self.row, self.user_id, self.until = row, row["id"], until
        self.did = dict(_NOTHING)

    def run(self) -> dict[str, str]:
        """Each step → why it isn't done, for those that aren't."""
        left: dict[str, str] = {}

        def do(name: str, step: Any) -> None:
            try:
                if step() is False:
                    left[name] = _NO_TIME
            except Exception as e:
                left[name] = _code(e)
        do("plan", self.plan)
        do("sign-in", self.sign_in)
        do("list", self.off_the_beta_list)
        do("videos", self.videos)
        if not left:
            do("account", self.account)
        if not self.row.get("done_at") and (not left
                                            or any(self.did.values())):
            print(f"[accounts] an account goes: {self.did}, "
                  + (f"left: {left}" if left else "done"), flush=True)
        return left

    def plan(self) -> None:
        self.did["subscriptions"] = orders._end_everything(self.user_id)
        if self.row.get("contract"):
            self.confirm()

    def confirm(self) -> None:
        """The plan has ended: queue the one mail that says so, once however
        often this is repeated. finish() or the loop sends it."""
        sub_id = self.row["contract"]
        contract = contracts.contract_get(sub_id)
        mine = contracts.orders_of(self.user_id)
        order = contract and contracts.in_force(contract, mine)
        if order:
            # Paid, and it ended with the contract before it had started: a
            # new plan, or a change of the one that ran.
            unused = next((o for o in mine if o["subscription_id"] == sub_id
                           and o["end_reason"] == contracts.NEVER_STARTED
                           and o["ended_at"] == contract["ended_at"]), None)
            until = self.row.get("withdraw")
            if (unused is order or until and until < contract_math.day_of(
                    time.time()).isoformat()):  # Stripe was silent for days
                until = None
            mail = mail_texts.account_deleted(
                order, self.row["lang"], withdraw=bool(until),
                until=date.fromisoformat(until) if until not in (
                    None, _OPEN) else None, unused=unused)
            try:
                accounts._tx(lambda conn: mailer.enqueue_tx(
                    conn, "account_deleted",
                    self.row.get("to") or order["email"] or "", mail,
                    key=f"account_deleted:{sub_id}", user_id=self.user_id,
                    order_id=order["id"]))
            except mailer.MailRefused as e:
                mailer._error(f"account_deleted can't be sent ({e})")
        if contract is not None:
            lost_sign_ins.settled(contract)
        gone_accounts.note(self.user_id, contract=None, to=None, lang=None,
                           withdraw=None)

    def sign_in(self) -> None:
        if self.row.get("signed_out"):
            return
        if _at_clerk(self.user_id) and not identity.delete_user(self.user_id):
            raise HTTPException(502, "clerk_unavailable")
        gone_accounts.note(self.user_id, signed_out=True)

    def off_the_beta_list(self) -> None:
        """The rows this account was the last to sign in with, and the one of
        its address unless another account uses it (two spellings of one Gmail
        mailbox), or nobody has confirmed it: then it can be somebody else's,
        whose approval it is. Deleted, not only marked as removed: they hold
        the address. Once the account is gone only what still names it: the
        owner may have let the address in again, for another account."""
        key = identity.cached(self.user_id).email_norm
        rows = [b["email_norm"] for b in accounts.beta_list()
                if b["user_id"] == self.user_id or (
                    key is not None and b["email_norm"] == key and (
                        b["user_id"] is None
                        or accounts.get_user(b["user_id"]) is None))]
        if rows:
            accounts.beta_remove(rows, forget=True)

    def videos(self) -> bool:
        from backend import main  # imports this module
        media = main.delete_user_media(self.user_id, self.until)
        self.did.update(projects=media["jobs"], uploads=media["uploads"])
        return not media["left"]

    def account(self) -> None:
        prefs.delete(self.user_id)
        accounts.delete_user(self.user_id)


_NO_TIME = "no time"


def _note(row: dict[str, Any], left: dict[str, str]) -> None:
    """When the loop looks again. The owner hears once a day of a deletion
    that hangs for an hour (an ERROR line)."""
    now, user_id = time.time(), row["id"]
    if not left:
        done = row.get("done_at") or now
        if now - done >= gone_accounts.KEEP_S:
            gone_accounts.forget(user_id)
        else:
            gone_accounts.note(user_id, done_at=done, next_at=now + _HOUR_S,
                               tries=None, said_at=None)
        return
    tries, wait = row.get("tries") or 0, 0.0
    if set(left.values()) != {_NO_TIME}:
        wait = _REPEAT_S[tries] if tries < len(_REPEAT_S) else _HOUR_S
        tries += 1
    begun = row.get("at") or now
    age = now - begun
    loud = age >= _HOUR_S and now - (row.get("said_at") or 0
                                     ) >= _ALARM_EVERY_S
    gone_accounts.note(
        user_id, tries=tries, **({"said_at": now} if loud else {}),
        # (Not while finish() may still be at it.)
        next_at=max(now + wait, begun + _FIRST_LOOK_S))
    if loud:
        line = (f"[accounts] a deletion hangs for {age / 3600:.0f} h: "
                + ", ".join(f"{name} {why}" for name, why in left.items()))
        print(line, flush=True)
        logging.getLogger("backend.accounts").error(line)


def _code(e: Exception) -> str:
    """A code, a status or the class, never a message."""
    if isinstance(e, HTTPException):
        return str(e.detail["code"] if isinstance(e.detail, dict)
                   else e.detail)
    return billing._code(e)


_working_lock = threading.Lock()
_working: set[str] = set()


@contextmanager
def _alone(user_id: str) -> Iterator[bool]:
    """One worker of this process at a time (two do no harm, only twice the
    work)."""
    with _working_lock:
        mine = user_id not in _working
        _working.add(user_id)
    try:
        yield mine
    finally:
        if mine:
            with _working_lock:
                _working.discard(user_id)


# ── the minute loop ──────────────────────────────────────────────────


def run_due(now: float, until: float) -> int:
    """Deletions that aren't finished, and another look at those that are
    (contract_loop.py, also while nothing is sold). How many ended."""
    ended = 0
    for row in gone_accounts.due(now):
        if time.monotonic() >= until:
            break
        ended += _on(row["id"], until)["done"] and not row.get("done_at")
    return ended
