"""nexpost contract tests: nexdiary's adapter (copied once from the module's template, now nexdiary's file).

The contract tests in ``backend/tests/nexpost/`` run the module against nexdiary's real store
(``app.services.post_store``) over the operator's settings and the table ``mail_outbox``. The database is the one of
the test session (``tests/conftest.py`` empties it before every test).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from post_contract import Legacy, StandardAdapter, password


class Adapter(StandardAdapter):
    package = "app.vendor.nexpost"

    def start(self) -> None:
        from app.services import post_store

        post_store.configure()

    def stop(self) -> None:
        from app.vendor import nexpost

        nexpost.use_smtp(None)

    @contextmanager
    def store(self) -> Iterator[Any]:
        from app.db import SessionLocal
        from app.services.post_store import PostStore

        with SessionLocal() as db:
            yield PostStore(db)

    # --- post 1.1.0 ------------------------------------------------------------------------------------------

    mail_prefix = "/api/server/mail"

    def account(self, address: str, *, language: str, name: str, confirmed: bool) -> Any:
        from app.db import SessionLocal
        from app.models import Account

        with SessionLocal() as db:
            row = Account(name=name.lower().replace(" ", "-") or "kim", display_name=name, email=address,
                          email_confirmed=confirmed, language=language)
            db.add(row)
            db.commit()
            return row.id

    def client(self, role: str) -> Any:
        from app.models import MEMBER, OPERATOR
        from tests.conftest import make_account, new_client

        if role == "anonymous":
            return new_client()
        return new_client(make_account("postboss" if role == "operator" else "postmember",
                                       OPERATOR if role == "operator" else MEMBER))

    def new_sign_in_letter(self, where: str, sender: str) -> Any:
        """An account with a confirmed address signs in through nexdiary's route ``POST /api/auth/login`` from a
        browser it does not know (not its very first sign-in); the letter nexdiary sends for it at once
        (``kontenpost.send_now``, ``mailer.send_letter``), caught there."""
        import pytest as _pytest
        from fastapi.testclient import TestClient

        from app.db import SessionLocal
        from app.main import app
        from app.models import OPERATOR, SIGN_IN_PASSWORD, Account
        from app.security import hash_password
        from app.services import mailer, notices, settings_service

        secret = password()
        caught: list[Any] = []
        with SessionLocal() as db:
            settings_service.save(db, {"smtp_host": "mail.example.com", "smtp_from": "diary@example.com",
                                       "public_url": "https://diary.example.com"})
            db.add(Account(name="kim", display_name="Kim", role=OPERATOR, sign_in=SIGN_IN_PASSWORD,
                           password_hash=hash_password(secret), email="kim@example.com", email_confirmed=True,
                           signed_in_before=True, profile={"timezone": "Europe/Berlin"}))
            db.commit()
        with _pytest.MonkeyPatch.context() as patch:
            patch.setattr(mailer, "send_letter", lambda _db, letter: caught.append(letter))
            client = TestClient(app, base_url="https://diary.example.com", client=(sender, 50000),
                                headers={"X-Nexdiary-Client": "tab-contract", "User-Agent": where})
            answer = client.post("/api/auth/login", json={"name": "kim", "password": secret})
            assert answer.status_code == 200, answer.text
            notices.settle()
        [letter] = [letter for letter in caught if letter.kind == "new_sign_in"]
        return letter

    def raw_text(self) -> str:
        from sqlalchemy import text

        from app.db import engine

        parts: list[str] = []
        with engine.connect() as connection:
            for table in ("settings", "mail_outbox"):
                parts += [repr(tuple(row)) for row in connection.execute(text(f"SELECT * FROM {table}"))]  # noqa: S608
        return "\n".join(parts)

    def legacy(self) -> Legacy:
        """The mail server as the settings page of 0.12.0 saved it (``PUT /api/settings``: the keys ``smtp_*``, the
        password sealed with the server's key); 0.12.0 had no outbox for system mail."""
        from app.db import SessionLocal
        from app.security import encrypt_secret
        from app.services import settings_service
        from app.vendor.nexpost.model import MailSettings

        secret = password()
        with SessionLocal() as db:
            settings_service.save(db, {
                "smtp_host": "smtp.example.com",
                "smtp_port": 465,
                "smtp_security": "tls",
                "smtp_user": "diary@example.com",
                "smtp_password_enc": encrypt_secret(secret),
                "smtp_from": "diary@example.com",
            })
        return Legacy(
            settings=MailSettings(
                host="smtp.example.com",
                port=465,
                security="tls",
                user="diary@example.com",
                password=secret,
                sender="diary@example.com",
                sender_name="",
            ),
            queued=0,
        )
