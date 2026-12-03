"""The guards over ``/api/app/1``, the surface of the iPhone and iPad app (``vertrag-app1.md``). Taken over from
nextasks.

The app in the App Store and the servers out there are never updated at the same time. A renamed field nobody notices
in the browser stops every app already on its way.

When a change is really meant, the imprint is made anew: delete ``app1_contract.json`` and run this file. Adding a
field is allowed; taking one away needs ``/api/app/2`` beside it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.main import ROUTERS, app
from app.routers import app1, app1_more, app1_write

IMPRINT = Path(__file__).with_name("app1_contract.json")
PREFIX = "/api/app/1"
SHARING = f"{PREFIX}/sharing/"
PROMISED = (*app1.PROMISED, *app1_write.PROMISED, *app1_more.PROMISED)
#: The routes of the module geraete answer as its contract says (``tests/nexgeraete``), not by a model of nexdiary.
MODULE = {"/api/app/1/hello", "/api/app/1/pairing/{pairing_id}/key", "/api/app/1/pairing/code", "/api/app/1/devices",
          "/api/app/1/devices/{device_id}", "/api/app/1/device", "/api/app/1/push", "/api/app/1/push/kinds"}


def _route_paths(routes: list[Any]) -> set[str]:
    """Paths of routes, with those of included routers (FastAPI keeps them as one entry each)."""
    out: set[str] = set()
    for route in routes:
        if hasattr(route, "effective_route_contexts"):
            out |= {context.path for context in route.effective_route_contexts()}
        elif hasattr(route, "path"):
            out.add(route.path)
    return out


def _paths() -> set[str]:
    """Every address the app serves under the prefix, from the routers it includes. The module teilen's routes under
    ``/api/app/1/sharing`` are its contract's (``tests/nexteilen``)."""
    return {path for module in ROUTERS for path in _route_paths(module.router.routes)
            if path.startswith(PREFIX) and not path.startswith(SHARING)}


def _fields(schema: dict[str, Any], parts: dict[str, Any], before: str = "", seen: tuple[str, ...] = ()) -> set[str]:
    """Every field name of an answer, nested with a dot."""
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        if name in seen:
            return set()
        return _fields(parts[name], parts, before, (*seen, name))
    for kind in ("anyOf", "oneOf", "allOf"):
        if kind in schema:
            out: set[str] = set()
            for part in schema[kind]:
                out |= _fields(part, parts, before, seen)
            return out
    if schema.get("type") == "array":
        return _fields(schema.get("items", {}), parts, before, seen)
    out = set()
    for name, part in schema.get("properties", {}).items():
        path = f"{before}{name}"
        out.add(path)
        out |= _fields(part, parts, f"{path}.", seen)
    return out


def _fields_per_route() -> dict[str, list[str]]:
    described = app.openapi()
    parts = described.get("components", {}).get("schemas", {})
    out: dict[str, list[str]] = {}
    for path, ways in described["paths"].items():
        if not path.startswith(PREFIX) or path.startswith(SHARING):
            continue
        for method, way in ways.items():
            fields: set[str] = set()
            for status, answer in way.get("responses", {}).items():
                if status.startswith("2"):
                    schema = answer.get("content", {}).get("application/json", {}).get("schema", {})
                    fields |= _fields(schema, parts)
            out[f"{method.upper()} {path}"] = sorted(fields)
    return out


def test_the_surface_is_exactly_the_promised_one() -> None:
    there = _paths()
    promised = set(PROMISED)
    assert len(promised) == len(PROMISED), "An address is promised twice"
    assert there - promised == set(), f"Not in PROMISED: {sorted(there - promised)}"
    assert promised - there == set(), f"Promised but not reachable: {sorted(promised - there)}"


def test_the_sharing_module_answers_under_the_surface() -> None:
    routes = {path for path in _route_paths(app.routes) if path.startswith(SHARING)}
    assert routes, "The module teilen is not mounted under /api/app/1/sharing"


def test_every_promised_address_has_an_answer_shape() -> None:
    """Without one there would be nothing to keep, and the imprint would be empty. Only addresses that answer with a
    status or a file go without."""
    without = {key for key, fields in _fields_per_route().items()
               if not fields and key.split(" ", 1)[1] not in MODULE}
    assert without <= {
        "DELETE /api/app/1/days/{date}",
        "DELETE /api/app/1/days/{date}/draft",
        "DELETE /api/app/1/notes/{note_id}",
        "GET /api/app/1/photos/{photo_id}",
        "GET /api/app/1/photos/{photo_id}/preview",
        "DELETE /api/app/1/photos/{photo_id}",
        "DELETE /api/app/1/values/{value_id}",
        "DELETE /api/app/1/prompts/own/{question_id}",
        "DELETE /api/app/1/book/{job_id}",
        "GET /api/app/1/book/{job_id}/pdf",
        "DELETE /api/app/1/capsules/photos/{photo_id}",
        "DELETE /api/app/1/capsules/{capsule_id}",
        "POST /api/app/1/capsules/{capsule_id}/read",
        "GET /api/app/1/capsules/{capsule_id}/photos/{photo_id}",
        "GET /api/app/1/capsules/{capsule_id}/photos/{photo_id}/preview",
        "POST /api/app/1/shared/{owner}/{date}/seen",
        "PUT /api/app/1/shared/{owner}/{date}/heart",
        "DELETE /api/app/1/shared/{owner}/{date}/heart",
        "GET /api/app/1/shared/{owner}/{date}/photos/{photo_id}",
        "GET /api/app/1/shared/{owner}/{date}/photos/{photo_id}/preview",
        "GET /api/app/1/avatars/{account_id}",
    }, sorted(without)


def test_the_answer_shape_stays() -> None:
    now = _fields_per_route()
    if not IMPRINT.exists():
        IMPRINT.write_text(json.dumps(now, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    before: dict[str, list[str]] = json.loads(IMPRINT.read_text(encoding="utf-8"))
    vanished: dict[str, list[str]] = {}
    for key, fields in before.items():
        if key not in now:
            vanished[key] = ["(the whole address)"]
            continue
        missing = [field for field in fields if field not in now[key]]
        if missing:
            vanished[key] = missing
    assert not vanished, (
        "Fields vanished from an answer of the app's surface:\n"
        + "\n".join(f"  {key}: {', '.join(fields)}" for key, fields in sorted(vanished.items()))
        + "\n\n/api/app/1 is a promise. The field stays, or it needs /api/app/2."
    )


def test_the_imprint_really_measures_something() -> None:
    """An empty imprint would pass quietly. It must carry the core fields of the contract."""
    before = json.loads(IMPRINT.read_text(encoding="utf-8"))
    assert {"version", "server_id", "account.id", "account.name", "account.login", "account.avatar", "device.id",
            "features", "time_zone", "today", "note_day", "night.active", "profile.goal", "profile.language",
            "limits.changes_page", "limits.wait_seconds", "storage.used", "ai.available"} <= set(before["GET /api/app/1/me"])
    assert {"cursor", "more", "full", "items.kind", "items.id", "items.seq", "items.gone"} <= set(
        before["GET /api/app/1/changes"])
    assert {"cursor"} <= set(before["GET /api/app/1/wait"])
    assert {"outcome", "day.date", "day.page", "day.notes", "day.photos", "notes.id", "notes.text"} <= set(
        before["PUT /api/app/1/days/{date}"])
    assert {"outcome", "note.id", "note.date", "note.text", "note.updated_at", "notes.id"} <= set(
        before["PUT /api/app/1/notes/{note_id}"])
    assert len(before) >= len(PROMISED)
