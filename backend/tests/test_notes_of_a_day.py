"""Issue 13: the notes of any open day can go, one by one or all at once, and a note can go onto any day. The page of
the day, its draft, its own photos, attachments, ratings and feeling stay; a locked day neither gives nor takes; a note
of another person is out of reach."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from app import clock
from app.db import SessionLocal, engine
from app.models import Account, Note, Photo
from app.services import diary, vault

from .conftest import person
from .test_sharing import png
from .test_text_photos import picture

DAY = "2026-10-05"
BEFORE = "2026-10-01"


@pytest.fixture(autouse=True)
def seventh_of_october(monkeypatch: pytest.MonkeyPatch, client: TestClient, account: Account) -> Iterator[None]:
    monkeypatch.setattr(clock, "now", lambda: datetime(2026, 10, 7, 12, 0, tzinfo=UTC))
    assert client.put("/api/me/preferences", json={"timezone": "UTC"}).status_code == 200
    yield


def note(client: TestClient, text: str, day: str = DAY, **more: Any) -> str:
    answer = client.post("/api/notes", json={"id": str(uuid.uuid4()), "text": text, "date": day, **more})
    assert answer.status_code == 201, answer.text
    return str(answer.json()["id"])


def shot(client: TestClient, day: str = DAY, *, of_a_note: bool = True) -> str:
    answer = client.post("/api/photos", params={"upload_id": str(uuid.uuid4()), "date": day,
                                                **({"note": "true"} if of_a_note else {})}, content=png(120, 90, 60))
    assert answer.status_code == 201, answer.text
    return str(answer.json()["id"])


def there(client: TestClient, day: str = DAY) -> list[str]:
    return [item["id"] for item in client.get("/api/notes", params={"date": day}).json()]


def photos_of(client: TestClient, day: str = DAY) -> set[str]:
    return {item["id"] for item in client.get("/api/photos", params={"date": day}).json()}


def clear(client: TestClient, ids: list[str], day: str = DAY) -> Any:
    return client.post("/api/notes/delete", json={"date": day, "ids": ids})


def move(client: TestClient, uid: str, day: str) -> Any:
    return client.post(f"/api/notes/{uid}/move", json={"date": day})


def code(answer: Any) -> tuple[int, str]:
    return answer.status_code, answer.json()["detail"]["code"]


# --- Deleting -----------------------------------------------------------------------------------------------------------


def test_the_notes_of_a_day_go_and_everything_else_of_the_day_stays(client: TestClient, account: Account) -> None:
    value = client.get("/api/values").json()[0]["id"]
    named = "relieved"
    own = shot(client, of_a_note=False)
    came = shot(client)
    ids = [note(client, "Kastanien gesammelt", feeling=named), note(client, "", photo_id=came), note(client, "abends")]
    elsewhere = note(client, "ein anderer tag", BEFORE)
    assert client.put(f"/api/days/{DAY}", json={"title": "Montag", "text": "Ein langer Tag."}).status_code == 200
    assert client.put(f"/api/days/{DAY}/values", json={"values": {value: 7}}).status_code == 200
    assert client.put(f"/api/days/{DAY}/feeling", json={"feeling": named}).status_code == 200
    revision = client.get(f"/api/days/{DAY}").json()["revision"]
    assert client.put(f"/api/days/{DAY}/draft", json={"text": "noch mehr", "base_revision": revision}).status_code == 200
    page = client.get(f"/api/days/{DAY}").json()
    draft = client.get(f"/api/days/{DAY}/draft").json()

    answer = clear(client, ids)
    assert answer.status_code == 200 and set(answer.json()["deleted"]) == set(ids)
    assert there(client) == [] and there(client, BEFORE) == [elsewhere]
    assert client.get(f"/api/days/{DAY}").json() == page
    assert client.get(f"/api/days/{DAY}/draft").json() == draft
    # The photo that came with a note went with it, as when that note is deleted alone; the day's own stays.
    assert photos_of(client) == {own}
    assert client.get(f"/api/photos/{came}/preview").status_code == 404
    assert client.post("/api/search", json={"q": "Kastanien"}).json()["results"] == []


def test_only_the_notes_named_go_and_only_of_that_day(client: TestClient, account: Account) -> None:
    asked = note(client, "stand in der frage")
    late = note(client, "kam eben vom handy dazu")
    other_day = note(client, "vom ersten", BEFORE)
    gone = str(uuid.uuid4())
    assert clear(client, [asked.upper(), asked, other_day, gone]).json() == {"deleted": [asked]}
    assert there(client) == [late] and there(client, BEFORE) == [other_day]
    # Sent twice: nothing more happens.
    assert clear(client, [asked]).json() == {"deleted": []}
    assert client.post("/api/notes/delete", json={"date": DAY, "ids": []}).status_code == 422
    assert client.post("/api/notes/delete", json={"date": DAY}).status_code == 422
    assert code(clear(client, [late], "gestern")) == (422, "date_invalid")


def test_the_notes_of_another_person_are_out_of_reach(client: TestClient, account: Account) -> None:
    mine = note(client, "meins")
    with person("rita") as rita:
        rita.put("/api/me/preferences", json={"timezone": "UTC"})
        hers = note(rita, "ihres")
        assert clear(rita, [mine, hers]).json() == {"deleted": [hers]}
        assert code(move(rita, mine, BEFORE)) == (404, "not_found")
    assert there(client) == [mine] and there(client, BEFORE) == []


def test_a_locked_day_loses_no_note_and_takes_none(client: TestClient, account: Account) -> None:
    inside, outside = note(client, "im verschlossenen"), note(client, "daneben", BEFORE)
    assert client.put(f"/api/days/{DAY}", json={"title": "Montag", "text": "Ein Tag."}).status_code == 200
    assert client.post(f"/api/days/{DAY}/lock").status_code == 200
    assert code(clear(client, [inside])) == (409, "day_locked")
    assert code(move(client, inside, "2026-10-03")) == (409, "day_locked")
    assert code(move(client, inside, DAY)) == (409, "day_locked")
    assert code(move(client, outside, DAY)) == (409, "day_locked")
    assert there(client) == [inside] and there(client, BEFORE) == [outside]


def test_a_day_locked_in_the_last_moment_keeps_its_notes(client: TestClient, account: Account,
                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    """The early look finds the day open, the lock comes before the statement: the statement decides."""
    uid = note(client, "eben noch offen")
    assert client.put(f"/api/days/{DAY}", json={"title": "Montag", "text": "Ein Tag."}).status_code == 200
    real, calls = diary.ensure_open, []

    def first_open(db: Any, account_id: int, day: str) -> None:
        calls.append(day)
        if len(calls) > 1:
            return real(db, account_id, day)
        with SessionLocal() as other:
            diary.lock_day(other, account_id, vault.dek_for(account_id), day)

    monkeypatch.setattr(diary, "ensure_open", first_open)
    statements: list[str] = []

    def seen(*args: Any) -> None:
        statements.append(args[2])

    event.listen(engine, "before_cursor_execute", seen)
    try:
        assert code(clear(client, [uid])) == (409, "day_locked")
    finally:
        event.remove(engine, "before_cursor_execute", seen)
    # Asked in the statement itself; the trigger on the notes is a second fence behind it.
    assert any(line.startswith("DELETE FROM notes") and "locked_at" in line for line in statements)
    assert there(client) == [uid]


def test_a_photo_the_day_or_another_note_holds_stays(client: TestClient, account: Account) -> None:
    cover, in_text, in_draft, shared, loose = (shot(client) for _ in range(5))
    ids = [note(client, "", photo_id=photo) for photo in (cover, in_text, in_draft, shared, loose)]
    keeper = note(client, "zeigt es auch", photo_id=shared)
    assert client.put(f"/api/days/{DAY}", json={"text": f"Text {picture(in_text)}", "cover": f"photo:{cover}"}).status_code == 200
    # On a note again: marked as a note's once more, the page still holds it.
    ids.append(note(client, "noch einmal", photo_id=in_text))
    revision = client.get(f"/api/days/{DAY}").json()["revision"]
    draft = f"Neuer Text {picture(in_draft)}"
    assert client.put(f"/api/days/{DAY}/draft", json={"text": draft, "base_revision": revision}).status_code == 200
    assert len(clear(client, ids).json()["deleted"]) == 6
    assert there(client) == [keeper]
    assert photos_of(client) == {cover, in_text, in_draft, shared}


def test_a_photo_of_the_draft_stays_when_its_note_goes_alone_or_moves(client: TestClient, account: Account) -> None:
    first, second = shot(client), shot(client)
    one, two = note(client, "", photo_id=first), note(client, "", photo_id=second)
    text = f"{picture(first)}\n\n{picture(second)}"
    assert client.put(f"/api/days/{DAY}/draft", json={"text": text, "base_revision": -1}).status_code == 200
    assert client.delete(f"/api/notes/{one}").status_code == 204
    assert move(client, two, BEFORE).status_code == 200
    assert photos_of(client) == {first, second}
    # Saved afterwards, both pictures are still in the page.
    saved = client.put(f"/api/days/{DAY}", json={"title": "Montag", "text": text}).json()
    assert set(diary.text_photo_ids(saved["text"])) == {first, second}


# --- Moving -------------------------------------------------------------------------------------------------------------


def test_a_note_moves_onto_any_day_with_all_it_has(client: TestClient, account: Account) -> None:
    came = shot(client)
    uid = note(client, "bei mia", photo_id=came, prompt="Was war schön?", prompt_id="schoen.0")
    with SessionLocal() as db:
        made = db.scalar(select(Note.created_at).where(Note.uid == uid))
    moved = move(client, uid, BEFORE)
    assert moved.status_code == 200
    assert {key: moved.json()[key] for key in ("id", "date", "text", "photo_id", "prompt", "prompt_id")} == {
        "id": uid, "date": BEFORE, "text": "bei mia", "photo_id": came, "prompt": "Was war schön?",
        "prompt_id": "schoen.0"}
    assert there(client) == [] and there(client, BEFORE) == [uid]
    assert photos_of(client) == set() and photos_of(client, BEFORE) == {came}
    with SessionLocal() as db:
        assert db.scalar(select(Note.created_at).where(Note.uid == uid)) == made
        assert db.scalar(select(Photo.date).where(Photo.uid == came)) == BEFORE
    assert [hit["date"] for hit in client.post("/api/search", json={"q": "mia"}).json()["results"]] == [BEFORE]


def test_a_note_moves_only_where_one_may_be_written(client: TestClient, account: Account) -> None:
    uid = note(client, "wohin")
    # The same bounds as for a new note: tomorrow is the last day (a person may be a day ahead of the server).
    assert move(client, uid, "2026-10-08").status_code == 200
    assert code(move(client, uid, "2026-10-09")) == (422, "date_in_future")
    assert code(move(client, uid, "1899-12-31")) == (422, "date_invalid")
    assert code(move(client, uid, "2026-02-30")) == (422, "date_invalid")
    assert move(client, uid, "2026-10-08").json()["updated_at"] == client.get(
        "/api/notes", params={"date": "2026-10-08"}).json()[0]["updated_at"], "its own day changes nothing"
    for body in ({}, {"direction": "next", "date": DAY}, {"date": None}, {"date": DAY, "to": DAY}):
        assert client.post(f"/api/notes/{uid}/move", json=body).status_code == 422, body
    assert there(client, "2026-10-08") == [uid]
