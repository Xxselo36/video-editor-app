"""Customers who can't sign in any more, because their account is gone at
Clerk: somebody deleted it there by hand. Our own button ends the plan first
(account_deletion.py); there nothing does, and Clerk tells nobody. The plan
would be charged for good, for an account nobody can use or cancel in.

So Clerk is asked, once an hour, about accounts with a running contract and
no others. "Not found" counts when it comes twice, an hour apart, and only
from a Clerk that finds somebody else: with a key of another Clerk instance
it finds none of ours. Then it is a case for the owner (sign_in_gone,
declarations.py), who can end the contract and give money back. Is the
account there again after all, the case settles itself (back); and nothing
ends before Clerk was asked once more (gone).

Which accounts weren't found once is one row in the accounts database
("lost_sign_ins"), so a deploy in between changes nothing. Logs name nobody.
"""
from __future__ import annotations

import logging
import time
from collections import deque
from typing import Any, Iterable

from backend import access, accounts, contracts, gone_accounts, identity
from backend.meta_row import MetaRow

ROUND_S = 3600.0
# Two answers are an hour apart, give or take where in its round an account
# comes.
_APART_S = 3000.0

# {user id: when Clerk first didn't have it}
_missing = MetaRow(lambda: "lost_sign_ins")


class _Round:
    """One hour's questions: the contracts still to ask about, those whose
    account wasn't found, and whether one was."""

    def __init__(self) -> None:
        self.at = float("-inf")         # monotonic
        self.left: deque[dict[str, Any]] = deque()
        self.missed: list[dict[str, Any]] = []
        self.found = False


_round = _Round()


def run_due(now: float, until: float) -> int:
    """The minute loop: goes on with the hour's round until time.monotonic()
    reaches `until`; what wasn't found is looked at when everybody has been
    asked about. How many new cases."""
    if not _round.left and not _round.missed:
        if time.monotonic() - _round.at < ROUND_S:
            return 0
        _round.at, _round.found = time.monotonic(), False
        _round.left.extend(contracts.contracts_running())
        _settle(_round.left)
    while _round.left:
        if time.monotonic() >= until:
            return 0
        contract = _round.left[0]
        # (One that we are deleting ourselves ends its plan by itself.)
        if gone_accounts.get(contract["user_id"]) is None:
            says = identity.ask(contract["user_id"])
            if says == "silent":
                return 0        # here again next minute
            if says == "there":
                _round.found = True
                if contract["user_id"] in _missing.read():
                    back(contract)
            elif says == "gone":
                _round.missed.append(contract)
            # ("unclear": the next round asks about this one again. It must
            # not keep the others from their turn.)
        _round.left.popleft()
    ours = bool(_round.missed) and (_round.found or _knows_the_owner())
    if ours is None:
        return 0
    missed, _round.missed = _round.missed, []
    if missed and not ours:
        _not_ours()
        return 0
    return sum(_not_there(contract, now) for contract in missed)


def _knows_the_owner() -> bool | None:
    """Everybody we asked about is missing: does this Clerk have the owner's
    account? None: nobody gets an answer now."""
    says = [identity.ask(uid) for uid in sorted(access.owner_ids())]
    return True if "there" in says else None if "silent" in says else False


def _not_ours() -> None:
    print("[accounts] Clerk finds none of our accounts: is "
          "CLERK_SECRET_KEY another instance's?", flush=True)


def gone(user_id: str) -> bool | None:
    """Has this account lost its sign-in? For what the owner decides about
    it. That Clerk doesn't find it counts only from ours, which has the
    owner's account. None: it doesn't say, or isn't ours."""
    there = identity.known(user_id)
    if there is not False:
        return None if there is None else False
    ours = _knows_the_owner()
    if ours is False:
        _not_ours()
    return ours or None


def back(contract: dict[str, Any]) -> None:
    """A contract's account is there (again): off the owner's list, and that
    it was missing is forgotten. (In this order: what stays behind when the
    process ends in between, the next round finishes.)"""
    settled(contract)
    _missing.write(**{contract["user_id"]: None})


def settled(contract: dict[str, Any]) -> None:
    """Nobody has to end this contract by hand any more."""
    contracts.cases_settled("sign_in_gone", order_id=contract["order_id"])


def _not_there(contract: dict[str, Any], now: float) -> bool:
    """Once: remembered. Twice: a case, unless there was one or the contract
    has ended meanwhile. One for as long as it is missing: gone another time,
    after it was there again, it is another one."""
    user_id, sub_id = contract["user_id"], contract["subscription_id"]
    since = _missing.read().get(user_id)
    if since is None:
        _missing.write(**{user_id: now})
        return False
    if (now - since < _APART_S
            or (contracts.contract_get(sub_id) or contract)["ended_at"]
            or not contracts.case_add(
                "sign_in_gone", key=f"{sub_id}:{since:.0f}", user_id=user_id,
                now=now, order_id=contract["order_id"],
                subscription_id=sub_id)):
        return False
    line = "[accounts] a customer's sign-in is gone, the plan runs on"
    print(line, flush=True)
    logging.getLogger("backend.accounts").error(line)
    return True


def _settle(running: Iterable[dict[str, Any]]) -> None:
    """A contract that is over needs no hand any more, however it ended."""
    running = list(running)
    over = set(_missing.read()) - {c["user_id"] for c in running}
    if over:
        _missing.write(**dict.fromkeys(over))
    subs = {c["subscription_id"] for c in running}
    for case in accounts._read(
            "SELECT order_id, subscription_id FROM declarations WHERE "
            "needs = ? AND handled_at IS NULL", ("sign_in_gone",)):
        if case["subscription_id"] not in subs:
            settled(case)


def _reset_for_tests() -> None:
    global _round
    _missing.forget()
    _round = _Round()
