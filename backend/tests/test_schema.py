"""The schema carries its version, and an older database is brought up step by step.

``tests/schema/v<n>.sql`` records the schema of every version. A change to ``models.py`` without a new version fails
``test_the_schema_is_the_recorded_one``. Then:

1. raise ``SCHEMA_VERSION`` in ``app/db.py`` and write the step in ``MIGRATIONS``,
2. record the new schema: ``NEXDIARY_RECORD_SCHEMA=1 python -m pytest tests/test_schema.py``,
3. ``test_every_older_schema_is_brought_up_to_the_current_one`` then runs the step against the old record.
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest
from sqlalchemy import Connection, create_engine, text

from app import db as database
from app.models import Base
from app.services import backups

RECORDS = Path(__file__).parent / "schema"


def schema_of(connection: sqlite3.Connection) -> dict[str, list[tuple[str, str, int, object, int]]]:
    """Every table with its columns (name, type, not null, default, primary key), indexes left aside."""
    tables = [row[0] for row in connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    return {
        table: [(row[1], row[2], row[3], row[4], row[5]) for row in connection.execute(f'PRAGMA table_info("{table}")')]
        for table in tables
    }


def fresh_schema_sql() -> str:
    """The schema the models make, as SQL, one statement per line: what the records hold."""
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with engine.connect() as connection:
        rows = connection.execute(text(
            "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' "
            # Tables first, a trigger only once its table is there.
            "ORDER BY CASE type WHEN 'table' THEN 0 WHEN 'index' THEN 1 ELSE 2 END, name"
        )).all()
    engine.dispose()
    return "".join(" ".join(row[0].split()) + ";\n" for row in rows)


def drop_accounts(connection: sqlite3.Connection) -> None:
    """Takes away what the shared account module added on top of version 18 without a new number (``db.ADDITIONS``):
    a database of an older version never had it, and the steps after it come before the additions."""
    for table in ("former_names", "email_changes", "setup_claims", "failed_unknown", "mail_outbox"):
        connection.execute(f"DROP TABLE IF EXISTS {table}")
    for index in ("uq_users_name_lower", "ix_users_email_lower"):
        connection.execute(f"DROP INDEX IF EXISTS {index}")
    for table, column, _declaration in reversed(database._ACCOUNT_COLUMNS):
        if any(row[1] == column for row in connection.execute(f'PRAGMA table_info("{table}")')):
            connection.execute(f'ALTER TABLE "{table}" DROP COLUMN {column}')


def drop_geraete(connection: sqlite3.Connection) -> None:
    """Takes away what the device module geraete added on top of version 18 without a new number (``db.ADDITIONS``):
    paired devices, their pairings and one-time codes, the moments of disconnected devices."""
    for table in ("app_gone_siblings", "app_codes", "app_pairings", "app_devices"):
        connection.execute(f"DROP TABLE IF EXISTS {table}")


def drop_app_sync(connection: sqlite3.Connection) -> None:
    """Takes away what the stamps of the app's ``changes`` added on top of version 18 without a new number
    (``db.ADDITIONS``): the triggers first, since they name the tables."""
    for name in database.APP_SYNC_TRIGGERS:
        connection.execute(f"DROP TRIGGER IF EXISTS {name}")
    for table in ("app_stamps", "app_seq"):
        connection.execute(f"DROP TABLE IF EXISTS {table}")


def drop_feelings(connection: sqlite3.Connection) -> None:
    """Takes away the feeling of a note, added on top of version 18 without a new number (``db.ADDITIONS``)."""
    if any(row[1] == "feeling_enc" for row in connection.execute("PRAGMA table_info(notes)")):
        connection.execute("ALTER TABLE notes DROP COLUMN feeling_enc")


def drop_v18(connection: sqlite3.Connection) -> None:
    """Takes away what version 18 and everything after it added (the attachments of a day, with the triggers of a
    locked day), and what the account and device modules, the app's stamps and the feelings added on top of it."""
    # The stamps' triggers first: dropping a column checks every trigger, and an older test has taken away tables
    # they name already.
    drop_app_sync(connection)
    drop_feelings(connection)
    drop_geraete(connection)
    drop_accounts(connection)
    connection.execute("DROP TABLE attachments")


def drop_v17(connection: sqlite3.Connection) -> None:
    """Takes away what version 17 and everything after it added (the sign-in providers as a list, the mark of a session
    that came through a provider which checks the second factor)."""
    drop_v18(connection)
    for statement in (
        "DROP TABLE oidc_links",
        "DROP TABLE oidc_providers",
        "ALTER TABLE auth_sessions DROP COLUMN provider_checked",
    ):
        connection.execute(statement)


def drop_v16(connection: sqlite3.Connection) -> None:
    """Takes away what version 16 and everything after it added (the photos of a capsule in a table of their own, the
    mark of a letter in plain words): the first photo of each capsule goes back into the columns of version 15."""
    drop_v17(connection)
    for statement in (
        "ALTER TABLE capsules DROP COLUMN plain",
        "ALTER TABLE capsules ADD COLUMN photo_uid VARCHAR(32)",
        "ALTER TABLE capsules ADD COLUMN photo_width INTEGER",
        "ALTER TABLE capsules ADD COLUMN photo_height INTEGER",
        "ALTER TABLE capsules ADD COLUMN photo_size INTEGER NOT NULL DEFAULT 0",
        (
            "UPDATE capsules SET (photo_uid, photo_width, photo_height, photo_size) = (SELECT uid, width, height, size "
            "FROM capsule_photos WHERE capsule_photos.capsule_id = capsules.id AND position = 0) "
            "WHERE id IN (SELECT capsule_id FROM capsule_photos WHERE position = 0)"
        ),
        "DROP TABLE capsule_photos",
    ):
        connection.execute(statement)


def drop_v15(connection: sqlite3.Connection) -> None:
    """Takes away what version 15 and everything after it added (the answers to the family question)."""
    drop_v16(connection)
    connection.execute("DROP TABLE family_answers")


def drop_v14(connection: sqlite3.Connection) -> None:
    """Takes away what version 14 and everything after it added (the time capsules)."""
    drop_v15(connection)
    for table in ("capsule_keys", "capsule_uploads", "capsules"):
        connection.execute(f"DROP TABLE {table}")


def drop_v13(connection: sqlite3.Connection) -> None:
    """Takes away what version 13 and everything after it added (the templates for the pages)."""
    drop_v14(connection)
    connection.execute("DROP TABLE writing_templates")


def drop_v12(connection: sqlite3.Connection) -> None:
    """Takes away what version 12 and everything after it added (whether a photo was taken for a picture in the
    text)."""
    drop_v13(connection)
    # The migration tests of older versions take the photos away before they get here: nothing left to change then.
    if any(row[1] == "for_text" for row in connection.execute("PRAGMA table_info(photos)")):
        connection.execute("ALTER TABLE photos DROP COLUMN for_text")


def drop_v11(connection: sqlite3.Connection) -> None:
    """Takes away what version 11 and everything after it added (the mark of a draft the automatic writing made, the
    mark of the day it last tried for)."""
    drop_v12(connection)
    connection.execute("DROP TABLE auto_marks")
    # The migration tests of older versions take the drafts away before they get here: nothing left to change then.
    if any(row[1] == "auto" for row in connection.execute("PRAGMA table_info(drafts)")):
        connection.execute("ALTER TABLE drafts DROP COLUMN auto")


def drop_v10(connection: sqlite3.Connection) -> None:
    """Takes away what version 10 and everything after it added (what the operator allows an account, the answer for a
    night, the lock of a day with the trigger that holds it)."""
    drop_v11(connection)
    connection.execute("DROP TRIGGER trg_days_locked_stays")
    connection.execute("ALTER TABLE days DROP COLUMN locked_at")
    for column in ("ai_allowed", "immich_allowed", "night_for", "night_day"):
        connection.execute(f"ALTER TABLE users DROP COLUMN {column}")


def drop_v9(connection: sqlite3.Connection) -> None:
    """Takes away what version 9 and everything after it added (the links to set a new password, the sealed name of an
    API token)."""
    drop_v10(connection)
    connection.execute("DROP TABLE password_resets")
    connection.execute("ALTER TABLE api_tokens DROP COLUMN name_enc")


def drop_v8(connection: sqlite3.Connection) -> None:
    """Takes away what version 8 and everything after it added (sessions with a name, a length and a stage; passkeys;
    the links to set a new password): the migration tests of older versions go back to the state before them."""
    drop_v9(connection)
    connection.execute("DROP TABLE passkeys")
    connection.execute("DROP INDEX uq_auth_sessions_uid")
    for column in ("uid", "remember", "stage"):
        connection.execute(f"ALTER TABLE auth_sessions DROP COLUMN {column}")
    connection.execute("ALTER TABLE users DROP COLUMN passkey_handle")


#: The notes of the backups ``init_db`` made in a test (``scratch`` catches them).
made: list[str] = []


@pytest.fixture
def scratch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """``init_db`` against a database of its own, outside the one the other tests share."""
    path = tmp_path / "nexdiary.db"
    engine = create_engine(f"sqlite:///{path}")
    monkeypatch.setattr(database, "engine", engine)
    made.clear()
    monkeypatch.setattr(backups, "create", lambda **kwargs: made.append(kwargs.get("note", "")) or path)
    yield path
    engine.dispose()


def version_of(path: Path) -> int:
    with closing(sqlite3.connect(path)) as connection:
        return int(connection.execute("PRAGMA user_version").fetchone()[0])


def test_the_schema_is_the_recorded_one() -> None:
    record = RECORDS / f"v{database.SCHEMA_VERSION}.sql"
    current = fresh_schema_sql()
    if os.environ.get("NEXDIARY_RECORD_SCHEMA") == "1":
        RECORDS.mkdir(exist_ok=True)
        record.write_text(current, encoding="utf-8", newline="\n")
    assert record.is_file(), f"No record of schema {database.SCHEMA_VERSION}; see the top of this file."
    assert record.read_text(encoding="utf-8") == current, (
        "models.py changed without a new schema version: raise SCHEMA_VERSION, write the migration, record the schema "
        "(see the top of this file)."
    )


def test_a_new_database_gets_the_current_version(scratch: Path) -> None:
    database.init_db()
    assert version_of(scratch) == database.SCHEMA_VERSION
    # A second start changes nothing and makes no backup.
    database.init_db()
    assert version_of(scratch) == database.SCHEMA_VERSION
    assert made == []


def test_every_older_schema_is_brought_up_to_the_current_one(scratch: Path) -> None:
    current = fresh_schema_sql()
    with sqlite3.connect(":memory:") as connection:
        connection.executescript(current)
        wanted = schema_of(connection)
    older = sorted(int(path.stem[1:]) for path in RECORDS.glob("v*.sql") if int(path.stem[1:]) < database.SCHEMA_VERSION)
    assert older, "no older schema recorded"
    for version in older:
        # A file of the round before may still be open on Windows unless every connection is closed (``closing``:
        # sqlite3's own ``with`` only commits).
        for leftover in (scratch, scratch.with_name(scratch.name + "-wal"), scratch.with_name(scratch.name + "-shm")):
            leftover.unlink(missing_ok=True)
        with closing(sqlite3.connect(scratch)) as connection:
            connection.executescript((RECORDS / f"v{version}.sql").read_text(encoding="utf-8"))
            connection.execute(f"PRAGMA user_version = {version}")
            connection.commit()
        database.init_db()
        assert version_of(scratch) == database.SCHEMA_VERSION, version
        with closing(sqlite3.connect(scratch)) as connection:
            assert schema_of(connection) == wanted, f"schema {version}, brought up, differs from a new database"


def test_a_step_runs_once_after_a_backup_and_sets_the_version(scratch: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    database.init_db()
    with sqlite3.connect(scratch) as connection:
        connection.execute("INSERT INTO settings (key, value) VALUES ('kept', '\"yes\"')")
    ran: list[int] = []

    def step(connection: Connection) -> None:
        ran.append(1)
        connection.execute(text('ALTER TABLE users ADD COLUMN "mood_scale" INTEGER DEFAULT 10'))

    monkeypatch.setattr(database, "SCHEMA_VERSION", database.SCHEMA_VERSION + 1)
    monkeypatch.setitem(database.MIGRATIONS, database.SCHEMA_VERSION, step)
    database.init_db()
    assert version_of(scratch) == database.SCHEMA_VERSION
    assert ran == [1]
    assert made == [f"before schema {database.SCHEMA_VERSION}"]
    with sqlite3.connect(scratch) as connection:
        assert "mood_scale" in [row[1] for row in connection.execute("PRAGMA table_info(users)")]
        assert connection.execute("SELECT value FROM settings WHERE key = 'kept'").fetchone() == ('"yes"',)
    database.init_db()
    assert ran == [1], "a step runs once"


def test_a_failing_step_leaves_the_database_as_it_was(scratch: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    database.init_db()
    before = version_of(scratch)

    def broken(connection: Connection) -> None:
        connection.execute(text('ALTER TABLE users ADD COLUMN "half" INTEGER'))
        raise RuntimeError("the step breaks off")

    monkeypatch.setattr(database, "SCHEMA_VERSION", before + 1)
    monkeypatch.setitem(database.MIGRATIONS, before + 1, broken)
    with pytest.raises(RuntimeError):
        database.init_db()
    assert version_of(scratch) == before
    with sqlite3.connect(scratch) as connection:
        assert "half" not in [row[1] for row in connection.execute("PRAGMA table_info(users)")]


def test_a_missing_step_stops_the_start(scratch: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    database.init_db()
    monkeypatch.setattr(database, "SCHEMA_VERSION", database.SCHEMA_VERSION + 1)
    with pytest.raises(RuntimeError, match="No migration"):
        database.init_db()
    assert version_of(scratch) == database.SCHEMA_VERSION - 1


def test_a_database_from_a_newer_nexdiary_is_not_touched(scratch: Path) -> None:
    database.init_db()
    with sqlite3.connect(scratch) as connection:
        connection.execute(f"PRAGMA user_version = {database.SCHEMA_VERSION + 1}")
    with pytest.raises(database.SchemaTooNew):
        database.init_db()
    assert version_of(scratch) == database.SCHEMA_VERSION + 1
    assert made == []


def test_a_database_without_a_version_is_not_taken(scratch: Path) -> None:
    with sqlite3.connect(scratch) as connection:
        connection.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY)")
    with pytest.raises(database.SchemaTooNew):
        database.init_db()


def test_two_starts_at_once_take_a_step_once(scratch: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Two processes on one data folder (an update with two containers): both read the old version, both want to
    migrate. The step adds a column, so a second run would fail; a step that is not idempotent must never run twice."""
    import threading

    database.init_db()
    ran: list[int] = []

    def step(connection: Connection) -> None:
        ran.append(1)
        connection.execute(text('ALTER TABLE users ADD COLUMN "mood_scale" INTEGER DEFAULT 10'))

    monkeypatch.setattr(database, "SCHEMA_VERSION", database.SCHEMA_VERSION + 1)
    monkeypatch.setitem(database.MIGRATIONS, database.SCHEMA_VERSION, step)
    # Both starts have read the old version before either takes the step: they meet at the backup in between.
    both_read = threading.Barrier(2, timeout=10)
    monkeypatch.setattr(backups, "create", lambda **_kwargs: both_read.wait() and scratch)
    failed: list[BaseException] = []

    def start() -> None:
        try:
            database.init_db()
        except BaseException as exc:  # noqa: BLE001 - the test reports whatever went wrong
            failed.append(exc)

    threads = [threading.Thread(target=start) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert failed == []
    assert ran == [1]
    assert version_of(scratch) == database.SCHEMA_VERSION


def test_a_v1_database_with_an_account_comes_to_v2_and_the_account_can_keep_a_diary(scratch: Path) -> None:
    """The database of a running B0 instance: an operator with a password and a second factor, a session. After the
    step everything is still there, and the account can have a data key, notes, a day and values."""
    from datetime import UTC, datetime

    from sqlalchemy.orm import Session

    from app.models import Day, Note, UserKey, ValueDef

    with sqlite3.connect(scratch) as connection:
        connection.executescript((RECORDS / "v1.sql").read_text(encoding="utf-8"))
        connection.execute("PRAGMA user_version = 1")
        connection.execute(
            "INSERT INTO users (id, name, display_name, whats_new_seen, role, sign_in, password_hash, email, "
            "oidc_subject, language, profile, created_at, failed_logins, totp_secret_enc, totp_recovery, "
            "totp_last_step) VALUES (1, 'jule', 'Jule', '', 'operator', 'password', 'hash', 'jule@example.com', '', "
            "'de', '{\"mode\": \"dark\"}', '2026-10-06 10:00:00.000000', 0, 'sealed', '[]', 0)"
        )
        connection.execute(
            "INSERT INTO auth_sessions (token_hash, account_id, created_at, expires_at, last_seen_at, ip, user_agent) "
            "VALUES ('h', 1, '2026-10-06 10:00:00', '2026-11-06 10:00:00', '2026-10-06 10:00:00', '127.0.0.1', 'x')"
        )
        connection.execute("INSERT INTO settings (key, value) VALUES ('two_factor_required', 'true')")
    connection.close()
    database.init_db()
    assert version_of(scratch) == database.SCHEMA_VERSION
    assert made == [f"before schema {database.SCHEMA_VERSION}"], "a backup before the step"
    with sqlite3.connect(scratch) as connection:
        assert connection.execute("SELECT name, role, profile, values_seeded FROM users").fetchall() == [
            ("jule", "operator", '{"mode": "dark"}', 0)]
        assert connection.execute("SELECT count(*) FROM auth_sessions").fetchone() == (1,)
        assert connection.execute("SELECT value FROM settings").fetchall() == [("true",)]
    connection.close()
    now = datetime(2026, 10, 6, 12, tzinfo=UTC)
    with Session(database.engine) as db:
        db.add(UserKey(user_id=1, wrapped_dek=b"k", created_at=now))
        db.add(Note(uid="u", user_id=1, date="2026-10-06", created_at=now, text_enc=b"t"))
        db.add(Day(user_id=1, date="2026-10-06", content_enc=b"c", revision=0, created_at=now, updated_at=now))
        db.add(ValueDef(uid="v", user_id=1, position=0, data_enc=b"d", created_at=now))
        db.commit()
    with sqlite3.connect(scratch) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("DELETE FROM users WHERE id = 1")
        for table in ("user_keys", "notes", "days", "value_defs"):
            assert connection.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,), table  # noqa: S608
    connection.close()


def test_switching_to_wal_waits_for_a_start_that_holds_the_database(tmp_path: Path) -> None:
    """Another start is inside its first transaction (``BEGIN IMMEDIATE`` while it makes the tables): SQLite refuses
    the switch to WAL at once instead of waiting, and a start that took that answer broke off with "database is
    locked". The connection setup tries again until the other one is done."""
    import threading
    import time

    path = tmp_path / "busy.db"
    holder = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    holder.execute("CREATE TABLE probe (id INTEGER)")
    holder.execute("BEGIN IMMEDIATE")
    holder.execute("INSERT INTO probe VALUES (1)")
    release = threading.Timer(0.6, lambda: holder.execute("COMMIT"))
    release.start()
    waiting = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=0.1)
    try:
        started = time.monotonic()
        database._pragmas(waiting, None)
        assert time.monotonic() - started >= 0.4, "it waited for the other start"
        assert waiting.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        release.join()
        waiting.close()
        holder.close()
