"""What an order means for the account around it (backend/orders.py): what
/me and /billing/config say, new minutes, how long projects stay after a
contract's end and exports after it. (Deleting it: test_account_deletion.py.)
"""
from __future__ import annotations

import time

import pytest
from fastapi import HTTPException

from backend import (access, accounts, billing, contract_loop, contracts,
                     main as M)
from backend.auth import User
from backend.jobs import store
from fakes import deliver

DAY = 86400.0
MON_0912 = 1_797_325_920.0      # Tue 15 December 2026, 10:12 in Germany
ADMIN = {"X-Admin-Token": "admin-token"}


@pytest.fixture
def api(shop):
    return shop.stripe


@pytest.fixture
def me(client, bearer):
    return lambda user="user_a": client.get(
        "/me", headers=bearer(user)).json()


def end(contract: dict, reason: str | None, at: float) -> None:
    accounts._tx(lambda conn: contracts.end_tx(
        conn, contract["subscription_id"], at=at, reason=reason or "stripe"))


# ── /me ──────────────────────────────────────────────────────────────


def test_an_account_that_never_ordered(shop, me):
    got = me()
    assert (got["legal_buttons"], got["order"], got["contract"],
            got["documents"], got["new_minutes"]) == (False, None, None, [],
                                                      None)


def test_a_customer(client, shop, add_contract, clock, me):
    clock.set(MON_0912)
    c = add_contract("user_a", "pro")
    got = me()
    label = "CleoCuts Pro, bestellt am 15. Dezember 2026"
    assert got["legal_buttons"] is True and got["order"] is None
    assert got["plan"] == "pro"
    assert got["contract"] == {
        "order_id": c["order_id"], "plan_order_id": c["order_id"],
        "plan": "pro", "plan_name": "Pro",
        "amount": 2999, "currency": "EUR", "status": "active",
        "ordered_at": "2026-12-15T09:12:00Z",
        "active_at": "2026-12-15T09:12:00Z",
        "next_payment_at": "2027-01-15T09:12:00Z", "ends_at": None,
        "name": "Lena Beispiel", "email": "user.a@example.com",
        "change": None, "changed": False, "withdrawal": None,
        "withdraw": [{"order_id": c["order_id"], "label": label,
                      "until": "2026-12-29"}],
        "documents": [{"order_id": c["order_id"], "label": label,
                       "ordered_at": "2026-12-15T09:12:00Z"}]}
    assert got["documents"] == got["contract"]["documents"]
    assert got["new_minutes"] == {"at": "2027-01-15T09:12:00Z",
                                  "minutes": 240}
    # Another account sees nothing of it.
    assert me("user_b")["contract"] is None
    # The day after the last one: nothing to withdraw any more.
    clock.set(MON_0912 + 14 * DAY)
    assert me()["contract"]["withdraw"][0]["until"] == "2026-12-29"
    clock.forward(days=1.2)
    assert me()["contract"]["withdraw"] == []


def test_before_and_after_the_payment(client, shop, api, click, me):
    click()
    got = me()
    assert got["legal_buttons"] is True         # from the first click on
    assert got["order"]["state"] == "open" and got["contract"] is None
    assert got["documents"] == []
    shop.mail.down = True
    api.pay()
    deliver(client, api)
    got = me()
    assert got["order"]["state"] == "paid" and got["plan"] is None
    # Paid, not started: there is a contract, with all rights to end it,
    # and the 14 days haven't begun.
    assert got["contract"]["plan"] == "pro"
    assert got["contract"]["active_at"] is None
    assert got["contract"]["withdraw"][0]["until"] is None
    assert len(got["documents"]) == 1 and got["new_minutes"] is None


def test_the_buttons_stay_for_good(shop, api, click, me, clock):
    click()
    clock.forward(DAY + 60)
    contract_loop.run_once()
    got = me()
    assert got["order"] is None and got["legal_buttons"] is True


def test_cancelled_to_the_end_of_the_month(shop, add_contract, clock, me):
    c = add_contract("user_a", "pro", at=clock.now)
    accounts._tx(lambda conn: contracts.ending_tx(
        conn, c["subscription_id"], c["period_end"]))
    got = me()
    assert got["contract"]["status"] == "ending"
    assert got["contract"]["ends_at"] == accounts.iso(c["period_end"])
    assert got["contract"]["next_payment_at"] is None
    assert got["new_minutes"] is None and got["plan"] == "pro"
    # The refusals' resets_at follows the same rule.
    assert accounts.renews_at(accounts.entitlement("user_a")) is None
    # Its last second: nothing left, whatever Stripe says by then.
    clock.set(c["period_end"])
    got = me()
    assert got["contract"] is None and got["plan"] is None
    assert len(got["documents"]) == 1


def test_cancelled_to_a_later_month(shop, add_contract, clock, me):
    c = add_contract("user_a", "pro", at=clock.now)
    later = accounts.add_months(c["period_end"], 1)
    accounts._tx(lambda conn: contracts.ending_tx(
        conn, c["subscription_id"], later))
    got = me()
    assert got["contract"]["ends_at"] == accounts.iso(later)
    assert got["contract"]["next_payment_at"] == accounts.iso(
        c["period_end"])
    assert got["new_minutes"]["minutes"] == 240


def test_a_payment_is_open(client, shop, api, add_contract, clock, me):
    c = add_contract("user_a", "pro", at=clock.now)
    clock.set(c["period_end"] + 60)
    api.renew(c["subscription_id"], paid=False)
    deliver(client, api)
    got = me()
    assert got["contract"]["status"] == "unpaid"
    assert got["contract"]["next_payment_at"] is None
    assert got["new_minutes"] is None


def test_a_smaller_plan_is_booked(shop, add_contract, add_order, clock, me):
    c = add_contract("user_a", "pro", at=clock.now)
    clock.forward(60)
    o = add_order("user_a", "starter", kind="downgrade", from_plan="pro",
                  subscription_id=c["subscription_id"], due=0)
    contracts.order_move(o["id"], "open", "booked",
                         effective_at=c["period_end"], notice_at=clock.now)
    got = me()
    assert got["order"] is None
    assert got["contract"]["change"] == {
        "order_id": o["id"], "plan": "starter", "plan_name": "Starter",
        "amount": 1199, "starts_at": accounts.iso(c["period_end"]),
        "minutes": 90}
    assert got["new_minutes"] == {"at": accounts.iso(c["period_end"]),
                                  "minutes": 90}
    assert [w["order_id"] for w in got["contract"]["withdraw"]] == [
        o["id"], c["order_id"]]
    assert got["contract"]["withdraw"][0]["label"].startswith(
        "Wechsel zu CleoCuts Starter, bestellt am ")
    assert len(got["contract"]["documents"]) == 2


@pytest.mark.parametrize("months,begins", [(0, False), (1, True)])
def test_a_smaller_plan_that_never_begins(shop, add_contract, add_order,
                                          clock, me, months, begins):
    """Cancelled as well: a plan that would start when the contract is over
    has no day to start on, however well its order is kept."""
    c = add_contract("user_a", "pro", at=clock.now)
    clock.forward(60)
    o = add_order("user_a", "starter", kind="downgrade", from_plan="pro",
                  subscription_id=c["subscription_id"], due=0)
    contracts.order_move(o["id"], "open", "booked",
                         effective_at=c["period_end"], notice_at=clock.now)
    ends = accounts.add_months(c["period_end"], months)
    accounts._tx(lambda conn: contracts.ending_tx(
        conn, c["subscription_id"], ends))
    got = me()["contract"]
    assert (got["status"], got["change"]["order_id"]) == ("ending", o["id"])
    assert got["change"]["starts_at"] == (
        accounts.iso(c["period_end"]) if begins else None)
    # Its own 14 days run all the same.
    assert [w["order_id"] for w in got["withdraw"]] == [o["id"],
                                                        c["order_id"]]
    # Taken back in the portal: it starts after all.
    contracts.contract_note(c["subscription_id"], ends_at=None)
    assert me()["contract"]["change"]["starts_at"] == accounts.iso(
        c["period_end"])


@pytest.mark.parametrize("ways,plan_of", [
    ([], 0), (["done"], 1), (["done", "withdrawn"], 1), (["withdrawn"], 0),
    (["booked"], 0), (["open"], 0)])
def test_the_order_of_the_plan_it_has(shop, add_contract, add_order, clock,
                                      me, ways, plan_of):
    """Which order the plan comes from: not one that waits, hasn't begun or
    was withdrawn, though all of them are its contracts."""
    c = add_contract("user_a", "pro", at=clock.now)
    ids = [c["order_id"]]
    for way in ways:
        clock.forward(60)
        o = add_order("user_a", "studio", kind="upgrade", from_plan="pro",
                      subscription_id=c["subscription_id"])
        ids.append(o["id"])
        if way in ("done", "booked"):
            contracts.order_move(o["id"], "open", way, paid_at=clock.now)
        elif way == "withdrawn":
            contracts.order_move(o["id"], "open", "closed", paid_at=clock.now,
                                 end_reason="withdrawn")
    assert me()["contract"]["plan_order_id"] == ids[plan_of]


@pytest.mark.parametrize("way,changed", [
    ("open", False), ("booked", False), ("taken back", False), ("paid", True),
    ("done", True), ("withdrawn", True)])
def test_whether_a_change_has_begun(shop, add_contract, add_order, clock, me,
                                    way, changed):
    """Withdrawing the whole contract ends it at once, unless its days
    belong to two plans: the same rule as a withdrawal's (declarations)."""
    c = add_contract("user_a", "pro", at=clock.now)
    clock.forward(60)
    o = add_order("user_a", "studio", kind="upgrade", from_plan="pro",
                  subscription_id=c["subscription_id"])
    if way in ("booked", "paid", "done"):
        contracts.order_move(o["id"], "open", way)
    elif way == "taken back":
        contracts.order_move(o["id"], "open", "closed",
                             end_reason="withdrawn")
    elif way == "withdrawn":
        contracts.order_move(o["id"], "open", "closed", active_at=clock.now,
                             end_reason="withdrawn")
    assert me()["contract"]["changed"] is changed


def test_new_minutes_of_the_beta(client, shop, add_contract, fake_clerk,
                                 beta_add, clock, gate, me):
    """For everybody whose minutes are counted: the beta's next month, and
    with a plan whichever comes first."""
    gate("on")
    start = clock.now
    beta_add("tester@example.com", activated_at=start - 10 * DAY)
    fake_clerk.set("user_a", "tester@example.com")
    got = me()["new_minutes"]
    assert got["minutes"] == 300
    assert got["at"] == accounts.iso(accounts.add_months(start - 10 * DAY, 1))
    clock.set(accounts.add_months(start - 10 * DAY,
                                  accounts.beta_months() - 1) + 60)
    assert me()["new_minutes"] is None          # its last month
    c = add_contract("user_a", "starter", at=clock.now)
    assert me()["new_minutes"] == {"at": accounts.iso(c["period_end"]),
                                   "minutes": 90}


def test_an_order_from_a_lost_database(client, shop, api, add_contract, me):
    """Stripe knows a subscription whose order we don't have (a restored
    backup): nothing untrue is shown, and /me works."""
    sub = api.sub("sub_lost", user="user_a", price="price_pro_1")
    sub["metadata"]["order"] = "o_gone"
    billing.store_subscription(sub, "user_a", time.time())
    got = me()
    assert got["contract"] is None and got["plan"] is None
    assert contracts.case_get("order_lost", "sub_lost")


# ── /billing/config ──────────────────────────────────────────────────


def test_config(client, shop, monkeypatch):
    got = client.get("/billing/config").json()
    assert got["sale"] == {"open": True, "reason": None}
    assert got["order_hours"] == 24
    assert got["notes"]["pay"] == ("Bezahlen mit Karte, Apple Pay, Google "
                                   "Pay oder Link.")
    assert got["operator"] == {
        "name": "Vera Muster", "address": "Musterstraße 1, 12345 Musterstadt",
        "phone": "030 23125 000", "hours": "Mo bis Fr 10 bis 12 Uhr",
        "email": "hallo@example.com"}
    # One price that is wrong doesn't close the others' sale …
    billing._price_cache.clear()
    shop.stripe.prices["price_pro_1"]["tax_behavior"] = "exclusive"
    assert client.get("/billing/config").json()["sale"]["open"] is True
    # … all of them do, and so does a setting.
    billing._price_cache.clear()
    shop.stripe.sell(tax_behavior="exclusive")
    assert client.get("/billing/config").json()["sale"] == {
        "open": False, "reason": "price_tax"}
    monkeypatch.setenv("CLEO_SALE_PAUSED", "1")
    assert client.get("/billing/config").json()["sale"] == {
        "open": False, "reason": "paused"}


# ── after the end ────────────────────────────────────────────────────


def project(owner: str = "user_a", **fields) -> str:
    """A finished project of the account."""
    job = store.create("in.mp4", {}, owner_id=owner)
    now = fields.pop("updated_at", time.time())
    store.update(job.id, **{"status": "awaiting_review", "created_at": now,
                            "updated_at": now, **fields})
    return job.id


@pytest.mark.parametrize("rule", ["on", "off", "on since yesterday"])
def test_nothing_goes_earlier_than_30_days_after_the_end(
        shop, add_contract, clock, monkeypatch, rule):
    if rule != "on":
        monkeypatch.setenv("CLEO_STORAGE_RULE", "off")
    c = add_contract("user_a", "pro", at=clock.now - 25 * DAY)
    old = project(created_at=clock.now - 25 * DAY,
                  updated_at=clock.now - 25 * DAY)
    exported = project(created_at=clock.now - 25 * DAY,
                       updated_at=clock.now - 20 * DAY, status="done",
                       output_keys={"primary": "k"},
                       exported_at=clock.now - 80 * DAY)
    others = project("user_b", created_at=clock.now - 25 * DAY)
    if rule == "on since yesterday":    # nothing noted yet
        monkeypatch.setenv("CLEO_STORAGE_RULE", "on")
        assert store.get(old).promised_until is None
    before = store.get(others).storage_dates()
    end(c, "stripe", clock.now)
    contract_loop.run_once()
    keep = clock.now + 30 * DAY
    for job_id in (old, exported):
        dates = store.get(job_id).storage_dates()
        assert dates.edit_until >= keep and dates.expires_at >= keep
    assert store.get(others).storage_dates() == before
    assert contracts.contract_get(c["subscription_id"])[
        "files_until"] == keep
    assert store.get(old).updated_at == clock.now - 25 * DAY
    # The day before: everything is still there; two days after: gone.
    clock.set(keep - DAY)
    sweep = M.purge_expired_jobs if rule == "off" else M.sweep_storage
    sweep()
    assert store.get(old) is not None
    if rule == "on":
        clock.set(keep + 2 * DAY)
        sweep()
        assert store.get(old) is None


def test_a_later_date_is_never_brought_forward(shop, add_contract, clock):
    c = add_contract("user_a", "pro", at=clock.now)
    fresh = project()
    late = project(promised_until=clock.now + 80 * DAY)
    was = {j: store.get(j).storage_dates() for j in (fresh, late)}
    end(c, "withdrawn", clock.now)
    contract_loop.run_once()
    now = {j: store.get(j).storage_dates() for j in (fresh, late)}
    assert now[late] == was[late]
    assert now[fresh].edit_until >= was[fresh].edit_until


def test_a_project_whose_editing_has_ended(shop, add_contract, clock):
    """Only its finished video is left: that one stays, too."""
    c = add_contract("user_a", "pro", at=clock.now)
    job = project(created_at=clock.now - 95 * DAY, status="done",
                  output_keys={"primary": "k"}, promised_until=0.0,
                  exported_at=clock.now - 70 * DAY,
                  edit_ended_at=clock.now - 60 * DAY,
                  updated_at=clock.now - 70 * DAY)
    end(c, "stripe", clock.now)
    contract_loop.run_once()
    assert store.get(job).storage_dates().keep_until >= clock.now + 30 * DAY


def allowed(job_id: str, action: str = "render", user: str = "user_a"
            ) -> bool:
    try:
        access.check_video(User(id=user), action, job_id)
        return True
    except HTTPException:
        return False


@pytest.mark.parametrize("reason,may", [
    ("stripe", True), ("withdrawn", False), ("refunded", False),
    ("dispute_lost", False)])
def test_exports_after_the_end(shop, add_contract, clock, gate, reason, may):
    """The exports were paid with the upload: they outlive the plan, but not
    a withdrawal. Uploads stop with the plan."""
    gate("on")
    accounts.charge("early", "user_a", 60, enforce=False)
    clock.forward(60)
    c = add_contract("user_a", "pro", at=clock.now)
    clock.forward(60)
    accounts.charge("mine", "user_a", 60)
    accounts.charge("theirs", "user_b", 60, enforce=False)
    clock.forward(60)
    assert allowed("mine") and allowed("early")     # the plan runs
    end(c, reason, clock.now)
    clock.forward(60)
    accounts.charge("after", "user_a", 60, enforce=False)
    assert allowed("mine") is may and allowed("mine", "span") is may
    # Not what was uploaded before or after it, nor somebody else's, nor
    # one we know nothing of.
    for job_id in ("early", "after", "theirs", "unknown"):
        assert not allowed(job_id), job_id
    assert not allowed("mine", user="user_b")
    with pytest.raises(HTTPException):
        access.check(User(id="user_a"), "upload")
    accounts.refund("mine")
    assert not allowed("mine")


def test_exports_of_a_withdrawn_change(shop, add_contract, add_order, clock,
                                       gate):
    """The bigger plan was withdrawn, the contract went on and ended later:
    what was uploaded in the bigger plan's days is not paid for."""
    gate("on")
    c = add_contract("user_a", "pro", at=clock.now)
    accounts.charge("pro", "user_a", 60)
    clock.forward(60)
    o = add_order("user_a", "studio", kind="upgrade",
                  subscription_id=c["subscription_id"])
    contracts.order_move(o["id"], "open", "done", active_at=clock.now)
    clock.forward(60)
    accounts.charge("studio", "user_a", 60)
    contracts.order_move(o["id"], "done", "closed", end_reason="withdrawn")
    clock.forward(60)
    end(c, "stripe", clock.now)
    assert allowed("pro") and not allowed("studio")


def test_billing_off_checks_as_before(monkeypatch, auth_on, gate,
                                      add_contract, stripe_api, clock):
    """With billing off nobody looks for contracts."""
    gate("on")
    accounts.charge("mine", "user_a", 60, enforce=False)

    def asked(*args, **kwargs):
        raise AssertionError("asked for contracts while billing is off")
    monkeypatch.setattr(contracts, "orders_of", asked)
    assert not allowed("mine")
