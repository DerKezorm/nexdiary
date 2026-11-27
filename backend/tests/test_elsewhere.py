"""nexdiary as a guest of the other nex apps (module verbinden, Runde 2 V19, Entwurf): the events of a day from nextime
and the tasks done on it from nextasks for the look back, people from nexfolk by name. Against a stand-in of the
connection (``nexverbinden.call``) that answers as the partners' ``/api/v1`` does; the connection itself (start,
consent, tokens) is the module's contract (``tests/nexverbinden``).

What is held: the purposes nexdiary uses are the catalog's; only the signed-in account's connection is asked; a partner
that is not connected is left out, one that fails says so; only what the day is about comes back (tasks done on the
day in the person's zone), of people only their names; nothing reaches the log."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.models import Account
from app.routers import elsewhere
from app.services import logs
from app.services.verbinden_store import CONFIG
from app.vendor import nexverbinden
from app.vendor.nexverbinden import reach

DAY = "2026-10-06"


class Partners:
    def __init__(self) -> None:
        self.asked: list[tuple[Any, str, str, dict[str, Any]]] = []
        self.connected = {"nextime", "nextasks", "nexfolk"}
        self.down: set[str] = set()

    def call(self, store: Any, config: Any, account_id: Any, partner: str, method: str, path: str, now: Any, *,
             body: Any = None, params: dict[str, str] | None = None) -> reach.Answer:
        self.asked.append((account_id, partner, path, dict(params or {})))
        if partner not in self.connected:
            raise nexverbinden.Refused("not_connected")
        if partner in self.down:
            raise nexverbinden.Refused("unreachable")
        if partner == "nextime":
            # As nextime: [start, end) with days as midnight; an empty range is refused.
            if path == "/api/v1/events" and (params or {}).get("end", "") <= (params or {}).get("start", ""):
                return reach.Answer(422, {"detail": {"code": "invalid_range"}}, "")
            return reach.Answer(200, {"events": [
                {"title": "Zahnarzt", "start": "2026-10-06T08:00:00Z", "end": "2026-10-06T09:00:00Z",
                 "all_day": False, "location": "Praxis Qx", "calendar_id": 1}]}, "")
        if partner == "nextasks":
            return reach.Answer(200, {"tasks": [
                {"title": "Fahrrad flicken", "completed": True, "completed_at": "2026-10-06T16:30:00Z"},
                {"title": "Gestern erledigt", "completed": True, "completed_at": "2026-10-05T16:30:00Z"},
                {"title": "Noch offen", "completed": False, "completed_at": None}], "as_of": "x"}, "")
        return reach.Answer(200, {"people": [{"id": "p1", "name": "Mia Muster", "emails": ["mia@example.com"]}],
                                  "more": False}, "")


@pytest.fixture
def partners(monkeypatch: pytest.MonkeyPatch) -> Iterator[Partners]:
    fake = Partners()
    monkeypatch.setattr(elsewhere.nexverbinden, "call", fake.call)
    yield fake


def test_the_purposes_are_the_catalog_s_and_only_these_partners_have_a_card() -> None:
    uses = {partner: set(nexverbinden.catalog.CATALOG.uses("nexdiary", partner)) for partner in CONFIG.in_use}
    assert uses == {"nextime": {"calendars.read"}, "nextasks": {"tasks.read"}, "nexfolk": {"people.read"}}
    assert set(CONFIG.in_use) == {"nextime", "nextasks", "nexfolk"}


def test_the_day_brings_its_events_and_the_tasks_done_on_it(client: TestClient, account: Account,
                                                             partners: Partners) -> None:
    client.put("/api/me/preferences", json={"timezone": "Europe/Berlin"})
    answer = client.get("/api/elsewhere/day", params={"date": DAY}).json()
    assert answer["nextime"] == {"problem": None, "items": [
        {"title": "Zahnarzt", "start": "2026-10-06T08:00:00Z", "end": "2026-10-06T09:00:00Z", "all_day": False}]}
    assert answer["nextasks"] == {"problem": None, "items": [{"title": "Fahrrad flicken", "at": "18:30"}]}
    assert answer["nexfolk"] is False, "no connection with nexfolk made here (the stand-in only answers calls)"
    asked = {partner: (path, params) for _, partner, path, params in partners.asked}
    assert asked["nextime"] == ("/api/v1/events", {"start": DAY, "end": "2026-10-07"})
    assert asked["nextasks"][0] == "/api/v1/tasks" and asked["nextasks"][1]["state"] == "completed"
    assert {account_id for account_id, *_ in partners.asked} == {account.id}


def test_the_tasks_of_a_day_long_ago_are_found_behind_the_first_page(client: TestClient, account: Account,
                                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    """nextasks gives what was done since the day by list place, a page at a time: the day's tasks can stand behind
    hundreds done later."""
    later = [{"title": f"Später {n}", "completed": True, "completed_at": "2026-11-20T10:00:00Z"} for n in range(600)]
    every = [*later, {"title": "Fahrrad flicken", "completed": True, "completed_at": "2026-10-06T16:30:00Z"}]
    asked: list[dict[str, str]] = []

    def call(store: Any, config: Any, account_id: Any, partner: str, method: str, path: str, now: Any, *,
             body: Any = None, params: dict[str, str] | None = None) -> reach.Answer:
        if partner != "nextasks":
            raise nexverbinden.Refused("not_connected")
        wanted = dict(params or {})
        asked.append(wanted)
        start, size = int(wanted.get("cursor") or 0), int(wanted["limit"])
        more = start + size < len(every)
        return reach.Answer(200, {"tasks": every[start:start + size], "as_of": "x",
                                  "next_cursor": str(start + size) if more else None}, "")

    monkeypatch.setattr(elsewhere.nexverbinden, "call", call)
    client.put("/api/me/preferences", json={"timezone": "Europe/Berlin"})
    answer = client.get("/api/elsewhere/day", params={"date": DAY}).json()
    assert answer["nextasks"] == {"problem": None, "items": [{"title": "Fahrrad flicken", "at": "18:30"}]}
    assert [wanted.get("cursor") for wanted in asked] == [None, "500"]


def test_a_partner_not_connected_is_left_out_and_one_that_fails_says_so(client: TestClient, account: Account,
                                                                       partners: Partners) -> None:
    partners.connected = {"nextasks"}
    partners.down = {"nextasks"}
    answer = client.get("/api/elsewhere/day", params={"date": DAY}).json()
    assert answer["nextime"] is None
    assert answer["nextasks"] == {"problem": "unreachable", "items": []}
    assert client.get("/api/elsewhere/people", params={"q": "Mia"}).json() == {"nexfolk": None}


def test_people_come_by_name_only(client: TestClient, account: Account, partners: Partners) -> None:
    answer = client.get("/api/elsewhere/people", params={"q": "Mia"}).json()
    assert answer == {"nexfolk": {"problem": None, "items": [{"id": "p1", "name": "Mia Muster"}]}}
    assert partners.asked[-1][1:] == ("nexfolk", "/api/v1/people", {"q": "Mia", "limit": "10"})
    # A person whose id no mention could hold (V33, ``diary.MENTION``) is left out.
    real_call = partners.call

    def odd(*args: Any, **kwargs: Any) -> reach.Answer:
        real_call(*args, **kwargs)
        return reach.Answer(200, {"people": [{"id": "a b)", "name": "Odd"}, {"id": "p2", "name": " Lou  Leh "}]}, "")

    partners.call = odd  # type: ignore[method-assign]
    elsewhere.nexverbinden.call = odd  # type: ignore[attr-defined]
    answer = client.get("/api/elsewhere/people", params={"q": "o"}).json()
    assert answer == {"nexfolk": {"problem": None, "items": [{"id": "p2", "name": "Lou Leh"}]}}


def test_nothing_of_the_partners_reaches_the_log(client: TestClient, account: Account, partners: Partners) -> None:
    logs.set_mode("trace", 30)
    try:
        client.get("/api/elsewhere/day", params={"date": DAY})
        client.get("/api/elsewhere/people", params={"q": "Mia"})
        written = logs.log_file().read_text(encoding="utf-8")
    finally:
        logs.set_mode(logs.DEFAULT_MODE)
    for word in ("Zahnarzt", "Fahrrad", "Mia Muster", "mia@example.com", "Praxis Qx"):
        assert word not in written, word


def test_a_date_to_come_is_refused_and_nobody_is_asked(client: TestClient, account: Account,
                                                       partners: Partners) -> None:
    assert client.get("/api/elsewhere/day", params={"date": "2999-01-01"}).status_code == 422
    assert client.get("/api/elsewhere/day", params={"date": DAY}, headers={}).status_code == 200
    assert TestClient(client.app).get("/api/elsewhere/day", params={"date": DAY}).status_code == 401


def test_the_other_apps_reach_the_routes_between_apps_without_a_tab(client: TestClient, account: Account) -> None:
    """Token, revoke and retire are called by the other nex apps (no tab of nexdiary's pages); a start and the consent
    are a page's and keep the guard."""
    with TestClient(client.app, base_url="http://testserver") as program:
        for path in ("/api/connect/token", "/api/connect/revoke", "/api/connect/retire"):
            answer = program.post(path, data={"grant_type": "refresh_token", "refresh_token": "nope", "token": "nope"})
            assert "client_required" not in answer.text, path
        page = program.post("/api/connect/partners/nextime/start", json={})
        assert page.status_code == 400 and page.json()["detail"]["code"] == "client_required"
