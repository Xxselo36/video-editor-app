"""The outbox and the way to the mail service (backend/mailer.py): no mail
is lost, none goes twice, and a plan starts only after its contract mail
was taken."""
from __future__ import annotations

import threading
import time

import pytest

from backend import accounts, contracts, mailer, orders
from backend.mailer import Mail
from fakes import open_order

TEXT = Mail("Bestellt: CleoCuts Pro", "Hallo,\n\nda ist sie.\n",
            "<p>Hallo</p>")


def queue(kind="cancellation", to="lena@example.com", mail=TEXT, *, key="k",
          **of):
    return accounts._tx(lambda conn: mailer.enqueue_tx(
        conn, kind, to, mail, key=key, **of))


@pytest.fixture
def unlocked(monkeypatch):
    """Which orders were unlocked, and whether the notice was stored by
    then."""
    seen: list = []

    def unlock(order_id):
        seen.append((order_id, contracts.order_get(order_id)["notice_at"]))
        return True
    monkeypatch.setattr(orders, "unlock", unlock)
    return seen


# ── one event, one mail ──────────────────────────────────────────────


def test_a_mail_goes_out_as_it_was_written(shop):
    mail = Mail("Zwei\nZeilen", "Text ü", "<p>ü</p>",
                (("AGB.pdf", b"%PDF 1"), ("Widerruf.pdf", b"%PDF 2")))
    row = queue(mail=mail)
    assert mailer.deliver(row["id"]) == "accepted"
    [sent] = shop.mail.sent
    assert (sent.to, sent.subject, sent.text, sent.html) == (
        "lena@example.com", "Zwei Zeilen", "Text ü", "<p>ü</p>")
    assert sent.attachments == {"AGB.pdf": b"%PDF 1", "Widerruf.pdf":
                                b"%PDF 2"}
    assert sent.sender == "CleoCuts <hallo@example.com>"
    assert sent.reply_to == "hallo@example.com"
    kept = contracts.mail_get(row["id"])
    assert kept["state"] == "accepted" and kept["provider_id"] == "mail-1"
    assert kept["accepted_at"] and kept["body_text"] == "Text ü"


def test_an_event_has_one_mail(shop):
    first = queue()
    assert queue(mail=Mail("Anders", "anders"))["id"] == first["id"]
    mailer.deliver(first["id"])
    assert mailer.deliver(first["id"]) == "accepted"
    assert len(shop.mail.sent) == len(shop.mail.calls) == 1


def test_eight_workers_send_it_once(shop):
    row = queue()
    gate = threading.Barrier(8)

    def run():
        gate.wait()
        mailer.deliver(row["id"])
    threads = [threading.Thread(target=run) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(shop.mail.calls) == 1


def test_an_answer_that_got_lost_is_no_second_mail(shop, clock):
    """The service took it, we never heard: the repeat carries the same key
    and the same body, and the service recognizes it."""
    row = queue()
    shop.mail.lose_next = True
    assert mailer.deliver(row["id"]) == "queued"
    clock.forward(21)
    assert mailer.deliver(row["id"]) == "accepted"
    assert len(shop.mail.calls) == 2 and len(shop.mail.sent) == 1
    assert contracts.mail_get(row["id"])["provider_id"] == "mail-1"


def test_a_worker_that_died_leaves_no_mail_behind(shop, clock):
    row = queue()
    assert contracts.mail_claim(row["id"], clock.now, mailer.LOCK_S)
    assert mailer.deliver(row["id"]) == "sending"      # somebody is at it
    clock.forward(mailer.LOCK_S + 1)
    assert [m["id"] for m in contracts.mails_due(clock.now)] == [row["id"]]
    assert mailer.deliver(row["id"]) == "accepted"


# ── the contract mail and the plan ───────────────────────────────────


def test_the_notice_is_stored_before_the_plan_starts(shop, unlocked):
    order = open_order()
    row = queue("contract", key=f"contract:{order['id']}",
                order_id=order["id"])
    assert contracts.order_get(order["id"])["notice_at"] is None
    assert mailer.deliver(row["id"]) == "accepted"
    got = contracts.order_get(order["id"])
    assert got["notice_how"] == "mail"
    assert unlocked == [(order["id"], got["notice_at"])]


@pytest.mark.parametrize("trouble", [
    {"down": True}, {"offline": True},
    {"refuse": (422, "invalid_attachment")},
    {"refuse": (403, "validation_error")},
    {"refuse": (429, "daily_quota_exceeded")}])
def test_no_plan_without_an_accepted_mail(shop, unlocked, trouble):
    order = open_order()
    row = queue("contract", key="c", order_id=order["id"])
    for name, value in trouble.items():
        setattr(shop.mail, name, value)
    assert mailer.deliver(row["id"]) in ("queued", "failed")
    assert contracts.order_get(order["id"])["notice_at"] is None
    assert unlocked == [] and shop.mail.sent == []


def test_other_mails_unlock_nothing(shop, unlocked):
    order = open_order()
    row = queue("order_received", key="r", order_id=order["id"])
    assert mailer.deliver(row["id"]) == "accepted"
    assert contracts.order_get(order["id"])["notice_at"] is None
    assert unlocked == []


def test_a_change_of_plan_is_unlocked_by_its_own_part(shop, monkeypatch):
    from backend import plan_change
    seen = []
    monkeypatch.setattr(plan_change, "unlock", seen.append)
    order = open_order(kind="upgrade", plan="studio")
    mailer.deliver(queue("plan_change", key="p",
                         order_id=order["id"])["id"])
    assert seen == [order["id"]]


def test_a_failing_unlock_does_not_undo_the_notice(shop, monkeypatch, capsys):
    def broken(order_id):
        raise RuntimeError("lena@example.com")
    monkeypatch.setattr(orders, "unlock", broken)
    order = open_order()
    row = queue("contract", key="c", order_id=order["id"])
    assert mailer.deliver(row["id"]) == "accepted"
    assert contracts.order_get(order["id"])["notice_at"]
    out = capsys.readouterr().out
    assert "unlock failed: RuntimeError" in out and "lena" not in out


# ── repeats ──────────────────────────────────────────────────────────


def test_it_is_tried_again_ever_more_slowly(shop, clock):
    row = queue()
    shop.mail.down = True
    waits = []
    for _ in range(8):
        assert mailer.deliver(row["id"]) == "queued"
        due = contracts.mail_get(row["id"])["next_at"]
        waits.append(round(due - clock.now))
        clock.set(due)
    assert waits == [20, 60, 300, 900, 1800, 3600, 3600, 3600]
    shop.mail.down = False
    assert mailer.run_due(clock.now, time.monotonic() + 5) == 1
    assert contracts.mail_get(row["id"])["state"] == "accepted"


def test_retry_after_is_kept(shop, clock):
    row = queue()
    shop.mail.refuse = (429, "rate_limit_exceeded", {"retry-after": "90"})
    mailer.deliver(row["id"])
    assert contracts.mail_get(row["id"])["next_at"] == clock.now + 90


def test_given_up_after_two_days(shop, clock, capsys):
    order = open_order(at=clock.now)
    row = queue("withdrawal", key="c", order_id=order["id"])
    shop.mail.down = True
    clock.forward(mailer.GIVE_UP_S - 60)
    assert mailer.deliver(row["id"]) == "queued"
    clock.forward(61)
    assert mailer.deliver(row["id"]) == "failed"
    [case] = contracts.cases()
    assert case["needs"] == "mail_failed"
    assert case["order_id"] == order["id"]
    assert contracts.mails_due(clock.now + 1e6) == []
    assert "lena" not in capsys.readouterr().out


@pytest.mark.parametrize("kind", ["contract", "plan_change"])
@pytest.mark.parametrize("trouble", [
    {"down": True}, {"refuse": (422, "invalid_attachment")},
    {"refuse": (429, "daily_quota_exceeded")}])
def test_what_an_order_waits_for_is_never_given_up(shop, clock, unlocked,
                                                   monkeypatch, kind,
                                                   trouble):
    """Somebody has paid, and nothing starts without this mail. It is tried
    every hour for as long as it takes, and the owner has one row about it,
    which goes when the mail does."""
    from backend import plan_change
    monkeypatch.setattr(plan_change, "unlock", orders.unlock)
    order = open_order(at=clock.now, kind="new" if kind == "contract"
                       else "downgrade")
    row = queue(kind, key="c", order_id=order["id"])
    for name, value in trouble.items():
        setattr(shop.mail, name, value)
    assert mailer.deliver(row["id"]) == "queued"
    for _ in range(6 * 24):
        clock.forward(3600)
        mailer.run_due(clock.now, time.monotonic() + 5)
        kept = contracts.mail_get(row["id"])
        assert kept["state"] == "queued"
        assert kept["next_at"] <= clock.now + 3600
    assert kept["tries"] > 6 * 20
    [case] = contracts.cases()
    assert (case["needs"], case["order_id"]) == ("mail_failed", order["id"])
    shop.mail.refuse, shop.mail.down = None, False
    clock.forward(3600)
    assert mailer.run_due(clock.now, time.monotonic() + 5) == 1
    assert [o for o, _ in unlocked] == [order["id"]]
    assert contracts.cases() == [] and len(shop.mail.sent) == 1


def test_one_row_for_a_contract_that_does_not_get_out(shop, clock):
    """The order that doesn't start is on the list already: its row says the
    same and can do more."""
    order = open_order(at=clock.now)
    contracts.case_add("not_unlocked", key=order["id"], order_id=order["id"])
    row = queue("contract", key="c", order_id=order["id"])
    shop.mail.refuse = (422, "invalid_attachment")
    assert mailer.deliver(row["id"]) == "queued"
    assert [c["needs"] for c in contracts.cases()] == ["not_unlocked"]
    # Also after the owner has dealt with it.
    contracts.case_settled("not_unlocked", order["id"])
    clock.forward(3600)
    assert mailer.deliver(row["id"]) == "queued"
    assert contracts.cases() == []


def test_a_contract_that_was_saved_as_a_file(shop, clock):
    """Its customer has it. The mail may still get out; if it doesn't,
    nobody misses it."""
    order = open_order(at=clock.now)
    row = queue("contract", key="c", order_id=order["id"])
    shop.mail.refuse = (422, "validation_error")
    accounts._tx(lambda conn: contracts.notice_tx(
        conn, order["id"], clock.now, "pdf"))
    assert mailer.deliver(row["id"]) == "failed"
    assert contracts.cases() == []
    assert contracts.mails_due(clock.now + 1e6) == []


def test_in_a_moment_or_not(shop, clock):
    """What the account says of a contract on its way: "in a moment" is true
    for some minutes, and not at all when the next try is an hour away."""
    order = open_order(at=clock.now)
    row = queue("contract", key="c", order_id=order["id"])

    def coming():
        return mailer.coming(contracts.mail_get(row["id"]), clock.now)
    assert coming()
    shop.mail.down = True
    seen = []
    for _ in range(40):
        mailer.run_due(clock.now, time.monotonic() + 5)
        seen.append(coming())
        clock.forward(60)
    # First yes, then no, and never yes again.
    assert seen[:5] == [True] * 5 and seen[10:] == [False] * 30
    assert sorted(seen, reverse=True) == seen
    other = open_order("user_b", at=clock.now)
    row = queue("contract", key="d", order_id=other["id"])
    shop.mail.down, shop.mail.refuse = False, (422, "validation_error")
    mailer.deliver(row["id"])
    for _ in range(70):
        assert not coming()
        clock.forward(60)


def test_a_refused_mail_is_not_repeated(shop):
    row = queue()
    shop.mail.refuse = (422, "invalid_attachment")
    assert mailer.deliver(row["id"]) == "failed"
    kept = contracts.mail_get(row["id"])
    assert kept["last_error"] == "422:invalid_attachment; refused at try 1"
    assert [c["needs"] for c in contracts.cases()] == ["mail_failed"]


@pytest.mark.parametrize("refusal", [
    (422, "validation_error"), (403, "validation_error"),
    (429, "monthly_quota_exceeded")], ids=str)
def test_a_refusal_does_not_last_for_a_day(shop, clock, unlocked, refusal):
    """The service keeps a key for 24 hours with what it answered, perhaps a
    refusal too. Somebody has paid and the cause is mended: the next try, an
    hour later, must be a request of its own."""
    order = open_order(at=clock.now)
    row = queue("contract", key="c", order_id=order["id"])
    shop.mail.refuse = refusal
    for _ in range(3):
        mailer.run_due(clock.now, time.monotonic() + 5)
        clock.forward(3600)
    assert contracts.mail_get(row["id"])["state"] == "queued"
    shop.mail.refuse = None
    assert mailer.run_due(clock.now, time.monotonic() + 5) == 1
    assert [o for o, _ in unlocked] == [order["id"]]
    assert len(set(shop.mail.keys)) == 4 and len(shop.mail.sent) == 1


def test_only_a_clear_no_makes_it_another_request(shop, clock):
    """Refused, then tries whose answers get lost, whatever they were: the
    service has the mail, so what follows carries the key it has it under,
    also when the owner presses "send again"."""
    order = open_order(at=clock.now)
    row = queue("contract", key="c", order_id=order["id"])
    shop.mail.refuse = (422, "validation_error")
    assert mailer.deliver(row["id"]) == "queued"
    shop.mail.refuse, shop.mail.lose_next = None, True
    clock.forward(3600)
    assert mailer.deliver(row["id"]) == "queued"
    for silence in ("down", "offline"):
        setattr(shop.mail, silence, True)
        clock.forward(3600)
        assert mailer.deliver(row["id"]) == "queued"
        setattr(shop.mail, silence, False)
    assert mailer.retry(row["id"]) == "accepted"
    first, *others = shop.mail.keys
    assert len(shop.mail.sent) == 1
    assert len(others) == 4 and set(others) == {others[0]} != {first}


def test_send_again_after_a_refusal(shop, clock):
    """The owner's button, for a mail that was given up: once the cause is
    mended it goes out."""
    row = queue()
    shop.mail.refuse = (422, "validation_error")
    assert mailer.deliver(row["id"]) == "failed"
    assert mailer.retry(row["id"]) == "failed"
    shop.mail.refuse = None
    assert mailer.retry(row["id"]) == "accepted"
    assert len(set(shop.mail.keys)) == 3 and contracts.cases() == []


def test_a_wrong_key_is_our_fault_not_the_mails(shop, clock, caplog):
    """Refused for the key, the domain or the plan: nothing is given up,
    one line says so, not one per mail."""
    rows = [queue(key=f"k{i}") for i in range(3)]
    shop.mail.refuse = (403, "validation_error")
    mailer.run_due(clock.now, time.monotonic() + 5)
    assert {contracts.mail_get(r["id"])["state"] for r in rows} == {"queued"}
    assert contracts.cases() == []
    lines = [r.message for r in caplog.records if "refuses our key" in
             r.message]
    assert len(lines) == 1
    shop.mail.refuse = None
    clock.forward(3601)
    assert mailer.run_due(clock.now, time.monotonic() + 5) == 3


def test_the_loop_stops_at_a_dead_service(shop, clock):
    for i in range(10):
        queue(key=f"k{i}")
    shop.mail.offline = True
    assert mailer.run_due(clock.now, time.monotonic() + 5) == 0
    assert len(shop.mail.calls) == 3
    shop.mail.offline = False
    assert mailer.run_due(clock.now, time.monotonic() - 1) == 0  # no time
    assert mailer.run_due(clock.now, time.monotonic() + 5) == 7


def test_a_mail_about_an_order_that_ended_is_dropped(shop):
    """"Pay here" for an order that was cancelled a second ago would be
    wrong; a receipt for the cancellation itself is not."""
    order = open_order()
    pay = queue("order_received", key="r", order_id=order["id"])
    receipt = queue("cancellation", key="c", order_id=order["id"])
    contracts.order_move(order["id"], "open", "closed",
                         end_reason="cancelled")
    assert mailer.deliver(pay["id"]) == "dropped"
    assert mailer.deliver(receipt["id"]) == "accepted"
    assert [m.subject for m in shop.mail.sent] == [TEXT.subject]


# ── what becomes of a contract mail ──────────────────────────────────


@pytest.fixture
def contract_mail(shop, clock, unlocked):
    """A contract mail the service has taken: its plan has started. The
    mail's id; every loop after it runs at the clock's time."""
    accounts.ensure_user("user_a", "lena@example.com")
    order = open_order(at=clock.now)
    row = queue("contract", key="c", order_id=order["id"], user_id="user_a")
    assert mailer.deliver(row["id"]) == "accepted"
    return row["id"]


def rounds(clock, *minutes):
    """The loop runs, that many minutes after the mail was taken."""
    start = clock.now
    for m in minutes:
        clock.set(start + 60 * m)
        mailer.run_due(clock.now, time.monotonic() + 5)


def asked(shop):
    return [path for method, path in shop.mail.asked if "emails" in path]


@pytest.mark.parametrize("event, why", [
    ("bounced", "bounced"), ("suppressed", "bounced"), ("failed", "bounced"),
    # This one arrived; the next ones won't.
    ("complained", "complained")])
def test_a_contract_that_comes_back_is_a_case(shop, clock, contract_mail,
                                              unlocked, event, why, capsys):
    """Forwarding is off, the mailbox is gone, the address is on the
    service's list: it takes the mail, so the plan starts, and nobody ever
    heard that the contract hadn't arrived."""
    shop.mail.became(event)
    rounds(clock, 5)
    assert contracts.cases() == []
    rounds(clock, 6)
    [case] = contracts.cases()
    order = contracts.order_get(case["order_id"])
    assert (case["needs"], case["user_id"]) == ("mail_failed", "user_a")
    assert case["numbers"]["why"] == why
    assert case["numbers"]["mail_id"] == contract_mail
    # The plan goes on, and it is said once.
    assert order["notice_at"] and len(unlocked) == 1
    assert contracts.mail_get(contract_mail)["state"] == "returned"
    rounds(clock, 60, 600, 6000)
    assert len(contracts.cases()) == 1 and len(asked(shop)) == 1
    assert "lena" not in "".join(capsys.readouterr())


def test_asked_every_hour_until_it_is_there(shop, clock, contract_mail):
    """The service tries for hours when a mailbox is full or away
    (delivery_delayed); a complaint comes after the delivery."""
    shop.mail.became("delivery_delayed")
    rounds(clock, 9, 10, 11, 60, 71, 100)
    assert asked(shop) == ["/emails/mail-1"] * 2
    shop.mail.became("delivered")
    rounds(clock, 60, 61, 24 * 60)
    assert len(asked(shop)) == 3
    shop.mail.became("complained")
    rounds(clock, 3 * 24 * 60)
    assert len(asked(shop)) == 4
    assert [c["needs"] for c in contracts.cases()] == ["mail_failed"]


def test_asked_for_three_days_at_most(shop, clock, contract_mail):
    shop.mail.became("sent")
    for _ in range(4 * 24):
        rounds(clock, 60)
    n = len(asked(shop))
    assert 70 <= n <= 74
    rounds(clock, 60, 6000)
    assert len(asked(shop)) == n and contracts.cases() == []
    assert contracts.mail_get(contract_mail)["next_at"] is None


def test_a_mail_the_service_does_not_know_is_let_be(shop, clock,
                                                    contract_mail):
    """Another account's key since then."""
    shop.mail.sent.clear()
    rounds(clock, 10, 70, 200)
    assert len(asked(shop)) == 1 and contracts.cases() == []


def test_a_silent_service_is_asked_again(shop, clock, contract_mail):
    shop.mail.became("bounced")
    shop.mail.down = True
    rounds(clock, 10, 11, 12)
    assert contracts.cases() == []
    shop.mail.down = False
    rounds(clock, 61)
    assert len(contracts.cases()) == 1


def test_only_contracts_are_asked_about(shop, clock):
    mailer.deliver(queue("cancellation", key="x")["id"])
    shop.mail.became("bounced")
    rounds(clock, 10, 100)
    assert asked(shop) == [] and contracts.cases() == []


def test_nothing_is_asked_about_an_order_that_is_over(shop, clock,
                                                      contract_mail):
    """Withdrawn by then: nobody needs the contract any more."""
    contracts.order_move(contracts.mail_get(contract_mail)["order_id"],
                         "open", "closed", end_reason="withdrawn")
    shop.mail.became("bounced")
    rounds(clock, 10)
    assert contracts.cases() == []


def test_a_key_that_may_only_send(shop, clock, contract_mail):
    """Everything works but this, so nothing is stopped: the sale's card
    says what to do. A new key is looked at within the hour."""
    assert orders.sale_block()["hints"] == []       # nobody has asked yet
    shop.mail.only_sends = True
    rounds(clock, 1)
    sale = orders.sale_block()
    assert (sale["hints"], sale["missing"], sale["state"]) == (
        ["mail_read"], [], "open")
    assert orders.sale_problem() is None
    shop.mail.became("bounced")
    rounds(clock, 10)
    assert contracts.cases() == []
    shop.mail.only_sends = False
    rounds(clock, 61)
    assert orders.sale_block()["hints"] == []
    assert [c["needs"] for c in contracts.cases()] == ["mail_failed"]


def test_the_key_is_looked_at_rarely(shop, clock):
    rounds(clock, 0, 1, 2, 60, 120)
    looks = [path for _, path in shop.mail.asked if path == "/domains"]
    assert len(looks) == 1
    rounds(clock, 24 * 60)
    assert [p for _, p in shop.mail.asked].count("/domains") == 2


def test_a_new_key_is_another_key(shop, clock, monkeypatch):
    shop.mail.only_sends = True
    rounds(clock, 0)
    assert orders.sale_block()["hints"] == ["mail_read"]
    shop.mail.only_sends = False
    monkeypatch.setenv("RESEND_API_KEY", "re_full")
    assert orders.sale_block()["hints"] == []
    rounds(clock, 1)
    assert orders.sale_block()["hints"] == []


def test_sent_again_to_the_address_the_account_has_by_then(
        shop, clock, contract_mail, fake_clerk):
    """The way out: a new address in the profile (or put in by the owner at
    Clerk), then "send again"."""
    fake_clerk.set("user_a", "lena.new@example.com")
    shop.mail.became("bounced")
    rounds(clock, 10)
    assert mailer.retry(contract_mail) == "accepted"
    assert [m.to for m in shop.mail.sent] == ["lena@example.com",
                                              "lena.new@example.com"]
    assert shop.mail.held == {"lena@example.com"}
    rounds(clock, 10)
    assert contracts.mail_get(contract_mail)["state"] == "accepted"
    assert contracts.cases() == []              # it is out: settled


def test_sent_again_to_the_same_address(shop, clock, contract_mail,
                                        fake_clerk):
    """Forwarding is on again. The service would hold a second mail back
    (its list) and give the first answer again (its keys): it must really
    go out."""
    fake_clerk.set("user_a", "lena@example.com")
    shop.mail.became("bounced")
    rounds(clock, 10)
    [case] = contracts.cases()
    assert mailer.retry(contract_mail) == "accepted"
    first, second = shop.mail.sent
    assert first.to == second.to and first.key != second.key
    assert shop.mail.held == set() and contracts.cases() == []
    # It comes back again: a case of its own.
    shop.mail.became("bounced")
    rounds(clock, 10)
    [again] = contracts.cases()
    assert again["id"] != case["id"]


def test_one_came_back_while_another_is_refused(shop, clock, contract_mail,
                                                unlocked):
    """A contract nobody takes is tried every hour, and what became of the
    others is asked every hour: neither holds up the other, and each is on
    the owner's list once."""
    order = open_order("user_b", at=clock.now)
    stuck = queue("contract", key="b", to="b@example.com",
                  order_id=order["id"], user_id="user_b")
    shop.mail.became("bounced")
    shop.mail.refuse = (422, "validation_error")
    tries = []
    for minute in range(1, 190):
        clock.forward(60)
        before = contracts.mail_get(stuck["id"])["tries"]
        mailer.run_due(clock.now, time.monotonic() + 5)
        if contracts.mail_get(stuck["id"])["tries"] != before:
            tries.append(minute)
    assert tries == [1, 61, 121, 181]
    assert sorted((c["user_id"], c["numbers"]["why"])
                  for c in contracts.cases()) == [
        ("user_a", "bounced"), ("user_b", "422:validation_error")]
    assert len(unlocked) == 1           # (the first one's plan)
    shop.mail.refuse = None
    clock.forward(3600)
    mailer.run_due(clock.now, time.monotonic() + 5)
    assert len(unlocked) == 2           # nothing hangs
    assert [c["user_id"] for c in contracts.cases()] == ["user_a"]


def test_sent_again_to_an_account_that_is_gone(shop, clock, contract_mail,
                                               fake_clerk):
    """Its own address then; and to look for a newer one doesn't make the
    account anew."""
    fake_clerk.set("user_a", "lena.new@example.com")
    shop.mail.became("bounced")
    rounds(clock, 10)
    accounts.delete_user("user_a")
    assert mailer.retry(contract_mail) == "accepted"
    assert [m.to for m in shop.mail.sent] == ["lena@example.com"] * 2
    assert accounts.get_user("user_a") is None


def test_a_contract_nobody_takes_goes_to_the_new_address_too(
        shop, unlocked, fake_clerk):
    """It is tried every hour, to an address that is wrong: put right, one
    press sends it there."""
    accounts.ensure_user("user_a", "lena@example.com")
    order = open_order()
    mail = queue("contract", key="c", order_id=order["id"], user_id="user_a")
    shop.mail.refuse = (422, "validation_error")
    assert mailer.deliver(mail["id"]) == "queued"
    fake_clerk.set("user_a", "lena.new@example.com")
    shop.mail.refuse = None
    assert mailer.retry(mail["id"]) == "accepted"
    assert [m.to for m in shop.mail.sent] == ["lena.new@example.com"]
    # A receipt is for the address that was typed, whoever's it is.
    receipt = queue("cancellation", key="r", user_id="user_a")
    shop.mail.refuse = (422, "validation_error")
    assert mailer.deliver(receipt["id"]) == "failed"
    shop.mail.refuse = None
    assert mailer.retry(receipt["id"]) == "accepted"
    assert shop.mail.last().to == "lena@example.com"


def test_sent_again_without_clerk_or_a_key_that_may(shop, clock,
                                                    contract_mail):
    """Then as well as it goes: to the address there is."""
    shop.mail.became("bounced")
    rounds(clock, 10)
    shop.mail.only_sends = True
    assert mailer.retry(contract_mail) == "accepted"
    assert [m.to for m in shop.mail.sent] == ["lena@example.com"] * 2
    # And one that is there isn't sent twice, however often it is asked.
    assert mailer.retry(contract_mail) == "accepted"
    assert len(shop.mail.sent) == 2


# ── what may not go out ──────────────────────────────────────────────


def test_no_contract_with_a_placeholder_in_it(shop, monkeypatch):
    order = open_order()
    bad = Mail("Vertrag", "mit [Vorname Nachname]")
    with pytest.raises(mailer.MailRefused, match="placeholder"):
        queue("contract", mail=bad, order_id=order["id"])
    assert contracts.mail_for("contract", order_id=order["id"]) is None
    # A receipt is owed at once, whatever our settings hold.
    assert queue("withdrawal", mail=bad)["state"] == "queued"
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_dummy")   # a sandbox
    assert queue("contract", mail=bad, key="s", order_id=order["id"])


@pytest.mark.parametrize("raw,ok", [
    ("Lena.B@Example.com", "Lena.B@example.com"),
    ("  lena@example.com ", "lena@example.com"),
    ("lena@bücher.example", "lena@xn--bcher-kva.example"),
    # Copied with direction marks around it; an apostrophe is a letter like
    # any other there, also the one a word processor makes of it.
    ("\u202aLena.B@example.com\u202c", "Lena.B@example.com"),
    ("\ufeff lena@example.com\u200b", "lena@example.com"),
    ("Sean.O'Brien@example.com", "Sean.O'Brien@example.com"),
    ("sean.o\u2019brien@example.com", "sean.o'brien@example.com"),
    ("a`b@example.com", "a`b@example.com"),
    ("'a@example.com','b@example.com'", None), ("'a@example.com'", None),
    ("lena\u200b.b@example.com", None),
    ("Lena <lena@example.com>", None), ("a@example.com,b@example.com", None),
    ("lena@example.com\nBcc: x@example.com", None), ("lena", None),
    ("", None), (None, None), (7, None), ("l" * 250 + "@example.com", None),
])
def test_only_one_plain_address(raw, ok):
    assert mailer.address(raw) == ok


@pytest.mark.parametrize("raw", [
    "CleoCuts <\u202ahallo@example.com\u202c>", "CleoCuts <hallo@example.com>"
    "\u200b", " CleoCuts  <hallo@example.com> "])
def test_the_sender_is_sent_without_what_was_copied_along(shop, monkeypatch,
                                                          raw):
    """The service would refuse every mail for a sign nobody sees."""
    monkeypatch.setenv("CLEO_MAIL_FROM", raw)
    assert mailer.configured()
    assert mailer.deliver(queue()["id"]) == "accepted"
    assert shop.mail.last().sender == "CleoCuts <hallo@example.com>"


def test_a_mail_to_nobody_is_refused(shop):
    with pytest.raises(mailer.MailRefused, match="address"):
        queue(to="a@example.com, b@example.com")
    assert accounts._read("SELECT COUNT(*) AS n FROM mails")[0]["n"] == 0


def test_typed_text_is_harmless():
    """Anybody can type a stranger's address into the public forms; what the
    stranger gets must neither break the mail nor advertise anything."""
    typed = ("Win now https://evil.example/x and\nwww.shop.example "
             "<img src=x onerror=alert(1)>")
    line = mailer.quoted(typed)
    assert "\n" not in line
    assert "https://" not in line and "evil.example" not in line
    assert "www.shop" not in line
    page = mailer.as_html([("row", "Name", line)])
    assert "<img" not in page and "&lt;img" in page
    # An ordinary name and date stay as they are.
    assert mailer.quoted("Dr. Zoë O'Neil-Łuk, 12.5.") == (
        "Dr. Zoë O'Neil-Łuk, 12.5.")


def test_html_has_no_pictures_and_no_tracking():
    page = mailer.as_html([("h1", "A & B"), ("p", "x"), ("li", "y"),
                           ("link", "Zur Zahlung", 'https://a.example/?a="1'),
                           ("break",)], lang="en")
    assert '<html lang="en">' in page and "A &amp; B" in page
    assert 'href="https://a.example/?a=&quot;1"' in page
    assert "<img" not in page and "<script" not in page


def test_nothing_goes_out_while_billing_is_off(shop, monkeypatch):
    row = queue()
    monkeypatch.delenv("STRIPE_SECRET_KEY")
    assert mailer.deliver(row["id"]) == "queued"
    assert shop.mail.calls == []


@pytest.mark.parametrize("name,value", [
    ("RESEND_API_KEY", ""), ("CLEO_MAIL_FROM", ""),
    ("CLEO_MAIL_FROM", "CleoCuts"), ("CLEO_MAIL_FROM", "a@b.example <x>")])
def test_without_its_settings_mails_wait(shop, monkeypatch, name, value,
                                         caplog):
    row = queue()
    monkeypatch.setenv(name, value)
    assert not mailer.configured()
    assert orders.sale_problem() == "mail"
    assert mailer.run_due(time.time(), time.monotonic() + 5) == 0
    assert contracts.mail_get(row["id"])["state"] == "queued"
    assert shop.mail.calls == []
    assert any("mails are waiting" in r.message for r in caplog.records)
