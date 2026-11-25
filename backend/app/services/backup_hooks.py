"""What goes into a backup of nexdiary and how it comes back: the hooks of the shared module ``sicherung``
(``app/vendor/nexsicherung``, bauplaene/sicherung 1.0.1). The module runs everything around them (names, list,
schedule, keeping, upload, download, the copy before a restore, staging and the start).

The archive keeps nexdiary's format, so every backup made before the module stays readable and restorable:

* ``nexdiary-backup.json`` (the manifest, written last), ``database/nexdiary.db`` (through SQLite's backup API, never
  as a file: it runs in WAL mode), ``secret.key``, and every file of the media folder under ``media/``;
* the manifest lists every media file with its size and sha256, so the check before a restore tells a damaged archive
  from a good one and says what a restore would change;
* a restore swaps the media folder as a whole, then the database and the key, and ends every session.

What people write is sealed in the database already (``services/vault.py``), so the archive holds it only as
ciphertext. The master key that opens it is **never** part of a backup: it lies in ``keys/`` (or wherever
``NEXDIARY_MASTER_KEY_FILE`` points), outside the database and the media folder, and nothing here reads it. A backup
whose diaries were sealed under another master key is refused before a restore (``backup_other_master_key``): restored
here, nexdiary would not start.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sqlite3
import time
import zipfile
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, ValidationError, field_validator

from .. import private
from ..config import get_settings
from ..vendor import nexsicherung
from ..vendor.nexsicherung import Checked, Described, Schedule, tools
from ..vendor.nexsicherung.errors import BackupError
from . import settings_service

logger = logging.getLogger("nexdiary.backups")

MANIFEST = "nexdiary-backup.json"
DATABASE_ENTRY = "database/nexdiary.db"
MEDIA_PREFIX = "media/"
#: The key the server encrypts its own secrets with (OIDC client secret, mail password): without it a restore on
#: another machine would bring those back unreadable. Whoever holds a backup holds the database anyway.
SECRET_ENTRY = "secret.key"
#: Files in the media folder are named by their id, a smaller copy of a photo (or the still of a video) by its id and
#: ``.p``. The work folders of uploads (``.work-…``) and temporary files never match.
MEDIA_NAME = re.compile(r"^[A-Za-z0-9_-]{8,40}(\.p)?$")
#: What an archive may unpack to, counted while it is read, never taken from what the archive says about itself: a
#: small ZIP can claim little and inflate to a full disk. The key is a line of text; one file of the media folder is a
#: photo or a video attached to a day (the largest the operator may allow, sealed).
SECRET_MAX = 4096
MEDIA_ENTRY_MAX = 5 * 1024**3
DATABASE_MAX = 16 * 1024**3
#: What one check or one restore may read or write of an archive as a whole: the videos of a family add up. The same
#: as an upload may carry (``middleware.LARGE_BODIES``).
RESTORE_MAX = 1024**4

#: The schedule as nexdiary kept it before the module (``backup_schedule``, ``backup_keep``; their defaults in
#: ``settings_service.DEFAULTS``), with the time of day the module adds (``backup_time``): the night's hours nexdiary
#: used before (3 to 6) begin at 03:00.
DEFAULT_EVERY = "daily"
DEFAULT_TIME = "03:00"
DEFAULT_KEEP = 7

_Text = Annotated[StrictStr, Field(max_length=500)]
_Count = Annotated[StrictInt, Field(ge=0, le=2**62)]


class ManifestFile(BaseModel):
    """What the manifest says about its own shape, strictly: no value is taken for another type. A manifest of the
    wrong shape makes the archive unreadable (listed, never trusted, never a cause of a server error)."""

    model_config = ConfigDict(strict=True, extra="forbid")

    version: Annotated[StrictStr, Field(max_length=64)]
    created: Annotated[StrictStr, Field(max_length=64)]
    kind: Annotated[StrictStr, Field(max_length=32)]
    note: _Text = ""
    accounts: _Count = 0
    files: _Count = 0
    bytes: _Count = 0
    #: name in the media folder -> [size, sha256]
    media: dict[StrictStr, list[Any]] = Field(default_factory=dict)

    @field_validator("media")
    @classmethod
    def _files(cls, media: dict[str, list[Any]]) -> dict[str, list[Any]]:
        for name, entry in media.items():
            if not MEDIA_NAME.match(name):
                raise ValueError("not a media file name")
            if len(entry) != 2:
                raise ValueError("a file is [size, sha256]")
            size, digest = entry
            if type(size) is not int or not 0 <= size <= 2**62:
                raise ValueError("a size is a whole number of bytes")
            if type(digest) is not str or not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError("a checksum is 64 hexadecimal digits")
        return media


def media_root() -> Path:
    path = get_settings().media_dir
    assert path is not None
    return path


def _master_key_file() -> Path | None:
    from . import vault

    try:
        return vault.master_key_path().resolve()
    except OSError:
        return None


def media_files(root: Path) -> list[tuple[str, Path]]:
    """Every media file, by name; nothing else that may lie there (temporary files of an upload, links), and never
    the master key, wherever it was put."""
    if not root.is_dir():
        return []
    master = _master_key_file()
    return sorted(
        (entry.name, entry) for entry in root.iterdir()
        if MEDIA_NAME.match(entry.name) and entry.is_file() and not entry.is_symlink() and entry.resolve() != master
    )


def read_manifest(archive: zipfile.ZipFile) -> ManifestFile:
    """The manifest of an archive; ``backup_invalid`` when there is none, it is no JSON or it has the wrong shape."""
    try:
        raw = json.loads(tools.read_small(archive, MANIFEST, limit=64 * 1024 * 1024).decode("utf-8"))
    except (KeyError, ValueError, TypeError, *tools.DAMAGE) as exc:
        raise BackupError("backup_invalid", "the archive has no readable manifest") from exc
    try:
        return ManifestFile.model_validate(raw)
    except ValidationError as exc:
        raise BackupError("backup_invalid", "the manifest of the archive is not a manifest") from exc


def fits_master_key(connection: sqlite3.Connection) -> bool:
    """Whether the data keys in a database open with this server's master key. A database without any fits."""
    from . import vault

    try:
        row = connection.execute("SELECT user_id, wrapped_dek FROM user_keys LIMIT 1").fetchone()
    except sqlite3.DatabaseError:
        return True
    if row is None:
        return True
    try:
        vault._unwrap(vault.master(), int(row[0]), bytes(row[1]))
    except (vault.SealError, TypeError, ValueError):
        return False
    return True


def write_archive(target: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    """The archive as nexdiary made it before the module and as ``pack`` makes it now: the database through the backup
    API, the key, every media file with its size and hash, the manifest last (an archive without it is recognisably
    incomplete). Returns the manifest written."""
    from . import photos

    settings = get_settings()
    database = target.with_name(target.name + ".db")
    # From before the copy of the database to the last media file: no file a row of that copy names is deleted
    # meanwhile, so the archive never holds a photo or an attachment without its file.
    with photos.files_kept():
        try:
            private.new_file(database)
            tools.copy_database(settings.database_path, database)
            connection = sqlite3.connect(database)
            try:
                accounts = int(connection.execute("SELECT count(*) FROM users").fetchone()[0])
            except sqlite3.DatabaseError:
                accounts = 0
            finally:
                connection.close()
            manifest = {**manifest, "accounts": accounts, "files": 0, "bytes": 0, "media": {}}
            with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
                archive.write(database, DATABASE_ENTRY)
                key = settings.data_dir / "secret.key"
                if key.is_file():
                    archive.write(key, SECRET_ENTRY)
                for rel, full in media_files(media_root()):
                    try:
                        size = full.stat().st_size
                        # Photos are packed already; deflating them again only costs time.
                        archive.write(full, MEDIA_PREFIX + rel, compress_type=zipfile.ZIP_STORED)
                        manifest["media"][rel] = [size, tools.sha256_file(full)]
                    except OSError as exc:
                        logger.warning("A file could not be backed up and was left out: %s", exc.strerror)
                        continue
                    manifest["files"] += 1
                    manifest["bytes"] += size
                archive.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False))
        finally:
            database.unlink(missing_ok=True)
    logger.info("Backup made kind=%s accounts=%s files=%s bytes=%s", manifest.get("kind"), manifest["accounts"],
                manifest["files"], manifest["bytes"])
    return manifest


#: What the check says of a backup sealed under another master key, in the language of the operator who asks (the
#: module's page shows an app's own refusal as it is given). TODO sicherung 1.0.1: the module has no words of an app's
#: own for a refusal; until it has, nexdiary hands its sentence in the asker's language (``routers/backups._viewer``).
OTHER_MASTER_KEY = {
    "de": ("Diese Sicherung stammt von einem anderen Server. Ihre Tagebücher sind mit dessen Hauptschlüssel "
           "verschlüsselt, und der fehlt hier. Lege zuerst die Datei keys/master.key des alten Servers (oder die unter "
           "„Hauptschlüssel sichern“ gespeicherte, umbenannt in master.key) in den Datenordner und starte "
           "nexdiary neu, dann geht es."),
    "en": ("This backup comes from another server. Its diaries are sealed with that server's master key, which is "
           "missing here. Put the old server's keys/master.key (or the file saved with “Save master key”, renamed to "
           "master.key) into the data folder and restart nexdiary first, then it works."),
}


class _Budget:
    """Bytes one check or one restore may still read, shared by every member of one archive; each member gets the
    smaller of its own limit and what is left, and what it took is counted off."""

    def __init__(self) -> None:
        self.left = RESTORE_MAX

    def limit(self, own: int) -> int:
        if self.left <= 0:
            raise BackupError("backup_too_large", "the archive unpacks to more than a backup may hold")
        return min(own, self.left)

    def took(self, size: int) -> None:
        self.left -= size


def _end_restored_sessions(database: Path) -> None:
    """Sign-ins stored in the backup would come back to life, even ones ended since: everybody signs in anew."""
    connection = sqlite3.connect(database)
    try:
        if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='auth_sessions'").fetchone():
            connection.execute("DELETE FROM auth_sessions")
            connection.commit()
    finally:
        connection.close()


class NexdiaryHooks(nexsicherung.AppHooks):
    # --- What goes in

    def pack(self, target: Path, *, kind: str, note: str, created: str) -> None:
        from .. import __version__

        write_archive(target, {"version": __version__, "created": created, "kind": kind, "note": note})

    def describe(self, path: Path) -> Described:
        try:
            with zipfile.ZipFile(path) as archive:
                manifest = read_manifest(archive)
                if DATABASE_ENTRY not in archive.namelist():
                    raise BackupError("backup_invalid", "the archive holds no database")
        except zipfile.BadZipFile as exc:
            raise BackupError("backup_invalid", "not a ZIP archive") from exc
        return Described(
            created=manifest.created or None, kind=manifest.kind or "manual", note=manifest.note,
            version=manifest.version, facts={"accounts": manifest.accounts, "files": manifest.files},
        )

    def check(self, path: Path, *, viewer: Any = None, archive_password: str | None = None) -> Checked:
        """The trial run: is the archive whole, does it fit this server's master key, and what would a restore change
        in the media folder? The findings of before stay under their names (``schema``, ``would_add``,
        ``other_master_key`` …)."""
        from .. import db

        scratch = nexsicherung.archives.scratch("check")
        budget = _Budget()
        schema = 0
        fits = True
        database_ok = False
        try:
            with zipfile.ZipFile(path) as archive:
                manifest = read_manifest(archive)
                media = manifest.media
                members = {info.filename: info for info in archive.infolist()}
                whole = DATABASE_ENTRY in members and tools.read_database(
                    archive, DATABASE_ENTRY, scratch, limit=budget.limit(DATABASE_MAX))
                if whole:
                    budget.took(scratch.stat().st_size)
                    connection = sqlite3.connect(f"file:{scratch.as_posix()}?mode=ro", uri=True)
                    try:
                        schema = int(connection.execute("PRAGMA user_version").fetchone()[0])
                        fits = fits_master_key(connection)
                    except sqlite3.DatabaseError:
                        whole = False
                    finally:
                        connection.close()
                # A database this nexdiary cannot open would stop every start after the restore: one from a newer
                # version, or one without a version. An older one is fine; the start brings it up.
                database_ok = bool(whole) and 1 <= schema <= db.SCHEMA_VERSION
                damaged: list[str] = []
                for rel, (size, digest) in media.items():
                    member = members.get(MEDIA_PREFIX + rel)
                    if member is None or tools.safe_member(member.filename, MEDIA_PREFIX, MEDIA_NAME) != rel \
                            or member.file_size != size:
                        damaged.append(rel)
                        continue
                    try:
                        found = tools.sha256_member(archive, member, limit=budget.limit(MEDIA_ENTRY_MAX))
                    except BackupError as exc:
                        # Larger than any file may be: refused outright, as before the module.
                        if exc.code == "backup_too_large":
                            raise
                        damaged.append(rel)
                        continue
                    except tools.DAMAGE:
                        damaged.append(rel)
                        continue
                    budget.took(found[0])
                    if found != (size, digest):
                        damaged.append(rel)
                damaged += [name for name, info in members.items() if not info.is_dir()
                            and name not in (MANIFEST, DATABASE_ENTRY, SECRET_ENTRY)
                            and tools.safe_member(name, MEDIA_PREFIX, MEDIA_NAME) not in media]
        except zipfile.BadZipFile as exc:
            raise BackupError("backup_invalid", "not a ZIP archive") from exc
        finally:
            try:
                scratch.unlink(missing_ok=True)
            except OSError:
                # Still held for a moment: a hidden name the module tidies away later.
                pass
        current = dict(media_files(media_root()))
        details = {
            "schema": schema,
            "other_master_key": not fits,
            "would_add": sum(1 for rel in media if rel not in current),
            "would_remove": sum(1 for rel in current if rel not in media),
            "would_change": sum(1 for rel, full in current.items() if rel in media
                                and (full.stat().st_size != media[rel][0]
                                     or tools.sha256_file(full) != media[rel][1])),
        }
        blocked = blocked_text = ""
        if schema > db.SCHEMA_VERSION:
            # The module's page says this one in every language by its code.
            blocked = "backup_too_new"
        elif not fits:
            blocked = "backup_other_master_key"
            blocked_text = OTHER_MASTER_KEY.get(str(viewer), OTHER_MASTER_KEY["en"])
        return Checked(database_ok=database_ok, files_ok=not damaged, damaged=sorted(damaged), blocked=blocked,
                       blocked_text=blocked_text, details=details)

    # --- How it comes back, at the next start

    def unpack(self, path: Path, pending: Path, *, archive_password: str | None = None) -> None:
        budget = _Budget()
        with zipfile.ZipFile(path) as archive:
            manifest = read_manifest(archive)
            budget.took(tools.extract(archive, DATABASE_ENTRY, pending / "nexdiary.db",
                                      limit=budget.limit(DATABASE_MAX)))
            if SECRET_ENTRY in archive.namelist():
                budget.took(tools.extract(archive, SECRET_ENTRY, pending / "secret.key",
                                          limit=budget.limit(SECRET_MAX)))
            (pending / "media").mkdir()
            for rel in manifest.media:
                # Checked again, not only by ``check``: a name is a plain file name or nothing is unpacked.
                if not MEDIA_NAME.fullmatch(rel):
                    raise BackupError("backup_damaged", "the archive names a file outside the media folder")
                budget.took(tools.extract(archive, MEDIA_PREFIX + rel, pending / "media" / rel,
                                          limit=budget.limit(MEDIA_ENTRY_MAX)))

    def tidy(self) -> None:
        """At every start: what an earlier restore set aside."""
        root = media_root()
        if not root.parent.is_dir():
            return
        for leftover in root.parent.glob(f"{root.name}.replaced-*"):
            if leftover.is_dir() and not leftover.is_symlink() and not tools.remove_tree(leftover):
                logger.warning("A folder set aside by a restore could not be removed yet: %s", leftover.name)

    def apply(self, pending: Path) -> None:
        """The media folder belongs to nexdiary alone: it is swapped as a whole, the old one set aside until the end;
        then the database (its WAL left behind would be read into the restored one) and the key. All or nothing: on a
        failure the media files, the database and the key from before are put back, and nexdiary starts with them."""
        settings = get_settings()
        root = media_root()
        target = settings.database_path
        key = settings.data_dir / "secret.key"
        stamp = time.time_ns()
        aside = root.with_name(f"{root.name}.replaced-{stamp}")
        database_aside = target.with_name(f"{target.name}.replaced-{stamp}")
        key_aside = key.with_name(f"{key.name}.replaced-{stamp}")
        moved = database_moved = key_moved = False
        try:
            if root.exists():
                os.rename(root, aside)
                moved = True
            incoming = pending / "media"
            if incoming.is_dir():
                shutil.move(str(incoming), str(root))
            else:
                root.mkdir(parents=True)
            for suffix in ("-wal", "-shm", "-journal"):
                target.with_name(target.name + suffix).unlink(missing_ok=True)
            if target.exists():
                os.replace(target, database_aside)
                database_moved = True
            shutil.copyfile(pending / "nexdiary.db", target)
            _end_restored_sessions(target)
            if (pending / "secret.key").is_file():
                if key.exists():
                    os.replace(key, key_aside)
                    key_moved = True
                shutil.copyfile(pending / "secret.key", key)
                private.tighten(key)
        except Exception:
            logger.exception("Restoring the backup failed, the previous state is put back")
            if moved:
                if root.exists():
                    tools.remove_tree(root)
                os.rename(aside, root)
            if database_moved:
                os.replace(database_aside, target)
            if key_moved:
                os.replace(key_aside, key)
            raise
        if database_moved:
            database_aside.unlink(missing_ok=True)
        if key_moved:
            key_aside.unlink(missing_ok=True)
        if moved:
            tools.remove_tree(aside)
        logger.info("Backup restored")

    # --- The card "Speicher": the media folder is its own place for the warning about network shares (it may lie
    # elsewhere, ``NEXDIARY_MEDIA_DIR``); its size counts as a part when it lies in the data folder (the default).

    def places(self) -> dict[str, Path]:
        return {"media": media_root()}

    # --- The schedule, under nexdiary's own keys

    def load_schedule(self) -> Schedule:
        from ..db import SessionLocal

        with SessionLocal() as db:
            every = settings_service.get(db, "backup_schedule")
            at = settings_service.get(db, "backup_time")
            keep = settings_service.get(db, "backup_keep")
        return Schedule(
            every=every if every in nexsicherung.EVERY else DEFAULT_EVERY,
            time=at if isinstance(at, str) and nexsicherung.model.TIME.match(at) else DEFAULT_TIME,
            keep=keep if isinstance(keep, int) and nexsicherung.model.KEEP_MIN <= keep <= nexsicherung.model.KEEP_MAX
            else DEFAULT_KEEP,
        )

    def save_schedule(self, schedule: Schedule) -> None:
        from ..db import SessionLocal

        with SessionLocal() as db:
            settings_service.save(db, {"backup_schedule": schedule.every, "backup_time": schedule.time,
                                       "backup_keep": schedule.keep})


def configure() -> NexdiaryHooks:
    """The module set up for nexdiary: its folders, version and hooks. At the start, before ``apply_pending``; done on
    import too, so the tests find it configured."""
    from .. import __version__

    settings = get_settings()
    hooks = NexdiaryHooks()
    nexsicherung.configure(nexsicherung.AppConfig(
        app_name="nexdiary", data_dir=settings.data_dir, version=__version__, hooks=hooks,
        database_path=settings.database_path,
        parts={"media": ("media",)},
        # What an upload may carry, as before the module (``middleware.LARGE_BODIES``).
        upload_max=RESTORE_MAX,
    ))
    return hooks
