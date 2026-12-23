"""While billing is off nothing of it may show: every answer that existed
before orders, contracts and mails were built stays as it was, byte for
byte.

fixtures/billing/off_answers.json holds what the release before them
answered (recorded at 778a830, status and raw body), with accounts off,
with accounts on, and with the closed beta's gate on. Only what changes
from run to run is masked: the media token and times. The file is not to
be recorded again for a change here: an answer that differs is a change
for everyone who uses the app while nothing is on sale. (A deliberate
change of an answer elsewhere: rerun with CLEO_UPDATE_SNAPSHOTS=1 and read
the diff.)"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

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
