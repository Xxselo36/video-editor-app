"""The terms and the privacy policy state some of the server's defaults as
numbers (web/src/lib/legal.ts): those pages are built without asking the
server. A default changed here has to change there too. The web's own test
(web/src/lib/legal.test.ts) holds the same from its side, but runs only
when web/ changes."""
from __future__ import annotations

import re

from conftest import REPO

from backend import accounts, exports, jobs, taskq, terms_text

LEGAL = (REPO / "web" / "src" / "lib" / "legal.ts").read_text(encoding="utf-8")


def _numbers(name: str) -> dict[str, float]:
    """`export const {name} = { a: 1, … } as const;`"""
    m = re.search(rf"export const {name} = {{([^}}]*)}} as const;", LEGAL)
    assert m, f"web/src/lib/legal.ts: no {name}"
    return {k: float(v) for k, v in re.findall(r"(\w+):\s*([\d.]+)", m[1])}


def test_videos_at_once(monkeypatch):
    """The terms for paid plans (backend/terms_text.py) name how many videos
    of one account are worked on at once."""
    monkeypatch.delenv("CLEO_MAX_ACTIVE_PER_USER", raising=False)
    text = " ".join(str(part) for s in terms_text.sections()
                    for block in s["blocks"] for part in block)
    said = re.search(r"Pro Konto verarbeiten wir bis zu (\d+) Videos", text)
    assert said and int(said[1]) == taskq.max_active_per_user()


def test_storage_days():
    assert _numbers("STORAGE_DAYS") == {"edit": jobs.edit_days(), "keep": jobs.keep_days()}


def test_video_rules():
    assert _numbers("VIDEO_RULES") == {"exports": exports.exports_per_video(),
                                       "minMinutes": accounts.min_charge_seconds() / 60}


def test_beta_grant():
    assert _numbers("BETA_GRANT") == {"minutes": accounts.beta_minutes(),
                                      "months": accounts.beta_months()}
