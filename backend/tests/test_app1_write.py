"""What the app writes (``/api/app/1``, contract 5 and 6): every way may be sent again, and when an offline version
meets one saved elsewhere, the one saved last stands and the other becomes a note; on a locked day the app's version
becomes a note on that very day, while the web stays strict."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.models import Account
from app.services import app_write

from .app1_helpers import NOW, fixed, phone
from .conftest import make_account, new_client
from .test_sharing import png

DAY = "2026-12-02"
EARLIER = NOW - timedelta(hours=3)
LATER = NOW + timedelta(hours=1)


@pytest.fixture(autouse=True)
def december(monkeypatch: pytest.MonkeyPatch) -> None:
    fixed(monkeypatch)


@pytest.fixture
def mila(client: TestClient, account: Account) -> TestClient:
    assert client.put("/api/me/preferences", json={"timezone": "UTC"}).status_code == 200
    return client


def at(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


def write(device: TestClient, base: int, edited: datetime, day: str = DAY, **fields: Any) -> dict[str, Any]:
    answer = device.put(f"/api/app/1/days/{day}", json={"base_revision": base, "edited_at": at(edited), **fields})
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def notes_of(browser: TestClient, day: str = DAY) -> list[dict[str, Any]]:
    return list(browser.get("/api/notes", params={"date": day}).json())


# --- A page ------------------------------------------------------------------------------------------------------------


def test_a_new_page_is_saved_and_the_same_again_changes_nothing(mila: TestClient) -> None:
    with phone(mila) as device:
        first = write(device, -1, EARLIER, title="Schnee", text="Heute lag Schnee.", tags=["draußen"])
        assert first["outcome"] == "saved" and first["notes"] == []
        assert first["day"]["page"]["title"] == "Schnee" and first["day"]["page"]["revision"] == 0
        again = write(device, -1, EARLIER, title="Schnee", text="Heute lag Schnee.", tags=["draußen"])
        assert again["outcome"] == "unchanged" and again["day"]["page"]["revision"] == 0
    assert notes_of(mila) == []


def test_the_version_saved_last_wins_and_the_other_becomes_a_note(mila: TestClient,
                                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    with phone(mila) as device:
        write(device, -1, EARLIER, title="Morgens", text="Vom Handy.")
        fixed(monkeypatch, NOW - timedelta(hours=1))
        assert mila.put(f"/api/days/{DAY}", json={"title": "Abends", "text": "Vom Browser.",
                                                  "base_revision": 0}).status_code == 200
        fixed(monkeypatch, NOW)
        # The phone typed on revision 0 until noon, after the browser saved at 11: it wins.
        won = write(device, 0, NOW, title="Mittags", text="Wieder vom Handy.", tags=["neu"])
        assert won["outcome"] == "won" and won["day"]["page"]["title"] == "Mittags"
        assert won["day"]["page"]["revision"] == 2
        [kept] = won["notes"]
        assert kept["text"] == "Abends\n\nVom Browser."
        assert kept["prompt"] == "Other version of this page, saved on 3 December 2026, 11:00"
        assert write(device, 0, NOW, title="Mittags", text="Wieder vom Handy.", tags=["neu"])["outcome"] == "unchanged"
        # A version typed before the page that stands loses: it becomes a note, its ratings count all the same.
        value = device.get("/api/app/1/me").json() and mila.get("/api/values").json()[0]["id"]
        lost = write(device, 1, EARLIER, title="Alt", text="Offline geschrieben.", values={value: 6})
        assert lost["outcome"] == "lost" and lost["day"]["page"]["title"] == "Mittags"
        assert lost["day"]["page"]["values"] == {value: 6}
        assert lost["notes"][0]["text"] == "Alt\n\nOffline geschrieben.\n\n#neu"
        assert lost["notes"][0]["prompt"] == "Other version of this page, saved on 3 December 2026, 09:00"
        # Sent again after a lost answer: the same note, not a second one.
        again = write(device, 1, EARLIER, title="Alt", text="Offline geschrieben.", values={value: 6})
        assert again["outcome"] == "lost" and [note["id"] for note in again["notes"]] == [lost["notes"][0]["id"]]
    assert len(notes_of(mila)) == 2


def test_values_tags_and_cover_alone_never_conflict(mila: TestClient) -> None:
    value = mila.get("/api/values").json()[0]["id"]
    with phone(mila) as device:
        write(device, -1, EARLIER, title="Tag", text="Text.")
        assert mila.put(f"/api/days/{DAY}", json={"text": "Neu im Browser."}).status_code == 200
        rated = write(device, 0, EARLIER, values={value: 8}, tags=["ruhig"], cover="illu:wald.morgen.winter")
        assert rated["outcome"] == "saved" and rated["notes"] == []
        page = rated["day"]["page"]
        assert page["text"] == "Neu im Browser." and page["values"] == {value: 8} and page["tags"] == ["ruhig"]
        assert page["cover"] == "illu:wald.morgen.winter"


def test_a_locked_day_keeps_its_page_and_takes_the_app_s_version_as_a_note(mila: TestClient) -> None:
    with phone(mila) as device:
        write(device, -1, EARLIER, title="Fest", text="Geschlossen.")
        assert device.post(f"/api/app/1/days/{DAY}/lock").json()["page"]["locked"] is True
        locked = write(device, 0, NOW, title="Nachtrag", text="Noch etwas.")
        assert locked["outcome"] == "locked" and locked["day"]["page"]["text"] == "Geschlossen."
        assert locked["notes"][0]["date"] == DAY
        assert locked["notes"][0]["prompt"] == ("Other version of this page, saved on 3 December 2026, 12:00, the day "
                                                "was already locked")
        # The web stays strict.
        refused = mila.post("/api/notes", json={"id": str(uuid.uuid4()), "text": "nein", "date": DAY})
        assert refused.status_code == 409 and refused.json()["detail"]["code"] == "day_locked"
        assert device.delete(f"/api/app/1/days/{DAY}", params={"base_revision": 0}).status_code == 409


def test_a_page_deleted_elsewhere_stays_deleted(mila: TestClient) -> None:
    with phone(mila) as device:
        write(device, -1, EARLIER, title="Weg", text="Bald gelöscht.")
        assert mila.delete(f"/api/days/{DAY}").status_code == 204
        gone = write(device, 0, NOW, title="Weg", text="Offline weiter.")
        assert gone["outcome"] == "page_gone" and gone["day"]["page"] is None
        assert gone["notes"][0]["text"] == "Weg\n\nOffline weiter."


def test_a_long_version_is_kept_in_several_notes(mila: TestClient, account: Account) -> None:
    paragraph = "Wort " * 700
    text = "\n\n".join([paragraph.strip()] * 4)
    with phone(mila) as device:
        write(device, -1, EARLIER, title="Lang", text="kurz")
        lost = write(device, 5, EARLIER, title="Lang", text=text)
    assert lost["outcome"] == "lost" and len(lost["notes"]) == 4
    assert [note["prompt"][-5:] for note in lost["notes"]] == ["(1/4)", "(2/4)", "(3/4)", "(4/4)"]
    assert all(len(note["text"]) <= 5000 for note in lost["notes"])
    assert app_write.split("a" * 12001) == ["a" * 5000, "a" * 5000, "a" * 2001]


def test_a_photo_shown_only_by_the_version_that_gave_way_stays_a_photo_of_the_day(
        mila: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    with phone(mila) as device:
        photo = uuid.uuid4().hex
        made = device.put(f"/api/app/1/photos/{photo}", params={"date": DAY, "use": "text", "created_at": at(EARLIER)},
                          content=png((10, 120, 90)))
        assert made.status_code == 201 and made.json()["for_text"] is True
        write(device, -1, EARLIER, title="Bild", text=f"![](photo:{photo})")
        fixed(monkeypatch, NOW - timedelta(hours=1))
        assert mila.put(f"/api/days/{DAY}", json={"text": f"Im Browser ![](photo:{photo})"}).status_code == 200
        fixed(monkeypatch, NOW)
        won = write(device, 0, NOW, title="Bild", text="Ohne Bild.")
        assert won["outcome"] == "won" and f"photo:{photo}" in won["notes"][0]["text"]
        [kept] = [entry for entry in won["day"]["photos"] if entry["id"] == photo]
        assert kept["for_text"] is False


def test_writing_names_the_web_s_errors(mila: TestClient) -> None:
    with phone(mila) as device:
        unknown = device.put(f"/api/app/1/days/{DAY}", json={"base_revision": -1, "edited_at": at(NOW),
                                                               "values": {"a" * 24: 5}})
        assert unknown.status_code == 422 and unknown.json()["detail"]["code"] == "value_unknown"
        future = device.put("/api/app/1/days/2026-12-09", json={"base_revision": -1, "edited_at": at(NOW),
                                                                 "title": "x"})
        assert future.json()["detail"]["code"] == "date_in_future"
        assert device.put(f"/api/app/1/days/{DAY}", json={"title": "ohne Zeit"}).status_code == 422


def test_deleting_a_page_needs_the_revision_it_was_read_at(mila: TestClient) -> None:
    with phone(mila) as device:
        write(device, -1, EARLIER, title="Tag", text="Text.")
        assert mila.put(f"/api/days/{DAY}", json={"text": "Neuer."}).status_code == 200
        changed = device.delete(f"/api/app/1/days/{DAY}", params={"base_revision": 0})
        assert changed.status_code == 409 and changed.json()["detail"] == {
            "code": "day_changed", "message": "This day was changed meanwhile.", "revision": 1}
        assert device.delete(f"/api/app/1/days/{DAY}", params={"base_revision": 1}).status_code == 204
        assert device.delete(f"/api/app/1/days/{DAY}", params={"base_revision": 1}).status_code == 204
        assert device.get(f"/api/app/1/days/{DAY}/draft").json() is None
        assert device.put("/api/app/1/night", json={"choice": "today"}).json()["detail"]["code"] == "not_night"


def test_the_draft_and_the_night_answer_in_their_shapes(mila: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    with phone(mila) as device:
        assert mila.put(f"/api/days/{DAY}/draft", json={"text": "Entwurf.", "base_revision": -1}).status_code == 200
        kept = device.get(f"/api/app/1/days/{DAY}/draft").json()
        assert kept["text"] == "Entwurf." and kept["auto"] is False and kept["base_revision"] == -1
        fixed(monkeypatch, datetime(2026, 12, 3, 1, 30, tzinfo=UTC))
        night = device.put("/api/app/1/night", json={"choice": "yesterday"})
        assert night.status_code == 200 and night.json() == {
            "active": True, "today": "2026-12-03", "yesterday": DAY, "choice": "yesterday"}


# --- Notes -------------------------------------------------------------------------------------------------------------


def put_note(device: TestClient, uid: str, text: str, *, created: datetime = EARLIER, edited: datetime | None = None,
             base: str | None = None, day: str = DAY, **extra: Any) -> Any:
    return device.put(f"/api/app/1/notes/{uid}", json={"date": day, "text": text, "created_at": at(created),
                                                        "edited_at": at(edited or created), "base_updated_at": base,
                                                        **extra})


def test_a_note_is_made_under_the_app_s_id_and_kept_once(mila: TestClient) -> None:
    uid = str(uuid.uuid4())
    with phone(mila) as device:
        made = put_note(device, uid, "schnee!! kinder raus")
        assert made.status_code == 201 and made.json()["outcome"] == "saved"
        assert made.json()["note"]["created_at"] == EARLIER.isoformat()
        again = put_note(device, uid, "schnee!! kinder raus")
        assert again.status_code == 200 and again.json()["outcome"] == "unchanged"
        changed = put_note(device, uid, "Schnee! Die Kinder sind raus.", edited=NOW)
        assert changed.json()["outcome"] == "saved" and changed.json()["note"]["updated_at"] == NOW.isoformat()
        moved = put_note(device, uid, "Schnee! Die Kinder sind raus.", edited=NOW, base=NOW.isoformat(),
                         day="2026-12-01")
        assert moved.json()["outcome"] == "saved" and moved.json()["note"]["date"] == "2026-12-01"
        assert put_note(device, str(uuid.uuid4()), "  ").json()["detail"]["code"] == "note_empty"
        assert device.put("/api/app/1/notes/nicht-uuid", json={"date": DAY, "text": "x", "created_at": at(NOW),
                                                                "edited_at": at(NOW)}).json()["detail"]["code"] \
            == "note_id_invalid"


def test_two_versions_of_a_note_keep_both(mila: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    uid = str(uuid.uuid4())
    with phone(mila) as device:
        put_note(device, uid, "erste Fassung")
        fixed(monkeypatch, NOW - timedelta(hours=1))
        assert mila.put(f"/api/notes/{uid}", json={"text": "im Browser"}).status_code == 200
        fixed(monkeypatch, NOW)
        lost = put_note(device, uid, "offline am Morgen", edited=EARLIER).json()
        assert lost["outcome"] == "lost" and lost["note"]["text"] == "im Browser"
        assert lost["notes"][0]["text"] == "offline am Morgen"
        won = put_note(device, uid, "zuletzt am Handy", edited=NOW).json()
        assert won["outcome"] == "won" and won["note"]["text"] == "zuletzt am Handy"
        assert won["notes"][0]["text"] == "im Browser"
        assert won["notes"][0]["prompt"] == "Other version of this note, saved on 3 December 2026, 11:00"
    assert len(notes_of(mila)) == 3


def test_a_note_written_offline_before_the_lock_still_goes_onto_the_locked_day(mila: TestClient) -> None:
    with phone(mila) as device:
        write(device, -1, EARLIER, title="Fest", text="Geschlossen.")
        old = str(uuid.uuid4())
        put_note(device, old, "vorher")
        assert device.post(f"/api/app/1/days/{DAY}/lock").status_code == 200
        late = put_note(device, str(uuid.uuid4()), "offline vor dem Schloss", created=NOW - timedelta(minutes=5))
        assert late.status_code == 201 and late.json()["outcome"] == "locked"
        after = put_note(device, str(uuid.uuid4()), "nach dem Schloss", created=NOW)
        assert after.status_code == 409 and after.json()["detail"]["code"] == "day_locked"
        changed = put_note(device, old, "geändert", edited=NOW).json()
        assert changed["outcome"] == "locked" and changed["note"]["text"] == "vorher"
        assert changed["notes"][0]["text"] == "geändert"
        assert device.delete(f"/api/app/1/notes/{old}").status_code == 409


def test_deleting_a_note_changed_elsewhere_keeps_it(mila: TestClient) -> None:
    uid = str(uuid.uuid4())
    with phone(mila) as device:
        put_note(device, uid, "zu löschen")
        assert mila.put(f"/api/notes/{uid}", json={"text": "doch behalten"}).status_code == 200
        kept = device.delete(f"/api/app/1/notes/{uid}")
        assert kept.status_code == 409 and kept.json()["detail"]["note"]["text"] == "doch behalten"
        base = kept.json()["detail"]["note"]["updated_at"]
        assert device.delete(f"/api/app/1/notes/{uid}", params={"base_updated_at": base}).status_code == 204
        assert device.delete(f"/api/app/1/notes/{uid}", params={"base_updated_at": base}).status_code == 204
    assert notes_of(mila) == []


# --- Photos ------------------------------------------------------------------------------------------------------------


def test_a_photo_is_kept_under_the_app_s_id_once(mila: TestClient) -> None:
    photo = uuid.uuid4().hex
    with phone(mila) as device:
        params = {"date": DAY, "use": "note", "created_at": at(EARLIER)}
        made = device.put(f"/api/app/1/photos/{photo}", params=params, content=png((200, 40, 40)))
        assert made.status_code == 201 and made.json()["id"] == photo and made.json()["on_note"] is True
        # Sent again after a broken connection: the photo as it is, without reading the body.
        again = device.put(f"/api/app/1/photos/{photo}", params=params, content=b"")
        assert again.status_code == 200 and again.json() == made.json()
        picture = device.get(f"/api/app/1/photos/{photo}")
        assert picture.headers["content-type"] == "image/webp"
        assert picture.headers["cache-control"] == "private, max-age=31536000, immutable"
        assert device.get(f"/api/app/1/photos/{photo}/preview").status_code == 200
        with new_client(make_account("ben")) as ben, phone(ben) as other:
            taken = other.put(f"/api/app/1/photos/{photo}", params=params, content=png((1, 2, 3)))
            assert taken.status_code == 409 and taken.json()["detail"]["code"] == "photo_id_taken"
            assert other.get(f"/api/app/1/photos/{photo}").status_code == 404
        assert device.delete(f"/api/app/1/photos/{photo}").status_code == 204
        assert device.delete(f"/api/app/1/photos/{photo}").status_code == 204
        bad = device.put("/api/app/1/photos/xyz", params=params, content=png((1, 2, 3)))
        assert bad.json()["detail"]["code"] == "photo_id_invalid"


def test_a_photo_taken_offline_before_the_lock_still_goes_onto_the_locked_day(mila: TestClient) -> None:
    with phone(mila) as device:
        write(device, -1, EARLIER, title="Fest", text="Geschlossen.")
        device.post(f"/api/app/1/days/{DAY}/lock")
        before = device.put(f"/api/app/1/photos/{uuid.uuid4().hex}",
                            params={"date": DAY, "use": "note", "created_at": at(EARLIER)}, content=png((5, 5, 5)))
        assert before.status_code == 201
        after = device.put(f"/api/app/1/photos/{uuid.uuid4().hex}",
                           params={"date": DAY, "created_at": at(LATER)}, content=png((6, 6, 6)))
        assert after.status_code == 409 and after.json()["detail"]["code"] == "day_locked"


# --- Values, templates, writing prompts --------------------------------------------------------------------------------


def test_values_are_made_and_changed_under_the_app_s_id(mila: TestClient) -> None:
    uid = uuid.uuid4().hex[:24]
    with phone(mila) as device:
        made = device.put(f"/api/app/1/values/{uid}", json={"name": "Garten", "low": "trocken"})
        assert made.status_code == 201 and made.json()["name"] == "Garten"
        changed = device.put(f"/api/app/1/values/{uid}", json={"high": "grün"})
        assert changed.status_code == 200 and changed.json()["low"] == "trocken" and changed.json()["high"] == "grün"
        ids = [entry["id"] for entry in mila.get("/api/values").json()]
        assert ids[-1] == uid
        assert device.put("/api/app/1/values/order", json={"ids": ids[::-1]}).json()[0]["id"] == uid
        assert device.put("/api/app/1/values/order", json={"ids": ids[1:]}).json()["detail"]["code"] \
            == "order_mismatch"
        assert device.put("/api/app/1/values/zz", json={"name": "x"}).json()["detail"]["code"] == "value_id_invalid"
        assert device.delete(f"/api/app/1/values/{uid}").status_code == 204
        assert device.delete(f"/api/app/1/values/{uid}").status_code == 204


def test_templates_take_the_app_s_new_ids(mila: TestClient) -> None:
    body = {"templates": [{"id": "a1b2c3d4e5f6", "name": "Abend",
                           "sections": [{"heading": "Was war", "question": ""}]}],
            "default": "a1b2c3d4e5f6", "revision": -1}
    assert mila.put("/api/templates", json=body).json()["detail"]["code"] == "template_unknown"
    with phone(mila) as device:
        saved = device.put("/api/app/1/templates", json=body)
        assert saved.status_code == 200 and saved.json()["default"] == "a1b2c3d4e5f6"
        assert device.put("/api/app/1/templates", json=body).json()["detail"]["code"] == "templates_changed"


def test_writing_prompts_by_the_app_s_ids(mila: TestClient) -> None:
    with phone(mila) as device:
        own = device.put("/api/app/1/prompts/own/own.0123456789ab", json={"text": "Was hat dich gefreut?"})
        assert own.status_code == 200 and own.json()["own"] == [{"id": "own.0123456789ab",
                                                                 "text": "Was hat dich gefreut?"}]
        assert device.put("/api/app/1/prompts/own/own.0123456789ab",
                          json={"text": "Was hat dich gefreut?"}).json()["own"] == own.json()["own"]
        taken = device.put("/api/app/1/prompts/own/own.0123456789ab", json={"text": "Andere Worte"})
        assert taken.status_code == 409 and taken.json()["detail"]["code"] == "prompt_id_taken"
        shifted = device.put("/api/app/1/prompts/shift", json={"date": "2026-12-03", "shift": 2}).json()
        assert shifted["day"] == "2026-12-03" and shifted["shift"] == 2
        assert device.put("/api/app/1/prompts/sets/nope", json={"on": False}).json()["detail"]["code"] \
            == "prompt_set_unknown"
        assert device.put("/api/app/1/prompts", json={"on": False}).json()["on"] is False
        assert device.delete("/api/app/1/prompts/own/own.0123456789ab").json()["own"] == []
        assert device.delete("/api/app/1/prompts/own/own.0123456789ab").status_code == 200


def test_the_conflict_line_speaks_the_account_s_language(account: Account) -> None:
    account.language = "de"
    moment = datetime(2026, 12, 2, 21, 2, tzinfo=UTC)
    assert app_write.conflict_prompt(account, what="page", saved=moment).startswith(
        "Andere Fassung dieser Seite, gespeichert am 2. Dezember 2026, ")
    assert app_write.conflict_prompt(account, what="note", saved=moment, locked=True).endswith(
        ", der Tag war schon verschlossen")
