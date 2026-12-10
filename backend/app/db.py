"""SQLite connection, and the schema with its version number.

There is no Alembic. The database carries the version of its schema in SQLite's ``user_version``:

* A new database is made from the models (``create_all``) and gets ``SCHEMA_VERSION``.
* An older one is brought up step by step: ``MIGRATIONS[n]`` takes a database from version ``n - 1`` to ``n``. Before
  the first step a backup is made (the way back if the new version goes wrong); each step runs in a transaction of its
  own and sets the version only when it went through.
* A database from a newer nexdiary than the running one is not touched: the start stops with a message.

Whoever changes a table in ``models.py`` raises ``SCHEMA_VERSION``, writes the step, and records the new schema in
``tests/schema/`` (``test_schema.py`` says how).

One exception, ``ADDITIONS`` (as nexpaper has them): new tables and new columns with a default that the released
version before opens without knowing them. They are made at every start when missing (a backup first, the first time)
and do not raise the version, so that version can still start on this database (it refuses one of a higher version):
the way back for one version (the shared account module, back to 0.12.0; the device module geraete and the stamps of
the app's ``changes``, back to 0.15.0; the feeling of a note, back to 0.19.0).
The record of the current version holds them; ``tests/schema/released/`` keeps what the released version made. Like a
step, each is written out as its tables stood, not taken from the models; from ``ADDITIONS_ON`` on they run before
every later step too, so that a step finds their tables.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from collections.abc import Callable, Iterator
from typing import Any

from sqlalchemy import Connection, Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from .config import get_settings
from .models import Base

logger = logging.getLogger("nexdiary.db")

_settings = get_settings()
_settings.data_dir.mkdir(parents=True, exist_ok=True)

#: How long a write waits for another one to finish. Every writer keeps its transactions short; this is the margin
#: for a slow disk, not a wait anybody should see.
BUSY_SECONDS = 15

#: The version of the schema the models describe.
SCHEMA_VERSION = 18


def _v2_diary(connection: Connection) -> None:
    """Version 2: the diary. Data keys per person, days, notes and values, all sealed; a mark on each account whether
    its first values were laid out. Written out as it stood then, not taken from the models, which move on."""
    for statement in (
        "ALTER TABLE users ADD COLUMN values_seeded BOOLEAN DEFAULT 0 NOT NULL",
        (
            "CREATE TABLE user_keys ( user_id INTEGER NOT NULL, wrapped_dek BLOB NOT NULL, "
            "created_at DATETIME NOT NULL, PRIMARY KEY (user_id), "
            "FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE )"
        ),
        (
            "CREATE TABLE days ( id INTEGER NOT NULL, user_id INTEGER NOT NULL, date VARCHAR(10) NOT NULL, "
            "content_enc BLOB NOT NULL, revision INTEGER NOT NULL, created_at DATETIME NOT NULL, "
            "updated_at DATETIME NOT NULL, PRIMARY KEY (id), CONSTRAINT uq_days_user_date UNIQUE (user_id, date), "
            "FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE )"
        ),
        (
            "CREATE TABLE notes ( id INTEGER NOT NULL, uid VARCHAR(36) NOT NULL, user_id INTEGER NOT NULL, "
            "date VARCHAR(10) NOT NULL, created_at DATETIME NOT NULL, updated_at DATETIME, text_enc BLOB NOT NULL, "
            "prompt_enc BLOB, photo_id VARCHAR(40), PRIMARY KEY (id), "
            "CONSTRAINT uq_notes_user_uid UNIQUE (user_id, uid), "
            "FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE )"
        ),
        (
            "CREATE TABLE value_defs ( id INTEGER NOT NULL, uid VARCHAR(32) NOT NULL, user_id INTEGER NOT NULL, "
            "position INTEGER NOT NULL, data_enc BLOB NOT NULL, created_at DATETIME NOT NULL, PRIMARY KEY (id), "
            "CONSTRAINT uq_value_defs_user_uid UNIQUE (user_id, uid), "
            "FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE )"
        ),
        "CREATE INDEX ix_notes_user_date ON notes (user_id, date)",
        "CREATE INDEX ix_value_defs_user_id ON value_defs (user_id)",
    ):
        connection.exec_driver_sql(statement)


def _v3_photos_and_drafts(connection: Connection) -> None:
    """Version 3: photos (the pictures themselves lie sealed in the media folder) and drafts of the day being written.
    Written out as it stood then, not taken from the models."""
    for statement in (
        (
            "CREATE TABLE photos ( id INTEGER NOT NULL, uid VARCHAR(32) NOT NULL, user_id INTEGER NOT NULL, "
            "date VARCHAR(10) NOT NULL, source VARCHAR(8) NOT NULL, asset_id VARCHAR(64), upload_id VARCHAR(36), "
            "width INTEGER NOT NULL, height INTEGER NOT NULL, size INTEGER NOT NULL, preview_size INTEGER NOT NULL, "
            "created_at DATETIME NOT NULL, PRIMARY KEY (id), CONSTRAINT uq_photos_uid UNIQUE (uid), "
            "CONSTRAINT uq_photos_user_upload UNIQUE (user_id, upload_id), "
            "FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE )"
        ),
        "CREATE INDEX ix_photos_user_date ON photos (user_id, date)",
        (
            "CREATE TABLE drafts ( id INTEGER NOT NULL, user_id INTEGER NOT NULL, date VARCHAR(10) NOT NULL, "
            "content_enc BLOB NOT NULL, base_revision INTEGER NOT NULL, updated_at DATETIME NOT NULL, "
            "PRIMARY KEY (id), CONSTRAINT uq_drafts_user_date UNIQUE (user_id, date), "
            "FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE )"
        ),
    ):
        connection.exec_driver_sql(statement)


def _v4_sharing(connection: Connection) -> None:
    """Version 4: sharing single days with others on the server, the heart sent back, and when a share was first
    opened. Nothing of the day is copied. Photos learn whether they were taken for a note: until now that showed only
    in a note holding them, which is what marks them here. Written out as it stood then, not taken from the models."""
    for statement in (
        "ALTER TABLE photos ADD COLUMN on_note BOOLEAN DEFAULT 0 NOT NULL",
        (
            "UPDATE photos SET on_note = 1 WHERE EXISTS (SELECT 1 FROM notes WHERE notes.user_id = photos.user_id "
            "AND notes.photo_id = photos.uid)"
        ),
        (
            "CREATE TABLE shares ( id INTEGER NOT NULL, owner_id INTEGER NOT NULL, day_date VARCHAR(10) NOT NULL, "
            "to_user_id INTEGER NOT NULL, with_values BOOLEAN NOT NULL, with_notes BOOLEAN NOT NULL, "
            "created_at DATETIME NOT NULL, PRIMARY KEY (id), "
            "CONSTRAINT uq_shares_owner_day_to UNIQUE (owner_id, day_date, to_user_id), "
            "FOREIGN KEY(owner_id, day_date) REFERENCES days (user_id, date) ON DELETE CASCADE, "
            "FOREIGN KEY(owner_id) REFERENCES users (id) ON DELETE CASCADE, "
            "FOREIGN KEY(to_user_id) REFERENCES users (id) ON DELETE CASCADE )"
        ),
        "CREATE INDEX ix_shares_to_user_id ON shares (to_user_id)",
        (
            "CREATE TABLE hearts ( share_id INTEGER NOT NULL, at DATETIME NOT NULL, PRIMARY KEY (share_id), "
            "FOREIGN KEY(share_id) REFERENCES shares (id) ON DELETE CASCADE )"
        ),
        (
            "CREATE TABLE share_seen ( share_id INTEGER NOT NULL, at DATETIME NOT NULL, PRIMARY KEY (share_id), "
            "FOREIGN KEY(share_id) REFERENCES shares (id) ON DELETE CASCADE )"
        ),
    ):
        connection.exec_driver_sql(statement)


def _v5_writing_prompts(connection: Connection) -> None:
    """Version 5: the writing prompts each person chose, sealed; and on a note which question it answers, sealed too.
    Written out as it stood then, not taken from the models."""
    for statement in (
        (
            "CREATE TABLE writing_prompts ( user_id INTEGER NOT NULL, content_enc BLOB NOT NULL, "
            "revision INTEGER NOT NULL, updated_at DATETIME NOT NULL, PRIMARY KEY (user_id), "
            "FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE )"
        ),
        "ALTER TABLE notes ADD COLUMN prompt_ref_enc BLOB",
    ):
        connection.exec_driver_sql(statement)


def _v6_immich(connection: Connection) -> None:
    """Version 6: each person's own Immich, sealed; a photo of Immich taken over twice stays one. Written out as it
    stood then, not taken from the models."""
    for statement in (
        (
            "CREATE TABLE immich_links ( user_id INTEGER NOT NULL, content_enc BLOB NOT NULL, "
            "updated_at DATETIME NOT NULL, PRIMARY KEY (user_id), "
            "FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE )"
        ),
        "CREATE UNIQUE INDEX uq_photos_user_asset ON photos (user_id, asset_id)",
    ):
        connection.exec_driver_sql(statement)


def _v7_push(connection: Connection) -> None:
    """Version 7: the devices that get reminders by Web Push, sealed, and the day the last reminder went out for; on
    each account whether it ever signed in (an account seen before has). Written out as it stood then, not taken from
    the models."""
    for statement in (
        "ALTER TABLE users ADD COLUMN signed_in_before BOOLEAN DEFAULT 0 NOT NULL",
        "UPDATE users SET signed_in_before = 1 WHERE last_seen_at IS NOT NULL",
        (
            "CREATE TABLE push_devices ( id INTEGER NOT NULL, uid VARCHAR(32) NOT NULL, user_id INTEGER NOT NULL, "
            "endpoint_key VARCHAR(64) NOT NULL, content_enc BLOB NOT NULL, created_at DATETIME NOT NULL, "
            "last_used_at DATETIME, PRIMARY KEY (id), CONSTRAINT uq_push_devices_uid UNIQUE (uid), "
            "CONSTRAINT uq_push_devices_user_endpoint UNIQUE (user_id, endpoint_key), "
            "FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE )"
        ),
        "CREATE INDEX ix_push_devices_user_id ON push_devices (user_id)",
        (
            "CREATE TABLE reminder_marks ( user_id INTEGER NOT NULL, sent_for VARCHAR(10) NOT NULL, "
            "PRIMARY KEY (user_id), FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE )"
        ),
    ):
        connection.exec_driver_sql(statement)


def _v8_security(connection: Connection) -> None:
    """Version 8: sessions get a name for the list of devices, "stay signed in" and a stage (a session right after the
    password that may only set up the second factor); passkeys, and the handle they carry per account. Sessions from
    before were all of the long kind, and full. Written out as it stood then, not taken from the models."""
    for statement in (
        "ALTER TABLE auth_sessions ADD COLUMN uid VARCHAR(32) DEFAULT '' NOT NULL",
        "UPDATE auth_sessions SET uid = lower(hex(randomblob(16)))",
        "CREATE UNIQUE INDEX uq_auth_sessions_uid ON auth_sessions (uid)",
        "ALTER TABLE auth_sessions ADD COLUMN remember BOOLEAN DEFAULT 1 NOT NULL",
        "ALTER TABLE auth_sessions ADD COLUMN stage VARCHAR(8) DEFAULT 'full' NOT NULL",
        "ALTER TABLE users ADD COLUMN passkey_handle VARCHAR(64) DEFAULT '' NOT NULL",
        (
            "CREATE TABLE passkeys ( id INTEGER NOT NULL, uid VARCHAR(32) NOT NULL, user_id INTEGER NOT NULL, "
            "credential_id BLOB NOT NULL, public_key BLOB NOT NULL, sign_count INTEGER NOT NULL, "
            "name VARCHAR(64) NOT NULL, created_at DATETIME NOT NULL, last_used_at DATETIME, PRIMARY KEY (id), "
            "FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE )"
        ),
        "CREATE UNIQUE INDEX uq_passkeys_uid ON passkeys (uid)",
        "CREATE UNIQUE INDEX uq_passkeys_credential ON passkeys (credential_id)",
        "CREATE INDEX ix_passkeys_user_id ON passkeys (user_id)",
    ):
        connection.exec_driver_sql(statement)


def _v9_recovery(connection: Connection) -> None:
    """Version 9: the links with which a person sets a new password, and the sealed name of an API token (names that
    stand in the clear are sealed when the server starts, once the master key is there). Written out as it stood then,
    not taken from the models."""
    for statement in (
        (
            "CREATE TABLE password_resets ( id INTEGER NOT NULL, account_id INTEGER NOT NULL, "
            "token_hash VARCHAR(64) NOT NULL, created_by INTEGER, created_at DATETIME NOT NULL, "
            "expires_at DATETIME NOT NULL, PRIMARY KEY (id), UNIQUE (token_hash), "
            "FOREIGN KEY(account_id) REFERENCES users (id) ON DELETE CASCADE, "
            "FOREIGN KEY(created_by) REFERENCES users (id) ON DELETE SET NULL )"
        ),
        "CREATE INDEX ix_password_resets_account_id ON password_resets (account_id)",
        "ALTER TABLE api_tokens ADD COLUMN name_enc BLOB",
    ):
        connection.exec_driver_sql(statement)


def _v10_nights_and_locks(connection: Connection) -> None:
    """Version 10: what the operator allows each account (the AI, Immich; both on for the accounts there are), the
    answer of a person to "which day do the notes of this night belong to", and the lock of a day: a day locked for
    good, with the trigger that keeps its row still. Written out as it stood then, not taken from the models."""
    for statement in (
        "ALTER TABLE users ADD COLUMN ai_allowed BOOLEAN DEFAULT 1 NOT NULL",
        "ALTER TABLE users ADD COLUMN immich_allowed BOOLEAN DEFAULT 1 NOT NULL",
        "ALTER TABLE users ADD COLUMN night_for VARCHAR(10)",
        "ALTER TABLE users ADD COLUMN night_day VARCHAR(10)",
        "ALTER TABLE days ADD COLUMN locked_at DATETIME",
        (
            "CREATE TRIGGER trg_days_locked_stays BEFORE UPDATE ON days WHEN OLD.locked_at IS NOT NULL "
            "BEGIN SELECT RAISE(ABORT, 'day is locked'); END"
        ),
    ):
        connection.exec_driver_sql(statement)


def _v11_automatic_writing(connection: Connection) -> None:
    """Version 11: a draft can be one the automatic writing made (it waits for the person), and each person has a mark
    for the day it last tried for. Written out as it stood then, not taken from the models."""
    for statement in (
        "ALTER TABLE drafts ADD COLUMN auto BOOLEAN DEFAULT 0 NOT NULL",
        (
            "CREATE TABLE auto_marks ( user_id INTEGER NOT NULL, tried_for VARCHAR(10) NOT NULL, "
            "PRIMARY KEY (user_id), FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE )"
        ),
    ):
        connection.exec_driver_sql(statement)


def _v12_text_photos(connection: Connection) -> None:
    """Version 12: a photo knows whether it was taken for a picture in the text of a page. Nothing that stands is
    marked: a photo from before was chosen on purpose and stays. Written out as it stood then, not taken from the
    models."""
    connection.exec_driver_sql("ALTER TABLE photos ADD COLUMN for_text BOOLEAN DEFAULT 0 NOT NULL")


def _v13_writing_templates(connection: Connection) -> None:
    """Version 13: the templates each person made for their pages, sealed. Written out as it stood then, not taken from
    the models."""
    connection.exec_driver_sql(
        "CREATE TABLE writing_templates ( user_id INTEGER NOT NULL, content_enc BLOB NOT NULL, "
        "revision INTEGER NOT NULL, updated_at DATETIME NOT NULL, PRIMARY KEY (user_id), "
        "FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE )"
    )


def _v14_time_capsules(connection: Connection) -> None:
    """Version 14: time capsules, the key of each sealed for every person who holds it, and the photos chosen for a
    capsule that is not closed yet. Written out as it stood then, not taken from the models."""
    for statement in (
        (
            "CREATE TABLE capsules ( id INTEGER NOT NULL, uid VARCHAR(32) NOT NULL, sender_id INTEGER, "
            "client_id VARCHAR(36) NOT NULL, request_mac VARCHAR(64) NOT NULL, opens_on VARCHAR(10) NOT NULL, "
            "written_on VARCHAR(10) NOT NULL, "
            "sealed BOOLEAN NOT NULL, title_enc BLOB NOT NULL, text_enc BLOB NOT NULL, photo_uid VARCHAR(32), "
            "photo_width INTEGER, photo_height INTEGER, photo_size INTEGER NOT NULL, revision INTEGER NOT NULL, "
            "created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL, first_opened_at DATETIME, PRIMARY KEY (id), "
            "CONSTRAINT uq_capsules_uid UNIQUE (uid), "
            "CONSTRAINT uq_capsules_sender_client UNIQUE (sender_id, client_id), "
            "FOREIGN KEY(sender_id) REFERENCES users (id) ON DELETE SET NULL )"
        ),
        (
            "CREATE TABLE capsule_keys ( capsule_id INTEGER NOT NULL, user_id INTEGER NOT NULL, "
            "recipient BOOLEAN NOT NULL, zone VARCHAR(64) NOT NULL, key_enc BLOB NOT NULL, "
            "arrival_sent BOOLEAN NOT NULL, open_sent BOOLEAN NOT NULL, read_at DATETIME, "
            "PRIMARY KEY (capsule_id, user_id), "
            "FOREIGN KEY(capsule_id) REFERENCES capsules (id) ON DELETE CASCADE, "
            "FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE )"
        ),
        (
            "CREATE TABLE capsule_uploads ( uid VARCHAR(32) NOT NULL, user_id INTEGER NOT NULL, "
            "upload_id VARCHAR(36) NOT NULL, width INTEGER NOT NULL, height INTEGER NOT NULL, size INTEGER NOT NULL, "
            "preview_size INTEGER NOT NULL, created_at DATETIME NOT NULL, PRIMARY KEY (uid), "
            "CONSTRAINT uq_capsule_uploads_user_upload UNIQUE (user_id, upload_id), "
            "FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE )"
        ),
        "CREATE INDEX ix_capsules_sender_id ON capsules (sender_id)",
        "CREATE INDEX ix_capsule_keys_user_id ON capsule_keys (user_id)",
        "CREATE INDEX ix_capsule_uploads_user_id ON capsule_uploads (user_id)",
    ):
        connection.exec_driver_sql(statement)


def _v15_family_question(connection: Connection) -> None:
    """Version 15: the answers to the family question, one per person and day, sealed. Written out as it stood then,
    not taken from the models."""
    connection.exec_driver_sql(
        "CREATE TABLE family_answers ( id INTEGER NOT NULL, user_id INTEGER NOT NULL, date VARCHAR(10) NOT NULL, "
        "question VARCHAR(16) NOT NULL, text_enc BLOB NOT NULL, note_uid VARCHAR(36), created_at DATETIME NOT NULL, "
        "updated_at DATETIME NOT NULL, PRIMARY KEY (id), "
        "CONSTRAINT uq_family_answers_user_date UNIQUE (user_id, date), "
        "FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE )"
    )


def _v16_capsule_photos(connection: Connection) -> None:
    """Version 16: a time capsule holds any number of photos, in a table of their own; the one photo a capsule had moves
    there as its first, its files and their seal as they are (bound to the capsule, the photo, the day and the seal,
    not to its place). The letters written so far are plain words: they are marked so, and given out escaped, never
    read as Markdown. Written out as it stood then, not taken from the models."""
    for statement in (
        (
            "CREATE TABLE capsule_photos ( uid VARCHAR(32) NOT NULL, capsule_id INTEGER NOT NULL, "
            "position INTEGER NOT NULL, width INTEGER NOT NULL, height INTEGER NOT NULL, size INTEGER NOT NULL, "
            "PRIMARY KEY (uid), CONSTRAINT uq_capsule_photos_capsule_position UNIQUE (capsule_id, position), "
            "FOREIGN KEY(capsule_id) REFERENCES capsules (id) ON DELETE CASCADE )"
        ),
        (
            "INSERT INTO capsule_photos (uid, capsule_id, position, width, height, size) "
            "SELECT photo_uid, id, 0, coalesce(photo_width, 0), coalesce(photo_height, 0), photo_size FROM capsules "
            "WHERE photo_uid IS NOT NULL"
        ),
        "ALTER TABLE capsules DROP COLUMN photo_uid",
        "ALTER TABLE capsules DROP COLUMN photo_width",
        "ALTER TABLE capsules DROP COLUMN photo_height",
        "ALTER TABLE capsules DROP COLUMN photo_size",
        "ALTER TABLE capsules ADD COLUMN plain BOOLEAN DEFAULT 0 NOT NULL",
        "UPDATE capsules SET plain = 1",
    ):
        connection.exec_driver_sql(statement)


def _v17_sign_in_providers(connection: Connection) -> None:
    """Version 17: the sign-in providers as a list: one row per provider, one per linked
    identity, and a mark on a session that came through a provider which checks the second factor itself. The provider
    of the settings and the subjects of the accounts become rows of these tables at the start after this step
    (``services/oidc_store.migrate_settings``); the old settings and the column stay as the way back. Every new column
    has a default in the database: 0.6 writes sessions without it. Written out as it stood then, not taken from the
    models."""
    for statement in (
        "ALTER TABLE auth_sessions ADD COLUMN provider_checked BOOLEAN DEFAULT 0 NOT NULL",
        (
            "CREATE TABLE oidc_providers ( id INTEGER NOT NULL, slug VARCHAR(40) NOT NULL, "
            "label VARCHAR(64) NOT NULL, issuer VARCHAR(500) NOT NULL, client_id VARCHAR(255) NOT NULL, "
            "client_secret_enc TEXT DEFAULT '' NOT NULL, scopes VARCHAR(500) DEFAULT 'openid profile email' NOT NULL, "
            "enabled BOOLEAN DEFAULT 1 NOT NULL, "
            "auto_create BOOLEAN DEFAULT 0 NOT NULL, trusts_second_factor BOOLEAN DEFAULT 1 NOT NULL, "
            "managed VARCHAR(20) DEFAULT '' NOT NULL, position INTEGER DEFAULT 0 NOT NULL, "
            "redirect_path VARCHAR(300) DEFAULT '' NOT NULL, registered_redirect VARCHAR(500) DEFAULT '' NOT NULL, "
            "created_at DATETIME NOT NULL, PRIMARY KEY (id), UNIQUE (slug) )"
        ),
        (
            "CREATE TABLE oidc_links ( id INTEGER NOT NULL, provider_id INTEGER NOT NULL, "
            "subject VARCHAR(255) NOT NULL, account_id INTEGER NOT NULL, issuer VARCHAR(500) NOT NULL, "
            "email VARCHAR(320), created_at DATETIME NOT NULL, last_used_at DATETIME, PRIMARY KEY (id), "
            "CONSTRAINT uq_oidc_links_provider_subject UNIQUE (provider_id, subject), "
            "CONSTRAINT uq_oidc_links_provider_account UNIQUE (provider_id, account_id), "
            "FOREIGN KEY(provider_id) REFERENCES oidc_providers (id) ON DELETE CASCADE, "
            "FOREIGN KEY(account_id) REFERENCES users (id) ON DELETE CASCADE )"
        ),
        "CREATE INDEX ix_oidc_links_account_id ON oidc_links (account_id)",
        "CREATE INDEX ix_oidc_links_provider_id ON oidc_links (provider_id)",
    ):
        connection.exec_driver_sql(statement)


def _v18_attachments(connection: Connection) -> None:
    """Version 18: attachments of a day (videos, sounds, PDFs, links), their files sealed in pieces in the media folder,
    with the triggers that keep a locked day's attachments as they are. Written out as it stood then, not taken from
    the models."""
    for statement in (
        (
            "CREATE TABLE attachments ( id INTEGER NOT NULL, uid VARCHAR(32) NOT NULL, user_id INTEGER NOT NULL, "
            "date VARCHAR(10) NOT NULL, kind VARCHAR(8) NOT NULL, status VARCHAR(12) NOT NULL, file_id VARCHAR(32), "
            "size INTEGER NOT NULL, preview_size INTEGER NOT NULL, upload_id VARCHAR(36), meta_enc BLOB NOT NULL, "
            "created_at DATETIME NOT NULL, queued_at DATETIME, PRIMARY KEY (id), "
            "CONSTRAINT uq_attachments_uid UNIQUE (uid), "
            "CONSTRAINT uq_attachments_user_upload UNIQUE (user_id, upload_id), "
            "FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE )"
        ),
        "CREATE INDEX ix_attachments_user_date ON attachments (user_id, date)",
        "CREATE INDEX ix_attachments_status ON attachments (status)",
        (
            "CREATE TRIGGER trg_attachments_locked_insert BEFORE INSERT ON attachments WHEN EXISTS (SELECT 1 FROM days "
            "WHERE days.user_id = NEW.user_id AND days.date = NEW.date AND days.locked_at IS NOT NULL) "
            "BEGIN SELECT RAISE(ABORT, 'day is locked'); END"
        ),
        (
            "CREATE TRIGGER trg_attachments_locked_delete BEFORE DELETE ON attachments WHEN EXISTS (SELECT 1 FROM days "
            "WHERE days.user_id = OLD.user_id AND days.date = OLD.date AND days.locked_at IS NOT NULL) "
            "AND EXISTS (SELECT 1 FROM users WHERE users.id = OLD.user_id) "
            "BEGIN SELECT RAISE(ABORT, 'day is locked'); END"
        ),
        (
            "CREATE TRIGGER trg_attachments_locked_move BEFORE UPDATE OF user_id, date ON attachments "
            "WHEN (NEW.user_id IS NOT OLD.user_id OR NEW.date IS NOT OLD.date) AND EXISTS (SELECT 1 FROM days "
            "WHERE days.locked_at IS NOT NULL AND ((days.user_id = OLD.user_id AND days.date = OLD.date) "
            "OR (days.user_id = NEW.user_id AND days.date = NEW.date))) "
            "BEGIN SELECT RAISE(ABORT, 'day is locked'); END"
        ),
    ):
        connection.exec_driver_sql(statement)


#: ``MIGRATIONS[n]`` brings a database from version ``n - 1`` to ``n``. Version 1 is the first schema; it has no step.
def _has_column(connection: Connection, table: str, column: str) -> bool:
    rows = connection.exec_driver_sql(f'PRAGMA table_info("{table}")').all()
    return any(row[1] == column for row in rows)


#: What the shared account module adds to ``users``, ``invites`` and ``password_resets`` (column, its declaration).
#: Every one has a default that describes the Bestand: 0.12.0 writes rows without naming them.
_ACCOUNT_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("users", "email_confirmed", "BOOLEAN DEFAULT 1 NOT NULL"),
    ("users", "email_proven", "BOOLEAN DEFAULT 0 NOT NULL"),
    ("users", "email_source", "VARCHAR(16) DEFAULT '' NOT NULL"),
    ("users", "offered_email", "VARCHAR(255) DEFAULT '' NOT NULL"),
    ("users", "offered_email_provider", "VARCHAR(80) DEFAULT '' NOT NULL"),
    ("users", "declined_email", "VARCHAR(255) DEFAULT '' NOT NULL"),
    ("users", "avatar_source", "VARCHAR(16) DEFAULT '' NOT NULL"),
    ("users", "device_key", "VARCHAR(64) DEFAULT '' NOT NULL"),
    ("users", "totp_pending", "TEXT DEFAULT '' NOT NULL"),
    ("users", "totp_pending_until", "DATETIME"),
    ("users", "new_password_origin", "VARCHAR(16) DEFAULT '' NOT NULL"),
    ("users", "password_reset_notice", "BOOLEAN DEFAULT 0 NOT NULL"),
    ("users", "password_changed_at", "DATETIME"),
    # The shared account module 1.1.0: deleted with 30 days to bring back, a storage limit of its own.
    ("users", "deleted_at", "DATETIME"),
    ("users", "storage_limit", "BIGINT"),
    # konten 1.2.0: the browser's language at the account, for its mails while it chose none; "" for the Bestand.
    ("users", "browser_language", "VARCHAR(16) DEFAULT '' NOT NULL"),
    ("invites", "display_name", "VARCHAR(80) DEFAULT '' NOT NULL"),
    ("invites", "mailed", "BOOLEAN DEFAULT 0 NOT NULL"),
    ("password_resets", "origin", "VARCHAR(16) DEFAULT 'self' NOT NULL"),
    ("auth_sessions", "kind", "VARCHAR(8) DEFAULT 'browser' NOT NULL"),
)

_ACCOUNT_TABLES: tuple[str, ...] = (
    (
        "CREATE TABLE IF NOT EXISTS former_names ( id INTEGER NOT NULL, account_id INTEGER, name VARCHAR(64) NOT NULL, "
        "created_at DATETIME NOT NULL, PRIMARY KEY (id), FOREIGN KEY(account_id) REFERENCES users (id) "
        "ON DELETE SET NULL )"
    ),
    "CREATE INDEX IF NOT EXISTS ix_former_names_account_id ON former_names (account_id)",
    (
        "CREATE TABLE IF NOT EXISTS email_changes ( id INTEGER NOT NULL, account_id INTEGER NOT NULL, "
        "address VARCHAR(255) NOT NULL, token_hash VARCHAR(64) NOT NULL, created_at DATETIME NOT NULL, "
        "expires_at DATETIME NOT NULL, PRIMARY KEY (id), UNIQUE (token_hash), "
        "FOREIGN KEY(account_id) REFERENCES users (id) ON DELETE CASCADE )"
    ),
    "CREATE INDEX IF NOT EXISTS ix_email_changes_account_id ON email_changes (account_id)",
    "CREATE TABLE IF NOT EXISTS setup_claims ( id INTEGER NOT NULL, created_at DATETIME NOT NULL, PRIMARY KEY (id) )",
    "CREATE TABLE IF NOT EXISTS failed_unknown ( id INTEGER NOT NULL, count INTEGER NOT NULL, PRIMARY KEY (id) )",
    (
        "CREATE TABLE IF NOT EXISTS mail_outbox ( id INTEGER NOT NULL, letter TEXT NOT NULL, "
        "created_at DATETIME NOT NULL, next_at DATETIME, attempts INTEGER NOT NULL, sent_at DATETIME, "
        "error VARCHAR(500) NOT NULL, PRIMARY KEY (id) )"
    ),
    "CREATE INDEX IF NOT EXISTS ix_mail_outbox_next_at ON mail_outbox (next_at)",
)


def accounts_missing(connection: Connection) -> bool:
    """The database still lacks something of the shared account module (made by 0.12.0 or before)."""
    if not _has_column(connection, "users", "email_proven"):
        return True
    if not _has_column(connection, "mail_outbox", "key"):
        return True
    return any(not _has_column(connection, table, column) for table, column, _ in _ACCOUNT_COLUMNS)


def _person_limit(connection: Connection) -> int | None:
    """The server's "GB per person" (``storage_per_person_gb``, 5 when never saved) in bytes; None for no limit."""
    import json

    from .services.settings_service import DEFAULTS

    row = connection.exec_driver_sql("SELECT value FROM settings WHERE key = 'storage_per_person_gb'").first()
    try:
        value = json.loads(row[0]) if row is not None and isinstance(row[0], str) else (
            row[0] if row is not None else DEFAULTS["storage_per_person_gb"])
        gb = float(value or 0)
    except (TypeError, ValueError):
        gb = 0.0
    return int(gb * 1024**3) if gb > 0 else None


def _additions_accounts(connection: Connection) -> None:
    """The shared account module (``vendor/nexkonten``, ``services/konten_store.py``), on top of 0.12.0: the columns
    and tables above, then what a database of 0.12.0 needs once (only the first time, when the columns came):

    - an address that followed a provider is marked so (``email_source``); every address counts (column default);
    - links of 0.12.0 made by an operator are the operator's (``origin``);
    - "Require a second factor" was on from the start without a row in ``settings``; the default is off now (draft,
      part 2), so a database **with accounts** and without the row gets the row with the value it had: on.

    At every start: accounts without the key of their known browsers get one, and the expression indexes (unique
    usernames without regard to case only when no two names differ in case alone; addresses never unique, 0.12.0 let
    two accounts share one)."""
    import secrets as _secrets

    first = not _has_column(connection, "users", "email_proven")
    for table, column, declaration in _ACCOUNT_COLUMNS:
        if not _has_column(connection, table, column):
            connection.exec_driver_sql(f'ALTER TABLE "{table}" ADD COLUMN {column} {declaration}')
            if (table, column) == ("users", "email_source"):
                connection.exec_driver_sql(
                    "UPDATE users SET email_source = 'provider' WHERE sign_in = 'oidc' AND email <> ''")
            if (table, column) == ("password_resets", "origin"):
                connection.exec_driver_sql(
                    "UPDATE password_resets SET origin = 'operator' WHERE created_by IS NOT NULL")
            if (table, column) == ("users", "deleted_at"):
                # konten 1.1.0 (plan E23): the first start of 1.1.0 marks every address that counts as proven, so
                # addresses of before the update need no link; only one entered from now on does.
                connection.exec_driver_sql(
                    "UPDATE users SET email_proven = 1 WHERE email <> '' AND email_confirmed = 1")
            if (table, column) == ("users", "storage_limit"):
                # Plan E24: the server's "GB per person" of before becomes the limit of every account (0: none).
                connection.exec_driver_sql(
                    "UPDATE users SET storage_limit = ? WHERE storage_limit IS NULL", (_person_limit(connection),))
    for statement in _ACCOUNT_TABLES:
        connection.exec_driver_sql(statement)
    # post 1.1.0: a letter of the app goes out once (its key), the table of 0.12.0's additions without it gets it.
    if not _has_column(connection, "mail_outbox", "key"):
        connection.exec_driver_sql('ALTER TABLE mail_outbox ADD COLUMN "key" VARCHAR(120)')
    connection.exec_driver_sql('CREATE UNIQUE INDEX IF NOT EXISTS ix_mail_outbox_key ON mail_outbox ("key")')
    if first:
        accounts = connection.exec_driver_sql("SELECT count(*) FROM users").scalar() or 0
        row = connection.exec_driver_sql("SELECT 1 FROM settings WHERE key = 'two_factor_required'").first()
        if accounts and row is None:
            connection.exec_driver_sql("INSERT INTO settings (key, value) VALUES ('two_factor_required', 'true')")
            logger.info("Second factor stays required as before the update (the default is off from now on)")
    for (account_id,) in connection.exec_driver_sql("SELECT id FROM users WHERE device_key = ''").all():
        connection.exec_driver_sql("UPDATE users SET device_key = ? WHERE id = ?", (_secrets.token_hex(16), account_id))
    doubles = connection.exec_driver_sql(
        "SELECT lower(name) FROM users GROUP BY lower(name) HAVING count(*) > 1").first()
    if doubles is None:
        connection.exec_driver_sql("CREATE UNIQUE INDEX IF NOT EXISTS uq_users_name_lower ON users (lower(name))")
    else:
        logger.warning("Two accounts have names that differ only in case; the unique index waits until one is renamed")
    connection.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_users_email_lower ON users (lower(email))")
    connection.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_former_names_lower ON former_names (lower(name))")


#: The tables of the shared module mcp (AI tools, ``services/mcp_store.py``): new, so 0.12.0 opens the database without
#: knowing them; written out as they stand (``models.McpKey`` and the others).
_MCP_TABLES: tuple[str, ...] = (
    (
        "CREATE TABLE IF NOT EXISTS mcp_keys ( id INTEGER NOT NULL, account_id INTEGER NOT NULL, "
        "name VARCHAR(200) NOT NULL, name_enc BLOB, level VARCHAR(8) NOT NULL, token_hash VARCHAR(64) NOT NULL, "
        "prefix VARCHAR(16) NOT NULL, created_at DATETIME NOT NULL, last_used_at DATETIME, expires_at DATETIME, "
        "blocked_at DATETIME, extras TEXT NOT NULL, client_id VARCHAR(64), refresh_hash VARCHAR(64), "
        "signed_in_at DATETIME, refreshed_at DATETIME, PRIMARY KEY (id), "
        "FOREIGN KEY(account_id) REFERENCES users (id) ON DELETE CASCADE, UNIQUE (token_hash) )"
    ),
    "CREATE INDEX IF NOT EXISTS ix_mcp_keys_account_id ON mcp_keys (account_id)",
    "CREATE INDEX IF NOT EXISTS ix_mcp_keys_client_id ON mcp_keys (client_id)",
    "CREATE INDEX IF NOT EXISTS ix_mcp_keys_refresh_hash ON mcp_keys (refresh_hash)",
    (
        "CREATE TABLE IF NOT EXISTS mcp_clients ( id VARCHAR(64) NOT NULL, name VARCHAR(200) NOT NULL, "
        "redirect_uris TEXT NOT NULL, created_at DATETIME NOT NULL, last_used_at DATETIME, PRIMARY KEY (id) )"
    ),
    (
        "CREATE TABLE IF NOT EXISTS mcp_codes ( code_hash VARCHAR(64) NOT NULL, client_id VARCHAR(64) NOT NULL, "
        "account_id INTEGER NOT NULL, redirect_uri TEXT NOT NULL, challenge VARCHAR(128) NOT NULL, "
        "level VARCHAR(8) NOT NULL, extras TEXT NOT NULL, resource TEXT NOT NULL, expires_at DATETIME NOT NULL, "
        "PRIMARY KEY (code_hash), FOREIGN KEY(account_id) REFERENCES users (id) ON DELETE CASCADE )"
    ),
    "CREATE INDEX IF NOT EXISTS ix_mcp_codes_account_id ON mcp_codes (account_id)",
    (
        "CREATE TABLE IF NOT EXISTS mcp_spent ( token_hash VARCHAR(64) NOT NULL, key_id INTEGER NOT NULL, "
        "spent_at DATETIME NOT NULL, PRIMARY KEY (token_hash) )"
    ),
    "CREATE INDEX IF NOT EXISTS ix_mcp_spent_key_id ON mcp_spent (key_id)",
    (
        "CREATE TABLE IF NOT EXISTS mcp_tool_rights ( key_id INTEGER NOT NULL, tool VARCHAR(64) NOT NULL, "
        "value VARCHAR(8) NOT NULL, PRIMARY KEY (key_id, tool) )"
    ),
    (
        "CREATE TABLE IF NOT EXISTS mcp_requests ( id INTEGER NOT NULL, account_id INTEGER NOT NULL, "
        "key_id INTEGER NOT NULL, tool VARCHAR(64) NOT NULL, status VARCHAR(16) NOT NULL, "
        "created_at DATETIME NOT NULL, expires_at DATETIME NOT NULL, decided_at DATETIME, "
        "decided_by VARCHAR(200) NOT NULL, dangerous BOOLEAN NOT NULL, body_enc BLOB, result_enc BLOB, "
        "PRIMARY KEY (id), FOREIGN KEY(account_id) REFERENCES users (id) ON DELETE CASCADE )"
    ),
    "CREATE INDEX IF NOT EXISTS ix_mcp_requests_account_id ON mcp_requests (account_id)",
    "CREATE INDEX IF NOT EXISTS ix_mcp_requests_key_id ON mcp_requests (key_id)",
)


#: The shared module ki: "what went out" to the AI (``models.AiEvent``).
_KI_TABLES: tuple[str, ...] = (
    (
        "CREATE TABLE IF NOT EXISTS ai_events ( id INTEGER NOT NULL, account_id INTEGER NOT NULL, "
        "at DATETIME NOT NULL, task VARCHAR(40) NOT NULL, \"to\" VARCHAR(255) NOT NULL, "
        "model VARCHAR(200) NOT NULL, manual BOOLEAN NOT NULL, chars INTEGER NOT NULL, outcome VARCHAR(40) NOT NULL, "
        "sent TEXT NOT NULL, PRIMARY KEY (id), "
        "FOREIGN KEY(account_id) REFERENCES users (id) ON DELETE CASCADE )"
    ),
    "CREATE INDEX IF NOT EXISTS ix_ai_events_account_id ON ai_events (account_id)",
    (
        "CREATE TABLE IF NOT EXISTS ai_own_access ( account_id INTEGER NOT NULL, api VARCHAR(16) NOT NULL, "
        "url VARCHAR(255) NOT NULL, model VARCHAR(200) NOT NULL, key_enc TEXT NOT NULL, PRIMARY KEY (account_id), "
        "FOREIGN KEY(account_id) REFERENCES users (id) ON DELETE CASCADE )"
    ),
)


#: The shared module verbinden: connections with the other nex apps (``models_verbinden``).
_VB_TABLES: tuple[str, ...] = (
    (
        "CREATE TABLE IF NOT EXISTS vb_codes ( code_hash VARCHAR(64) NOT NULL, account_id INTEGER NOT NULL, partner "
        "VARCHAR(32) NOT NULL, partner_base VARCHAR(500) NOT NULL, redirect_uri VARCHAR(2048) NOT NULL, challenge "
        "VARCHAR(200) NOT NULL, areas_granted JSON, expires_at DATETIME NOT NULL, PRIMARY KEY (code_hash), FOREIGN "
        "KEY(account_id) REFERENCES users (id) ON DELETE CASCADE )"
    ),
    (
        "CREATE TABLE IF NOT EXISTS vb_connections ( id VARCHAR(64) NOT NULL, account_id INTEGER NOT NULL, partner "
        "VARCHAR(32) NOT NULL, partner_base VARCHAR(500) NOT NULL, partner_account VARCHAR(200) NOT NULL, uses JSON "
        "NOT NULL, grants JSON NOT NULL, areas_granted JSON, areas_used JSON, held TEXT NOT NULL, issued_access_hash "
        "VARCHAR(64) NOT NULL, issued_refresh_hash VARCHAR(64) NOT NULL, issued_access_expires DATETIME NOT NULL, "
        "created_at DATETIME NOT NULL, used_at DATETIME, ok_at DATETIME, state VARCHAR(16) NOT NULL, stale_since "
        "DATETIME, problem VARCHAR(64), partner_version VARCHAR(40) NOT NULL, PRIMARY KEY (id), CONSTRAINT "
        "uq_vb_connection_partner UNIQUE (account_id, partner), FOREIGN KEY(account_id) REFERENCES users (id) ON "
        "DELETE CASCADE, UNIQUE (issued_access_hash), UNIQUE (issued_refresh_hash) )"
    ),
    (
        "CREATE TABLE IF NOT EXISTS vb_pending ( state_hash VARCHAR(64) NOT NULL, account_id INTEGER NOT NULL, "
        "partner VARCHAR(32) NOT NULL, partner_base VARCHAR(500) NOT NULL, verifier VARCHAR(200) NOT NULL, "
        "areas_granted JSON, created_at DATETIME NOT NULL, PRIMARY KEY (state_hash), FOREIGN KEY(account_id) "
        "REFERENCES users (id) ON DELETE CASCADE )"
    ),
    (
        "CREATE TABLE IF NOT EXISTS vb_spent ( token_hash VARCHAR(64) NOT NULL, connection_id VARCHAR(64) NOT NULL, "
        "at INTEGER NOT NULL, PRIMARY KEY (token_hash) )"
    ),
    (
        "CREATE TABLE IF NOT EXISTS vb_waiting ( id INTEGER NOT NULL, account_id INTEGER NOT NULL, partner_base "
        "VARCHAR(500) NOT NULL, token TEXT NOT NULL, since DATETIME NOT NULL, PRIMARY KEY (id) )"
    ),
    "CREATE INDEX IF NOT EXISTS ix_vb_codes_account_id ON vb_codes (account_id)",
    "CREATE INDEX IF NOT EXISTS ix_vb_connections_account_id ON vb_connections (account_id)",
    "CREATE INDEX IF NOT EXISTS ix_vb_pending_account_id ON vb_pending (account_id)",
    "CREATE INDEX IF NOT EXISTS ix_vb_spent_connection_id ON vb_spent (connection_id)",
)


def mcp_missing(connection: Connection) -> bool:
    """The database still lacks the tables of the AI tools or of "what went out" to the AI (made by 0.12.0 or the
    accounts' additions before)."""
    found = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?"
    tables = ("mcp_requests", "ai_events", "ai_own_access", "vb_connections")
    return any(connection.exec_driver_sql(found, (name,)).first() is None for name in tables)


def _additions_mcp(connection: Connection) -> None:
    """The shared modules mcp, ki and verbinden: their tables. Nothing else changes; MCP stays off until the operator
    switches it on (it never was on in nexdiary, decision 5)."""
    for statement in _MCP_TABLES + _KI_TABLES + _VB_TABLES:
        connection.exec_driver_sql(statement)


#: The shared module geraete (``models.AppDevice`` and the others): paired iPhones, iPads and Macs, the pairings started
#: in the browser, the one-time codes of the sign-in in the browser and the moments of disconnected devices that came
#: in over iCloud. Written out as they stood then, not taken from the models.
_GERAETE_TABLES: tuple[str, ...] = (
    (
        "CREATE TABLE IF NOT EXISTS app_devices ( id INTEGER NOT NULL, account_id INTEGER NOT NULL, "
        "name VARCHAR(80) NOT NULL, key_hash VARCHAR(64) NOT NULL, created_at DATETIME NOT NULL, "
        "last_seen_at DATETIME, kind VARCHAR(16) NOT NULL, model VARCHAR(64), system VARCHAR(64), "
        "app_version VARCHAR(32), via VARCHAR(16), push_ticket VARCHAR(1024), push_key VARCHAR(64), "
        "push_understands JSON, push_kinds JSON, PRIMARY KEY (id), "
        "FOREIGN KEY(account_id) REFERENCES users (id) ON DELETE CASCADE, UNIQUE (key_hash) )"
    ),
    "CREATE INDEX IF NOT EXISTS ix_app_devices_account_id ON app_devices (account_id)",
    (
        "CREATE TABLE IF NOT EXISTS app_pairings ( id VARCHAR(32) NOT NULL, account_id INTEGER NOT NULL, "
        "secret_hash VARCHAR(64) NOT NULL, code_hash VARCHAR(64) NOT NULL, created_at DATETIME NOT NULL, "
        "expires_at DATETIME NOT NULL, used_at DATETIME, device_id INTEGER, PRIMARY KEY (id), "
        "FOREIGN KEY(account_id) REFERENCES users (id) ON DELETE CASCADE )"
    ),
    "CREATE INDEX IF NOT EXISTS ix_app_pairings_code_hash ON app_pairings (code_hash)",
    "CREATE INDEX IF NOT EXISTS ix_app_pairings_account_id ON app_pairings (account_id)",
    (
        "CREATE TABLE IF NOT EXISTS app_codes ( code_hash VARCHAR(64) NOT NULL, account_id INTEGER NOT NULL, "
        "state VARCHAR(200) NOT NULL, challenge VARCHAR(200), created_at DATETIME NOT NULL, "
        "expires_at DATETIME NOT NULL, used_at DATETIME, PRIMARY KEY (code_hash), "
        "FOREIGN KEY(account_id) REFERENCES users (id) ON DELETE CASCADE )"
    ),
    "CREATE INDEX IF NOT EXISTS ix_app_codes_account_id ON app_codes (account_id)",
    (
        "CREATE TABLE IF NOT EXISTS app_gone_siblings ( id INTEGER NOT NULL, account_id INTEGER NOT NULL, "
        "created_at DATETIME NOT NULL, PRIMARY KEY (id), "
        "FOREIGN KEY(account_id) REFERENCES users (id) ON DELETE CASCADE )"
    ),
    "CREATE INDEX IF NOT EXISTS ix_app_gone_siblings_account_id ON app_gone_siblings (account_id)",
)


def geraete_missing(connection: Connection) -> bool:
    """The database still lacks the tables of the paired devices (made by 0.15.0 or before)."""
    found = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?"
    tables = ("app_devices", "app_pairings", "app_codes", "app_gone_siblings")
    return any(connection.exec_driver_sql(found, (name,)).first() is None for name in tables)


def _additions_geraete(connection: Connection) -> None:
    """The shared module geraete: its tables. Nothing else changes; no device is paired before somebody pairs one."""
    for statement in _GERAETE_TABLES:
        connection.exec_driver_sql(statement)


#: What changed, for the app (``services/app_sync.py``, ``models.AppSeq`` and ``models.AppStamp``): the counter of the
#: server and the last number of every day and collection of a person. Written out as they stood then.
_APP_SYNC_TABLES: tuple[str, ...] = (
    (
        "CREATE TABLE IF NOT EXISTS app_seq ( id INTEGER NOT NULL, seq INTEGER NOT NULL, "
        "floor INTEGER DEFAULT 0 NOT NULL, PRIMARY KEY (id) )"
    ),
    (
        "CREATE TABLE IF NOT EXISTS app_stamps ( user_id INTEGER NOT NULL, kind VARCHAR(16) NOT NULL, "
        "key VARCHAR(16) NOT NULL, seq INTEGER NOT NULL, PRIMARY KEY (user_id, kind, key), "
        "FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE )"
    ),
    "CREATE INDEX IF NOT EXISTS ix_app_stamps_user_seq ON app_stamps (user_id, seq)",
)

_UPSERT = "ON CONFLICT (user_id, kind, key) DO UPDATE SET seq = excluded.seq;"


def _stamp(user: str, kind: str, key: str, when: str = "") -> str:
    """The next number of the server for one day or collection of one person. Only while the person's row is there:
    deleting an account deletes its days through the same triggers after the row is gone, and a stamp then would fail
    its foreign key (the stamps go with the account)."""
    extra = f" AND ({when})" if when else ""
    return (
        "UPDATE app_seq SET seq = seq + 1 WHERE id = 1; "  # noqa: S608 - constants
        f"INSERT INTO app_stamps (user_id, kind, key, seq) SELECT {user}, '{kind}', {key}, seq FROM app_seq "
        f"WHERE id = 1 AND EXISTS (SELECT 1 FROM users WHERE users.id = {user}){extra} {_UPSERT}"
    )


def _stamp_each(people: str, kind: str, key: str) -> str:
    """The next number for each person ``people`` names (a select of ``u`` and ``k``, every person at most once):
    they share it, which is no harm, since a number is read per person."""
    return (
        "UPDATE app_seq SET seq = seq + 1 WHERE id = 1; "  # noqa: S608 - constants
        f"INSERT INTO app_stamps (user_id, kind, key, seq) SELECT them.u, '{kind}', {key}, "
        f"(SELECT seq FROM app_seq WHERE id = 1) FROM ({people}) AS them "
        f"WHERE EXISTS (SELECT 1 FROM users WHERE users.id = them.u) {_UPSERT}"
    )


def _day_rows(table: str, user: str = "user_id", day: str = "date") -> list[tuple[str, str, str]]:
    """A table that holds a part of a day: every insert, change and delete stamps that day (both days when a row moves
    to another one)."""
    moved = f"NEW.{user} IS NOT OLD.{user} OR NEW.{day} IS NOT OLD.{day}"
    return [
        (f"trg_app_{table}_insert", f"AFTER INSERT ON {table}", _stamp(f"NEW.{user}", "day", f"NEW.{day}")),
        (f"trg_app_{table}_update", f"AFTER UPDATE ON {table}",
         _stamp(f"OLD.{user}", "day", f"OLD.{day}") + " " + _stamp(f"NEW.{user}", "day", f"NEW.{day}", moved)),
        (f"trg_app_{table}_delete", f"AFTER DELETE ON {table}", _stamp(f"OLD.{user}", "day", f"OLD.{day}")),
    ]


def _collection(table: str, kind: str) -> list[tuple[str, str, str]]:
    return [
        (f"trg_app_{table}_{event}", f"AFTER {event.upper()} ON {table}",
         _stamp(f"{row}.user_id", kind, "''"))
        for event, row in (("insert", "NEW"), ("update", "NEW"), ("delete", "OLD"))
    ]


def _recipients(row: str) -> str:
    return f"SELECT to_user_id AS u FROM shares WHERE owner_id = {row}.user_id AND day_date = {row}.date"  # noqa: S608


def _holders(capsule: str) -> str:
    return f"SELECT user_id AS u FROM capsule_keys WHERE capsule_id = {capsule}"  # noqa: S608 - constants


#: The people who take part in the family question: an answer is news to each of them.
_FAMILY = ("SELECT id AS u FROM users WHERE CASE WHEN json_valid(profile) THEN json_extract(profile, '$.family') END "
           "= 1")

_ACCOUNT_CHANGED = " OR ".join(f"NEW.{column} IS NOT OLD.{column}"
                               for column in ("profile", "display_name", "name", "avatar_at", "language"))

#: Every trigger that keeps the stamps: (name, when, body). Whatever writes (the web, the app, ``/api/v1``, MCP, the
#: planners, raw SQL) gives the day or the collection it touched a new number.
_APP_SYNC_TRIGGERS: tuple[tuple[str, str, str], ...] = (
    (
        "trg_app_days_insert", "AFTER INSERT ON days", _stamp("NEW.user_id", "day", "NEW.date"),
    ),
    (
        # What the people a day is shared with read changes with it.
        "trg_app_days_update", "AFTER UPDATE ON days",
        _stamp("NEW.user_id", "day", "NEW.date") + " "
        + _stamp_each(_recipients("NEW"), "signal", "'shared_with_me'"),
    ),
    (
        "trg_app_days_delete", "AFTER DELETE ON days",
        _stamp("OLD.user_id", "day", "OLD.date") + " " + _stamp_each(_recipients("OLD"), "signal", "'shared_with_me'"),
    ),
    *_day_rows("notes"),
    *_day_rows("photos"),
    *_day_rows("drafts"),
    *_day_rows("attachments"),
    *[
        (f"trg_app_shares_{event}", f"AFTER {event.upper()} ON shares",
         _stamp(f"{row}.owner_id", "day", f"{row}.day_date") + " "
         + _stamp(f"{row}.to_user_id", "signal", "'shared_with_me'"))
        for event, row in (("insert", "NEW"), ("update", "NEW"), ("delete", "OLD"))
    ],
    *[
        # A heart is the owner's news: the day shows who sent one.
        (f"trg_app_hearts_{event}", f"AFTER {event.upper()} ON hearts",
         _stamp_each(f"SELECT owner_id AS u, day_date AS k FROM shares WHERE id = {row}.share_id",  # noqa: S608
                     "day", "them.k"))
        for event, row in (("insert", "NEW"), ("update", "NEW"), ("delete", "OLD"))
    ],
    *[
        (f"trg_app_share_seen_{event}", f"AFTER {event.upper()} ON share_seen",
         _stamp_each(f"SELECT to_user_id AS u FROM shares WHERE id = {row}.share_id",  # noqa: S608 - constants
                     "signal", "'shared_with_me'"))
        for event, row in (("insert", "NEW"), ("delete", "OLD"))
    ],
    *_collection("value_defs", "values"),
    *_collection("writing_templates", "templates"),
    *_collection("writing_prompts", "prompts"),
    (
        # Every collection of a new account has a stamp from the start: a full list names it, empty as it is.
        "trg_app_users_insert", "AFTER INSERT ON users",
        " ".join(_stamp("NEW.id", kind, "''") for kind in ("account", "values", "templates", "prompts")),
    ),
    (
        "trg_app_users_update",
        f"AFTER UPDATE OF profile, display_name, name, avatar_at, language ON users WHEN {_ACCOUNT_CHANGED}",
        _stamp("NEW.id", "account", "''"),
    ),
    *[
        (f"trg_app_capsule_keys_{event}", f"AFTER {what} ON capsule_keys",
         _stamp(f"{row}.user_id", "signal", "'capsules'"))
        for event, what, row in (("insert", "INSERT", "NEW"),
                                 ("update", "UPDATE OF read_at, recipient, key_enc", "NEW"),
                                 ("delete", "DELETE", "OLD"))
    ],
    ("trg_app_capsules_update", "AFTER UPDATE ON capsules", _stamp_each(_holders("NEW.id"), "signal", "'capsules'")),
    *[
        (f"trg_app_capsule_photos_{event}", f"AFTER {event.upper()} ON capsule_photos",
         _stamp_each(_holders(f"{row}.capsule_id"), "signal", "'capsules'"))
        for event, row in (("insert", "NEW"), ("delete", "OLD"))
    ],
    *[
        (f"trg_app_family_answers_{event}", f"AFTER {event.upper()} ON family_answers",
         _stamp_each(_FAMILY, "signal", "'family'"))
        for event in ("insert", "update", "delete")
    ],
)

APP_SYNC_TRIGGERS = tuple(name for name, _, _ in _APP_SYNC_TRIGGERS)

#: The first numbers, in the same transaction as the triggers: every day of every account with anything on it, and
#: every collection, so that a full list sees what was there before.
_APP_SYNC_FILL: tuple[str, ...] = (
    (
        "INSERT INTO app_stamps (user_id, kind, key, seq) SELECT u, 'day', k, "  # noqa: S608 - constants
        "(SELECT seq FROM app_seq WHERE id = 1) + row_number() OVER (ORDER BY u, k) FROM ("
        "SELECT user_id AS u, date AS k FROM days UNION SELECT user_id, date FROM notes "
        "UNION SELECT user_id, date FROM photos UNION SELECT user_id, date FROM drafts "
        "UNION SELECT user_id, date FROM attachments UNION SELECT owner_id, day_date FROM shares) "
        f"WHERE u IN (SELECT id FROM users) {_UPSERT}"
    ),
    "UPDATE app_seq SET seq = max(seq, (SELECT coalesce(max(seq), 0) FROM app_stamps)) WHERE id = 1",
    (
        "INSERT INTO app_stamps (user_id, kind, key, seq) SELECT users.id, kinds.k, '', "  # noqa: S608 - constants
        "(SELECT seq FROM app_seq WHERE id = 1) + row_number() OVER (ORDER BY users.id, kinds.k) FROM users, "
        "(SELECT 'account' AS k UNION ALL SELECT 'values' UNION ALL SELECT 'templates' UNION ALL SELECT 'prompts') "
        f"AS kinds WHERE true {_UPSERT}"
    ),
    "UPDATE app_seq SET seq = max(seq, (SELECT coalesce(max(seq), 0) FROM app_stamps)) WHERE id = 1",
)


def _table_there(connection: Connection, name: str) -> bool:
    found = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?"
    return connection.exec_driver_sql(found, (name,)).first() is not None


def app_sync_missing(connection: Connection) -> bool:
    """The database still lacks the counter, the stamps or one of their triggers (made by 0.15.0 or before)."""
    if not _table_there(connection, "app_seq") or not _table_there(connection, "app_stamps"):
        return True
    if connection.exec_driver_sql("SELECT 1 FROM app_seq WHERE id = 1").first() is None:
        return True
    there = {row[0] for row in connection.exec_driver_sql("SELECT name FROM sqlite_master WHERE type = 'trigger'")}
    return not set(APP_SYNC_TRIGGERS) <= there


def _additions_app_sync(connection: Connection) -> None:
    """The counter and the stamps of the app's ``changes``, their triggers, and the first numbers for everything that
    is there (only when the counter is new: a database made by 0.15.0, a new one, or a restored older backup)."""
    first = not _table_there(connection, "app_stamps") or not _table_there(connection, "app_seq") or (
        connection.exec_driver_sql("SELECT 1 FROM app_seq WHERE id = 1").first() is None)
    for statement in _APP_SYNC_TABLES:
        connection.exec_driver_sql(statement)
    connection.exec_driver_sql("INSERT OR IGNORE INTO app_seq (id, seq, floor) VALUES (1, 0, 0)")
    if first:
        for statement in _APP_SYNC_FILL:
            connection.exec_driver_sql(statement)
    for name, when, body in _APP_SYNC_TRIGGERS:
        event, _, condition = when.partition(" WHEN ")
        condition = f" WHEN {condition}" if condition else ""
        connection.exec_driver_sql(
            f"CREATE TRIGGER IF NOT EXISTS {name} {event} FOR EACH ROW{condition} BEGIN {body} END")


def feelings_missing(connection: Connection) -> bool:
    """The database still lacks the feeling of a note (made by 0.19.0 or before)."""
    return not _has_column(connection, "notes", "feeling_enc")


def _additions_feelings(connection: Connection) -> None:
    """The feeling a person names on a note (issue #9), sealed like its text. Nullable: 0.19.0 writes notes without it,
    and a note it moves keeps a feeling that no longer opens, which counts as none. The feeling of a whole day lives in
    the sealed content of the page and needs no column."""
    if feelings_missing(connection):
        connection.exec_driver_sql("ALTER TABLE notes ADD COLUMN feeling_enc BLOB")


ADDITIONS: list[Callable[[Connection], None]] = [_additions_accounts, _additions_mcp, _additions_geraete,
                                                 _additions_app_sync, _additions_feelings]

#: The schema the additions are made on: the one of 0.12.0. From there on they run before every later step too.
ADDITIONS_ON = 18


MIGRATIONS: dict[int, Callable[[Connection], None]] = {
    2: _v2_diary, 3: _v3_photos_and_drafts, 4: _v4_sharing, 5: _v5_writing_prompts, 6: _v6_immich, 7: _v7_push,
    8: _v8_security, 9: _v9_recovery, 10: _v10_nights_and_locks, 11: _v11_automatic_writing,
    12: _v12_text_photos, 13: _v13_writing_templates, 14: _v14_time_capsules, 15: _v15_family_question,
    16: _v16_capsule_photos, 17: _v17_sign_in_providers, 18: _v18_attachments,
}

# No pool with an upper bound: with the default pool the sixteenth concurrent request would block the event
# loop waiting for a connection. Opening a SQLite connection costs a fraction of a millisecond.
engine = create_engine(
    f"sqlite:///{_settings.database_path}",
    connect_args={"check_same_thread": False, "timeout": BUSY_SECONDS},
    poolclass=NullPool,
    # A failed statement names its values in the exception, and exceptions reach the log: never texts or hashes.
    hide_parameters=True,
)


def _wal(cursor: Any) -> None:
    """WAL mode, tried again while another connection holds the database: SQLite does not always wait by itself for
    a change of the journal mode."""
    deadline = time.monotonic() + BUSY_SECONDS
    while True:
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            return
        except sqlite3.OperationalError as exc:
            if ("locked" not in str(exc) and "busy" not in str(exc)) or time.monotonic() > deadline:
                raise
            time.sleep(0.05)


@event.listens_for(engine, "connect")
def _pragmas(dbapi_connection: Any, _record: Any) -> None:
    cursor = dbapi_connection.cursor()
    # The wait first: switching to WAL needs the database to itself for a moment, and two first starts on an empty
    # folder asked at the same time (one of them broke off with "database is locked").
    cursor.execute(f"PRAGMA busy_timeout={BUSY_SECONDS * 1000}")
    _wal(cursor)
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA synchronous=NORMAL")
    # What is deleted is overwritten, not left in free pages: a deleted data key must be gone from the file, or the
    # diary it sealed could be read again with the master key (``services/vault.py``).
    cursor.execute("PRAGMA secure_delete=ON")
    cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session


class SchemaTooNew(RuntimeError):
    """The database was written by a newer nexdiary; this one does not know its tables."""


def schema_version(connection: Connection) -> int:
    return int(connection.execute(text("PRAGMA user_version")).scalar() or 0)


def _set_version(connection: Connection, version: int) -> None:
    # PRAGMA takes no bound parameters; the value is an int from this module, never from outside.
    connection.execute(text(f"PRAGMA user_version = {int(version)}"))


def _schema_engine() -> Engine:
    """An engine for changing the schema, on the same file. Python's sqlite3 opens no transaction before ``CREATE`` or
    ``ALTER`` and so commits each one at once; here every transaction begins with an explicit ``BEGIN``, so a step that
    breaks off leaves nothing behind (SQLAlchemy's recipe for pysqlite). Only for the schema: the everyday engine
    keeps the driver's way, which holds no read lock while a request only reads."""
    schema = create_engine(engine.url, poolclass=NullPool, connect_args={"timeout": BUSY_SECONDS})

    @event.listens_for(schema, "connect")
    def _no_driver_transactions(dbapi_connection: Any, _record: Any) -> None:
        dbapi_connection.isolation_level = None
        dbapi_connection.execute("PRAGMA foreign_keys=ON")
        dbapi_connection.execute("PRAGMA secure_delete=ON")
        dbapi_connection.execute(f"PRAGMA busy_timeout={BUSY_SECONDS * 1000}")

    @event.listens_for(schema, "begin")
    def _begin(connection: Connection) -> None:
        connection.exec_driver_sql("BEGIN IMMEDIATE")

    return schema


def _has_tables(connection: Connection) -> bool:
    found = connection.execute(text("SELECT count(*) FROM sqlite_master WHERE type = 'table'")).scalar()
    return bool(found)


def init_db() -> None:
    """Makes a new database, or brings an older one up to ``SCHEMA_VERSION``."""
    schema = _schema_engine()
    try:
        _init(schema)
    finally:
        schema.dispose()


def _init(schema: Engine) -> None:
    # Read under the write lock: of two processes starting at once, the second waits here and sees what the first did.
    with schema.begin() as connection:
        fresh = not _has_tables(connection)
        current = schema_version(connection)
        if fresh:
            # One transaction: a start that breaks off in between leaves no tables without a version behind.
            Base.metadata.create_all(connection)
            _set_version(connection, SCHEMA_VERSION)
    if fresh:
        logger.info("Database created schema=%s", SCHEMA_VERSION)
        _run_additions(schema)
        return
    check_version(current)
    with schema.begin() as connection:
        accounts = accounts_missing(connection)
        missing = (accounts or mcp_missing(connection) or geraete_missing(connection)
                   or app_sync_missing(connection) or feelings_missing(connection))
    if missing and current >= SCHEMA_VERSION:
        # The additions change the database of the version before: the backup is the way back, as before a step.
        from .services import backups

        backups.create(kind=backups.UPDATE,
                       note="before the account module" if accounts else "before the shared modules")
    if current < SCHEMA_VERSION:
        # A schema change is the moment a backup is worth most: the way back if the new version goes wrong.
        from .services import backups

        backups.create(kind=backups.UPDATE, note=f"before schema {SCHEMA_VERSION}")
        for target in range(current + 1, SCHEMA_VERSION + 1):
            step = MIGRATIONS.get(target)
            if step is None:
                raise RuntimeError(f"No migration to schema {target}.")
            if target - 1 >= ADDITIONS_ON:
                _run_additions(schema)
            with schema.begin() as connection:
                # Read again under the lock: another process may have taken this step since the first read. A step
                # that is not idempotent (an added column, moved rows) must never run twice.
                if schema_version(connection) >= target:
                    continue
                step(connection)
                _set_version(connection, target)
            logger.info("Database migrated schema=%s", target)
    _run_additions(schema)


def _run_additions(schema: Engine) -> None:
    for addition in ADDITIONS:
        # Under the write lock, like a step; idempotent, so another process that did it first changes nothing here.
        with schema.begin() as connection:
            addition(connection)


def check_version(version: int) -> None:
    """A schema this nexdiary can open: made by nexdiary (at least 1), and not by a newer one. ``SchemaTooNew`` else."""
    if version > SCHEMA_VERSION:
        raise SchemaTooNew(
            f"The database has schema {version}, this nexdiary knows up to {SCHEMA_VERSION}. "
            "Start the newer version again, or restore a backup made with this one."
        )
    if version < 1:
        raise SchemaTooNew("The database has no schema version. It was not made by nexdiary.")
