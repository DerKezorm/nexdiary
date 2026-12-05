"""nexsprachen contract tests: nexdiary's adapter (copied once from the module's template, now nexdiary's file).

The contract tests in ``backend/tests/nexsprachen/`` run the module inside nexdiary: its configuration
(``services/locales.py``: the folder of 0.12.0, ``NEXDIARY_LOCALES_DIR``, German and English built in), its routes
under ``/api/locales`` with nexdiary's check of operators and its form of a refusal. Anybody reads (the sign-in page
is shown in the chosen language); the template is made on the page (``LanguagesCard template``), as in nexnotes. The
database is the one of the test session (``tests/conftest.py`` empties it before every test); the folder is the
session's own, emptied here.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from sprachen_contract import StandardAdapter

from app.routers import locales as locales_router

OPERATOR_NAME = "tester"


class Adapter(StandardAdapter):
    package = "app.vendor.nexsprachen"
    prefix = "/api/locales"
    also: tuple[str, ...] = ()
    built_in = {"de": "Deutsch", "en": "English", "fr": "Français"}  # noqa: RUF012 - as the contract's base class names it
    public_read = True
    has_template = False
    # The names of 0.12.0 in the description of the interface, as given to the router (``routers/locales.py``).
    # nexdiary publishes it at /api/openapi.json only with NEXDIARY_API_DOCS (off by default, and in the tests), so
    # the contract reads the app's own (``description``), never one published for the tests.
    openapi_path = "/api/openapi.json"
    operation_ids = locales_router.OPERATION_IDS
    summaries = locales_router.SUMMARIES
    schema_names = locales_router.SCHEMA_NAMES

    def start(self) -> None:
        from app.services import locales

        self._clients: list[Any] = []
        folder = locales.locales_dir()
        assert Path(os.environ["NEXDIARY_LOCALES_DIR"]) == folder, "never empty a folder that is not the test's own"
        folder.mkdir(parents=True, exist_ok=True)
        self._empty(folder)
        locales.forget()

    def offered_template(self) -> dict[str, Any]:
        """The template the card offers (``LanguagesCard template={ENGLISH}``): nexdiary's English texts with the
        English words of the modules the page puts together (``i18n/index.ts``: its own, sign-in, accounts, system
        mail, each laid over the one before), kept to what a language file may carry, ``_meta`` in front."""
        import json

        from app.vendor import nexsprachen

        src = Path(__file__).resolve().parents[2] / "frontend" / "src"
        english: dict[str, Any] = {}
        for part in ("i18n/en.json", "vendor/nexoidc/oidc.en.json", "vendor/nexkonten/konten.en.json",
                     "vendor/nexpost/post.en.json"):
            english.update(json.loads((src / part).read_text(encoding="utf-8")))
        return {"_meta": {"name": "x"}, **nexsprachen.texts_only(english)}

    def description(self) -> dict[str, Any]:
        """nexdiary's own description of its interface (``app.openapi()``), as it would publish it."""
        from app.main import app

        return app.openapi()

    def stop(self) -> None:
        from app.services import locales

        for client in self._clients:
            client.close()
        self._empty(locales.locales_dir())
        locales.forget()

    def restart(self) -> None:
        """nexdiary started again on the same data folder, as after a stop: its start (``main.lifespan``) with
        ``locales.tidy_at_start()``."""
        from fastapi.testclient import TestClient

        from app.main import app
        from tests.conftest import TAB

        with TestClient(app, base_url="http://testserver", headers=TAB):
            pass

    @staticmethod
    def _empty(folder: Path) -> None:
        for entry in folder.iterdir() if folder.exists() else ():
            if entry.is_dir() and not entry.is_symlink():
                for inner in entry.iterdir():
                    inner.unlink()
                entry.rmdir()
            else:
                entry.unlink()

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
