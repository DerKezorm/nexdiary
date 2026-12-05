"""The values a person starts with speak the language of the page, also when the account has no language of its own;
an account made by invitation chooses none (konten 1.2.0): it follows its browser, whose language it keeps for its
mails."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.models import Account

from .conftest import TAB, make_account, new_client


@pytest.mark.parametrize(
    ("headers", "first"),
    [
        ({"X-Nexdiary-Language": "de", "Accept-Language": "en-US,en;q=0.9"}, "Stimmung"),
        ({"Accept-Language": "de-DE,de;q=0.9,en;q=0.8"}, "Stimmung"),
        # A language nexdiary does not have is passed over for the next one it has.
        ({"Accept-Language": "it-IT,de;q=0.8"}, "Stimmung"),
        # French is built in (0.16.0); the starting values have German and English names only, so English.
        ({"Accept-Language": "fr-FR,de;q=0.8"}, "Mood"),
        ({"X-Nexdiary-Language": "en", "Accept-Language": "de-DE"}, "Mood"),
        ({"Accept-Language": "en-GB"}, "Mood"),
        ({}, "Mood"),
    ],
)
def test_the_starting_values_speak_the_language_of_the_page(headers: dict[str, str], first: str) -> None:
    person = make_account("lea")
    assert not person.language
    with new_client(person) as browser:
        browser.headers.update(headers)
        assert browser.get("/api/values").json()[0]["name"] == first


def test_an_account_from_an_invitation_chooses_no_language_and_keeps_its_browsers(
    client: TestClient, operator: Account
) -> None:
    link = client.post("/api/invites", json={"email": "", "days": 7}).json()
    token = link["link"].rsplit("/", 1)[-1]
    headers = {**TAB, "X-Nexdiary-Language": "de", "Accept-Language": "de-DE,de;q=0.9"}
    with TestClient(client.app, base_url="http://testserver", headers=headers) as fresh:
        made = fresh.post(f"/api/invite/{token}", json={"name": "mira", "password": "correct horse battery"})
        assert made.status_code == 200, made.text
        # Until konten 1.2.0 the page's language became the account's; now it stays "As the browser" (decided
        # 29.11.2026, the same in every app), and the browser's language is kept beside it for the mails.
        assert made.json()["language"] == ""
    with SessionLocal() as db:
        mira = db.query(Account).filter_by(name="mira").one()
        assert (mira.language, mira.browser_language) == ("", "de")
