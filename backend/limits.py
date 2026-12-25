"""How much of this server one visitor, one account and everybody together
may take: stores that fill up evenly (Buckets), whom an address counts as
(network, visitor) and the ceiling of requests in front of the whole API
(RequestCeiling, wired in backend/main.py).

In this process's memory, as uploads.RateLimit: the API is one process.
stdlib only, but for the error bodies.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import math
import threading
import time
from collections import OrderedDict
from typing import Any, Awaitable, Callable, Mapping

from backend import errors
from backend.uploads import RateLimit

# However many addresses there are, so many are remembered.
MAX_KEYS = 20_000


class Buckets:
    """A store per key: it holds `size` and fills by `per_s` a second
    (`rate()` gives both, read at every use; a size of 0 or less: no
    limit).

    A key is let through as long as there is one (a request, a byte) in its
    store, however much it then takes: what it takes too much has to fill
    up again first. So one big save always gets through, and in the long
    run nobody takes more than `per_s`.

    At most `max_keys` keys are kept, those not seen for longest go first:
    a store nobody took from is full, and that is what a forgotten one
    starts with."""

    def __init__(self, rate: Callable[[], tuple[float, float]],
                 max_keys: int = MAX_KEYS) -> None:
        self.rate = rate
        self.max_keys = max_keys
        self.refused = 0
        self._lock = threading.Lock()
        self._left: OrderedDict[str, tuple[float, float]] = OrderedDict()

    def _level(self, key: str, per_s: float, size: float,
               now: float) -> float:
        left, at = self._left.get(key, (size, now))
        return min(size, left + max(0.0, now - at) * per_s)

    def _keep(self, key: str, left: float, now: float) -> None:
        self._left[key] = (left, now)
        self._left.move_to_end(key)
        while len(self._left) > self.max_keys:
            self._left.popitem(last=False)

    def wait_s(self, key: str, now: float | None = None) -> float:
        """0 when `key` may go on, else the seconds until it may."""
        per_s, size = self.rate()
        if size <= 0 or per_s <= 0:
            return 0.0
        now = time.monotonic() if now is None else now
        with self._lock:
            left = self._level(key, per_s, size, now)
            if left >= 1:
                return 0.0
            self.refused += 1
        return (1 - left) / per_s

    def spend(self, key: str, amount: float, now: float | None = None) -> None:
        """What `key` took, also where nobody asked it to wait."""
        per_s, size = self.rate()
        if size <= 0 or per_s <= 0 or amount <= 0:
            return
        now = time.monotonic() if now is None else now
        with self._lock:
            self._keep(key, self._level(key, per_s, size, now) - amount, now)

    def take(self, key: str, amount: float = 1.0,
             now: float | None = None) -> float:
        """wait_s, and `amount` taken where it is 0."""
        per_s, size = self.rate()
        if size <= 0 or per_s <= 0:
            return 0.0
        now = time.monotonic() if now is None else now
        with self._lock:
            left = self._level(key, per_s, size, now)
            if left >= 1:
                self._keep(key, left - amount, now)
                return 0.0
            # (Seen all the same: not one of the first to be forgotten.)
            self._keep(key, left, now)
            self.refused += 1
        return (1 - left) / per_s

    def keys(self) -> int:
        with self._lock:
            return len(self._left)

    def clear(self) -> None:
        with self._lock:
            self._left.clear()
            self.refused = 0


def retry_after(wait_s: float) -> dict[str, str]:
    """The Retry-After header of a refusal: whole seconds, at least one."""
    return {"Retry-After": str(max(1, math.ceil(wait_s)))}


# ── whom an address counts as ────────────────────────────────────────


def network(address: str) -> str:
    """Who an address counts as: a household or a server gets a whole /64
    of IPv6 addresses and can take a new one for every request."""
    try:
        ip = ipaddress.ip_address(address.partition("%")[0])
    except ValueError:
        return address
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network((ip, 64), strict=False))
    return str(ip)


def visitor(scope: Mapping[str, Any]) -> str | None:
    """Whom a request counts as before anything is known of it: the network
    of its X-Real-IP, which the edge in front of us sets (main._client_ip).
    Without one, that of the connection if it comes from the internet. Else
    None: a proxy or this machine, and nobody can tell apart who is behind
    it."""
    for name, value in scope.get("headers") or ():
        if name == b"x-real-ip" and value.strip():
            return network(value.decode("latin-1").strip()[:64])
    peer = (scope.get("client") or ("",))[0] or ""
    try:
        return network(peer) if ipaddress.ip_address(peer).is_global else None
    except ValueError:
        return None


# What GET /admin/capacity says of an address: never the address itself.
# "made_up" are those reserved for documentation (RFC 5737, RFC 3849), which
# nobody has: .github/scripts/ops_inspect.py sends one as its X-Real-IP, to
# see whether the edge replaces it.
_MADE_UP = tuple(map(ipaddress.ip_network, (
    "192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32")))


def kind_of_address(address: str | None) -> str:
    """missing, unreadable, made_up, public or internal."""
    if not (address or "").strip():
        return "missing"
    try:
        ip = ipaddress.ip_address(address.strip().partition("%")[0])
    except ValueError:
        return "unreadable"
    if any(ip in net for net in _MADE_UP if net.version == ip.version):
        return "made_up"
    return "public" if ip.is_global else "internal"


# ── the ceiling of requests ──────────────────────────────────────────

# Not counted: what the platform, the monitors and Stripe ask, from
# addresses many share, and each of it cheap.
FREE_PATHS = frozenset({"/health", "/ready", "/status", "/billing/webhook"})
# A body is read and parsed before anybody asks who sent it, so a request
# counts once more for every so many bytes that arrive, up to 1 MB of them.
BODY_BYTES = 64 * 1024
_MOST_BODY = 1024 * 1024
# A query is taken apart in Python on the event loop, up to 1 ms for every
# kilobyte. The longest our own pages send has less than one (the ids of GET
# /jobs/status).
MAX_QUERY = 4096


class RequestCeiling:
    """Pure ASGI: at most so many requests a minute of one address
    (`requests`: Buckets keyed by visitor()), whatever they ask for and
    before anything is done for them. Over it: 429 too_many_requests with
    Retry-After, no body read. `operator(scope)`: the request carries the
    right admin token, and isn't counted. A query longer than MAX_QUERY is
    refused in any case: 414 bad_request.

    A net under everything else, not a limit anybody should meet: whole
    offices and schools share one address. So once an address is over it,
    whoever is signed in there goes on by a ceiling of his own (`people`:
    Buckets keyed by person()). `person(scope)`: whom the request's token
    names, None without a valid one; asked only then."""

    _BODY = json.dumps(errors.http_body(429, "too_many_requests")).encode()
    _TOO_LONG = json.dumps(errors.http_body(414, "bad_request")).encode()

    def __init__(self, app: Callable[..., Awaitable[None]],
                 requests: Buckets, people: Buckets,
                 operator: Callable[[Mapping[str, Any]], bool],
                 person: Callable[[Mapping[str, Any]], str | None]) -> None:
        self.app = app
        self.requests = requests
        self.people = people
        self.operator = operator
        self.person = person

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        if len(scope.get("query_string") or b"") > MAX_QUERY:
            return await self._refuse(send, 414, self._TOO_LONG,
                                      {"Connection": "close"})
        if scope.get("path") in FREE_PATHS:
            return await self.app(scope, receive, send)
        body = 0        # what is said to come, if anything is
        for name, value in scope.get("headers") or ():
            if name == b"content-length":
                body = int(value) if value.isdigit() else _MOST_BODY
            elif name == b"transfer-encoding":
                body = _MOST_BODY       # nobody knows how much is coming
            elif name == b"x-admin-token" and self.operator(scope):
                return await self.app(scope, receive, send)
        store, who = self.requests, visitor(scope)
        wait = 0.0 if who is None else store.take(who)
        if wait and (person := self.person(scope)) is not None:
            own = self.people.take(person)
            if not own:
                self.requests.refused -= 1      # (not refused after all)
                store, who = self.people, person
            wait = min(wait, own)
        if not wait:
            if body and who is not None:
                receive = self._counted(receive, store, who)
            return await self.app(scope, receive, send)
        headers = retry_after(wait)
        if body > BODY_BYTES:
            # Not even taken in: what is still on its way ends here.
            headers["Connection"] = "close"
        await self._refuse(send, 429, self._BODY, headers)

    @staticmethod
    async def _refuse(send, status: int, body: bytes,
                      headers: dict[str, str]) -> None:
        headers = {"Content-Type": "application/json",
                   "Content-Length": str(len(body)),
                   "Cache-Control": "no-store", **headers}
        await send({"type": "http.response.start", "status": status,
                    "headers": [(k.lower().encode(), v.encode())
                                for k, v in headers.items()]})
        await send({"type": "http.response.body", "body": body})

    @staticmethod
    def _counted(receive, store: Buckets, who: str):
        """`receive`, and what of the body arrives counted."""
        came = 0

        async def counted():
            nonlocal came
            message = await receive()
            if message["type"] == "http.request" and came < _MOST_BODY:
                before = came
                came = min(_MOST_BODY, came + len(message.get("body") or b""))
                store.spend(who, came // BODY_BYTES - before // BODY_BYTES)
            return message
        return counted


class FewRefusals(logging.Filter):
    """uvicorn's access log keeps so many lines a minute of requests that
    were refused with 429, or with 414 for an endless address: a
    flood of them would push out everything else."""

    def __init__(self, per_min: int = 60) -> None:
        super().__init__()
        self._lines = RateLimit(per_min, 60.0)

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        return not (isinstance(args, tuple) and args
                    and args[-1] in (414, 429)) or self._lines.allow("")


def install_log_filter() -> None:
    logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, FewRefusals) for f in logger.filters):
        logger.addFilter(FewRefusals())
