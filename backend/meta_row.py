"""One JSON object in the accounts database's `meta` table that every
request asks for: kept in the process for a while, never in the way when
the database doesn't answer. Used by stripe_store.py, sale_switch.py and
lost_sign_ins.py."""
from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from typing import Any

from backend import accounts

READ_EVERY_S = 30.0
# Never read yet and the database didn't answer: no knowledge, so ask again
# soon.
_UNKNOWN_S = 2.0


class MetaRow:
    """`name`: the row's key in `meta`, or None while there is none. The
    process that writes sees the change at once, others after READ_EVERY_S
    at the latest.

    A read may wait as long as the database does (30 s for a connection):
    never on the event loop. While one thread waits the others go on with
    what was known."""

    def __init__(self, name: Callable[[], str | None]) -> None:
        self._name = name
        self._lock = threading.Lock()
        # (good until, the row's key, the object): the last one read.
        self._last: tuple[float, str, dict[str, Any]] | None = None
        self._asking = False

    def read(self, fresh: bool = False) -> dict[str, Any]:
        """{} when there is no row, and while the database doesn't answer
        and we never knew it. Never raises."""
        name = self._name()
        if name is None:
            return {}
        with self._lock:
            had = self._last if self._last and self._last[1] == name else None
            if had and not fresh and (time.monotonic() < had[0]
                                      or self._asking):
                return had[2]
            self._asking = True
        row, good_for = had[2] if had else {}, READ_EVERY_S
        try:
            got = json.loads(accounts.meta_get(name) or "{}")
            row = got if isinstance(got, dict) else {}
        except Exception as e:
            print(f"[billing] settings not read: {type(e).__name__}",
                  flush=True)
            if had is None:
                good_for = _UNKNOWN_S
        finally:
            with self._lock:
                self._asking = False
        with self._lock:
            self._last = (time.monotonic() + good_for, name, row)
        return row

    def write(self, **fields: Any) -> dict[str, Any]:
        """Change these fields (None takes one out); the object then."""
        name = self._name()
        if name is None:
            raise LookupError("no row to write to")
        row = {k: v for k, v in {**self.read(fresh=True), **fields}.items()
               if v is not None}
        accounts.meta_set(name, json.dumps(row, sort_keys=True))
        with self._lock:
            self._last = (time.monotonic() + READ_EVERY_S, name, row)
        return row

    def forget(self) -> None:
        with self._lock:
            self._last = None
