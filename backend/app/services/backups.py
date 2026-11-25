"""Backups of the whole of nexdiary, from the shared module ``sicherung`` (``app/vendor/nexsicherung``,
bauplaene/sicherung 1.0.1). What goes into an archive and how it comes back is nexdiary's own
(``services/backup_hooks.py``: the database, the key of the server and the media folder, never the master key); the
module runs the rest: names, list, schedule (off, every night, every week, every month at a time of day), keeping the
newest automatic copies, upload, download, the check before a restore, the copy of the current state before it,
staging and the swap at the next start.

This file keeps the names the rest of nexdiary calls (``from app.services import backups``).
"""

from __future__ import annotations

import re

from ..vendor.nexsicherung import AUTOMATIC_KINDS, MANUAL, SCHEDULED, UPDATE, archives, plan, restore, space
from ..vendor.nexsicherung.errors import BackupError
from . import backup_hooks
from .backup_hooks import (
    DATABASE_ENTRY,
    DATABASE_MAX,
    MANIFEST,
    MEDIA_ENTRY_MAX,
    MEDIA_NAME,
    MEDIA_PREFIX,
    RESTORE_MAX,
    SECRET_ENTRY,
    SECRET_MAX,
    media_root,
)

__all__ = [
    "AUTOMATIC_KINDS",
    "DATABASE_ENTRY",
    "DATABASE_MAX",
    "MANIFEST",
    "MANUAL",
    "MEDIA_ENTRY_MAX",
    "MEDIA_NAME",
    "MEDIA_PREFIX",
    "NAME",
    "RESTORE_MAX",
    "SCHEDULED",
    "SECRET_ENTRY",
    "SECRET_MAX",
    "UPDATE",
    "BackupError",
    "apply_pending",
    "check",
    "configure",
    "create",
    "entries",
    "folder",
    "load_schedule",
    "media_root",
    "path_of",
    "pending_folder",
    "prune",
    "receive",
    "remove",
    "report_failed_restore",
    "restart_soon",
    "run_forever",
    "stage_restore",
    "temporary_upload",
    "tidy_at_start",
    "warn_at_start",
]

#: The names of nexdiary's archives, as before the module (the module knows them by ``archives.known_name``).
NAME = re.compile(r"^nexdiary-\d{4}-\d{2}-\d{2}-\d{6}(-\d+)?(-upload)?\.zip$")

configure = backup_hooks.configure
create = archives.create
entries = archives.entries
folder = archives.folder
path_of = archives.path_of
prune = archives.prune
receive = archives.receive
remove = archives.remove
temporary_upload = archives.temporary_upload
tidy_at_start = archives.tidy_at_start
check = restore.check
stage_restore = restore.stage_restore
apply_pending = restore.apply_pending
pending_folder = restore.pending_folder
report_failed_restore = restore.report_failed_restore
restart_soon = restore.restart_soon
run_forever = plan.run_forever
load_schedule = plan.load
warn_at_start = space.warn_at_start

configure()
