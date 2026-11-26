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


router = api.router(config=CONFIG, store=_store, account=require_account, operator=require_operator)

# TODO ki 0.1.0: the module's router takes no ``schema_names`` (E53); its ``ModelsIn`` has the name of nexdiary's own
# schema of 0.12.0 (``routers/ai.ModelsIn``), and FastAPI would rename both in the description. Until the module can
# name it, its two model lists stay out of the description (they work all the same), so the old one keeps its name
# (question 5 in einst-fragen/nexdiary-module.md).
for _route in router.routes:
    if getattr(_route, "path", "").endswith("/models"):
        _route.include_in_schema = False  # type: ignore[attr-defined]
