"""Our mails: the outbox and the way to the mail service (Resend).

A mail is written into the outbox in the same transaction as what it is
about (enqueue_tx) and sent after it (deliver): at once by whoever queued
it, else by the minute loop (run_due), until the service has taken it. So
no mail is lost because the service, the network or this process stopped,
and no event has two.

Two mails are more than mails: the contract mail and the one after a
change of plan carry the withdrawal notice. When the service has taken one
of them, its order's notice_at is set in the same transaction, and only
then is the plan unlocked (backend/orders.py unlock, plan_change.py
unlock).

What the service answers (resend.com/docs/api-reference/errors) and what
happens then:

    200 with an id                accepted
    no answer, 5xx, 409, 429      again: 20 s, 1, 5, 15, 30 min, then
                                  hourly; "retry-after" if it says so
    401, 403, "API key …", quota  our key, domain or plan: again hourly,
                                  and an ERROR line
    400, 422                      this mail is refused: failed, and a
                                  case for the owner
    48 hours without success      failed, and a case

Those two mails are never given up while their order waits for them
(waited_for): somebody has paid, and nothing starts without them. Refused or
not, they are tried again every hour; the case comes once and is settled
when the mail goes out. What hasn't started after a week is paid back
(orders.GIVE_BACK_S).

A mail about an order that ended before it went out is dropped: what it
would say is no longer so. While its account is being deleted it waits for
that end (or for the refusal: account_deletion._begin).

Taken isn't arrived. What became of the two mails with the notice the loop
asks the service itself, for three days (_follow; GET /emails/{id},
last_event). One that came back is a case for the owner; the plan goes on.
There is no address of ours for the service's messages: one more thing that
everybody could call. Asking takes a key that may read ("Full access"); with
one that may only send, everything else works, and the sale's card in the
dashboard says so (reads).

Every request carries an Idempotency-Key: the service keeps it for 24
hours and sends a repeated mail once (resend.com/docs/dashboard/emails/
idempotency-keys). It is built from the mail's id and its content, so the
same mail has the same key when nobody knows how a try ended (no answer, a
5xx), and a changed one another. "The same response" is what a repeated key
gets; whether that can be a refusal, too, isn't written there. It would stay
one all day, however soon the cause is mended. So after a clear no, when
nothing was sent, the next try has another key (_refused_at).

Nothing is sent and nothing queued while billing is off. Logs say the
mail's kind, its id and a code; never an address, a subject or a text.

Settings: RESEND_API_KEY (with "Full access"), CLEO_MAIL_FROM ("CleoCuts
<hallo@example.com>", of a domain the service has verified).
"""
from __future__ import annotations

import hashlib
import html
import json
import logging
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Iterable

from backend import accounts, billing, contracts, gone_accounts, identity
from backend.auth import User
from backend.meta_row import MetaRow
from backend.operator_data import has_placeholder, operator

API = "https://api.resend.com"
API_URL = f"{API}/emails"
TIMEOUT_S = 10.0
# Longer than a request can take: a mail that was being sent when its
# process died is taken again.
LOCK_S = 60.0
GIVE_UP_S = 48 * 3600.0
_REPEAT_S = (20.0, 60.0, 300.0, 900.0, 1800.0)
_HOURLY_S = 3600.0
# How many mails one run of the loop sends.
_PER_RUN = 20
# "In a moment" is no longer true of a mail after this long, nor of one that
# isn't tried again before.
_SOON_S = 600.0

KINDS = ("order_received", "contract", "plan_change", "cancellation",
         "withdrawal", "account_deleted", "not_started", "owner_notice")
# These carry the withdrawal notice: the order may be unlocked once the
# service has taken them.
NOTICE_KINDS = frozenset({"contract", "plan_change"})
# These are void without our name and address in them.
_NEED_OPERATOR = NOTICE_KINDS | {"order_received"}


class MailRefused(ValueError):
    """enqueue_tx won't take this mail (the message is a code, never
    content)."""


@dataclass(frozen=True)
class Mail:
    """A mail as it was written: one subject line, the same text plain and
    as HTML, and the files it carries (name, content)."""
    subject: str
    text: str
    html: str = ""
    attachments: tuple[tuple[str, bytes], ...] = ()


def configured() -> bool:
    """Can mails be sent? Nothing is sold otherwise (orders.sale_problem):
    a plan may only start once its contract mail is out."""
    return bool(_key() and _from())


def _key() -> str:
    return os.environ.get("RESEND_API_KEY", "").strip()


def _from() -> str:
    """CLEO_MAIL_FROM, or "" when it isn't "Name <address>" or an
    address: the service would refuse every single mail for it."""
    raw = " ".join(identity.as_typed(
        os.environ.get("CLEO_MAIL_FROM", "")).split())
    if not raw.endswith(">"):
        return address(raw) or ""
    name, _, bare = raw[:-1].rpartition("<")
    sender = address(bare)
    return f"{name}<{sender}>" if sender else ""


# ── addresses and typed text ─────────────────────────────────────────

# What an address may not hold here: "a <b@example.com>" or "a,b@…" would
# name somebody else to the service. Everything else is a letter like any
# other there (RFC 5322 atext), an apostrophe too: whoever has a valid
# address can order, cancel and withdraw with it.
_ADDRESS_BAD = re.compile(r"[<>()\[\]\\,;:\"\s]")


def address(raw: Any) -> str | None:
    """`raw` as the address a mail goes to: identity.as_typed, its domain in
    ASCII; None when it isn't one. For comparing addresses use
    identity.normalize_email."""
    key = identity.normalize_email(raw)
    if key is None:
        return None
    local = identity.as_typed(raw).split("@")[0]
    if _ADDRESS_BAD.search(local):
        return None
    out = f"{local}@{key.split('@')[1]}"
    return out if len(out) <= identity.MAX_EMAIL_LEN else None


_DOT_WORD = re.compile(r"\.(?=[^\W\d_])")


def quoted(text: str) -> str:
    """Something a person typed, as a mail or a PDF may repeat it: one
    line, and no mail program makes a link of it ("shop.example" →
    "shop. example"). Anybody can type a stranger's address into the
    public forms; what the stranger then gets must not advertise
    anything. Escaping for HTML is as_html's job."""
    line = " ".join(text.split())
    return _DOT_WORD.sub(". ", line.replace("://", ": //"))


# ── one text, three shapes ───────────────────────────────────────────
# Blocks: ("h1" | "h2" | "p" | "li", text), ("row", label, text), ("link",
# text, address) and ("break",): a new page, in a mail nothing.
# contract_pdf.render takes the same ones.

Block = tuple[str, ...]


def as_text(blocks: Iterable[Block]) -> str:
    """Blocks as plain text."""
    out: list[str] = []
    before = ""
    for kind, *parts in blocks:
        if kind == "break":
            continue
        line = {"li": lambda: f"- {parts[0]}",
                "row": lambda: f"{parts[0]}: {parts[1]}",
                "link": lambda: f"{parts[0]}: {parts[1]}",
                }.get(kind, lambda: parts[0])()
        if out and not (kind == before and kind in ("li", "row")):
            out.append("")
        out.append(line)
        before = kind
    return "\n".join(out) + "\n"


# Written into every element: mail programs drop style sheets.
_STYLES = {
    "h1": "font-size:20px;line-height:1.3;margin:28px 0 12px",
    "h2": "font-size:17px;line-height:1.3;margin:28px 0 10px",
    "p": "margin:0 0 14px", "li": "margin:0 0 10px;padding-left:18px;"
                                  "text-indent:-18px",
    "row": "margin:0 0 12px", "link": "margin:20px 0"}
_LABEL = "color:#5f5b6b;font-size:14px"
_BUTTON = ("display:inline-block;background:#7c3aed;color:#ffffff;"
           "text-decoration:none;font-weight:bold;padding:12px 20px;"
           "border-radius:10px")


def as_html(blocks: Iterable[Block], lang: str = "de") -> str:
    """Blocks as a plain HTML mail for any screen: no pictures, no scripts,
    no tracking, one column. Everything is escaped here and nowhere
    else."""
    out = []
    for kind, *parts in blocks:
        if kind == "break":
            continue
        text = [html.escape(p).replace("\n", "<br>") for p in parts]
        body = {"li": lambda: f"&bull;&nbsp; {text[0]}",
                "row": lambda: f'<span style="{_LABEL}">{text[0]}</span><br>'
                               f"{text[1]}",
                "link": lambda: f'<a href="{text[1]}" style="{_BUTTON}">'
                                f"{text[0]}</a>",
                }.get(kind, lambda: text[0])()
        tag = kind if kind in ("h1", "h2") else "p"
        out.append(f'<{tag} style="{_STYLES[kind]}">{body}</{tag}>')
    return (f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width">'
            '<meta name="color-scheme" content="light"></head>'
            '<body style="margin:0;background:#ffffff"><div style="'
            "font-family:-apple-system,'Segoe UI',Roboto,Arial,sans-serif;"
            "font-size:16px;line-height:1.5;color:#1a1a1a;max-width:600px;"
            'margin:0 auto;padding:20px 16px;overflow-wrap:break-word">'
            + "".join(out) + "</div></body></html>")


# ── the outbox ───────────────────────────────────────────────────────


def enqueue_tx(conn: Any, kind: str, to: str, mail: Mail, *, key: str,
               user_id: str | None = None, order_id: str | None = None,
               declaration_id: str | None = None) -> dict[str, Any]:
    """Queue a mail in the caller's transaction, or find the one this event
    has already (`key`, e.g. "contract:<order id>"). Its row; send it with
    deliver(row["id"]) after the transaction, the loop does it otherwise.

    MailRefused, before anything is written: "address"; and, with a live
    key, "placeholder": an order's mail without our name and address is no
    contract confirmation. A receipt for a cancellation or a withdrawal is
    never refused for that."""
    if kind not in KINDS:
        raise MailRefused("kind")
    to_addr = address(to)
    if to_addr is None:
        raise MailRefused("address")
    subject = " ".join(mail.subject.split())
    if (kind in _NEED_OPERATOR and not accounts.test_mode()
            and has_placeholder("\n".join((subject, mail.text, mail.html)))):
        raise MailRefused("placeholder")
    files = [contracts.document_put(content, name, conn=conn)
             for name, content in mail.attachments]
    row, _ = contracts.mail_add_tx(conn, {
        "kind": kind, "dedupe_key": key, "to_addr": to_addr,
        "subject": subject, "body_text": mail.text, "body_html": mail.html,
        "attachments": files, "user_id": user_id, "order_id": order_id,
        "declaration_id": declaration_id})
    return row


def deliver(mail_id: str) -> str:
    """Send a queued mail now. What it is afterwards: "accepted", "queued"
    (it will be tried again), "sending" (somebody else is at it),
    "dropped" or "failed". Never raises for what the service says. In a page
    that has no time left for it (billing.in_a_hurry) it stays queued: the
    loop sends it within a minute."""
    now = time.time()
    if (not billing.enabled() or not configured()
            or not billing.patience(TIMEOUT_S)):
        return _state(mail_id)
    mail = contracts.mail_claim(mail_id, now, LOCK_S)
    if mail is None:
        return _state(mail_id)
    if mail["kind"] in _NEED_OPERATOR:
        order = contracts.order_get(mail["order_id"])
        if order is not None and order["state"] == "closed":
            contracts.mail_move(mail_id, "sending", "dropped", next_at=None,
                                locked_until=None)
            contracts.cases_settled("mail_failed", order_id=order["id"],
                                    mail_id=mail_id)
            return "dropped"
        if order is not None and gone_accounts.get(order["user_id"]):
            contracts.mail_move(mail_id, "sending", "queued",
                                next_at=now + 60.0, locked_until=None)
            return "queued"
    answer = _post(mail)
    now = time.time()
    if answer.verdict == "accepted":
        _accepted(mail, answer.detail, now)
        return "accepted"
    refused = answer.verdict == "refused"
    if refused or now - mail["created_at"] >= GIVE_UP_S:
        if not waited_for(mail):
            contracts.mail_move(mail_id, "sending", "failed", next_at=None,
                                locked_until=None,
                                last_error=_why(mail, answer))
            if not _missed_by_nobody(mail):
                _case(mail, answer.detail, f"{mail_id}:{mail['tries']}")
            _error(f"{mail['kind']} {mail_id} given up: {answer.detail}")
            return "failed"
        # On the list once, however often it fails: as this (in the place of
        # "Bestellt", which failed before it), or already as the order that
        # doesn't start (orders.late_case).
        contracts.cases_settled("mail_failed", order_id=mail["order_id"],
                                kind="order_received")
        if (contracts.case_get("not_unlocked", mail["order_id"]) is None
                and _case(mail, answer.detail, mail_id)):
            _error(f"{mail['kind']} {mail_id} doesn't get out: "
                   f"{answer.detail}, tried every hour")
    wait = (_HOURLY_S if refused or answer.verdict == "setup"
            else max(answer.retry_after, _repeat_after(mail["tries"])))
    contracts.mail_move(mail_id, "sending", "queued", next_at=now + wait,
                        locked_until=None, last_error=_why(mail, answer))
    if answer.verdict == "setup":
        _error(f"the mail service refuses our key, domain or plan "
               f"({answer.detail}): nothing is sent", every_s=600.0)
    else:
        print(f"[mail] {mail['kind']} {mail_id} not sent yet: "
              f"{answer.detail}, again in {wait:.0f} s", flush=True)
    return "queued"


_REFUSED = re.compile(r"; refused at try (\d+)$")


def _why(mail: dict[str, Any], answer: _Answer) -> str:
    """What a mail that isn't out notes as last_error: how this try ended,
    and which one was the last that was refused for sure."""
    at = mail["tries"] if answer.clear else _refused_at(mail)
    return answer.detail + (f"; refused at try {at}" if at else "")


def _refused_at(mail: dict[str, Any]) -> int:
    """The last try of this mail that ended with a clear no; 0: none."""
    said = _REFUSED.search(mail["last_error"] or "")
    return int(said[1]) if said else 0


def waited_for(mail: dict[str, Any]) -> bool:
    """Does an order wait for this mail? A plan that is paid starts only with
    it, and the time to withdraw a smaller one begins with it: until its
    customer has the contract, or the order is over."""
    order = (contracts.order_get(mail["order_id"])
             if mail["kind"] in NOTICE_KINDS else None)
    return (order is not None and order["notice_at"] is None
            and order["state"] != "closed")


def _missed_by_nobody(mail: dict[str, Any]) -> bool:
    """May a mail fail without a word to the owner? A notice about the list
    (it would only make the next one); what the account says as well, about
    money that comes back by itself; a contract the customer has saved as a
    file."""
    if mail["kind"] in NOTICE_KINDS:
        order = contracts.order_get(mail["order_id"])
        return order is not None and order["notice_how"] == "pdf"
    return mail["kind"] in ("owner_notice", "not_started")


def coming(mail: dict[str, Any], now: float) -> bool:
    """Will a mail that isn't out yet be out in a moment, as far as anybody
    can say? Else the page offers the contract as a file."""
    return (mail["state"] in ("queued", "sending")
            and now - mail["created_at"] < _SOON_S
            and (mail["next_at"] or now) - now <= _SOON_S)


def _case(mail: dict[str, Any], why: str, key: str) -> bool:
    return contracts.case_add(
        "mail_failed", key=key, user_id=mail["user_id"],
        order_id=mail["order_id"],
        numbers={"kind": mail["kind"], "mail_id": mail["id"], "why": why,
                 "declaration_id": mail["declaration_id"]})


def retry(mail_id: str) -> str:
    """The owner's button: once more, now. The new state. A contract goes to
    the address its account has by then: the old one may be why it came back,
    or why nobody takes it."""
    mail = contracts.mail_get(mail_id)
    to = {}
    if mail is not None and mail["kind"] in NOTICE_KINDS and mail[
            "state"] in _AGAIN:
        to = {"to_addr": _address_now(mail)}
    contracts.mail_move(mail_id, _AGAIN if to else "failed", "queued",
                        next_at=time.time(), **to)
    return deliver(mail_id)


# What retry() sends anew; "queued": it is tried every hour (waited_for).
_AGAIN = ("queued", "failed", "returned")


def _address_now(mail: dict[str, Any]) -> str:
    """The verified address of the mail's account, else the mail's own.
    Is it still the one the mail came back from, the service holds back
    whatever goes there (its suppression list): taken off it, because
    somebody says that it works again."""
    # (Not of one that is gone: to ask would make its row anew.)
    ident = (identity.resolve(User(id=mail["user_id"]), max_age=0.0)
             if mail["user_id"] and not accounts.is_going(mail["user_id"])
             else identity.NO_IDENTITY)
    now = address(ident.email) if ident.verified else None
    if now is not None and now != mail["to_addr"]:
        return now
    if mail["state"] == "returned":
        _ask("DELETE", "/suppressions/"
             + urllib.parse.quote(mail["to_addr"], safe=""))
    return mail["to_addr"]


def _state(mail_id: str) -> str:
    row = contracts.mail_get(mail_id)
    return row["state"] if row else "failed"


def _repeat_after(tries: int) -> float:
    """`tries`: how often it was tried so far (1 after the first)."""
    return (_REPEAT_S[tries - 1] if 0 < tries <= len(_REPEAT_S)
            else _HOURLY_S)


def _accepted(mail: dict[str, Any], provider_id: str, now: float) -> None:
    """The service has it. For the two mails with the notice, in the same
    transaction: the customer has the contract now; then unlock."""
    def _do(conn: Any) -> None:
        # From any state: that it was taken is a fact, also when another
        # worker took the mail over meanwhile.
        contracts.mail_move(
            mail["id"], ("queued", "sending", "failed"), "accepted",
            conn=conn, accepted_at=now, provider_id=provider_id[:100],
            next_at=(now + _FIRST_ASK_S if mail["kind"] in NOTICE_KINDS
                     else None), locked_until=None, last_error=None)
        if mail["kind"] in NOTICE_KINDS and mail["order_id"]:
            contracts.notice_tx(conn, mail["order_id"], now, "mail")
            contracts.mails_settled(mail["order_id"], conn)
        else:
            contracts.cases_settled("mail_failed", conn=conn,
                                    order_id=mail["order_id"],
                                    mail_id=mail["id"])
    accounts._tx(_do)
    if mail["kind"] in NOTICE_KINDS and mail["order_id"]:
        unlock(mail["order_id"])


def unlock(order_id: str) -> None:
    """The customer has the contract (mail taken, or PDF downloaded): start
    what was ordered. Fails quietly; the loop unlocks as well."""
    from backend import orders, plan_change
    order = contracts.order_get(order_id)
    if order is None:
        return
    part = orders if order["kind"] == "new" else plan_change
    billing._guarded("unlock", lambda: part.unlock(order_id))


def run_due(now: float, until: float) -> int:
    """The minute loop: send what is due, until time.monotonic() reaches
    `until` or the service is down (three in a row not taken), then ask what
    became of the contracts it took. How many were taken."""
    # What somebody paid for waits for its mail, so those go first.
    due = contracts.mails_due(now, _PER_RUN, tuple(sorted(NOTICE_KINDS)))
    due += contracts.mails_due(now, _PER_RUN - len(due), tuple(
        k for k in KINDS if k not in NOTICE_KINDS))
    if due and not configured():
        _error("mails are waiting, but RESEND_API_KEY or CLEO_MAIL_FROM is "
               "missing or wrong", every_s=600.0)
        return 0
    taken = refused = 0
    for mail in due:
        if time.monotonic() >= until or refused >= 3:
            break
        if deliver(mail["id"]) == "accepted":
            taken, refused = taken + 1, 0
        else:
            refused += 1
    if configured() and not refused:
        _follow(now, until)
    return taken


# ── what became of it ────────────────────────────────────────────────

# The service's last word on a mail (resend.com/docs/dashboard/emails/
# manage-emails): it is there; or it isn't, or its reader called it spam,
# and then the service sends nothing more to that address. Anything else
# isn't the last word: it tries for 14 hours.
_ARRIVED = frozenset({"delivered", "opened", "clicked"})
_CAME_BACK = frozenset({"bounced", "complained", "failed", "suppressed"})
# A mailbox that doesn't exist says so at once.
_FIRST_ASK_S = 600.0
_FOLLOW_S = 3 * 86400.0
# How much of the loop's round this may take: orders wait behind it.
_ASKING_S = 10.0


def _follow(now: float, until: float) -> None:
    """Ask the service what became of the contract mails it took: every hour
    until one is there or came back, for three days at most; and once more
    when they are over, because a complaint comes after the delivery."""
    until = min(until, time.monotonic() + _ASKING_S)
    _look_at_key(now)
    for mail in contracts.mails_to_follow(now, _PER_RUN) if reads() else ():
        if time.monotonic() >= until:
            return
        got = _ask("GET", f"/emails/{urllib.parse.quote(mail['provider_id'])}")
        event = str((got or {}).get("last_event") or "")
        end = mail["accepted_at"] + _FOLLOW_S
        if event in _CAME_BACK:
            _came_back(mail, event)
            continue
        # {}: it doesn't know this mail (another account's key since then).
        contracts.mail_note(
            mail["id"], where={"state": "accepted"},
            next_at=None if now >= end or got == {} else end
            if event in _ARRIVED else min(now + _HOURLY_S, end))
        if got is None:
            return              # nobody else gets an answer now either


def _came_back(mail: dict[str, Any], event: str) -> None:
    """The customer hasn't got the contract; or called it spam, and won't
    get our next mails. What was paid for goes on; the owner has to reach
    them another way. (Not once the contract is over: contracts.end_tx.)"""
    def _do(conn: Any) -> bool:
        if contracts.mail_move(mail["id"], "accepted", "returned", conn=conn,
                               next_at=None, last_error=event) is None:
            return False
        order = contracts.order_get(mail["order_id"], conn)
        contract = contracts.contract_get(
            (order or {}).get("subscription_id"), conn)
        return (order is not None and order["state"] != "closed"
                and (contract is None or contract["ended_at"] is None)
                and order["test_mode"] == accounts.test_mode()
                and contracts.case_add(
                    "mail_failed", key=f"{mail['id']}:{mail['tries']}",
                    user_id=mail["user_id"], order_id=mail["order_id"],
                    numbers={"kind": mail["kind"], "mail_id": mail["id"],
                             "why": "complained" if event == "complained"
                             else "bounced"}, conn=conn))
    if accounts._tx(_do):
        _error(f"{mail['kind']} {mail['id']} came back: {event}")


# What our key may do, as the service last said: {reads, asked_at}.
_rights = MetaRow(lambda: "mail_key:" + hashlib.sha256(
    _key().encode()).hexdigest()[:16] if _key() else None)


def reads() -> bool:
    """May our key ask about mails? Yes, until the service has said that it
    is "restricted to only send emails"."""
    return _rights.read().get("reads") is not False


def _look_at_key(now: float) -> None:
    """Once a day, and every hour while it may only send: the owner is told
    before the first contract goes out, and soon that it is right."""
    known = _rights.read()
    every = _HOURLY_S if known.get("reads") is False else 86400.0
    if now - (known.get("asked_at") or 0.0) >= every:
        got = _ask("GET", "/domains?limit=1")
        _rights.write(asked_at=now, **({} if got is None else
                                       {"reads": True}))


def _ask(method: str, path: str) -> dict[str, Any] | None:
    """The service's answer, {} when it knows nothing about that; None when
    it doesn't say. A key that may only send is noted (reads). Fails quietly:
    nothing here holds up a mail."""
    req = urllib.request.Request(API + path, method=method, headers={
        "Authorization": f"Bearer {_key()}", "Accept": "application/json",
        "User-Agent": identity.USER_AGENT})
    try:
        got = json.loads(_send(req, TIMEOUT_S))
        return got if isinstance(got, dict) else None
    except urllib.error.HTTPError as e:
        refusal = _refusal(e)
        if refusal.detail == "401:restricted_api_key":
            _rights.write(reads=False, asked_at=time.time())
        return {} if e.code in (404, 422) else None
    except Exception:           # no connection, timed out, no JSON
        return None


# ── the service ──────────────────────────────────────────────────────


@dataclass(frozen=True)
class _Answer:
    verdict: str            # accepted / later / setup / refused
    detail: str             # the service's id of the mail, or a code
    retry_after: float = 0.0
    clear: bool = False     # a no: the mail wasn't sent, for sure


def _payload(mail: dict[str, Any]) -> bytes:
    """The request's body (resend.com/docs/api-reference/emails/
    send-email). The same for every repeat of a mail, as long as the
    settings stay."""
    body: dict[str, Any] = {
        "from": _from(), "to": [mail["to_addr"]], "subject": mail["subject"],
        "text": mail["body_text"]}
    if mail["body_html"]:
        body["html"] = mail["body_html"]
    reply_to = address(operator().email)
    if reply_to:
        body["reply_to"] = reply_to
    files = [contracts.document_get(d) for d in mail["attachments"] or []]
    if files:
        body["attachments"] = [{"filename": f["filename"],
                                "content": f["content_b64"]}
                               for f in files if f]
    return json.dumps(body, ensure_ascii=False, sort_keys=True).encode()


def _post(mail: dict[str, Any]) -> _Answer:
    data, refused = _payload(mail), _refused_at(mail)
    req = urllib.request.Request(API_URL, data=data, method="POST", headers={
        "Authorization": f"Bearer {_key()}",
        "Content-Type": "application/json",
        "User-Agent": identity.USER_AGENT,
        "Idempotency-Key":
            f"{mail['id']}-{hashlib.sha256(data).hexdigest()[:16]}"
            # Taken before and sent back: a new mail, not a repeat.
            + (f"-{mail['accepted_at']:.0f}" if mail["accepted_at"]
               else "") + (f"-r{refused}" if refused else "")})
    try:
        got = json.loads(_send(req, billing.patience(TIMEOUT_S)))
    except urllib.error.HTTPError as e:
        return _refusal(e)
    except Exception as e:       # no connection, timed out, no JSON
        return _Answer("later", f"no_answer:{type(e).__name__}")
    mail_id = got.get("id") if isinstance(got, dict) else None
    return (_Answer("accepted", str(mail_id)) if mail_id
            else _Answer("later", "no_id"))


def _refusal(e: urllib.error.HTTPError) -> _Answer:
    """What a refusal means. The code is the service's own name for it; its
    message isn't kept (it can quote the address)."""
    try:
        body = json.loads(e.read())
    except Exception:
        body = {}
    body = body if isinstance(body, dict) else {}
    name = re.sub(r"[^a-z0-9_]", "", str(body.get("name") or "").lower())[:40]
    detail = f"{e.code}:{name or 'unknown'}"
    # (408, 409: the request, or the one before it, may still be at work.)
    clear = 400 <= e.code < 500 and e.code not in (408, 409)
    if (e.code in (401, 403) or name.endswith("quota_exceeded")
            or "api key" in str(body.get("message")).lower()):
        return _Answer("setup", detail, clear=clear)
    if e.code in (408, 409, 429) or e.code >= 500:
        try:
            wait = min(float((e.headers or {}).get("retry-after") or 0),
                       _HOURLY_S)
        except ValueError:
            wait = 0.0
        return _Answer("later", detail, max(0.0, wait), clear)
    return _Answer("refused", detail, clear=clear)


def _send(req: urllib.request.Request, timeout: float) -> bytes:
    """The network call (tests replace it with a fake mail service)."""
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


_said: dict[str, float] = {}


def _error(line: str, every_s: float = 0.0) -> None:
    """One ERROR line; the same one at most every `every_s` seconds."""
    now = time.monotonic()
    if every_s and now - _said.get(line, float("-inf")) < every_s:
        return
    _said[line] = now
    print(f"[mail] {line}", flush=True)
    logging.getLogger("backend.mailer").error(f"[mail] {line}")


def _reset_for_tests() -> None:
    _said.clear()
    _rights.forget()
