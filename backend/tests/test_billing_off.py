"""While billing is off nothing of it may show: every answer that existed
before orders, contracts and mails were built stays as it was, byte for
byte.

fixtures/billing/off_answers.json holds what the release before them
answered (recorded at 778a830, status and raw body; the hour for 1080p
videos in GET /config is from later), with accounts off, with accounts
on, and with the closed beta's gate on. Only what changes from run to run
is masked: the media token and times. The file is not to be recorded again
for a change here: an answer that differs is a change for everyone who
uses the app while nothing is on sale. (A deliberate change of an answer
elsewhere: rerun with CLEO_UPDATE_SNAPSHOTS=1 and read the diff.)

And what is new isn't there: no route answers, no row is written, nothing
goes out to Stripe or the mail service, the minute loop does nothing of it.
(But for deleting an account, which has to work without a sale, too:
test_account_deletion.py.)"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

from backend import (accounts, admin_accounts, admin_contracts, admin_credits,
                     billing, change_api, contract_api, contract_loop,
                     contracts, mailer, orders, orders_api)
from conftest import STRIPE_KEY, WEBHOOK_SECRET, stripe_signature

RECORDED = Path(__file__).parent / "fixtures" / "billing" / "off_answers.json"

_MASKS = ((re.compile(r'"media_token":"[^"]+"'), '"media_token":"<token>"'),
          (re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z"),
           "<time>"))


def _masked(text: str) -> str:
    for pattern, instead in _MASKS:
        text = pattern.sub(instead, text)
    return text


# (method, path, JSON body or None): what the web app and Stripe call, and
# every answer that says something of plans, minutes or the account.
_CALLS = (
    ("GET", "/config", None),
    ("GET", "/billing/config", None),
    ("GET", "/billing/portal", None),
    ("GET", "/billing/checkout", None),
    ("POST", "/billing/checkout", {"plan": "pro"}),
    ("POST", "/billing/checkout", {"plan": "gold"}),
    ("POST", "/billing/checkout", {}),
    ("GET", "/billing/webhook", None),
    ("GET", "/billing", None),
    ("GET", "/me", None),
    ("GET", "/me/prefs", None),
    ("GET", "/jobs", None),
    ("GET", "/admin/overview", None),
    ("POST", "/uploads/presign", {}),
    ("POST", "/me/claim", {"job_ids": []}),
)


def _answers(client, headers: dict | None = None) -> dict[str, list]:
    out: dict[str, list] = {}
    for method, path, body in _CALLS:
        r = client.request(method, path, headers=headers or {},
                           **({"json": body} if body is not None else {}))
        name = f"{method} {path}" + (f" {json.dumps(body)}" if body is not None
                                     else "")
        out[name] = [r.status_code, _masked(r.text)]
    raw = b'{"id": "evt_1", "type": "invoice.paid", "data": {}}'
    r = client.post("/billing/webhook", content=raw,
                    headers={"Stripe-Signature": stripe_signature(raw)})
    out["POST /billing/webhook (signed)"] = [r.status_code, _masked(r.text)]
    return out


def _check(case: str, got: dict) -> None:
    recorded = (json.loads(RECORDED.read_text(encoding="utf-8"))
                if RECORDED.exists() else {})
    if os.environ.get("CLEO_UPDATE_SNAPSHOTS") == "1":
        recorded[case] = got
        RECORDED.write_text(json.dumps(recorded, indent=1, sort_keys=True,
                                       ensure_ascii=False) + "\n",
                            encoding="utf-8")
        return
    want = recorded[case]
    assert set(got) == set(want)
    for name in want:
        assert got[name] == want[name], name


@pytest.fixture
def keys_without_a_price(monkeypatch):
    """Stripe's keys are there, but no price: billing stays off."""
    monkeypatch.setenv("STRIPE_SECRET_KEY", STRIPE_KEY)
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", WEBHOOK_SECRET)


def test_accounts_off(client, no_r2):
    _check("accounts off", _answers(client))


def test_accounts_off_with_stripe_keys(client, no_r2, keys_without_a_price):
    _check("accounts off, Stripe's keys set", _answers(client))


def test_accounts_on_signed_out(client, no_r2, auth_on):
    _check("accounts on, signed out", _answers(client))


def test_accounts_on_signed_in(client, no_r2, auth_on, bearer):
    _check("accounts on, signed in", _answers(client, bearer()))


def test_accounts_on_with_stripe_keys(client, no_r2, auth_on, bearer,
                                      keys_without_a_price):
    _check("accounts on, Stripe's keys set", _answers(client, bearer()))


def test_closed_beta(client, no_r2, auth_on, bearer, gate, fake_clerk,
                     beta_add):
    gate("on")
    beta_add("tester@example.com")
    fake_clerk.set("user_a", "tester@example.com")
    _check("closed beta, a tester", _answers(client, bearer()))
    fake_clerk.set("user_b", "stranger@example.com")
    _check("closed beta, not approved", _answers(client, bearer("user_b")))


# ── what is new does not exist ───────────────────────────────────────

# Every route of ordering, changing, cancelling, withdrawing and the
# owner's side, with something plausible to send.
_FORM = {"name": "Lena Beispiel", "email": "lena@example.com",
         "type": "ordinary", "end": "soon", "lang": "de", "token": "t" * 20}
_CLICK = {"plan": "pro", "version": "v", "token": "t" * 20,
          "ticks": {"start_now": True, "exports": True, "deletion": True}}
_NEW = (
    ("GET", "/billing/order?plan=pro", None),
    ("POST", "/billing/orders", _CLICK),
    ("GET", "/billing/orders/current", None),
    ("POST", "/billing/orders/pay", {}),
    ("GET", "/billing/orders/o_1/contract.pdf", None),
    ("POST", "/billing/orders/o_1/saved", {"sha256": "0" * 64}),
    ("GET", "/billing/terms", None),
    ("GET", "/billing/documents/terms.pdf", None),
    ("GET", "/billing/documents/withdrawal.pdf", None),
    ("GET", "/billing/change?plan=studio", None),
    ("POST", "/billing/change", _CLICK),
    ("POST", "/contract/cancel", _FORM),
    ("POST", "/contract/withdraw", _FORM),
    ("GET", "/contract/receipt?t=x", None),
    ("GET", "/admin/contracts?view=open", None),
    ("POST", "/admin/contracts/act", {"id": "d_1", "action": "dismiss"}),
    ("POST", "/admin/contracts/enter", _FORM),
    ("POST", "/admin/sale", {"open": True}),
    ("POST", "/admin/credits/minutes", {"user_id": "user_a", "minutes": 5}),
    ("POST", "/admin/credits/export", {"job_id": "j1"}),
)
_PARTS = (orders_api, change_api, contract_api, admin_contracts,
          admin_credits)
_TABLES = tuple(contracts.COLUMNS)


def test_the_list_above_is_complete():
    """A route somebody adds is asked here, too."""
    real = {(m, re.sub(r"\{\w+\}", "o_1", r.path)) for part in _PARTS
            for r in part.router.routes for m in r.methods}
    assert {(m, path.split("?")[0]) for m, path, _ in _NEW} == real
    # The one router without the switch has one route.
    assert [(r.methods, r.path) for r in admin_accounts.router.routes] == [
        ({"POST"}, "/admin/accounts/delete")]


@pytest.fixture
def silence(monkeypatch):
    """Nothing may ask Stripe or the mail service, or write a row."""
    def asked(*args, **kwargs):
        raise AssertionError("something went out while billing is off")
    monkeypatch.setattr(billing, "_send", asked)
    monkeypatch.setattr(mailer, "_send", asked)
    yield
    for table in _TABLES:
        [row] = accounts._read(f"SELECT COUNT(*) AS n FROM {table}")
        assert row["n"] == 0, table


def _all_disabled(client, headers=None) -> None:
    for method, path, body in _NEW:
        for sent in ({"json": body} if body is not None else {},
                     {"content": b"no json at all"}):
            r = client.request(method, path, headers=headers or {}, **sent)
            assert (r.status_code, r.json()["code"]) == (
                404, "billing_disabled"), (method, path)
            assert r.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("keys", [False, True])
def test_no_new_route_answers(client, silence, auth_on, bearer, monkeypatch,
                              operator_set, owner_email, fake_clerk, keys):
    """Before the sign-in, the body or anything else is looked at: signed
    out, signed in, as the owner and with the admin token; also with
    everything set but Stripe."""
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "admin-token")
    fake_clerk.set("user_owner", owner_email)
    if keys:
        monkeypatch.setenv("STRIPE_SECRET_KEY", STRIPE_KEY)
        monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", WEBHOOK_SECRET)
        monkeypatch.setenv("RESEND_API_KEY", "re_dummy")
        monkeypatch.setenv("CLEO_MAIL_FROM", "hallo@example.com")
    for headers in (None, bearer(), bearer("user_owner"),
                    {"X-Admin-Token": "admin-token"},
                    {"Authorization": "Bearer nonsense"}):
        _all_disabled(client, headers)


def test_no_new_route_answers_with_accounts_off(client, silence):
    _all_disabled(client)


def test_new_routes_are_nowhere_listed(client):
    paths = client.get("/openapi.json").json()["paths"]
    for _, path, _ in _NEW:
        assert path.split("?")[0].replace("o_1", "{order_id}") not in paths


def test_the_loop_does_nothing(silence, monkeypatch, auth_on):
    def ran(now, until):
        raise AssertionError("a part ran while billing is off")
    for part in contract_loop.PARTS:
        monkeypatch.setattr(part, "run_due", ran)
    assert contract_loop.run_once() == {}


@pytest.mark.no_task_leader
def test_the_app_starts_without_the_loop(monkeypatch, silence, boot):
    """The lifespan with billing off: no thread of the contracts."""
    started = []
    monkeypatch.setattr(contract_loop, "loop",
                        lambda: started.append("contracts"))
    monkeypatch.setattr(billing, "reconcile_loop",
                        lambda: started.append("reconcile"))
    boot()
    assert started == []


def test_me_and_config_have_no_new_field(client, auth_on, bearer,
                                         monkeypatch):
    def asked(*args, **kwargs):
        raise AssertionError("asked while billing is off")
    monkeypatch.setattr(orders, "me_fields", asked)
    monkeypatch.setattr(orders, "config_fields", asked)
    me = client.get("/me", headers=bearer()).json()
    assert not {"order", "contract", "legal_buttons"} & set(me)
    config = client.get("/billing/config").json()
    assert set(config) == {"enabled", "enforce", "test_mode", "plans",
                           "reason"}
