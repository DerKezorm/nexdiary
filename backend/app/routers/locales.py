"""The operator's own languages, for the card "Sprachen" and the language menus: the routes of the shared module
``sprachen`` under ``/api/locales``, the paths of 0.12.0.

Readable without signing in: the sign-in page is shown in the chosen language too, and the texts are the same for
everybody. Adding and removing is the operator's. A refusal has nexdiary's form (``errors.error``).
"""

from __future__ import annotations

from typing import Any

from ..deps import require_operator
from ..errors import error
from ..services import locales  # noqa: F401 - configures the module before its routes are made
from ..vendor.nexsprachen import api


def _refuse(code: str, message: str, status: int, values: dict[str, Any]) -> Exception:
    return error(code, message, status, **values)


router = api.router(operator=require_operator, error=_refuse)
