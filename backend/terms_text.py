"""The terms (AGB) for paid plans, once, for the page, the PDF and the mail
(ORDERS; the reviewed text is texts-rules.md 3, the order of its sections
there, too).

They are served only while billing is on: terms count as used as soon as
they can be read on the website, even if nobody has bought anything yet.
Section 10 is contract_texts' withdrawal notice, form and the two
paragraphs after it, not a copy of them.
"""
from __future__ import annotations

from typing import Any

# The day the terms last changed: "Stand" on the page, in the PDF's and
# the mail's text, and what an order stores with its own texts.
VERSION = "2026-12-22"


def sections() -> list[dict[str, Any]]:
    """[{key, title, blocks}] in the order they are read (blocks as
    contract_pdf.render takes them). Our name, address and mail come from
    operator_data; [placeholders] stay visible while they aren't set.

    TODO (ORDERS): the 15 sections of texts-rules.md 3; 4, 5, 6 and 15 as
    they are today (web/src/app/terms/page.tsx)."""
    return []
