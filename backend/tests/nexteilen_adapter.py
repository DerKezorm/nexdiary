"""nexteilen contract tests: nexdiary's adapter (copied once from the module's template, now nexdiary's file).

The contract tests in ``backend/tests/nexteilen/`` run the module inside nexdiary: its configuration
(``services/teilen_store.py``), its routes under ``/api/sharing`` (nexdiary has no app interface under ``/api/app/1``
yet), one day of the owner as the thing (one level, ``read``, and the switches ``with_values`` and ``with_notes``),
``GET /api/shared`` as what a person a day is shared with sees, the shared day itself as what a switch lets through. No
guest links (decision 7: never for a diary). The database is the one of the test session (``tests/conftest.py`` empties
it before every test).
"""

from __future__ import annotations

import itertools
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta
from typing import Any

from teilen_contract import StandardAdapter

ROLES = ("owner", "friend", "other")
_runs = itertools.count()
_days = itertools.count()
#: Days of the owner lie in the past, one after another: nothing here depends on today.
FIRST_DAY = date(2026, 1, 1)


class Adapter(StandardAdapter):
    package = "app.vendor.nexteilen"
    post_package = "app.vendor.nexpost"
    prefix = "/api/sharing"
    app_prefix: str | None = None
    hello: str | None = None
    has_owner = True

    def start(self) -> None:
        from app.db import SessionLocal
        from app.models import MEMBER, OPERATOR, Account
        from app.services import teilen_store
        from tests.conftest import make_account

        teilen_store.configure()
        self.ids: dict[str, int] = {}
        self.clients: list[Any] = []
        run = next(_runs)
        for role in ROLES:
            made = make_account(f"teilen{run}-{role}", OPERATOR if role == "owner" else MEMBER)
            with SessionLocal() as db:
                row = db.get(Account, made.id)
                assert row is not None
                row.display_name = f"{role.capitalize()} {run}"
                row.email = f"{role}{run}@example.com"
                row.email_confirmed = True
                db.commit()
            self.ids[role] = made.id

    def stop(self) -> None:
        for found in self.clients:
            found.close()

    def client(self, role: str) -> Any:
        from app.db import SessionLocal
        from app.models import Account
        from tests.conftest import new_client

        if role not in self.ids:
            made = new_client()
        else:
            with SessionLocal() as db:
                row = db.get(Account, self.ids[role])
                assert row is not None
                db.expunge(row)
            made = new_client(row)
        self.clients.append(made)
        return made

    def device(self, role: str) -> Any:
        raise NotImplementedError("nexdiary has no app interface under /api/app/1")

    def account_id(self, role: str) -> Any:
        return self.ids[role]

    def address(self, role: str) -> str:
        from app.db import SessionLocal
        from app.models import Account

        with SessionLocal() as db:
            row = db.get(Account, self.ids[role])
            assert row is not None
            return row.email

    def thing(self) -> tuple[str, Any]:
        day = (FIRST_DAY + timedelta(days=next(_days) % 300)).isoformat()
        owner = self.client("owner")
        made = owner.put(f"/api/days/{day}", json={"title": "Am See", "text": "Ein langer Tag."})
        assert made.status_code == 200, made.text
        return "day", f"{self.ids['owner']}-{day}"

    def sees(self, role: str, kind: str, thing_id: Any) -> bool:
        owner, _, day = str(thing_id).partition("-")
        found = self.client(role)
        if str(self.ids[role]) == owner:
            return bool(found.get(f"/api/days/{day}").status_code == 200)
        listed = found.get("/api/shared")
        assert listed.status_code == 200, listed.text
        return any(str(item["from"]["id"]) == owner and item["date"] == day for item in listed.json())

    def option_shows(self, role: str, kind: str, thing_id: Any, key: str) -> bool:
        owner, _, day = str(thing_id).partition("-")
        answer = self.client(role).get(f"/api/shared/{owner}/{day}")
        assert answer.status_code == 200, answer.text
        # What the switch lets through is in the answer or not at all: the ratings, the raw notes.
        return {"with_values": "values", "with_notes": "notes"}[key] in answer.json()

    def guest_opens(self, url: str) -> bool:
        return False

    def allow_guest_links(self, allowed: bool) -> None:
        return None

    def switch_share_mail(self, role: str, on: bool) -> None:
        # The person's own switch on My account › Notifications, through nexdiary's route of the profile choices.
        answer = self.client(role).put("/api/me/preferences", json={"share_mail": on})
        assert answer.status_code == 200, answer.text
        assert answer.json()["share_mail"] is on

    def block(self, role: str) -> None:
        from app.db import SessionLocal
        from app.models import Account, utcnow

        with SessionLocal() as db:
            row = db.get(Account, self.ids[role])
            assert row is not None
            row.blocked_at = utcnow()
            db.commit()

    @contextmanager
    def store(self) -> Iterator[Any]:
        from app.db import SessionLocal
        from app.services.teilen_store import TeilenStore

        with SessionLocal() as db:
            yield TeilenStore(db, base="https://diary.example.com", language="de")
