"""nexupdates contract tests: nexdiary's adapter (copied once from the module's template, now nexdiary's file).

The contract tests in ``backend/tests/nexupdates/`` run the module inside nexdiary: its configuration
(``services/updates.py``: the switch ``update_check`` in the settings table as before, ``NEXDIARY_UPDATE_URL``), its
routes under ``/api/about`` with nexdiary's sessions and its check of operators, and the setup route with the box
"Nach neuen Versionen sehen". The database is the one of the test session (``tests/conftest.py`` empties it before
every test); accounts are made when a test asks for a client, so the setup route still finds an empty installation.

nexdiary has no bell (U19): nothing looks in the background, and nobody is ever told in a bell. ``bell`` is therefore
always empty, and ``look`` with the switch on first holds that the look asked nothing, then skips the case, which is
about a bell. TODO updates 0.1.1: the module's contract has no form for an app without a bell (question 1 in
``einst-fragen/nexdiary-module.md``).
"""

from __future__ import annotations

from typing import Any

import pytest
from updates_contract import StandardAdapter

OPERATOR_NAME = "tester"


class Adapter(StandardAdapter):
    package = "app.vendor.nexupdates"
    prefix = "/api/about"
    also: tuple[str, ...] = ()

    def start(self) -> None:
        self._clients: list[Any] = []
        self.restart()

    def stop(self) -> None:
        for client in self._clients:
            client.close()

    def restart(self) -> None:
        """nexdiary's configuration of the module, as at its start (``services/updates.configure_updates``)."""
        from app.services import updates

        updates.configure_updates()

    def client(self, role: str) -> Any:
        from app.db import SessionLocal
        from app.models import MEMBER, OPERATOR, Account
        from tests.conftest import make_account, new_client

        if role == "anonymous":
            client = new_client()
        else:
            name = OPERATOR_NAME if role == "operator" else "member"
            with SessionLocal() as db:
                row = db.query(Account).filter_by(name=name).one_or_none()
                if row is not None:
                    db.expunge(row)
            client = new_client(row if row is not None else make_account(name, OPERATOR if role == "operator" else MEMBER))
        self._clients.append(client)
        return client

    def stored_switch(self) -> Any:
        from app.db import SessionLocal
        from app.models import Setting

        with SessionLocal() as db:
            row = db.get(Setting, "update_check")
            return None if row is None else row.value

    def store_legacy_switch(self, on: bool) -> None:
        """As 0.12.0 stored it: a JSON boolean under ``update_check`` (``settings_service.save``)."""
        from app.db import SessionLocal
        from app.services import settings_service

        with SessionLocal() as db:
            settings_service.save(db, {"update_check": on})

    def setup(self, on: bool) -> None:
        from tests.conftest import SETUP_CODE, new_client

        with new_client() as browser:
            answer = browser.post("/api/setup", json={
                "code": SETUP_CODE, "display_name": "Boss", "name": "boss", "email": "boss@example.com",
                "password": "a long enough password", "language": "de", "update_check": on,
            })
        assert answer.status_code == 200, answer.text

    def look(self) -> None:
        from app.vendor.nexupdates import check

        before = check._known
        assert check.look_once() is None
        assert check._known is before, "without a bell the background asks nothing (U19)"
        if check.switch_on():
            pytest.skip("nexdiary has no bell: the background never asks and nobody is told (U19)")

    def bell(self) -> list[str]:
        return []

    def bell_notices(self) -> list[tuple[str, str, str]]:
        return []
