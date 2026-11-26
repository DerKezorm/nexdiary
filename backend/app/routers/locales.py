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


#: The names these routes had in ``/openapi.json`` up to 0.12.0 (nexdiary's own router), kept so the description of the
#: interface stays as it was; the module only adds ``/template`` and the fields ``built_in``, ``own``.
OPERATION_IDS = {
    "list": "list_locales_api_locales_get",
    "read": "read_locale_api_locales__code__get",
    "upload": "upload_locale_api_locales__code__put",
    "remove": "delete_locale_api_locales__code__delete",
}
SUMMARIES = {
    "list": "Languages the operator added",
    "read": "The texts of one added language",
    "upload": "Add or replace a language (operator)",
    "remove": "Remove an added language (operator)",
}
SCHEMA_NAMES = {"LanguageEntry": "LocaleEntry", "LocaleEntry": "LocaleEntry"}

router = api.router(operator=require_operator, error=_refuse, operation_ids=OPERATION_IDS, summaries=SUMMARIES,
                    schema_names=SCHEMA_NAMES)
