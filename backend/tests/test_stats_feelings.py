"""The feelings in the statistics: the four fields by week, the words named most, the main value on the days of each
field and the fields by the part of the day. Fixed days and a clock that stands still; through the route only the own
notes, with the hour in the person's time zone, and a note added for another day has no hour."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import clock
from app.services import feelings, stats

from .conftest import person

NOON = datetime(2026, 10, 6, 12, 0, tzinfo=UTC)
TODAY = date(2026, 10, 6)  # a Tuesday
MONDAY = date(2026, 10, 5)


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(clock, "now", lambda: NOON)
    yield


def d(offset: int) -> date:
    return TODAY - timedelta(days=offset)


def page(day: date, *, feeling: str | None = None, mood: int | None = None) -> stats.Page:
    return stats.Page(day=day, written=True, words=3, tags=(), values={"mood": mood} if mood else {}, by_ai=False,
                      title="", feeling=feeling)


def named(day: date, feeling: str, hour: int | None = 12) -> stats.Naming:
    return stats.Naming(day, feeling, hour)


def fields(**counts: int) -> dict[str, int]:
    return {quadrant: counts.get(quadrant, 0) for quadrant in feelings.QUADRANTS}


# --- The rules, with fixed days -------------------------------------------------------------------------------------


def test_every_naming_counts_in_the_week_it_belongs_to_and_the_oldest_week_is_52_back() -> None:
    oldest = MONDAY - timedelta(weeks=stats.FEELING_WEEKS - 1)
    pages = [page(TODAY, feeling="calm"), page(oldest, feeling="angry"), page(oldest - timedelta(days=1), feeling="sad")]
    namings = [named(MONDAY, "happy"), named(d(7), "tired"), named(d(1), "tired")]
    found = stats.feeling_stats(pages, namings, None, TODAY)

    weeks = found["weeks"]
    assert len(weeks) == stats.FEELING_WEEKS and weeks[0]["start"] == oldest.isoformat()
    # Monday is d(1): this week holds today's own feeling and both of Monday's.
    assert weeks[-1] == {"start": MONDAY.isoformat(),
                         "fields": fields(low_pleasant=1, high_pleasant=1, low_unpleasant=1)}
    assert weeks[-2]["fields"] == fields(low_unpleasant=1) and weeks[0]["fields"] == fields(high_unpleasant=1)
    # The day before the oldest week is out of the weeks, but still among all that was named.
    assert sum(sum(week["fields"].values()) for week in weeks) == 5 and found["total"] == 6
    assert found["quadrants"] == list(feelings.QUADRANTS)


def test_the_words_named_most_come_first_and_equal_ones_by_their_id() -> None:
    namings = [named(d(n), word) for n, word in enumerate(["tired", "calm", "tired", "happy", "calm", "angry", "sad",
                                                           "bored", "tired"])]
    top = stats.feeling_stats([], namings, None, TODAY)["top"]
    assert [(row["id"], row["count"]) for row in top] == [("tired", 3), ("calm", 2), ("angry", 1), ("bored", 1),
                                                          ("happy", 1)]
    assert top[0]["quadrant"] == "low_unpleasant" and len(top) == stats.TOP_FEELINGS


def test_the_main_value_per_field_waits_for_enough_days_and_a_day_counts_with_its_own_feeling_first() -> None:
    pages = [page(d(n), feeling="happy", mood=8) for n in range(5)]
    # These days have no feeling of their own: the one named last on a note counts.
    pages += [page(d(n), mood=4) for n in range(10, 14)]
    namings = [named(d(n), "calm", 9) for n in range(10, 14)] + [named(d(n), "angry", 20) for n in range(10, 14)]
    # A day of its own feeling ignores the notes, and a day without a rating is not counted.
    namings.append(named(d(0), "sad"))
    pages.append(page(d(20), feeling="tired"))
    rows = {row["quadrant"]: row for row in stats.feeling_stats(pages, namings, "mood", TODAY)["fields"]}
    assert rows["high_pleasant"] == {"quadrant": "high_pleasant", "n": 5, "mean": 8.0}
    assert rows["high_unpleasant"] == {"quadrant": "high_unpleasant", "n": 4, "mean": None}
    assert rows["low_pleasant"]["n"] == 0 and rows["low_unpleasant"]["n"] == 0
    assert stats.feeling_stats(pages, namings, None, TODAY)["fields"] == []


def test_the_parts_of_the_day_go_by_the_hour_and_a_note_without_one_is_left_out() -> None:
    assert [stats.daytime(hour) for hour in (0, 4, 5, 10, 11, 16, 17, 23)] == [
        "evening", "evening", "morning", "morning", "midday", "midday", "evening", "evening"]
    namings = [named(d(0), "happy", 7), named(d(0), "stressed", 13), named(d(1), "stressed", 14),
               named(d(1), "calm", 22), named(d(2), "sad", None)]
    times = stats.feeling_stats([page(d(0), feeling="tired")], namings, None, TODAY)["times"]
    assert times == {"morning": fields(high_pleasant=1), "midday": fields(high_unpleasant=2),
                     "evening": fields(low_pleasant=1)}


def test_nothing_named_gives_empty_weeks_and_lists() -> None:
    found = stats.feeling_stats([page(TODAY, mood=5)], [], "mood", TODAY)
    assert found["total"] == 0 and found["top"] == []
    assert all(week["fields"] == fields() for week in found["weeks"])
    assert [row["n"] for row in found["fields"]] == [0, 0, 0, 0]


# --- Through the route ----------------------------------------------------------------------------------------------


def note(client: TestClient, day: str, feeling: str, text: str = "Notiz") -> None:
    answer = client.post("/api/notes", json={"id": str(uuid.uuid4()), "text": text, "date": day, "feeling": feeling})
    assert answer.status_code == 201, answer.text


def get(client: TestClient) -> dict[str, Any]:
    answer = client.get("/api/stats")
    assert answer.status_code == 200, answer.text
    return dict(answer.json()["feelings"])


def test_the_route_counts_the_own_notes_and_day_with_the_hour_in_the_persons_time_zone() -> None:
    with person("gefuehle-a") as me, person("gefuehle-b") as other:
        # Noon in UTC is eight in the morning in New York.
        assert me.put("/api/me/preferences", json={"timezone": "America/New_York"}).status_code == 200
        today = TODAY.isoformat()
        note(me, today, "nervous", "Vortrag um acht")
        note(me, today, "nervous")
        # Added today for a day three days back: it counts, but its hour says nothing about that day.
        note(me, d(3).isoformat(), "grateful")
        assert me.put(f"/api/days/{today}/feeling", json={"feeling": "relieved"}).status_code == 200
        note(other, today, "angry")

        found = get(me)
        assert found["total"] == 4
        assert [(row["id"], row["count"]) for row in found["top"]] == [("nervous", 2), ("grateful", 1),
                                                                      ("relieved", 1)]
        # The note for Saturday counts in the week before.
        assert found["weeks"][-1]["fields"] == fields(high_unpleasant=2, low_pleasant=1)
        assert found["weeks"][-2]["fields"] == fields(low_pleasant=1)
        assert found["times"] == {"morning": fields(high_unpleasant=2), "midday": fields(), "evening": fields()}
        assert "Vortrag" not in str(found)
        assert get(other)["total"] == 1


def test_a_person_who_named_nothing_gets_the_feelings_empty() -> None:
    with person("gefuehle-c") as me:
        found = get(me)
        assert found["total"] == 0 and found["top"] == [] and len(found["weeks"]) == stats.FEELING_WEEKS
