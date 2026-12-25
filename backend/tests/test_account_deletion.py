"""Deleting an account (backend/account_deletion.py): who may, what goes and
what stays, and that it ends by itself, whatever happens on the way: the
process ends after any step, Stripe or Clerk falls silent, a video is in
work, a page is still open."""
from __future__ import annotations

import itertools
import logging
import threading
import time
import urllib.error
from types import SimpleNamespace

import pytest

from backend import (account_deletion, accounts, billing, contract_loop,
                     contracts, gone_accounts, guard, identity, main as M,
                     mailer, orders, plan_change, prefs, storage)
from backend.auth import User, download_tokens, media_token, upload_prefix
from backend.jobs import store
from conftest import _reset_phase2_modules, add_sub, clerk_error
from fakes import deliver, post_event

DAY = 86400.0
MON_0912 = 1_797_325_920.0      # Tue 15 December 2026, 10:12 in Germany
ADMIN = {"X-Admin-Token": "admin-token"}

NO_ANSWER = [clerk_error(401), clerk_error(403), clerk_error(429),
             clerk_error(500), TimeoutError("timed out"),
             urllib.error.URLError("connection refused"), b"<html>", b"[]",
             # nothing about this account; and no word of Clerk's at all
             clerk_error(400), clerk_error(404, b"<html>not here"),
             clerk_error(404, b"[]"), clerk_error(404, b"{}")]


@pytest.fixture
def api(shop):
    return shop.stripe


@pytest.fixture
def go(client, bearer, fake_clerk):
    """go(user="user_a", **sent): what the page does for "Konto löschen"
    (POST /me/delete); at Clerk it is Lena's account."""
    fake_clerk.set("user_a", "lena@example.com")
    return lambda user="user_a", **sent: client.post(
        "/me/delete", headers=bearer(user), json={"confirm": True, **sent})


@pytest.fixture
def owner_deletes(client, monkeypatch, fake_clerk):
    """What the owner's button does."""
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "admin-token")
    fake_clerk.set("user_a", "lena@example.com")
    return lambda user="user_a": client.post(
        "/admin/accounts/delete", headers=ADMIN,
        json={"user_id": user, "confirm": True})


@pytest.fixture
def loop(clock):
    """loop(minutes): the minute loop, so many times, time going on."""
    def _loop(minutes: int = 5) -> None:
        for _ in range(minutes):
            clock.forward(60)
            contract_loop.run_once()
    return _loop


def project(owner: str = "user_a", **fields) -> str:
    """A finished project of the account."""
    job = store.create("in.mp4", {}, owner_id=owner)
    now = fields.pop("updated_at", time.time())
    store.update(job.id, **{"status": "awaiting_review", "created_at": now,
                            "updated_at": now, **fields})
    return job.id


def refusal(r) -> tuple:
    body = r.json()
    return r.status_code, body["code"], body.get("params", {})


def mails(kind: str = "account_deleted") -> list[dict]:
    return [dict(m) for m in accounts._read(
        "SELECT * FROM mails WHERE kind = ?", (kind,))]


# ── who may, and what the page has to ask first ──────────────────────


def test_an_account_of_the_closed_beta(client, auth_on, gate, beta_add, go,
                                       bearer, mail_api):
    """Nothing is sold: it goes at once, and no mail goes out."""
    gate("on")
    beta_add("lena@example.com")
    assert client.get("/me", headers=bearer()
                      ).json()["access"]["can_process"] is True
    prefs.put("user_a", {"remove_fillers": True})
    accounts.charge("j1", "user_a", 60, enforce=False)
    mine, others = project(), project("user_b")
    assert go().json() == {"done": True}
    assert accounts.get_user("user_a") is None and store.get(mine) is None
    assert prefs.get("user_a") is None and accounts.get_usage("j1") is None
    assert accounts.beta_get("lena@example.com") is None
    assert store.get(others) is not None
    assert mail_api.sent == [] and mails() == []


def test_only_for_somebody_who_is_signed_in(client, auth_on, monkeypatch):
    sent = {"json": {"confirm": True}}
    assert refusal(client.post("/me/delete", **sent)) == (
        401, "auth_required", {})
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "admin-token")
    assert client.post("/me/delete", headers=ADMIN, **sent
                       ).status_code == 404
    monkeypatch.delenv("CLERK_ISSUER")
    assert client.post("/me/delete", **sent).status_code == 404


@pytest.mark.parametrize("sent", [{}, {"confirm": False}, {"confirm": 1},
                                  {"confirm": "yes"}, {"end_plan": True}])
def test_nothing_goes_without_a_yes(client, auth_on, bearer, sent):
    assert client.get("/me", headers=bearer()).status_code == 200
    assert refusal(client.post("/me/delete", headers=bearer(), json=sent)
                   ) == (400, "invalid_payload", {"field": "confirm"})
    assert accounts.get_user("user_a") and not gone_accounts.get("user_a")


def test_the_owners_own_account_stays(whole, go, owner_deletes, fake_clerk,
                                      monkeypatch):
    monkeypatch.setenv("CLEO_OWNER_EMAILS", "lena@example.com")
    for r in (go(end_plan=True), owner_deletes()):
        assert refusal(r) == (409, "not_deletable", {"reason": "owner"})
    assert whole() == (True, "active") and fake_clerk.asked == []


def test_a_running_plan_is_asked_about_first(client, go, api, add_contract,
                                             clock, bearer, fake_clerk):
    clock.set(MON_0912)
    c = add_contract("user_a", "pro")
    plan = {"plan": "pro", "plan_name": "Pro", "started": True,
            "ends_at": "2027-01-15T09:12:00Z", "cancelled": False,
            "unpaid": False, "withdraw": True, "withdraw_until": "2026-12-29"}
    assert refusal(go()) == (409, "plan_running", plan)
    # Only a clear yes ends it.
    assert refusal(go(end_plan="yes")) == (409, "plan_running", plan)
    # Cancelled: it runs to a later day all the same.
    accounts._tx(lambda conn: contracts.ending_tx(
        conn, c["subscription_id"], c["period_end"]))
    assert refusal(go()) == (409, "plan_running",
                             {**plan, "cancelled": True})
    # After the 14 days there is nothing left to withdraw. (The last one is
    # over at noon, German time: only then it is for everybody.)
    clock.forward(days=15)
    assert refusal(go())[2]["withdraw"] is True
    clock.forward(3 * 3600)
    assert refusal(go()) == (409, "plan_running", {
        **plan, "cancelled": True, "withdraw": False,
        "withdraw_until": None})
    assert api.subs[c["subscription_id"]]["status"] == "active"
    assert client.get("/me", headers=bearer()).status_code == 200
    assert "DELETE" not in dict(fake_clerk.asked)
    # The month is over: nothing to ask about any more.
    clock.set(c["period_end"])
    api.renew(c["subscription_id"])
    assert go().json() == {"done": True}


def test_paid_but_not_started_yet(client, shop, api, click, go):
    """The contract mail isn't out, so the 14 days haven't begun."""
    click(email="lena@example.com")
    shop.mail.down = True
    api.pay()
    # Stripe's event is still on its way: asked, so that there is a plan to
    # ask about.
    status, code, params = refusal(go())
    assert (status, code) == (409, "plan_running")
    assert (params["started"], params["withdraw"], params["withdraw_until"]
            ) == (False, True, None)


def test_with_a_plan_it_ends_at_once(client, shop, api, add_contract, go,
                                     clock):
    clock.set(MON_0912)
    c = add_contract("user_a", "pro", email="lena@example.com",
                     email_norm="lena@example.com")
    accounts.set_identity("user_a", "lena@example.com", True)
    assert go(end_plan=True).json() == {"done": True}
    assert api.subs[c["subscription_id"]]["status"] == "canceled"
    assert contracts.contract_get(c["subscription_id"])["end_reason"] == (
        "account_deleted")
    assert contracts.refunds_of(c["order_id"]) == []    # no money back
    [mail] = shop.mail.sent
    assert mail.to == "lena@example.com"
    assert mail.subject == "Dein Konto ist gelöscht, dein Tarif ist beendet"
    assert "Es wird nichts mehr abgebucht." in mail.text
    assert "bis zum 29. Dezember 2026 widerrufen" in mail.text
    assert "https://cleocuts.com/withdraw" in mail.text


@pytest.mark.parametrize("lang, says", [
    ("en", "Your account is deleted, your plan has ended"),
    ("de", "Dein Konto ist gelöscht, dein Tarif ist beendet"),
    ("fr", "Dein Konto ist gelöscht, dein Tarif ist beendet"),
    (["en"], "Dein Konto ist gelöscht, dein Tarif ist beendet")])
def test_the_mail_in_the_language_of_the_page(shop, add_contract, go, lang,
                                              says):
    add_contract("user_a", "pro")
    assert go(end_plan=True, lang=lang).json()["done"] is True
    assert [m.subject for m in shop.mail.sent] == [says]


def test_too_late_to_withdraw(shop, add_contract, go, clock):
    add_contract("user_a", "pro", at=clock.now - 20 * DAY)
    assert go(end_plan=True).json()["done"] is True
    [mail] = shop.mail.sent
    assert "iderrufen" not in mail.text and "/withdraw" not in mail.text


def test_what_the_mail_says_about_withdrawing_is_true(
        client, shop, add_contract, go, clock, monkeypatch):
    """Without an account, with the address the mail names: it comes to the
    owner with the money that is due, and goes back."""
    clock.set(MON_0912)
    c = add_contract("user_a", "pro", email="old@example.com",
                     email_norm="old@example.com")
    accounts.set_identity("user_a", "lena@example.com", True)
    clock.forward(days=1)
    assert go(end_plan=True).json()["done"] is True
    assert "old@example.com" in shop.mail.last().text
    clock.forward(days=5)
    r = client.post("/contract/withdraw", json={
        "name": "Lena Beispiel", "email": "old@example.com", "lang": "de",
        "token": "t" * 20})
    assert r.status_code == 200, r.text
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "admin-token")
    [case] = client.get("/admin/contracts?view=open", headers=ADMIN
                        ).json()["cases"]
    # One of 31 days: it ended with the account, not with this.
    assert (case["proposal"]["days"], case["proposal"]["back"]) == (1, 2902)
    assert client.post("/admin/contracts/act", headers=ADMIN, json={
        "id": case["id"], "action": "withdraw_now"}).status_code == 200
    assert [x["amount"] for x in contracts.refunds_of(c["order_id"])] == [2902]


def test_somebody_who_never_bought_gets_no_mail(shop, go):
    accounts.set_identity("user_a", "lena@example.com", True)
    assert go(end_plan=True).json()["done"] is True
    assert shop.mail.sent == []


# ── nothing has begun ────────────────────────────────────────────────


@pytest.fixture
def whole(shop, api, add_contract, beta_add, clock):
    """Lena's account with a bit of everything; whole(): is all of it still
    there? And does her subscription run?"""
    c = add_contract("user_a", "pro", email="lena@example.com",
                     email_norm="lena@example.com")
    accounts.set_identity("user_a", "lena@example.com", True)
    beta_add("lena@example.com", activated_at=clock.now, user_id="user_a")
    prefs.put("user_a", {"remove_fillers": True})
    contracts.credit_add("user_a", 60, period="now", reason="x",
                         created_by="svc")
    job = project()

    def _whole() -> tuple[bool, str]:
        there = [accounts.get_user("user_a"), store.get(job),
                 accounts.beta_get("lena@example.com"), prefs.get("user_a"),
                 contracts.credits_of("user_a")]
        assert all(there) or not any(there), there
        return all(there), api.subs[c["subscription_id"]]["status"]
    return _whole


@pytest.mark.parametrize("how", ["down", "offline"])
def test_nothing_begins_while_stripe_is_out(client, whole, api, go, bearer,
                                            how, fake_clerk):
    setattr(api, how, True)
    assert refusal(go(end_plan=True)) == (502, "bad_gateway", {})
    assert whole() == (True, "active") and fake_clerk.asked == []
    assert gone_accounts.get("user_a") is None
    assert client.get("/me", headers=bearer()).status_code == 200
    setattr(api, how, False)
    assert go(end_plan=True).json() == {"done": True}
    assert whole() == (False, "canceled")


@pytest.mark.parametrize("said", NO_ANSWER, ids=repr)
def test_nothing_begins_while_clerk_is_out(client, whole, go, fake_clerk,
                                           said, capsys, bearer):
    """Asked first, so that nobody's plan ends for a deletion that can't be
    done."""
    fake_clerk.says["GET"] = said
    assert refusal(go(end_plan=True)) == (502, "clerk_unavailable", {})
    assert whole() == (True, "active")
    assert gone_accounts.get("user_a") is None
    assert client.get("/me", headers=bearer()).status_code == 200
    assert [method for method, _ in fake_clerk.asked] == ["GET"]
    log = capsys.readouterr().out
    assert "[identity] Clerk doesn't answer a GET" in log
    assert "@" not in log and "user_a" not in log
    fake_clerk.says.clear()
    assert go(end_plan=True).json() == {"done": True}
    assert whole() == (False, "canceled")


def nobody_here(monkeypatch):
    """CLERK_SECRET_KEY is the one of another Clerk instance: it answers,
    and has none of our accounts."""
    def send(req, timeout):
        raise clerk_error(404)
    monkeypatch.setattr(identity, "_send", send)


def test_nothing_begins_with_the_key_of_another_clerk(
        client, whole, go, owner_deletes, owner_email, fake_clerk, bearer,
        monkeypatch, capsys, caplog):
    """Whoever deletes their account is signed in, so ours has it. And for
    the owner's button it doesn't count that this one misses the account
    when it misses the owner's as well. Everything would go here, and the
    sign-in stay there."""
    accounts.set_identity("user_owner", owner_email, True)
    with monkeypatch.context() as wrong:
        nobody_here(wrong)
        for delete in (lambda: go(end_plan=True), owner_deletes):
            assert refusal(delete()) == (502, "clerk_unavailable", {})
            assert whole() == (True, "active")
            assert gone_accounts.get("user_a") is None
    # The owner can find out why, and hears of it when it is somebody else
    # who can't delete their account.
    said = capsys.readouterr().out
    assert said.count("CLERK_SECRET_KEY another instance's?") == 2
    assert "user_" not in said and "@" not in said
    [heard] = [r.getMessage() for r in caplog.records
               if r.levelno >= logging.ERROR]
    assert heard == ("[accounts] a deletion hasn't begun: Clerk doesn't have "
                     "an account that is signed in. Is CLERK_SECRET_KEY "
                     "another instance's?")
    assert client.get("/me", headers=bearer()).status_code == 200
    assert go(end_plan=True).json() == {"done": True}
    assert whole() == (False, "canceled") and fake_clerk.gone == {"user_a"}


def test_nothing_begins_without_a_key_for_clerk(whole, go, monkeypatch):
    monkeypatch.delenv("CLERK_SECRET_KEY")
    assert refusal(go(end_plan=True)) == (502, "clerk_unavailable", {})
    assert whole() == (True, "active")


# ── begun: it ends by itself ─────────────────────────────────────────


@pytest.mark.parametrize("said", [
    *NO_ANSWER, b'{"object": "user", "id": "user_a", "deleted": false}',
    b"{}"], ids=repr)
def test_clerk_falls_silent_afterwards(client, shop, whole, go, fake_clerk,
                                       said, loop, bearer, api):
    """It answered before, but not now. The plan and the data are gone; the
    account's own row waits, and until then nobody can use it."""
    fake_clerk.says["DELETE"] = said
    assert go(end_plan=True).json() == {"done": False}
    assert accounts.get_user("user_a") and prefs.get("user_a")
    assert [s["status"] for s in api.subs.values()] == ["canceled"]
    assert store.list_all() == []
    assert accounts.beta_get("lena@example.com") is None
    loop(10)
    assert accounts.get_user("user_a")
    assert refusal(client.get("/me", headers=bearer())) == (
        401, "account_deleted", {})
    fake_clerk.says.clear()
    loop(20)
    assert whole() == (False, "canceled")
    assert fake_clerk.gone == {"user_a"} and len(shop.mail.sent) == 1


@pytest.mark.parametrize("wrong", ["down", "offline"])
def test_stripe_falls_silent_afterwards(client, shop, whole, go, fake_clerk,
                                        api, loop, wrong):
    """Everything else goes on; the plan ends as soon as Stripe answers, and
    only then the mail may say so."""
    fake_clerk.says["GET"] = lambda: setattr(api, wrong, True)
    assert go(end_plan=True).json() == {"done": False}
    [sub] = api.subs.values()
    assert sub["status"] == "active" and shop.mail.sent == []
    assert fake_clerk.gone == {"user_a"} and accounts.get_user("user_a")
    loop(10)
    assert sub["status"] == "active" and shop.mail.sent == []
    setattr(api, wrong, False)
    loop(20)
    assert whole() == (False, "canceled") and len(shop.mail.sent) == 1
    assert contracts.contract_of("user_a") is None


def test_stripes_answer_gets_lost(client, shop, whole, go, api):
    """The subscription has ended, but we didn't hear it: asked again right
    after the answer."""
    api.lose("DELETE /v1/subscriptions")
    assert go(end_plan=True).json() == {"done": False}
    assert whole() == (False, "canceled") and len(shop.mail.sent) == 1


def test_our_own_database_falls_silent_afterwards(client, shop, whole, go,
                                                  api, loop, monkeypatch,
                                                  bearer, capsys):
    """It has begun, so nobody is told that it didn't work."""
    note = gone_accounts.note

    def silent(*args, **fields):
        raise ConnectionError("no route to lena@example.com")
    monkeypatch.setattr(gone_accounts, "note", silent)
    assert go(end_plan=True).json() == {"done": False}
    assert accounts.get_user("user_a")
    assert "@" not in capsys.readouterr().out
    monkeypatch.setattr(gone_accounts, "note", note)
    loop(5)
    assert whole() == (False, "canceled") and len(shop.mail.sent) == 1


class Killed(BaseException):
    """The process ends here."""


class Process:
    """Ends after the n-th thing it has done to the world outside its
    memory: a transaction, a request to Stripe, Clerk or the mail service, a
    change in R2 or of the projects."""

    def __init__(self, monkeypatch) -> None:
        self.did: list[str] = []
        self.ends_after: int | None = None
        for where, name in (
                (accounts, "_tx"), (billing, "_send"), (identity, "_send"),
                (mailer, "_send"), (storage, "mpu_abort"),
                (storage, "delete_prefix"), (storage, "delete"),
                (store, "delete"), (store, "gc_add"), (store, "gc_done"),
                (store, "spend_move")):
            monkeypatch.setattr(where, name, self._watched(where, name))

    def _watched(self, where, name):
        real = getattr(where, name)
        label = f"{getattr(where, '__name__', 'store').split('.')[-1]}.{name}"

        def call(*args, **kwargs):
            try:
                return real(*args, **kwargs)
            finally:
                # (Also when the answer was a refusal.)
                self.did.append(label)
                if len(self.did) == self.ends_after:
                    raise Killed
        return call

    def run(self, ends_after: int | None, *steps) -> str | None:
        """Do `steps`; where the process ended (None: it didn't). The next
        one knows nothing of what this one kept in memory."""
        self.did, self.ends_after = [], ends_after
        try:
            for step in steps:
                step()
        except Killed:
            return self.did[-1]
        finally:
            self.ends_after = None
            _reset_phase2_modules()
            M._DELETED_HERE.clear()
        return None


def test_the_process_ends_after_any_step(client, shop, api, r2, clock,
                                         add_contract, beta_add, fake_clerk,
                                         bearer, monkeypatch):
    """A customer deletes their account and the process ends after the first
    thing it did, after the second, and so on to the last; the next one ends
    at the same place again. Either nothing had begun, then all is as it was,
    or it ends by itself: everything is gone, nothing is charged any more,
    and one mail said so."""
    bucket = storage.bucket()
    process = Process(monkeypatch)

    def customer(user: str) -> dict:
        email = f"{user.replace('_', '.')}@example.com"
        fake_clerk.set(user, email)
        contract = add_contract(user, "pro", email=email, email_norm=email)
        accounts.set_identity(user, email, True)
        beta_add(email, activated_at=clock.now, user_id=user)
        prefs.put(user, {"remove_fillers": True})
        contracts.credit_add(user, 60, period="now", reason="x",
                             created_by="svc")
        jobs = [project(user), project(user, status="processing")]
        for job in jobs:
            r2.put_object(Bucket=bucket, Key=f"jobs/{job}/mezz.mp4",
                          Body=b"m")
        prefix = upload_prefix(User(id=user))
        r2.put_object(Bucket=bucket, Key=f"{prefix}{'a' * 32}.mp4", Body=b"x")
        r2.create_multipart_upload(Bucket=bucket,
                                   Key=f"{prefix}{'b' * 32}.mp4")
        return {"user": user, "email": email, "contract": contract,
                "jobs": jobs, "prefix": prefix}

    def there(c: dict) -> list:
        """What is left of the account, everywhere."""
        user = c["user"]
        sub = api.subs[c["contract"]["subscription_id"]]
        return [bool(x) for x in (
            accounts.get_user(user), prefs.get(user),
            contracts.credits_of(user), accounts.beta_get(c["email"]),
            store.get(c["jobs"][0]), store.get(c["jobs"][1]),
            storage.list_r2(f"jobs/{c['jobs'][0]}/"),
            storage.list_r2(f"jobs/{c['jobs'][1]}/"),
            storage.list_r2(c["prefix"]), storage.mpu_list(c["prefix"]),
            sub["status"] == "active", user not in fake_clerk.gone)]

    def asks(c: dict) -> tuple[int, str | None]:
        """A page of theirs that is still open."""
        r = client.get("/me", headers=bearer(c["user"]))
        return r.status_code, r.json().get("code")

    ended_at: list[str] = []
    for n in itertools.count(1):
        c = customer(f"user_{n}")
        assert all(there(c)) and asks(c) == (200, None)
        died = process.run(
            n, lambda: account_deletion.delete(c["user"], end_plan=True),
            lambda: account_deletion.finish(c["user"]))
        ended_at.append(died or "")
        if gone_accounts.get(c["user"]) is None:
            # They were told that it didn't work, and can go on.
            assert all(there(c)) and asks(c) == (200, None)
            continue
        assert asks(c) == (401, "account_deleted")
        clock.forward(180)
        process.run(n, contract_loop.run_once)
        assert asks(c) == (401, "account_deleted")
        for _ in range(5):
            clock.forward(60)
            contract_loop.run_once()
            M.run_media_gc(clock.now)       # (a loop of its own)
        assert not any(there(c)), (n, died, there(c))
        assert gone_accounts.get(c["user"])["done_at"], (n, died)
        assert asks(c) == (401, "account_deleted")
        assert accounts.get_user(c["user"]) is None
        # What proves the contract stays, and it says why it ended.
        kept = contracts.contract_get(c["contract"]["subscription_id"])
        assert kept["end_reason"] == "account_deleted"
        assert contracts.orders_of(c["user"])
        assert [m.subject for m in shop.mail.to(c["email"])] == [
            "Dein Konto ist gelöscht, dein Tarif ist beendet"], (n, died)
        if died is None:
            break
    # It did end after each of them, not only after some.
    assert set(ended_at) == {
        "accounts._tx", "billing._send", "identity._send", "mailer._send",
        "storage.mpu_abort", "storage.delete_prefix", "storage.delete",
        "store.delete", "store.gc_add", "store.gc_done",
        "store.spend_move", ""}
    assert len(ended_at) > 20


def test_the_loop_leaves_a_request_its_time(shop, whole, go, fake_clerk,
                                            clock, monkeypatch):
    """For the first minutes the request, or what follows it, is at it."""
    ran = []
    monkeypatch.setattr(account_deletion._Steps, "run",
                        lambda self: ran.append(1) or {"plan": "x"})
    assert go(end_plan=True).json() == {"done": False}
    ran.clear()
    clock.forward(120)
    contract_loop.run_once()
    assert ran == []
    clock.forward(61)
    contract_loop.run_once()
    assert ran == [1]


def test_many_projects_need_more_than_one_answer(client, auth_on, go,
                                                 monkeypatch, bearer):
    """The page doesn't wait until the last of them is gone; what is left
    goes right after."""
    jobs = [project() for _ in range(3)]
    monkeypatch.setattr(account_deletion, "ANSWER_S", 0.0)
    left_at_the_answer = []
    finish = account_deletion.finish
    monkeypatch.setattr(account_deletion, "finish", lambda user: (
        left_at_the_answer.append(sum(store.get(j) is not None
                                      for j in jobs)), finish(user)))
    assert go().json() == {"done": False}
    assert left_at_the_answer == [3]
    assert not any(store.get(j) for j in jobs)
    assert accounts.get_user("user_a") is None


def test_the_loop_keeps_to_its_time(auth_on, fake_clerk, clock, loop):
    for user in ("user_a", "user_b"):
        accounts.ensure_user(user)
        gone_accounts.begin(user, clock.now)
    assert account_deletion.run_due(clock.now, time.monotonic()) == 0
    assert accounts.get_user("user_a") and accounts.get_user("user_b")
    loop(1)     # also while nothing is sold
    assert not accounts.get_user("user_a") and not accounts.get_user("user_b")
    assert fake_clerk.gone == {"user_a", "user_b"}


def test_one_that_cant_be_read_stops_no_other(auth_on, fake_clerk, clock,
                                              loop):
    accounts.meta_set("gone:user_a", "{not json")
    accounts.ensure_user("user_b")
    gone_accounts.begin("user_b", clock.now)
    loop(5)
    assert accounts.get_user("user_b") is None
    # And that it is there says enough to carry it out.
    assert gone_accounts.get("user_a")["done_at"]


def test_a_deletion_that_hangs_is_heard(whole, go, fake_clerk, loop, caplog,
                                        capsys, clock):
    """Once a day, and it names nobody."""
    fake_clerk.says["DELETE"] = clerk_error(500)
    assert go(end_plan=True).json() == {"done": False}

    def heard() -> list[str]:
        return [r.getMessage() for r in caplog.records
                if r.levelno >= logging.ERROR
                and r.name == "backend.accounts"]
    loop(55)
    assert heard() == []
    loop(120)
    assert heard() == [
        "[accounts] a deletion hangs for 1 h: sign-in clerk_unavailable"]
    for _ in range(30):
        clock.forward(3600)
        contract_loop.run_once()
    assert len(heard()) == 2
    said = capsys.readouterr().out
    assert "user_a" not in said and "@" not in said


# ── nothing makes the account anew ───────────────────────────────────


def test_an_open_page_doesnt_bring_it_back(whole, go, client, bearer):
    """Its token is good for another minute, and it goes on asking."""
    media = media_token("user_a")
    [file] = download_tokens("user_a", ["aaaaaaaaaaaa"]).values()
    assert client.get("/me", headers=bearer("user_a")).status_code == 200
    go(end_plan=True)

    def asks() -> None:
        for method, path in (("GET", "/me"), ("GET", "/jobs"),
                             ("PUT", "/me/prefs"), ("POST", "/me/claim"),
                             ("POST", "/me/delete")):
            r = client.request(method, path, headers=bearer("user_a"),
                               json={"confirm": True})
            assert refusal(r) == (401, "account_deleted", {}), path
        for path in (f"proxy-video?t={media}", f"download?t={file}"):
            assert refusal(client.get(f"/jobs/aaaaaaaaaaaa/{path}")) == (
                401, "account_deleted", {}), path
        assert accounts.get_user("user_a") is None
    asks()
    # Another process, or this one after a deploy, knows it as well.
    gone_accounts._reset_for_tests()
    asks()
    assert client.get("/me", headers=bearer("user_b")).status_code == 200


def test_a_request_that_was_on_its_way(client, auth_on, bearer, clock,
                                       monkeypatch):
    """Signed in just before it began, in another process: its account isn't
    made anew all the same."""
    monkeypatch.setattr(gone_accounts, "time_to_read", lambda: False)
    gone_accounts.begin("user_a", clock.now)
    gone_accounts._reset_for_tests()
    assert refusal(client.get("/me", headers=bearer())) == (
        401, "account_deleted", {})
    assert accounts.get_user("user_a") is None


@pytest.mark.parametrize("make", [
    lambda: accounts.ensure_user("user_a", "lena@example.com"),
    lambda: accounts.set_identity("user_a", "lena@example.com", True),
    lambda: accounts.touch_last_seen("user_a")],
    ids=["ensure_user", "set_identity", "touch_last_seen"])
def test_no_way_makes_the_row_again(auth_on, clock, make):
    make()
    gone_accounts.begin("user_a", clock.now)
    make()                              # it is still there: no harm
    accounts.delete_user("user_a")
    with pytest.raises(accounts.AccountGone):
        make()
    gone_accounts.forget("user_a")
    make()
    assert accounts.get_user("user_a") is not None


def test_stripes_last_word_doesnt_bring_it_back(
        client, shop, api, click, owner_deletes, beta_add, clock, capsys,
        fake_clerk):
    """Nobody is charged any more, the sign-in and the data are gone, the
    proof of the contract stays."""
    click(email="lena@example.com")
    api.pay()
    deliver(client, api)
    [sub_id] = api.subs
    beta_add("lena@example.com", activated_at=clock.now, user_id="user_a")
    prefs.put("user_a", {"remove_fillers": True})
    contracts.credit_add("user_a", 60, period="now", reason="x",
                         created_by="svc")
    accounts.charge("j1", "user_a", 60, enforce=False)
    job, kept = project(), project("user_b")
    r = owner_deletes()
    assert r.status_code == 200, r.text
    assert r.json() == {"done": True, "subscriptions": 1, "projects": 1,
                        "uploads": 0}
    assert api.subs[sub_id]["status"] == "canceled"
    assert store.get(job) is None and store.get(kept) is not None
    assert accounts.get_user("user_a") is None
    assert accounts.get_usage("j1") is None and prefs.get("user_a") is None
    assert contracts.credits_of("user_a") == []
    assert accounts.beta_get("lena@example.com") is None
    assert fake_clerk.gone == {"user_a"}
    [o] = contracts.orders_of("user_a")
    assert contracts.document_get(o["pdf_sha256"])
    [c] = contracts.contracts_of("user_a")
    assert c["end_reason"] == "account_deleted"
    # The webhook about the end, a reconcile, a repeated event; and later,
    # when nobody remembers the deletion any more.
    events = list(api.events)
    assert events
    for _ in range(2):
        api.events[:] = events
        deliver(client, api, twice=True)
        billing.reconcile()
        contract_loop.run_once()
        assert accounts.get_user("user_a") is None
        clock.forward(days=3)
        contract_loop.run_once()
        assert gone_accounts.get("user_a") is None
    assert owner_deletes().status_code == 404          # already gone
    said = capsys.readouterr().out
    assert "lena@example.com" not in said and "user_a" not in said


def test_what_was_still_on_its_way_goes_too(client, r2, auth_on, go, clock,
                                            beta_add):
    """An upload that ended after the deletion, a project another process
    made in the same second: found an hour later. After two days nothing of
    the account can come any more, and it is forgotten."""
    assert go().json() == {"done": True}
    late = project()
    key = f"{upload_prefix(User(id='user_a'))}{'c' * 32}.mp4"
    r2.put_object(Bucket=storage.bucket(), Key=key, Body=b"x")
    half = f"{upload_prefix(User(id='user_a'))}{'d' * 32}.mp4"
    r2.create_multipart_upload(Bucket=storage.bucket(), Key=half)
    # The same address is let in again meanwhile, for another account.
    beta_add("lena@example.com", activated_at=clock.now, user_id="user_new")
    clock.forward(3600)
    contract_loop.run_once()
    assert store.get(late) is None and storage.head(key) is None
    assert storage.mpu_list("uploads/user_a/") == []
    assert accounts.beta_get("lena@example.com")["user_id"] == "user_new"
    for _ in range(46):
        clock.forward(3600)
        contract_loop.run_once()
        assert gone_accounts.get("user_a") is not None
    clock.forward(3600)
    contract_loop.run_once()
    assert gone_accounts.get("user_a") is None
    assert not gone_accounts.known("user_a")


def test_only_an_id_and_times_are_remembered(whole, go, fake_clerk):
    """The address only until the mail is written."""
    seen = []
    fake_clerk.says["DELETE"] = lambda: seen.append(
        gone_accounts.get("user_a"))
    assert go(end_plan=True).json() == {"done": True}
    assert not {"to", "contract", "lang", "withdraw"} & set(seen[0])
    assert set(gone_accounts.get("user_a")) == {
        "id", "at", "next_at", "signed_out", "done_at"}


# ── a payment in the same second ─────────────────────────────────────


def test_an_order_nobody_paid(client, shop, api, click, go):
    click()
    assert go().json() == {"done": True}
    with pytest.raises(AssertionError, match="nobody can pay"):
        api.pay()
    deliver(client, api)
    assert accounts.get_user("user_a") is None and mails() == []


def test_paid_just_before_it_begins(client, shop, api, click, go, bearer,
                                    monkeypatch):
    """Nobody asked them about this plan: it goes on, and they are asked."""
    click()
    begin = gone_accounts.begin

    def _begin(*args, **fields):
        api.pay()
        deliver(client, api)
        return begin(*args, **fields)
    monkeypatch.setattr(gone_accounts, "begin", _begin)
    status, code, params = refusal(go())
    assert (status, code, params["plan"]) == (409, "plan_running", "pro")
    assert gone_accounts.get("user_a") is None
    assert client.get("/me", headers=bearer()).json()["plan"] == "pro"
    assert [s["status"] for s in api.subs.values()] == ["active"]


@pytest.mark.parametrize("before", ["/expire", "DELETE"])
def test_paid_right_after_it_began(client, shop, api, click, go, fake_clerk,
                                   before, loop):
    """The order can't be ended any more, it was paid in that second. All of
    the money goes back by itself: nobody could use or cancel the plan."""
    click()
    if before == "DELETE":
        fake_clerk.says["DELETE"] = lambda: deliver(client, api)
    api.before("/expire", api.pay)
    assert go().json()["done"] in (True, False)
    deliver(client, api)
    loop(5)
    assert accounts.get_user("user_a") is None
    assert [s["status"] for s in api.subs.values()] == ["canceled"]
    [o] = contracts.orders_of("user_a")
    assert [r["amount"] for r in contracts.refunds_of(o["id"])] == [2999]
    assert [r["amount"] for r in api.refunds.values()] == [2999]
    assert contracts.cases() == []


@pytest.mark.parametrize("stops_at, ends", [
    # Stripe's event has seen that the account goes, and nothing more yet.
    ((orders, "_money_back"), "plan"),
    # The same, and then the order is cancelled in another tab.
    ((orders, "_money_back"), "cancelled"),
    # That the money goes back is written down, the subscription still runs.
    ((billing, "end_now"), "money")])
def test_a_deletion_and_a_payment_see_each_other(
        client, shop, api, click, go, bearer, loop, monkeypatch, stops_at,
        ends):
    """The payment comes in right after the deletion has begun, and the
    deletion looks at it while its event is at work. One of them gives way,
    never both: they have their plan, or the account goes with all of the
    money. Not a refused deletion ("you have a plan") whose plan is taken
    away a moment later."""
    click()
    where, name = stops_at
    begin, real = gone_accounts.begin, getattr(where, name)
    there, on = threading.Event(), threading.Event()
    event = threading.Thread(target=lambda: deliver(client, api))

    def _stops(*args, **kwargs):
        if not there.is_set():          # (the event is the first)
            there.set()
            assert on.wait(20)
        return real(*args, **kwargs)

    def _begin(*args, **fields):
        row = begin(*args, **fields)
        api.pay()
        event.start()
        assert there.wait(20)
        return row
    monkeypatch.setattr(gone_accounts, "begin", _begin)
    monkeypatch.setattr(where, name, _stops)
    r = go()
    if ends == "cancelled":
        [o] = contracts.orders_of("user_a")
        contracts.order_move(o["id"], "open", "closed",
                             end_reason="cancelled", next_at=time.time())
    on.set()
    event.join(20)
    loop(5)
    [sub] = api.subs.values()
    back = [x["amount"] for x in api.refunds.values()]
    if ends != "money":
        assert refusal(r)[:2] == (409, "plan_running")
        assert gone_accounts.get("user_a") is None
        me = client.get("/me", headers=bearer()).json()
        assert (me["plan"], sub["status"], back) == (
            ("pro", "active", []) if ends == "plan" else
            (None, "canceled", [2999]))
    else:
        assert r.status_code == 200, r.text
        assert (sub["status"], back) == ("canceled", [2999])
        assert accounts.get_user("user_a") is None
    assert contracts.cases() == []


def test_a_payment_that_comes_after_the_deletion(client, shop, api, click):
    click()
    [o] = contracts.orders_of("user_a")
    contracts.order_move(o["id"], "open", "closed", end_reason="cancelled",
                         next_at=time.time())
    api.pay()
    accounts.delete_user("user_a")
    deliver(client, api)
    assert accounts.get_user("user_a") is None
    assert [s["status"] for s in api.subs.values()] == ["canceled"]
    assert [r["amount"] for r in contracts.refunds_of(o["id"])] == [2999]


def test_a_change_that_waits_for_the_bank(shop, add_contract, add_order, go,
                                          monkeypatch):
    c = add_contract("user_a", "pro")
    o = add_order("user_a", "studio", kind="upgrade",
                  subscription_id=c["subscription_id"])
    asked = []
    monkeypatch.setattr(plan_change, "settle", lambda order_id: "wait")
    monkeypatch.setattr(plan_change, "shut",
                        lambda order: asked.append(order["state"]) or True)
    assert go(end_plan=True).json()["done"] is True
    assert asked == ["closed"]
    assert contracts.order_get(o["id"])["end_reason"] == "cancelled"


def test_a_new_account_from_stripe_is_still_made(client, shop, api):
    """Only somebody who ordered and has no row was deleted: the first we
    hear of any other may be Stripe's event."""
    api.sub("sub_new", user="user_new")
    assert post_event(client, "customer.subscription.created",
                      api.subs["sub_new"]).status_code == 200
    assert accounts.get_user("user_new") is not None
    assert add_sub("sub_x", user_id="user_x")


# ── videos ───────────────────────────────────────────────────────────


def test_a_video_in_work_goes_as_its_own_button_does_it(
        client, r2, auth_on, go, bearer, monkeypatch):
    """One function for both: at once, and what is still being written goes
    in a second pass."""
    through = []
    real = M._delete_now
    monkeypatch.setattr(M, "_delete_now",
                        lambda job: through.append(job.id) or real(job))
    single, busy, idle = (project(status="processing"),
                          project(status="processing"), project())
    assert client.delete(f"/jobs/{single}", headers=bearer()
                         ).status_code == 200
    assert go().json() == {"done": True}
    assert sorted(through) == sorted([single, busy, idle])
    assert not [j for j in (single, busy, idle) if store.get(j)]
    later = {e["prefix"] for e in store.gc_all()
             if e["not_before"] > time.time() + 60}
    assert later == {f"jobs/{single}/", f"jobs/{busy}/"}
    # Its worker's next word finds nothing to write to.
    assert busy in M._DELETED_HERE and accounts.get_user("user_a") is None


def test_uploads_that_were_never_finished(client, r2, auth_on, go):
    b = storage.bucket()
    for owner in ("user_a", "user_b"):
        r2.create_multipart_upload(Bucket=b,
                                   Key=f"uploads/{owner}/{'a' * 32}.mp4")
    assert go().json() == {"done": True}
    assert storage.mpu_list("uploads/user_a/") == []
    assert len(storage.mpu_list("uploads/user_b/")) == 1


def test_all_the_pages_of_unfinished_uploads(monkeypatch):
    asked = []

    class Client:
        def list_multipart_uploads(self, **kw):
            asked.append(kw)
            n = len(asked)
            return {"Uploads": [{"Key": f"k{n}", "UploadId": f"u{n}"}],
                    "IsTruncated": n < 3, "NextKeyMarker": f"k{n}",
                    "NextUploadIdMarker": f"u{n}"}
    monkeypatch.setattr(storage, "_client", Client)
    monkeypatch.setattr(storage, "bucket", lambda: "b")
    assert storage.mpu_list("uploads/x/") == [("k1", "u1"), ("k2", "u2"),
                                              ("k3", "u3")]
    assert asked[1]["KeyMarker"] == "k1" and "KeyMarker" not in asked[0]


@pytest.mark.parametrize("broken", ["a project", "R2"])
def test_one_that_fails_holds_up_nothing_else(client, r2, auth_on, go, loop,
                                              monkeypatch, broken, caplog):
    accounts.ensure_user("user_a")
    bad, good = project(), project()
    real = {"_delete_now": M._delete_now, "mpu_list": storage.mpu_list}
    down = {"now": True}

    def _delete_now(job):
        if broken == "a project" and down["now"] and job.id == bad:
            raise OSError("no luck")
        return real["_delete_now"](job)

    def _mpu_list(prefix):
        if broken == "R2" and down["now"]:
            raise OSError("no luck")
        return real["mpu_list"](prefix)
    monkeypatch.setattr(M, "_delete_now", _delete_now)
    monkeypatch.setattr(storage, "mpu_list", _mpu_list)
    assert go().json() == {"done": False}
    assert store.get(good) is None and accounts.get_user("user_a")
    down["now"] = False
    loop(10)
    assert store.get(bad) is None and accounts.get_user("user_a") is None


# ── the closed beta's list ───────────────────────────────────────────


def test_which_addresses_leave_the_beta_list(shop, owner_deletes, beta_add,
                                             clock):
    """Every one the account signed in with, and its own even if it never
    did; nobody else's, not even one that is the same mailbox."""
    def account(user_id: str, email: str) -> None:
        accounts.set_identity(user_id, email, True)

    account("user_a", "lena.b@gmail.com")
    account("user_c", "carla@example.com")
    beta_add("before@example.com", activated_at=clock.now, user_id="user_a")
    beta_add("lenab@gmail.com")
    beta_add("carla@example.com", activated_at=clock.now, user_id="user_c")
    beta_add("nobody@example.com")
    assert owner_deletes().json()["done"] is True
    assert {b["email_norm"] for b in accounts.beta_list()} == {
        "carla@example.com", "nobody@example.com"}
    # Two accounts, one mailbox: the other one goes on.
    account("user_d", "c.a.r.l.a.x@gmail.com")
    account("user_e", "carlax@gmail.com")
    beta_add("carlax@gmail.com", activated_at=clock.now, user_id="user_e")
    assert owner_deletes("user_d").json()["done"] is True
    assert accounts.beta_get("carlax@gmail.com")["user_id"] == "user_e"
    # And whoever comes last takes it along.
    accounts.delete_user("user_e")
    accounts.beta_touch("carlax@gmail.com", "user_gone")
    account("user_f", "carlax@gmail.com")
    assert owner_deletes("user_f").json()["done"] is True
    assert accounts.beta_get("carlax@gmail.com") is None


@pytest.mark.parametrize("approved", ["waits", "of another account"])
def test_an_address_nobody_confirmed_takes_no_approval_along(
        client, auth_on, gate, beta_add, go, fake_clerk, bearer, clock,
        approved):
    """An account with somebody else's address, which it never confirmed: it
    had nothing of the approval, so it takes nothing of it along. What it
    did sign in with goes."""
    gate("on")
    beta_add("mia@example.com", **({} if approved == "waits" else {
        "activated_at": clock.now, "user_id": "user_gone"}))
    beta_add("lena@example.com", activated_at=clock.now, user_id="user_a")
    fake_clerk.set("user_a", "mia@example.com", False)
    me = client.get("/me", headers=bearer()).json()
    assert (me["user"]["email"], me["access"]["can_process"]) == (
        "mia@example.com", False)
    assert go().json() == {"done": True}
    assert accounts.beta_get("lena@example.com") is None
    # Mia signs in for the first time.
    assert accounts.beta_get("mia@example.com") is not None
    fake_clerk.set("user_mia", "mia@example.com")
    assert client.get("/me", headers=bearer("user_mia")).json()["access"][
        "can_process"] is True


# ── an entry of the list that another account uses, too ─────────────


@pytest.fixture(params=["another spelling", "the address moved on"])
def shared(request, client, auth_on, gate, guard, beta_add, fake_clerk,
           bearer, r2, clock, go, monkeypatch):
    """One approval, two accounts that signed in with it: user_a, who used
    some of it, and user_b, who has the entry now. Two spellings of one
    Gmail mailbox, or an address that user_a gave up and user_b took."""
    gate("on")
    guard("on")
    monkeypatch.setenv("CLEO_UPLOAD_MODE", "multipart")
    if request.param == "another spelling":
        entry, first, second = ("cleo_review@gmail.com",
                                "cleo_review+1@gmail.com",
                                "Cleo_Review+2@googlemail.com")
    else:
        entry = first = second = "person@company.example"
    beta_add(entry)

    def me(user: str) -> dict:
        r = client.get("/me", headers=bearer(user))
        assert r.status_code == 200, r.text
        return r.json()

    def upload(user: str, minutes: float) -> tuple:
        r = client.post("/uploads/multipart/init", headers=bearer(user),
                        json={"filename": "a.mp4", "size": 50_000_000,
                              "content_type": "video/mp4",
                              "duration": minutes * 60})
        return (200, None, {}) if r.status_code == 200 else refusal(r)
    fake_clerk.set("user_a", first)
    assert me("user_a")["access"]["can_process"] is True

    def moves_on() -> None:
        if first == second:
            fake_clerk.set("user_a", "private@elsewhere.example")
        fake_clerk.set("user_b", second)
        assert me("user_b")["access"]["can_process"] is True
        assert accounts.beta_get(entry)["user_id"] == "user_b"
    return SimpleNamespace(
        entry=entry, me=me, upload=upload, moves_on=moves_on,
        left=lambda user="user_b": me(user)["minutes"]["remaining"])


def named(user_id: str) -> list[str]:
    """Where the accounts database and the cost ledger still name it."""
    found = [table for table in (
        "meta", "users", "usage", "beta_emails", "minute_credits")
        if any(user_id in str(v) for row in accounts._read(
            f"SELECT * FROM {table}") for v in dict(row).values())]
    return found + ["spend" for row in store.spend_rows(
        0, include_tests=True) if user_id in str(row)][:1]


def test_what_was_used_of_an_entry_that_stays_goes_on_counting(
        shared, spent, go, clock):
    """The minutes and the costs are the approval's: its other account has
    after the deletion what it had before, and nothing says any more whose
    they were."""
    accounts.charge("j1", "user_a", 200 * 60)
    accounts.charge("j2", "user_a", 60 * 60)
    accounts.refund("j2")
    spent("user_a", 20.0, ago=3600, job_id="j1")
    shared.moves_on()
    accounts.charge("j3", "user_b", 40 * 60)
    spent("user_b", 2.5, ago=60, job_id="j3")
    day = {"scope": "day", "resets_at": accounts.iso(
        clock.now - 3600 + DAY + 1)}

    def asks() -> tuple:
        return (shared.left(), shared.upload("user_b", 30),
                shared.upload("user_b", 90)[1:])
    before = asks()
    assert before == (60.0, (429, "usage_limit", day), ("quota_exceeded", {
        "remaining_seconds": 3600, "needed_seconds": 5400,
        "resets_at": accounts.iso(accounts.add_months(clock.now, 1))}))
    assert go().json() == {"done": True}
    assert asks() == before
    assert accounts.beta_get(shared.entry)["user_id"] == "user_b"
    assert set(named("user_a")) == {"meta"}     # the two days (KEEP_S)
    # The projects are gone, too: nothing leads from them to the account.
    assert accounts.get_usage("j1") is None and accounts.get_usage("j3")
    assert [r["job_id"] for r in store.spend_rows(0)] == [None, "j3"]


def test_it_goes_with_the_month(shared, spent, go, clock):
    """What no longer counts isn't kept: the minutes until their month is
    over, the costs under the entry's name for the 30 days they count. (The
    bookings themselves stay their 90 days, on nobody.)"""
    clock.forward(days=20)
    accounts.charge("j1", "user_a", 300 * 60)
    spent("user_a", 22.5, job_id="j1")
    shared.moves_on()
    assert go().json() == {"done": True}
    accounts.drop_left(clock.now)
    assert shared.left() == 0
    clock.forward(days=12)          # the next month of the grant
    assert shared.left() == 300
    accounts.drop_left(clock.now)
    assert accounts._read("SELECT * FROM usage") == []
    [row] = store.spend_rows(0)
    assert guard_pct("user_b") == 50.0 and row["owner_id"]
    clock.forward(days=19)
    accounts.drop_left(clock.now)
    [row] = store.spend_rows(0)
    assert (row["owner_id"], row["usd_providers"]) == (None, 22.5)


def guard_pct(user_id: str) -> float | None:
    """How much of its 30 days' budget is used, as the dashboard shows it."""
    return guard.user_spend(user_id)["month_pct"]


@pytest.mark.parametrize("how", ["the last account goes", "the owner"])
def test_it_goes_with_the_entry(shared, spent, go, how, clock, fake_clerk):
    accounts.charge("j1", "user_a", 300 * 60)
    spent("user_a", 22.5, job_id="j1")
    shared.moves_on()
    assert go().json() == {"done": True}
    if how == "the owner":
        assert accounts.beta_remove([shared.entry], forget=True)[
            "forgotten"] == [0]
    else:
        assert go("user_b").json() == {"done": True}
    assert accounts.beta_list() == []
    assert accounts._read("SELECT * FROM usage") == []
    assert [r["owner_id"] for r in store.spend_rows(0)] == [None]
    # Let in again, by the owner: a new approval.
    accounts.beta_upsert([shared.entry])
    fake_clerk.set("user_c", accounts.beta_get(shared.entry)["email"])
    assert shared.left("user_c") == 300
    assert shared.upload("user_c", 30) == (200, None, {})


def test_removed_and_let_in_again_by_the_owner(shared, spent, go, clock):
    """New minutes from the next sign-in on, as for anybody."""
    accounts.charge("j1", "user_a", 300 * 60)
    shared.moves_on()
    assert go().json() == {"done": True}
    accounts.beta_remove([shared.entry])
    clock.forward(days=1)
    accounts.drop_left(clock.now)
    assert accounts._read("SELECT * FROM usage") == []
    accounts.beta_upsert([shared.entry])
    assert shared.left() == 300


def test_an_entry_that_goes_along_takes_everything(client, auth_on, gate,
                                                   go, beta_add, bearer,
                                                   spent):
    """The usual case: nobody else uses it. What the videos cost stays
    booked, on nobody."""
    gate("on")
    beta_add("lena@example.com")
    assert client.get("/me", headers=bearer()).status_code == 200
    accounts.charge("j1", "user_a", 60)
    spent("user_a", 1.5, job_id="j1")
    assert go().json() == {"done": True}
    assert accounts.beta_list() == []
    assert accounts._read("SELECT * FROM usage") == []
    [row] = store.spend_rows(0)
    assert (row["owner_id"], row["job_id"], row["usd_providers"]) == (
        None, None, 1.5)
    assert named("user_a") == ["meta"]


def test_costs_without_minutes_stay_with_the_entry(shared, spent, go):
    """The account spent something, but never drew minutes on the approval
    (exports of projects it took over from the open beta): that counted
    against the budget they share, and goes on counting."""
    spent("user_a", 22.5)
    shared.moves_on()
    before = shared.upload("user_b", 30)
    assert before[:2] == (429, "usage_limit")
    assert go().json() == {"done": True}
    assert shared.upload("user_b", 30) == before
    assert named("user_a") == ["meta"]


def test_a_booking_that_comes_after_it(client, auth_on, go, spent, loop):
    """A stage that was still running books when it ends: that doesn't name
    the account for long either."""
    assert go().json() == {"done": True}
    spent("user_a", 0.3, job_id="j1")
    loop(61)
    assert [r["owner_id"] for r in store.spend_rows(0)] == [None]


def test_the_process_ends_between_the_two_ledgers(shared, spent, loop,
                                                  monkeypatch):
    """The costs have moved to the entry, the minutes not yet: the next one
    goes on from there, and the entry counts what it counted all along."""
    accounts.charge("j1", "user_a", 200 * 60)
    spent("user_a", 22.5, job_id="j1")
    shared.moves_on()
    before = shared.left(), guard_pct("user_b")
    move = store.spend_move

    def _then_ends(*args):
        move(*args)
        raise Killed
    with monkeypatch.context() as process:
        process.setattr(store, "spend_move", _then_ends)
        with pytest.raises(Killed):
            account_deletion.delete("user_a", end_plan=True)
    assert accounts.get_usage("j1")["user_id"] == "user_a"
    assert (shared.left(), guard_pct("user_b")) == before
    loop(5)
    assert (shared.left(), guard_pct("user_b")) == before
    assert named("user_a") == ["meta"]


def test_the_dashboard_counts_accounts_not_entries(shared, spent, go,
                                                   monkeypatch):
    """What an entry goes on counting is no account over its budget, also
    while the gate only looks on (there everybody has an allowance)."""
    accounts.charge("j1", "user_a", 60 * 60)
    spent("user_a", 22.5, job_id="j1")
    shared.moves_on()
    assert guard.snapshot()["users_at_limit"] == 2
    assert go().json() == {"done": True}
    monkeypatch.setenv("CLEO_ACCESS_GATE", "shadow")
    snap = guard.snapshot()
    assert (snap["users_at_limit"], snap["users_over_half"]) == (1, 1)


# ── the owner's button ───────────────────────────────────────────────


def test_the_owners_button_while_nothing_is_sold(client, auth_on,
                                                 owner_deletes, fake_clerk,
                                                 capsys):
    accounts.set_identity("user_a", "lena@example.com", True)
    job = project()
    assert owner_deletes().json() == {"done": True, "subscriptions": 0,
                                      "projects": 1, "uploads": 0}
    assert accounts.get_user("user_a") is None and store.get(job) is None
    assert fake_clerk.gone == {"user_a"}
    assert "user_a" not in capsys.readouterr().out
    assert refusal(owner_deletes()) == (404, "not_found", {})


def test_the_owners_list_says_that_an_account_is_going(client, auth_on,
                                                      owner_deletes, loop,
                                                      fake_clerk):
    """What the request didn't get done goes by itself: until then the
    account stands in the list, and there is nothing left to do about it."""
    accounts.set_identity("user_a", "lena@example.com", True)
    accounts.set_identity("user_b", "mia@example.com", True)

    def listed():
        return {u["email"]: u["deleting"] for u in client.get(
            "/admin/users", headers=ADMIN).json()["users"]}
    assert listed() == {"lena@example.com": False, "mia@example.com": False}
    fake_clerk.says["DELETE"] = b"{}"
    assert owner_deletes().json()["done"] is False
    assert listed() == {"lena@example.com": True, "mia@example.com": False}
    fake_clerk.says.clear()
    loop(20)
    assert listed() == {"mia@example.com": False}


def test_the_owners_button_asks_for_no_yes_about_a_plan(shop, api, whole,
                                                        owner_deletes):
    """The dashboard has said so, with the plan's name (Users.tsx)."""
    assert owner_deletes().json()["subscriptions"] == 1
    assert whole() == (False, "canceled") and len(shop.mail.sent) == 1


def test_the_sign_in_goes_before_the_data(whole, owner_deletes, fake_clerk):
    """In between somebody could sign in. And when Clerk is asked nothing is
    charged any more."""
    then: list = []
    fake_clerk.says["DELETE"] = lambda: then.append(whole())
    assert whole() == (True, "active")
    assert owner_deletes().json()["done"] is True
    assert then == [(True, "canceled")] and whole() == (False, "canceled")
    assert fake_clerk.asked == [("GET", "user_a"), ("DELETE", "user_a")]


def test_an_account_somebody_deleted_at_clerk(whole, owner_deletes,
                                              fake_clerk, owner_email):
    """It is gone there when Clerk says so itself, and it is our Clerk: it
    has the owner's account."""
    accounts.set_identity("user_owner", owner_email, True)
    fake_clerk.gone.add("user_a")
    assert owner_deletes().json()["done"] is True and whole()[0] is False
    assert fake_clerk.asked == [("GET", "user_a"), ("GET", "user_owner"),
                                ("DELETE", "user_a")]


def test_an_account_of_the_test_sign_in(client, shop, go, fake_clerk,
                                        monkeypatch):
    """Clerk doesn't know it and isn't asked; its next request doesn't make
    it anew."""
    monkeypatch.setenv("CLEO_AUTH_TEST", "1")
    lena = {"X-Test-User": "lena;email=lena@example.com"}
    assert client.get("/me", headers=lena).status_code == 200
    assert client.post("/me/delete", headers=lena, json={"confirm": True}
                       ).json() == {"done": True}
    assert accounts.get_user("lena") is None and fake_clerk.asked == []
    assert refusal(client.get("/me", headers=lena)) == (
        401, "account_deleted", {})
    # Next to it, real ones can be tried out.
    accounts.set_identity("user_a", "lena@example.com", True)
    assert go().json()["done"] is True and fake_clerk.gone == {"user_a"}


def test_two_at_once(whole, go, monkeypatch, fake_clerk):
    """The button here, the owner's there: one of them does it."""
    second = []
    fake_clerk.says["DELETE"] = lambda: second.append(
        account_deletion.delete("user_a", end_plan=True))
    assert go(end_plan=True).json() == {"done": True}
    assert second == [{"done": False, "subscriptions": 0, "projects": 0,
                       "uploads": 0}]
    assert whole() == (False, "canceled")


# ── what the page is told about the plan ─────────────────────────────


def test_no_plan_no_question(shop, add_contract, clock):
    assert account_deletion.running_plan("user_a") is None
    c = add_contract("user_a", "pro", at=clock.now)
    assert account_deletion.running_plan("user_a")["plan"] == "pro"
    accounts._tx(lambda conn: contracts.end_tx(
        conn, c["subscription_id"], at=clock.now, reason="withdrawn"))
    assert account_deletion.running_plan("user_a") is None


def test_the_own_address_gets_the_mail(shop, add_contract, go):
    """Not the one an order was made with, if that is another."""
    add_contract("user_a", "pro", email="old@example.com",
                 email_norm="old@example.com")
    accounts.set_identity("user_a", "lena@example.com", True)
    assert go(end_plan=True).json()["done"] is True
    assert [m.to for m in shop.mail.sent] == ["lena@example.com"]
    # And that is all: nothing is left for the owner to do.
    assert contracts.cases() == []
