"""Customers whose account somebody deleted at Clerk by hand (backend/
lost_sign_ins.py): their plan runs on, and nobody can sign in to cancel it.
It has to come to the owner's list by itself, and nobody else's may."""
from __future__ import annotations

import logging

import pytest

from backend import (account_deletion, accounts, contract_loop, contracts,
                     identity, lost_sign_ins)
from conftest import _reset_phase2_modules, clerk_error

ADMIN = {"X-Admin-Token": "admin-token"}


@pytest.fixture
def api(shop):
    return shop.stripe


@pytest.fixture
def owner(client, shop, owner_email, monkeypatch):
    """The owner has an account; owner(): what is on their list."""
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "admin-token")
    accounts.set_identity("user_owner", owner_email, True)
    return lambda: client.get("/admin/contracts?view=open",
                              headers=ADMIN).json()["cases"]


@pytest.fixture
def hours(clock):
    """hours(n): so many go by, the minute loop runs once in each."""
    def _hours(n: int = 1) -> None:
        for _ in range(n):
            clock.forward(3600)
            lost_sign_ins._round.at -= 3600     # (it runs on monotonic())
            contract_loop.run_once()
    return _hours


def test_it_comes_to_the_owners_list(client, api, add_contract, fake_clerk,
                                     owner, hours, shop, caplog, capsys):
    c = add_contract("user_a", "pro", email="lena@example.com",
                     email_norm="lena@example.com")
    accounts.set_identity("user_a", "lena@example.com", True)
    hours(2)
    assert owner() == []
    fake_clerk.gone.add("user_a")
    hours()
    assert owner() == []                    # once can be a slip of Clerk's
    hours()
    [case] = owner()
    assert (case["needs"], case["email"], case["actions"]) == (
        "sign_in_gone", "lena@example.com", ["end_now", "dismiss"])
    said = [r.getMessage() for r in caplog.records
            if r.levelno >= logging.ERROR]
    assert said == ["[accounts] a customer's sign-in is gone, the plan runs "
                    "on"]
    assert "user_a" not in (out := capsys.readouterr().out)
    assert "lena" not in out
    # And by mail, once. What the owner can do: end it, with money back.
    hours(3)
    assert len(owner()) == 1 and len(shop.mail.to("owner@example.com")) == 1
    assert ("Kunde mit Tarif, dessen Anmeldung es nicht mehr gibt"
            in shop.mail.last().text)
    r = client.post("/admin/contracts/act", headers=ADMIN, json={
        "id": case["id"], "action": "end_now",
        "amount": case["proposal"]["back"]})
    assert r.status_code == 200, r.text
    assert api.subs[c["subscription_id"]]["status"] == "canceled"
    hours(3)
    assert owner() == []


def test_a_slip_of_clerks_is_none(add_contract, fake_clerk, owner, hours):
    """Not found, found, not found: never twice in a row."""
    add_contract("user_a", "pro")
    for _ in range(3):
        fake_clerk.gone.add("user_a")
        hours()
        fake_clerk.gone.clear()
        hours()
    assert owner() == []


def ends(client, case: dict, **more):
    """The owner's press on "end now"."""
    r = client.post("/admin/contracts/act", headers=ADMIN, json={
        "id": case["id"], "action": "end_now", **more})
    return r.status_code, r.json().get("code")


def test_an_account_that_is_there_again(client, api, add_contract, fake_clerk,
                                        owner, hours):
    """Clerk was wrong for two hours. Its row goes by itself: the owner would
    end the plan of somebody who can sign in. And should the account go one
    day, there is a row again, as often as that happens."""
    add_contract("user_a", "pro")
    for n in range(1, 3):
        fake_clerk.gone.add("user_a")
        hours(2)
        assert [c["needs"] for c in owner()] == ["sign_in_gone"], n
        fake_clerk.gone.clear()
        hours()
        assert owner() == [], n
        assert accounts.meta_get("lost_sign_ins") == "{}"
    recent = client.get("/admin/contracts?view=recent", headers=ADMIN
                        ).json()["cases"]
    assert [c["handled_by"] for c in recent] == ["system"] * 2
    # What the owner has dealt with stays off the list for as long as the
    # account is gone.
    fake_clerk.gone.add("user_a")
    hours(2)
    [case] = owner()
    assert client.post("/admin/contracts/act", headers=ADMIN, json={
        "id": case["id"], "action": "dismiss"}).status_code == 200
    hours(5)
    assert owner() == []
    assert [s["status"] for s in api.subs.values()] == ["active"]


def test_the_owners_press_asks_clerk_once_more(client, api, add_contract,
                                               fake_clerk, owner, hours):
    """The account came back a minute ago: nothing ends, and the owner is
    told why."""
    c = add_contract("user_a", "pro")
    fake_clerk.gone.add("user_a")
    hours(2)
    [case] = owner()
    fake_clerk.gone.clear()
    assert ends(client, case, amount=case["proposal"]["back"]) == (
        409, "sign_in_back")
    assert api.subs[c["subscription_id"]]["status"] == "active"
    assert contracts.contract_of("user_a") and api.refunds == {}
    assert owner() == [] and accounts.meta_get("lost_sign_ins") == "{}"
    assert ends(client, case) == (409, "conflict")
    # The next loss is one of its own.
    fake_clerk.gone.add("user_a")
    hours()
    assert owner() == []
    hours()
    [case] = owner()
    assert ends(client, case) == (200, None)
    assert api.subs[c["subscription_id"]]["status"] == "canceled"


@pytest.mark.parametrize("what", ["silent", "unclear", "another instance"])
def test_nothing_ends_while_clerk_doesnt_say(client, api, add_contract,
                                             fake_clerk, owner, hours, what):
    c = add_contract("user_a", "pro")
    fake_clerk.gone.add("user_a")
    hours(2)
    [case] = owner()
    if what == "another instance":
        fake_clerk.gone.add("user_owner")
    else:
        fake_clerk.says["GET"] = clerk_error(500 if what == "silent" else 400)
    assert ends(client, case) == (502, "clerk_unavailable")
    assert api.subs[c["subscription_id"]]["status"] == "active"
    assert [x["id"] for x in owner()] == [case["id"]]
    fake_clerk.says.clear()
    fake_clerk.gone.discard("user_owner")
    assert ends(client, case) == (200, None)
    assert api.subs[c["subscription_id"]]["status"] == "canceled"


@pytest.fixture
def odd(fake_clerk, monkeypatch):
    """odd(user, says): about this account Clerk only says that, each time a
    new says()."""
    real, about = identity._send, {}

    def send(req, timeout):
        user = req.full_url.rpartition("/")[2]
        if user in about:
            fake_clerk.asked.append(("GET", user))
            raise about[user]()
        return real(req, timeout)
    monkeypatch.setattr(identity, "_send", send)
    return about


@pytest.mark.parametrize("says", [
    lambda: clerk_error(400), lambda: clerk_error(422),
    lambda: clerk_error(404, b"<html>")], ids=["400", "422", "a page's 404"])
def test_one_account_clerk_says_nothing_about(
        add_contract, fake_clerk, owner, hours, odd, says):
    """It is asked about once an hour, as everybody is, and stands in nobody's
    way."""
    odd["user_a"] = says
    add_contract("user_a", "pro")
    add_contract("user_b", "pro")
    fake_clerk.gone.add("user_b")
    hours(3)
    assert [(c["needs"], c["user_id"]) for c in owner()] == [
        ("sign_in_gone", "user_b")]
    assert fake_clerk.asked.count(("GET", "user_a")) == 3


def test_the_owners_account_can_be_that_one(add_contract, fake_clerk, owner,
                                            hours, odd, clock):
    """Everybody we asked about is missing, and about the owner's account
    Clerk says nothing: it isn't known whose Clerk this is. Next hour again,
    not every minute for ever."""
    odd["user_owner"] = lambda: clerk_error(400)
    add_contract("user_a", "pro")
    fake_clerk.gone.add("user_a")
    for _ in range(3):
        hours()
        for _ in range(10):
            clock.forward(60)
            contract_loop.run_once()
    assert owner() == []
    assert fake_clerk.asked == [("GET", "user_a"), ("GET", "user_owner")] * 3
    # Another customer is there, so it is ours.
    add_contract("user_b", "pro")
    hours(2)
    assert [c["user_id"] for c in owner()] == ["user_a"]


def test_only_customers_are_asked_about_and_only_once_an_hour(
        add_contract, fake_clerk, owner, hours, clock):
    add_contract("user_a", "pro")
    ended = add_contract("user_b", "pro")
    accounts._tx(lambda conn: contracts.end_tx(
        conn, ended["subscription_id"], at=clock.now, reason="withdrawn"))
    accounts.set_identity("user_c", "carla@example.com", True)
    hours()
    for _ in range(59):
        clock.forward(60)
        contract_loop.run_once()
    assert fake_clerk.asked == [("GET", "user_a")]


def test_the_key_of_another_clerk(add_contract, fake_clerk, owner, hours,
                                  capsys):
    """It knows none of our accounts, not even the owner's: that says
    nothing about a customer."""
    add_contract("user_a", "pro")
    fake_clerk.gone |= {"user_a", "user_owner"}
    hours(4)
    assert owner() == []
    assert "Clerk finds none of our accounts" in capsys.readouterr().out
    # Another customer it does find will do as well.
    add_contract("user_b", "pro")
    hours(2)
    assert [c["needs"] for c in owner()] == ["sign_in_gone"]


@pytest.mark.parametrize("said", [
    clerk_error(500), clerk_error(401), clerk_error(403), clerk_error(429),
    TimeoutError("timed out"), b"[]"], ids=repr)
def test_silence_is_no_answer(add_contract, fake_clerk, owner, hours, said,
                              clock):
    add_contract("user_a", "pro")
    fake_clerk.gone.add("user_a")
    hours()
    fake_clerk.says["GET"] = said
    hours(3)
    assert owner() == []
    # It goes on where it stopped, the next minute.
    fake_clerk.says.clear()
    clock.forward(60)
    contract_loop.run_once()
    assert len(owner()) == 1


def test_a_deploy_in_between(add_contract, fake_clerk, owner, hours, clock):
    """The first answer is remembered, and a process that has just started
    asks again at once: that is no second hour."""
    add_contract("user_a", "pro")
    fake_clerk.gone.add("user_a")
    hours()
    _reset_phase2_modules()
    clock.forward(120)
    contract_loop.run_once()
    assert owner() == []
    _reset_phase2_modules()
    hours()
    assert len(owner()) == 1


def test_it_settles_itself_when_the_plan_ends(add_contract, fake_clerk,
                                              owner, hours, clock):
    c = add_contract("user_a", "pro")
    fake_clerk.gone.add("user_a")
    hours(2)
    assert len(owner()) == 1
    accounts._tx(lambda conn: contracts.end_tx(
        conn, c["subscription_id"], at=clock.now, reason="stripe"))
    hours()
    assert owner() == []
    assert accounts.meta_get("lost_sign_ins") == "{}"


def test_the_owner_deletes_what_is_left_of_the_account(
        client, add_contract, fake_clerk, owner, hours):
    """Its button does all of it, the case too."""
    add_contract("user_a", "pro")
    fake_clerk.gone.add("user_a")
    hours(2)
    assert client.post("/admin/accounts/delete", headers=ADMIN, json={
        "user_id": "user_a", "confirm": True}).json()["done"] is True
    assert owner() == [] and accounts.get_user("user_a") is None


def test_our_own_deletion_is_no_case(api, add_contract, fake_clerk, owner,
                                     hours):
    """Its sign-in is gone and Stripe doesn't answer yet: that ends by
    itself."""
    add_contract("user_a", "pro")
    fake_clerk.says["DELETE"] = lambda: setattr(api, "down", True)
    api.before("DELETE", lambda: api.fail("DELETE"))
    assert account_deletion.delete("user_a", end_plan=True)["done"] is False
    assert fake_clerk.gone == {"user_a"}
    api.down = False
    api.refuse("DELETE", 500)
    hours(3)
    assert owner() == [] and contracts.contract_of("user_a")
    api.refuse("DELETE", 0)
    hours()
    assert contracts.contract_of("user_a") is None
