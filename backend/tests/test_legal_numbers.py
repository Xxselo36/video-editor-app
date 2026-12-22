"""The terms and the privacy policy state some of the server's defaults as
numbers (web/src/lib/legal.ts): those pages are built without asking the
server. A default changed here has to change there too. The web's own test
(web/src/lib/legal.test.ts) holds the same from its side, but runs only
when web/ changes."""
from __future__ import annotations

import re

from conftest import REPO

from backend import accounts, exports, jobs

LEGAL = (REPO / "web" / "src" / "lib" / "legal.ts").read_text(encoding="utf-8")


def _numbers(name: str) -> dict[str, float]:
    """`export const {name} = { a: 1, … } as const;`"""
    m = re.search(rf"export const {name} = {{([^}}]*)}} as const;", LEGAL)
    assert m, f"web/src/lib/legal.ts: no {name}"
    return {k: float(v) for k, v in re.findall(r"(\w+):\s*([\d.]+)", m[1])}


def test_storage_days():
    assert _numbers("STORAGE_DAYS") == {"edit": jobs.edit_days(), "keep": jobs.keep_days()}


def test_video_rules():
    assert _numbers("VIDEO_RULES") == {"exports": exports.exports_per_video(),
                                       "minMinutes": accounts.min_charge_seconds() / 60}


def test_beta_grant():
    assert _numbers("BETA_GRANT") == {"minutes": accounts.beta_minutes(),
                                      "months": accounts.beta_months()}
