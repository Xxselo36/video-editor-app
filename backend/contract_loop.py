"""The contracts' minute loop: what an event, a page or an answer didn't
get done is done here, again and again, until it is.

A webhook can come late, twice or never, Stripe or the mail service can be
down, this process can die between two steps. Every step is therefore
written down first (next_at on its row) and repeated from here: mails that
aren't out, orders nobody paid, declared ends Stripe doesn't have yet,
refunds, changes of plan that wait for the bank, accounts that are being
deleted.

Runs in the leader only (backend/main.py _QueueOps.periodic, "contracts",
every minute, in a thread of its own); without the task queue there is one
process, and a thread of it runs loop(). Two of them side by side for a
moment (a deploy) do no harm: every step is a claim or a compare-and-set.

Nothing happens while billing is off, but for two things: accounts are
deleted (account_deletion.py), and with a new STRIPE_SECRET_KEY the server
sets up Stripe first (stripe_setup.install_due), which switches billing on.
"""
from __future__ import annotations

import logging
import time

from backend import (account_deletion, billing, declarations, lost_sign_ins,
                     mailer, orders, plan_change, refunds, stripe_setup)

PERIOD_S = 60.0
# One run ends by then and goes on next minute: a process that isn't the
# leader any more is done with it soon (backend/leader.py asks before each).
BUDGET_S = 40.0
# Of it for deleting accounts, whose videos can be many.
DELETING_S = 10.0
# In this order: a mail that gets out unlocks an order; a subscription has
# to end before its refund goes.
PARTS = (mailer, orders, plan_change, declarations, refunds, stripe_setup,
         lost_sign_ins)


def run_once(now: float | None = None) -> dict[str, int]:
    """One round: every part's run_due(now, until), which does what is due,
    one row after the other, until time.monotonic() reaches `until`, and
    says how many rows it got done.

    A part keeps a failure with its row (next_at, tries) and goes on with
    the next; only when Stripe is out (BillingProviderError.outage) it
    lets that through, and the round ends: the others would only wait for
    the same silence. Anything else that gets out of a part is a bug: one
    ERROR line, and the other parts still run."""
    now = time.time() if now is None else now
    until = time.monotonic() + BUDGET_S
    done: dict[str, int] = {}
    # (On its own: whether Stripe answers matters to some of them only.)
    n = billing._guarded("deleting accounts", lambda: account_deletion.run_due(
        now, time.monotonic() + DELETING_S))
    if n:
        done["account_deletion"] = n
    billing._guarded("setting up Stripe",
                     lambda: stripe_setup.install_due(now))
    for part in PARTS if billing.enabled() else ():
        name = part.__name__.rpartition(".")[2]
        if time.monotonic() >= until:
            break
        try:
            n = int(part.run_due(now, until) or 0)
        except billing.BillingProviderError as e:
            if e.outage:
                print(f"[contracts] {name}: Stripe doesn't answer "
                      f"({e.status}), again in a minute", flush=True)
                break
            _error(f"{name} failed: Stripe {e.status}")
            continue
        except Exception as e:
            _error(f"{name} failed: {type(e).__name__}")
            continue
        if n:
            done[name] = n
    if done:
        print("[contracts] " + ", ".join(
            f"{name} {n}" for name, n in done.items()), flush=True)
    return done


def loop() -> None:
    """Daemon thread of a deployment without the task queue (started by
    main.lifespan, like billing.reconcile_loop)."""
    while True:
        time.sleep(PERIOD_S)
        try:
            run_once()
        except Exception as e:
            _error(f"the loop failed: {type(e).__name__}")


def _error(line: str) -> None:
    """The class or a status, never a message: Stripe's quote ids."""
    print(f"[contracts] {line}", flush=True)
    logging.getLogger("backend.contracts").error(f"[contracts] {line}")
