"""Accounts whose deletion has begun, remembered until nothing of theirs can
knock any more (backend/account_deletion.py carries it out).

One JSON object per account in the accounts database's `meta` table, key
"gone:<user id>":

    at              when it began
    contract        the subscription that ends with it, if one ran
    to, lang        where its confirmation goes, until that is queued
    signed_out      Clerk doesn't have the account any more
    done_at         everything is gone. The row stays KEEP_S longer
    tries, next_at  the minute loop's

While the row is there the account can't be used and nobody makes it anew:
no request signs in with it (auth asks known()), and its `users` row isn't
written again (accounts._new_user_tx reads this row in its transaction).
Without it a session token that is good for another minute, or a page left
open that asks GET /me, would make the account a second time, for nobody.

Only an id and times, and for as long as a contract's confirmation waits its
address. Imported by accounts and auth, so it imports accounts inside its
functions.
"""
from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from typing import Any

PREFIX = "gone:"
# Longer than anything the account could still show: a media token is good
# on its day and the next, a part of an upload can be sent for six hours.
KEEP_S = 2 * 86400.0
# How old this process's own knowledge may get. One request then waits for
# a small read; a deletion begun by another process (a deploy) is known
# here by then.
READ_EVERY_S = 10.0

_lock = threading.Lock()
_known: frozenset[str] = frozenset()
_changes = 0                    # how often this process changed it itself
_asked_at = float("-inf")       # monotonic


# ── what this process knows ──────────────────────────────────────────


def known(user_id: str) -> bool:
    """Has this account's deletion begun? From memory, for the event loop;
    refresh() first when it is time_to_read()."""
    return user_id in _known


def time_to_read() -> bool:
    """Yes for one caller every READ_EVERY_S, whatever becomes of its
    reading: the others go on with what is known."""
    global _asked_at
    now = time.monotonic()
    with _lock:
        if now - _asked_at < READ_EVERY_S:
            return False
        _asked_at = now
        return True


def refresh() -> None:
    """Read which accounts are going. Never raises: while the database
    doesn't answer, what was known stays."""
    global _known
    try:
        while True:
            before = _changes
            ids = frozenset(row["id"] for row in _rows())
            with _lock:
                if _changes == before:      # else: begun while we read
                    _known = ids
                    return
    except Exception as e:
        print(f"[accounts] accounts that are going not read: "
              f"{type(e).__name__}", flush=True)


def _learn(user_id: str, gone: bool) -> None:
    global _known, _changes
    with _lock:
        _changes += 1
        _known = _known | {user_id} if gone else _known - {user_id}


# ── the rows ─────────────────────────────────────────────────────────


def _parsed(key: str, value: str) -> dict[str, Any]:
    try:
        row = json.loads(value)
    except ValueError:
        row = None
    return {**(row if isinstance(row, dict) else {}),
            "id": key[len(PREFIX):]}


def _rows() -> list[dict[str, Any]]:
    from backend import accounts
    return [_parsed(r["key"], r["value"]) for r in accounts._read(
        "SELECT key, value FROM meta WHERE key LIKE ?", (PREFIX + "%",))]


def in_tx(conn: Any, user_id: str) -> dict[str, Any] | None:
    """The account's row, read in the caller's transaction."""
    row = conn.execute("SELECT value FROM meta WHERE key = ?",
                       (PREFIX + user_id,)).fetchone()
    return _parsed(PREFIX + user_id, row["value"]) if row else None


def get(user_id: str) -> dict[str, Any] | None:
    from backend import accounts
    value = accounts.meta_get(PREFIX + user_id)
    return _parsed(PREFIX + user_id, value) if value is not None else None


def begin(user_id: str, now: float, **fields: Any) -> dict[str, Any]:
    """Write down that the account goes, from here on for good. The row; the
    one that is there when it had begun already. Under the account's own
    lock: whoever is just making its `users` row is done with it, or finds
    this row."""
    from backend import accounts

    def _do(conn: Any) -> dict[str, Any]:
        had = in_tx(conn, user_id)
        if had is not None:
            return had
        row = {"at": now, "tries": 0, "next_at": now,
               **{k: v for k, v in fields.items() if v is not None}}
        _put(conn, user_id, row)
        return {**row, "id": user_id}
    row = accounts._tx(_do, lock_key=f"user:{user_id}")
    _learn(user_id, True)
    return row


def note(user_id: str, **fields: Any) -> dict[str, Any] | None:
    """Change these fields (None takes one out); the row then, None when it
    is gone."""
    from backend import accounts

    def _do(conn: Any) -> dict[str, Any] | None:
        had = in_tx(conn, user_id)
        if had is None:
            return None
        row = {k: v for k, v in {**had, **fields}.items()
               if v is not None and k != "id"}
        _put(conn, user_id, row)
        return {**row, "id": user_id}
    return accounts._tx(_do, lock_key=f"user:{user_id}")


def _put(conn: Any, user_id: str, row: dict[str, Any]) -> None:
    conn.execute("INSERT INTO meta (key, value) VALUES (?, ?) "
                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                 (PREFIX + user_id, json.dumps(row, sort_keys=True)))


def forget(user_id: str, unless: Callable[[Any], bool] | None = None
           ) -> bool:
    """The account doesn't go after all, or nothing of it can come any more.
    `unless(conn)`, asked under the account's lock: then it stays written
    down, and False."""
    from backend import accounts

    def _do(conn: Any) -> bool:
        if unless is not None and unless(conn):
            return False
        conn.execute("DELETE FROM meta WHERE key = ?", (PREFIX + user_id,))
        return True
    if not accounts._tx(_do, lock_key=f"user:{user_id}"):
        return False
    _learn(user_id, False)
    return True


def due(now: float) -> list[dict[str, Any]]:
    """The rows the minute loop should look at, the longest waiting
    first."""
    return sorted((r for r in _rows() if (r.get("next_at") or 0) <= now),
                  key=lambda r: r.get("next_at") or 0)


def _reset_for_tests() -> None:
    global _known, _asked_at
    with _lock:
        _known, _asked_at = frozenset(), float("-inf")
