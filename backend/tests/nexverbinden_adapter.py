"""nexverbinden contract tests: nexdiary's adapter (copied once from the module's template, now nexdiary's file).

The partner the tests play is nextime: nexdiary reads its calendars for the look back on a day (``calendars.read``),
nextime uses nothing of nexdiary (nexdiary grants no purpose, so every purpose is refused to it, and ``probe`` is
``None``). nexdiary had no connection with another nex app before; the older version had API tokens (``nxa_``). The
database is the one of the test session (``tests/conftest.py`` empties it before every test); ``folder`` is not needed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from verbinden_contract import StandardAdapter

from tests.conftest import TAB

NAMES = ("owner", "other", "operator")
#: The user names the contract tests know the accounts by (as its partner names them).
USERNAMES = {"owner": "kim", "other": "sam", "operator": "op"}
#: Their shown names (since verbinden 0.1.8 on the consent page beside the user name, ``account_card``).
SHOWN = {"owner": "Kim Example", "other": "Sam Example", "operator": "Op Example"}


class Adapter(StandardAdapter):
    package = "app.vendor.nexverbinden"
    partner = "nextime"
    base = "https://diary.example.com"
    older_link = False
    shown_names = {"owner": SHOWN["owner"], "other": SHOWN["other"]}  # noqa: RUF012 (read only)

    def start(self, folder: Path, *, older: bool = False) -> None:
        """Three accounts; with ``older`` an API token of ``owner`` as nexdiary 0.12.0 made it."""
        from app.db import SessionLocal
        from app.models import MEMBER, OPERATOR, Account
        from app.security import brake
        from app.services import apitokens, settings_service
        from app.services.verbinden_store import VerbindenStore
        from tests.conftest import make_account

        brake.forget()
        from app.routers import verbinden as routes

        # Every call of nexdiary's on_disconnected (V-13), as the contract reads it.
        self._ended: list[tuple[Any, str]] = []
        self._disconnected = routes.disconnected

        def ended(store: Any, account_id: Any, partner: str) -> None:
            self._ended.append((account_id, partner))
            self._disconnected(store, account_id, partner)

        routes.disconnected = ended  # type: ignore[assignment]
        self.clients: dict[str, TestClient] = {}
        self.ids = {name: make_account(USERNAMES[name], OPERATOR if name == "operator" else MEMBER).id
                    for name in NAMES}
        with SessionLocal() as db:
            for name, number in self.ids.items():
                row = db.get(Account, number)
                assert row is not None
                row.display_name = SHOWN[name]
            db.commit()
            if older:
                settings_service.save(db, {"api_tokens_allowed": True})
                owner = db.get(Account, self.ids["owner"])
                assert owner is not None
                _row, self.older_key = apitokens.make(db, owner, "Karte", "read", 90)
                self.older_key_path = "/api/v1/me"
        self._session = SessionLocal()
        self.store = VerbindenStore(self._session)

    def stop(self) -> None:
        from app.routers import verbinden as routes

        routes.disconnected = self._disconnected  # type: ignore[assignment]
        for client in self.clients.values():
            client.close()
        self.clients = {}
        self._session.close()

    def asgi(self) -> Any:
        from app.main import app

        return app

    def client(self, role: str | None) -> TestClient:
        from app.db import SessionLocal
        from app.main import app
        from app.models import Account
        from app.security import SESSION_COOKIE, start_session

        key = role or "anonymous"
        if key not in self.clients:
            # A program (no role) sends no tab of nexdiary's pages.
            browser = TestClient(app, base_url=self.base, headers=TAB if role else {})
            if role:
                with SessionLocal() as db:
                    row = db.get(Account, self.ids[role])
                    assert row is not None
                    browser.cookies.set(SESSION_COOKIE, start_session(db, row, "127.0.0.1", "contract"))
            self.clients[key] = browser
        return self.clients[key]

    def config(self) -> Any:
        from app.services.verbinden_store import CONFIG

        return CONFIG

    def account_id(self, role: str) -> Any:
        return self.ids[role]

    def disconnected(self) -> list[tuple[Any, str]]:
        return list(self._ended)

    def block(self, role: str, blocked: bool = True) -> None:
        from app.db import SessionLocal
        from app.models import Account, utcnow

        with SessionLocal() as db:
            row = db.get(Account, self.ids[role])
            assert row is not None
            row.blocked_at = utcnow() if blocked else None
            db.commit()
        self._session.expire_all()

    def lock(self, role: str, locked: bool = True) -> None:
        """Locked after wrong passwords, as the sign-in does it (verbinden 0.2.1: the connection rests meanwhile)."""
        from datetime import timedelta

        from app.db import SessionLocal
        from app.models import Account, utcnow

        with SessionLocal() as db:
            row = db.get(Account, self.ids[role])
            assert row is not None
            row.locked_until = utcnow() + timedelta(minutes=15) if locked else None
            db.commit()
        self._session.expire_all()

    def require_second_factor(self, role: str, required: bool = True) -> None:
        """The operator requires a second factor and the account has none yet (verbinden 0.2.1: it rests meanwhile).
        The switch is the server's; the accounts of the contract set up none."""
        from tests.conftest import require_second_factor

        require_second_factor(required)
        self._session.expire_all()

    def probe(self, purpose: str) -> str | None:
        # nexdiary grants no purpose.
        return None

    def areas_seen(self, purpose: str, answer: Any) -> set[str]:
        return set()

    def everything(self) -> str:
        import sqlite3

        from app.db import engine

        path = engine.url.database
        assert path
        with sqlite3.connect(path) as db:
            return "\n".join(db.iterdump())

    def own_tables(self) -> dict[str, Any]:
        """The API tokens of before, row by row (nexdiary had no connection typed in by hand)."""
        from sqlalchemy import select

        from app.db import SessionLocal
        from app.models import ApiToken

        with SessionLocal() as db:
            keys = [(row.id, row.token_hash, row.level, row.expires_at, row.blocked_at)
                    for row in db.scalars(select(ApiToken).order_by(ApiToken.id))]
        return {"api_tokens": keys}
