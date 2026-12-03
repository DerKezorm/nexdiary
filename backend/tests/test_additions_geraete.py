"""A database of nexdiary 0.15.0 (schema 18) with a diary in it gets the tables of the paired devices (module geraete)
as an addition (``db.ADDITIONS``): the schema number stays, so 0.15.0 still starts on it; a backup is made first, once;
nothing written is lost; the tables are there as a new database has them and go with their account; a device pairs."""

from __future__ import annotations

import sqlite3
import uuid
from contextlib import closing
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app import clock
from app import db as database
from app.config import get_settings
from app.main import app as application
from app.models import Account
from app.services import backups

from .test_migration_v10 import counts
from .test_schema import drop_geraete, fresh_schema_sql, schema_of

TABLES = ("app_devices", "app_pairings", "app_codes", "app_gone_siblings")


def test_a_database_of_0_15_0_gets_the_device_tables_keeps_its_number_and_pairs_a_device(
        client: TestClient, account: Account, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock, "now", lambda: datetime(2026, 12, 3, 12, 0, tzinfo=UTC))
    client.put("/api/me/preferences", json={"timezone": "UTC"})
    client.post("/api/notes", json={"id": str(uuid.uuid4()), "text": "schnee im garten", "date": "2026-12-02"})
    assert client.put("/api/days/2026-12-02", json={"title": "Schnee", "text": "Der erste Schnee."}).status_code == 200
    path = get_settings().database_path
    with closing(sqlite3.connect(path)) as connection:
        drop_geraete(connection)
        connection.commit()
        assert int(connection.execute("PRAGMA user_version").fetchone()[0]) == database.SCHEMA_VERSION == 18
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert not tables & set(TABLES)
    before = counts(path)
    made: list[str] = []
    monkeypatch.setattr(backups, "create", lambda **kwargs: made.append(kwargs.get("note", "")) or path)
    database.init_db()
    assert made == ["before the shared modules"], "the way back to 0.15.0 is this backup"
    assert counts(path) == before, "no row lost"
    with closing(sqlite3.connect(path)) as connection:
        assert int(connection.execute("PRAGMA user_version").fetchone()[0]) == 18, "0.15.0 still opens it"
        migrated = schema_of(connection)
        for table in TABLES:
            foreign = connection.execute(f"PRAGMA foreign_key_list({table})").fetchall()
            assert [(row[2], row[3], row[4], row[6]) for row in foreign] == [("users", "account_id", "id", "CASCADE")]
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.executescript(fresh_schema_sql())
        assert migrated == schema_of(connection)
    # What was written reads as before, and the app pairs on the database.
    assert client.get("/api/days/2026-12-02").json()["title"] == "Schnee"
    started = client.post("/api/app-pairing", json={})
    assert started.status_code == 201, started.text
    with TestClient(application, base_url="http://testserver") as device:
        picked = device.post(f"/api/app/1/pairing/{started.json()['id']}/key",
                             json={"secret": started.json()["secret"], "device_name": "Phone", "device_kind": "ios"})
        assert picked.status_code == 200, picked.text
        me = device.get("/api/app/1/me", headers={"Authorization": f"Bearer {picked.json()['token']}"})
        assert me.status_code == 200 and {"diary", "shares"} <= set(me.json()["features"])
    # Made once: the next start finds the tables and makes no backup.
    database.init_db()
    assert made == ["before the shared modules"]
