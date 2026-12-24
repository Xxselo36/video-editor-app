"""The stub backend sells (stub_server.py, whose header says what a test may
set and ask): the server's own orders, contracts, declarations and mails,
with fakes.FakeStripe and fakes.FakeMail where Stripe and the mail service
would be, for the whole process. Clerk is asked when an account is deleted and
has every one until then.

Customers and the owner's cases come about as real ones do, through the
functions the routes call; made up is only their past, the day they ordered
(fakes.running_contract). So whatever a page is shown is an answer the
server gives.

Stripe's own pages are played here: every address the server hands out for
paying, approving a payment and the customer portal leads to one below
/_test/stripe (our()). What happens there or in a seed reaches the webhook
as Stripe's signed events, at once (hear()).
"""
from __future__ import annotations

import contextlib
import hashlib
import html
import os
import threading
import time
import weakref
from datetime import timedelta
from typing import Any, Callable, Iterator

from fastapi import Body, FastAPI, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.testclient import TestClient
from starlette.background import BackgroundTask

import fakes
from backend import main as M
from backend import (accounts, billing, contract_deps, contract_loop,
                     contract_math, contracts, declarations, guard, identity,
                     lost_sign_ins, mailer, orders, plan_change, sale_switch,
                     stripe_setup, stripe_store)
from backend.auth import User

# Customers in every state a page has to show → how many days ago they
# ordered unless a test says otherwise. None: the state itself decides.
STATES: dict[str, float | None] = {
    "open": None,       # ordered, not paid
    "paid": None,       # paid, the contract mail isn't out: no minutes yet
    "active": 7,        # 64 minutes used. `days` 14: the last one to withdraw
                        # on, 20: too late, wherever weekends and holidays lie
    "ending": 21,       # cancelled, runs to the end of the paid month
    "unpaid": None,     # the month is over, the next one's payment failed
    "smaller": 7,       # a smaller plan is booked for the next month
    "asking": 7,        # wants a bigger plan, the bank hasn't approved it
    "changed": 7,       # has changed to a bigger plan just now
    "credited": 7,      # withdrew that change: no bigger plan this month
    "withdrawn": 3,     # withdrew the contract
    "former": None,     # cancelled, over for three days
    "bounced": None,    # bought just now; the contract mail came back
}
BIGGER = {"starter": "pro", "pro": "studio"}
SMALLER = {"pro": "starter", "studio": "pro"}
# The plans a change can start from; every other state goes with each.
PLANS_FOR = {"smaller": SMALLER, "asking": BIGGER, "changed": BIGGER,
             "credited": BIGGER}

DAY = 86400.0
# The machine's own clock (Selling.later() puts another in its place).
_clock = time.time
# Stripe's pages → ours (FakeStripe's addresses, fakes.py).
_PAGES = (("https://checkout.stripe.com/c/pay/", "pay"),
          ("https://invoice.stripe.com/i/", "invoice"),
          ("https://billing.stripe.com/p/session/", "portal"))
# What gives out such an address: {…, "url"} or the address itself.
_GIVE_ADDRESSES = ((orders, "place"), (orders, "pay_again"),
                   (plan_change, "place"), (billing, "portal_url"))
# Everything of the server a Selling replaces.
PATCHED = ((billing, "_send"), (mailer, "_send"), (identity, "_ask"),
           (time, "time"), (contract_loop, "loop"), *_GIVE_ADDRESSES,
           (BackgroundTask, "__init__"), (BackgroundTask, "__call__"))
# Everything works: what a test may change of the two services.
_STRIPE_WORKS = {"down": False, "offline": False, "unheard": False,
                 "needs_approval": False, "card_declined": False,
                 "refund_status": "succeeded", "_refuse": {}}
_MAIL_WORKS = {"down": False, "offline": False, "refuse": None,
               "only_sends": False}


def _settings(web: str, sandbox: bool) -> dict[str, str]:
    """Everything a deployment needs to sell (orders.sale_problem() is
    None), as conftest's fixture shop sets it."""
    return {
        "STRIPE_SECRET_KEY": "sk_test_dummy" if sandbox else "sk_live_dummy",
        "STRIPE_WEBHOOK_SECRET": fakes.WEBHOOK_SECRET,
        **{f"STRIPE_PRICE_{plan.upper()}": price
           for plan, price in fakes.PRICES.items()},
        "RESEND_API_KEY": "re_dummy",
        "CLEO_MAIL_FROM": "CleoCuts <hallo@example.com>",
        **{f"CLEO_OPERATOR_{k}": v for k, v in fakes.OPERATOR.items()},
        "CLEO_APP_URL": web,
        # what the order page promises (contract_texts.rules_broken)
        "CLEO_STORAGE_RULE": "on", "CLEO_UPLOAD_MODE": "multipart",
        "CLEO_MAX_MINUTES_LIGHT": "60",
    }


class Selling:
    """`web`: where the web app is (the addresses Stripe sends people back
    to), `api`: where this stub is (its pages in Stripe's place)."""

    def __init__(self, web: str, api: str) -> None:
        self.web, self.api = web, api
        self.client = TestClient(M.app)
        # The fakes aren't made for two requests at once. Never held while
        # events go out: the webhook asks Stripe from another thread.
        self.lock = threading.RLock()
        self.ahead = 0.0
        self._before: dict[str, str | None] = {}
        self._new_fakes()
        billing._send = self._one_by_one(lambda: self.stripe)
        mailer._send = self._one_by_one(lambda: self.mail)
        identity._ask = self._clerk
        # (Rounds only when a test asks for one: /_test/loop.)
        contract_loop.loop = lambda: None
        for module, name in _GIVE_ADDRESSES:
            setattr(module, name, self._to_ours(getattr(module, name)))
        self._after: weakref.WeakSet[BackgroundTask] = weakref.WeakSet()
        self._watch_after()

    def _watch_after(self) -> None:
        """Keep count of what the server does after an answer: mails, and
        what Stripe has to hear of a declaration."""
        init, run = BackgroundTask.__init__, BackgroundTask.__call__

        def added(task: BackgroundTask, *args: Any, **kwargs: Any) -> None:
            init(task, *args, **kwargs)
            self._after.add(task)

        async def done(task: BackgroundTask) -> None:
            try:
                await run(task)
            finally:
                self._after.discard(task)

        BackgroundTask.__init__, BackgroundTask.__call__ = added, done

    def _settle(self) -> None:
        """Wait until that is done: before a test looks at what came of its
        last step, lets something happen or changes how it all behaves."""
        end = time.monotonic() + 10
        while self._after:
            if time.monotonic() > end:
                raise TimeoutError("stub: the server is still at work 10 s "
                                   "after its answer")
            time.sleep(0.01)

    def _new_fakes(self) -> None:
        self.stripe, self.mail = fakes.FakeStripe(), fakes.FakeMail()
        self.stripe.sell()
        self.clerk_down = self.clerk_keeps = False
        self.clerk_gone: set[str] = set()

    def _clerk(self, user_id: str, method: str, timeout: float
               ) -> dict[str, Any] | None:
        """identity._ask as Clerk answers it."""
        if self.clerk_down or (self.clerk_keeps and method == "DELETE"):
            return None
        if method == "DELETE":
            self.clerk_gone.add(user_id)
        return {"id": user_id, "deleted": user_id in self.clerk_gone}

    def _one_by_one(self, fake: Callable[[], Any]) -> Callable[..., Any]:
        def send(req: Any, timeout: float) -> Any:
            with self.lock:
                return fake()(req, timeout)
        return send

    def _to_ours(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        def run(*args: Any, **kwargs: Any) -> Any:
            got = fn(*args, **kwargs)
            return ({**got, "url": self.our(got["url"])}
                    if isinstance(got, dict) else self.our(got))
        return run

    def our(self, text: str | None) -> str | None:
        """`text` with Stripe's pages replaced by ours."""
        for theirs, name in _PAGES if text else ():
            text = text.replace(theirs, f"{self.api}/_test/stripe/{name}/")
        return text

    # ── on, off, and how the two services behave ──

    @property
    def on(self) -> str | None:
        """"live", "sandbox" or None: what the server's key says."""
        if not billing.enabled():
            return None
        return "sandbox" if accounts.test_mode() else "live"

    def info(self) -> dict[str, Any]:
        """`sale`: why nothing can be ordered (orders.sale_problem)."""
        return {"on": self.on, "sale": orders.sale_problem() if self.on
                else None}

    def _set(self, name: str, value: str | None) -> None:
        self._before.setdefault(name, os.environ.get(name))
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value

    def switch_off(self) -> None:
        """Billing off, every setting as it was before."""
        self._settle()
        for name, was in list(self._before.items()):
            self._set(name, was)
        self._before.clear()

    def switch_on(self, sandbox: bool, started: bool = True) -> None:
        for name, value in _settings(self.web, sandbox).items():
            self._set(name, value)
        if started:                     # by the owner, for everybody
            sale_switch.put(True, time.time(), "owner")

    def reset(self) -> None:
        """As the stub started: off, nobody has ever ordered, Stripe and the
        mail service know nothing."""
        self.switch_off()
        self.ahead, time.time = 0.0, _clock
        for table in (*contracts.COLUMNS, "subscriptions", "billing_events"):
            accounts._tx(lambda conn, t=table: conn.execute(
                f"DELETE FROM {t}"))
        accounts._tx(lambda conn: conn.execute(
            "DELETE FROM meta WHERE key IN (?, ?, ?) OR key LIKE ?",
            (plan_change._COMPARED, "sale", "lost_sign_ins", "mail_key:%")))
        self._new_fakes()
        self._forget()

    @staticmethod
    def _forget() -> None:
        """What this process has kept in mind."""
        billing._price_cache.clear()
        billing._refresh_tried.clear()
        for module in (orders, contract_deps, mailer, stripe_setup,
                       sale_switch, lost_sign_ins):
            module._reset_for_tests()

    def apply(self, plan: dict[str, Any]) -> dict[str, Any]:
        """The checked "selling" part of a POST /_test/config body
        (stub_server._check_selling). Customers and cases are what was
        before: they come about while everything works, then the settings
        and the two services become what the body says. {on, sale,
        customers: {id: the newest order's id}, cases: {kind: the case's
        id}}."""
        self._settle()
        if plan["on"]:
            self.switch_on(sandbox=plan["on"] == "sandbox",
                           started=plan["on"] is True)
        env = dict(plan["env"])
        if "CLEO_BILLING_TESTERS" in env:       # who may order at all
            self._set("CLEO_BILLING_TESTERS", env["CLEO_BILLING_TESTERS"])
        with (self._while(self.stripe, **_STRIPE_WORKS),
              self._while(self.mail, **_MAIL_WORKS)):
            customers = {c["id"]: self.customer(
                c["id"], c["state"], c["plan"], c["days"])
                for c in plan["customers"]}
            cases = {kind: self.case(kind) for kind in plan["cases"]}
        for name, value in env.items():
            self._set(name, value)
        with self.lock:
            vars(self.stripe).update(plan["stripe"])
            vars(self.mail).update(plan["mail"])
        if "only_sends" in plan["mail"]:    # another key: looked at anew
            mailer._rights.write(reads=None, asked_at=None)
            mailer._look_at_key(time.time())
        self.clerk_down = plan["clerk"].get("down", self.clerk_down)
        self.clerk_keeps = plan["clerk"].get("keeps", self.clerk_keeps)
        if plan["clerk"].get("back"):
            self.clerk_gone.clear()
        billing._price_cache.clear()
        if customers or cases:
            # What an account and an address may do in an hour is the
            # test's own to use up.
            contract_deps._reset_for_tests()
        return {**self.info(), "customers": customers, "cases": cases}

    # ── what Stripe tells, and the minute loop ──

    def hear(self) -> list[str]:
        """Everything that happened at Stripe since the last time reaches the
        webhook, in order, with what that makes happen there. What isn't
        taken (Stripe or the mail service is down) comes again next time,
        as at Stripe; while it is `unheard`, nothing does. The types that
        were taken."""
        self._settle()
        told, left = [], []
        if self.stripe.unheard:
            with self.lock:
                self.stripe.events.clear()
        while billing.enabled():
            with self.lock:
                if not self.stripe.events:
                    break
                event = self.stripe.events.pop(0)
            if fakes.post_event(self.client, *event).status_code == 200:
                told.append(event[0])
            else:
                left.append(event)
        with self.lock:
            self.stripe.events[:0] = left
        return told

    def loop(self, ahead_s: float = 0.0) -> dict[str, int]:
        """One round of the contracts' minute loop, as if `ahead_s` seconds
        had gone by: what is due by then is done."""
        self.hear()
        done = contract_loop.run_once(time.time() + ahead_s)
        self.hear()
        return done

    def later(self, days: float) -> None:
        """From now on it is `days` days later, for the server and at Stripe:
        every paid month that is over by then is charged anew or was the last
        one, and what is due is done. (The loop only looks ahead; here the
        time has gone by.)"""
        self._settle()
        self.ahead += days * DAY
        time.time = lambda: _clock() + self.ahead
        with self.lock:
            for sub in list(self.stripe.subs.values()):
                while (sub["status"] != "canceled" and time.time()
                       >= sub["items"]["data"][0]["current_period_end"]):
                    self.stripe.renew(sub["id"])
        self.loop()

    # ── what a test looks at ──

    def mails(self, to: str | None = None) -> list[dict[str, Any]]:
        """The mails that went out, oldest first."""
        self._settle()
        return [{"id": m.id, "to": m.to, "subject": m.subject,
                 "text": self.our(m.text), "html": self.our(m.html),
                 "attachments": [
                     {"name": name, "size": len(content),
                      "sha256": hashlib.sha256(content).hexdigest()}
                     for name, content in m.attachments.items()]}
                for m in list(self.mail.sent) if to in (None, m.to)]

    def books(self, user_id: str) -> dict[str, Any]:
        """An account as we and as Stripe have it: {plan: what it may use
        now, orders, stripe: its subscriptions with every cent that was
        paid and that went back}."""
        self._settle()
        ent = accounts.entitlement(user_id)
        with self.lock:
            subs = [s for s in self.stripe.subs.values()
                    if s["metadata"].get("user_id") == user_id]
            at_stripe = [{
                "status": s["status"], "ends_at": accounts.iso(s["cancel_at"]),
                "plan": billing.plan_for_price(
                    s["items"]["data"][0]["price"]["id"]),
                **dict(zip(("paid", "back"), self._money(s["id"])))}
                for s in subs]
        return {"plan": ent.plan if ent else None,
                "orders": [{k: o[k] for k in (
                    "id", "kind", "state", "plan", "end_reason")}
                    for o in contracts.orders_of(user_id)],
                "stripe": at_stripe}

    def _money(self, sub_id: str) -> tuple[int, int]:
        of_it = {i["id"] for i in self.stripe.invoices.get(sub_id, [])}
        paid = [self.stripe._paid(pi) for pi, inv in
                self.stripe.payments.items() if inv in of_it]
        return sum(p for p, _ in paid), sum(b for _, b in paid)

    # ── customers ──

    def customer(self, user_id: str, state: str, plan: str,
                 days: float | None) -> str:
        """A customer in one of STATES; the id of their newest order. The
        account's address is <id>@example.com, as the browser suites name
        their accounts (fixtures.ts testEmail)."""
        user = self._account(user_id, f"{user_id}@example.com")
        days = STATES[state] if days is None else days
        getattr(self, f"_{state}")(user, plan, days)
        self.hear()
        return contracts.orders_of(user.id)[0]["id"]

    def _account(self, user_id: str, email: str) -> User:
        accounts.set_identity(user_id, email, True)
        return User(id=user_id, email=email, email_verified=True)

    @contextlib.contextmanager
    def _while(self, fake: Any, **values: Any) -> Iterator[None]:
        """The fake behaves like this for as long as it takes."""
        was = {name: getattr(fake, name) for name in values}
        vars(fake).update(values)
        try:
            yield
        finally:
            vars(fake).update(was)

    @staticmethod
    def _click(page: dict[str, Any]) -> dict[str, Any]:
        """What the web sends for "Zahlungspflichtig bestellen"."""
        return {"plan": page["plan"], "version": page["version"],
                "ticks": {t["key"]: True for t in page["ticks"]},
                "token": contracts.new_id("tab")}

    def _order(self, user: User, plan: str) -> str:
        """Ordered on our page; the session to pay it with."""
        order_id = orders.place(user, self._click(orders.page(user, plan))
                                )["order"]["id"]
        orders.send_received(order_id)
        return contracts.order_get(order_id)["checkout_session"]

    def _pay(self, session_id: str, **who: Any) -> None:
        """Paid on Stripe's page, with the address of the order unless
        another one is typed there."""
        with self.lock:
            session = self.stripe.session(session_id)
            order = contracts.order_get(session["metadata"]["order"])
            self.stripe.pay(session_id, **{"email": order["email"], **who})
        self.hear()

    def _running(self, user: User, plan: str, days: float = 7.0, *,
                 at: float | None = None, used: float = 64.0,
                 **fields: Any) -> dict[str, Any]:
        """A contract from `days` ago (or `at`), `used` minutes of its month
        gone since: the customer of all documents' examples."""
        self.hear()                 # running_contract drops what waits
        now = time.time()
        if at is None:      # by the calendar: summer time ends or begins
            at = (contract_math.berlin(now) - timedelta(days=days)).timestamp()
        with self.lock:
            contract = fakes.running_contract(
                self.stripe, user.id, plan, at=at, email=user.email,
                email_norm=identity.normalize_email(user.email), **fields)
        accounts.charge(contracts.new_id("stub"), user.id, used * 60,
                        enforce=False, now=(at + now) / 2)
        return contract

    @staticmethod
    def _a_month_ago(and_days: float) -> float:
        """The start of a month that was over `and_days` days ago."""
        return accounts.add_months(time.time(), -1) - and_days * DAY

    def _change(self, user: User, plan: str) -> str:
        """Another plan ordered on our page; the change's id."""
        return plan_change.place(user, self._click(
            plan_change.page(user, plan)))["order"]["id"]

    def _declare(self, kind: str, user: User | None, *,
                 email: str | None = None, received_at: float | None = None,
                 **fields: Any) -> str:
        """Cancelled or withdrawn with the form, signed in or (`user` None)
        with an address alone; its id."""
        form = declarations.read_form(kind, {
            "name": "Lena Beispiel", "email": email or user.email,
            "token": contracts.new_id("tab"), **fields},
            signed_in=user is not None)
        got = declarations.declare(
            kind, form, user, via="account" if user else "web",
            received_at=received_at)
        declarations.apply(got["id"])
        return got["id"]

    def _open(self, user: User, plan: str, days: Any) -> None:
        self._order(user, plan)

    def _paid(self, user: User, plan: str, days: Any) -> None:
        session_id = self._order(user, plan)
        with self._while(self.mail, down=True):
            self._pay(session_id)

    def _active(self, user: User, plan: str, days: float) -> None:
        self._running(user, plan, days)

    def _ending(self, user: User, plan: str, days: float) -> None:
        self._running(user, plan, days)
        self._declare("cancel", user)

    def _unpaid(self, user: User, plan: str, days: Any) -> None:
        contract = self._running(user, plan, at=self._a_month_ago(2))
        with self.lock:
            self.stripe.renew(contract["subscription_id"], paid=False)

    def _smaller(self, user: User, plan: str, days: float) -> None:
        self._running(user, plan, days)
        self._change(user, SMALLER[plan])

    def _asking(self, user: User, plan: str, days: float) -> None:
        self._running(user, plan, days)
        with self._while(self.stripe, needs_approval=True):
            self._change(user, BIGGER[plan])

    def _changed(self, user: User, plan: str, days: float) -> str:
        self._running(user, plan, days)
        return self._change(user, BIGGER[plan])

    def _credited(self, user: User, plan: str, days: float) -> None:
        change = self._changed(user, plan, days)
        declarations.act(self._declare("withdraw", user, order=change),
                         "undo_change", {}, "stub")

    def _withdrawn(self, user: User, plan: str, days: float) -> None:
        self._running(user, plan, days)
        self._declare("withdraw", user)

    def _former(self, user: User, plan: str, days: Any) -> None:
        sub_id = self._running(user, plan, at=self._a_month_ago(3)
                               )["subscription_id"]
        with self.lock:
            self.stripe._change(self.stripe.subs[sub_id],
                                {"cancel_at_period_end": "true"})
        self.hear()
        with self.lock:
            self.stripe.renew(sub_id)

    def _bounced(self, user: User, plan: str, days: Any) -> None:
        self._pay(self._order(user, plan))
        with self.lock:
            self.mail.became("bounced")
        # Not the whole loop: it would let in a customer who waits, "paid".
        mailer._follow(time.time() + mailer._FIRST_ASK_S + 60,
                       time.monotonic() + 5)

    # ── the owner's list (design 16): one of every kind ──

    def case(self, kind: str) -> str:
        """The open case of this kind, made if there is none; its id."""
        known = self._listed(kind)
        if known is None:
            getattr(self, f"_case_{kind}")()
            self.hear()
            known = self._listed(kind)
        assert known is not None, f"no case {kind} came about"
        return known

    @staticmethod
    def _listed(kind: str) -> str | None:
        return next((c["id"] for c in contracts.cases()
                     if c["needs"] == kind), None)

    def _lena(self, kind: str, n: str = "") -> User:
        """The account a case is about."""
        return self._account(f"case_{kind}{n}",
                             f"lena.{kind.replace('_', '-')}@example.com")

    def _case_signed_out(self) -> None:
        user = self._lena("signed_out")
        self._running(user, "pro", 3)
        self._declare("withdraw", None, email=user.email)

    def _case_late(self) -> None:
        user = self._lena("late")
        self._running(user, "pro", 20)
        self._declare("withdraw", user)

    def _case_after_change(self) -> None:
        user = self._lena("after_change")
        first = self._running(user, "pro", 10)["order_id"]
        self._change(user, "studio")
        self._declare("withdraw", user, order=first)

    def _case_several(self) -> None:
        for n in ("", "_2"):        # two accounts, one address
            user = self._lena("several", n)
            self._running(user, "starter", 5)
        self._declare("withdraw", None, email=user.email)

    def _case_similar(self) -> None:
        """Bought with a hidden address, cancelled with her own one."""
        self._running(self._lena("similar"), "pro", 10, name="Mia Muster")
        self._declare("cancel", None, name="Mia Muster",
                      email="mia.muster@example.com")

    def _case_no_contract(self) -> None:
        self._declare("withdraw", None, name="Kim Unbekannt",
                      email="lena.unknown@example.com")

    def _case_extraordinary(self) -> None:
        user = self._lena("extraordinary")
        self._running(user, "studio", 10)
        self._declare("cancel", user, type="extraordinary",
                      reason="Der Export bricht seit einer Woche jedes Mal "
                             "ab.")

    def _case_change_withdrawn(self) -> None:
        user = self._lena("change_withdrawn")
        self._declare("withdraw", user, order=self._changed(user, "pro", 10))

    def _case_refund_failed(self) -> None:
        user = self._lena("refund_failed")
        self._running(user, "pro", 5)
        with self._while(self.stripe, refund_status="failed"):
            self._declare("withdraw", user)

    def _case_stripe_failed(self) -> None:
        user = self._lena("stripe_failed")
        sub_id = self._running(user, "pro", 10)["subscription_id"]
        call = f"POST /v1/subscriptions/{sub_id}"
        with self._while(self.stripe, _refuse={call: 403}):
            again = self._declare("cancel", user,
                                  received_at=time.time() - 2 * 3600)
            declarations.apply(again)

    def _case_mail_failed(self) -> None:
        session_id = self._order(self._lena("mail_failed"), "pro")
        with self._while(self.mail, refuse=(422, "validation_error")):
            self._pay(session_id)

    def _case_mail_held(self) -> None:
        user = self._lena("mail_held")
        self._running(user, "pro", 10)
        while contract_deps.receipt_allowed(
                identity.normalize_email(user.email)):
            pass
        self._declare("cancel", user)

    def _case_not_unlocked(self) -> None:
        user = self._lena("not_unlocked")
        order_id = self._running(user, "pro", at=time.time() - 2 * 3600,
                                 notice=False, used=0)["order_id"]
        with self._while(self.mail, down=True):
            orders._do_due(contracts.order_get(order_id), time.time())

    def _case_order_lost(self) -> None:
        user, now = self._lena("order_lost"), time.time()
        with self.lock:
            sub = self.stripe.sub(
                self.stripe._id("sub"), user=user.id,
                customer=self.stripe._id("cus"), created=int(now - DAY),
                period_end=int(accounts.add_months(now - DAY, 1)),
                livemode=not accounts.test_mode())
            sub["metadata"]["order"] = contracts.new_id("o")
            self.stripe._bill(sub, "subscription_create")
        billing.store_subscription(sub, user.id, now)

    def _case_foreign_refund(self) -> None:
        contract = self._running(self._lena("foreign_refund"), "pro", 10)
        with self.lock:
            self.stripe.link_refunds(self._first_invoice(contract), 500)

    def _case_dispute_lost(self) -> None:
        contract = self._running(self._lena("dispute_lost"), "pro",
                                 at=self._a_month_ago(5))
        with self.lock:
            self.stripe.renew(contract["subscription_id"])
        self.hear()
        with self.lock:
            self.stripe.dispute_lost(self._first_invoice(contract))

    def _case_sign_in_gone(self) -> None:
        user = self._lena("sign_in_gone")
        self._running(user, "pro", 10)
        self.clerk_gone.add(user.id)            # by hand, in its dashboard
        with self._while(lost_sign_ins, _knows_the_owner=lambda: True):
            for at in (time.time() - 3600, time.time()):
                lost_sign_ins._reset_for_tests()
                lost_sign_ins.run_due(at, time.monotonic() + 30)

    @staticmethod
    def _first_invoice(contract: dict[str, Any]) -> str:
        return contracts.order_get(contract["order_id"])["invoice_id"]

    def _case_outside_change(self) -> None:
        contract = self._running(self._lena("outside_change"), "pro", 10)
        with self.lock:
            sub = self.stripe.subs[contract["subscription_id"]]
            self.stripe._change(sub, {
                "items": {"0": {"id": sub["items"]["data"][0]["id"],
                                "price": fakes.PRICES["studio"]}},
                "proration_behavior": "always_invoice",
                "billing_cycle_anchor": {"type": "now"},
                "proration_date": str(int(time.time()))})

    def _case_charged_after_end(self) -> None:
        contract = self._running(self._lena("charged_after_end"), "pro",
                                 at=self._a_month_ago(1))
        sub_id = contract["subscription_id"]
        # Cancelled, but Stripe never heard of it.
        accounts._tx(lambda conn: contracts.ending_tx(
            conn, sub_id, contract["period_end"]))
        with self.lock:
            self.stripe.renew(sub_id)

    def _case_invoice_open(self) -> None:
        """Stripe gave up charging a renewal and ended the subscription, but
        won't withdraw its invoice."""
        sub_id = self._running(self._lena("invoice_open"), "pro",
                               at=self._a_month_ago(21))["subscription_id"]
        with self.lock:
            open_one = self.stripe.renew(sub_id, paid=False)["id"]
            self.stripe.give_up(sub_id)
        self.hear()
        with self._while(self.stripe, _refuse={f"{open_one}/void": 400}):
            orders.nothing_to_pay(contracts.contract_get(sub_id)["order_id"])

    def _case_guard_stopped(self) -> None:
        user = self._lena("guard_stopped")
        self._running(user, "studio", 10)
        guard._tell_owner(user.id, "day")

    def _case_portal_open(self) -> None:
        stripe_setup._reset_for_tests()
        with self._while(self.stripe, forbidden={stripe_setup._PATH}):
            stripe_setup.run_due(time.time(), time.monotonic() + 30)
        stripe_setup._reset_for_tests()

    def _case_price_wrong(self) -> None:
        price = self.stripe.prices[fakes.PRICES["studio"]]
        was = dict(price)
        price["tax_behavior"] = "exclusive"
        billing._price_cache.clear()
        stripe_setup._prices(time.time())
        price.update(was)
        billing._price_cache.clear()

    def _case_stripe_broken(self) -> None:
        """Managed Payments was switched off while the sale was on (and on
        again: here orders go on)."""
        with self._while(stripe_setup, wanted=lambda: True):
            stripe_setup._not_yet("managed", "page", 400, time.time())
        stripe_store.write(problem=None, stops=None, tried=None, case=None)

    # ── Stripe's pages ──

    def routes(self, app: FastAPI) -> None:
        for path, method, fn in (
                ("/_test/loop", "POST", self._post_loop),
                ("/_test/later", "POST", self._post_later),
                ("/_test/mails", "GET", self.mails),
                ("/_test/customer/{user_id}", "GET", self.books),
                ("/_test/stripe/pay/{session_id}", "GET", self._pay_page),
                ("/_test/stripe/pay/{session_id}", "POST", self._pay_do),
                ("/_test/stripe/invoice/{n}", "GET", self._invoice_page),
                ("/_test/stripe/invoice/{n}", "POST", self._invoice_do),
                ("/_test/stripe/portal/{customer}", "GET",
                 self._portal_page),
                ("/_test/stripe/portal/{customer}", "POST",
                 self._portal_do)):
            app.add_api_route(path, fn, methods=[method])

    def _post_loop(self, body: dict = Body(default={})) -> dict[str, Any]:
        return {"done": self.loop(float(body.get("ahead_s") or 0))}

    def _post_later(self, body: dict = Body(...)) -> dict[str, Any]:
        self.later(float(body["days"]))
        return {"now": accounts.iso(time.time())}

    def _pay_page(self, session_id: str) -> Response:
        return self._to_pay(self._session(session_id))

    def _pay_do(self, session_id: str, do: str = Form(...),
                email: str = Form(""), name: str = Form("")) -> Response:
        session = self._session(session_id)
        if session["status"] != "open":
            return self._to_pay(session)
        if do == "bank":
            return _page("Your bank asks: is this you?", _form(
                _hidden("email", email) + _hidden("name", name),
                pay="Yes", unproven="No"))
        if do != "pay":
            return self._to_pay(session, "Your card was declined."
                                if do == "refused" else
                                "We are unable to authenticate your payment "
                                "method.")
        self._pay(session_id, name=name or None,
                  **({"email": email} if email else {}))
        return RedirectResponse(session["success_url"], 303)

    def _to_pay(self, session: dict[str, Any], said: str = "") -> Response:
        back = _back(session["cancel_url"])
        if session["status"] != "open":
            return _page("This page is over", back)
        cents = self.stripe.prices[session["_price"]]["unit_amount"]
        order = contracts.order_get(session["metadata"]["order"]) or {}
        return _page(
            f"Pay {cents / 100:.2f} EUR a month", _said(said), _form(
                _typed("E-mail", "email", order.get("email") or "")
                + _typed("Name", "name", "Lena Beispiel"),
                pay="Pay", bank="Pay, the bank asks",
                refused="Pay, the card is refused"), back)

    def _session(self, session_id: str) -> dict[str, Any]:
        if session_id not in self.stripe.sessions:
            raise HTTPException(404, "stub: no such payment page")
        with self.lock:
            return self.stripe.session(session_id)

    def _invoice_page(self, n: str) -> Response:
        return self._to_approve(self._invoice(n))

    def _invoice_do(self, n: str, do: str = Form(...)) -> Response:
        inv = self._invoice(n)
        if inv["status"] != "open" or do == "unproven":
            return self._to_approve(inv, "Not approved.")
        with self.lock:
            (self.stripe.approve if do == "approve"
             else self.stripe.expire_update)(_sub_of(inv))
        self.hear()
        return self._to_approve(inv)

    @staticmethod
    def _to_approve(inv: dict[str, Any], said: str = "") -> Response:
        """A change of plan the bank wants to have approved. Stripe's page
        has no way back either."""
        if inv["status"] != "open":
            return _page(f"Invoice {inv['status']}")
        return _page(
            f"Approve {inv['amount_due'] / 100:.2f} EUR", _said(said),
            _form(approve="Approve", unproven="Not me",
                  expire="Nobody approves it in time"))

    def _invoice(self, n: str) -> dict[str, Any]:
        address = f"{_PAGES[1][0]}{n}"
        found = next((i for of in self.stripe.invoices.values() for i in of
                      if i.get("hosted_invoice_url") == address), None)
        if found is None:
            raise HTTPException(404, "stub: no such invoice")
        return found

    def _portal_page(self, customer: str) -> Response:
        """The customer portal: cancel there, take that back, pay the month
        whose payment failed."""
        parts = []
        for sub in self._subs_of(customer):
            parts.append(_said("Ends with the month" if sub["cancel_at"]
                               else f"Goes on ({sub['status']})"))
            parts.append(_form(_hidden("sub", sub["id"]), cancel="Cancel",
                               keep="Don't cancel", **(
                {"settle": "Pay the open month"}
                if sub["status"] == "past_due" else {})))
        return _page("Customer portal", *parts,
                     _back(f"{self.web}/app/account"))

    def _portal_do(self, customer: str, sub: str = Form(...),
                   do: str = Form(...)) -> Response:
        with self.lock:
            its = self.stripe.subs[sub]
            if do == "settle":
                its["status"] = "active"
                self.stripe._settle_invoice(self.stripe._invoice_by_id(
                    its["latest_invoice"]))
                self.stripe._note("customer.subscription.updated", its)
            else:
                self.stripe._change(its, {
                    "cancel_at_period_end": str(do == "cancel").lower()})
        self.hear()
        return self._portal_page(customer)

    def _subs_of(self, customer: str) -> list[dict[str, Any]]:
        return [s for s in self.stripe.subs.values()
                if s["customer"] == customer and s["status"] != "canceled"]


def _sub_of(inv: dict[str, Any]) -> str:
    return inv["parent"]["subscription_details"]["subscription"]


# ── a page of the stub's ─────────────────────────────────────────────

_STYLE = ("body{font:16px/1.5 system-ui,sans-serif;max-width:26rem;"
          "margin:2rem auto;padding:0 1rem}button,input,a{display:block;"
          "box-sizing:border-box;width:100%;min-height:44px;margin:.5rem 0;"
          "font:inherit}")


def _page(title: str, *parts: str) -> HTMLResponse:
    return HTMLResponse(
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta '
        'name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{title}</title><style>{_STYLE}</style><p>The stub, in "
        f"Stripe's place</p><h1>{title}</h1>{''.join(parts)}")


def _form(fields: str = "", **buttons: str) -> str:
    """The page's form: `do` is the button that was pressed."""
    return '<form method="post">' + fields + "".join(
        f'<button name="do" value="{do}" data-testid="stripe-{do}">{label}'
        "</button>" for do, label in buttons.items()) + "</form>"


def _hidden(name: str, value: str) -> str:
    return (f'<input type="hidden" name="{name}" '
            f'value="{html.escape(value)}">')


def _typed(label: str, name: str, value: str) -> str:
    return (f'<label>{label}<input name="{name}" '
            f'value="{html.escape(value)}"></label>')


def _said(text: str) -> str:
    return f'<p role="status" data-testid="stripe-said">{text}</p>' if text \
        else ""


def _back(address: str) -> str:
    return (f'<a href="{html.escape(address)}" data-testid="stripe-back">'
            "Back</a>")
