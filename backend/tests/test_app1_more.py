"""The lean ways of the app (``/api/app/1``, contract 7): each calls the web's route with the device's account, so the
web's rules hold; these tests see that every way answers with its form and refuses what the web refuses."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.models import Account
from app.services import capsules, photos

from .app1_helpers import fixed, phone
from .conftest import make_account, new_client
from .test_sharing import png

DAY = "2026-12-02"


@pytest.fixture(autouse=True)
def december(monkeypatch: pytest.MonkeyPatch) -> None:
    fixed(monkeypatch)


@pytest.fixture
def mila(client: TestClient, account: Account) -> TestClient:
    assert client.put("/api/me/preferences", json={"timezone": "UTC"}).status_code == 200
    assert client.put(f"/api/days/{DAY}", json={"title": "Schnee", "text": "Heute lag Schnee."}).status_code == 200
    return client


def code(answer: Any) -> str:
    return str(answer.json()["detail"]["code"])


def test_the_ai_answers_like_the_web(mila: TestClient) -> None:
    with phone(mila) as device:
        state = device.get("/api/app/1/ai")
        assert state.status_code == 200 and state.json()["provider"] == "none" and state.json()["available"] is False
        refused = device.post("/api/app/1/ai/formulate", json={"date": DAY, "length": "short"})
        assert refused.status_code == 403
        assert device.post("/api/app/1/ai/followups", json={"date": DAY}).status_code == 403


def test_looking_back_statistics_and_the_streak(mila: TestClient) -> None:
    with phone(mila) as device:
        assert device.get("/api/app/1/review/teaser").status_code == 200
        week = device.get("/api/app/1/review/week", params={"start": "2026-11-30"})
        assert week.status_code == 404 and code(week) == "not_found", "a week that is not over"
        last = device.get("/api/app/1/review/week")
        assert last.status_code == 200 and last.json()["kind"] == "week"
        assert device.post("/api/app/1/review/week/summary", json={"start": last.json()["start"]}).status_code == 403
        stats = device.get("/api/app/1/stats")
        assert stats.status_code == 200 and stats.json()["pages"] == 1
        streak = device.get("/api/app/1/streak")
        assert streak.status_code == 200 and streak.json()["current"] == 1 and streak.json()["goal"] == 7


def test_the_book_of_a_year(mila: TestClient) -> None:
    with phone(mila) as device:
        empty = device.post("/api/app/1/book", json={"year": 2019})
        assert empty.status_code == 409 and code(empty) == "book_empty"
        assert device.get("/api/app/1/book/" + "0" * 32).status_code == 404


def test_time_capsules_and_moving_the_app_s_own(mila: TestClient, account: Account) -> None:
    with phone(mila) as device:
        assert device.get("/api/app/1/capsules").json()["for_me"] == []
        body = {"id": str(uuid.uuid4()), "to": [account.id], "opens_on": "2027-12-03", "title": "Für später",
                "text": "Hallo du."}
        made = device.post("/api/app/1/capsules", json=body)
        assert made.status_code == 201, made.text
        assert device.post("/api/app/1/capsules", json=body).status_code == 200
        assert device.get(f"/api/app/1/capsules/{made.json()['id']}").status_code == 200
        # Moving a capsule the app kept for its own person: the day it was written comes along, and one whose day
        # has come is open at once.
        moved = device.post("/api/app/1/capsules", json={**body, "id": str(uuid.uuid4()), "opens_on": "2026-11-01",
                                                        "written_on": "2025-11-01"})
        assert moved.status_code == 201, moved.text
        assert moved.json()["written_on"] == "2025-11-01"
        opened = device.get(f"/api/app/1/capsules/{moved.json()['id']}").json()
        assert opened["text"] == "Hallo du."
        later = device.post("/api/app/1/capsules", json={**body, "id": str(uuid.uuid4()), "written_on": "2026-12-09"})
        assert later.status_code == 422 and code(later) == "date_in_future"
        ben = make_account("ben")
        past = device.post("/api/app/1/capsules", json={**body, "id": str(uuid.uuid4()), "to": [ben.id],
                                                       "opens_on": "2026-11-01", "written_on": "2025-11-01"})
        assert past.status_code == 422 and code(past) == "capsule_date_past", "only to oneself"
        upload = device.post("/api/app/1/capsules/photos", params={"upload_id": str(uuid.uuid4())},
                             content=png((9, 9, 9)))
        assert upload.status_code == 201, upload.text
        assert device.delete(f"/api/app/1/capsules/photos/{upload.json()['id']}").status_code == 204


def test_a_capsule_sent_again_after_a_lost_answer_is_the_one_closed(mila: TestClient) -> None:
    """Contract 7.4: the same id of the same sender answers 200 with the capsule as it stands. The photos went from the
    uploads into the capsule, so the app's retry uploads them anew and names other ids: the capsule all the same."""
    ben = make_account("ben")
    with phone(mila) as device:
        upload_id = str(uuid.uuid4())
        first = device.post("/api/app/1/capsules/photos", params={"upload_id": upload_id}, content=png((9, 9, 9)))
        assert first.status_code == 201, first.text
        body = {"id": str(uuid.uuid4()), "to": [ben.id], "opens_on": "2027-12-03", "title": "Für Ben",
                "text": "Hallo Ben.", "photos": [first.json()["id"]]}
        made = device.post("/api/app/1/capsules", json=body)
        assert made.status_code == 201, made.text
        # The answer got lost: the app uploads its photo again (the upload was taken) and closes once more.
        again = device.post("/api/app/1/capsules/photos", params={"upload_id": upload_id}, content=png((9, 9, 9)))
        assert again.status_code == 201 and again.json()["id"] != first.json()["id"]
        retried = device.post("/api/app/1/capsules", json={**body, "photos": [again.json()["id"]]})
        assert retried.status_code == 200, retried.text
        assert retried.json()["id"] == made.json()["id"]
        # The id alone decides; what the request asks is not looked at again, the capsule stays as it is.
        other = device.post("/api/app/1/capsules", json={**body, "text": "Anders.", "photos": []})
        assert other.status_code == 200 and other.json()["id"] == made.json()["id"]
        stands = device.get(f"/api/app/1/capsules/{made.json()['id']}").json()
        assert stands["text"] == "Hallo Ben." and len(stands["photos"]) == 1
        assert len(device.get("/api/app/1/capsules").json()["from_me"]) == 1
        # Ben's own id is his own: the same UUID from another sender closes another capsule.
        with new_client(ben) as browser, phone(browser) as bens:
            his = bens.post("/api/app/1/capsules", json={**body, "to": [ben.id], "photos": []})
            assert his.status_code == 201 and his.json()["id"] != made.json()["id"]


def test_the_family_question_wants_the_person_to_have_joined(mila: TestClient) -> None:
    with phone(mila) as device:
        assert code(device.get("/api/app/1/family")) == "family_not_joined"
        assert device.put("/api/app/1/me", json={"family": True}).status_code == 200
        today = device.get("/api/app/1/family")
        assert today.status_code == 200 and today.json()["mine"] is None
        answered = device.put("/api/app/1/family/answer", json={"date": today.json()["date"], "text": "Gut.",
                                                                 "note_id": str(uuid.uuid4())})
        assert answered.status_code == 200, answered.text
        assert device.get(f"/api/app/1/family/day/{today.json()['date']}").json()["mine"]["text"] == "Gut."


def test_a_day_shared_with_the_person(mila: TestClient, account: Account) -> None:
    ben_row = make_account("ben")
    with new_client(ben_row) as ben:
        assert ben.put("/api/me/preferences", json={"timezone": "UTC"}).status_code == 200
        assert ben.put(f"/api/days/{DAY}", json={"title": "Bens Tag", "text": "See."}).status_code == 200
        photo = ben.post("/api/photos", params={"upload_id": str(uuid.uuid4()), "date": DAY},
                         content=png((1, 100, 200))).json()["id"]
        assert ben.put(f"/api/days/{DAY}/shares", json={"to": [account.id], "with_values": False,
                                                         "with_notes": False}).status_code == 200
    with phone(mila) as device:
        [entry] = device.get("/api/app/1/shared").json()
        assert entry["title"] == "Bens Tag" and entry["new"] is True
        day = device.get(f"/api/app/1/shared/{ben_row.id}/{DAY}")
        assert day.status_code == 200 and day.json()["text"] == "See."
        assert device.post(f"/api/app/1/shared/{ben_row.id}/{DAY}/seen").status_code == 204
        assert device.put(f"/api/app/1/shared/{ben_row.id}/{DAY}/heart").json()["heart"] is not None
        assert device.delete(f"/api/app/1/shared/{ben_row.id}/{DAY}/heart").json()["heart"] is None
        assert device.get(f"/api/app/1/shared/{ben_row.id}/{DAY}/photos/{photo}/preview").status_code == 200
        assert device.get(f"/api/app/1/shared/{ben_row.id}/2026-12-01").status_code == 404
        # The module teilen for the app: the people of the server, an own day shared through it.
        people = device.get("/api/app/1/sharing/people")
        assert people.status_code == 200, people.text
        shared = device.put(f"/api/app/1/sharing/day/{account.id}-{DAY}/people/{ben_row.id}", json={"level": "read"})
        assert shared.status_code == 200, shared.text
        assert mila.get("/api/app/1/sharing/people").status_code == 401


def test_the_question_of_the_day_and_pictures_of_people(mila: TestClient, account: Account) -> None:
    with phone(mila) as device:
        asked = device.get("/api/app/1/question", params={"date": "2026-12-03"})
        assert asked.status_code == 200 and asked.json()["question"]["id"] and asked.json()["pool"]
        assert device.get(f"/api/app/1/avatars/{account.id}").status_code == 404


def test_a_photo_of_the_app_may_be_as_large_as_one_of_the_web(mila: TestClient) -> None:
    """20 MB hold on every way a photo comes in; the app's ways stood at the 16 MB of an ordinary request."""
    large = png((9, 9, 9)) + b"\0" * (17 * 1024 * 1024)
    over = b"\0" * (20 * 1024 * 1024 + 1)
    with phone(mila) as device:
        ways = [
            lambda body: device.put(f"/api/app/1/photos/{uuid.uuid4().hex}",
                                    params={"date": DAY, "created_at": f"{DAY}T08:00:00Z"}, content=body),
            lambda body: device.post("/api/app/1/capsules/photos", params={"upload_id": str(uuid.uuid4())},
                                     content=body),
        ]
        for way in ways:
            taken = way(large)
            assert taken.status_code == 201, taken.text
            refused = way(over)
            assert refused.status_code == 413 and refused.json()["detail"]["max_mb"] == 20
        assert device.put("/api/app/1/days/" + DAY, content=large).status_code == 413, "only photos"


def test_closing_a_capsule_counts_as_writing_photos(
    mila: TestClient, account: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its photos are written before the rows that name them: until then the sweep of the media folder has to know."""
    seen: list[float | None] = []
    gather = capsules._gather

    def watched(*args: Any, **kwargs: Any) -> Any:
        seen.append(photos.oldest_writing())
        return gather(*args, **kwargs)

    monkeypatch.setattr(capsules, "_gather", watched)
    made = mila.post("/api/capsules", json={"id": str(uuid.uuid4()), "to": [account.id], "opens_on": "2027-12-03",
                                            "title": "Für später", "text": "Hallo du."})
    assert made.status_code == 201, made.text
    assert seen and seen[0] is not None
    assert photos.oldest_writing() is None
