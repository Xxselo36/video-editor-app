"""The admin token of the /admin/* routes (backend/main.py
_require_admin) and the owner's admin API's router (backend/admin_api.py,
phase 2): 404 while CLEO_ADMIN_TOKEN is unset, 401 for a wrong token —
also for one with characters beyond ASCII, which used to end in a
TypeError (500) — and the router mounted on the app."""
from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TOKEN = "s3cret"
# The token-only routes (method, path).
ADMIN_ROUTES = [("GET", "/admin/costs"), ("GET", "/admin/metrics"),
                ("GET", "/admin/queue"), ("GET", "/admin/capacity"),
                ("POST", "/admin/sentry-test")]


def _call(client, method, path, token=None):
    headers = {} if token is None else {"X-Admin-Token": token}
    return client.request(method, path, headers=headers)


@pytest.mark.parametrize("method,path", ADMIN_ROUTES)
def test_unset_wrong_and_right_token(client, monkeypatch, method, path):
    assert _call(client, method, path, TOKEN).status_code == 404   # unset
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    assert _call(client, method, path).status_code == 401
    r = _call(client, method, path, "nope")
    assert (r.status_code, r.json()["code"]) == (401, "bad_admin_token")
    # beyond ASCII (the header's bytes as they came): a wrong token, not a 500
    for raw in ("töken".encode(), b"\xff\xfe", TOKEN.encode() + b"\xe9"):
        r = _call(client, method, path, raw)
        assert (r.status_code, r.json()["code"]) == (401, "bad_admin_token")


def test_the_right_token_opens_the_costs(client, monkeypatch):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    assert _call(client, "GET", "/admin/costs", TOKEN).status_code == 200


def test_a_token_beyond_ascii_compares_as_bytes(client, monkeypatch):
    """As auth._admin_user (the service user's sign-in): the header's
    bytes against the token's UTF-8."""
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "pässwort")
    assert _call(client, "GET", "/admin/costs",
                 "pässwort".encode()).status_code == 200
    assert _call(client, "GET", "/admin/costs",
                 "passwort").status_code == 401


def test_the_owners_admin_router_is_mounted(tmp_path):
    """backend.main includes backend/admin_api.py's router: a route added
    to it before the app is built answers on the app (a fresh process,
    so the suite's app stays as it is)."""
    code = textwrap.dedent("""
        from backend import admin_api
        admin_api.router.add_api_route(
            "/admin/_mounted", lambda: {"mounted": True})
        import backend.main as M
        from fastapi.testclient import TestClient
        r = TestClient(M.app).get("/admin/_mounted")
        print("MOUNTED", r.status_code, r.json())
    """)
    env = {"PATH": os.environ.get("PATH", ""),
           "HOME": os.environ.get("HOME", str(tmp_path)),
           "CLEO_JOB_DB": str(tmp_path / "jobs.db"),
           "CLEO_WORK_ROOT": str(tmp_path / "work"),
           "CLEO_TMP_ROOT": str(tmp_path / "tmp"),
           "CLEO_MIN_FREE_GB": "0",
           # empty, not unset: load_dotenv must not fill it from a .env
           "SENTRY_DSN": ""}
    out = subprocess.run([sys.executable, "-c", code], cwd=REPO, env=env,
                         capture_output=True, text=True, timeout=180)
    assert out.returncode == 0, out.stderr[-3000:]
    assert "MOUNTED 200 {'mounted': True}" in out.stdout
