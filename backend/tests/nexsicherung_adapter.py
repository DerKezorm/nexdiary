"""nexsicherung contract tests: nexdiary's adapter (copied once from the module's template, now nexdiary's file).

The contract tests in ``backend/tests/nexsicherung/`` run the module against nexdiary's real hooks
(``app/services/backup_hooks.py``), its routes (``/api/server/storage`` and the old ``/api/backups``) and its data. The
database and data folder are the ones of the test session (``tests/conftest.py`` empties the database, the media folder
and the backups before every test).
"""

from __future__ import annotations

import json
import os
import secrets
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sicherung_contract import StandardAdapter


class Adapter(StandardAdapter):
    package = "app.vendor.nexsicherung"
    prefix = "/api/server/storage"
    legacy_prefix = "/api/backups"
    legacy_header = "x-nexdiary-password"
    # E53: the names given to the routers (``routers/backups.py``), exactly as given: those of 0.12.0's own routes.
    openapi_path = "/api/openapi.json"

    def __init__(self) -> None:
        from app.vendor.nexsicherung import routes

        names = routes.former_names(self.legacy_prefix)
        self.operation_ids = names["operation_ids"]
        self.summaries = names["summaries"]
        self.schema_names = names["schema_names"]
        # The old routes check {name} with the pattern and length of 0.12.0 again (part of former_names).
        self.name_pattern = bool(names.get("name_pattern", False))

    def description(self) -> dict[str, Any]:
        """nexdiary publishes its description only with NEXDIARY_API_DOCS: the contract reads its own."""
        from app.main import app

        return app.openapi()

    def start(self) -> None:
        from fastapi.testclient import TestClient

        from app.main import app
        from app.models import MEMBER, OPERATOR
        from tests.conftest import TAB, make_account

        self._password = secrets.token_urlsafe(12)
        self._operator = make_account("olli", OPERATOR, password=self._password)
        self._member = make_account("mika", MEMBER, password=secrets.token_urlsafe(12))
        self._clients: list[Any] = []
        self._main = TestClient(app, base_url="http://testserver", headers=TAB)
        self._main.__enter__()

    def stop(self) -> None:
        for client in self._clients:
            client.close()
        self._main.__exit__(None, None, None)

    @property
    def password(self) -> str:
        return self._password

    def _client(self, account: Any) -> Any:
        from tests.conftest import new_client

        client = new_client(account)
        self._clients.append(client)
        return client

    def operator(self) -> Any:
        return self._client(self._operator)

    def member(self) -> Any:
        return self._client(self._member)

    def restart(self) -> None:
        """The next start: the database closed, the staged restore swapped in, the database opened and checked."""
        from app.db import engine, init_db
        from app.services import backups, vault

        engine.dispose()
        backups.configure()
        backups.tidy_at_start()
        backups.apply_pending()
        init_db()
        vault.startup()

    def add_content(self, label: str) -> None:
        """Something nexdiary keeps: an account (its row in the database) and a file in the media folder."""
        from app.services import backups
        from tests.conftest import make_account

        root = backups.media_root()
        root.mkdir(parents=True, exist_ok=True)
        (root / secrets.token_hex(8)).write_bytes(label.encode() * 50)
        make_account("c" + secrets.token_hex(5))

    def content(self) -> Any:
        from app.db import SessionLocal
        from app.models import Account
        from app.services import backup_hooks, backups
        from app.vendor.nexsicherung import tools

        with SessionLocal() as db:
            names = sorted(row.name for row in db.query(Account))
        files = sorted((rel, tools.sha256_file(full)) for rel, full in backup_hooks.media_files(backups.media_root()))
        return {"accounts": names, "files": files}

    def legacy_archive(self) -> tuple[Path, Any]:
        """A backup as nexdiary 0.12.0 made it (``services/backups.create`` before the module): the same members and
        manifest, version 0.12.0, the old name."""
        self.add_content("from the old version")
        held = self.content()
        from app.services import backup_hooks, backups

        folder = backups.folder()
        folder.mkdir(parents=True, exist_ok=True)
        moment = datetime(2026, 10, 1, 3, 0, 0, tzinfo=UTC)
        target = folder / f"nexdiary-{moment.strftime('%Y-%m-%d-%H%M%S')}.zip"
        backup_hooks.write_archive(target, {"version": "0.12.0", "created": moment.isoformat(timespec="seconds"),
                                            "kind": "scheduled", "note": ""})
        # 0.12.0 wrote the manifest as its dataclass: every field, in this order.
        with zipfile.ZipFile(target) as archive:
            manifest = json.loads(archive.read(backup_hooks.MANIFEST))
            members = [(info, archive.read(info)) for info in archive.infolist() if info.filename != backup_hooks.MANIFEST]
        old = {key: manifest[key] for key in ("version", "created", "kind", "note", "accounts", "files", "bytes", "media")}
        os.remove(target)
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            for info, data in members:
                archive.writestr(info, data)
            archive.writestr(backup_hooks.MANIFEST, json.dumps(old, ensure_ascii=False))
        return target, held

    def settings_schedule(self) -> tuple[str, int]:
        found = self.operator().get("/api/settings").json()
        return found["backup_schedule"], found["backup_keep"]
