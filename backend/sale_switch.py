"""The owner's switch for the sale (POST /admin/sale, backend/orders.py
set_sale): started once, paused and gone on with as often as needed. With
a live key nobody but the testers is shown plans or can order before it was
started (GET /billing/config, which is public, names the prices and us all
the same). A sandbox key doesn't ask it: there only testers buy anyway."""
from __future__ import annotations

from backend.meta_row import MetaRow

_row = MetaRow(lambda: "sale")
read, _reset_for_tests = _row.read, _row.forget


def started() -> bool:
    return bool(read().get("started_at"))


def paused() -> bool:
    return bool(read().get("paused"))


def put(on: bool, now: float, by: str) -> None:
    """Start the sale or go on with it; or pause it. `by`: the account of
    whoever did it."""
    had = _row.read(fresh=True)
    _row.write(started_at=had.get("started_at") or (now if on else None),
               paused=None if on else True, changed_at=now, by=by)
