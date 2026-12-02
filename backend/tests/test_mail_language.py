"""The language of the mails about an account (konten 1.2.0, post 1.2.0), the same in every app: the account's own
language, else its browser's at the last sign-in, else the operator's own, else the operator's browser's, else English.
An invitation to somebody without an account takes the chain of whoever invites, with the page they invite from right
after their own language (found 29.11.2026: an account that chose "As the browser" got its mails in English while its
page showed German)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.main import app
from app.models import OPERATOR, Account
from app.security import brake
from app.services import notices, settings_service
from app.services.post_store import PostStore
from app.vendor.nexpost import testing

from .conftest import PASSWORD, TAB, make_account, sign_in

GERMAN = "de-DE,de;q=0.9,en;q=0.8"
FRENCH = "fr-CH,fr;q=0.9"


@pytest.fixture
def caught() -> Iterator[Any]:
    with SessionLocal() as db:
        settings_service.save(db, {"smtp_host": "mail.example.com", "smtp_from": "diary@example.com",
                                   "public_url": "https://diary.example.com"})
    with testing.catch_mail() as letters:
        yield letters
    notices.settle()


def _set(account_id: int, **values: str) -> None:
    with SessionLocal() as db:
        row = db.get(Account, account_id)
        assert row is not None
        for key, value in values.items():
            setattr(row, key, value)
        db.commit()


def _languages(letters: Any) -> list[str]:
    return [letter.header("Content-Language") for letter in letters.letters]


def _browser(address: str, accept_language: str = "", **headers: str) -> TestClient:
    extra = {"Accept-Language": accept_language} if accept_language else {}
    return TestClient(app, base_url="http://testserver", client=(address, 50000), headers={**TAB, **extra, **headers})


def _operator(language: str = "", browser_language: str = "", name: str = "betrieb") -> Account:
    row = make_account(name, OPERATOR)
    _set(row.id, language=language, browser_language=browser_language)
    return row


def test_the_mail_of_a_new_sign_in_speaks_the_browser_it_came_from(caught: Any) -> None:
    _operator(language="en")
    anna = make_account("anna")
    _set(anna.id, email="anna@example.com")
    for address, speaks in (("203.0.113.10", GERMAN), ("203.0.113.20", FRENCH)):
        brake.forget()
        answer = _browser(address, speaks).post("/api/auth/login", json={"name": "anna", "password": PASSWORD})
        assert answer.status_code == 200, answer.text
        notices.settle()
    # The first sign-in is no news; the second, from a French browser, is, and its mail speaks French: the language
    # was kept before the notice went out.
    [letter] = caught.letters
    assert letter.to == "anna@example.com"
    assert letter.header("Content-Language") == "fr"
    with SessionLocal() as db:
        row = db.get(Account, anna.id)
        assert row is not None and (row.language, row.browser_language) == ("", "fr")


def test_the_mail_to_accept_an_address_speaks_the_browser_that_accepted_the_invitation(
    client: TestClient, caught: Any
) -> None:
    operator = _operator(language="de")
    sign_in(client, operator)
    link = client.post("/api/invites", json={}).json()["link"]
    token = link.rsplit("/", 1)[1]
    answer = _browser("203.0.113.30", FRENCH).post(f"/api/invite/{token}", json={
        "display_name": "Neu", "name": "neu", "email": "neu@example.com", "password": PASSWORD,
        "password_confirm": PASSWORD})
    assert answer.status_code == 200, answer.text
    notices.settle()
    # The invitation chose no language: the account follows its browser, and so does the mail to confirm its address.
    assert _languages(caught) == ["fr"]
    assert [letter.to for letter in caught.letters] == ["neu@example.com"]
    with SessionLocal() as db:
        row = db.get(Account, answer.json()["id"])
        assert row is not None and (row.language, row.browser_language) == ("", "fr")


def _invite(operator: Account, *, page: str = "", accept_language: str = "") -> None:
    headers = {"X-Nexdiary-Language": page} if page else {}
    with _browser("203.0.113.40", accept_language, **headers) as browser:
        sign_in(browser, operator)
        answer = browser.post("/api/invites", json={"email": "dora@example.com", "send": True})
    assert answer.status_code == 201 and answer.json()["sent"] is True, answer.text


def test_an_invitation_speaks_the_inviters_own_language_first(caught: Any) -> None:
    _operator(language="fr", name="first")
    second = _operator(language="de", name="second")
    # Neither the page (English) nor the operator who stands for the server (French): the one who invites.
    _invite(second, page="en")
    assert _languages(caught) == ["de"]


def test_an_invitation_without_a_language_of_the_inviter_speaks_the_page_it_was_sent_from(caught: Any) -> None:
    _operator(language="fr", name="first")
    second = _operator(browser_language="de", name="second")
    _invite(second, page="en")
    assert _languages(caught) == ["en"]


def test_an_invitation_then_takes_the_inviters_browser_then_the_servers(caught: Any) -> None:
    _operator(language="fr", name="first")
    second = _operator(browser_language="de", name="second")
    _invite(second)
    _set(second.id, browser_language="")
    _invite(second)
    assert _languages(caught) == ["de", "fr"]


def test_the_post_stores_recipient_takes_the_same_chain(caught: Any) -> None:
    operator = _operator(language="de")
    kim = make_account("kim")
    _set(kim.id, email="kim@example.com")
    with SessionLocal() as db:
        recipient = PostStore(db).recipient(kim.id)
        assert recipient is not None and recipient.language == "de"
    _set(kim.id, browser_language="fr")
    _set(operator.id, language="en")
    with SessionLocal() as db:
        recipient = PostStore(db).recipient(kim.id)
        assert recipient is not None and recipient.language == "fr"


def test_the_test_mail_of_before_speaks_whoever_receives_it(client: TestClient, caught: Any) -> None:
    operator = _operator(language="", browser_language="fr")
    sign_in(client, operator)
    # An address nobody here has: the operator's own language (none), the page's, the operator's browser's.
    assert client.post("/api/settings/mail-test", json={"to": "dora@example.com"},
                       headers={"X-Nexdiary-Language": "de"}).status_code == 204
    assert client.post("/api/settings/mail-test", json={"to": "dora@example.com"}).status_code == 204
    # The address of an account: that account's chain.
    lou = make_account("lou")
    _set(lou.id, email="lou@example.com", language="en")
    assert client.post("/api/settings/mail-test", json={"to": "lou@example.com"},
                       headers={"X-Nexdiary-Language": "de"}).status_code == 204
    assert _languages(caught) == ["de", "fr", "en"]
