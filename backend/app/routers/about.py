"""Version and license (open to anybody), and whether a newer nexdiary is out: the routes of the shared module updates
(``vendor/nexupdates``), under ``/api/about`` as before.

An operator sees the state, switches the daily check and asks now; a member gets the same form as before with every
field empty and ``hidden`` (U15, U21) and never makes a question go out. The routes keep the names of 0.12.0 in the
description (E53): the operation ids are the same as FastAPI made them, the summaries are nexdiary's.
"""

from __future__ import annotations

from ..deps import require_account, require_operator
from ..models import OPERATOR
from ..services import updates
from ..vendor.nexupdates import api as updates_api

REPO_URL = updates.REPO_URL

#: The summaries of 0.12.0.
SUMMARIES = {
    "about": "About nexdiary",
    "update_state": "Whether a newer nexdiary is out (asked once a day)",
    "check_now": "Ask now, also with the daily check off",
    "switch": "Switch the daily check",
}


router = updates_api.router(
    account=require_account,
    operator=require_operator,
    is_operator=lambda account: getattr(account, "role", None) == OPERATOR,
    prefix="/api/about",
    tags=["about"],
    summaries=SUMMARIES,
)
