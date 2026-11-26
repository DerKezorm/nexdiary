"""E53: the description of nexdiary's interface keeps every name it had on the branch ``konten``: each route there is
still there with its operationId and summary, each schema with its name (``tests/openapi/konten-names.json``, taken
from ``app.openapi()`` of that branch). New routes, schemas and optional fields may come. Where a summary changed
because the route does something else now, it is named here."""

from __future__ import annotations

import json
from pathlib import Path

from app.main import app

BEFORE = json.loads((Path(__file__).parent / "openapi" / "konten-names.json").read_text(encoding="utf-8"))

#: Summaries that say what the route does now, which is not what it did (deleting keeps the account 30 days).
CHANGED_WITH_THE_ROUTE = {
    "DELETE /api/accounts/{account_id}": "Delete an account (30 days to bring it back)",
}


def _now() -> dict[str, dict[str, str | None]]:
    spec = app.openapi()
    return {f"{method.upper()} {path}": {"operationId": op.get("operationId"), "summary": op.get("summary")}
            for path, item in spec["paths"].items() for method, op in item.items()
            if method in ("get", "put", "post", "delete", "patch")}


def test_every_route_of_before_keeps_its_operation_id_and_summary() -> None:
    now = _now()
    missing = sorted(set(BEFORE["operations"]) - set(now))
    assert missing == []
    changed = {
        route: (before, now[route]) for route, before in BEFORE["operations"].items()
        if now[route]["operationId"] != before["operationId"]
        or now[route]["summary"] != CHANGED_WITH_THE_ROUTE.get(route, before["summary"])
    }
    assert changed == {}


def test_every_schema_of_before_keeps_its_name() -> None:
    names = set(app.openapi()["components"]["schemas"])
    assert sorted(set(BEFORE["schemas"]) - names) == []
