"""People in an entry (V33, 26.11.2026): a tap on a person from nexfolk in the card "Aus deinen anderen Apps"
puts ``[name](nexfolk:<id>)`` into the text (the editor does that, ``frontend/src/editor/mention.ts``) and the name
among the day's tags. Here the server's side:

- the mention is part of the page and sealed with it like every other word;
- where nexdiary makes words of a page (the start of a page, words counted, the search, the book, the AI, programs),
  a mention is the name alone; a day shared with somebody else holds the name alone, never the id of a contact in the
  writer's nexfolk;
- ``GET /api/elsewhere/links`` says where a mention leads for the signed-in person: the contact in nexfolk at the
  address of the connection, or nothing (no connection, ended in nexfolk, connections off): then the name stands as
  text.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Account, Day
from app.services import book_text, diary
from app.services.verbinden_store import VerbindenStore
from app.vendor import nexverbinden
from tests.conftest import make_account, new_client

DAY = "2026-10-06"
CONTACT = "3f2a9c1e-7b4d-4e2a-9f00-1c2d3e4f5a6b"
MENTIONED = f"Mit [Mia Muster](nexfolk:{CONTACT}) am See."


def connect_nexfolk(account_id: int, base: str = "https://folk.example.com", state: str = "connected") -> None:
    now = datetime.now(UTC)
    with SessionLocal() as db:
        VerbindenStore(db).save(nexverbinden.Connection(
            id=uuid.uuid4().hex, account_id=account_id, partner="nexfolk", partner_base=base, partner_account="kim",
            uses=("people.read",), grants=(), areas_granted=None, areas_used=None, held="", issued_access_hash="",
            issued_refresh_hash="", issued_access_expires=now + timedelta(hours=1), created_at=now, state=state))
        db.commit()


# --- Where a mention leads ------------------------------------------------------------------------------------------


def test_a_mention_leads_to_the_contact_in_nexfolk_at_the_address_of_the_connection(client: TestClient,
                                                                                     account: Account) -> None:
    connect_nexfolk(account.id, "https://folk.example.com/")
    assert client.get("/api/elsewhere/links").json() == {"nexfolk": "https://folk.example.com/?k={id}"}
    # Only the signed-in person's own connection counts.
    other = make_account("lou")
    with new_client(other) as lou:
        assert lou.get("/api/elsewhere/links").json() == {"nexfolk": None}


def test_without_a_connection_the_name_stands_as_text(client: TestClient, account: Account) -> None:
    assert client.get("/api/elsewhere/links").json() == {"nexfolk": None}


def test_when_nexfolk_is_gone_the_name_stands_as_text(client: TestClient, account: Account) -> None:
    for state in ("refused", "off"):
        connect_nexfolk(account.id, state=state)
        assert client.get("/api/elsewhere/links").json() == {"nexfolk": None}, state
    # Not there for a moment, or resting after half a year: nexfolk is still the person's.
    for state in ("unreachable", "resting"):
        connect_nexfolk(account.id, state=state)
        assert client.get("/api/elsewhere/links").json()["nexfolk"] == "https://folk.example.com/?k={id}", state
    with SessionLocal() as db:
        VerbindenStore(db).set_setting("connections", False)
        db.commit()
    assert client.get("/api/elsewhere/links").json() == {"nexfolk": None}, "the operator turned connections off"
    assert TestClient(client.app).get("/api/elsewhere/links").status_code == 401


# --- The mention in the page ----------------------------------------------------------------------------------------


def test_the_mention_is_kept_as_written_and_sealed_with_the_page(client: TestClient, account: Account) -> None:
    made = client.put(f"/api/days/{DAY}", json={"text": MENTIONED, "tags": ["Mia Muster"]})
    assert made.status_code == 200, made.text
    page = client.get(f"/api/days/{DAY}").json()
    assert page["text"] == MENTIONED and page["tags"] == ["mia muster"]
    with SessionLocal() as db:
        sealed = db.scalar(select(Day.content_enc).where(Day.user_id == account.id, Day.date == DAY))
    assert sealed is not None
    for word in (CONTACT.encode(), b"nexfolk", b"Mia Muster"):
        assert word not in sealed, word


def test_where_nexdiary_makes_words_of_a_page_a_mention_is_the_name(client: TestClient, account: Account) -> None:
    assert diary.excerpt(MENTIONED) == "Mit Mia Muster am See."
    assert diary.words_in(MENTIONED) == 5
    assert diary.strip_images(MENTIONED, keep_caption=True) == "Mit Mia Muster am See."
    assert [block.text for block in book_text.blocks(MENTIONED)] == ["Mit Mia Muster am See."]
    # Not a mention: a picture, another address, an id a contact never has.
    for text in (f"![Mia](nexfolk:{CONTACT})", "[Mia](https://folk.example.com/?k=1)", "[Mia](nexfolk:a b)",
                 "[Mia](nexfolk:<x>)"):
        assert diary.plain_mentions(text) == text, text
    client.put("/api/me/preferences", json={"timezone": "UTC"})
    client.put(f"/api/days/{DAY}", json={"text": MENTIONED})
    hits = client.post("/api/search", json={"q": "muster"}).json()["results"]
    assert [hit["date"] for hit in hits] == [DAY] and "nexfolk" not in hits[0]["snippet"]
    assert client.post("/api/search", json={"q": CONTACT[:8]}).json()["results"] == [], "the id is not searched"


def test_a_shared_day_holds_the_name_never_the_contact(client: TestClient, account: Account) -> None:
    jule_row, ben_row = make_account("jule"), make_account("ben")
    with new_client(jule_row) as jule, new_client(ben_row) as ben:
        for person in (jule, ben):
            person.put("/api/me/preferences", json={"timezone": "UTC"})
        assert jule.put(f"/api/days/{DAY}", json={"text": MENTIONED}).status_code == 200
        assert jule.put(f"/api/days/{DAY}/shares", json={"to": [ben_row.id], "with_values": False,
                                                          "with_notes": False}).status_code == 200
        seen = ben.get(f"/api/shared/{jule_row.id}/{DAY}")
        assert seen.status_code == 200
        assert seen.json()["text"] == "Mit Mia Muster am See."
        assert CONTACT not in seen.text and "nexfolk" not in seen.text
        # The writer keeps the mention.
        assert jule.get(f"/api/days/{DAY}").json()["text"] == MENTIONED
