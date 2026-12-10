"""Feelings (issue #9): one may be named on any note and one for the whole day, from nexdiary's own list in four fields
of energy and pleasantness. Sealed like notes; the AI gets them as words; the question of the day leans to the field of
the day; the app writes and reads them; a share shows them only with what it allows."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import date
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.config import get_settings
from app.models import Account
from app.services import ai, feelings, prompts

from .app1_helpers import phone
from .test_ai import DAY, Model, formulate, note, system_of
from .test_followups import ask, followup_material, model, ready, said  # noqa: F401 - the fixture
from .test_sharing import Family, family, share  # noqa: F401 - the fixture

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"


def feeling_note(client: TestClient, text: str, feeling: str | None, day: str = DAY) -> dict[str, Any]:
    body: dict[str, Any] = {"id": str(uuid.uuid4()), "text": text, "date": day}
    if feeling is not None:
        body["feeling"] = feeling
    answer = client.post("/api/notes", json=body)
    assert answer.status_code == 201, answer.text
    return dict(answer.json())


# --- The list -------------------------------------------------------------------------------------------------------


def test_the_list_has_four_fields_of_a_dozen_words_each_with_one_id_each() -> None:
    ids = [fid for words in feelings.WORDS.values() for fid, _, _ in words]
    assert list(feelings.WORDS) == list(feelings.QUADRANTS) and len(ids) == len(set(ids)) == 48
    assert all(len(words) == 12 for words in feelings.WORDS.values())
    assert all(len(fid) <= feelings.ID_MAX and fid.isascii() and fid == fid.lower() for fid in ids)
    assert set(feelings.LEANS) == set(feelings.QUADRANTS)
    assert set(feelings.LEANS.values()) <= {entry["id"] for entry in prompts.SETS}
    # French has a word for every feeling, each its own, and says it in French.
    assert list(feelings.FRENCH) == ids and len(set(feelings.FRENCH.values())) == len(ids)
    assert feelings.word("anxious", "fr") == feelings.word("anxious", "fr-CA") == "anxieux"


def test_the_interface_shows_the_same_list_in_its_own_words() -> None:
    """The order of the interface (``lib/feelings.json``) and its words in every language are this list; French says
    English until the words come."""
    order = json.loads((FRONTEND / "lib" / "feelings.json").read_text(encoding="utf-8"))
    assert order == {quadrant: [fid for fid, _, _ in words] for quadrant, words in feelings.WORDS.items()}
    for language in ("de", "en", "fr"):
        texts = json.loads((FRONTEND / "i18n" / f"{language}.json").read_text(encoding="utf-8"))["feelings"]
        assert texts["words"] == {fid: feelings.word(fid, language) for fid in feelings.CATALOGUE}, language
        assert set(texts["fields"]) == set(feelings.QUADRANTS), language


def test_the_app_reads_the_list_from_the_test_sets() -> None:
    written = json.loads((Path(__file__).resolve().parents[2] / "docs" / "pruefsaetze" / "gefuehle.json")
                         .read_text(encoding="utf-8"))
    assert written["quadrants"] == feelings.catalogue_view()["quadrants"]
    assert written["leans"] == feelings.LEANS


# --- A note and a day -------------------------------------------------------------------------------------------------


def test_a_note_keeps_its_feeling_sealed_and_it_can_change_or_go(client: TestClient, account: Account) -> None:
    made = feeling_note(client, "Vortrag gehalten", "nervous")
    assert made["feeling"] == "nervous"
    plain = feeling_note(client, "Mittag", None)
    assert plain["feeling"] is None
    changed = client.put(f"/api/notes/{plain['id']}/feeling", json={"feeling": "relieved"})
    assert changed.status_code == 200 and changed.json()["feeling"] == "relieved"
    assert changed.json()["text"] == "Mittag"
    gone = client.put(f"/api/notes/{made['id']}/feeling", json={"feeling": None})
    assert gone.status_code == 200 and gone.json()["feeling"] is None
    assert [n["feeling"] for n in client.get("/api/notes", params={"date": DAY}).json()] == [None, "relieved"]
    # Nothing of it in the clear in the database.
    connection = sqlite3.connect(get_settings().database_path)
    try:
        raw = b"".join(bytes(row[0]) for row in connection.execute(
            "SELECT feeling_enc FROM notes WHERE feeling_enc IS NOT NULL"))
    finally:
        connection.close()
    assert raw and b"relieved" not in raw


def test_an_unknown_feeling_is_refused_and_a_locked_day_takes_none(client: TestClient, account: Account) -> None:
    answer = client.post("/api/notes", json={"id": str(uuid.uuid4()), "text": "x", "date": DAY, "feeling": "sparkly"})
    assert answer.status_code == 422 and answer.json()["detail"]["code"] == "feeling_unknown"
    made = feeling_note(client, "Abend", None)
    assert client.put(f"/api/notes/{made['id']}/feeling", json={"feeling": "Calm"}).status_code == 422
    assert client.put(f"/api/days/{DAY}", json={"title": "Fest", "text": "Zu."}).status_code == 200
    assert client.post(f"/api/days/{DAY}/lock").status_code == 200
    assert client.put(f"/api/notes/{made['id']}/feeling", json={"feeling": "calm"}).status_code == 409
    assert client.put(f"/api/days/{DAY}/feeling", json={"feeling": "calm"}).status_code == 409


def test_the_same_note_sent_twice_with_another_feeling_is_refused(client: TestClient, account: Account) -> None:
    body = {"id": str(uuid.uuid4()), "text": "einmal", "date": DAY, "feeling": "calm"}
    assert client.post("/api/notes", json=body).status_code == 201
    assert client.post("/api/notes", json=body).status_code == 200
    assert client.post("/api/notes", json={**body, "feeling": "angry"}).status_code == 409


def test_a_moved_note_takes_its_feeling_along(client: TestClient, account: Account) -> None:
    made = feeling_note(client, "nach Mitternacht", "tired", day="2026-10-05")
    moved = client.post(f"/api/notes/{made['id']}/move", json={"direction": "next"})
    assert moved.status_code == 200 and moved.json()["date"] == DAY and moved.json()["feeling"] == "tired"


def test_a_feeling_that_no_longer_opens_counts_as_none(client: TestClient, account: Account) -> None:
    """0.19.0 moves a note without sealing its feeling anew: the note stays readable, the feeling is none."""
    from app.services import diary, vault

    made = feeling_note(client, "verschoben", "calm")
    # Its feeling as it was sealed for the day before, the text sealed anew for this one.
    left = vault.seal_text(vault.dek_for(account.id), "calm", diary._note_aad(account.id, made["id"], "2026-10-05",
                                                                             "feeling"))
    connection = sqlite3.connect(get_settings().database_path)
    try:
        connection.execute("UPDATE notes SET feeling_enc = ? WHERE uid = ?", (left, made["id"]))
        connection.commit()
    finally:
        connection.close()
    [found] = client.get("/api/notes", params={"date": DAY}).json()
    assert found["unreadable"] is False and found["text"] == "verschoben" and found["feeling"] is None


def test_the_day_keeps_a_feeling_of_its_own_beside_its_page(client: TestClient, account: Account) -> None:
    answer = client.put(f"/api/days/{DAY}/feeling", json={"feeling": "content"})
    assert answer.status_code == 200 and answer.json()["feeling"] == "content"
    assert client.put(f"/api/days/{DAY}", json={"title": "Ruhig", "text": "Ein Tag."}).status_code == 200
    assert client.get(f"/api/days/{DAY}").json()["feeling"] == "content"
    assert client.put(f"/api/days/{DAY}/feeling", json={"feeling": None}).json()["feeling"] is None
    assert client.put(f"/api/days/{DAY}/feeling", json={"feeling": "nope"}).status_code == 422
    assert client.get("/api/feelings").json() == feelings.catalogue_view()


# --- The AI -----------------------------------------------------------------------------------------------------------


def _material(body: dict[str, Any], start: str, after: str) -> dict[str, Any]:
    user = next(message["content"] for message in body["messages"] if message["role"] == "user")
    lines = user.split("\n")
    user = "\n".join(lines[1:-1])
    assert user.startswith(start) and user.endswith(after)
    return dict(json.loads(user[len(start):-len(after)]))


def test_the_write_up_names_the_feelings_in_the_person_s_words(client: TestClient, account: Account,
                                                                model: Model) -> None:  # noqa: F811
    ready(client)
    feeling_note(client, "präsentation vor dem team", "nervous")
    feeling_note(client, "spaziergang", None)
    client.put(f"/api/days/{DAY}/feeling", json={"feeling": "relieved"})
    model.text = "Title: Geschafft\n\nIch war nervös."
    assert formulate(client).status_code == 200, model.body()
    body = model.body()
    document = _material(body, ai.MATERIAL + ai.FEELING_MATERIAL, ai.AFTER_NOTES)
    assert [entry.get("feeling") for entry in document["notes"]] == ["nervös", None]
    assert document["day_feeling"] == "erleichtert"
    assert "the page may say them" in json.dumps(body, ensure_ascii=False)


def test_without_a_feeling_the_write_up_goes_as_it_always_did(client: TestClient, account: Account,
                                                              model: Model) -> None:  # noqa: F811
    ready(client)
    note(client, "nur eine notiz")
    model.text = "Title: Tag\n\nEine Notiz."
    assert formulate(client).status_code == 200
    user = json.dumps(model.body(), ensure_ascii=False)
    assert "day_feeling" not in user and "feeling" not in user.replace("feelings", "")


def test_the_questions_first_may_ask_what_lay_behind_a_feeling(client: TestClient, account: Account,
                                                               model: Model) -> None:  # noqa: F811
    ready(client)
    made = feeling_note(client, "anruf von der schule", "anxious")
    said(model, [{"note": "n1", "question": "Was war mit der Schule?"}])
    answer = ask(client)
    assert answer.status_code == 200 and answer.json()["questions"][0]["note_id"] == made["id"]
    body = model.body()
    document = _material(body, ai.FOLLOWUP_MATERIAL + ai.FOLLOWUP_FEELING_MATERIAL, ai.FOLLOWUP_AFTER)
    assert document["notes"][0]["feeling"] == "ängstlich" and "day_feeling" not in document
    assert "or the person named that feeling for the note" in system_of(body)


# --- The question of the day ----------------------------------------------------------------------------------------


def test_the_question_of_the_day_leans_to_the_field_of_the_day(client: TestClient, account: Account) -> None:
    day = "2026-10-07"
    choice = {"on": True, "sets": ["schoen", "gefuehle", "wuensche", "dank"], "own": [], "day": None, "shift": 0}
    for lean in ("schoen", "gefuehle", "dank"):
        order = prompts.order_of_day(7, choice, date.fromisoformat(day), set(), lean)
        assert order[0].startswith(lean + "."), lean
        assert sorted(order) == sorted(prompts.order_of_day(7, choice, date.fromisoformat(day), set()))
    # A group that is off, or the Sunday group, leans nothing.
    assert prompts.order_of_day(7, {**choice, "sets": ["schoen"]}, date.fromisoformat(day), set(), "dank") == \
        prompts.order_of_day(7, {**choice, "sets": ["schoen"]}, date.fromisoformat(day), set())
    # Through the server: a day named heavy asks about feelings first; the day's own feeling wins over a note's.
    assert client.put("/api/me/language", json={"language": "de"}).status_code == 200
    feeling_note(client, "müde", "tired", day=DAY)
    first = client.get("/api/prompts/pool", params={"date": DAY})
    assert first.status_code == 200, first.text
    assert first.json()["questions"][0]["id"].startswith("gefuehle.")
    client.put(f"/api/days/{DAY}/feeling", json={"feeling": "grateful"})
    assert client.get("/api/prompts/pool", params={"date": DAY}).json()["questions"][0]["id"].startswith("dank.")


# --- The app ----------------------------------------------------------------------------------------------------------


def test_the_app_writes_and_reads_feelings_and_an_older_app_leaves_them_be(client: TestClient,
                                                                           account: Account) -> None:
    from .test_app1_write import DAY as APP_DAY
    from .test_app1_write import EARLIER, NOW, at, put_note, write

    assert client.put("/api/me/preferences", json={"timezone": "UTC"}).status_code == 200
    uid = str(uuid.uuid4())
    with phone(client) as device:
        assert "feelings" in device.get("/api/app/1/hello").json()["features"]
        assert device.get("/api/app/1/feelings").json() == feelings.catalogue_view()
        made = put_note(device, uid, "schnee", feeling="excited")
        assert made.status_code == 201 and made.json()["note"]["feeling"] == "excited"
        # Sent again without the field (an app before feelings): unchanged, the feeling stays.
        assert put_note(device, uid, "schnee").json()["outcome"] == "unchanged"
        base = made.json()["note"]["updated_at"]
        older = put_note(device, uid, "Schnee!", edited=NOW, base=base)
        assert older.json()["outcome"] == "saved" and older.json()["note"]["feeling"] == "excited"
        changed = put_note(device, uid, "Schnee!", edited=NOW, base=older.json()["note"]["updated_at"], feeling=None)
        assert changed.json()["outcome"] == "saved" and changed.json()["note"]["feeling"] is None
        assert put_note(device, str(uuid.uuid4()), "x", feeling="sparkly").status_code == 422
        day = write(device, -1, EARLIER, day=APP_DAY, feeling="calm")
        assert day["outcome"] == "saved" and day["day"]["page"]["feeling"] == "calm"
        # A page typed before the one that stands loses, its feeling of the day is laid on all the same.
        write(device, 0, NOW, day=APP_DAY, title="Neu", text="Vom Handy.")
        lost = write(device, 0, EARLIER, day=APP_DAY, title="Alt", text="Älter.", feeling="tired")
        assert lost["outcome"] == "lost" and lost["day"]["page"]["feeling"] == "tired"
    assert at(NOW)


# --- Sharing --------------------------------------------------------------------------------------------------------


def test_a_share_shows_the_feelings_only_with_what_it_allows(family: Family) -> None:  # noqa: F811
    jule = family.jule
    from .test_sharing import DAY as SHARED_DAY

    assert jule.put(f"/api/days/{SHARED_DAY}/feeling", json={"feeling": "proud"}).status_code == 200
    first = jule.get("/api/notes", params={"date": SHARED_DAY}).json()[0]
    assert jule.put(f"/api/notes/{first['id']}/feeling", json={"feeling": "lonely"}).status_code == 200
    share(family)
    plain = family.ben.get(family.path).text
    assert "proud" not in plain and "lonely" not in plain
    share(family, values=True)
    body = family.ben.get(family.path).json()
    assert body["feeling"] == "proud" and "lonely" not in json.dumps(body)
    share(family, notes=True)
    body = family.ben.get(family.path).json()
    assert "feeling" not in body and body["notes"][0]["feeling"] == "lonely"
