"""What the other nex apps know about a day, over a connection made with a click (module verbinden, Runde 2 V19;
the place under "Deine Notizen" and the people confirmed, V33; words and size of the look back are a first
form, questions 10 and 11 in einst-fragen/nexdiary-module.md):

- ``GET /api/elsewhere/day?date=``: the events of the day from nextime (``calendars.read``) and the tasks done on it
  from nextasks (``tasks.read``), for the look back while writing the day up;
- ``GET /api/elsewhere/people?q=``: people from nexfolk (``people.read``, V29: nexfolk gives id, name and mail
  addresses), only id and name, for the people in an entry;
- ``GET /api/elsewhere/links``: where a person mentioned in an entry leads (V33, 26.11.2026): the contact in
  nexfolk at the address of the connection (``<address>/?k=<id>``, nexfolk's page of a contact), or nothing without a
  connection, when nexfolk ended it or its operator turned connections off; then the name stands as text.

Nothing of it is kept in nexdiary, nothing reaches the log; a partner that is not connected is simply not there
(``null``), one that does not answer says so (``problem``). Only the signed-in account's own connections are asked.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Query

from ..db import SessionLocal
from ..deps import Account
from ..services import diary
from ..services.verbinden_store import CONFIG, VerbindenStore
from ..vendor import nexverbinden
from ..vendor.nexverbinden import connect

router = APIRouter(prefix="/api/elsewhere", tags=["elsewhere"])

#: The most a list here holds.
EVENTS_MAX = 50
TASKS_MAX = 50
PEOPLE_MAX = 10
#: nextasks gives the tasks done since the day sorted by their place in the lists, not by when they were done: the
#: look back reads page after page (nextasks' most per page), up to this many, before it picks the day's.
TASKS_PAGE = 500
TASKS_PAGES = 5


def _ask(account_id: int, partner: str, path: str, params: dict[str, Any]) -> tuple[Any, str | None]:
    """The partner's answer and ``None``, or ``None`` and why not (``not_connected`` means: leave it out)."""
    with SessionLocal() as db:
        try:
            answer = nexverbinden.call(VerbindenStore(db), CONFIG, account_id, partner, "GET", path,
                                       datetime.now(UTC), params=params)
        except nexverbinden.Refused as refusal:
            return None, refusal.code
    if answer.status >= 300:
        return None, "refused"
    return answer.data, None


def _ask_pages(account_id: int, partner: str, path: str, params: dict[str, Any], key: str,
               pages: int) -> tuple[Any, str | None]:
    """As ``_ask``, following ``next_cursor`` up to ``pages`` pages; the rows under ``key`` of all of them. A page that
    fails fails the whole (the look back never shows a part as if it were all)."""
    rows: list[Any] = []
    cursor: str | None = None
    for _ in range(pages):
        data, problem = _ask(account_id, partner, path, {**params, "cursor": cursor} if cursor else params)
        if problem is not None:
            return None, problem
        found = data.get(key) if isinstance(data, dict) else None
        rows.extend(found if isinstance(found, list) else [])
        following = data.get("next_cursor") if isinstance(data, dict) else None
        if not isinstance(following, str) or not following:
            break
        cursor = following
    return {key: rows}, None


def _part(found: Any, problem: str | None, items: list[dict[str, Any]]) -> dict[str, Any] | None:
    if problem == "not_connected":
        return None
    if problem is not None:
        return {"problem": problem, "items": []}
    return {"problem": None, "items": items}


def _events(data: Any) -> list[dict[str, Any]]:
    rows = data.get("events") if isinstance(data, dict) else None
    out = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        out.append({"title": str(row.get("title") or "")[:200], "start": str(row.get("start") or "")[:40],
                    "end": str(row.get("end") or "")[:40], "all_day": bool(row.get("all_day"))})
    return out[:EVENTS_MAX]


def _tasks(data: Any, day: str, zone: Any) -> list[dict[str, Any]]:
    rows = data.get("tasks") if isinstance(data, dict) else None
    out = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or not row.get("completed") or not row.get("completed_at"):
            continue
        try:
            done = datetime.fromisoformat(str(row["completed_at"])).astimezone(zone)
        except ValueError:
            continue
        if done.date().isoformat() == day:
            out.append({"title": str(row.get("title") or "")[:200], "at": done.strftime("%H:%M")})
    return out[:TASKS_MAX]


@router.get("/day", summary="The events of a day from nextime and the tasks done on it from nextasks (Entwurf)")
def day(account: Account, date: Annotated[str, Query(max_length=10)]) -> dict[str, Any]:
    key = diary.check_date(account, date)
    zone = diary.zone_of(account)
    start = datetime.fromisoformat(key).replace(tzinfo=zone)
    # nextime reads [start, end) with days as midnight: the day is up to the next one (the same day twice is an empty
    # range, 422 ``invalid_range``, and the card said "unreachable" every time).
    following = (datetime.fromisoformat(key) + timedelta(days=1)).date().isoformat()
    events, problem = _ask(account.id, "nextime", "/api/v1/events", {"start": key, "end": following})
    tasks, trouble = _ask_pages(account.id, "nextasks", "/api/v1/tasks",
                                {"state": "completed", "updated_since": (start - timedelta(hours=1)).isoformat(),
                                 "limit": str(TASKS_PAGE)}, "tasks", TASKS_PAGES)
    with SessionLocal() as db:
        people = VerbindenStore(db).connection(account.id, "nexfolk") is not None
    return {
        "date": key,
        "nextime": _part(events, problem, _events(events) if problem is None else []),
        "nextasks": _part(tasks, trouble, _tasks(tasks, key, zone) if trouble is None else []),
        # Whether people can be looked up in nexfolk (``/people``).
        "nexfolk": people,
    }


@router.get("/people", summary="People from nexfolk by a part of their name, only the names (Entwurf)")
def people(account: Account, q: Annotated[str, Query(min_length=1, max_length=100)]) -> dict[str, Any]:
    found, problem = _ask(account.id, "nexfolk", "/api/v1/people", {"q": q, "limit": str(PEOPLE_MAX)})
    rows = found.get("people") if isinstance(found, dict) else found
    # Only ids a mention can hold (``diary.MENTION``): a person with another id could not be linked.
    names = [{"id": str(row["id"]), "name": " ".join(str(row["name"]).split())[:200]}
             for row in (rows if isinstance(rows, list) else [])
             if isinstance(row, dict) and str(row.get("name") or "").strip()
             and diary.MENTION_ID.fullmatch(str(row.get("id") or ""))]
    return {"nexfolk": _part(found, problem, names[:PEOPLE_MAX])}


#: Where nexfolk shows one contact (its list of all contacts with ``?k=<id>``, ``folk/ContactsPage.tsx``).
NEXFOLK_CONTACT = "/?k={id}"
#: States of a connection in which nexfolk is still there for the person; ``refused`` (ended in nexfolk, or the
#: account there rests) and ``off`` (nexfolk's operator turned connections off) are not.
_LINKED_STATES = ("connected", "unreachable", "resting")


@router.get("/links", summary="Where a person mentioned in an entry leads: the contact in nexfolk, or nothing")
def links(account: Account) -> dict[str, Any]:
    with SessionLocal() as db:
        store = VerbindenStore(db)
        found = store.connection(account.id, "nexfolk") if connect.connections_on(store) else None
    base = found.partner_base.rstrip("/") if found is not None and found.state in _LINKED_STATES else ""
    linked = base.startswith(("https://", "http://"))
    return {"nexfolk": base + NEXFOLK_CONTACT if linked else None}
