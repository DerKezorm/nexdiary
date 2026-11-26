"""nexdiary's AI tools (the shared module mcp; plan "MCP-Modul", section "nexdiary: Werkzeuge und Verschlüsselung",
decisions 9 and 10). The module's own contract runs in ``tests/nexmcp``; here what is nexdiary's:

- without the extra "Einträge lesen" a key has only ``diary_overview`` (numbers, no text) and, writing, ``add_note``;
  a tool that needs the extra answers like an unknown one; a program gets the extra only on the consent page;
- a key sees its own diary and nothing else: a day of another person, a day another person shared, the answers of
  others to the family question and time capsules never come out of any tool, not even by searching;
- no content in a log line, also at the deepest level of the log;
- a day locked for good takes no note; the same id twice keeps one note;
- the arguments of a request waiting for approval and its answer are sealed in the database;
- the routes of programs need no tab of nexdiary's pages, the consent does.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app import clock
from app.config import get_settings
from app.db import SessionLocal
from app.main import app
from app.models import Account, Note
from app.services import family, logs

from .conftest import make_account, new_client

NOON = datetime(2026, 10, 9, 12, 0, tzinfo=UTC)
DAY = "2026-10-09"
EARLIER = "2026-10-05"
ALL_SIX = {"diary_overview", "list_days", "read_day", "search_entries", "list_values", "add_note", "request_status"}


@dataclass
class Diary:
    operator: TestClient
    owner: TestClient
    other: TestClient
    owner_id: int
    other_id: int
    word: str


@pytest.fixture
def diary(client: TestClient, operator: Account, monkeypatch: pytest.MonkeyPatch) -> Iterator[Diary]:
    """MCP switched on; ``owner`` and ``other`` with a note each on the same days, in the server's zone (UTC) at noon."""
    monkeypatch.setattr(clock, "now", lambda: NOON)
    monkeypatch.setattr(family, "server_zone", lambda: ZoneInfo("UTC"))
    assert client.put("/api/connections/interfaces", json={"mcp": True}).status_code == 200
    owner_row, other_row = make_account("owner"), make_account("other")
    owner, other = new_client(owner_row), new_client(other_row)
    for browser in (owner, other):
        assert browser.put("/api/me/preferences", json={"timezone": "UTC"}).status_code == 200
    word = "Qx" + secrets.token_hex(5) + "Zy"
    try:
        yield Diary(client, owner, other, owner_row.id, other_row.id, word)
    finally:
        owner.close()
        other.close()


def key(browser: TestClient, *, right: str = "read", entries: bool = False) -> str:
    made = browser.post("/api/connections/keys", json={"kind": "mcp", "name": "Probe", "right": right,
                                                       "options": {"entries": entries}})
    assert made.status_code == 201, made.text
    return str(made.json()["secret"])


def rpc(secret: str, method: str, params: dict[str, Any] | None = None) -> Any:
    with TestClient(app, base_url="http://testserver") as program:
        return program.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
                            headers={"Authorization": f"Bearer {secret}"})


def call(secret: str, name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    answer = rpc(secret, "tools/call", {"name": name, "arguments": args or {}})
    assert answer.status_code == 200, answer.text
    return answer.json()["result"]


def names(secret: str) -> set[str]:
    return {tool["name"] for tool in rpc(secret, "tools/list").json()["result"]["tools"]}


def note(browser: TestClient, text: str, day: str = DAY) -> None:
    assert browser.post("/api/notes", json={"id": str(uuid.uuid4()), "text": text, "date": day}).status_code == 201


def page(browser: TestClient, title: str, text: str, day: str = DAY) -> None:
    assert browser.put(f"/api/days/{day}", json={"title": title, "text": text}).status_code == 200


def everything(secret: str, day: str = DAY, query: str = "") -> str:
    """What every tool of the key gives about the own diary, as one text."""
    answers = [call(secret, "diary_overview"), call(secret, "list_days"), call(secret, "read_day", {"date": day}),
               call(secret, "list_values")]
    if query:
        answers.append(call(secret, "search_entries", {"query": query}))
    return json.dumps(answers, ensure_ascii=False)


# --- the extra "Einträge lesen" ---------------------------------------------------------------------------------------


def test_without_the_extra_a_key_has_numbers_and_add_note_and_no_text(diary: Diary) -> None:
    note(diary.owner, f"Heute {diary.word}")
    reading = key(diary.owner)
    assert names(reading) == {"diary_overview", "request_status"}
    assert names(key(diary.owner, right="write")) == {"diary_overview", "add_note", "request_status"}
    overview = call(reading, "diary_overview")
    assert not overview["isError"]
    assert overview["structuredContent"]["days_without_page"] == [] or all(
        set(entry) == {"date", "notes"} for entry in overview["structuredContent"]["days_without_page"])
    assert diary.word not in json.dumps(overview)
    unknown = call(reading, "read_day", {"date": DAY})
    assert unknown["isError"] and unknown["content"][0]["text"] == "No tool called 'read_day'."
    assert names(key(diary.owner, right="write", entries=True)) == ALL_SIX


def test_the_overview_counts_days_without_a_page_and_shows_none_of_their_notes(diary: Diary) -> None:
    note(diary.owner, f"Gestern {diary.word}", EARLIER)
    page(diary.owner, "Ein Tag", "Geschrieben.")
    shown = call(key(diary.owner), "diary_overview")["structuredContent"]
    assert shown["today"] == DAY and shown["days_written"] == 1 and shown["since"] == EARLIER
    assert shown["days_without_page"] == [{"date": EARLIER, "notes": 1}]


def test_a_program_gets_the_extra_only_where_the_consent_page_gave_it(diary: Diary) -> None:
    import base64
    import hashlib
    from urllib.parse import parse_qs, urlsplit

    redirect = "http://127.0.0.1:33418/callback"
    with TestClient(app, base_url="http://testserver") as program:
        client_id = program.post("/api/oauth/register", json={"client_name": "Probe", "redirect_uris": [redirect]}
                                 ).json()["client_id"]

        def connect(**choice: Any) -> str:
            verifier = secrets.token_urlsafe(48)
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
            params = {"client_id": client_id, "redirect_uri": redirect, "response_type": "code",
                      "code_challenge": challenge, "code_challenge_method": "S256", "state": "s"}
            shown = diary.owner.get("/api/oauth/authorize", params=params).json()
            assert shown["extras"] == ["entries"]
            agreed = diary.owner.post("/api/oauth/authorize", json={**params, "allow": True, **choice})
            assert agreed.status_code == 200, agreed.text
            code = parse_qs(urlsplit(agreed.json()["redirect"]).query)["code"][0]
            traded = program.post("/api/oauth/token", data={
                "grant_type": "authorization_code", "code": code, "redirect_uri": redirect, "client_id": client_id,
                "code_verifier": verifier})
            assert traded.status_code == 200, traded.text
            return str(traded.json()["access_token"])

        assert "read_day" not in names(connect())
        assert "read_day" in names(connect(options={"entries": True}))


# --- only the own diary -----------------------------------------------------------------------------------------------


def test_another_person_s_days_shared_or_not_never_come_out(diary: Diary) -> None:
    page(diary.other, f"Geheim {diary.word}", f"Was nur ich weiß: {diary.word}", EARLIER)
    note(diary.other, f"Notiz {diary.word}", EARLIER)
    shared = diary.other.put(f"/api/days/{EARLIER}/shares", json={"to": [diary.owner_id], "with_values": True,
                                                                  "with_notes": True})
    assert shared.status_code == 200, shared.text
    assert diary.owner.get("/api/shares").status_code == 200
    note(diary.owner, "Meins", EARLIER)
    secret = key(diary.owner, entries=True)
    assert diary.word not in everything(secret, EARLIER, diary.word)
    assert call(secret, "search_entries", {"query": diary.word})["structuredContent"]["results"] == []
    assert EARLIER not in json.dumps(call(secret, "list_days"))
    alone = key(diary.owner, entries=True)
    nothing = call(alone, "read_day", {"date": "2026-10-01"})
    assert nothing["isError"] and nothing["content"][0]["text"] == "Not found."


def test_the_family_question_gives_only_the_own_answer(diary: Diary) -> None:
    for browser in (diary.owner, diary.other):
        assert browser.put("/api/me/preferences", json={"family": True}).status_code == 200
    mine = diary.owner.put("/api/family/answer", json={"date": DAY, "text": "Meine Antwort",
                                                       "note_id": str(uuid.uuid4())})
    assert mine.status_code == 200, mine.text
    theirs = diary.other.put("/api/family/answer", json={"date": DAY, "text": f"Deren Antwort {diary.word}",
                                                         "note_id": str(uuid.uuid4())})
    assert theirs.status_code == 200, theirs.text
    secret = key(diary.owner, entries=True)
    day = call(secret, "read_day", {"date": DAY})["structuredContent"]
    assert day["family_answer"]["text"] == "Meine Antwort"
    assert diary.word not in everything(secret, DAY, diary.word)


def test_time_capsules_never_come_out(diary: Diary) -> None:
    sent = diary.other.post("/api/capsules", json={"id": str(uuid.uuid4()), "to": [diary.owner_id],
                                                   "opens_on": "2027-12-24", "title": f"Kapsel {diary.word}",
                                                   "text": f"Brief {diary.word}", "photos": []})
    assert sent.status_code == 201, sent.text
    own = diary.owner.post("/api/capsules", json={"id": str(uuid.uuid4()), "to": [diary.owner_id],
                                                  "opens_on": "2027-12-24", "title": f"An mich {diary.word}",
                                                  "text": f"Für später {diary.word}", "photos": []})
    assert own.status_code == 201, own.text
    note(diary.owner, "Ein Tag")
    shown = everything(key(diary.owner, entries=True), DAY, diary.word)
    assert diary.word not in shown and "capsule" not in shown.lower()


def test_photos_and_attachments_are_only_counted(diary: Diary) -> None:
    note(diary.owner, "Mit Bildern")
    day = call(key(diary.owner, entries=True), "read_day", {"date": DAY})["structuredContent"]
    assert (day["photos"], day["attachments"]) == (0, 0)
    assert set(day) == {"date", "page", "notes", "family_answer", "photos", "attachments"}


# --- the log ----------------------------------------------------------------------------------------------------------


def test_no_tool_writes_what_a_person_wrote_into_the_log(diary: Diary) -> None:
    logs.set_mode("trace", 30)
    try:
        page(diary.owner, f"Titel {diary.word}", f"Text {diary.word}")
        note(diary.owner, f"Notiz {diary.word}")
        secret = key(diary.owner, right="write", entries=True)
        everything(secret, DAY, diary.word)
        assert not call(secret, "add_note", {"text": f"Vom Programm {diary.word}", "date": EARLIER})["isError"]
        call(secret, "read_day", {"date": EARLIER})
        written = logs.log_file().read_text(encoding="utf-8")
    finally:
        logs.set_mode(logs.DEFAULT_MODE)
    assert "MCP tool called tool=read_day" in written, "the module's line per call is there"
    assert diary.word not in written and diary.word.lower() not in written
    assert EARLIER not in written, "never the date of a day"


# --- writing ----------------------------------------------------------------------------------------------------------


def test_add_note_writes_today_keeps_one_per_id_and_a_locked_day_takes_none(diary: Diary) -> None:
    secret = key(diary.owner, right="write")
    made = call(secret, "add_note", {"text": "Vom Programm"})["structuredContent"]
    assert made["date"] == DAY and made["new"] is True
    uid = str(uuid.uuid4())
    for _ in range(2):
        assert not call(secret, "add_note", {"text": "Einmal", "id": uid})["isError"]
    with SessionLocal() as db:
        assert db.query(Note).filter(Note.user_id == diary.owner_id).count() == 2
    page(diary.owner, "Fertig", "Abgeschlossen.", EARLIER)
    assert diary.owner.post(f"/api/days/{EARLIER}/lock").status_code == 200
    refused = call(secret, "add_note", {"text": "Zu spät", "date": EARLIER})
    assert refused["isError"]
    with SessionLocal() as db:
        assert db.query(Note).filter(Note.user_id == diary.owner_id, Note.date == EARLIER).count() == 0


def test_a_waiting_request_is_sealed_in_the_database_and_runs_when_allowed(diary: Diary) -> None:
    made = diary.owner.post("/api/connections/keys", json={"kind": "mcp", "name": "Probe", "right": "write"}).json()
    rights = diary.owner.put(f"/api/connections/mcp/keys/{made['key']['id']}/rights",
                             json={"rights": {"add_note": "ask"}})
    assert rights.status_code == 200, rights.text
    waiting = call(made["secret"], "add_note", {"text": f"Bitte {diary.word}"})["structuredContent"]
    assert waiting["status"] == "waiting"
    connection = sqlite3.connect(get_settings().database_path)
    try:
        rows = connection.execute("SELECT * FROM mcp_requests").fetchall()
        dumped = connection.execute("SELECT group_concat(quote(body_enc)) FROM mcp_requests").fetchone()[0]
    finally:
        connection.close()
    assert rows and diary.word not in repr(rows) and diary.word not in str(dumped)
    listed = diary.owner.get("/api/connections/mcp/requests", params={"status": "waiting"}).json()
    assert listed[0]["arguments"] == {"text": f"Bitte {diary.word}"}
    done = diary.owner.post(f"/api/connections/mcp/requests/{waiting['request']}/approve", json={})
    assert done.json()["status"] == "done", done.text
    with SessionLocal() as db:
        assert db.query(Note).filter(Note.user_id == diary.owner_id).count() == 1


# --- the walls of nexdiary ----------------------------------------------------------------------------------------


def test_programs_need_no_tab_and_the_consent_does(diary: Diary) -> None:
    secret = key(diary.owner)
    with TestClient(app, base_url="http://testserver") as program:
        assert program.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                            headers={"Authorization": f"Bearer {secret}"}).status_code == 200
        registered = program.post("/api/oauth/register", json={"client_name": "Probe",
                                                               "redirect_uris": ["http://127.0.0.1:1/cb"]})
        assert registered.status_code == 201, registered.text
        # The token and revoke endpoints answer a program without a tab (OAuth's own refusal, never 400 of the guard).
        for path in ("/api/oauth/token", "/api/oauth/revoke"):
            answer = program.post(path, data={"grant_type": "refresh_token", "refresh_token": "nope", "token": "nope",
                                              "client_id": registered.json()["client_id"]})
            assert answer.status_code != 400 or answer.json().get("error"), (path, answer.text)
            assert "client_required" not in answer.text, path
        from .conftest import sign_in

        with SessionLocal() as db:
            row = db.get(Account, diary.owner_id)
            db.expunge(row)
        sign_in(program, row)
        program.headers.pop("X-Nexdiary-Client", None)
        refused = program.post("/api/oauth/authorize", json={"client_id": registered.json()["client_id"]})
        assert refused.status_code == 400 and refused.json()["detail"]["code"] == "client_required"
        # Another changing way of the pages stays behind the guard without a tab.
        assert program.put("/api/connections/interfaces", json={"mcp": False}).json()["detail"]["code"] == \
            "client_required"


def test_mcp_is_off_on_a_new_installation_and_answers_404(client: TestClient, operator: Account) -> None:
    owner = new_client(make_account("owner"))
    try:
        assert client.get("/api/connections/interfaces").json()["mcp"] is False
        made = owner.post("/api/connections/keys", json={"kind": "mcp", "name": "Probe"})
        assert made.status_code in (401, 403), made.text
        assert rpc("nxdm_" + "a" * 43, "ping").status_code == 404
    finally:
        owner.close()


def test_the_routes_of_before_show_and_touch_api_tokens_only(diary: Diary) -> None:
    """``/api/api-tokens`` and ``/api/admin/api-tokens`` answer as before: an MCP key is no token there."""
    assert diary.operator.put("/api/connections/interfaces", json={"api": True}).status_code == 200
    made = diary.owner.post("/api/connections/keys", json={"kind": "mcp", "name": "Probe"}).json()
    token = diary.owner.post("/api/api-tokens", json={"name": "Karte", "level": "read"})
    assert token.status_code == 201, token.text
    assert [entry["id"] for entry in diary.owner.get("/api/api-tokens").json()["tokens"]] == [token.json()["token"]["id"]]
    assert [entry["id"] for entry in diary.operator.get("/api/admin/api-tokens").json()] == [token.json()["token"]["id"]]
    assert diary.owner.delete(f"/api/api-tokens/{made['key']['id']}").status_code == 404
    assert diary.operator.post(f"/api/admin/api-tokens/{made['key']['id']}/block").status_code == 404
    assert rpc(made["secret"], "ping").status_code == 200


def test_a_waiting_request_reaches_the_person_by_push_without_what_was_asked(diary: Diary, push_service: Any) -> None:
    """MCP decision 14: nexdiary has no bell; "Ein Programm wartet auf dein Ja" goes to the person's browsers, naming
    the key and the tool, never the arguments, and leads to the page of the request."""
    from app.services import notices

    from .test_push import sign_up

    with SessionLocal() as db:
        db.get(Account, diary.owner_id).language = "de"
        db.commit()
    sign_up(diary.owner, push_service)
    made = diary.owner.post("/api/connections/keys", json={"kind": "mcp", "name": "Notizbuch", "right": "write"}).json()
    assert diary.owner.put(f"/api/connections/mcp/keys/{made['key']['id']}/rights",
                           json={"rights": {"add_note": "ask"}}).status_code == 200
    waiting = call(made["secret"], "add_note", {"text": f"Bitte {diary.word}"})["structuredContent"]
    notices.settle(10)
    [came] = push_service.received
    assert came.message["title"] == "Ein Programm wartet auf dein Ja"
    assert "Notizbuch" in came.message["body"] and "eine Notiz anlegen" in came.message["body"]
    assert diary.word not in json.dumps(came.message)
    assert came.message["url"] == f"/mcp/requests/{waiting['request']}"
