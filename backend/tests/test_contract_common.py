"""What the parts of ordering, changing and ending contracts share while
billing is on: the routes' door (contract_deps.py), the minute loop
(contract_loop.py), when something may be sold and when a click counts
(orders.py), and that events wake the parts (billing.py)."""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import backend.main as M
from backend import (account_deletion, accounts, billing, contract_deps,
                     contract_loop, contract_texts, contracts, declarations,
                     mailer, orders, plan_change, refunds)
from backend.auth import User
from fakes import deliver, open_order, post_event

FORM = {"name": "Lena Beispiel", "email": "lena@example.com",
        "type": "ordinary", "end": "soon", "lang": "de", "token": "t" * 20}


def code(e) -> str:
    d = e.value.detail
    return d["code"] if isinstance(d, dict) else d


# ── the door ─────────────────────────────────────────────────────────


@pytest.fixture
def declared(monkeypatch):
    """The two forms with a stand-in behind them: what reached it."""
    seen: list = []
    applied: list = []
    monkeypatch.setattr(declarations, "read_form",
                        lambda kind, body, signed_in: {**body, "kind": kind})

    def declare(kind, form, user, *, via):
        seen.append((kind, user.id if user else None, via))
        return {"id": f"d_{len(seen)}", "kind": kind}

    def apply(decl_id):
        applied.append((decl_id, len(seen)))
        return True
    monkeypatch.setattr(declarations, "declare", declare)
    monkeypatch.setattr(declarations, "apply", apply)
    seen_and = type("Seen", (), {"all": seen, "applied": applied})
    return seen_and


def test_the_forms_work_for_everybody(client, shop, bearer, make_token,
                                      declared):
    """Signed out, signed in, with a sign-in that has run out, with
    nonsense: never a refusal (§ 312k Abs. 2, § 356a BGB). What follows
    comes after the answer, and our id isn't in it."""
    old = {"Authorization": f"Bearer {make_token('user_a', exp=1)}"}
    for headers, user, via in (
            ({}, None, "web"), (bearer(), "user_a", "account"),
            (old, None, "web"), ({"Authorization": "Bearer x"}, None, "web")):
        for path, kind in (("/contract/cancel", "cancel"),
                           ("/contract/withdraw", "withdraw")):
            r = client.post(path, json=FORM, headers=headers)
            assert r.status_code == 200 and r.json() == {"kind": kind}
            assert r.headers["cache-control"] == "no-store"
            assert declared.all[-1] == (kind, user, via)
            assert declared.applied[-1][0] == f"d_{len(declared.all)}"


def test_the_sender_is_limited_and_told(client, shop, bearer, declared):
    one, two = {"X-Real-IP": "203.0.113.1"}, {"X-Real-IP": "203.0.113.2"}
    for _ in range(10):
        assert client.post("/contract/cancel", json=FORM,
                           headers=one).status_code == 200
    # Before the form is read: also a broken one is refused for that.
    for sent in ({"json": FORM}, {"content": b"nonsense"}):
        r = client.post("/contract/withdraw", headers=one, **sent)
        assert (r.status_code, r.json()["code"]) == (429,
                                                     "too_many_requests")
        assert r.headers["retry-after"] == "3600"
    assert len(declared.all) == 10
    # Somebody else, and the same person signed in, go on.
    assert client.post("/contract/cancel", json=FORM,
                       headers=two).status_code == 200
    assert client.post("/contract/cancel", json=FORM, headers={
        **one, **bearer()}).status_code == 200


def test_receipts_to_one_address_are_limited_not_declarations(shop):
    assert [contract_deps.receipt_allowed("lena@example.com")
            for _ in range(11)] == [True] * 10 + [False]
    assert contract_deps.receipt_allowed("zoe@example.com")


@pytest.mark.parametrize("method,path", [
    ("GET", "/billing/order?plan=pro"), ("POST", "/billing/orders"),
    ("GET", "/billing/orders/current"), ("POST", "/billing/orders/pay"),
    ("GET", "/billing/orders/o_1/contract.pdf"),
    ("POST", "/billing/orders/o_1/saved"), ("GET", "/billing/change"),
    ("POST", "/billing/change")])
def test_ordering_needs_a_sign_in(client, shop, method, path, monkeypatch):
    r = client.request(method, path)
    assert (r.status_code, r.json()["code"]) == (401, "auth_required")
    # The admin token is no customer.
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "admin-token")
    r = client.request(method, path, headers={"X-Admin-Token": "admin-token"})
    assert (r.status_code, r.json()["code"]) == (404, "not_available")


@pytest.mark.parametrize("method,path,body", [
    ("GET", "/admin/contracts", None),
    ("POST", "/admin/contracts/act", {"id": "d_1", "action": "dismiss"}),
    ("POST", "/admin/contracts/enter", FORM),
    ("POST", "/admin/credits/minutes", {}),
    ("POST", "/admin/credits/export", {}),
    ("POST", "/admin/accounts/delete", {"user_id": "user_b",
                                        "confirm": True})])
def test_the_owners_side_is_the_owners(client, shop, bearer, method, path,
                                       body):
    r = client.request(method, path, json=body)
    assert r.status_code == 401
    r = client.request(method, path, json=body, headers=bearer())
    assert (r.status_code, r.json()["code"]) == (404, "not_found")


def test_deleting_an_account_wants_a_yes(client, shop, monkeypatch):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "admin-token")
    admin = {"X-Admin-Token": "admin-token"}
    for body, field in (({}, "user_id"), ({"user_id": 7}, "user_id"),
                        ({"user_id": "user_a"}, "confirm"),
                        ({"user_id": "user_a", "confirm": "yes"}, "confirm")):
        r = client.post("/admin/accounts/delete", json=body, headers=admin)
        assert (r.status_code, r.json()["params"]) == (400, {"field": field})


def test_the_public_documents(client, shop):
    r = client.get("/billing/documents/withdrawal.pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF-")
    assert r.headers["content-type"] == "application/pdf"
    assert client.get("/billing/terms").json()["version"]


@pytest.mark.parametrize("raw,status,want", [
    (b"", 400, "invalid_json"), (b"{", 400, "invalid_json"),
    (b"[1]", 400, "invalid_payload"), (b'"x"', 400, "invalid_payload"),
    (b"[" * 5000, 400, "invalid_json"),
    (b'{"a": "' + b"x" * 70000 + b'"}', 413, "request_too_large")])
def test_a_wrong_body_is_named_never_repeated(client, shop, raw, status,
                                              want):
    r = client.post("/contract/cancel", content=raw)
    assert (r.status_code, r.json()["code"]) == (status, want)


def test_typed_text_is_cleaned():
    body = {"name": "  Zoë\u202e\x00 \tO'Neil\n", "n": 5,
            "reason": "eins\r\nzwei\u2028drei\x1b[31m", "empty": " \x00 "}
    field = contract_deps.text_field
    assert field(body, "name", limit=100) == "Zoë  O'Neil"
    assert field(body, "reason", limit=100, lines=True) == (
        "eins\nzwei drei[31m")
    assert field(body, "missing", limit=5, required=False) == ""
    for name, extra in (("n", {}), ("missing", {}), ("empty", {}),
                        ("reason", {"max": 5})):
        with pytest.raises(HTTPException) as e:
            field(body, name, limit=5)
        assert e.value.status_code == 400
        assert e.value.detail == {"code": "invalid_payload", "field": name,
                                  **extra}


# ── when something may be sold ───────────────────────────────────────


def test_everything_is_set(shop):
    assert orders.sale_problem() is None
    for plan in ("starter", "pro", "studio"):
        assert orders.sale_problem(plan) is None
        orders.refuse_sale(plan)


def test_what_keeps_the_shop_closed(shop, monkeypatch):
    for name, value, problem in (
            ("CLEO_SALE_PAUSED", "1", "paused"),
            ("CLEO_OPERATOR_PHONE", "", "operator"),
            ("RESEND_API_KEY", "", "mail"),
            ("CLEO_EXPORTS_PER_VIDEO", "1", "rules"),
            ("CLEO_UPLOAD_MODE", "single", "rules"),
            ("STRIPE_PRICE_PRO", "", "price_missing")):
        with monkeypatch.context() as m:
            m.setenv(name, value)
            assert orders.sale_problem("pro") == problem, name
            with pytest.raises(HTTPException) as e:
                orders.refuse_sale("pro")
            assert e.value.status_code == 503
            assert e.value.detail == {"code": "sale_closed",
                                      "reason": problem}
    billing._price_cache.clear()
    shop.stripe.sell(tax_behavior="exclusive")
    assert orders.sale_problem("pro") == "price_tax"
    # In the sandbox our address may still be a placeholder.
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_dummy")
    monkeypatch.delenv("CLEO_OPERATOR_PHONE")
    assert orders.sale_problem() is None


def test_no_pause_after_a_withdrawal_unless_it_is_set(shop, add_contract,
                                                      clock, monkeypatch):
    row = add_contract()
    accounts._tx(lambda conn: contracts.end_tx(
        conn, row["subscription_id"], at=clock.now, reason="withdrawn"))
    for value in (None, "", "0", "-5", "soon", "nan"):
        if value is not None:
            monkeypatch.setenv("CLEO_REORDER_PAUSE_DAYS", value)
        orders.refuse_pause(User(id="user_a"))
    monkeypatch.setenv("CLEO_REORDER_PAUSE_DAYS", "30")
    until = accounts.iso(clock.now + 30 * 86400)
    clock.forward(days=28.5)
    with pytest.raises(HTTPException) as e:
        orders.refuse_pause(User(id="user_a"))
    assert e.value.status_code == 409
    assert e.value.detail == {"code": "order_pause", "until": until}
    orders.refuse_pause(User(id="user_b"))
    clock.forward(days=1.5)
    orders.refuse_pause(User(id="user_a"))


ALL = {"start_now": True, "exports": True, "deletion": True}


def test_a_click_counts_for_the_page_that_was_shown(shop):
    page = contract_texts.order_page("pro", 2999)
    stored = orders.check_click(page, page["version"], ALL)
    assert stored == {t["key"]: t["text"] for t in page["ticks"]}
    dearer = contract_texts.order_page("pro", 3999)
    for version in (page["version"], None, 7):
        with pytest.raises(HTTPException) as e:
            orders.check_click(dearer, version, ALL)
        assert (e.value.status_code, code(e)) == (409, "texts_changed")


@pytest.mark.parametrize("ticks,first", [
    ({}, "start_now"), (None, "start_now"), ("all", "start_now"),
    ({**ALL, "start_now": "true"}, "start_now"),
    ({**ALL, "exports": 1}, "exports"),
    ({**ALL, "deletion": False}, "deletion")])
def test_every_box_has_to_be_ticked(shop, ticks, first):
    page = contract_texts.order_page("pro", 2999)
    with pytest.raises(HTTPException) as e:
        orders.check_click(page, page["version"], ticks)
    assert e.value.status_code == 400
    assert e.value.detail == {"code": "tick_missing", "tick": first}


@pytest.mark.parametrize("token,ok", [
    ("a" * 16, True), ("Ab-_9" * 5, True), ("short", False),
    ("a" * 65, False), ("a" * 20 + "\n", False), ("ä" * 20, False),
    (None, False), (12345678901234567, False)])
def test_the_pages_token(token, ok):
    if ok:
        assert orders.page_token({"token": token}) == token
        return
    with pytest.raises(HTTPException) as e:
        orders.page_token({"token": token})
    assert e.value.detail == {"code": "invalid_payload", "field": "token"}


def test_where_our_mails_go(shop, fake_clerk):
    fake_clerk.set("user_a", "Lena.B@Example.com")
    assert orders.mail_address(User(id="user_a")) == "Lena.B@example.com"
    # Without any address no contract can come about.
    with pytest.raises(HTTPException) as e:
        orders.mail_address(User(id="user_none"))
    assert (e.value.status_code, code(e)) == (409, "email_missing")


def test_an_order_as_the_browser_gets_it(shop):
    order = open_order(at=1_797_325_920.0, checkout_session="cs_secret",
                       pay_url="https://checkout.stripe.com/secret")
    # Unpaid as far as we know, and maybe paid: only Stripe can say it.
    got = orders.public(order)
    assert (got["unpaid"], got["texts"]) == (False, None)
    orders.heard(order["id"], True)
    got = orders.public(order)
    assert got["unpaid"] is True
    assert got["texts"]["title"] == "Bestellt, noch nicht bezahlt"
    assert {k: got[k] for k in ("id", "kind", "state", "plan_name", "amount",
                                "due", "ordered_at", "pay_until", "notice",
                                "mail")} == {
        "id": order["id"], "kind": "new", "state": "open",
        "plan_name": "Pro", "amount": 2999, "due": 2999,
        "ordered_at": "2026-12-15T09:12:00Z",
        "pay_until": "2026-12-16T09:12:00Z", "notice": None, "mail": None}
    # Nothing of Stripe's, no address, not the page we stored.
    assert "secret" not in str(got) and "example.com" not in str(got)
    accounts._tx(lambda conn: mailer.enqueue_tx(
        conn, "contract", "lena@example.com", mailer.Mail("s", "t"),
        key="c", order_id=order["id"]))
    paid = contracts.order_move(order["id"], "open", "paid")
    assert orders.public(paid)["mail"] == "queued"
    assert (orders.public(paid)["unpaid"], orders.public(paid)["texts"]) == (
        False, None)
    assert orders.public(None) is None


# ── the minute loop ──────────────────────────────────────────────────


@pytest.fixture
def parts(monkeypatch):
    """Every part's run_due as a stand-in; box[name] = what it does."""
    ran: list = []
    box: dict = {}

    def stand_in(name):
        def run_due(now, until):
            ran.append(name)
            what = box.get(name, 0)
            if isinstance(what, Exception):
                raise what
            return what
        return run_due
    for part in contract_loop.PARTS:
        name = part.__name__.rpartition(".")[2]
        monkeypatch.setattr(part, "run_due", stand_in(name))
    return type("Parts", (), {"ran": ran, "box": box})


ORDER = ["mailer", "orders", "plan_change", "declarations", "refunds",
         "stripe_setup", "lost_sign_ins"]


def test_the_loop_runs_every_part(shop, parts, capsys):
    parts.box.update(mailer=2, refunds=1)
    assert contract_loop.run_once() == {"mailer": 2, "refunds": 1}
    assert parts.ran == ORDER
    assert "[contracts] mailer 2, refunds 1" in capsys.readouterr().out


def test_one_broken_part_does_not_stop_the_others(shop, parts, capsys):
    parts.box.update(orders=ValueError("lena@example.com"),
                     plan_change=billing.BillingProviderError(400, "sub_1"))
    assert contract_loop.run_once() == {}
    assert parts.ran == ORDER
    out = capsys.readouterr().out
    assert "orders failed: ValueError" in out
    assert "plan_change failed: Stripe 400" in out
    assert "lena" not in out and "sub_1" not in out


@pytest.mark.parametrize("sold", [True, False])
def test_accounts_are_deleted_first_and_always(shop, parts, monkeypatch,
                                               capsys, sold):
    """Also while nothing is sold, and whatever becomes of it, the others
    have their turn."""
    if not sold:
        monkeypatch.delenv("STRIPE_SECRET_KEY")
    monkeypatch.setattr(account_deletion, "run_due", lambda now, until:
                        parts.ran.append("account_deletion") or 1)
    assert contract_loop.run_once() == {"account_deletion": 1}
    assert parts.ran == ["account_deletion"] + (ORDER if sold else [])

    def fails(now, until):
        raise ValueError("user_a")
    monkeypatch.setattr(account_deletion, "run_due", fails)
    parts.ran.clear()
    assert contract_loop.run_once() == {}
    assert parts.ran == (ORDER if sold else [])
    out = capsys.readouterr().out
    assert "deleting accounts failed: ValueError" in out
    assert "user_a" not in out


@pytest.mark.parametrize("status", [0, 429, 500, 503])
def test_it_stops_while_stripe_is_out(shop, parts, status):
    parts.box["orders"] = billing.BillingProviderError(status, "down")
    contract_loop.run_once()
    assert parts.ran == ["mailer", "orders"]


def test_it_keeps_to_its_time(shop, parts, monkeypatch):
    monkeypatch.setattr(contract_loop, "BUDGET_S", -1.0)
    assert contract_loop.run_once() == {} and parts.ran == []


def test_the_leader_has_the_job(shop):
    jobs = {p.name: p for p in M._QueueOps().periodic()}
    assert jobs["contracts"].fn is contract_loop.run_once
    assert jobs["contracts"].period_s == 60
    assert contract_loop.BUDGET_S < contract_loop.PERIOD_S
    # In a thread of its own, the only one there.
    assert [p.name for p in jobs.values() if p.apart] == ["contracts"]


@pytest.mark.no_task_leader
def test_without_the_queue_a_thread_has_it(shop, monkeypatch, boot):
    monkeypatch.delenv("CLEO_TASK_QUEUE", raising=False)
    started = []
    monkeypatch.setattr(contract_loop, "loop",
                        lambda: started.append("contracts"))
    monkeypatch.setattr(billing, "reconcile_loop", lambda: None)
    boot()
    assert started == ["contracts"]
    # Accounts are deleted, too, while nothing is sold.
    monkeypatch.delenv("STRIPE_SECRET_KEY")
    boot()
    assert started == ["contracts"] * 2


# ── events wake the parts ────────────────────────────────────────────


@pytest.fixture
def woken(monkeypatch):
    """(part, event) for each on_event."""
    seen: list = []
    for part in (orders, plan_change, refunds):
        name = part.__name__.rpartition(".")[2]
        monkeypatch.setattr(part, "on_event", lambda etype, obj, sub_id,
                            name=name: seen.append((name, etype, sub_id)))
    return seen


def test_a_purchase_wakes_everybody(client, shop, woken):
    order = open_order()
    billing._stripe_request("POST", "/v1/checkout/sessions", {
        "mode": "subscription", "line_items": [{"price": "price_pro_1"}],
        "metadata": {"order": order["id"], "user_id": "user_a",
                     "sig": billing.checkout_signature("user_a")},
        "subscription_data": {"metadata": {
            "order": order["id"], "user_id": "user_a",
            "sig": billing.checkout_signature("user_a")}}})
    s = shop.stripe.pay()
    assert deliver(client, shop.stripe, twice=True) == [
        "customer.subscription.created", "invoice.paid",
        "checkout.session.completed"]
    # Each event once, however often it is sent.
    assert [w for w in woken if w[0] == "orders"] == [
        ("orders", "customer.subscription.created", s["subscription"]),
        ("orders", "invoice.paid", s["subscription"]),
        ("orders", "checkout.session.completed", s["subscription"])]
    assert {w[0] for w in woken} == {"orders", "plan_change", "refunds"}
    # Nobody has acted on it yet: paid at Stripe grants nothing.
    assert accounts.entitlement("user_a") is None


@pytest.mark.parametrize("etype", sorted(billing.WAKE_EVENTS))
def test_events_without_a_subscription(client, shop, woken, etype):
    r = post_event(client, etype, {"id": "x_1", "object": "x"})
    assert r.json() == {"ok": True, "woke": etype}
    assert [w[:2] for w in woken] == [
        (p, etype) for p in ("orders", "plan_change", "refunds")]


def test_a_part_that_fails_does_not_lose_the_event(client, shop, monkeypatch,
                                                   add_contract, capsys):
    """What an event says is stored first; the part's own work is the
    loop's to repeat, so Stripe need not send it again."""
    row = add_contract()

    def broken(*args):
        raise RuntimeError("lena@example.com")
    monkeypatch.setattr(orders, "on_event", broken)
    seen = []
    monkeypatch.setattr(refunds, "on_event", lambda *a: seen.append(a[0]))
    sub = shop.stripe.subs[row["subscription_id"]]
    r = post_event(client, "customer.subscription.updated", sub)
    assert r.status_code == 200 and seen == ["customer.subscription.updated"]
    out = capsys.readouterr().out
    assert "orders failed: RuntimeError" in out and "lena" not in out


@pytest.mark.parametrize("event", ["comes", "is lost"])
def test_charged_after_a_declared_end(client, shop, add_contract, clock,
                                      monkeypatch, event):
    """That the money has to go back is written down with the invoice, so
    neither a crash nor a lost event keeps it here."""
    asked = []

    def apply(case_id):
        asked.append(case_id)
        raise RuntimeError("died right here")
    monkeypatch.setattr(declarations, "apply", apply)
    row = add_contract()
    accounts._tx(lambda conn: contracts.ending_tx(
        conn, row["subscription_id"], row["period_end"]))
    clock.set(row["period_end"] + 7200)
    inv = shop.stripe.renew(row["subscription_id"])
    if event == "comes":
        deliver(client, shop.stripe, twice=True)
    else:
        billing.reconcile()
    case = contracts.case_get("charged_after_end", inv["id"])
    assert asked == [case["id"]]
    assert case["numbers"] == {"invoice_id": inv["id"], "amount": 2999,
                               "currency": "EUR"}
    assert (case["state"], case["user_id"]) == ("new", "user_a")
    # The loop finds it, the owner sees it, once.
    assert [d["id"] for d in contracts.declarations_due(clock.now)] == [
        case["id"]]
    assert [c["id"] for c in contracts.cases()] == [case["id"]]


def test_an_event_only_a_part_knows_of_is_sent_again(client, shop,
                                                     monkeypatch):
    """A refund that fails weeks later is in no row and no loop: while the
    part can't take it, Stripe has to go on sending it."""
    heard = []

    def on_event(etype, obj, sub_id):
        heard.append(etype)
        if len(heard) == 1:
            raise billing.BillingProviderError(503, "down")
    monkeypatch.setattr(refunds, "on_event", on_event)
    refund = {"id": "re_1", "object": "refund"}
    assert post_event(client, "refund.failed", refund,
                      "evt_1").status_code == 500
    assert post_event(client, "refund.failed", refund,
                      "evt_1").status_code == 200
    assert heard == ["refund.failed"] * 2


# ── the answers of /me and /billing/config ───────────────────────────


def test_me_does_not_fail_with_the_contract(client, shop, bearer,
                                            monkeypatch):
    """The editor's media token is in this answer."""
    def broken(*args):
        raise RuntimeError("no")
    monkeypatch.setattr(orders, "me_fields", broken)
    monkeypatch.setattr(orders, "config_fields", broken)
    me = client.get("/me", headers=bearer())
    assert me.status_code == 200 and me.json()["media_token"]
    assert client.get("/billing/config").json()["enabled"] is True
    monkeypatch.setattr(orders, "me_fields",
                        lambda user, ent: {"order": None})
    assert client.get("/me", headers=bearer()).json()["order"] is None
