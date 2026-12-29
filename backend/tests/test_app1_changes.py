"""What changed, for the app (``GET /api/app/1/changes``, ``wait``; contract 4): every way a day or a collection of a
person changes gives it a new number, whatever writes (the web, the app, the services the MCP tools and the planners
call, raw SQL), and the entry comes with what stands now. A day with nothing left is ``gone``. Deleting an account
goes through the triggers. A restore makes every older cursor ``410 cursor_expired``."""

from __future__ import annotations

import sqlite3
import uuid
from contextlib import closing
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import db as database
from app.config import get_settings
from app.db import SessionLocal
from app.models import Account
from app.routers import app1
from app.services import app_sync, diary, vault

from .app1_helpers import TODAY, entry, everything, fixed, phone
from .conftest import PASSWORD, make_account, new_client, purge_now
from .test_sharing import png

YESTERDAY = "2026-12-02"


@pytest.fixture(autouse=True)
def december(monkeypatch: pytest.MonkeyPatch) -> None:
    fixed(monkeypatch)


@pytest.fixture
def mila(client: TestClient, account: Account) -> TestClient:
    assert client.put("/api/me/preferences", json={"timezone": "UTC"}).status_code == 200
    return client


def note(browser: TestClient, text: str, day: str = YESTERDAY) -> str:
    uid = str(uuid.uuid4())
    answer = browser.post("/api/notes", json={"id": uid, "text": text, "date": day})
    assert answer.status_code == 201, answer.text
    return uid


def photo(browser: TestClient, day: str = YESTERDAY) -> str:
    answer = browser.post("/api/photos", params={"upload_id": str(uuid.uuid4()), "date": day},
                          content=png((40, 90, 160)))
    assert answer.status_code == 201, answer.text
    return str(answer.json()["id"])


def stamp(user_id: int, kind: str, key: str = "") -> int | None:
    with closing(sqlite3.connect(get_settings().database_path)) as connection:
        row = connection.execute("SELECT seq FROM app_stamps WHERE user_id = ? AND kind = ? AND key = ?",
                                 (user_id, kind, key)).fetchone()
    return int(row[0]) if row else None


def raw(statement: str, *values: Any) -> None:
    with closing(sqlite3.connect(get_settings().database_path)) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(statement, values)
        connection.commit()


# --- The first list --------------------------------------------------------------------------------------------------


def test_a_full_list_holds_every_collection_and_every_day_as_it_stands(mila: TestClient, account: Account) -> None:
    uid = note(mila, "schnee!! kinder raus")
    assert mila.put(f"/api/days/{YESTERDAY}", json={"title": "Schnee", "text": "Heute lag Schnee."}).status_code == 200
    with phone(mila) as device:
        first = device.get("/api/app/1/changes", params={"since": 0})
        assert first.status_code == 200
        assert first.json()["full"] is True and first.json()["more"] is False
        items, cursor = everything(device)
    assert cursor == first.json()["cursor"] > 0
    day = entry(items, "day", YESTERDAY)
    assert day is not None and day["gone"] is False
    bundle = day["data"]
    assert bundle["page"]["title"] == "Schnee" and bundle["page"]["written"] is True
    assert "date" not in bundle["page"] and bundle["page"]["revision"] == 0
    assert [entry_["id"] for entry_ in bundle["notes"]] == [uid]
    assert bundle["draft"] is None and bundle["shared_with"] == [] and bundle["attachments"] == 0
    # The starting values, the empty templates and the prompts as they come, the account.
    values = entry(items, "values")
    assert values is not None and len(values["data"]) >= 3
    templates = entry(items, "templates")
    assert templates is not None and templates["data"] == {"templates": [], "default": None, "revision": -1}
    prompts = entry(items, "prompts")
    assert prompts is not None and prompts["data"]["on"] is True and prompts["data"]["own"] == []
    me = entry(items, "account")
    assert me is not None and me["data"]["profile"]["timezone"] == "UTC"
    assert [item["seq"] for item in items] == sorted(item["seq"] for item in items)


def test_pages_follow_one_another_and_a_pass_from_zero_stays_full(mila: TestClient) -> None:
    for day in ("2026-11-28", "2026-11-29", "2026-11-30", "2026-12-01"):
        note(mila, "notiz", day)
    with phone(mila) as device:
        seen: list[str] = []
        since, pages = 0, 0
        while True:
            body = device.get("/api/app/1/changes", params={"since": since, "limit": 2}).json()
            assert body["full"] is True, "every page of a pass that began at 0"
            assert len(body["items"]) <= 2
            seen += [f"{item['kind']}:{item['id']}" for item in body["items"]]
            since, pages = body["cursor"], pages + 1
            if not body["more"]:
                break
        assert pages >= 4 and len(seen) == len(set(seen))
        # Afterwards, the same device asks from where it is: not full.
        later = device.get("/api/app/1/changes", params={"since": since}).json()
        assert later == {"cursor": since, "more": False, "full": False, "items": []}


# --- Every way a day changes stamps it --------------------------------------------------------------------------------


def test_every_write_to_a_day_gives_it_a_new_number_and_the_entry_what_stands(mila: TestClient,
                                                                              account: Account) -> None:
    with phone(mila) as device:
        _, cursor = everything(device)

        def changed() -> dict[str, Any]:
            nonlocal cursor
            items, cursor = everything(device, cursor)
            found = entry(items, "day", YESTERDAY)
            assert found is not None, "the day has a new number"
            return found

        uid = note(mila, "erste notiz")
        assert [item["text"] for item in changed()["data"]["notes"]] == ["erste notiz"]
        assert mila.put(f"/api/notes/{uid}", json={"text": "geändert"}).status_code == 200
        assert changed()["data"]["notes"][0]["text"] == "geändert"
        assert mila.put(f"/api/days/{YESTERDAY}", json={"title": "Titel"}).status_code == 200
        assert changed()["data"]["page"]["title"] == "Titel"
        assert mila.put(f"/api/days/{YESTERDAY}/draft", json={"text": "entwurf", "base_revision": 0}).status_code == 200
        assert changed()["data"]["draft"]["base_revision"] == 0
        pic = photo(mila)
        assert [item["id"] for item in changed()["data"]["photos"]] == [pic]
        assert mila.delete(f"/api/photos/{pic}").status_code == 204
        assert changed()["data"]["photos"] == []
        assert mila.delete(f"/api/days/{YESTERDAY}").status_code == 204
        after = changed()
        assert after["gone"] is False and after["data"]["page"] is None and after["data"]["draft"] is None
        # A note moved to the day before: both days.
        assert mila.post(f"/api/notes/{uid}/move", json={"direction": "previous"}).status_code == 200
        items, cursor = everything(device, cursor)
        old, new = entry(items, "day", YESTERDAY), entry(items, "day", "2026-12-01")
        assert old is not None and old["gone"] is True and old["data"] is None, "nothing left there"
        assert new is not None and new["data"]["notes"][0]["id"] == uid
        # To any day, and all notes of a day at once: the phone hears of both.
        assert mila.post(f"/api/notes/{uid}/move", json={"date": YESTERDAY}).status_code == 200
        items, cursor = everything(device, cursor)
        assert entry(items, "day", "2026-12-01")["gone"] is True  # type: ignore[index]
        assert entry(items, "day", YESTERDAY)["data"]["notes"][0]["id"] == uid  # type: ignore[index]
        two = [note(mila, "geht mit"), note(mila, "geht auch")]
        assert len(changed()["data"]["notes"]) == 3
        assert mila.post("/api/notes/delete", json={"date": YESTERDAY, "ids": two}).status_code == 200
        assert [item["id"] for item in changed()["data"]["notes"]] == [uid]
        assert mila.post(f"/api/notes/{uid}/move", json={"date": "2026-12-01"}).status_code == 200
        changed()
        # Raw SQL, past every service: the trigger stamps it all the same.
        before = stamp(account.id, "day", "2026-12-01")
        raw("UPDATE notes SET created_at = created_at WHERE user_id = ?", account.id)
        assert (stamp(account.id, "day", "2026-12-01") or 0) > (before or 0)
        # The service the MCP tool add_note and the planners use.
        with SessionLocal() as db:
            diary.add_note(db, account.id, vault.dek_for(account.id), str(uuid.uuid4()), YESTERDAY, "über mcp", None)
        assert changed()["data"]["notes"][0]["text"] == "über mcp"
        with SessionLocal() as db:
            diary.save_auto_draft(db, account.id, vault.dek_for(account.id), YESTERDAY,
                                  {"title": "Morgens", "text": "Von selbst.", "written_by": "ai", "ai_length": "short"},
                                  -1)
        assert changed()["data"]["draft"]["auto"] is True


def test_the_collections_and_the_account_get_their_numbers(mila: TestClient, account: Account) -> None:
    with phone(mila) as device:
        _, cursor = everything(device)
        made = mila.post("/api/values", json={"name": "Garten"})
        assert made.status_code == 201
        assert mila.put("/api/templates", json={"templates": [{"name": "Abend", "sections": [
            {"heading": "Was war", "question": ""}]}], "default": None, "revision": -1}).status_code == 200
        assert mila.post("/api/prompts/own", json={"text": "Was hat dich gefreut?"}).status_code == 201
        assert mila.put("/api/me/preferences", json={"goal": 3}).status_code == 200
        items, cursor = everything(device, cursor)
        values, templates, prompts, me = (entry(items, kind) for kind in ("values", "templates", "prompts", "account"))
        assert values is not None and values["data"][-1]["name"] == "Garten"
        assert templates is not None and templates["data"]["templates"][0]["name"] == "Abend"
        assert prompts is not None and prompts["data"]["own"][0]["text"] == "Was hat dich gefreut?"
        assert me is not None and me["data"]["profile"]["goal"] == 3
        # Seen by the server, nothing of the account the app reads: no number.
        raw("UPDATE users SET last_seen_at = '2026-12-03 12:00:00' WHERE id = ?", account.id)
        assert device.get("/api/app/1/changes", params={"since": cursor}).json()["items"] == []


def test_a_share_a_heart_and_a_changed_shared_day_reach_both_sides(mila: TestClient, account: Account) -> None:
    ben_row = make_account("ben")
    assert mila.put(f"/api/days/{YESTERDAY}", json={"title": "Am See", "text": "Ja."}).status_code == 200
    with new_client(ben_row) as ben, phone(mila) as device, phone(ben) as bens:
        _, mine = everything(device)
        _, his = everything(bens)
        shared = mila.put(f"/api/days/{YESTERDAY}/shares", json={"to": [ben_row.id], "with_values": False,
                                                                  "with_notes": False})
        assert shared.status_code == 200, shared.text
        items, mine = everything(device, mine)
        day = entry(items, "day", YESTERDAY)
        assert day is not None and [person["id"] for person in day["data"]["shared_with"]] == [ben_row.id]
        items, his = everything(bens, his)
        signal = entry(items, "signal", "shared_with_me")
        assert signal is not None and set(signal) == {"kind", "id", "seq", "data"} and signal["data"] is None
        assert ben.put(f"/api/shared/{account.id}/{YESTERDAY}/heart").status_code == 200
        items, mine = everything(device, mine)
        day = entry(items, "day", YESTERDAY)
        assert day is not None and day["data"]["shared_with"][0]["heart"] is not None
        assert mila.put(f"/api/days/{YESTERDAY}", json={"text": "Doch nicht."}).status_code == 200
        items, his = everything(bens, his)
        assert entry(items, "signal", "shared_with_me") is not None, "what he reads changed"


def test_deleting_an_account_goes_through_the_triggers_and_takes_its_stamps(mila: TestClient) -> None:
    jule = make_account("jule")
    with new_client(jule) as browser:
        assert browser.put("/api/me/preferences", json={"timezone": "UTC"}).status_code == 200
        note(browser, "notiz")
        pic = photo(browser)
        assert browser.post("/api/notes", json={"id": str(uuid.uuid4()), "text": "", "photo_id": pic,
                                                "date": YESTERDAY}).status_code == 201
        assert browser.put(f"/api/days/{YESTERDAY}", json={"title": "Fest", "text": "So."}).status_code == 200
        assert browser.put(f"/api/days/{YESTERDAY}/shares", json={"to": [1], "with_values": True,
                                                                   "with_notes": True}).status_code in (200, 404)
        assert browser.post(f"/api/days/{YESTERDAY}/lock").status_code == 200
    assert stamp(jule.id, "day", YESTERDAY) is not None
    gone = mila.request("DELETE", f"/api/accounts/{jule.id}", json={"current_password": PASSWORD})
    assert gone.status_code == 204, gone.text
    purge_now(jule.id)
    with closing(sqlite3.connect(get_settings().database_path)) as connection:
        assert connection.execute("SELECT count(*) FROM app_stamps WHERE user_id = ?", (jule.id,)).fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM days WHERE user_id = ?", (jule.id,)).fetchone() == (0,)


# --- The cursor --------------------------------------------------------------------------------------------------------


def test_a_cursor_from_before_a_restore_or_never_given_is_expired(mila: TestClient) -> None:
    note(mila, "vorher")
    with phone(mila) as device:
        _, cursor = everything(device)
        assert device.get("/api/app/1/changes", params={"since": cursor + 1000}).status_code == 410
        with closing(sqlite3.connect(get_settings().database_path)) as connection:
            before = app_sync.counter_of_file(connection)
            app_sync.lift_after_restore(before, connection)
            connection.commit()
        expired = device.get("/api/app/1/changes", params={"since": cursor})
        assert expired.status_code == 410 and expired.json()["detail"]["code"] == "cursor_expired"
        assert device.get("/api/app/1/wait", params={"cursor": cursor}).status_code == 410
        # A full pass of the restored server: every cursor it gives out is taken.
        items, again = everything(device, 0, limit=1)
        assert entry(items, "day", YESTERDAY) is not None and again > before
        note(mila, "nachher")
        items, after = everything(device, again)
        assert after > again and entry(items, "day", YESTERDAY) is not None


def test_wait_answers_at_once_when_something_is_new_and_with_the_cursor_when_not(
        mila: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app1, "WAIT_SECONDS", 0.3)
    monkeypatch.setattr(app1, "WAIT_STEP", 0.1)
    with phone(mila) as device:
        _, cursor = everything(device)
        assert device.get("/api/app/1/wait", params={"cursor": cursor}).json() == {"cursor": cursor}
        note(mila, "neu")
        woke = device.get("/api/app/1/wait", params={"cursor": cursor}).json()
        assert woke["cursor"] > cursor
        items, _ = everything(device, cursor)
        assert entry(items, "day", YESTERDAY) is not None


def test_another_account_s_changes_never_reach_the_device(mila: TestClient) -> None:
    ben_row = make_account("ben")
    with new_client(ben_row) as ben, phone(mila) as device:
        _, cursor = everything(device)
        assert ben.put("/api/me/preferences", json={"timezone": "UTC"}).status_code == 200
        note(ben, "seins")
        assert device.get("/api/app/1/changes", params={"since": cursor}).json()["items"] == []


# --- me ----------------------------------------------------------------------------------------------------------------


def test_me_names_the_day_the_profile_the_ai_and_the_limits(mila: TestClient, account: Account) -> None:
    with phone(mila) as device:
        me = device.get("/api/app/1/me")
        assert me.status_code == 200, me.text
        body = me.json()
    assert body["account"]["id"] == account.id and body["account"]["avatar"] is None
    assert body["today"] == body["note_day"] == TODAY and body["night"] == {"active": False}
    assert body["profile"]["timezone"] == "UTC" and body["profile"]["goal"] == 7
    assert body["ai"]["provider"] == "none" and body["ai"]["available"] is False
    assert body["limits"]["note_chars"] == diary.NOTE_MAX and body["limits"]["wait_seconds"] == 25
    assert {"diary", "wait", "shares", "ai", "review", "stats", "book", "capsules", "family"} <= set(body["features"])
    assert body["storage"]["used"] >= 0


def test_put_me_takes_the_device_s_zone_unless_the_person_chose_one(mila: TestClient) -> None:
    with phone(mila) as device:
        moved = device.put("/api/app/1/me", json={"timezone": "Europe/Berlin", "timezone_source": "browser",
                                                  "goal": 4})
        assert moved.status_code == 200, moved.text
        assert moved.json()["profile"]["timezone"] == "Europe/Berlin" and moved.json()["profile"]["goal"] == 4
        assert mila.put("/api/me/preferences", json={"timezone": "Asia/Tokyo",
                                                     "timezone_source": "manual"}).status_code == 200
        kept = device.put("/api/app/1/me", json={"timezone": "Europe/Berlin", "timezone_source": "browser"})
        assert kept.json()["profile"]["timezone"] == "Asia/Tokyo"
        bad = device.put("/api/app/1/me", json={"goal": 9})
        assert bad.status_code == 422 and bad.json()["detail"] == {
            "code": "bad_preference", "message": "This value is not one nexdiary offers.", "field": "goal"}
        assert device.put("/api/app/1/me", json={"palette": "tinte"}).status_code == 422


def test_a_browser_session_does_not_open_the_app_s_surface(mila: TestClient) -> None:
    assert mila.get("/api/app/1/changes", params={"since": 0}).status_code == 401
    assert mila.get("/api/app/1/me").status_code == 401


# --- The addition on top of 0.15.0 -----------------------------------------------------------------------------------


def test_a_database_of_0_15_0_gets_the_stamps_once_for_everything_it_holds(
        mila: TestClient, account: Account, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import backups

    from .test_schema import drop_app_sync

    note(mila, "alt")
    assert mila.put("/api/days/2026-11-30", json={"title": "Alt", "text": "Schon da."}).status_code == 200
    path = get_settings().database_path
    with closing(sqlite3.connect(path)) as connection:
        drop_app_sync(connection)
        connection.commit()
    made: list[str] = []
    monkeypatch.setattr(backups, "create", lambda **kwargs: made.append(kwargs.get("note", "")) or path)
    database.init_db()
    assert made == ["before the shared modules"]
    with closing(sqlite3.connect(path)) as connection:
        assert int(connection.execute("PRAGMA user_version").fetchone()[0]) == 18
        kinds = {(row[0], row[1]) for row in connection.execute(
            "SELECT kind, key FROM app_stamps WHERE user_id = ?", (account.id,))}
        triggers = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}
    assert {("day", YESTERDAY), ("day", "2026-11-30"), ("values", ""), ("templates", ""), ("prompts", ""),
            ("account", "")} <= kinds
    assert set(database.APP_SYNC_TRIGGERS) <= triggers
    database.init_db()
    assert made == ["before the shared modules"], "once"
    with phone(mila) as device:
        items, _ = everything(device)
        assert entry(items, "day", "2026-11-30")["data"]["page"]["title"] == "Alt"  # type: ignore[index]


def test_the_restore_lifts_the_counter_of_the_file_it_puts_in_place(tmp_path: Any) -> None:
    from app.services import backup_hooks

    old, stamped, bare = tmp_path / "old.db", tmp_path / "stamped.db", tmp_path / "bare.db"
    with closing(sqlite3.connect(old)) as connection:
        connection.execute("CREATE TABLE app_seq (id INTEGER PRIMARY KEY, seq INTEGER, floor INTEGER DEFAULT 0)")
        connection.execute("INSERT INTO app_seq VALUES (1, 40, 0)")
        connection.commit()
    with closing(sqlite3.connect(stamped)) as connection:
        connection.execute("CREATE TABLE app_seq (id INTEGER PRIMARY KEY, seq INTEGER, floor INTEGER DEFAULT 0)")
        connection.execute("CREATE TABLE app_stamps (user_id INTEGER, kind TEXT, key TEXT, seq INTEGER)")
        connection.execute("INSERT INTO app_seq VALUES (1, 12, 0)")
        connection.executemany("INSERT INTO app_stamps VALUES (1, 'day', ?, ?)", [("2026-11-01", 3), ("2026-11-02", 12)])
        connection.commit()
    sqlite3.connect(bare).close()
    before = backup_hooks._counter_of(old)
    assert before == 40 and backup_hooks._counter_of(tmp_path / "missing.db") == 0
    backup_hooks._lift_counter(stamped, before)
    backup_hooks._lift_counter(bare, before)
    with closing(sqlite3.connect(stamped)) as connection:
        assert connection.execute("SELECT seq, floor FROM app_seq").fetchone() == (53, 41)
        assert [row[0] for row in connection.execute("SELECT seq FROM app_stamps ORDER BY seq")] == [44, 53]
    with closing(sqlite3.connect(bare)) as connection:
        assert connection.execute("SELECT seq, floor FROM app_seq").fetchone() == (41, 41)
