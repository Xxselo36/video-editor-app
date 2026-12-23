"""Minutes and exports the owner gives back (CHANGE; texts-rules.md 7, no. 2
and 5): after an outage, or for a finished video with a fault of ours.

    POST /admin/credits/minutes   {user_id, minutes, period, reason}
    POST /admin/credits/export    {job_id}
"""
from __future__ import annotations

from typing import Any

from fastapi import Depends, Request

from backend import contract_deps
from backend.admin_api import require_owner
from backend.auth import User

router = contract_deps.router()


@router.post("/admin/credits/minutes")
async def credit_minutes(request: Request, who: User = Depends(require_owner)
                         ) -> dict[str, Any]:
    """Minutes for an account, in the month that runs ("now") or in its next
    paid one ("next") → the account's credits. 400 invalid_payload
    {field} · 404 not_found.

    TODO (CHANGE): contracts.credit_add; accounts counts them
    (contracts.credit_seconds_tx)."""
    await contract_deps.json_body(request)
    raise contract_deps.not_built()


@router.post("/admin/credits/export")
async def credit_export(request: Request, who: User = Depends(require_owner)
                        ) -> dict[str, Any]:
    """One more export for a video → {exports_left}. 404 not_found.

    TODO (CHANGE)."""
    await contract_deps.json_body(request)
    raise contract_deps.not_built()
