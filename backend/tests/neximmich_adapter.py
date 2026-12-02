"""neximmich contract tests: nexdiary's adapter (copied once from the module's template, now nexdiary's file).

The contract tests in ``backend/tests/neximmich/`` run the module inside nexdiary: its configuration and store
(``services/immich_store.py``: photos only, the original, no people), its routes under ``/api/immich`` (nexdiary has no
app interface under ``/api/app/1`` yet), the right "Immich erlaubt" of konten, the size of an uploaded photo as the
limit, and a day of the role as the place a photo is taken into (B30). The database is the one of the test session
(``tests/conftest.py`` empties it before every test).

A day always belongs to the person who asks: nexdiary has no place of another person to name. The place the contract
needs that "member" may not keep a photo in is a locked day (``target("other")``), locked for every role, as nexdiary
refuses an upload to it.
"""

from __future__ import annotations

import itertools
from typing import Any

from immich_contract import StandardAdapter

ROLES = ("operator", "member", "other")
#: Every changing request of the page names its tab.
WEB = {"X-Nexdiary-Client": "tab-immich00"}
#: The day a photo is taken for, and the day that stands locked.
DAY = "2026-11-21"
LOCKED = "2026-11-14"
_names = itertools.count()


class Adapter(StandardAdapter):
    package = "app.vendor.neximmich"
    prefix = "/api/immich"
    app_prefix: str | None = None
    hello: str | None = None

    def start(self) -> None:
        from app.db import SessionLocal
        from app.models import MEMBER, OPERATOR, Account, Day, utcnow
        from app.security import hash_password
        from app.services import immich_store, pictures, quota

        immich_store.configure()
        self.limit = pictures.MAX_BYTES
        self.ids: dict[str, int] = {}
        self.clients: list[Any] = []
        run = next(_names)
        with SessionLocal() as db:
            for role in ROLES:
                row = Account(name=f"immich{run}-{role}", role=OPERATOR if role == "operator" else MEMBER,
                              password_hash=hash_password("correct horse battery"),
                              storage_limit=quota.default_limit(db))
                db.add(row)
                db.commit()
                self.ids[role] = row.id
                db.add(Day(user_id=row.id, date=LOCKED, content_enc=b"-", locked_at=utcnow()))
                db.commit()

    def stop(self) -> None:
        from app.services import pictures

        pictures.MAX_BYTES = self.limit
        for found in self.clients:
            found.close()

    def client(self, role: str) -> Any:
        from fastapi.testclient import TestClient

        from app.db import SessionLocal
        from app.main import app
        from app.models import Account
        from app.security import SESSION_COOKIE, start_session

        made = TestClient(app, base_url="http://testserver", headers=WEB)
        if role in self.ids:
            with SessionLocal() as db:
                row = db.get(Account, self.ids[role])
                assert row is not None
                made.cookies.set(SESSION_COOKIE, start_session(db, row, "127.0.0.1", "contract"))
        self.clients.append(made)
        return made

    def device(self, role: str) -> Any:
        raise NotImplementedError("nexdiary has no app interface under /api/app/1 yet")

    def set_right(self, role: str, allowed: bool) -> None:
        from app.db import SessionLocal
        from app.services.konten_store import KontenStore
        from app.vendor import nexkonten

        with SessionLocal() as db:
            nexkonten.manage.set_right(KontenStore(db), self.ids[role], "immich", allowed,
                                       actor_id=self.ids["operator"])
            db.commit()

    def set_limit_mb(self, megabytes: int) -> None:
        # nexdiary's limit is the size of an uploaded photo, no setting of the operator (``pictures.MAX_BYTES``); the
        # test moves it for its run, ``stop`` puts it back.
        from app.services import pictures

        pictures.MAX_BYTES = megabytes * 1024 * 1024

    def target(self, role: str) -> dict[str, Any]:
        return {"date": LOCKED if role == "other" else DAY, "note": False, "text": False}

    def holds(self, role: str, target: dict[str, Any], answer: dict[str, Any]) -> bool:
        # The photo as an upload of the person's own: on the day, read back through ``/api/photos/{id}``.
        browser = self.client(role)
        listed = browser.get("/api/photos", params={"date": target["date"]})
        found = browser.get(f"/api/photos/{answer.get('id')}")
        return (answer.get("source") == "immich" and answer.get("date") == target["date"]
                and listed.status_code == 200 and any(photo["id"] == answer["id"] for photo in listed.json())
                and found.status_code == 200 and len(found.content) > 0)

    def kept_name(self, role: str, target: dict[str, Any], answer: dict[str, Any]) -> str | None:
        # A photo of nexdiary has no name: it is drawn anew and kept under an id of its own, as an upload.
        return None

    def stored_link(self, role: str) -> str:
        from app.db import SessionLocal
        from app.models import ImmichLink

        with SessionLocal() as db:
            row = db.get(ImmichLink, self.ids[role])
            return row.content_enc.hex() if row is not None else ""
