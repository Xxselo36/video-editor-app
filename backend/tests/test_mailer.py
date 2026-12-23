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
    assert kept["last_error"] == "422:invalid_attachment"
    assert [c["needs"] for c in contracts.cases()] == ["mail_failed"]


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
    ("Lena <lena@example.com>", None), ("a@example.com,b@example.com", None),
    ("lena@example.com\nBcc: x@example.com", None), ("lena", None),
    ("", None), (None, None), (7, None), ("l" * 250 + "@example.com", None),
])
def test_only_one_plain_address(raw, ok):
    assert mailer.address(raw) == ok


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
