"""nexschluessel contract tests: nexdiary's adapter (copied once from the module's template, now nexdiary's file).

The contract tests in ``backend/tests/nexschluessel/`` run the module against nexdiary's real store
(``app.services.schluessel_store``) over its table ``api_tokens`` and present every key to the real route
``GET /api/v1/me``. nexdiary made one form of key before the module: the API token ``nxa_`` with the level ``read``,
its name sealed with the owner's data key (``services/apitokens.make``). The database is the one of the test session
(``tests/conftest.py`` empties it before every test). Keys are made at run time.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from schluessel_contract import LegacyKey, StandardAdapter


class Adapter(StandardAdapter):
    package = "app.vendor.nexschluessel"
    prefix = "/api/connections"

    def start(self) -> None:
        from fastapi.testclient import TestClient

        from app.db import SessionLocal
        from app.main import app
        from app.models import MEMBER, OPERATOR
        from app.services import apitokens, settings_service
        from tests.conftest import TAB, make_account

        apitokens.forget()
        self._accounts = {"owner": make_account("owner", MEMBER), "other": make_account("other", MEMBER),
                          "operator": make_account("boss", OPERATOR)}
        # The operator's switch "API tokens" (off from the start in nexdiary): the contract starts with it on.
        with SessionLocal() as db:
            settings_service.save(db, {"api_tokens_allowed": True})
        self._clients: list[Any] = []
        self._main = TestClient(app, base_url="http://testserver", headers=TAB)
        self._main.__enter__()

    def stop(self) -> None:
        for client in self._clients:
            client.close()
        self._main.__exit__(None, None, None)

    def config(self) -> Any:
        from app.services.schluessel_store import CONFIG

        return CONFIG

    def client(self, role: str) -> Any:
        from tests.conftest import new_client

        client = new_client(None if role == "anonymous" else self._accounts[role])
        self._clients.append(client)
        if role == "owner" and getattr(self, "_sheltered", False):
            self._shelter()
        return client

    def _shelter(self) -> None:
        """The owner's sessions came through a provider that checks the second factor itself: the browser works,
        keys have no session to be sheltered by (``totp.setup_required`` against ``factor_missing``)."""
        from sqlalchemy import update

        from app.db import SessionLocal
        from app.models import AuthSession

        with SessionLocal() as db:
            db.execute(update(AuthSession).where(AuthSession.account_id == self._accounts["owner"].id)
                       .values(provider_checked=True))
            db.commit()

    def legacy_keys(self) -> list[LegacyKey]:
        return [LegacyKey("API token", "api", "nxa_", "read")]

    def make_legacy(self, spec: LegacyKey, *, account: str = "owner", expired: bool = False) -> str:
        """As nexdiary 0.12.0 made it (``apitokens.make``: the prefix, the SHA-256 hex, the sealed name)."""
        from app.db import SessionLocal
        from app.models import Account, ApiToken
        from app.services import apitokens

        with SessionLocal() as db:
            row = db.get(Account, self._accounts[account].id)
            assert row is not None
            made, secret = apitokens.make(db, row, spec.label, spec.right, 30)
            if expired:
                token = db.get(ApiToken, made.id)
                assert token is not None
                token.expires_at = apitokens.utcnow() - timedelta(hours=1)
                db.commit()
        return secret

    def probe(self, kind: str, secret: str) -> int:
        from fastapi.testclient import TestClient

        from app.main import app

        with TestClient(app, base_url="http://testserver") as client:
            return client.get("/api/v1/me", headers={"Authorization": f"Bearer {secret}"}).status_code

    def owe_factor(self) -> None:
        """The operator requires a second factor; the owner (a password account) has none. In nexdiary such an
        account reaches its settings only in a session of a provider that checks the factor itself, so its
        sessions are such; its keys rest all the same."""
        from tests.conftest import require_second_factor

        require_second_factor(True)
        self._sheltered = True
        self._shelter()

    def foreign_area(self) -> Any:
        import pytest

        pytest.skip("nexdiary's keys are not limited to areas")
