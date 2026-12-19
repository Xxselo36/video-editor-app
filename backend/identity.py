"""Who a signed-in user is, by e-mail address (closed beta, phase 2).

For now only normalize_email: the matching key of the beta list
(backend/accounts.py beta_*) and of the owner list. The same address
typed in another case, with spaces around it, in full-width characters,
with Unicode or punycode in its domain, or as a Gmail variant gives the
same key, so the owner's list and the address a person signs in with
meet.

Import rule (no cycles): backend.accounts imports normalize_email at
module level, so this module must not import accounts (or anything that
imports it) at module level.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

# RFC 5321's limit for a whole address (forward path without brackets).
MAX_EMAIL_LEN = 254

# Gmail ignores dots in the local part and everything from a "+" on, and
# googlemail.com is the same mailbox.
_GMAIL_DOMAINS = frozenset({"gmail.com", "googlemail.com"})

# A domain label after IDNA: letters, digits, hyphens inside, 1-63 chars.
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def _bad_char(ch: str) -> bool:
    """Whitespace, or a control / format / unassigned / private-use /
    surrogate code point (Unicode category C*): never part of an address
    a person types (zero-width joiners included)."""
    return ch.isspace() or unicodedata.category(ch).startswith("C")


def normalize_email(raw: Any) -> str | None:
    """The matching key of an e-mail address, or None when `raw` is not
    one.

    NFKC (full-width "＠" and letters become plain ones), surrounding
    whitespace stripped; then exactly one "@", nothing empty, no
    whitespace or control characters anywhere, at most MAX_EMAIL_LEN
    characters (as typed and as normalized). The domain is lower-cased,
    a trailing dot removed, every label converted to ASCII with IDNA
    (punycode; Python's codec, IDNA 2003 — deterministic everywhere, no
    extra dependency) and checked as a host name label; at least two
    labels, the last one not all digits. The local part is lower-cased;
    for gmail.com / googlemail.com its dots and a "+suffix" are dropped
    and the domain becomes gmail.com. Other domains keep "+" and dots.

    Never logs (the value is an e-mail address)."""
    if not isinstance(raw, str):
        return None
    s = unicodedata.normalize("NFKC", raw).strip()
    if not s or len(s) > MAX_EMAIL_LEN:
        return None
    if any(_bad_char(ch) for ch in s):
        return None
    if s.count("@") != 1:
        return None
    local, domain = s.split("@")
    if not local or not domain:
        return None
    # U+3002 is a label separator in IDNA (NFKC already turned the
    # full-width and half-width ones into "." / U+3002).
    domain = domain.lower().replace("\u3002", ".")
    if domain.endswith("."):
        domain = domain[:-1]
    labels = domain.split(".")
    if len(labels) < 2:
        return None
    ascii_labels = []
    for label in labels:
        if not label:
            return None
        try:
            label = label.encode("idna").decode("ascii").lower()
        except (UnicodeError, ValueError):
            return None
        if not _LABEL.fullmatch(label):
            return None
        ascii_labels.append(label)
    if ascii_labels[-1].isdigit():
        return None  # an IP address, not a domain
    domain = ".".join(ascii_labels)
    local = local.lower()
    if domain in _GMAIL_DOMAINS:
        local = local.split("+", 1)[0].replace(".", "")
        domain = "gmail.com"
        if not local:
            return None
    address = f"{local}@{domain}"
    if len(address) > MAX_EMAIL_LEN:
        return None
    return address
