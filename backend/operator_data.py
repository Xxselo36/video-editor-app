"""Who sells CleoCuts: the name, address, phone and e-mail that the order
page, the terms, the withdrawal notice, the model form, every mail and
every PDF name. Once, here: the notice is only right if they all say the
same (texts-order.md 8, no. 1).

From the settings, read per call; this repository is public, so what isn't
set is a placeholder in [square brackets], like the ones in the web app's
lib/legal.ts (the imprint must be filled in with the same values):

    CLEO_OPERATOR_NAME     first and last name
    CLEO_OPERATOR_STREET   street and number, no post-office box
    CLEO_OPERATOR_CITY     postcode and city
    CLEO_OPERATOR_PHONE    a normal number, no premium one
    CLEO_OPERATOR_HOURS    when somebody answers it
    CLEO_OPERATOR_EMAIL    the support address

Nothing is sold with a live key while one is missing (orders.sale_problem),
and no mail leaves with a placeholder in it (mailer.enqueue_tx).

The addresses of our own pages are here too: the withdrawal notice names
the page "Vertrag widerrufen", so its address is part of a legal text.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

_FIELDS = {
    "name": ("CLEO_OPERATOR_NAME", "[Vorname Nachname]"),
    "street": ("CLEO_OPERATOR_STREET", "[Straße und Hausnummer]"),
    "city": ("CLEO_OPERATOR_CITY", "[PLZ Ort]"),
    "phone": ("CLEO_OPERATOR_PHONE", "[Telefonnummer]"),
    "hours": ("CLEO_OPERATOR_HOURS", "Mo bis Fr 10 bis 12 Uhr"),
    "email": ("CLEO_OPERATOR_EMAIL", "[E-Mail-Adresse]"),
}
_PLACEHOLDER = re.compile(r"\[[^\[\]\n]{2,60}\]")

# Paths of the web app. The first three are fixed: mails, the notice and
# printed contracts name them.
WITHDRAW_PATH = "/withdraw"
CANCEL_PATH = "/cancel"
TERMS_PATH = "/terms"
PRIVACY_PATH = "/privacy"
ORDER_PATH = "/pricing/order"
ACCOUNT_PATH = "/app/account"
ADMIN_PATH = "/app/admin"


@dataclass(frozen=True)
class Operator:
    name: str
    street: str
    city: str
    phone: str
    hours: str
    email: str

    @property
    def address(self) -> str:
        """In one line: "Musterstraße 1, 12345 Musterstadt"."""
        return f"{self.street}, {self.city}"

    @property
    def phone_with_hours(self) -> str:
        return f"{self.phone} ({self.hours})"


def operator() -> Operator:
    """The operator as the settings say now."""
    def read(name: str) -> str:
        env, default = _FIELDS[name]
        # One line, whatever was pasted: these go into subjects and headers.
        return " ".join(os.environ.get(env, "").split()) or default
    return Operator(**{name: read(name) for name in _FIELDS})


def missing() -> list[str]:
    """The settings that still hold a placeholder."""
    me = operator()
    return [_FIELDS[name][0] for name in _FIELDS
            if has_placeholder(getattr(me, name))]


def has_placeholder(text: str) -> bool:
    """Is something in [square brackets] left in `text`? None of our texts
    uses them otherwise."""
    return bool(_PLACEHOLDER.search(text or ""))


def app_url(path: str = "") -> str:
    """The address of a page of the web app (CLEO_APP_URL)."""
    base = (os.environ.get("CLEO_APP_URL", "").strip()
            or "https://cleocuts.com").rstrip("/")
    return base + path
