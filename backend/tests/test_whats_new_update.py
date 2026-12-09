"""An account after an update (today the one to 0.19.0; the shared module wasneu with nexdiary's own texts): the
banner stands once with the text of the new version, "Verstanden" (or the cross) puts it away for the account on every
device, and it does not come back. The account of before read the version before (``whats_new_seen`` as that version
left it). The text of 0.13.0 names both apps nexdiary connects with, and nothing unreleased."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import __version__
from app.db import SessionLocal
from app.models import OPERATOR, Account
from app.services.konten_store import KontenStore
from app.vendor.nexkonten import NewAccount
from tests.conftest import make_account, new_client

TEXTS = Path(__file__).resolve().parents[1] / "app" / "whatsnew"


def _number(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


#: The newest text up to the running version (0.19.0 now) and the version with a text before it (0.18.0).
_VERSIONS = sorted((key for key in json.loads((TEXTS / "de.json").read_text(encoding="utf-8"))
                    if _number(key) <= _number(__version__)), key=_number)
UPDATE, BEFORE = _VERSIONS[-1], _VERSIONS[-2]


def _read_before(name: str) -> Account:
    """An account as 0.12.0 left it: it read the text of 0.12.0."""
    account = make_account(name)
    with SessionLocal() as db:
        row = db.get(Account, account.id)
        assert row is not None
        row.whats_new_seen = BEFORE
        db.commit()
    return account


def _stored(account: Account) -> str:
    with SessionLocal() as db:
        row = db.get(Account, account.id)
        assert row is not None
        return row.whats_new_seen


def _banner(client: TestClient) -> list[str]:
    """The versions the banner would show (``WhatsNewAfterUpdate`` stands while ``unread`` is not empty)."""
    answer = client.get("/api/whats-new", params={"language": "de"})
    assert answer.status_code == 200, answer.text
    return [entry["version"] for entry in answer.json()["unread"]]


@pytest.mark.parametrize("put_away", ["/api/whats-new/seen", "/api/me/whats-new/seen"])
def test_after_the_update_the_banner_stands_once_and_not_after_reading(put_away: str) -> None:
    account = _read_before("jule")
    with new_client(account) as phone, new_client(account) as laptop:
        answer = phone.get("/api/whats-new", params={"language": "de"}).json()
        assert answer["version"] == __version__
        assert [entry["version"] for entry in answer["unread"]] == [UPDATE]
        german = json.loads((TEXTS / "de.json").read_text(encoding="utf-8"))[UPDATE]
        assert answer["unread"][0]["lead"] == german["lead"]
        # Opening the window reads nothing on the server: the banner is still there after a reload.
        assert _banner(phone) == [UPDATE]
        assert _stored(account) == BEFORE

        assert phone.post(put_away).status_code == 200
        assert _stored(account) == __version__
        assert phone.get("/api/auth/me").json()["whats_new_seen"] == __version__
        assert _banner(phone) == []
        # Kept with the account: the other device has no banner either, and it stays so.
        assert _banner(laptop) == []
        assert _banner(phone) == []
        # "About" still has the text of the running version and the earlier ones.
        about = laptop.get("/api/whats-new", params={"language": "de"}).json()
        assert about["current"]["version"] == UPDATE and about["earlier"] is True


def test_an_account_made_after_the_update_has_no_banner() -> None:
    """As setup and invitations make an account (``KontenStore.add_account``): it starts on the running version."""
    make_account("boss", OPERATOR)
    with SessionLocal() as db:
        KontenStore(db).add_account(NewAccount(username="neu", display_name="", email="", email_confirmed=False,
                                               password="a long enough password"))
        db.commit()
        row = db.query(Account).filter_by(name="neu").one()
        db.expunge(row)
    assert row.whats_new_seen == __version__
    with new_client(row) as browser:
        assert _banner(browser) == []


@pytest.mark.parametrize("language", ["de", "en"])
def test_the_text_of_0_13_0_names_nextime_nextasks_and_nexfolk(language: str) -> None:
    entry = json.loads((TEXTS / f"{language}.json").read_text(encoding="utf-8"))["0.13.0"]
    first = entry["sections"][0]
    # nexfolk comes out at the same time (0.1.0), so the people from nexfolk are named with the other two.
    for app in ("nextime", "nextasks", "nexfolk"):
        assert app in first["title"] and app in first["body"]
    assert ("Kalender und Termine" if language == "de" else "calendars and events") in first["body"]
    # Each partner has its own card; "Check now" only while the other app cannot be reached.
    assert ("Andere nex-Apps“. Klick" if language == "de" else "Other nex apps”. Click") not in first["body"]
    assert ("Server › Verbindungen › Andere nex-Apps" if language == "de" else "Server › Connections › Other nex apps") \
        in first["body"]
