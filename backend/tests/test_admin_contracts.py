"""The owner's list (backend/declarations.py cases and act, admin_contracts
.py): every kind of case has its buttons, a button works once, and the
owner hears of new cases without a word about anybody."""
from __future__ import annotations

import time

import pytest

from backend import (accounts, billing, contracts, declarations, orders,
                     plan_change)
from conftest import OWNER_EMAIL
from test_declarations import (JAN_15, LENA, at, came_back, cancel,
                               change, fresh, granted, loop, open_needs,
                               order_of, sub_of, withdraw, world)  # noqa: F401


@pytest.fixture
def admin_headers(monkeypatch):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "a" * 40)
    return {"X-Admin-Token": "a" * 40}


@pytest.fixture
def owner(client, world, monkeypatch, admin_headers):  # noqa: F811
    """owner.list(view) and owner.act(id, action, …), as the dashboard
    calls them."""
    class Owner:
        def list(self, view="open"):
            r = client.get(f"/admin/contracts?view={view}",
                           headers=admin_headers)
            assert r.status_code == 200, r.text
            return r.json()["cases"]

        def act(self, case_id, action, status=200, **more):
            r = client.post("/admin/contracts/act", headers=admin_headers,
                            json={"id": case_id, "action": action, **more})
            assert r.status_code == status, r.text
            return r.json()

        def enter(self, status=200, **body):
            r = client.post("/admin/contracts/enter", headers=admin_headers,
                            json={"name": "Lena Beispiel", "email": LENA,
                                  "lang": "de", **body})
            assert r.status_code == status, r.text
            return r.json()
    return Owner()


# ── who somebody is ──────────────────────────────────────────────────


@pytest.fixture
def search(client, admin_headers):
    """search(q): who the owner finds, each account with its buyer."""
    def _search(q):
        r = client.post("/admin/users/search", headers=admin_headers,
                        json={"q": q})
        assert r.status_code == 200, r.text
        return {u["id"]: u["buyer"] for u in r.json()["users"]}
    return _search


def test_a_customer_is_found_by_what_their_contract_says(
        search, world, add_contract, add_order):
    """An account with a hidden address says nothing of who it is; the
    person writes with their own one, or with their name."""
    accounts.ensure_user("user_a", "q7x2@relay.example.com")
    contract = add_contract(name="Lena Müller-Beispiel")
    accounts.ensure_user("user_b", "mia@example.com")
    waiting = add_order("user_b", email="bought@example.com",
                        email_norm="bought@example.com")
    accounts.ensure_user("user_c", "nobody@example.org")
    buyer = {"name": "Lena Müller-Beispiel", "email": LENA}
    order = contracts.order_get(contract["order_id"])
    for q in ("lena müller", "Müller-Beispiel, Lena", "muller", "MÜLLER",
              LENA, f"Lena <{LENA}>", "q7x2",
              order["id"], order["id"].upper(), order["subscription_id"],
              order["customer_id"], order["invoice_id"]):
        assert search(q) == {"user_a": buyer}, q
    # Ordered and never paid: there is only the address it was ordered with.
    for q in (waiting["id"], "bought@example.com", "mia"):
        assert search(q) == {
            "user_b": {"name": None, "email": "bought@example.com"}}, q
    assert search("nobody") == {"user_c": None}
    assert search("lena mia") == search("o_unknown") == {}


def test_the_newest_contract_says_who_it_is(search, world, add_contract):
    old = add_contract(name="Lena Beispiel")
    world.clock.forward(days=40)
    accounts._tx(lambda c: contracts.end_tx(
        c, old["subscription_id"], at=time.time(), reason="cancelled"))
    add_contract(name="Lena Neumann")
    now = {"user_a": {"name": "Lena Neumann", "email": LENA}}
    assert search("neumann") == search("beispiel") == now
    assert search(old["order_id"]) == now


def test_without_billing_nobody_is_found_by_a_contract(
        search, world, add_contract, monkeypatch):
    add_contract()
    accounts.ensure_user("user_a", "q7x2@relay.example.com")
    monkeypatch.delenv("STRIPE_SECRET_KEY")
    assert search("beispiel") == {}
    assert search("q7x2") == {"user_a": None}


# ── the rows ─────────────────────────────────────────────────────────


def test_a_row_says_what_the_owner_needs(owner, world, add_contract):
    contract = add_contract()
    world.clock.forward(days=7)
    withdraw(None)
    [row] = owner.list()
    assert row["needs"] == "signed_out" and row["kind"] == "withdraw"
    assert (row["name"], row["email"], row["user_id"]) == (
        "Lena Beispiel", LENA, "user_a")
    assert row["contract"] == "CleoCuts Pro, bestellt am 15. Dezember 2026"
    assert (row["plan"], row["ends_at"]) == ("pro", "2027-01-15T09:12:00Z")
    assert row["actions"] == ["withdraw_now", "dismiss"]
    assert row["proposal"] == {"paid": 2999, "price": 2999, "kept": 677,
                               "back": 2322, "days": 7, "month_days": 31}
    buyer = {"name": "Lena Beispiel", "email": LENA}
    assert row["buyer"] == buyer
    assert row["orders"] == [{"order_id": contract["order_id"],
                              "label": row["contract"], "user_id": "user_a",
                              "buyer": buyer, "proposal": row["proposal"]}]
    assert row["refund"] is None and row["declared"]["end"] is None


def test_the_buyer_stands_beside_what_somebody_typed(owner, add_contract):
    """Signed out anybody can type an address: the owner sees whose contract
    it is before money goes back."""
    add_contract()
    withdraw(None, name="Max Muster")
    [row] = owner.list()
    assert (row["needs"], row["name"]) == ("signed_out", "Max Muster")
    assert row["buyer"] == {"name": "Lena Beispiel", "email": LENA}
    withdraw(None, name="Max Muster", email="typo@example.com")
    [_, stranger] = owner.list()
    assert stranger["needs"] == "no_contract" and stranger["buyer"] is None


def test_recent_shows_what_needed_no_hand(owner, world, add_contract):
    add_contract()
    cancel(end="2027-02-01")
    assert owner.list() == []
    [row] = owner.list("recent")
    assert row["effect"] == "ends" and row["actions"] == []
    assert row["declared"] == {"type": "ordinary", "reason": None,
                               "end": "2027-02-01"}
    world.clock.forward(days=91)
    assert owner.list("recent") == []


def test_only_the_owner(client, world, bearer):
    for method, path in (("get", "/admin/contracts"),
                         ("post", "/admin/contracts/act"),
                         ("post", "/admin/contracts/enter")):
        for headers in ({}, bearer()):
            r = getattr(client, method)(path, headers=headers)
            assert r.status_code in (401, 403, 404), path


def test_every_kind_of_case_can_be_shown_and_dismissed(owner, world,
                                                       add_contract):
    order_id = add_contract()["order_id"]
    for needs in declarations.NEEDS:
        contracts.case_add(needs, key=needs, order_id=order_id)
        # One about nothing we still have.
        contracts.case_add(needs, key=f"{needs}-2")
    rows = owner.list()
    assert len(rows) == 2 * len(declarations.NEEDS)
    for row in rows:
        assert row["actions"][-1] == "dismiss"
        done = owner.act(row["id"], "dismiss", note="Angerufen.\nAlles gut.")
        assert done["handled_at"] and done["note"] == "Angerufen.\nAlles gut."
        assert done["handled_by"] and done["actions"] == []
        owner.act(row["id"], "dismiss", 409)
    assert owner.list() == []


def test_wrong_taps(owner, world, add_contract):
    add_contract()
    cancel()
    done = contracts.cases(False)[0]["id"]
    owner.act("d_nothing", "dismiss", 404)
    owner.act(done, "dismiss", 404)             # it never needed a hand
    cancel(type="extraordinary", reason="x")
    [row] = owner.list()
    got = owner.act(row["id"], "withdraw_now", 400)
    assert got["params"]["choices"] == ["end_now", "dismiss"]
    owner.act(row["id"], "dismiss", 400, note="x" * 501)
    owner.act(row["id"], "end_now", 400, amount=-1)
    owner.act(row["id"], "end_now", 400, amount=3000)   # more than was paid
    owner.act(row["id"], "end_now", 400, amount="5")
    assert came_back(world) == 0 and granted() == "pro"


# ── withdraw_now ─────────────────────────────────────────────────────


def test_a_withdrawal_signed_out_is_carried_out(owner, world, add_contract):
    contract = add_contract()
    world.clock.forward(days=7)
    _, decl = withdraw(None)
    world.clock.forward(days=2)     # the owner is slow: the day it arrived
    row = owner.act(decl["id"], "withdraw_now")
    assert (row["refund"]["state"], row["refund"]["amount"]) == ("done", 2322)
    assert row["handled_at"] and row["needs"] == "signed_out"
    assert came_back(world) == 2322 and granted() is None
    assert sub_of(world, contract)["status"] == "canceled"
    mail = world.mail.last()
    assert mail.subject == ("Zu deinem Widerruf: CleoCuts Pro, bestellt am "
                            "15. Dezember 2026")
    assert "Wir erstatten 23,22 € (29,99 € minus 7 Tage)" in mail.text
    owner.act(decl["id"], "withdraw_now", 409)
    assert came_back(world) == 2322


def test_stripe_is_silent_at_the_button(owner, world, add_contract):
    """Written down first: the loop does the rest."""
    add_contract()
    _, decl = withdraw(None)
    world.stripe.down = True
    row = owner.act(decl["id"], "withdraw_now")
    assert row["state"] == "new" and row["refund"]["state"] == "waiting"
    world.stripe.down = False
    assert loop(world, seconds=61) == 1
    assert came_back(world) == 2999


def test_a_withdrawal_after_changes_counts_every_plan(owner, world,
                                                      add_contract):
    """Pro for 7 days (6,77 €), Studio for 3 (6,77 €): 76,76 € were paid."""
    contract = add_contract()
    world.clock.forward(days=7)
    world.stripe.needs_approval = False
    start = world.clock.now
    up = change(contract, "upgrade", "studio", state="paid", paid_at=start,
                paid_amount=4677, paid_currency="EUR", invoice_id="in_up",
                effective_at=start, notice_at=start)
    inv = dict(world.stripe.invoices[contract["subscription_id"]][0],
               id="in_up", total=4677)
    world.stripe._add_invoice(sub_of(world, contract), inv)
    world.stripe._settle_invoice(inv)
    contracts.order_move(up["id"], "paid", "done", active_at=start)
    world.clock.forward(days=3)
    withdraw(order=contract["order_id"])
    [row] = owner.list()
    assert row["needs"] == "after_change"
    assert (row["proposal"]["kept"], row["proposal"]["back"]) == (
        677 + 677, 7676 - 1354)
    owner.act(row["id"], "withdraw_now")
    assert came_back(world) == 7676 - 1354
    assert world.stripe._paid("pi_in_up")[1] == 4677
    assert {o["state"] for o in contracts.orders_of("user_a")} == {"closed"}
    assert "Wir erstatten 63,22 € auf das Zahlungsmittel" in (
        world.mail.last().text)


def test_a_withdrawal_after_an_undone_change(owner, world, add_contract):
    """Pro on 9 days, Studio on 3 between them, settled when it was undone:
    Pro keeps its 9 days (8,71 €) of its own payment."""
    contract = add_contract()
    world.clock.forward(days=5)
    up = change(contract, "upgrade", "studio", state="done",
                paid_at=world.clock.now, paid_amount=4500,
                active_at=world.clock.now, invoice_id="in_up")
    world.clock.forward(days=3)
    contracts.order_move(up["id"], "done", "closed", end_reason="withdrawn")
    accounts._tx(lambda conn: contracts.grant_tx(
        conn, contract["subscription_id"], order_of(contract),
        at=world.clock.now, start=world.clock.now,
        end=world.clock.now + 26 * 86400))
    world.clock.forward(days=4)
    got, _ = withdraw(order=contract["order_id"])
    assert got["effect"]["code"] == "check"
    [row] = owner.list()
    assert (row["proposal"]["days"], row["proposal"]["kept"],
            row["proposal"]["back"]) == (9, 871, 2128)


def test_a_withdrawal_weeks_too_late(owner, world, add_contract):
    """Another month was paid since: ending that one, with the rest of its
    price or without, is all there is to do."""
    contract = add_contract()
    world.clock.set(JAN_15 + 60)
    inv = world.stripe.renew(contract["subscription_id"])
    accounts._tx(lambda conn: billing._month_tx(
        conn, contract["subscription_id"], billing.invoice_facts(inv)))
    world.clock.forward(days=10)
    withdraw()
    [row] = owner.list()
    assert row["needs"] == "late"
    assert row["actions"] == ["end_now", "dismiss"]
    assert (row["proposal"]["days"], row["proposal"]["back"]) == (10, 2032)
    owner.act(row["id"], "withdraw_now", 400)
    owner.act(row["id"], "end_now", amount=2032)
    assert world.stripe._paid(f"pi_{inv['id']}")[1] == 2032
    assert "Dein Tarif ist beendet. Wir erstatten 20,32 € auf" in (
        world.mail.last().text)


def test_one_of_several_is_named(owner, world, add_contract):
    add_contract()
    two = add_contract("user_b", "starter")
    world.clock.forward(days=7)
    for uid in ("user_a", "user_b"):
        contracts.contract_note(
            contracts.contract_of(uid)["subscription_id"],
            email_norm="both@example.com")
    withdraw(None, email="both@example.com")
    [row] = owner.list()
    got = {o["user_id"]: (o["buyer"]["email"], o["proposal"]["price"],
                          o["proposal"]["back"]) for o in row["orders"]}
    assert got == {"user_a": (LENA, 2999, 2322),        # 7 of 31 days
                   "user_b": ("user.b@example.com", 1199, 928)}
    owner.act(row["id"], "withdraw_now", order_id=two["order_id"])
    assert fresh(two)["ended_at"] and granted("user_a") == "pro"


@pytest.mark.parametrize("copied", [
    f"\u202a{LENA}\u202c", f"{LENA}\u200b", f"\ufeff{LENA}"])
def test_a_letter_with_a_copied_address(owner, add_contract, copied):
    """Copied out of a mail program into "Brief oder E-Mail eintragen"."""
    contract = add_contract()
    got = owner.enter(kind="cancel", received_on="2026-12-15", email=copied)
    assert got["effect"]["code"] == "ends"
    assert got["declared"]["email"] == LENA
    assert fresh(contract)["ends_at"]


def test_no_contract_found_and_then_found(owner, world, add_contract):
    contract = add_contract()
    withdraw(None, name="Max Muster", email="typo@example.com")
    [row] = owner.list()
    assert row["needs"] == "no_contract"
    owner.act(row["id"], "withdraw_now", 400)
    owner.act(row["id"], "withdraw_now", 400, order_id="o_unknown")
    owner.act(row["id"], "withdraw_now", order_id=contract["order_id"])
    assert came_back(world) == 2999
    # To the address typed, and to the one that ordered.
    assert [m.to for m in world.mail.sent[-2:]] == ["typo@example.com", LENA]


# ── whose contract it may be ─────────────────────────────────────────

HIDDEN = "hollow.lobbies@icloud.example"


@pytest.fixture
def hidden(add_contract):
    """Bought with a hidden address."""
    return add_contract(email=HIDDEN, email_norm=HIDDEN)


def test_the_owner_says_whose_cancellation_it_is(owner, world, hidden):
    """One tap instead of entering it all again. It counts from the day it
    arrived: the month charged since goes back."""
    cancel(None, email="lena@example.com", reason=None)
    [row] = owner.list()
    assert (row["needs"], row["kind"]) == ("similar", "cancel")
    assert row["actions"] == ["assign", "dismiss"]
    assert row["orders"] == [{
        "order_id": hidden["order_id"], "user_id": "user_a",
        "label": "CleoCuts Pro, bestellt am 15. Dezember 2026",
        "buyer": {"name": "Lena Beispiel", "email": HIDDEN},
        "proposal": None}]
    world.clock.set(JAN_15 + 3 * 86400)
    inv = world.stripe.renew(hidden["subscription_id"])
    accounts._tx(lambda conn: billing._month_tx(
        conn, hidden["subscription_id"], billing.invoice_facts(inv)))
    world.mail.sent.clear()
    done = owner.act(row["id"], "assign")
    assert done["handled_at"] and done["actions"] == []
    assert fresh(hidden)["ended_at"] and came_back(world) == 2999
    # Both addresses hear of it, and no other row waits.
    assert {m.to for m in world.mail.sent} == {"lena@example.com", HIDDEN}
    assert all("schon seit dem 15. Januar 2027 beendet" in m.text
               for m in world.mail.sent)
    assert owner.list() == []
    both = {c["via"]: c for c in owner.list("recent")}
    assert (both["owner"]["effect"], both["owner"]["user_id"]) == (
        "ends", "user_a")
    assert (both["web"]["effect"], both["web"]["why"]) == ("none",
                                                           "assigned")
    owner.act(row["id"], "assign", 409)


def test_a_withdrawal_goes_on_as_one_that_came_by_letter(owner, world,
                                                         hidden):
    withdraw(None, email="lena@example.com")
    world.clock.forward(days=3)
    [row] = owner.list()
    owner.act(row["id"], "assign", order_id=hidden["order_id"])
    [now] = owner.list()
    assert (now["needs"], now["user_id"]) == ("signed_out", "user_a")
    assert now["received_at"] == row["received_at"]
    assert fresh(hidden)["ends_at"] and came_back(world) == 0
    owner.act(now["id"], "withdraw_now")
    assert came_back(world) == 2999


def test_a_wish_and_a_reason_come_along(owner, world, hidden):
    cancel(None, email="lena@example.com", end="2027-03-10")
    [row] = owner.list()
    owner.act(row["id"], "assign")
    assert fresh(hidden)["ends_at"] == at(15, 9, 3, 2027)
    world.clock.forward(days=1)
    contracts.contract_note(hidden["subscription_id"], ends_at=None,
                            ends_confirmed_at=None)
    cancel(None, email="lena@example.com", type="extraordinary",
           reason="Kein Ton.")
    [row] = owner.list()
    owner.act(row["id"], "assign")
    [now] = owner.list()
    assert (now["needs"], now["declared"]["reason"]) == ("extraordinary",
                                                         "Kein Ton.")


def test_two_of_that_name_and_only_those(owner, world, hidden, add_contract):
    other = add_contract("user_b", "starter")
    stranger = add_contract("user_c", name="Kim Muster")
    cancel(None, email="lena@example.com")
    [row] = owner.list()
    assert {o["order_id"] for o in row["orders"]} == {hidden["order_id"],
                                                      other["order_id"]}
    for wrong in ({}, {"order_id": stranger["order_id"]},
                  {"order_id": "o_unknown"}, {"order_id": 7}):
        owner.act(row["id"], "assign", 400, **wrong)
    assert owner.list() == [row]
    owner.act(row["id"], "assign", order_id=other["order_id"])
    assert fresh(other)["ends_at"] and not fresh(hidden)["ends_at"]
    assert not fresh(stranger)["ends_at"]


def test_a_hint_that_came_to_nothing(owner, world, hidden):
    """She has written again since, with the right address."""
    cancel(None, email="lena@example.com")
    cancel(None, email=HIDDEN)
    [row] = owner.list()
    assert (row["needs"], row["orders"], row["actions"]) == (
        "similar", [], ["dismiss"])
    owner.act(row["id"], "assign", 400)
    owner.act(row["id"], "dismiss")


def test_assigned_once_however_often_it_is_tapped(owner, world, hidden,
                                                  monkeypatch):
    """Two taps at once: the second finds it dealt with, and there is one
    declaration more, not two."""
    cancel(None, email="lena@example.com")
    [row] = owner.list()
    real, seen = declarations.declare, []

    def slow(*args, **kwargs):
        if not seen:
            seen.append(1)
            owner.act(row["id"], "assign")
        return real(*args, **kwargs)
    monkeypatch.setattr(declarations, "declare", slow)
    owner.act(row["id"], "assign", 409)
    assert len(contracts.cases(False, since=0)) == 2


# ── the other buttons ────────────────────────────────────────────────


def test_ended_for_good_cause(owner, world, add_contract):
    contract = add_contract()
    world.clock.forward(days=7)
    cancel(type="extraordinary", reason="Nichts geht.")
    [row] = owner.list()
    assert (row["proposal"]["back"], row["proposal"]["days"]) == (2322, 7)
    done = owner.act(row["id"], "end_now", amount=2322)
    assert done["refund"]["state"] == "done"
    assert came_back(world) == 2322 and granted() is None
    assert fresh(contract)["end_reason"] == "owner"
    text = world.mail.last().text
    assert "Dein Vertrag ist beendet" in text and "23,22 €" in text


def test_ended_without_money(owner, world, add_contract):
    add_contract()
    cancel(type="extraordinary", reason="x")
    owner.act(owner.list()[0]["id"], "end_now")
    assert came_back(world) == 0 and granted() is None
    assert "erstatten" not in world.mail.last().text


def test_ended_in_a_later_month(owner, world, add_contract):
    """The money goes back from the month that runs."""
    contract = add_contract()
    world.clock.set(JAN_15 + 60)
    inv = world.stripe.renew(contract["subscription_id"])
    accounts._tx(lambda conn: billing._month_tx(
        conn, contract["subscription_id"], billing.invoice_facts(inv)))
    cancel(type="extraordinary", reason="x")
    owner.act(owner.list()[0]["id"], "end_now", amount=2000)
    assert world.stripe._paid(f"pi_{inv['id']}")[1] == 2000


def test_stripe_must_say_what_was_paid(owner, world, add_contract):
    add_contract()
    cancel(type="extraordinary", reason="x")
    [row] = owner.list()
    world.stripe.down = True
    owner.act(row["id"], "end_now", 502, amount=100)
    assert open_needs() == ["extraordinary"] and granted() == "pro"


def test_paid_and_never_unlocked(owner, world, add_contract, monkeypatch):
    contract = add_contract(notice=False, unlocked=False)
    order = order_of(contract)
    contracts.case_add("not_unlocked", key=order["id"], user_id="user_a",
                       order_id=order["id"],
                       subscription_id=contract["subscription_id"])
    [row] = owner.list()
    assert row["actions"] == ["retry", "end_now", "dismiss"]
    world.mail.down = True
    owner.act(row["id"], "retry")
    assert open_needs() == ["not_unlocked"]     # still nothing sent
    done = owner.act(row["id"], "end_now")
    assert done["refund"]["amount"] == 2999 and came_back(world) == 2999
    assert open_needs() == []


@pytest.mark.parametrize("queued", [False, True])
def test_paid_and_unlocked_by_the_button(owner, world, add_contract, queued):
    """The mail is there and waits, or it couldn't even be made: "retry"
    sends it now, the plan starts, the row is gone."""
    contract = add_contract(notice=False, unlocked=False)
    order = order_of(contract)
    contracts.case_add("not_unlocked", key=order["id"], user_id="user_a",
                       order_id=order["id"],
                       subscription_id=contract["subscription_id"])
    if queued:
        world.mail.down = True
        assert orders.make_papers(order["id"])
        assert contracts.mail_for("contract", order_id=order["id"])[
            "state"] == "queued"
        world.mail.down = False
    assert granted() is None
    owner.act(owner.list()[0]["id"], "retry")
    assert granted() == "pro" and open_needs() == []
    assert [m.subject.split(":")[0] for m in world.mail.sent] == [
        "Dein CleoCuts-Vertrag"]


def test_a_change_is_undone(owner, world, add_contract, monkeypatch):
    contract = add_contract()
    world.clock.forward(days=7)
    start = world.clock.now
    up = change(contract, "upgrade", "studio", state="done", credit_days=24,
                paid_at=start, paid_amount=4677, active_at=start)
    numbers = {"paid": 4677, "price": 6999, "kept": 1580, "back": 3097,
               "days": 7, "month_days": 31}
    monkeypatch.setattr(plan_change, "undo_quote",
                        lambda order_id, received: numbers)
    calls = []

    def undo(order_id, received, declaration_id):
        calls.append((order_id, received, declaration_id))
        if world.stripe.down:
            raise billing.BillingProviderError(503, "down")
        return numbers
    monkeypatch.setattr(plan_change, "undo_upgrade", undo)
    world.clock.forward(days=7)
    _, decl = withdraw(order=up["id"])
    [row] = owner.list()
    assert row["proposal"] == numbers
    world.stripe.down = True
    owner.act(row["id"], "undo_change", 502)
    assert open_needs() == ["change_withdrawn"]
    world.stripe.down = False
    owner.act(row["id"], "undo_change")
    assert calls[-1] == (up["id"], decl["received_at"], decl["id"])
    text = world.mail.last().text
    assert ("Dein Wechsel zu Studio ist widerrufen. Es gilt wieder Pro, "
            "zuerst für die 24 Tage, die wir dir angerechnet haben.") in text
    assert "Wir erstatten 30,97 € (46,77 € minus 7 Tage Studio)." in text


def test_a_failed_refund_is_repeated(owner, world, add_contract):
    add_contract()
    world.stripe.refund_status = "failed"
    withdraw()
    [row] = owner.list()
    assert (row["needs"], row["refund"]["state"]) == ("refund_failed",
                                                      "failed")
    owner.act(row["id"], "retry")           # fails again: a row of its own
    [again] = owner.list()
    assert again["id"] != row["id"] and again["needs"] == "refund_failed"
    world.stripe.refund_status = "succeeded"
    owner.act(again["id"], "retry")
    assert came_back(world) == 2999 and owner.list() == []


def test_a_failed_mail_is_repeated(owner, world, add_contract):
    add_contract()
    world.mail.refuse = (422, "invalid_attachment")
    cancel()
    [row] = owner.list()
    assert row["needs"] == "mail_failed"
    assert row["why"] == "422:invalid_attachment"
    assert (row["name"], row["email"]) == ("Lena Beispiel", LENA)
    world.mail.refuse = None
    owner.act(row["id"], "retry")
    assert len(world.mail.sent) == 1 and owner.list() == []


def test_what_stripe_would_not_take_is_repeated(owner, world, add_contract):
    contract = add_contract()
    world.stripe.forbidden = {"/v1/subscriptions"}
    _, decl = cancel()
    for _ in range(6):
        loop(world, seconds=3600)
    [row] = owner.list()
    assert (row["needs"], row["why"]) == ("stripe_failed", "stripe_403")
    owner.act(row["id"], "retry")
    assert open_needs() == ["stripe_failed"]
    world.stripe.forbidden = set()
    owner.act(row["id"], "retry")
    assert owner.list() == []
    assert sub_of(world, contract)["cancel_at_period_end"] is True


# ── entered by hand ──────────────────────────────────────────────────


def test_a_letter_counts_from_the_day_it_arrived(owner, world, add_contract):
    contract = add_contract()
    world.clock.set(at(30, 12))                 # the day after the last one
    got = owner.enter(kind="withdraw", received_on="2026-12-22")
    assert got["received_at"].startswith("2026-12-22")
    assert "id" not in got and got["effect"]["code"] == "check"
    [row] = owner.list()
    assert row["proposal"]["days"] == 7 and row["via"] == "owner"
    text = world.mail.last().text
    assert "dein Widerruf ist am 22. Dezember 2026 eingegangen." in text
    owner.act(row["id"], "withdraw_now")
    assert came_back(world) == 2322 and fresh(contract)["ended_at"]


def test_a_letter_from_before_the_renewal(owner, world, add_contract):
    """It arrived on 14 January, the month was renewed on the 15th and it is
    typed in on the 18th: over since the 15th, that payment goes back."""
    contract = add_contract()
    world.clock.set(JAN_15 + 60)
    inv = world.stripe.renew(contract["subscription_id"])
    accounts._tx(lambda conn: billing._month_tx(
        conn, contract["subscription_id"], billing.invoice_facts(inv)))
    world.clock.forward(days=3)
    got = owner.enter(kind="cancel", received_on="2027-01-14")
    assert got["effect"]["ends_at"] == "2027-01-15T09:12:00Z"
    assert came_back(world) == 2999 and granted() is None
    text = world.mail.last().text
    assert "schon seit dem 15. Januar 2027 beendet" in text
    assert "bekommst du ganz zurück" in text


def test_a_letter_from_before_a_change_of_plan(owner, world, add_contract):
    """The customer ordered a bigger plan after sending it: that month is
    wanted and paid, it ends with it."""
    contract = add_contract()
    world.clock.forward(days=7)
    start = world.clock.now
    up = change(contract, "upgrade", "studio", state="done",
                effective_at=start, active_at=start, paid_at=start,
                paid_amount=4677, invoice_id="in_up")
    accounts._tx(lambda conn: contracts.grant_tx(
        conn, contract["subscription_id"], up, at=start, start=start))
    got = owner.enter(kind="cancel", received_on="2026-12-20")
    assert got["effect"]["ends_at"] == "2027-01-22T09:12:00Z"
    assert came_back(world) == 0 and granted() == "studio"


def test_a_letter_from_the_day_of_the_purchase(owner, world, add_contract):
    """Noon stands for a day we know no time of: it must not come before the
    purchase."""
    contract = add_contract(at=at(15, 15))
    world.clock.set(at(16, 9))
    got = owner.enter(kind="cancel", received_on="2026-12-15")
    assert got["effect"]["ends_at"] == "2027-01-15T15:12:00Z"
    assert came_back(world) == 0 and granted() == "pro"
    assert sub_of(world, contract)["cancel_at_period_end"] is True


@pytest.mark.parametrize("body,field", [
    ({"kind": "case", "received_on": "2026-12-15"}, "kind"),
    ({"kind": "cancel"}, "received_on"),
    ({"kind": "cancel", "received_on": "2026-12-16"}, "received_on"),
    ({"kind": "cancel", "received_on": "2025-12-01"}, "received_on"),
    ({"kind": "cancel", "received_on": "2026-12-15", "name": ""}, "name")])
def test_a_wrong_entry(owner, world, body, field):
    assert owner.enter(400, **body)["params"]["field"] == field


# ── the owner hears of it ────────────────────────────────────────────


def test_one_mail_about_everything_new(world, add_contract, owner_email,
                                       monkeypatch):
    add_contract()
    withdraw(None)
    cancel(None, email="nobody@example.com")
    cancel(None, email="nobody2@example.com")
    world.mail.sent.clear()
    loop(world)
    [mail] = world.mail.sent
    assert (mail.to, mail.subject) == (OWNER_EMAIL,
                                       "3 Fälle warten auf dich")
    assert "- Kündigung oder Widerruf ohne Anmeldung\n" in mail.text
    assert "keinen Vertrag finden (2-mal)" in mail.text
    assert "https://cleocuts.com/app/admin" in mail.text
    for secret in ("Lena", "user", "nobody", "Pro"):
        assert secret not in mail.text
    loop(world)
    assert len(world.mail.sent) == 1            # told once
    cancel(None, email="nobody3@example.com")
    loop(world, seconds=30)
    assert len(world.mail.to(OWNER_EMAIL)) == 1     # not every minute
    loop(world, seconds=600)
    # What fits nobody waits for something that matters, or some hours.
    assert len(world.mail.to(OWNER_EMAIL)) == 1
    loop(world, seconds=6 * 3600)
    assert world.mail.last().subject == "Ein Fall wartet auf dich"
    monkeypatch.setenv("CLEO_CONTRACT_NOTICE_TO", "desk@example.com")
    world.clock.forward(601)
    contracts.case_add("late", key="x")
    loop(world)
    assert world.mail.last().to == "desk@example.com"


def test_nobody_to_tell(world, caplog):
    contracts.case_add("late", key="x")
    loop(world)
    loop(world)
    lines = [r for r in caplog.records if "CLEO_CONTRACT_NOTICE_TO"
             in r.message]
    assert len(lines) == 1 and contracts.cases()[0]["noticed_at"] is None


def test_a_notice_that_fails_makes_no_new_case(world, owner_email):
    contracts.case_add("late", key="x")
    world.mail.refuse = (422, "invalid_to_address")
    loop(world)
    assert contracts.mail_for("owner_notice")["state"] == "failed"
    assert open_needs() == ["late"]


def test_the_overview_counts_them(client, world, admin_headers, monkeypatch):
    def overview():
        return client.get("/admin/overview", headers=admin_headers).json()
    got = overview()
    assert got["contracts"] == {"open": 0, "oldest_at": None, "strangers": 0}
    assert "contract_cases" not in [w["code"] for w in got["warnings"]]
    contracts.case_add("late", key="x")
    got = overview()
    assert got["contracts"] == {"open": 1,
                                "oldest_at": "2026-12-15T09:12:00Z",
                                "strangers": 0}
    assert {"code": "contract_cases", "level": "warn", "count": 1} in (
        got["warnings"])
    monkeypatch.delenv("STRIPE_SECRET_KEY")     # billing off
    assert "contracts" not in overview()
