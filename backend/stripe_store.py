"""What this server set up at Stripe by itself (backend/stripe_setup.py
install): the ids of the prices, the webhook and its signing secret, the
customer portal's configuration, and what is still wrong.

One row for each key (STRIPE_SECRET_KEY), found by a digest of it. A new
key has none: install then finds the prices at Stripe again and makes a
new webhook. The signing secret is stored encrypted with the key, so the
database and its backups don't open it. The prices stand in a second row
as well, which no key names: contracts know their plan by them, also in
the minutes after the key was changed. The environment wins over all of it
(backend/billing.py).
"""
from __future__ import annotations

import base64
import hashlib
import os
from typing import Any

from backend import accounts
from backend.meta_row import MetaRow


def _key() -> str:
    return os.environ.get("STRIPE_SECRET_KEY", "").strip()


def _name() -> str | None:
    key = _key()
    return ("stripe_setup:" + hashlib.sha256(key.encode()).hexdigest()[:16]
            if key else None)


_row = MetaRow(_name)
_known = MetaRow(lambda: "stripe_prices:"
                 + ("test" if accounts.test_mode() else "live"))
read, write = _row.read, _row.write


def prices() -> dict[str, list[str]]:
    """plan → its price ids, the one that is sold first."""
    made = read().get("prices") or _known.read().get("prices") or {}
    return {plan: list(made[plan]) for plan in accounts.PLAN_ORDER
            if made.get(plan)}


def put_prices(made: dict[str, list[str]]) -> None:
    write(prices=made)
    _known.write(prices=made)


def _reset_for_tests() -> None:
    _row.forget()
    _known.forget()


def seal(secret: str) -> str:
    return _fernet().encrypt(secret.encode()).decode()


def webhook_secret() -> str | None:
    sealed = read().get("webhook_secret")
    if not sealed:
        return None
    from cryptography.fernet import InvalidToken
    try:
        return _fernet().decrypt(sealed.encode()).decode()
    except (InvalidToken, ValueError):
        return None


def _fernet() -> Any:
    from cryptography.fernet import Fernet
    digest = hashlib.sha256(b"stripe webhook\n" + _key().encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))
