"""Where selling and ending meet something unlucky or somebody unkind: the
hour after a month's end, a stranger with a customer's address, Stripe that
says no, a bank that takes money back, texts that change in between.

Every part is real, as in test_selling_flow.py. What is asked: is what we
wrote to the customer true to the cent, and does the owner see what needs
a hand?
"""
from __future__ import annotations

import re

import pytest

from backend import (accounts, contract_deps, contract_loop, contract_pdf,
                     contracts, declarations, guard, identity, limits,
                     terms_text)
from backend.auth import User
from fakes import pdf_text
from test_selling_flow import ADMIN, MAIL, Customer, at

CHARGED_NO_MORE = "nichts mehr abgebucht"
JAN_15 = at(15, month=1, year=2027)


@pytest.fixture
def lena(client, shop, clock, bearer, fake_clerk, monkeypatch):
    clock.set(at(15))
    fake_clerk.set("user_a", MAIL)
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "a" * 40)
    return Customer(client, shop, clock, bearer, "in_order")


def stranger(lena, kind, status=200, sender="203.0.113.9", **more):
    """Somebody who isn't signed in sends one of the two forms."""
    r = lena.client.post(f"/contract/{kind}", headers={"X-Real-IP": sender},
                         json={"name": "x", "email": MAIL, "lang": "de",
                               "token": contracts.new_id("t"), **more})
    assert r.status_code == status, r.text
    lena.events()
    return r


def sub_of(lena):
    [sub] = lena.stripe.subs.values()
    return sub


def needs(lena):
    return [c["needs"] for c in lena.cases()]


def month_over(lena, seconds=600, **how):
    """The month is over and Stripe has begun the next one."""
    lena.clock.set(sub_of(lena)["items"]["data"][0]["current_period_end"]
                   + seconds)
    inv = lena.stripe.renew(sub_of(lena)["id"], **how)
    lena.events()
    return inv


# ── for good cause ───────────────────────────────────────────────────


def test_good_cause_ends_with_the_paid_month_whatever_day_is_wished(lena):
    lena.buy()
    lena.clock.set(at(20))
    effect = lena.say("cancel", type="extraordinary", reason="Kein Ton.",
                      end="2027-03-20")
    assert (effect["code"], effect["ends_at"], effect["later"]) == (
        "ends_latest", "2027-01-15T09:12:00Z", False)
    assert sub_of(lena)["cancel_at_period_end"] is True
    text = lena.mail.last().text
    assert CHARGED_NO_MORE in text
    assert "spätestens am 15. Januar 2027" in text
    assert "Ende des Vertrags: 20. März 2027" in text       # as declared
    [row] = lena.cases()
    assert row["declared"]["end"] == "2027-03-20"
    month_over(lena)
    lena.loops()
    assert lena.money() == (2999, 0) and lena.plan() is None


@pytest.mark.parametrize("lang,true,false", [
    ("de", "zahlst du wie bisher", "Keiner davon verlängert sich"),
    ("en", "you pay as before", "None of them renews")])
def test_several_contracts_and_a_later_day(lena, add_contract, lang, true,
                                           false):
    for user in ("user_a", "user_b"):
        add_contract(user, "pro", email=MAIL, email_norm=MAIL)
    stranger(lena, "cancel", lang=lang, end="2027-03-20")
    text = lena.mail.sent[0].text
    assert true in text and false not in text
    assert ("20. März 2027" if lang == "de" else "20 March 2027") in text


# ── the hour after a month's end ─────────────────────────────────────


def test_cancelled_before_the_new_month_is_charged(lena):
    """Stripe charges a renewal about an hour after the month's end. Who
    cancels in that hour has no new month."""
    lena.buy()
    inv = month_over(lena, draft=True)
    effect = lena.say("cancel")
    assert effect["code"] == "ends"
    assert sub_of(lena)["status"] == "canceled"
    lena.clock.forward(3600)
    assert not lena.stripe.collect(inv["id"])
    lena.events()
    assert lena.money() == (2999, 0) and lena.plan() is None
    text = lena.mail.last().text
    assert "Dein bezahlter Monat war gerade vorbei" in text
    assert CHARGED_NO_MORE in text and "nicht geklappt" not in text
    lena.settled()


def test_the_new_month_was_paid_in_that_moment(lena):
    """The payment was on its way when the subscription ended, and is
    reported afterwards."""
    lena.buy()
    inv = month_over(lena, draft=True)
    lena.stripe.before("DELETE", lambda: lena.stripe.collect(inv["id"]))
    lena.say("cancel")
    lena.loops()
    assert lena.money() == (5998, 2999) and lena.plan() is None
    # And only after everything here was done:
    lena.stripe._bill(sub_of(lena), "subscription_cycle")
    lena.events()
    lena.loops()
    assert lena.money() == (8997, 5998)


def test_the_new_month_is_paid_and_we_have_not_heard(lena):
    lena.buy()
    month_over(lena, 7200)
    lena.stripe.events.clear()
    contracts.contract_note(sub_of(lena)["id"], period_start=at(15),
                            period_end=JAN_15)
    assert lena.say("cancel")["ends_at"] == "2027-02-15T09:12:00Z"
    assert lena.money() == (5998, 0) and lena.plan() == "pro"


def test_stripe_is_silent_in_that_hour(lena):
    lena.buy()
    inv = month_over(lena, draft=True)
    lena.stripe.down = True
    lena.say("cancel")
    lena.stripe.down = False
    assert lena.stripe.collect(inv["id"])           # Stripe knew of nothing
    lena.events()
    lena.loops()
    assert lena.money() == (5998, 2999) and lena.plan() is None


# ── a stranger with a customer's address ─────────────────────────────


@pytest.mark.parametrize("kind", ["cancel", "withdraw"])
@pytest.mark.parametrize("how", [{"paid": False}, {"draft": True}])
def test_a_stranger_ends_nothing_for_good(lena, kind, how):
    """The renewal isn't paid. Signed out it only stops renewing, which can
    be taken back, and the customer is told what is still charged."""
    lena.buy()
    month_over(lena, **how)
    lena.mail.sent.clear()
    stranger(lena, kind)
    sub = sub_of(lena)
    assert sub["status"] != "canceled" and sub["cancel_at_period_end"]
    assert contracts.contract_of("user_a")["ended_at"] is None
    [row] = lena.cases()
    assert (row["needs"], row["kind"]) == ("signed_out", kind)
    text = lena.mail.last().text
    assert CHARGED_NO_MORE not in text
    assert "spätestens am 15. Februar 2027" in text
    assert "deshalb prüfen wir erst" in text


@pytest.mark.parametrize("kind", ["cancel", "withdraw"])
@pytest.mark.parametrize("paid_meanwhile", [False, True])
def test_it_was_the_customer_after_all(lena, kind, paid_meanwhile):
    lena.buy()
    inv = month_over(lena, draft=True)
    stranger(lena, kind)
    if paid_meanwhile:
        lena.clock.forward(3600)
        assert lena.stripe.collect(inv["id"])
        lena.events()
        assert lena.plan() == "pro"
    [row] = lena.cases()
    assert row["proposal"]["back"] == (2999 if paid_meanwhile else 0)
    lena.act("signed_out", "end_now", amount=row["proposal"]["back"])
    assert sub_of(lena)["status"] == "canceled" and lena.plan() is None
    assert not lena.stripe.collect(inv["id"])
    text = lena.mail.last().text
    assert "Was du für den neuen Monat schon bezahlt hast" in text
    lena.loops()
    assert lena.money() == ((5998, 2999) if paid_meanwhile else (2999, 0))
    lena.settled()


def test_signed_out_while_the_month_is_paid_stays_as_it_was(lena):
    lena.buy()
    stranger(lena, "cancel")
    assert lena.cases() == []
    assert CHARGED_NO_MORE in lena.mail.last().text


# ── the public forms, filled in all day ──────────────────────────────


def test_a_flood_of_forms(lena, owner_email):
    """From one network's many addresses, to as many strangers."""
    for n in range(40):
        stranger(lena, "withdraw", sender=f"2001:db8::{n:x}",
                 status=200 if n < 10 else 429, email=f"p{n}@example.org")
    for n in range(60):                 # many networks
        stranger(lena, "withdraw", sender=f"2001:db8:{n + 1:x}::1",
                 email=f"q{n}@example.org")
    assert len(lena.mail.sent) == 10
    assert contracts.cases_count()["strangers"] == 70       # none is lost
    contracts.case_add("refund_failed", key="x")
    contract_loop.run_once()
    [notice] = lena.mail.to("owner@example.com")
    assert "Erstattung hat nicht geklappt" in notice.text
    assert set(needs(lena)[:2]) == {"mail_held", "refund_failed"}
    # What a customer declares gets its mail all the same.
    lena.buy()
    lena.say("cancel")
    assert lena.mail.last().subject == "Deine Kündigung ist eingegangen"


def test_who_counts_as_one_sender():
    net = limits.network
    assert net("2001:db8:1:2:3::4") == net("2001:db8:1:2::9")
    assert net("2001:db8:1:3::1") != net("2001:db8:1:2::1")
    assert net("::ffff:203.0.113.9") == net("203.0.113.9") == "203.0.113.9"
    assert net("fe80::1%eth0") == net("fe80::2") and net("-") == "-"


@pytest.mark.parametrize("lang", ["de", "en"])
def test_a_strangers_words_go_to_nobody(lena, lang):
    """The mail to an address we don't know holds nothing anybody wrote; the
    receipt to download does."""
    got = stranger(lena, "cancel", type="extraordinary", lang=lang,
                   email="victim@example.org", name="SPARKASSE Service",
                   reason="Rufen Sie sofort 0900 an").json()
    [mail] = lena.mail.to("victim@example.org")
    for part in (mail.text, mail.html, mail.subject):
        assert "SPARKASSE" not in part and "0900" not in part
    assert ("herunterladen kannst" if lang == "de" else "download"
            ) in mail.text
    pdf = pdf_text(lena.client.get(
        f"/contract/receipt?t={got['receipt']}").content)
    assert "SPARKASSE Service" in pdf and "0900" in pdf
    assert got["declared"]["name"] == "SPARKASSE Service"


def test_a_customer_types_somebody_elses_address(lena):
    lena.buy()
    lena.mail.sent.clear()
    lena.say("cancel", email="victim@example.org", name="SPARKASSE")
    assert "SPARKASSE" not in lena.mail.to("victim@example.org")[0].text
    assert "SPARKASSE" in lena.mail.to(MAIL)[0].text


# ── an address as people have it and as they paste it ─────────────────

LRE, PDF = "\u202a", "\u202c"        # around an address in Windows contacts


@pytest.mark.parametrize("bought, typed", [
    (MAIL, f"{LRE}{MAIL}{PDF}"), (MAIL, f"{MAIL}\u200b"),
    (MAIL, f"\ufeff{MAIL} "), ("sean.o'brien@example.com",) * 2,
    ("sean.o'brien@example.com", "Sean.O\u2019Brien@example.com"),
], ids=["direction marks", "zero-width space", "byte order mark",
        "apostrophe", "curly apostrophe"])
@pytest.mark.parametrize("kind", ["cancel", "withdraw"])
def test_a_valid_address_is_never_refused(lena, fake_clerk, bought, typed,
                                          kind):
    """The law wants both buttons to work for everybody (§ 312k, § 356a
    BGB), and "enter a valid address" about one that is right helps
    nobody: ordered with it, then ended without signing in."""
    fake_clerk.set("user_a", bought)
    lena.order()
    lena.stripe.pay(email=bought)
    lena.events()
    assert lena.plan() == "pro"
    assert [m.to for m in lena.mail.sent] == [bought] * 2
    stranger(lena, kind, email=typed)
    assert contracts.contract_of("user_a")["ends_at"]
    [mail] = lena.mail.sent[2:]
    assert identity.normalize_email(mail.to) == bought


def test_the_contract_goes_to_the_address_she_has_now(lena, fake_clerk, gate,
                                                      beta_add):
    """Forwarding is off, so another address was made the main one in the
    profile: minutes later the order's mails must not go to the dead one."""
    gate("on")
    beta_add(MAIL)
    assert lena.me()["access"]["can_process"]   # known for six hours
    fake_clerk.set("user_a", "lena.new@example.com")
    lena.clock.forward(90)
    lena.buy()
    assert {m.to for m in lena.mail.sent} == {"lena.new@example.com"}


def test_a_contract_nobody_got(lena, fake_clerk):
    """Bought with a hidden address whose forwarding is off: the service
    takes the contract, the mailbox sends it back. The plan runs on, the
    owner sees it the same hour, and once there is an address that works
    the contract goes there."""
    lena.buy()
    lena.mail.became("bounced")
    lena.clock.forward(660)
    contract_loop.run_once()
    assert lena.plan() == "pro" and sub_of(lena)["status"] == "active"
    [row] = lena.cases()
    assert (row["needs"], row["why"], row["email"]) == ("mail_failed",
                                                        "bounced", MAIL)
    assert row["actions"] == ["retry", "dismiss"]
    lena.mail.sent.clear()
    contract_loop.run_once()        # tells the owner, and nobody else
    fake_clerk.set("user_a", "lena.new@example.com")
    lena.act("mail_failed", "retry")
    [contract] = lena.mail.to("lena.new@example.com")
    assert set(contract.attachments) == {"AGB.pdf",
                                         "Widerrufsbelehrung.pdf"}
    assert lena.mail.to(MAIL) == [] and needs(lena) == []


def test_no_contract_asks_for_the_invoice(lena):
    for lang, words in (("de", "oder mit der Rechnung von Link"),
                        ("en", "or with the invoice from Link")):
        stranger(lena, "cancel", email=f"{lang}@example.org", lang=lang)
        assert words in lena.mail.last().text


def test_contract_mails_go_before_receipts(lena, clock):
    """When mails were held up, the one somebody paid for goes first."""
    lena.order()
    lena.mail.down = True
    for n in range(25):
        accounts._tx(lambda conn: contracts.mail_add_tx(conn, {
            "kind": "cancellation", "dedupe_key": f"c{n}", "subject": "x",
            "to_addr": f"p{n}@example.org", "body_text": "x",
            "body_html": ""}))
    lena.stripe.pay(email=MAIL)
    lena.events()
    lena.mail.down = False
    clock.forward(7200)
    contract_loop.run_once()
    assert lena.plan() == "pro"


# ── the owner and the loop at the same moment ────────────────────────


def test_the_owner_decides_while_stripe_is_asked(lena):
    """Nothing the button adds may be lost to what the loop still held."""
    lena.buy()
    lena.clock.set(at(22))
    lena.stripe.down = True
    stranger(lena, "withdraw")
    lena.stripe.down = False
    [row] = lena.cases()

    def decide():                   # but Stripe doesn't take it at once
        lena.stripe.down = True
        declarations.act(row["id"], "withdraw_now", {}, "owner")
        lena.stripe.down = False
    lena.stripe.before("POST /v1/subscriptions/", decide)
    for _ in range(3):
        lena.clock.forward(3700)
        contract_loop.run_once()
    assert sub_of(lena)["status"] == "canceled"
    assert lena.money() == (2999, 2322) and lena.plan() is None
    decl = contracts.declaration_get(row["id"])
    assert (decl["state"], decl["numbers"]["todo"]) == ("applied", [])


# ── a change that is withdrawn ───────────────────────────────────────


def withdrawn_change(lena):
    lena.buy()
    lena.clock.set(at(22))
    lena.change("studio")
    lena.clock.set(at(29))
    lena.say("withdraw")


@pytest.mark.parametrize("status", [400, 500])
def test_the_money_does_not_wait_for_the_old_plan(lena, status):
    """Stripe won't take the old plan back: the refund goes all the same,
    and the owner hears of the rest."""
    withdrawn_change(lena)
    lena.stripe.refuse("POST /v1/subscriptions/", status)
    lena.act("change_withdrawn", "undo_change")
    if status == 400:
        assert lena.money() == (7676, 3097)
    assert needs(lena) == []
    for _ in range(4):
        lena.clock.forward(1800)
        contract_loop.run_once()
    assert "stripe_failed" in needs(lena)
    lena.stripe.refuse("POST /v1/subscriptions/", 0)
    lena.act("stripe_failed", "retry")
    assert lena.money() == (7676, 3097) and lena.plan() == "pro"
    assert lena.price() == "price_pro_1"
    lena.settled()


@pytest.mark.parametrize("cancelled", [False, True])
def test_a_smaller_plan_that_has_started_is_withdrawn(lena, cancelled):
    """The mail promised: "Widerrufst du ihn, bleibt dein Tarif Pro"."""
    lena.buy()
    lena.clock.set(at(10, month=1, year=2027))
    lena.change("starter")
    month_over(lena)
    assert lena.plan() == "starter"
    lena.clock.set(at(18, month=1, year=2027))
    assert lena.say("withdraw")["code"] == "check"
    if cancelled:
        lena.say("cancel")
    [row] = lena.cases()
    assert row["proposal"]["back"] == 0 and row["proposal"]["plan"] == "pro"
    lena.act("change_withdrawn", "undo_change")
    assert lena.plan() == "pro" and lena.price() == "price_pro_1"
    assert lena.me()["minutes"]["remaining"] == 240
    text = lena.mail.last().text
    pro = ("endet am 15. Februar 2027, 10:12 Uhr (deutsche Zeit)"
           if cancelled else "läuft weiter")
    assert (f"Dein Wechsel zu Starter ist widerrufen. Dein Tarif Pro {pro}."
            ) in text
    assert "ohne dass du etwas nachzahlst" in text
    assert ("Ab dem 15. Februar 2027 zahlst du wieder 29,99 € im Monat."
            in text) is not cancelled
    assert lena.money() == (2999 + 1199, 0)
    if not cancelled:
        lena.renew()
        assert lena.money() == (2999 + 1199 + 2999, 0)
        assert lena.plan() == "pro"
    lena.settled()


# ── money Link or a bank takes back ──────────────────────────────────


def test_the_bank_takes_a_changes_payment_back(lena):
    lena.buy()
    lena.clock.set(at(22))
    lena.change("studio")
    [order] = [o for o in contracts.orders_of("user_a")
               if o["kind"] == "upgrade"]
    lena.stripe.dispute_lost(order["invoice_id"])
    lena.events()
    assert sub_of(lena)["status"] == "canceled" and lena.plan() is None
    [contract] = contracts.contracts_of("user_a")
    assert contract["end_reason"] == "dispute_lost"


@pytest.mark.parametrize("what", ["refunded", "dispute_lost"])
@pytest.mark.parametrize("heard", [True, False])
def test_an_older_months_money(lena, what, heard):
    """The month that runs is paid: the contract goes on, the owner decides."""
    lena.buy()
    first = contracts.orders_of("user_a")[0]["invoice_id"]
    month_over(lena)
    if not heard:                   # of the renewal
        contracts.contract_note(sub_of(lena)["id"], period_start=at(15),
                                period_end=JAN_15)
    lena.clock.forward(days=5)
    (lena.stripe.link_refunds if what == "refunded"
     else lena.stripe.dispute_lost)(first)
    lena.events()
    assert sub_of(lena)["status"] == "active" and lena.plan() == "pro"
    [row] = lena.cases()
    assert row["needs"] == ("foreign_refund" if what == "refunded"
                            else "dispute_lost")
    assert (row["amount"], row["actions"]) == (2999, ["end_now", "dismiss"])
    # The owner ends it: the days that are left go back.
    assert row["proposal"]["back"] == 2999 - 484
    lena.act(row["needs"], "end_now", amount=row["proposal"]["back"])
    assert lena.plan() is None and sub_of(lena)["status"] == "canceled"
    assert lena.money()[1] == 2999 - 484 + (2999 if what == "refunded" else 0)


def test_the_running_months_money_ends_it_as_before(lena):
    lena.buy()
    inv = month_over(lena)
    lena.stripe.link_refunds(inv["id"])
    lena.events()
    assert sub_of(lena)["status"] == "canceled" and lena.plan() is None
    assert lena.cases() == []


# ── deleting an account in the moment of the payment ─────────────────


def delete(lena):
    r = lena.client.post("/admin/accounts/delete", headers=ADMIN,
                         json={"user_id": "user_a", "confirm": True})
    assert r.status_code == 200, r.text
    return r.json()


def test_no_subscription_runs_on_for_a_deleted_account(lena):
    """Paid in the second in which it goes; which subscription that made,
    we can't read for a while."""
    lena.order()

    def pays():
        lena.stripe.pay(email=MAIL)
        lena.stripe.events.clear()
        lena.stripe.refuse("GET /v1/checkout/sessions", 503)
    lena.stripe.before("/expire", pays)
    assert delete(lena)["done"] is False
    lena.loops()
    assert accounts.get_user("user_a")      # not done without it
    lena.stripe.refuse("GET /v1/checkout/sessions", 0)
    lena.loops()
    assert sub_of(lena)["status"] == "canceled"
    assert lena.money() == (2999, 2999)     # nobody could use the plan
    assert accounts.get_user("user_a") is None


def test_paid_after_the_account_was_deleted(lena):
    """The second net: whatever way it came to that."""
    lena.order()
    lena.stripe.pay(email=MAIL)
    accounts.delete_user("user_a")
    lena.events()
    lena.loops()
    assert sub_of(lena)["status"] == "canceled"
    assert lena.money() == (2999, 2999)
    assert accounts.get_user("user_a") is None
    assert "Dein CleoCuts-Vertrag" not in lena.mails()


# ── orders by the dozen ──────────────────────────────────────────────


def test_an_order_button_pressed_all_day(lena):
    for n in range(12):
        lena.order(status=200 if n < 10 else 429)
    assert len(lena.mail.sent) == 10
    assert len(lena.stripe.posts("/v1/checkout/sessions")) == 10
    token = contracts.new_id("tab")
    contract_deps._reset_for_tests()
    first = lena.order(token=token)
    for _ in range(12):             # one tap, sent again and again
        assert lena.order(token=token) == first


@pytest.mark.parametrize("known", ["never_looked_up", "stored"])
def test_no_mail_to_an_address_nobody_verified(lena, fake_clerk, known):
    fake_clerk.set("user_a", "stranger@example.com", verified=False)
    if known == "stored":
        accounts.ensure_user("user_a", "stranger@example.com")
    assert lena.order(status=409)["code"] == "email_missing"
    assert lena.mail.sent == [] and lena.stripe.sessions == {}


# ── texts that change ────────────────────────────────────────────────


def test_the_mail_carries_the_terms_that_were_agreed(lena, monkeypatch):
    """Ordered under one version, paid under the next."""
    lena.order()
    real = terms_text.blocks()
    monkeypatch.setattr(terms_text, "VERSION", "2026-12-24")
    monkeypatch.setattr(terms_text, "blocks", lambda: [
        *real, ("p", "Ein neuer Absatz.")])
    contract_pdf._same_for_all.cache_clear()
    lena.stripe.pay(email=MAIL)
    lena.events()
    mail = lena.mail.last()
    assert "Unsere AGB, Stand 23. Dezember 2026 (PDF)" in mail.text
    terms = pdf_text(mail.attachments["AGB.pdf"])
    assert "Stand: 23. Dezember 2026" in terms
    assert "Ein neuer Absatz." not in terms
    order = contracts.orders_of("user_a")[0]
    file = pdf_text(lena.get(
        f"/billing/orders/{order['id']}/contract.pdf").content)
    assert "Stand: 23. Dezember 2026" in file


@pytest.mark.parametrize("lang,words", [
    ("de", "Abgegeben über Brief, E-Mail oder Link"),
    ("en", "Sent with Letter, email or Link")])
def test_the_receipt_of_a_letter_says_so(lena, lang, words):
    lena.buy()
    lena.clock.set(at(22))
    r = lena.client.post("/admin/contracts/enter", headers=ADMIN, json={
        "kind": "withdraw", "received_on": "2026-12-19", "name": "Lena",
        "email": MAIL, "lang": lang})
    text = pdf_text(lena.client.get(
        f"/contract/receipt?t={r.json()['receipt']}").content)
    assert words in re.sub(r"\s+", " ", text)
    assert "Website" not in text and "website" not in text


# ── who may read the terms ───────────────────────────────────────────


PUBLIC = ("/billing/terms", "/billing/documents/terms.pdf",
          "/billing/documents/withdrawal.pdf")


def test_terms_are_public_with_the_sale(lena, monkeypatch):
    def seen():
        got = {lena.client.get(p).status_code for p in PUBLIC}
        assert len(got) == 1
        return got.pop()
    assert seen() == 200
    monkeypatch.setenv("CLEO_SALE_PAUSED", "1")
    assert seen() == 404                    # nobody has bought anything yet
    monkeypatch.delenv("CLEO_SALE_PAUSED")
    lena.buy()
    monkeypatch.setenv("CLEO_SALE_PAUSED", "1")
    assert seen() == 200                    # part of a contract now
    with monkeypatch.context() as m:
        m.setattr(terms_text, "DATA_FORMAT", "[Format]")
        assert seen() == 404                # a [placeholder]
    monkeypatch.delenv("CLEO_OPERATOR_PHONE")
    assert seen() == 404


def test_a_sandbox_shows_them_to_testers_only(lena, monkeypatch, bearer):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_1")
    monkeypatch.setenv("CLEO_BILLING_TESTERS", "user_a")
    for path in PUBLIC:
        assert lena.client.get(path).status_code == 404
        assert lena.client.get(path, headers=bearer("user_b")
                               ).status_code == 404
        assert lena.client.get(path, headers=bearer("user_a")
                               ).status_code == 200


# ── the cost guard and a customer who paid ───────────────────────────


def test_two_paid_months_one_after_the_other(lena, spent):
    """All of a month's minutes on its last day, and the next month's on its
    first, at the dearest honest footage."""
    lena.buy()
    month_over(lena, 1800)
    spent("user_a", 26.40, ago=3600)            # the old month's last hour
    guard.check(User("user_a"), action="upload", export=False)
    spent("user_a", 26.39, ago=60)
    guard.check(User("user_a"), action="upload", export=False)
    spent("user_a", 5.0, ago=30)
    with pytest.raises(guard.UsageLimit):
        guard.check(User("user_a"), action="upload", export=False)


def test_three_paid_months_around_a_february(lena, spent, clock):
    clock.set(at(31))
    lena.buy()
    month_over(lena)                            # 31 January
    month_over(lena, 3600)                      # 28 February
    assert contracts.contract_of("user_a")["period_start"] == at(
        28, month=2, year=2027)
    for used in (at(31, 7, 1, 2027), at(15, 7, 2, 2027), clock.now - 60):
        spent("user_a", 26.39, ago=clock.now - used)
    guard.check(User("user_a"), action="upload", export=False)


def test_bought_again_is_no_new_budget(lena, spent):
    """Withdrawn on the day it was bought, everything back: the next
    contract doesn't begin at 0 USD."""
    lena.buy()
    spent("user_a", 26.40, ago=60)
    lena.say("withdraw")
    assert lena.money() == (2999, 2999)
    lena.clock.forward(3600)
    lena.buy()
    with pytest.raises(guard.UsageLimit):
        guard.check(User("user_a"), action="upload", export=False)


@pytest.mark.parametrize("breaker", [False, True])
def test_a_stopped_customer_is_on_the_list(lena, spent, monkeypatch,
                                           breaker):
    lena.buy()
    spent("user_b" if breaker else "user_a", 150.0 if breaker else 40.0,
          ago=60)
    refused = guard.BreakerOpen if breaker else guard.UsageLimit

    def ask(user):
        with pytest.raises(refused):
            guard.check(User(user), action="upload", export=False)
    for _ in range(3):
        ask("user_a")
    [row] = lena.cases()
    assert (row["needs"], row["why"], row["user_id"]) == (
        "guard_stopped", "breaker" if breaker else "day", "user_a")
    assert row["contract"] and row["actions"] == ["dismiss"]
    # The owner hears of it, so that the customer can.
    monkeypatch.setenv("CLEO_CONTRACT_NOTICE_TO", "owner@example.com")
    contract_loop.run_once()
    assert "Kostenbremse" in lena.mail.last().text
    # Somebody without a plan is no case.
    spent("user_c", 100.0, ago=60)
    with pytest.raises((guard.UsageLimit, guard.BreakerOpen)):
        guard.check(User("user_c"), action="upload", export=False)
    assert len(lena.cases()) == 1
