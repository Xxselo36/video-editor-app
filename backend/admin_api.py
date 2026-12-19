"""The owner's admin API (phase 2, backend plan §5.9): the dashboard's
overview, the beta list, users and running / failed videos, on `router`,
which backend/main.py includes in the app.

The seam (WP0b): the router has no routes yet. WP3 adds them, each behind
the owner's sign-in or the admin token (require_owner), answering with
Cache-Control: no-store and e-mail addresses only in JSON bodies. The
existing /admin/* routes stay in backend/main.py (admin token only).
"""
from __future__ import annotations

from fastapi import APIRouter

router = APIRouter()
