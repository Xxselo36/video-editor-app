"""Phase 2 identity (backend/identity.py, backend plan §5.1, D2): the
Clerk Backend API's primary address and its verification, cached on the
users row for CLEO_IDENTITY_TTL_S, a failed lookup keeping the cache and
backing off, the background paths reading the cache only, test auth's
`email=` as a verified address, and no address in any log line.
Placeholder addresses only."""
from __future__ import annotations

import http.server
import io
import json
import pathlib
import socket
import threading
import time
import urllib.error
import urllib.parse

import pytest

from backend import access, accounts, billing, identity
from backend.auth import User
from conftest import clerk_error

T0 = 1_790_000_000.0          # 2026-09-21 14:13:20 UTC
ADDR = "person@example.com"


def _clerk_user(user_id: str, address: str | None = ADDR,
                status: str = "verified", primary: bool = True) -> dict:
    """A user object as GET /v1/users/{id} returns it (the fields read)."""
    emails = []
    if address is not None:
        emails = [{"id": "idn_other", "email_address": "other@example.com",
                   "verification": {"status": "verified"}},
                  {"id": "idn_1", "email_address": address,
                   "verification": {"status": status}}]
    return {"object": "user", "id": user_id,
            "primary_email_address_id": "idn_1" if primary else None,
            "email_addresses": emails}


class FakeClerkHTTP:
    """Stands in for the network under identity.lookup (its _send): the
    request building runs for real. `answer`: a dict (JSON), bytes, or an
    exception to raise."""

    def __init__(self):
        self.answer = None
        self.calls: list[tuple[str, dict, float]] = []

    def __call__(self, req, timeout):
        self.calls.append((req.full_url,
                           {k.lower(): v for k, v in req.header_items()},
                           timeout))
        if isinstance(self.answer, BaseException):
            raise self.answer
        if isinstance(self.answer, bytes):
            return self.answer
        return json.dumps(self.answer).encode()


@pytest.fixture
def clerk_http(monkeypatch):
    fake = FakeClerkHTTP()
    monkeypatch.setenv("CLERK_SECRET_KEY", "clerk-test-key")
    monkeypatch.setattr(identity, "_send", fake)
    return fake


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "https://api.clerk.com/v1/users/x", code, "error", {},
        io.BytesIO(json.dumps({"errors": [{"message": ADDR}]}).encode()))


# ── lookup: the Clerk Backend API ────────────────────────────────────


def test_lookup_reads_the_primary_address_and_its_verification(clerk_http):
    clerk_http.answer = _clerk_user("user_a b")
    assert identity.lookup("user_a b") == (ADDR, True)
    url, headers, timeout = clerk_http.calls[-1]
    assert url == ("https://api.clerk.com/v1/users/"
                   + urllib.parse.quote("user_a b", safe=""))
    assert headers["authorization"] == "Bearer clerk-test-key"
    assert timeout == identity.LOOKUP_TIMEOUT_S == 5.0
    clerk_http.answer = _clerk_user("user_a", status="unverified")
    assert identity.lookup("user_a") == (ADDR, False)
    clerk_http.answer = _clerk_user("user_a", primary=False)
    assert identity.lookup("user_a") == (None, False)
    clerk_http.answer = _clerk_user("user_a", address=None)
    assert identity.lookup("user_a") == (None, False)


@pytest.mark.parametrize("answer", [
    _http_error(404), _http_error(401), _http_error(503),
    urllib.error.URLError("connection refused"), socket.timeout("timed out"),
    TimeoutError("timed out"), b"not json", {"object": "user", "id": "other"},
    ["not", "an", "object"]])
def test_a_lookup_that_cant_say_is_none_and_logs_no_address(
        clerk_http, capsys, answer):
    clerk_http.answer = answer
    assert identity.lookup("user_a") is None
    out = capsys.readouterr().out
    assert "[identity] Clerk user lookup failed" in out
    assert "@" not in out and "user_a" not in out


def test_two_refusals_in_a_row_mean_clerk_refuses_the_server(clerk_http):
    """refused(): 401 or 403, twice with no answer in between. A hiccup
    (5xx, a timeout) neither counts nor ends it; an answer ends it."""
    def asked(answer):
        clerk_http.answer = answer
        identity.lookup("user_a")
        return identity.refused()
    assert identity.refused() is False
    assert asked(_http_error(401)) is False      # once can be a moment
    assert asked(_http_error(503)) is False
    assert asked(_http_error(403)) is True
    assert asked(TimeoutError("timed out")) is True
    assert asked(_clerk_user("user_a")) is False
    assert asked(_http_error(401)) is False
    for hiccup in (_http_error(503), _http_error(404), _http_error(500)):
        assert asked(hiccup) is False


class _CloudflareLike(http.server.BaseHTTPRequestHandler):
    """Answers as the network in front of Clerk's API does: a client that
    calls itself Python-urllib is refused (403, error 1010), whatever its
    key; anybody else gets the user, or has it deleted."""

    def do_GET(self, deleted: bool = False):
        refused = "python-urllib" in self.headers.get("User-Agent", "").lower()
        user_id = urllib.parse.unquote(self.path.rsplit("/", 1)[-1])
        body = (b'{"error_code":1010}' if refused else json.dumps(
            {"object": "user", "id": user_id, "deleted": True} if deleted
            else _clerk_user(user_id)).encode())
        self.send_response(403 if refused else 200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_DELETE(self):
        self.do_GET(deleted=True)

    def log_message(self, *args):
        pass


def test_the_real_request_is_not_refused_for_its_client_name(monkeypatch):
    """Over a real connection: Clerk's API refuses Python's default
    client name, so no address was ever read and nobody had access."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0),
                                             _CloudflareLike)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setenv("CLERK_SECRET_KEY", "clerk-test-key")
        monkeypatch.setenv("no_proxy", "127.0.0.1")
        monkeypatch.setattr(identity, "CLERK_API",
                            f"http://127.0.0.1:{server.server_port}/v1")
        assert identity.lookup("user_a") == (ADDR, True)
        assert identity.known("user_a") is True
        assert identity.delete_user("user_a")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)


def test_every_request_of_the_server_names_its_client():
    """No module of the server sends a request under Python's default
    name. (r2_setup.py is run by hand; Cloudflare's own API takes it.)"""
    here = pathlib.Path(identity.__file__).parent
    asks = {p.name for p in here.glob("*.py")
            if "urllib.request.Request(" in p.read_text()}
    assert {"billing.py", "identity.py", "provider_keys.py"} <= asks
    assert [name for name in sorted(asks - {"r2_setup.py"})
            if '"User-Agent"' not in (here / name).read_text()] == []


def test_without_a_key_nothing_is_asked(clerk_http, monkeypatch):
    monkeypatch.delenv("CLERK_SECRET_KEY")
    clerk_http.answer = _clerk_user("user_a")
    assert identity.lookup("user_a") is None
    assert identity.known("user_a") is None
    assert not identity.delete_user("user_a")
    assert clerk_http.calls == []


@pytest.mark.parametrize("answer, known", [
    ({"object": "user", "id": "user_a"}, True),
    ({"object": "user", "id": "user_b"}, None),
    ({}, None), ([], None),
    (clerk_error(404), False),
    # Something on the way has no such page: that isn't Clerk's word.
    (clerk_error(404, b"<html>404</html>"), None),
    (clerk_error(404, b'{"message": "no route"}'), None),
    (clerk_error(400), None), (clerk_error(503), None)], ids=repr)
def test_whether_clerk_has_an_account(clerk_http, capsys, answer, known):
    clerk_http.answer = answer
    assert identity.known("user_a") is known
    said = capsys.readouterr().out
    assert ("Clerk doesn't answer a GET" in said) is (known is None)
    assert "user_a" not in said and "@" not in said


def test_the_account_a_deletion_asks_for(clerk_http):
    """The id is part of the address, so it is quoted; the rest is in
    test_account_deletion.py."""
    clerk_http.answer = {"object": "user", "id": "user_a/b", "deleted": True}
    assert identity.delete_user("user_a/b")
    url, _, timeout = clerk_http.calls[-1]
    assert url == "https://api.clerk.com/v1/users/user_a%2Fb"
    assert timeout == identity.DELETE_TIMEOUT_S


# ── resolve: the cache, the TTL, the back-off ────────────────────────


def test_a_verified_address_is_looked_up_once_then_cached(fake_clerk):
    fake_clerk.set("user_a", "Person@Example.com")
    user = User(id="user_a")
    got = identity.resolve(user, now=T0)
    assert (got.email, got.email_norm, got.verified, got.source) == (
        "Person@Example.com", ADDR, True, "clerk")
    row = accounts.get_user("user_a")
    assert row["email"] == "Person@Example.com" and row["email_verified"]
    assert row["email_checked_at"] == pytest.approx(T0)
    again = identity.resolve(user, now=T0 + 3600)
    assert (again.email_norm, again.source) == (ADDR, "cache")
    assert fake_clerk.calls == ["user_a"]


def test_an_unverified_address_is_shown_but_never_matches(
        fake_clerk, owner_email, beta_add):
    now = time.time()
    fake_clerk.set("user_b", owner_email, verified=False)
    got = identity.resolve(User(id="user_b"), now=now)
    assert (got.email, got.email_norm, got.verified) == (owner_email, None,
                                                         False)
    assert not identity.is_owner_identity(got)
    assert accounts.entitlement("user_b", now=now) is None
    # an active grant of that address isn't reached by it either
    beta_add(ADDR, now=now - 60, activated_at=now - 60, user_id="user_x")
    fake_clerk.set("user_a", ADDR, verified=False)
    identity.resolve(User(id="user_a"), now=now)
    assert accounts.entitlement("user_x", now=now) is None   # no identity
    assert accounts.entitlement("user_a", now=now) is None


def test_the_ttl_decides_when_clerk_is_asked_again(fake_clerk, monkeypatch):
    monkeypatch.setenv("CLEO_IDENTITY_TTL_S", "600")
    fake_clerk.set("user_a", ADDR)
    user = User(id="user_a")
    identity.resolve(user, now=T0)
    identity.resolve(user, now=T0 + 599)
    assert fake_clerk.calls == ["user_a"]
    # changed in Clerk meanwhile: picked up once the cache is stale
    fake_clerk.set("user_a", "new@example.com")
    got = identity.resolve(user, now=T0 + 600)
    assert (got.email_norm, got.source) == ("new@example.com", "clerk")
    assert fake_clerk.calls == ["user_a", "user_a"]
    # 0: asked every time; nonsense: the default (6 h)
    monkeypatch.setenv("CLEO_IDENTITY_TTL_S", "0")
    identity.resolve(user, now=T0 + 601)
    assert len(fake_clerk.calls) == 3
    for raw, want in (("", 21600.0), ("lots", 21600.0), ("nan", 21600.0),
                      ("-5", 0.0), ("90", 90.0)):
        monkeypatch.setenv("CLEO_IDENTITY_TTL_S", raw)
        assert identity.ttl_s() == want


def test_a_failed_lookup_keeps_the_cache_and_backs_off(fake_clerk,
                                                       monkeypatch):
    clock = {"mono": 1000.0}
    monkeypatch.setattr(identity.time, "monotonic", lambda: clock["mono"])
    fake_clerk.set("user_a", ADDR)
    user = User(id="user_a")
    identity.resolve(user, now=T0)
    fake_clerk.down = True
    later = T0 + identity.DEFAULT_TTL_S + 1        # the cache is stale
    got = identity.resolve(user, now=later)
    assert (got.email_norm, got.verified, got.source) == (ADDR, True,
                                                          "cache")
    assert fake_clerk.calls == ["user_a", "user_a"]
    # no new call for that account for 60 s (others are asked)
    clock["mono"] += 59
    assert identity.resolve(user, now=later + 59).email_norm == ADDR
    assert fake_clerk.calls == ["user_a", "user_a"]
    identity.resolve(User(id="user_b"), now=later)
    assert fake_clerk.calls[-1] == "user_b"
    clock["mono"] += 1
    fake_clerk.down = False
    fake_clerk.set("user_a", "new@example.com")
    assert identity.resolve(user, now=later + 60).email_norm == \
        "new@example.com"
    assert identity.summary(now=later + 60)["lookup_failures_1h"] == 2
    # an account never seen gets nothing while Clerk is down
    fake_clerk.down = True
    clock["mono"] += 1000
    assert identity.resolve(User(id="user_c"), now=later) == \
        identity.NO_IDENTITY


def test_no_address_at_all_is_cached_too(fake_clerk):
    """Clerk answered "no primary address": that answer is kept for the
    TTL like any other (not asked on every request)."""
    user = User(id="user_none")
    assert identity.resolve(user, now=T0).email is None
    assert identity.resolve(user, now=T0 + 60).source == "cache"
    assert fake_clerk.calls == ["user_none"]


def test_without_a_clerk_key_there_is_no_identity(fake_clerk, monkeypatch):
    monkeypatch.delenv("CLERK_SECRET_KEY")
    fake_clerk.set("user_a", ADDR)
    assert identity.resolve(User(id="user_a")) == identity.NO_IDENTITY
    assert fake_clerk.calls == []
    assert identity.summary()["source"] == "none"
    assert not identity.configured()


def test_a_session_token_claim_is_never_trusted(client, auth_on, bearer,
                                                fake_clerk, owner_email,
                                                beta_add, gate):
    """A token whose `email` claim is the owner's (a mis-set session-token
    template) signs in nobody as the owner, nor on the beta list: only
    Clerk's verified primary address counts."""
    gate("on")
    beta_add("beta@example.com")
    fake_clerk.set("user_a", "someone@example.com")
    for claim in (owner_email, "beta@example.com"):
        me = client.get("/me", headers=bearer("user_a", email=claim)).json()
        assert me["access"]["owner"] is False and me["admin"] is False
        assert me["access"]["can_process"] is False
        assert me["user"]["email"] == "someone@example.com"
    assert not access.is_owner(User(id="user_a", email=owner_email))
    assert not access.is_owner(User(id="user_a", email=owner_email,
                                    email_verified=True))  # no test auth


def test_a_changed_stored_address_drops_the_verification(fake_clerk):
    """accounts.ensure_user: the cached verification belonged to the old
    address — the next resolve asks Clerk again."""
    fake_clerk.set("user_a", ADDR)
    identity.resolve(User(id="user_a"), now=T0)
    accounts.ensure_user("user_a", ADDR)            # the same: kept
    assert accounts.get_user("user_a")["email_verified"] is True
    accounts.ensure_user("user_a", "typed@example.com")
    row = accounts.get_user("user_a")
    assert row["email"] == "typed@example.com"
    assert row["email_verified"] is None and row["email_checked_at"] is None
    assert identity.cached("user_a").email_norm is None
    assert identity.resolve(User(id="user_a"), now=T0 + 1).email_norm == ADDR
    assert fake_clerk.calls == ["user_a", "user_a"]


# ── the background paths: the cache only ─────────────────────────────


def test_background_paths_never_call_out(fake_clerk, owner_email, beta_add,
                                         gate, monkeypatch):
    """The length gates (accounts.charge / entitlement), the speculative
    render (access.describe), the cost guard (allowance_minutes,
    is_owner_id, owner_ids) and the admin rows read the cache — also a
    stale one — and never ask Clerk."""
    gate("on")
    now = time.time()
    fake_clerk.set("user_a", ADDR)
    fake_clerk.set("user_o", owner_email)
    identity.resolve(User(id="user_a"), now=now)
    identity.resolve(User(id="user_o"), now=now)
    beta_add(ADDR, now=now, activated_at=now, user_id="user_a")
    calls = list(fake_clerk.calls)
    monkeypatch.setenv("CLEO_IDENTITY_TTL_S", "0")      # every cache stale
    assert identity.cached("user_a").email_norm == ADDR
    assert accounts.entitlement("user_a").source == "beta"
    accounts.charge("j1", "user_a", 60, enforce=True)
    assert access.describe("user_a")["sources"] == ["beta"]
    assert access.allowance_minutes("user_a") == 300.0
    assert access.is_owner_id("user_o") and not access.is_owner_id("user_a")
    assert access.owner_ids() == {"user_o"}
    assert access.allowance_minutes("user_o") is None
    got = identity.resolve(User(id="user_a"), network=False)
    assert (got.email_norm, got.source) == (ADDR, "cache")
    assert fake_clerk.calls == calls


# ── test auth's address ──────────────────────────────────────────────


def test_the_test_header_address_is_verified_only_under_test_auth(
        monkeypatch, fake_clerk):
    user = User(id="user_t", email="Tester@Example.com", email_verified=True)
    fake_clerk.set("user_t", "clerk@example.com")
    got = identity.resolve(user, now=T0)
    assert got.source == "clerk" and got.email_norm == "clerk@example.com"
    monkeypatch.setenv("CLEO_AUTH_TEST", "1")
    got = identity.resolve(user, now=T0 + 1)
    assert (got.email, got.email_norm, got.verified, got.source) == (
        "Tester@Example.com", "tester@example.com", True, "test")
    # cached like a lookup, so the background paths see it too
    assert identity.cached("user_t").email_norm == "tester@example.com"
    assert identity.summary()["source"] == "clerk"
    # refused where test auth is (production): the header address is not
    monkeypatch.setenv("CLEO_ENV", "production")
    assert identity.resolve(user, now=T0 + 2).source == "cache"


def test_the_test_header_signs_in_with_a_verified_address(client,
                                                          monkeypatch,
                                                          owner_email):
    monkeypatch.setenv("CLEO_AUTH_TEST", "1")
    h = {"X-Test-User": f"user_o;email={owner_email.upper()}"}
    me = client.get("/me", headers=h).json()
    assert me["user"] == {"id": "user_o", "email": owner_email.upper(),
                          "email_verified": True}
    assert me["admin"] is True and me["access"]["owner"] is True
    assert identity.summary()["source"] == "test"


# ── billing's lookup goes through here ───────────────────────────────


def test_billing_clerk_email_delegates_to_the_lookup(fake_clerk):
    """The checkout prefill keeps the primary address, verified or not."""
    fake_clerk.set("user_a", ADDR, verified=False)
    assert billing.clerk_email("user_a") == ADDR
    fake_clerk.down = True
    assert billing.clerk_email("user_a") is None
    assert fake_clerk.calls == ["user_a", "user_a"]


# ── the owner list ───────────────────────────────────────────────────


def test_the_owner_list_is_read_as_matching_keys(monkeypatch):
    monkeypatch.setenv("CLEO_OWNER_EMAILS",
                       " Owner@Example.com , cleo.owner_two+x@gmail.com,,"
                       "not-an-address")
    assert identity.owner_emails() == frozenset(
        {"owner@example.com", "cleoowner_two@gmail.com"})
    assert identity.owner_entries_invalid() == 1
    monkeypatch.delenv("CLEO_OWNER_EMAILS")
    assert identity.owner_emails() == frozenset()
    assert identity.owner_entries_invalid() == 0
    assert identity.summary()["owner_configured"] is False


def test_identity_logs_never_hold_an_address(clerk_http, capsys,
                                             owner_email):
    """Every path of a lookup and a resolve: nothing printed carries an
    address (nor the account id)."""
    clerk_http.answer = _clerk_user("user_secret", owner_email)
    identity.resolve(User(id="user_secret"), now=T0)
    for answer in (_http_error(503), urllib.error.URLError("refused"),
                   b"{}"):
        clerk_http.answer = answer
        identity._reset_for_tests()        # no back-off between the tries
        got = identity.resolve(User(id="user_secret"), now=T0 + 10 ** 6)
        assert got.email == owner_email and got.source == "cache"
    out = capsys.readouterr().out
    assert out.count("Clerk user lookup failed") == 3
    assert "@" not in out and "user_secret" not in out
