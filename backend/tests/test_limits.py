"""What one visitor, one account and everybody together may ask of the
server: the ceiling of requests in front of the API, whom an address counts
as, who goes on at a full one, the survey, the remembered choices, and what
everybody may ask for costing next to nothing."""
from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import threading
import time
from types import SimpleNamespace

import jwt
import pytest

import backend.main as M
from backend import accounts, auth, limits
from backend import uploads as upl
from backend.jobs import store
from conftest import REPO

ADMIN = {"X-Admin-Token": "s3cret"}


def at(address: str, **more) -> dict[str, str]:
    """A visitor, as the edge in front of us names him."""
    return {"X-Real-IP": address, **more}


# ── a store that fills up evenly ─────────────────────────────────────


def buckets(per_s=1.0, size=10.0, **kw):
    return limits.Buckets(lambda: (per_s, size), **kw)


def test_a_store_lets_through_while_there_is_one_in_it():
    b = buckets()
    assert [b.take("a", now=0) for _ in range(10)] == [0.0] * 10
    assert b.take("a", now=0) > 0
    assert b.take("b", now=0) == 0            # everybody has his own
    assert b.take("a", now=1.5) == 0          # and it fills
    # One thing bigger than all of it goes through, and has to be paid off.
    assert b.take("c", 40, now=0) == 0
    assert b.take("c", now=0) == pytest.approx(31)
    assert b.wait_s("c", now=29) == pytest.approx(2)
    assert b.wait_s("c", now=31) == 0
    # Never fuller than full.
    assert [b.take("a", now=1e6) == 0 for _ in range(11)] == (
        [True] * 10 + [False])


def test_a_store_of_nothing_is_no_limit():
    b = buckets(size=0)
    assert all(b.take("a", 1e9, now=0) == 0 for _ in range(100))
    assert b.keys() == 0


def test_no_more_keys_are_remembered_than_there_is_room_for():
    b = buckets(max_keys=100)
    for i in range(5000):
        b.take(f"k{i}", 3, now=i / 1000)
    assert b.keys() == 100
    # One that asks again and again isn't forgotten for others' sake, not
    # even while it is refused.
    for i in range(2000):
        b.take("again", 1, now=10)
        b.take(f"n{i}", 1, now=10)
    assert b.take("again", now=10) > 0


def test_the_rate_limiter_forgets_who_has_not_come_back():
    rl = upl.RateLimit(3, 60.0)
    for i in range(500):
        assert rl.allow(f"k{i}", now=i)
    assert len(rl._events) == 60
    assert rl.allow("k0", now=1000) and len(rl._events) == 1
    # Within the window everybody is remembered, up to a number.
    rl.MAX_KEYS = 50
    for i in range(500):
        rl.allow(f"m{i}", now=2000)
    assert len(rl._events) == 50
    # Taken back, nothing is left of the call.
    one = upl.RateLimit(1, 60.0)
    assert one.allow("a", now=0) and not one.allow("a", now=1)
    one.refund("a")
    assert one.allow("a", now=2) and not one.allow("a", now=3)


# ── whom an address counts as ────────────────────────────────────────


def scope(headers=(), peer="10.0.0.1", path="/config", method="GET"):
    return {"type": "http", "path": path, "method": method,
            "client": (peer, 1) if peer else None,
            "headers": [(k.lower().encode(), v.encode())
                        for k, v in dict(headers).items()]}


def test_a_visitor_is_the_network_of_his_address():
    v = limits.visitor
    assert v(scope(at("198.51.100.7"))) == "198.51.100.7"
    assert v(scope(at("2001:db8:1:2::7"))) == v(scope(at("2001:db8:1:2:a::")))
    assert v(scope(at("2001:db8:1:3::7"))) != v(scope(at("2001:db8:1:2::7")))
    assert len(v(scope(at("x" * 5000)))) == 64
    # Without the header: whoever connects from the internet. A proxy or
    # this machine is nobody, all who are behind it would be one.
    assert v(scope(peer="8.8.8.8")) == "8.8.8.8"
    for peer in ("10.0.0.1", "100.64.0.3", "127.0.0.1", "fd12::1",
                 "testclient", "", None):
        assert v(scope(peer=peer)) is None
        assert v(scope(at(" "), peer=peer)) is None


# ── the ceiling of requests ──────────────────────────────────────────


@pytest.fixture
def ceiling(monkeypatch):
    """The ceiling at 5 a minute, or ceiling(n). Its clock stands still."""
    monkeypatch.setattr(limits, "time",
                        SimpleNamespace(monotonic=lambda: 1000.0))

    def _set(n):
        monkeypatch.setenv("CLEO_MAX_REQUESTS_PER_MIN", str(n))
    _set(5)
    return _set


def test_one_address_can_only_ask_so_often(client, ceiling):
    for _ in range(5):
        assert client.get("/config", headers=at("198.51.100.7")
                          ).status_code == 200
    r = client.get("/config", headers=at(
        "198.51.100.7", Origin="http://localhost:3000"))
    assert (r.status_code, r.json()["code"], r.json()["detail"]) == (
        429, "too_many_requests", "too_many_requests")
    assert int(r.headers["Retry-After"]) == 12
    # The page can read it, and it is an answer like every other.
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert r.headers["x-content-type-options"] == "nosniff"
    # Whatever he asks for, and also in another way ...
    assert client.post("/uploads/presign", json={},
                       headers=at("198.51.100.7")).status_code == 429
    assert client.get("/nowhere", headers=at("198.51.100.7")
                      ).status_code == 429
    # ... but nobody else is held up by it.
    assert client.get("/config", headers=at("198.51.100.8")
                      ).status_code == 200


def test_a_house_full_of_ipv6_is_one_visitor(client, ceiling):
    codes = [client.get("/config", headers=at(f"2001:db8:5:6::{i:x}")
                        ).status_code for i in range(8)]
    assert codes == [200] * 5 + [429] * 3


def test_checks_stripe_and_the_operator_are_not_counted(client, ceiling,
                                                        monkeypatch):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    for path in ("/health", "/ready", "/status"):
        assert {client.get(path, headers=at("198.51.100.7")).status_code
                for _ in range(12)} == {200}
    assert {client.post("/billing/webhook", content=b"{}",
                        headers=at("198.51.100.7")).status_code
            for _ in range(12)} == {404}        # (billing is off)
    assert {client.get("/admin/queue", headers=at("198.51.100.7", **ADMIN)
                       ).status_code for _ in range(12)} == {200}
    # A token that isn't ours is no pass.
    codes = [client.get("/admin/queue", headers=at(
        "198.51.100.7", **{"X-Admin-Token": "guess"})).status_code
        for _ in range(8)]
    assert codes == [401] * 5 + [429] * 3


def test_a_refused_request_costs_nothing(ceiling, monkeypatch):
    """Nobody is signed in and no body is taken in; one that is big, or of
    unknown size, ends right there."""
    async def no_sign_in(request):
        raise AssertionError("asked who it is")
    monkeypatch.setattr(auth, "_bearer_user", no_sign_in)

    def ask(**headers):
        sent = []

        async def receive():
            raise AssertionError("read the body")

        async def send(message):
            sent.append(message)
        asyncio.run(M.app(scope(at("198.51.100.7", **headers),
                                path="/me/claim", method="POST"),
                          receive, send))
        head = {k.decode(): v.decode() for k, v in sent[0]["headers"]}
        return sent[0]["status"], head, json.loads(sent[1]["body"])
    for _ in range(5):
        M._REQUESTS.take("198.51.100.7")
    status, head, body = ask(Authorization="Bearer x", **{
        "Content-Length": "900"})
    assert status == 429 and body["code"] == "too_many_requests"
    assert "connection" not in head
    assert ask(**{"Content-Length": "900000"})[1]["connection"] == "close"
    assert ask(**{"Transfer-Encoding": "chunked"})[1]["connection"] == "close"


def test_an_endless_query_is_not_taken_apart(client, ceiling, monkeypatch):
    """That would hold the event loop for up to 1 ms a kilobyte. The longest
    of our own pages goes through."""
    ids = ",".join(f"{i:012x}" for i in range(50))
    assert client.get(f"/jobs/status?ids={ids}", headers=at("198.51.100.8")
                      ).status_code == 200
    from starlette.requests import HTTPConnection

    def taken_apart(self):
        raise AssertionError("looked at its query")
    monkeypatch.setattr(HTTPConnection, "query_params",
                        property(taken_apart))
    long = "a=&" * 2000
    # Whatever is asked for, and before the ceiling and behind it.
    for path in ("/jobs/a", "/jobs/a/watch", "/health", *["/config"] * 9):
        r = client.get(f"{path}?{long}", headers=at(
            "198.51.100.7", Origin="http://localhost:3000"))
        assert (r.status_code, r.json()["code"]) == (414, "bad_request")
        assert r.headers["access-control-allow-origin"]
        M._REQUESTS.take("198.51.100.7")


def test_a_big_body_counts_more(client, ceiling):
    """It is parsed before anybody asks who sent it."""
    ceiling(20)

    def let_through(address, **sent):
        codes = [client.post("/uploads/presign", headers=at(
            address, **{"Content-Type": "application/json"}), **sent
            ).status_code for _ in range(30)]
        return sum(code != 429 for code in codes)
    big = b" " * (640 * 1024) + b"{}"
    assert let_through("198.51.100.7", content=big) == 2    # each as eleven
    assert let_through("198.51.100.8", json={}) == 20


def test_whoever_only_announces_a_body_has_asked_once(ceiling):
    ceiling(20)
    codes = []

    async def receive():
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.start":
            codes.append(message["status"])
    big = at("198.51.100.7", **{"Content-Type": "application/json",
                                "Content-Length": str(1024 ** 2)})
    for _ in range(21):
        asyncio.run(M.app(scope(big, path="/uploads/presign", method="POST"),
                          receive, send))
    assert codes[-1] == 429 and codes.count(429) == 1


def test_a_body_counts_as_it_arrives(ceiling):
    """In parts or at once, of a size that was announced or not, and up to
    1 MB of it."""
    ceiling(100)

    def counts(*parts, **headers):
        """What a request counts of which so much arrives, in parts."""
        M._REQUESTS.clear()
        coming = [{"type": "http.request", "body": b" " * n,
                   "more_body": True} for n in parts]
        read = []

        async def app(scope, receive, send):
            while (message := await receive())["type"] == "http.request":
                read.append(len(message["body"]))

        async def receive():
            return coming.pop(0) if coming else {"type": "http.disconnect"}
        asyncio.run(limits.RequestCeiling(
            app, M._REQUESTS, M._PEOPLE, lambda scope: False,
            lambda scope: None)(scope(at("198.51.100.7", **headers),
                                      method="POST"), receive, None))
        assert read == list(parts)
        return 100 - M._REQUESTS._left["198.51.100.7"][0]
    kb, said = 1024, {"Content-Length": str(1024 ** 2)}
    unknown = {"Transfer-Encoding": "chunked"}
    assert counts(**said) == counts(63 * kb, **said) == 1
    assert counts(63 * kb, 1 * kb, **said) == counts(64 * kb, **unknown) == 2
    assert counts(*[10 * kb] * 64, **unknown) == 11
    assert counts(*[1024 * kb] * 5, **unknown) == 17
    assert counts() == 1


# ── and of whoever is signed in at a full address ────────────────────


@pytest.fixture
def full(client, ceiling):
    """An address that has asked for all it may."""
    for _ in range(5):
        assert client.get("/config", headers=at("198.51.100.7")
                          ).status_code == 200
    return at("198.51.100.7")


@pytest.fixture
def signing_in(client, auth_on, bearer):
    """Accounts are on, and somebody has signed in already: the key that
    tokens are checked with is there."""
    assert client.get("/me", headers={**at("198.51.100.99"), **bearer("x")}
                      ).status_code == 200
    return auth_on


def _codes(client, headers, n=7, path="/config"):
    return [client.get(path, headers=headers, follow_redirects=False
                       ).status_code for _ in range(n)]


def test_whoever_is_signed_in_goes_on_at_a_full_address(client, signing_in,
                                                        bearer, full):
    """By a ceiling of his own, of the same size; nobody else's requests
    count there."""
    assert _codes(client, full) == [429] * 7
    lena, omar = ({**full, **bearer(who)} for who in ("lena", "omar"))
    assert _codes(client, lena) == [200] * 5 + [429] * 2
    assert _codes(client, omar) == [200] * 5 + [429] * 2
    r = client.get("/config", headers=lena)
    assert r.json()["code"] == "too_many_requests"
    assert int(r.headers["Retry-After"]) == 12
    # What was let through isn't among the refused.
    assert (M._REQUESTS.refused, M._PEOPLE.keys()) == (7 + 2 + 2 + 1, 2)
    # Elsewhere, where there is room, she needs none of it.
    assert _codes(client, {**lena, **at("198.51.100.8")}, 5) == [200] * 5


def test_a_body_counts_for_whoever_was_let_through(client, signing_in,
                                                   bearer, full):
    codes = [client.post("/uploads/presign", headers={**full, **bearer()},
                         content=b" " * (256 * 1024)).status_code
             for _ in range(3)]
    assert codes[0] != 429 and codes[1:] == [429] * 2


def test_no_token_that_isnt_valid_opens_a_full_address(
        client, signing_in, make_token, full):
    """And nothing is fetched to find that out, and none of it kept."""
    fetched = len(signing_in)
    now = int(time.time())
    good = make_token()
    for token in ("x", "a.b.c", good[:-6] + "AAAAAA", good + ".x",
                  make_token(exp=now - 120, iat=now - 180, nbf=now - 180),
                  make_token(azp="https://elsewhere.example"),
                  make_token(iss="https://elsewhere.example"),
                  make_token(headers={"kid": "unheard-of"}),
                  jwt.encode({"sub": "user_a"}, "k" * 32)):
        for scheme in ("Bearer", "Basic", ""):
            assert _codes(client, {**full, "Authorization":
                                   f"{scheme} {token}".strip()}, 1) == [429]
    for t in ("x", "user_a.1.2", auth.media_token("user_a", now=0),
              auth.media_token("user_a")[:-1] + "x", "a" * 4000):
        assert _codes(client, full, 1, f"/config?t={t}") == [429]
    assert len(signing_in) == fetched and M._PEOPLE.keys() == 0
    assert auth._session.cache_info().currsize == 0
    assert _codes(client, {**full, "Authorization": f"Bearer {good}"}, 1
                  ) == [200]


def test_a_remembered_token_ends_with_its_sign_in(client, signing_in, bearer,
                                                  full, monkeypatch):
    me = {**full, **bearer()}
    assert _codes(client, me, 1) == [200]
    now = time.time()
    monkeypatch.setattr(auth, "time", SimpleNamespace(
        time=lambda: now + 60 + auth._LEEWAY_S + 1))
    assert _codes(client, me, 1) == [429]


def test_a_token_is_looked_at_once(client, signing_in, bearer, full,
                                   monkeypatch):
    seen, real = [], auth._decode
    monkeypatch.setattr(auth, "_decode", lambda token, key: (
        seen.append(token) or real(token, key)))
    me = {**full, **bearer()}
    assert _codes(client, me, 5) == [200] * 5
    assert len(seen) == 1


def test_the_addresses_of_media_name_who_is_signed_in(client, signing_in,
                                                      bearer, full):
    """<video> and <img> send no header. Whoever has a project's own token
    may be anybody it was given to: he goes on, and not at the expense of
    the account."""
    job = store.create(None, {}, owner_id="user_a").id
    mine = auth.media_token("user_a")
    own = auth.download_tokens("user_a", [job])[job]
    assert _codes(client, full, 7, f"/jobs/{job}/download?t={own}") == (
        [409] * 5 + [429] * 2)
    assert _codes(client, full, 1, f"/jobs/0123456789ab/download?t={own}"
                  ) == [429]
    assert _codes(client, full, 3, f"/jobs/{job}/poster?t={mine}") == (
        [404] * 3)
    assert _codes(client, {**full, **bearer("user_a")}) == (
        [200] * 2 + [429] * 5)


def test_what_would_have_to_be_asked_for_first_names_nobody(
        client, auth_on, bearer, full, monkeypatch):
    """No key at hand, no media secret read yet: neither is fetched while
    everybody waits. The next request that gets through brings them."""
    token = auth.media_token("user_a")
    monkeypatch.setattr(auth, "_media_key", None)
    assert _codes(client, {**full, **bearer()}, 1) == [429]
    assert _codes(client, full, 1, f"/config?t={token}") == [429]
    assert auth_on == []
    assert _codes(client, {**at("198.51.100.8"), **bearer()}, 1, "/me"
                  ) == [200]
    assert _codes(client, {**full, **bearer()}, 1) == [200]
    assert _codes(client, full, 1, f"/config?t={token}") == [200]
    # Keys are fetched anew every few minutes: until then the last ones do.
    monkeypatch.setattr(auth._jwks[1].jwk_set_cache, "lifespan", 0)
    assert _codes(client, {**full, **bearer()}, 1) == [200]
    assert len(auth_on) == 1


def test_with_test_accounts_too(client, full, monkeypatch):
    who = {**full, "X-Test-User": "lena"}
    assert _codes(client, who, 1) == [429]      # (accounts are off)
    monkeypatch.setenv("CLEO_AUTH_TEST", "1")
    assert _codes(client, who) == [200] * 5 + [429] * 2
    assert _codes(client, {**full, "X-Test-User": "le na"}, 1) == [429]


def test_nobody_is_counted_who_cannot_be_told_apart(client, ceiling):
    """No X-Real-IP, and the connection is no visitor's (a local run, or an
    edge that names nobody): one address for all of them."""
    assert {client.get("/config").status_code for _ in range(30)} == {200}


def test_the_ceiling_can_be_moved_and_switched_off(client, ceiling):
    ceiling(0)
    assert {client.get("/config", headers=at("198.51.100.7")).status_code
            for _ in range(30)} == {200}
    ceiling(1)
    assert [client.get("/config", headers=at("198.51.100.7")).status_code
            for _ in range(2)] == [200, 429]


def test_the_ceiling_is_far_above_people_at_work():
    """Counted in a browser and in session/saveRate.test.ts: opening a full
    projects page takes 30 requests, an hour of editing 100 to 150 a
    minute, and the busiest minute there is 500 (75 saves of two kinds, a
    second tab, a video whose every jump asks us for a piece)."""
    now = 1000.0
    # A class of a hundred opens the app at the same moment.
    for _ in range(100 * 30):
        assert M._REQUESTS.take("school", now=now) == 0
    # An hour in an office of twenty who edit, one after the other of them
    # in his busiest minute.
    for _ in range(3600):
        now += 1
        for _ in range((19 * 120 + 500) // 60):
            assert M._REQUESTS.take("office", now=now) == 0


def test_a_flood_of_refusals_leaves_the_log_readable(caplog):
    few = limits.FewRefusals(per_min=3)
    log = logging.getLogger("test.access")
    log.addFilter(few)
    try:
        with caplog.at_level(logging.INFO, "test.access"):
            for i in range(50):
                log.info('%s - "%s %s HTTP/%s" %d', "10.0.0.1:1", "GET",
                         "/config", "1.1", 414 if i % 2 else 429)
            log.info('%s - "%s %s HTTP/%s" %d', "10.0.0.1:1", "GET",
                     "/config", "1.1", 200)
            log.info("no request at all")
    finally:
        log.removeFilter(few)
    assert len(caplog.records) == 3 + 2
    assert any(isinstance(f, limits.FewRefusals)
               for f in logging.getLogger("uvicorn.access").filters)


# ── is the visitor's address the edge's word? ────────────────────────


def _ops():
    path = REPO / ".github" / "scripts" / "ops_inspect.py"
    spec = importlib.util.spec_from_file_location("ops_inspect_limits", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("address,kind", [
    ("192.0.2.77", "made_up"), ("2001:db8::9", "made_up"),
    ("8.8.8.8", "public"), ("2a00:1450::5", "public"),
    ("100.64.0.9", "internal"), ("10.1.1.1", "internal"),
    ("fd12::3", "internal"), ("", "missing"), (None, "missing"),
    ("nonsense", "unreadable")])
def test_kinds_of_addresses(address, kind):
    assert limits.kind_of_address(address) == kind


def test_ops_inspect_shows_whose_word_the_address_is(client, monkeypatch):
    """It sends a made-up address along; the answer names what came
    through, never an address."""
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    ops = _ops()
    assert limits.kind_of_address(ops.MADE_UP_ADDRESS) == "made_up"
    r = client.get("/admin/capacity", headers={
        **ADMIN, "X-Real-IP": ops.MADE_UP_ADDRESS})
    assert r.json()["caller_address"]["x_real_ip"] == "made_up"
    assert ops.MADE_UP_ADDRESS not in r.text
    text = "\n".join(ops.report(r.json()))
    assert "ADDRESS: the edge did not put" in text
    # The edge put the visitor's own in its place: as it should be.
    r = client.get("/admin/capacity", headers={**ADMIN,
                                               "X-Real-IP": "8.8.8.8"})
    assert r.json()["caller_address"]["x_real_ip"] == "public"
    assert "8.8.8.8" not in r.text
    text = "\n".join(ops.report(r.json()))
    assert "fine: the edge" in text and "ADDRESS:" not in text
    # None at all: nobody is counted then.
    text = "\n".join(ops.report(client.get("/admin/capacity",
                                           headers=ADMIN).json()))
    assert "ADDRESS: the edge names no visitor" in text and "missing" in text
    # A backend from before says nothing about it.
    assert "not reported" in "\n".join(ops.address(None))


def test_ops_inspect_sends_the_made_up_address(monkeypatch):
    ops = _ops()
    seen = []

    class Answer:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"{}"
    monkeypatch.setattr(ops.urllib.request, "urlopen", lambda req, timeout: (
        seen.append(dict(req.header_items())) or Answer()))
    assert ops.get_capacity("t") == (200, {})
    ops.get("t", "/admin/queue")
    assert seen[0]["X-real-ip"] == ops.MADE_UP_ADDRESS
    assert "X-real-ip" not in seen[1]


def test_the_report_names_the_ceilings(client, monkeypatch, ceiling):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    for _ in range(7):
        client.get("/config", headers=at("198.51.100.7"))
    body = client.get("/admin/capacity", headers=ADMIN).json()
    assert body["ceilings"]["requests"] == {"refused": 2, "addresses": 1,
                                            "people": 0}
    for kind in ("saves", "reads"):
        assert body["ceilings"][kind] == {"refused": 0, "accounts": 0}
    assert body["limits"]["CLEO_MAX_REQUESTS_PER_MIN"] == 5
    assert body["limits"]["CLEO_SAVE_MB_PER_MIN"] == 120
    assert body["limits"]["CLEO_READ_MB_PER_MIN"] == 1200
    text = "\n".join(_ops().report(body))
    assert "requests: 2 refused" in text and "reads: 0 refused" in text


# ── what anybody may ask for ─────────────────────────────────────────


def test_one_check_at_a_time_however_many_ask(client, monkeypatch):
    """/ready and /status are free to everybody: a crowd gets one answer."""
    calls, gate = [], threading.Event()

    def ping():
        calls.append(1)
        gate.wait(5)
    monkeypatch.setattr(store, "ping", ping)

    async def crowd():
        asks = [asyncio.create_task(M.ready()) for _ in range(8)]
        await asyncio.sleep(0.2)
        gate.set()
        return await asyncio.gather(*asks)
    assert asyncio.run(crowd()) == [{"status": "ready"}] * 8
    assert len(calls) == 1
    assert client.get("/ready").status_code == 200 and len(calls) == 2


# ── PUT /me/prefs ────────────────────────────────────────────────────


def test_prefs_can_only_be_saved_so_often(client, auth_on, bearer):
    codes = [client.put("/me/prefs", headers=bearer("user_a"),
                        json={"remove_fillers": i % 2 == 0}).status_code
             for i in range(32)]
    assert codes == [200] * 30 + [429] * 2
    r = client.put("/me/prefs", headers=bearer("user_a"), json={})
    assert r.json()["code"] == "too_many_requests"
    assert r.headers["Retry-After"] == "60"
    # Reading them, and other people's, go on.
    assert client.get("/me/prefs", headers=bearer("user_a")).json() == {
        "remove_fillers": False}
    assert client.put("/me/prefs", headers=bearer("user_b"),
                      json={"style": "none"}).status_code == 200


def test_the_same_prefs_again_are_not_written(client, auth_on, bearer,
                                              monkeypatch):
    client.put("/me/prefs", headers=bearer("user_a"), json={"style": "none"})
    real, wrote = accounts._tx, []

    def tx(fn, *a, **k):
        def spy(conn):
            class Conn:
                def execute(self, sql, *args):
                    if not sql.lstrip().upper().startswith("SELECT"):
                        wrote.append(sql)
                    return conn.execute(sql, *args)
            return fn(Conn())
        return real(spy, *a, **k)
    monkeypatch.setattr(accounts, "_tx", tx)
    r = client.put("/me/prefs", headers=bearer("user_a"),
                   json={"style": "none"})
    assert r.json() == {"style": "none"} and wrote == []
    client.put("/me/prefs", headers=bearer("user_a"),
               json={"remove_fillers": True})
    assert len(wrote) == 1


# ── POST /feedback ───────────────────────────────────────────────────


def _exported(owner="user_a", **fields):
    job = store.create(None, {}, owner_id=owner)
    store.update(job.id, **{"status": "done", "renders_ok": 1, "output_keys": {
        "primary": f"jobs/{job.id}/r1/primary.mp4"}, **fields})
    return job.id


def _answers():
    return [(e["job_id"], e["data"]["answer"], e["data"]["text"])
            for e in store.events(0, ["feedback_post_export"])]


def _say(client, headers, job_id=None, answer="no", **more):
    body = {"kind": "post_export", "answer": answer, **more}
    if job_id is not None:
        body["job_id"] = job_id
    return client.post("/feedback", headers=headers, json=body)


def test_an_answer_belongs_to_ones_own_export(client, auth_on, bearer):
    mine, me = _exported(), bearer("user_a")
    r = _say(client, me)
    assert (r.status_code, r.json()["code"]) == (400, "invalid_payload")
    assert r.json()["params"] == {"field": "job_id"}
    assert _say(client, me, job_id=7).status_code == 400
    assert _say(client, me, "nope00000000").status_code == 404
    assert _say(client, bearer("user_b"), mine).status_code == 404
    assert client.post("/feedback", json={"kind": "post_export",
                                          "job_id": mine}).status_code == 401
    unfinished = _exported(status="awaiting_review", renders_ok=0,
                           output_keys={})
    r = _say(client, me, unfinished)
    assert (r.status_code, r.json()["code"]) == (409, "format_not_ready")
    assert _answers() == []
    assert _say(client, me, mine, "yes", text=" music ").status_code == 204
    # Also while it is being edited again.
    store.update(mine, status="awaiting_review")
    assert _say(client, me, mine, "no").status_code == 204
    assert _answers() == [(mine, "yes", "music"), (mine, "no", None)]


def test_the_same_answer_again_is_no_second_one(client, auth_on, bearer):
    mine, me = _exported(), bearer("user_a")
    for _ in range(4):
        assert _say(client, me, mine).status_code == 204
    assert _answers() == [(mine, "no", None)]
    # A project keeps a handful of different ones at most.
    for i in range(12):
        assert _say(client, me, mine, "yes", text=f"because {i}"
                    ).status_code == 204
    assert len(_answers()) == 5
    other = _exported()
    assert _say(client, me, other).status_code == 204
    assert _answers()[-1] == (other, "no", None)


def test_answers_an_hour_of_one_account_and_of_all(client, auth_on, bearer,
                                                   monkeypatch):
    ids = [_exported() for _ in range(23)]
    codes = [_say(client, bearer("user_a"), i).status_code for i in ids]
    assert codes == [204] * 20 + [429] * 3 and len(_answers()) == 20
    r = _say(client, bearer("user_a"), ids[0])
    assert r.json()["code"] == "too_many_requests"
    assert int(r.headers["Retry-After"]) == 3600
    monkeypatch.setattr(M, "_FEEDBACK_ALL", upl.RateLimit(2, 3600.0))
    codes = [_say(client, bearer(f"user_{n}"), _exported(f"user_{n}")
                  ).status_code for n in range(4)]
    assert codes == [204, 204, 429, 429]


# ── a receipt is made once ───────────────────────────────────────────


def test_a_receipt_is_drawn_once(monkeypatch):
    from backend import contract_pdf, declarations
    drawn = []
    monkeypatch.setattr(contract_pdf, "render", lambda title, blocks, lang: (
        drawn.append(lang) or b"%PDF"))
    declarations._receipt_file.cache_clear()
    page = ("Kündigung", (("h1", "Kündigung"), ("row", "Name", "Lena")))
    for _ in range(5):
        assert declarations._receipt_file(*page, "de", "CleoCuts") == b"%PDF"
    declarations._receipt_file(*page, "en", "CleoCuts")
    assert drawn == ["de", "en"]
    declarations._receipt_file.cache_clear()
