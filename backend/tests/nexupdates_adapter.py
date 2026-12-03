"""nexupdates contract tests: nexdiary's adapter (copied once from the module's template, now nexdiary's file).

The contract tests in ``backend/tests/nexupdates/`` run the module inside nexdiary: its configuration
(``services/updates.py``: the switch ``update_check`` in the settings table as before, ``NEXDIARY_UPDATE_URL``), its
routes under ``/api/about`` with nexdiary's sessions and its check of operators, and the setup route with the box
"Nach neuen Versionen sehen". The database is the one of the test session (``tests/conftest.py`` empties it before
every test); accounts are made when a test asks for a client, so the setup route still finds an empty installation.

nexdiary has no bell (U19): nothing looks in the background, and nobody is ever told in a bell (``has_bell = False``,
updates 0.1.2: the contract then holds that the background asks nothing and that an operator's visit of "Über"
asks once). Since the module geraete it pairs devices: an operator's device that wants "Neue Version" makes the
background look at most once a day and hear each version once (``has_devices``, updates 0.1.3, U24); the relay is
a recorder (``geraete.Hooks.send``).
"""

from __future__ import annotations

import json
from typing import Any

from updates_contract import StandardAdapter

OPERATOR_NAME = "tester"


class Adapter(StandardAdapter):
    package = "app.vendor.nexupdates"
    prefix = "/api/about"
    also: tuple[str, ...] = ()
    has_bell = False
    has_devices = True

    def start(self) -> None:
        from app.services.geraete import Hooks

        self._clients: list[Any] = []
        self.relayed: list[dict[str, Any]] = []
        self.phone: tuple[Any, str] | None = None
        Hooks.send = lambda _url, body: self.relayed.append(body) or 200
        self.restart()

    def stop(self) -> None:
        from app.services.geraete import Hooks

        for client in self._clients:
            client.close()
        Hooks.send = None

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

    def want_on_device(self, on: bool) -> None:
        """The operator's iPhone, paired once and signed up for ``update``; the kind switched on or off."""
        from app.db import SessionLocal
        from app.models import OPERATOR, Account
        from app.services import geraete
        from app.vendor import nexgeraete
        from app.vendor.nexgeraete import seal
        from tests.conftest import make_account

        with SessionLocal() as db:
            row = db.query(Account).filter_by(name=OPERATOR_NAME).one_or_none()
            operator_id = row.id if row is not None else make_account(OPERATOR_NAME, OPERATOR).id
        with SessionLocal() as db:
            store = geraete.GeraeteStore(db)
            if self.phone is None:
                holder = store.holder(operator_id)
                assert holder is not None
                device, _key = nexgeraete.devices.add(store, geraete.CONFIG, holder, name="Anna's iPhone", kind="ios",
                                                      via=nexgeraete.VIA_QR, now=geraete.clock())
                private, public = seal.key_pair()
                store.set_push(device.id, nexgeraete.PushState("anna-phone", public, ("update",)))
                self.phone = (device.id, private)
            store.set_kinds(self.phone[0], {"update": on})
            store.commit()

    def devices_told(self) -> list[str]:
        """The versions the relay carried to the operator's iPhone, unsealed with its key."""
        from app.services.geraete import CONFIG
        from app.vendor.nexgeraete import seal

        if self.phone is None:
            return []
        told = []
        for body in self.relayed:
            message = json.loads(seal.unseal(body["enc"], self.phone[1], CONFIG.push_info))
            if message.get("type") == "update":
                told.append("v" + str(message["version"]))
        return told
