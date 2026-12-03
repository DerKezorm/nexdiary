"""nexkonten contract tests: nexdiary's adapter (copied once from the module's template, now nexdiary's file).

The contract tests in ``backend/tests/nexkonten/`` run the module's flows against nexdiary's real ``Store``
(``app.services.konten_store``) over nexdiary's real tables, and sign in through nexdiary's own route
``POST /api/auth/login`` with its field names (``name``, ``password``).

The database is the one of the test session (``tests/conftest.py`` empties it before every test and runs ``init_db``).
``legacy()`` loads the database that 0.12.0 itself built (``tests/bestand``).

⚠️ **What nexdiary does not have is said, not faked:** nexdiary's invitations are used by one person each
(``reusable_invites``), and a second factor is required only by the operator's switch for everybody
(``two_factor_required``, the contract's ``switch``), never of one account alone (``required_second_factor``). An
invitation that fixes a username is skipped with its reason (0.12.0 never made one). Paired devices (the iPhone and
iPad app) live in ``app_devices`` (the module geraete, since 0.16.0); a session of ``kind='device'`` in
``auth_sessions`` is no longer made.
"""

from __future__ import annotations

import gzip
import json
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from konten_contract import Legacy, StandardAdapter, png

TAB = {"X-Nexdiary-Client": "tab-contract"}


class Adapter(StandardAdapter):
    package = "app.vendor.nexkonten"
    #: 10 wrong passwords, then 15 minutes (``konten_store.LOCK_AFTER``, ``security.LOCK_MINUTES``).
    lock_after: int | None = 10
    #: What nexdiary has (the contract passes over the rest instead of skipping it).
    blocking: bool = True
    #: konten 1.1.5: paired devices since the module geraete (the iPhone and iPad app, the module geraete).
    paired_devices: bool = True
    required_second_factor: bool = False
    reusable_invites: bool = False

    def start(self) -> None:
        from app.security import brake
        from app.services import konten_store, totp

        konten_store.configure()
        konten_store.PICTURE_IN_THREAD = False
        brake.forget()
        totp.forget()

    def stop(self) -> None:
        from app.db import engine

        engine.dispose()

    @contextmanager
    def store(self) -> Iterator[Any]:
        from app.db import SessionLocal
        from app.services.konten_store import KontenStore

        with SessionLocal() as db:
            yield KontenStore(db)

    def seed(
        self,
        username: str,
        *,
        display_name: str = "",
        email: str = "",
        email_confirmed: bool = True,
        email_proven: bool = False,
        email_source: str = "",
        password: str | None = None,
        operator: bool = False,
        blocked: bool = False,
        picture: bool = False,
        second_factor: str = "none",
    ) -> Any:
        from app.db import SessionLocal
        from app.models import MEMBER, OPERATOR, SIGN_IN_OIDC, SIGN_IN_PASSWORD, Account, utcnow
        from app.security import hash_password
        from app.services import totp

        with SessionLocal() as db:
            row = Account(
                name=username,
                display_name=display_name,
                email=email,
                email_confirmed=bool(email) and email_confirmed,
                email_proven=bool(email) and email_proven,
                email_source=email_source if email else "",
                role=OPERATOR if operator else MEMBER,
                sign_in=SIGN_IN_PASSWORD if password else SIGN_IN_OIDC,
                password_hash=hash_password(password) if password else "",
                blocked_at=utcnow() if blocked else None,
                avatar=png() if picture else None,
                avatar_at=utcnow() if picture else None,
                totp_secret_enc=totp.seal_seed(totp.generate_seed()) if second_factor == "active" else "",
            )
            db.add(row)
            db.commit()
            return row.id

    def _operator_id(self) -> int:
        from sqlalchemy import select

        from app.db import SessionLocal
        from app.models import OPERATOR, Account

        with SessionLocal() as db:
            found = db.scalar(select(Account.id).where(Account.role == OPERATOR).order_by(Account.id).limit(1))
        return found if found is not None else self.seed("first-operator", operator=True, password="x" * 16)

    def make_invite(
        self,
        *,
        email: str = "",
        display_name: str = "",
        username: str = "",
        expired: bool = False,
        reusable: bool = False,
    ) -> str:
        """As ``POST /api/invites`` makes it: a row with the hash of the token, the address and the display name."""
        if username:
            pytest.skip("nexdiary's invitations never fixed a username")
        from app.db import SessionLocal
        from app.models import Invite, utcnow
        from app.security import hash_token
        from app.vendor.nexkonten import common

        token = common.new_token()
        with SessionLocal() as db:
            db.add(Invite(
                token_hash=hash_token(token), email=email, display_name=display_name, created_by=self._operator_id(),
                expires_at=utcnow() + (timedelta(minutes=-5) if expired else timedelta(days=7)),
            ))
            db.commit()
        return token

    def open_session(self, account_id: Any, kind: str = "browser") -> Any:
        """``browser`` a browser session, ``waiting`` a sign-in waiting for its code (``totp.start_pending``),
        ``device`` a paired device (``app_devices``, the module geraete),
        ``program`` an API token, ``known_browser`` the mark in the device
        cookie."""
        from app.db import SessionLocal
        from app.models import Account
        from app.security import server_key, start_session
        from app.services import apitokens, totp
        from app.services.konten_store import KontenStore
        from app.vendor.nexkonten import sessions

        with SessionLocal() as db:
            row = db.get(Account, account_id)
            assert row is not None
            if kind == "browser":
                return ("browser", start_session(db, row, "127.0.0.1", "contract"))
            if kind == "waiting":
                return ("waiting", totp.start_pending(row.id))
            if kind == "device":
                return ("device", self.pair_device(row.id))
            if kind == "program":
                token_row, _token = apitokens.make(db, row, "Probe", "read")
                return ("token", token_row.id)
            if kind == "known_browser":
                store = KontenStore(db)
                mark = sessions.mark(server_key(), store.device_key(row.id))
                db.commit()
                return ("known", row.id, sessions.add_mark("", mark))
        raise ValueError(kind)

    def sign_in_from(self, typed: str, password: str, sender: str) -> tuple[int, Any]:
        """Through nexdiary's own route ``POST /api/auth/login``, the sender as the connection's address."""
        from fastapi.testclient import TestClient

        from app.main import app
        from app.vendor.nexkonten import login

        client = TestClient(app, base_url="https://diary.example.com", headers=TAB, client=(sender, 50000))
        answer = client.post("/api/auth/login", json={"name": typed, "password": password})
        if answer.status_code != 200:
            return answer.status_code, None
        body = answer.json()
        if "id" in body:
            return 200, body["id"]
        with self.store() as store:
            meant = login.resolve_login(store, typed)
        return 200, meant.id if meant is not None else None

    def _operator_client(self) -> Any:
        from fastapi.testclient import TestClient

        from app.db import SessionLocal
        from app.main import app
        from app.models import Account
        from app.security import SESSION_COOKIE, start_session

        with SessionLocal() as db:
            operator = db.get(Account, self._operator_id())
            assert operator is not None
            token = start_session(db, operator, "127.0.0.1", "contract")
        client = TestClient(app, base_url="https://diary.example.com", headers=TAB)
        client.cookies.set(SESSION_COOKIE, token)
        return client

    def listed_invites(self) -> list[dict[str, Any]]:
        """Through nexdiary's own route ``GET /api/invites`` as the first operator."""
        answer = self._operator_client().get("/api/invites")
        assert answer.status_code == 200, answer.text
        return list(answer.json())

    def forgot_through_route(self, typed: str, *, mail_fails: bool) -> tuple[list[str], int]:
        """Through nexdiary's own route ``POST /api/auth/forgot`` with a mail server and the public address. nexdiary
        sends a letter of the post module at once (``kontenpost.deliver``, ``nexpost.outbox.deliver_now``), caught by
        the module's ``catch_mail``; ``mail_fails`` makes it refuse as an unreachable server would."""
        import pytest as _pytest
        from fastapi.testclient import TestClient
        from sqlalchemy import func, select

        from app.db import SessionLocal
        from app.main import app
        from app.models import MailOutbox
        from app.routers import resets as resets_router
        from app.services import notices, settings_service
        from app.vendor.nexpost.testing import catch_mail

        with SessionLocal() as db:
            settings_service.save(db, {"smtp_host": "mail.example.com", "smtp_from": "diary@example.com",
                                       "public_url": "https://diary.example.com"})
            before = int(db.scalar(select(func.count()).select_from(MailOutbox)) or 0)
        with _pytest.MonkeyPatch.context() as patch, catch_mail(fail=mail_fails) as caught:
            patch.setattr(resets_router, "FORGOT_IN_THREAD", False)
            answer = TestClient(app, base_url="https://diary.example.com", headers=TAB).post(
                "/api/auth/forgot", json={"name": typed})
            assert answer.status_code == 202, answer.text
            notices.settle()
        with SessionLocal() as db:
            after = int(db.scalar(select(func.count()).select_from(MailOutbox)) or 0)
        return [letter.to for letter in caught.sent], after - before

    def picture_status(self, owner: Any, viewer: Any | None) -> int:
        """Through nexdiary's own route ``GET /api/avatars/{id}``, signed in as ``viewer`` or as nobody."""
        from fastapi.testclient import TestClient

        from app.db import SessionLocal
        from app.main import app
        from app.models import Account
        from app.security import SESSION_COOKIE, start_session

        client = TestClient(app, base_url="https://diary.example.com", headers=TAB)
        if viewer is not None:
            with SessionLocal() as db:
                row = db.get(Account, int(viewer))
                assert row is not None
                client.cookies.set(SESSION_COOKIE, start_session(db, row, "127.0.0.1", "contract"))
        return client.get(f"/api/avatars/{int(owner)}").status_code

    def session_alive(self, handle: Any) -> bool:
        if handle is None:
            return False
        from app.db import SessionLocal
        from app.models import Account, ApiToken
        from app.security import server_key, session_account
        from app.services import totp
        from app.vendor.nexkonten import sessions

        with SessionLocal() as db:
            if handle[0] == "browser":
                return session_account(db, handle[1]) is not None
            if handle[0] == "waiting":
                return totp.get_pending(handle[1]) is not None
            if handle[0] == "device":
                return self.device_kept(handle[1])
            if handle[0] == "token":
                return db.get(ApiToken, handle[1]) is not None
            if handle[0] == "known":
                row = db.get(Account, handle[1])
                return bool(row and row.device_key) and sessions.is_known(handle[2], server_key(), row.device_key)
        raise ValueError(handle)

    def switch(self, name: str, on: bool) -> None:
        from app.db import SessionLocal
        from app.services import konten_store, settings_service

        key = {"factor_required": konten_store.SWITCH_FACTOR_REQUIRED, "passkeys_allowed": konten_store.SWITCH_PASSKEYS}
        with SessionLocal() as db:
            settings_service.save(db, {key[name]: on})

    def delete_account(self, account_id: Any) -> None:
        """nexdiary deletes for good, as the operator's list does (``accounts.delete_account``)."""
        from app.db import SessionLocal
        from app.services import accounts

        with SessionLocal() as db:
            accounts.delete_account(db, int(account_id))

    # --- konten 1.1.0 --------------------------------------------------------------------------------------------

    def age_deletion(self, account_id: Any, days: int) -> None:
        """The account was deleted ``days`` days earlier than it was."""
        from app.db import SessionLocal
        from app.models import Account

        with SessionLocal() as db:
            row = db.get(Account, int(account_id))
            assert row is not None and row.deleted_at is not None
            row.deleted_at = row.deleted_at - timedelta(days=days)
            db.commit()

    def push_ready(self, account_id: Any) -> bool | None:
        """Whether a push to the account would go out now: one browser of the account (its sealed row stands in, the
        push service answers "taken", a data key of nothing: a seeded account has none), then ``push.send_to_person`` as every notice of nexdiary sends."""
        from datetime import UTC, datetime
        from unittest import mock

        from app.services import push

        browser = push.Device(uid="contract", endpoint="https://push.example.com/contract", p256dh="", auth="",
                              name="Firefox", lang="en", phone=False, created_at=datetime.now(UTC), last_used_at=None)
        with (mock.patch.object(push, "has_devices", return_value=True),
              mock.patch.object(push, "devices_of", return_value=[browser]),
              mock.patch.object(push.vault, "dek_of", return_value=bytes(32)),
              mock.patch.object(push, "_deliver", return_value="sent")):
            result = push.send_to_person(int(account_id), lambda lang: push.Message("t", "b", "/", "contract"))
        return result.sent == 1

    def provider_active(self, on: bool) -> None:
        """An active sign-in provider (one row of ``oidc_providers``), or none."""
        from sqlalchemy import delete

        from app.db import SessionLocal
        from app.models import OidcProvider

        with SessionLocal() as db:
            db.execute(delete(OidcProvider))
            if on:
                db.add(OidcProvider(slug="contract", label="Contract", issuer="https://id.example.com",
                                    client_id="nexdiary", enabled=True))
            db.commit()

    def readiness(self, operator: Any) -> dict[str, Any]:
        """Through nexdiary's route ``GET /api/server/readiness``, signed in as ``operator``, over https."""
        from fastapi.testclient import TestClient

        from app.db import SessionLocal
        from app.main import app
        from app.models import Account
        from app.security import SESSION_COOKIE, start_session

        with SessionLocal() as db:
            row = db.get(Account, int(operator))
            assert row is not None
            token = start_session(db, row, "127.0.0.1", "contract")
        with TestClient(app, base_url="https://diary.example.com", headers=TAB) as client:
            client.cookies.set(SESSION_COOKIE, token)
            answer = client.get("/api/server/readiness")
        assert answer.status_code == 200, answer.text
        return dict(answer.json())

    def raw_text(self) -> str:
        from sqlalchemy import text

        from app.db import engine

        parts: list[str] = []
        with engine.connect() as connection:
            for table in ("users", "invites", "password_resets", "former_names", "auth_sessions", "email_changes"):
                parts += [repr(tuple(row)) for row in connection.execute(text(f"SELECT * FROM {table}"))]  # noqa: S608
        return "\n".join(parts)

    def legacy(self) -> Legacy:
        """The database 0.12.0 built (``tests/bestand``), then nexdiary's start (``init_db``)."""
        from app.config import get_settings
        from app.db import engine, init_db

        sys.path.insert(0, str(Path(__file__).resolve().parent / "bestand"))
        from bauen import dump_datei, manifest_datei, totp_geheimnis

        engine.dispose()
        target = get_settings().database_path
        for rest in ("", "-wal", "-shm"):
            Path(str(target) + rest).unlink(missing_ok=True)
        manifest = json.loads(manifest_datei().read_text(encoding="utf-8"))
        connection = sqlite3.connect(str(target))
        try:
            connection.executescript(gzip.decompress(dump_datei().read_bytes()).decode("utf-8"))
            connection.execute(f"PRAGMA user_version = {int(manifest['schema'])}")
            for table in ("auth_sessions", "invites", "password_resets"):
                connection.execute(f"UPDATE {table} SET expires_at = datetime('now', '+20 hours')")  # noqa: S608
            connection.commit()
        finally:
            connection.close()
        init_db()

        self.manifest = manifest
        count: dict[str, int] = {}
        for entry in manifest["konten"]:
            if entry["email"]:
                count[entry["email"].lower()] = count.get(entry["email"].lower(), 0) + 1
        logins: list[tuple[str, str, bool]] = []
        for entry in manifest["konten"]:
            name, secret, address = entry["name"], entry.get("passwort") or "", entry["email"]
            if not secret:
                logins.append((name, "", False))
                continue
            open_ = not entry.get("gesperrt")
            logins += [(name, secret, open_), (name.upper(), secret, open_)]
            if address:
                logins.append((address.upper(), secret, open_ and count[address.lower()] == 1))
        subjects = [entry["anbieter"]["sub"] for entry in manifest["konten"] if entry.get("anbieter")]
        return Legacy(
            logins=logins,
            invites=[manifest["offen"]["einladung"]],
            fixed_names={},
            provider_logins=[(sub, True) for sub in subjects],
            factors=[
                (entry["name"], totp_geheimnis(entry["zweiter_faktor"]),
                 [entry["wiederherstellung"]] if entry.get("wiederherstellung") else [])
                for entry in manifest["konten"]
                if entry.get("zweiter_faktor") and not entry.get("gesperrt")
            ],
        )

    @contextmanager
    def oidc_store(self) -> Iterator[Any]:
        from app.db import SessionLocal
        from app.services.oidc_store import SqlStore

        with SessionLocal() as db:
            yield SqlStore(db)

    def provider_sign_in(self, subject: str) -> Any:
        """Through nexdiary's OIDC routes and the fake provider of the shared OIDC tests, with the provider the
        database of 0.12.0 holds (``tests/bestand``)."""
        from urllib.parse import urlencode, urlsplit

        from fastapi.testclient import TestClient

        from app.main import app
        from app.security import brake
        from app.vendor import nexoidc
        from app.vendor.nexoidc import attempt, protocol

        sys.path.insert(0, str(Path(__file__).resolve().parent / "nexoidc"))
        sys.path.insert(0, str(Path(__file__).resolve().parent / "bestand"))
        import oidc_fakes as fakes
        from bauen import manifest_datei

        manifest = getattr(self, "manifest", None) or json.loads(manifest_datei().read_text(encoding="utf-8"))
        data = manifest["anbieter"]
        person = next(
            (entry["anbieter"] for entry in manifest["konten"] if entry.get("anbieter", {}).get("sub") == subject),
            {"sub": subject, "preferred_username": "nobody", "name": "", "email": ""},
        )
        network = fakes.Network()
        nexoidc.use_transport(network.transport())
        protocol.clear_caches()
        attempt.forget_used_states()
        brake.forget()
        try:
            fake = network.add(fakes.FakeProvider(data["issuer"], client_id=data["client_id"],
                                                  client_secret=data["client_geheimnis"]))
            fake.person = dict(person)
            browser = TestClient(app, base_url=manifest["oeffentliche_adresse"], follow_redirects=False, headers=TAB)
            start = browser.get(f"/api/oidc/{data['kuerzel']}/start")
            target = start.headers.get("location", "")
            path = urlsplit(fakes.query_of(target)["redirect_uri"]).path
            back = browser.get(f"{path}?{urlencode(fake.authorize(target))}")
            if "error=" in back.headers.get("location", ""):
                return None
            me = browser.get("/api/auth/me")
            return me.json()["id"] if me.status_code == 200 else None
        finally:
            nexoidc.use_transport(None)
            protocol.clear_caches()
            attempt.forget_used_states()

    def sign_in(self, typed: str, password: str) -> Any:
        """Through ``POST /api/auth/login`` (field ``name``) up to the session or the code of the second factor. The
        brake is emptied first: it counts in memory and would answer in a test that tries many."""
        from fastapi.testclient import TestClient

        from app.main import app
        from app.security import brake

        brake.forget()
        browser = TestClient(app, base_url="https://diary.example.com", headers=TAB)
        answer = browser.post("/api/auth/login", json={"name": typed, "password": password})
        if answer.status_code != 200:
            return None
        package = __import__(self.package, fromlist=["login"])
        with self.store() as store:
            account = package.login.resolve_login(store, typed)
        return account.id if account is not None else None

    def sign_in_speaking(self, typed: str, password: str, accept_language: str) -> Any:
        """Since 1.2.0: ``POST /api/auth/login`` from a browser that sends this ``Accept-Language``; the route's way in
        (``routers/auth.start``) hands it to ``nexkonten.profiles.note_browser_language``. The account id, None when
        refused."""
        from fastapi.testclient import TestClient

        from app.main import app
        from app.security import brake

        brake.forget()
        browser = TestClient(app, base_url="https://diary.example.com",
                             headers={**TAB, "Accept-Language": accept_language})
        answer = browser.post("/api/auth/login", json={"name": typed, "password": password})
        if answer.status_code != 200:
            return None
        package = __import__(self.package, fromlist=["login"])
        with self.store() as store:
            account = package.login.resolve_login(store, typed)
        return account.id if account is not None else None

    def accept_invite_speaking(self, token: str, username: str, password: str, accept_language: str) -> Any:
        """Since 1.2.0: ``POST /api/invite/{token}`` (display name and username ``username``, no address) from a
        browser that sends this ``Accept-Language``; the new account's id."""
        from fastapi.testclient import TestClient

        from app.main import app
        from app.security import brake

        brake.forget()
        browser = TestClient(app, base_url="https://diary.example.com",
                             headers={**TAB, "Accept-Language": accept_language})
        answer = browser.post(f"/api/invite/{token}", json={"display_name": username, "name": username, "email": "",
                                                            "password": password, "password_confirm": password})
        assert answer.status_code == 200, answer.text
        return answer.json()["id"]

    def mail_language(self, account_id: Any) -> str:
        """Since 1.2.0: the language nexdiary writes a mail of the module to this account in: the same function
        ``services/kontenpost`` takes for ``from_account_mail`` (and the post store for ``Recipient``)."""
        from app.db import SessionLocal
        from app.models import Account
        from app.services import kontenpost

        with SessionLocal() as db:
            return kontenpost.language_for(db, db.get(Account, int(account_id)))

    def pair_device(self, account_id: Any) -> Any:
        """Through the device module, as a pairing makes one (``nexgeraete.devices.add``): its key."""
        from app.db import SessionLocal
        from app.services import geraete
        from app.vendor import nexgeraete

        with SessionLocal() as db:
            store = geraete.GeraeteStore(db)
            holder = store.holder(account_id)
            assert holder is not None
            _device, key = nexgeraete.devices.add(store, geraete.CONFIG, holder, name="Contract iPhone", kind="ios",
                                                  via=nexgeraete.VIA_QR, now=geraete.clock())
            store.commit()
        return key

    def device_works(self, handle: Any) -> bool:
        """``GET /api/app/1/me`` with the device's key."""
        from fastapi.testclient import TestClient

        from app.main import app

        with TestClient(app) as client:
            answer = client.get("/api/app/1/me", headers={"Authorization": f"Bearer {handle}"})
        return answer.status_code == 200

    def device_kept(self, handle: Any) -> bool:
        from app.db import SessionLocal
        from app.services import geraete
        from app.vendor.nexgeraete import tokens

        with SessionLocal() as db:
            return geraete.GeraeteStore(db).device_by_hash(tokens.digest(str(handle))) is not None
