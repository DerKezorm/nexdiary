"""nexupdates contract tests: nexdiary's adapter (copied once from the module's template, now nexdiary's file).

The contract tests in ``backend/tests/nexupdates/`` run the module inside nexdiary: its configuration
(``services/updates.py``: the switch ``update_check`` in the settings table as before, ``NEXDIARY_UPDATE_URL``), its
routes under ``/api/about`` with nexdiary's sessions and its check of operators, and the setup route with the box
"Nach neuen Versionen sehen". The database is the one of the test session (``tests/conftest.py`` empties it before
every test); accounts are made when a test asks for a client, so the setup route still finds an empty installation.

nexdiary has no bell (U19): nothing looks in the background, and nobody is ever told in a bell (``has_bell = False``,
updates 0.1.2: the contract then holds that the background asks nothing and that an operator's visit of "Über"
asks once). Nor does it pair devices (``has_devices = False``, updates 0.1.3, U24: no module geraete yet).
"""

from __future__ import annotations

from typing import Any

from updates_contract import StandardAdapter

OPERATOR_NAME = "tester"


class Adapter(StandardAdapter):
    package = "app.vendor.nexupdates"
    prefix = "/api/about"
    also: tuple[str, ...] = ()
    has_bell = False
    has_devices = False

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
