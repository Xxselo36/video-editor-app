"""Who a signed-in user is, by e-mail address (closed beta, phase 2,
backend plan §5.1, decision D2).

normalize_email gives the matching key of the beta list
(backend/accounts.py beta_*) and of the owner list (CLEO_OWNER_EMAILS).
The same address typed in another case, with spaces or invisible signs
around it (as_typed), in full-width characters, with Unicode or punycode
in its domain, or as a Gmail variant gives the same key, so the owner's
list and the address a person signs in with meet. Two domains that are two
registrable domains never share a key (IDNA 2008: straße.example is not
strasse.example).

An account's identity is the primary address the Clerk Backend API holds
for it (CLERK_SECRET_KEY) and whether that address is verified. Session
token claims are never trusted for it: a mis-set session-token template
could put user-writable metadata there. Only a verified primary address
can match the owner list or the beta list; an unverified one is still
shown (GET /me).

  lookup(user_id)       the Clerk Backend API: (address, verified); None
                        when it can't say (no key, network, HTTP error)
  resolve(user)         the cached identity while it is younger than
                        CLEO_IDENTITY_TTL_S (6 h; `max_age`: sooner), else
                        lookup() and the answer cached
                        (accounts.set_identity). A failed lookup keeps the
                        cache, even a stale one, and no new lookup for
                        that account for LOOKUP_BACKOFF_S (per process).
                        Without CLERK_SECRET_KEY: the cache only —
                        nothing for an account never seen.
  cached(user_id)       the users row only, never the network: the
                        background paths (length gates, speculative
                        render, cost guard, admin rows)
  owner_emails()        CLEO_OWNER_EMAILS as matching keys (read per call,
                        so a change applies at once; never logged)
  delete_user(user_id)  the account goes at Clerk, and with it the sign-in
                        (known(), ask(): does Clerk have it, or say
                        nothing?); backend/account_deletion.py

Test auth (CLEO_AUTH_TEST, backend/auth.py, refused in production):
`X-Test-User: <id>;email=<address>` signs in with that address as a
verified one; resolve() caches it like a lookup, so the background paths
see it too.

Logs: a failed lookup prints the HTTP status or the exception's class —
never an address, never the account.

Import rule (no cycles): backend.accounts imports this module at module
level, so it imports accounts and auth (which imports accounts) only
inside functions; provider_keys imports nothing of ours.
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from dataclasses import dataclass
from typing import Any

from backend import provider_keys

# RFC 5321's limit for a whole address (forward path without brackets).
MAX_EMAIL_LEN = 254

# Gmail ignores dots in the local part and everything from a "+" on, and
# googlemail.com is the same mailbox.
_GMAIL_DOMAINS = frozenset({"gmail.com", "googlemail.com"})

# A domain label after IDNA: letters, digits, hyphens inside, 1-63 chars.
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


# What stands for an apostrophe where a phone, a word processor or a
# German keyboard wrote it: ’ ‘ ʼ ´. No mailbox has one of these.
_APOSTROPHES = str.maketrans(dict.fromkeys("\u2019\u2018\u02bc\u00b4", "'"))


def as_typed(raw: str) -> str:
    """An address as somebody typed or pasted it, without what isn't theirs:
    in plain characters (NFKC: full-width letters and "＠"), its apostrophe
    an apostrophe, and around it neither white space nor the invisible
    signs that come along when it is copied (Unicode's format characters:
    the direction marks of a contacts app, a zero-width space, a byte order
    mark). Inside they stay, and normalize_email refuses them: joiners
    belong to some scripts, and nobody's address is guessed."""
    s = unicodedata.normalize("NFKC", raw.translate(_APOSTROPHES))
    around = {c for c in s if c.isspace() or unicodedata.category(c) == "Cf"}
    return s.strip("".join(around)) if around else s


def _bad_char(ch: str) -> bool:
    """Whitespace, or a control / format / unassigned / private-use /
    surrogate code point (Unicode category C*): never part of an address
    a person types (zero-width joiners included)."""
    return ch.isspace() or unicodedata.category(ch).startswith("C")


def _label_key(label: str) -> str | None:
    """One domain label as the matching key has it — lower-case ASCII,
    an internationalized label as its A-label — or None when it is no
    host name label.

    IDNA 2008 with the UTS #46 mapping, non-transitional (the `idna`
    package), as registries, browsers and mail servers read a domain
    today: case and width are folded, but "ß" and the final "ς" are
    letters of their own — straße is xn--strae-oqa, a domain apart from
    strasse, which IDNA 2003 (Python's "idna" codec) folded it into. A
    label typed as an A-label ("xn--…") must decode to a valid label and
    be its canonical spelling, so a domain written in punycode and in
    Unicode gives one key. Plain ASCII labels are only lower-cased."""
    import idna  # the backend's dependency (requirements.txt); lazily
    try:
        if not label.isascii():
            label = idna.uts46_remap(label, std3_rules=True)
        if not label.isascii():
            label = idna.alabel(label).decode("ascii")
        else:
            label = label.lower()
            if label.startswith("xn--") and idna.alabel(
                    idna.ulabel(label)).decode("ascii") != label:
                return None
    except (UnicodeError, ValueError, IndexError):  # idna.IDNAError too
        return None
    return label if _LABEL.fullmatch(label) else None


def normalize_email(raw: Any) -> str | None:
    """The matching key of an e-mail address, or None when `raw` is not
    one.

    as_typed; then exactly one "@", nothing empty, no whitespace or
    control characters anywhere, at most MAX_EMAIL_LEN characters (as
    typed and as normalized). The domain loses a trailing dot; every
    label becomes its matching form (_label_key: IDNA 2008, UTS #46
    non-transitional — straße.example and strasse.example stay two
    keys, a punycode and a Unicode spelling of one domain are one)
    and must be a host name label; at least two labels, the last one not
    all digits. The local part is lower-cased; for gmail.com /
    googlemail.com its dots and a "+suffix" are dropped and the domain
    becomes gmail.com. Other domains keep "+" and dots.

    Never logs (the value is an e-mail address)."""
    if not isinstance(raw, str):
        return None
    s = as_typed(raw)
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
    # full-width and half-width ones into "." / U+3002). No lower() on
    # the whole domain: str.lower() makes a word-final capital Σ a final
    # ς, UTS #46 a σ (_label_key folds the case).
    domain = domain.replace("\u3002", ".")
    if domain.endswith("."):
        domain = domain[:-1]
    labels = domain.split(".")
    if len(labels) < 2:
        return None
    ascii_labels = []
    for label in labels:
        key = _label_key(label) if label else None
        if key is None:
            return None
        ascii_labels.append(key)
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


def untagged(key: str) -> str:
    """A matching key without the "+…" in it: with most mail services both
    arrive in one mailbox. A hint for a person to look at, never a match:
    with some they are two people's."""
    local, _, domain = key.partition("@")
    return f"{local.partition('+')[0] or local}@{domain}"


# ── an account's identity ────────────────────────────────────────────

CLERK_API = "https://api.clerk.com/v1"
# What this server calls itself in a request. Never Python's default:
# Cloudflare refuses "Python-urllib" for many services (403, error 1010)
# — Clerk's API, Groq and Resend among them.
USER_AGENT = "cleocuts-backend"
# The Clerk Backend API call: its timeout, and after a failed one no new
# call for that account for LOOKUP_BACKOFF_S (per process) — the cached
# identity serves, and GET /me stays fast while Clerk is down.
LOOKUP_TIMEOUT_S = 5.0
LOOKUP_BACKOFF_S = 60.0
# Deleting may take Clerk longer than reading.
DELETE_TIMEOUT_S = 10.0
# CLEO_IDENTITY_TTL_S: how long a lookup is trusted before resolve()
# asks again.
DEFAULT_TTL_S = 21600.0
# Failed lookups are counted for this long (summary(): the admin
# overview's identity_lookup_failing warning).
_FAILURES_WINDOW_S = 3600.0
# How often resolve(max_age=) asks again before the time is up, per process:
# that is for people who wait to get in, and they can come in crowds.
SOONER_A_MINUTE = 60


@dataclass(frozen=True)
class Identity:
    """An account's primary e-mail address as far as access goes.

    email:      the address (display; also an unverified one), or None
    email_norm: its matching key (normalize_email) — ONLY when verified
    verified:   the Clerk Backend API (or test auth) says it is verified
    source:     "clerk" (looked up now), "cache" (the users row), "test"
                (test auth's header) or "none" (nothing known)
    checked_at: when it was looked up (Unix seconds), None if never"""
    email: str | None
    email_norm: str | None
    verified: bool
    source: str
    checked_at: float | None = None


NO_IDENTITY = Identity(None, None, False, "none")


def _identity(email: Any, verified: Any, source: str,
              checked_at: Any = None) -> Identity:
    address = email.strip() if isinstance(email, str) else ""
    if not address:
        return Identity(None, None, False, source, _seconds(checked_at))
    ok = verified is True
    return Identity(address, normalize_email(address) if ok else None, ok,
                    source, _seconds(checked_at))


def _seconds(value: Any) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def ttl_s() -> float:
    """CLEO_IDENTITY_TTL_S (default 21600 = 6 h; not a number → the
    default, below 0 → 0 = always ask)."""
    raw = os.environ.get("CLEO_IDENTITY_TTL_S", "").strip()
    try:
        value = float(raw) if raw else DEFAULT_TTL_S
    except ValueError:
        return DEFAULT_TTL_S
    if not math.isfinite(value):
        return DEFAULT_TTL_S
    return max(0.0, value)


def _secret_key() -> str:
    return os.environ.get("CLERK_SECRET_KEY", "").strip()


def configured() -> bool:
    """Can verified addresses be read at all: CLERK_SECRET_KEY set (the
    Clerk Backend API), or test auth (its header names one)."""
    from backend import auth
    return bool(_secret_key()) or auth.test_auth_enabled()


def _send(req: urllib.request.Request, timeout: float) -> bytes:
    """The network call (tests replace it with a fake Clerk)."""
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _about(user_id: str, method: str = "GET") -> urllib.request.Request:
    """A call about Clerk account `user_id` (/v1/users/{id})."""
    return urllib.request.Request(
        f"{CLERK_API}/users/{urllib.parse.quote(user_id, safe='')}",
        method=method,
        headers={"Authorization": f"Bearer {_secret_key()}",
                 "Accept": "application/json",
                 "User-Agent": USER_AGENT})


def lookup(user_id: str) -> tuple[str | None, bool] | None:
    """The primary e-mail address of Clerk account `user_id` and whether
    it is verified (its verification status is "verified"), from the
    Clerk Backend API (GET /v1/users/{id}, CLERK_SECRET_KEY, at most
    LOOKUP_TIMEOUT_S); (None, False) for an account without a primary
    address. None when it can't say: no key, a network error or timeout,
    any HTTP error (also 404: a key of another Clerk instance would
    otherwise read as "no address" for everyone), an answer that isn't
    this user. Blocking. Logs the status or the error's class only."""
    if not _secret_key() or not isinstance(user_id, str) or not user_id:
        return None
    try:
        body = _send(_about(user_id), LOOKUP_TIMEOUT_S)
    except urllib.error.HTTPError as e:
        print(f"[identity] Clerk user lookup failed: HTTP {e.code}",
              flush=True)
        if e.code in (401, 403):
            _note_refusal(True)
        return None
    except (urllib.error.URLError, OSError, ValueError) as e:
        print(f"[identity] Clerk user lookup failed: {type(e).__name__}",
              flush=True)
        return None
    try:
        data = json.loads(body or b"{}")
    except ValueError:
        data = None
    if not isinstance(data, dict) or data.get("id") != user_id:
        print("[identity] Clerk user lookup failed: not the user object",
              flush=True)
        return None
    _note_refusal(False)
    return _primary_address(data)


def _primary_address(data: dict[str, Any]) -> tuple[str | None, bool]:
    primary = data.get("primary_email_address_id")
    for entry in data.get("email_addresses") or ():
        if not isinstance(entry, dict) or not primary \
                or entry.get("id") != primary:
            continue
        address = entry.get("email_address")
        verification = entry.get("verification")
        status = (verification.get("status")
                  if isinstance(verification, dict) else None)
        if not isinstance(address, str) or not address.strip():
            return None, False
        return address.strip(), status == "verified"
    return None, False


def _ask(user_id: str, method: str, timeout: float
         ) -> dict[str, Any] | None:
    """What Clerk says about an account; {"deleted": True} also for one it
    doesn't have, as its answer to a deletion is (a 404 in its own words,
    _own_words). {}: nothing about this one (another refusal of its kind).
    None: nobody gets an answer now (no key or one it refuses, no
    connection, too many calls, an outage, no JSON object). Logs the status
    or the error's class only."""
    nothing: dict[str, Any] | None = None
    if not _secret_key():
        why = "no CLERK_SECRET_KEY"
    else:
        try:
            got = json.loads(_send(_about(user_id, method), timeout))
        except urllib.error.HTTPError as e:
            if e.code == 404 and _own_words(e):
                return {"deleted": True}
            why = f"HTTP {e.code}"
            if 400 <= e.code < 500 and e.code not in (401, 403, 429):
                nothing = {}
        except (urllib.error.URLError, OSError, ValueError) as e:
            why = type(e).__name__
        else:
            if isinstance(got, dict) and got.get("id") == user_id:
                return got
            why = "not the user object"
            nothing = {} if isinstance(got, dict) else None
    print(f"[identity] Clerk doesn't answer a {method}: {why}", flush=True)
    return nothing


def _own_words(e: urllib.error.HTTPError) -> bool:
    """Did Clerk itself refuse this? It says so as JSON with "errors"
    (clerk.com/docs/guides/development/errors/backend-api). The error page
    of something on the way says nothing about anybody."""
    try:
        said = json.loads(e.read())
    except Exception:
        return False
    return isinstance(said, dict) and "errors" in said


def ask(user_id: str) -> str:
    """Does Clerk have this account? "there" or "gone"; "unclear": it says
    nothing about this one; "silent": nobody gets an answer now. "gone" is
    also what the key of another Clerk instance hears about every account
    of ours (lost_sign_ins.gone). Blocking."""
    got = _ask(user_id, "GET", LOOKUP_TIMEOUT_S)
    if not got:
        return "silent" if got is None else "unclear"
    return "gone" if got.get("deleted") is True else "there"


def known(user_id: str) -> bool | None:
    """ask(), for whoever only needs to know whether it is there. None when
    Clerk doesn't say."""
    return {"there": True, "gone": False}.get(ask(user_id))


def delete_user(user_id: str) -> bool:
    """Delete an account at Clerk (DELETE /v1/users/{id}): with it go its
    address, its sign-in and its sessions. True once Clerk doesn't have it
    any more, also when somebody deleted it there before; False when Clerk
    didn't say so. Blocking."""
    got = _ask(user_id, "DELETE", DELETE_TIMEOUT_S)
    return got is not None and got.get("deleted") is True


# Failed lookups (per process): the account's last failure (monotonic
# time, the back-off) and the wall times of the last hour's (summary()).
_lock = threading.Lock()
_failed_at: dict[str, float] = {}
_failures: deque[float] = deque()
_sooner: deque[float] = deque()     # _may_ask_sooner's, wall times
# Clerk's refusals (401, 403) in a row since it last named an account, and
# whether it has named one at all.
_REFUSED_AFTER = 2
_refusals = 0
_answered = False


def _note_refusal(refused_: bool) -> None:
    global _refusals, _answered
    with _lock:
        _refusals = _refusals + 1 if refused_ else 0
        _answered = _answered or not refused_


def refused() -> bool:
    """Clerk refuses this server: its last answers were all 401 or 403.
    Not a hiccup (a timeout or a 5xx neither counts nor ends it) but the
    key, or the way we ask. Until it is put right no account that isn't
    known yet gets in, the owner's neither (access.config_problem).

    While nobody has signed in since the start there is no such answer:
    then the hourly look at the key itself tells (provider_keys, never
    waited for)."""
    with _lock:
        if _refusals >= _REFUSED_AFTER or _answered:
            return _refusals >= _REFUSED_AFTER
    return provider_keys.state(provider_keys.CLERK) == "rejected"


def _backing_off(user_id: str, mono: float) -> bool:
    with _lock:
        last = _failed_at.get(user_id)
        return last is not None and mono - last < LOOKUP_BACKOFF_S


def _note_failure(user_id: str, mono: float, now: float) -> None:
    with _lock:
        _failed_at[user_id] = mono
        _failures.append(now)
        while _failures and _failures[0] < now - _FAILURES_WINDOW_S:
            _failures.popleft()
        if len(_failed_at) > 10000:  # forget back-offs that are over
            for uid in [u for u, t in _failed_at.items()
                        if mono - t >= LOOKUP_BACKOFF_S]:
                del _failed_at[uid]


def lookup_failures(now: float | None = None) -> int:
    """Failed lookups of this process in the last hour."""
    now = time.time() if now is None else float(now)
    with _lock:
        return sum(1 for t in _failures if t >= now - _FAILURES_WINDOW_S)


def cached(user_id: str | None) -> Identity:
    """The identity cached on the users row (the last lookup, or test
    auth's address), whatever its age; NO_IDENTITY when nothing is known.
    Never the network: for the paths that run without a request of the
    user (length gates, speculative render, cost guard, admin rows)."""
    if not user_id:
        return NO_IDENTITY
    from backend import accounts
    row = accounts.get_user(user_id)
    if not row:
        return NO_IDENTITY
    if not row.get("email") and row.get("email_checked_at") is None:
        return NO_IDENTITY
    return _identity(row.get("email"), row.get("email_verified"), "cache",
                     row.get("email_checked_at"))


def _test_identity(user: Any, now: float) -> Identity | None:
    """Test auth's `;email=` (backend/auth.py sets email_verified only
    then): a verified address, cached like a lookup."""
    if getattr(user, "email_verified", None) is not True:
        return None
    from backend import auth
    if not auth.test_auth_enabled():
        return None
    ident = _identity(user.email, True, "test", now)
    if ident.email is None:
        return None
    have = cached(user.id)
    if have.email != ident.email or not have.verified:
        from backend import accounts
        accounts.set_identity(user.id, ident.email, True, now=now)
    return ident


def _may_ask_sooner(now: float) -> bool:
    """One of the minute's lookups before their time (SOONER_A_MINUTE); none
    within a minute of a failed one. An account's first lookup doesn't ask
    this."""
    with _lock:
        if _failures and _failures[-1] > now - LOOKUP_BACKOFF_S:
            return False
        while _sooner and _sooner[0] <= now - 60.0:
            _sooner.popleft()
        if len(_sooner) >= SOONER_A_MINUTE:
            return False
        _sooner.append(now)
        return True


def resolve(user: Any, *, network: bool = True, now: float | None = None,
            max_age: float | None = None) -> Identity:
    """The identity of signed-in `user` (backend.auth.User) for an access
    decision: test auth's address; else the cache while it is younger
    than ttl_s(); else — with `network` and CLERK_SECRET_KEY — lookup(),
    its answer cached (accounts.set_identity) and returned; when the
    lookup fails (or this account's last one failed under
    LOOKUP_BACKOFF_S ago) the cache, even a stale one. Without `network`
    or without a key: the cache. `max_age`: an answer this old (seconds)
    is asked for again if it may (_may_ask_sooner), for whoever it keeps
    out. Blocking (the database, maybe Clerk): the threadpool."""
    if user is None or getattr(user, "is_service", False):
        return NO_IDENTITY
    now = time.time() if now is None else float(now)
    test = _test_identity(user, now)
    if test is not None:
        return test
    have = cached(user.id)
    if not network or not _secret_key():
        return have
    age = math.inf if have.checked_at is None else now - have.checked_at
    if age < ttl_s() and (max_age is None or age < max_age
                          or not _may_ask_sooner(now)):
        return have
    mono = time.monotonic()
    if _backing_off(user.id, mono):
        return have
    got = lookup(user.id)
    if got is None:
        _note_failure(user.id, mono, now)
        return have
    email, verified = got
    from backend import accounts
    accounts.set_identity(user.id, email, bool(verified), now=now)
    return _identity(email, bool(verified), "clerk", now)


def can_look_up() -> bool:
    """Is there somebody to ask about addresses (Clerk's key, test auth)?"""
    from backend import auth
    return bool(_secret_key()) or auth.test_auth_enabled()


# ── the owner list ───────────────────────────────────────────────────


def _owner_entries() -> list[str]:
    raw = os.environ.get("CLEO_OWNER_EMAILS", "")
    return [e for e in map(as_typed, raw.split(",")) if e]


def owner_emails() -> frozenset[str]:
    """CLEO_OWNER_EMAILS (comma list) as matching keys; an entry that
    isn't an e-mail address is left out (owner_entries_invalid counts
    it). Read per call: a change applies at once. Never logged."""
    keys = (normalize_email(e) for e in _owner_entries())
    return frozenset(k for k in keys if k)


def owner_entries_invalid() -> int:
    """How many CLEO_OWNER_EMAILS entries aren't e-mail addresses."""
    return sum(1 for e in _owner_entries() if normalize_email(e) is None)


def is_owner_identity(ident: Identity) -> bool:
    """A verified address on the owner list."""
    return (ident.verified and ident.email_norm is not None
            and ident.email_norm in owner_emails())


def summary(now: float | None = None) -> dict[str, Any]:
    """For the admin overview (no address, no key): where identities
    come from ("clerk": CLERK_SECRET_KEY, "test": test auth, "none"),
    whether an owner is listed, this process's failed lookups in the
    last hour."""
    from backend import auth
    source = ("clerk" if _secret_key()
              else "test" if auth.test_auth_enabled() else "none")
    return {"source": source, "owner_configured": bool(owner_emails()),
            "lookup_failures_1h": lookup_failures(now)}


def _reset_for_tests() -> None:
    global _refusals, _answered
    with _lock:
        _failed_at.clear()
        _failures.clear()
        _sooner.clear()
        _refusals = 0
        _answered = False
