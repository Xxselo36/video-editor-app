"""Are the providers' API keys of this process usable? For GET /status
(anthropic_key, groq_key) and GET /admin/capacity "keys".

A key's state:

  ok         the provider accepted it
  missing    the env var is empty: nothing is asked
  rejected   the provider answered 401 / 403 (deleted, revoked, no
             permission)
  error      the check couldn't tell (network, the provider's 5xx / 429)
  unchecked  not asked yet (the first check runs in the background)

The check is a call that costs nothing — listing the provider's models —
at most once an hour per process and key (and at once for a new key),
in a background thread: GET /status never waits for a provider. The key
itself is never logged, stored or returned; only its hash is kept, to
notice a new one. Anthropic's key also makes the post text, hashtags
and bonus clips of every export (backend/llm.py); Groq's the span
transcription of the editor and analyses that run on this box. The
keys of the Modal analysis are a Modal secret (cleocuts-ai) this can't
see.

The sign-in service's key (CLERK, CLERK_SECRET_KEY: backend/identity.py
asks with it who an account is) is checked the same way, by reading its
instance's key set. It is no provider's: GET /status says a refused one
as access_config (identity.refused), before anybody has signed in.

stdlib only.
"""
from __future__ import annotations

import hashlib
import os
import threading
import time
import urllib.error
import urllib.request
from typing import Callable

PROVIDERS: dict[str, dict[str, str]] = {
    "anthropic": {"env": "ANTHROPIC_API_KEY",
                  "url": "https://api.anthropic.com/v1/models?limit=1"},
    "groq": {"env": "GROQ_API_KEY",
             "url": "https://api.groq.com/openai/v1/models"},
}
CLERK = "clerk"
_KEYS = {**PROVIDERS,
         CLERK: {"env": "CLERK_SECRET_KEY",
                 "url": "https://api.clerk.com/v1/jwks"}}
CHECK_EVERY_S = 3600.0
TIMEOUT_S = 10.0
STATES = ("ok", "missing", "rejected", "error", "unchecked")

_lock = threading.Lock()
# provider → {"fp": hash of the key checked, "state", "at" (monotonic),
# "running": a check in flight}
_cache: dict[str, dict] = {}


def _headers(provider: str, key: str) -> dict[str, str]:
    if provider == "anthropic":
        return {"x-api-key": key, "anthropic-version": "2023-06-01"}
    return {"Authorization": f"Bearer {key}"}


def probe(provider: str, key: str) -> str:
    """One check of `key`: ok / rejected / error (never raises)."""
    req = urllib.request.Request(
        _KEYS[provider]["url"],
        headers={**_headers(provider, key), "Accept": "application/json",
                 "User-Agent": "cleocuts-status"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            return "ok" if 200 <= r.status < 300 else "error"
    except urllib.error.HTTPError as e:
        return "rejected" if e.code in (401, 403) else "error"
    except Exception:  # network, TLS, timeout
        return "error"


def _fingerprint(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()[:16]


def _run(provider: str, key: str, fp: str,
         check: Callable[[str, str], str]) -> None:
    try:
        state = check(provider, key)
    except Exception:
        state = "error"
    with _lock:
        entry = _cache.get(provider)
        if entry is not None and entry["fp"] == fp:
            entry.update(state=state if state in STATES else "error",
                         at=time.monotonic(), running=False)
    if state == "rejected":
        import logging
        line = (f"[keys] {_KEYS[provider]['env']} REJECTED by "
                f"{provider} (401/403) — set a valid key on Railway")
        print(line, flush=True)
        logging.getLogger("backend.provider_keys").error(line)


def state(provider: str, wait: bool = False,
          check: Callable[[str, str], str] | None = None) -> str:
    """The state of `provider`'s key (STATES). A check that is due
    starts in a background thread (`wait`: runs here instead)."""
    key = os.environ.get(_KEYS[provider]["env"], "").strip()
    if not key:
        return "missing"
    fp = _fingerprint(key)
    now = time.monotonic()
    with _lock:
        entry = _cache.get(provider)
        if entry is None or entry["fp"] != fp:
            entry = _cache[provider] = {"fp": fp, "state": "unchecked",
                                        "at": float("-inf"),
                                        "running": False}
        due = not entry["running"] and now - entry["at"] >= CHECK_EVERY_S
        if due:
            entry["running"] = True
        current = entry["state"]
    if due:
        args = (provider, key, fp, check or probe)
        if wait:
            _run(*args)
        else:
            threading.Thread(target=_run, args=args, daemon=True,
                             name=f"key-check-{provider}").start()
    if wait:
        with _lock:
            current = _cache[provider]["state"]
    return current


def states(wait: bool = False) -> dict[str, str]:
    """{provider: state} of every provider (not the sign-in service's)."""
    return {p: state(p, wait=wait) for p in PROVIDERS}


def bad(provider_state: str) -> bool:
    """A state GET /status alerts on: the key is missing or refused."""
    return provider_state in ("missing", "rejected")


def _reset_for_tests() -> None:
    with _lock:
        _cache.clear()
