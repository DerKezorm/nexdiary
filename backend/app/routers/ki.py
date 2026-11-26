"""The AI of the shared module ki (``vendor/nexki``, plan "KI-Anbieter"): ``/api/server/ai`` for the operator (the
service for everybody, the main switch, the brakes, the hosts) and ``/api/me/ai`` for an account (its own switch,
where its text goes, "what went out"). The ways of before (``/api/ai``, ``/api/settings/ai``) stay in
``routers/ai.py`` with their forms and codes, over the same settings."""

from __future__ import annotations

from collections.abc import Iterator

from ..deps import DbSession, require_account, require_operator
from ..services.ai import CONFIG
from ..services.ki_store import KiStore
from ..vendor.nexki import api


def _store(db: DbSession) -> Iterator[KiStore]:
    yield KiStore(db)


# The module's ``ModelsIn`` is called ``AiModelsIn`` here, so nexdiary's own of 0.12.0 (``routers/ai.ModelsIn``) keeps
# its name in the description (E53).
router = api.router(config=CONFIG, store=_store, account=require_account, operator=require_operator,
                    schema_names={"ModelsIn": "AiModelsIn"})
