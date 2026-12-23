"""Customers whose account somebody deleted at Clerk by hand (backend/
lost_sign_ins.py): their plan runs on, and nobody can sign in to cancel it.
It has to come to the owner's list by itself, and nobody else's may."""
from __future__ import annotations

import logging

import pytest

from backend import (account_deletion, accounts, contract_loop, contracts,
                     lost_sign_ins)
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


@pytest.mark.parametrize("said", [clerk_error(500), clerk_error(401),
                                  TimeoutError("timed out"), b"[]"],
                         ids=repr)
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
