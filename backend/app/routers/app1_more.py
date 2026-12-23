"""The lean ways of the app under ``/api/app/1`` (contract ``vertrag-app1.md`` 7): the AI, the look back, the
statistics and the streak, the book of a year, time capsules, the family question, the days shared with the person,
the question of the day and the pictures of the people. Each one calls the very route of the web with the account of
the paired device: bodies, rules, limits and errors are the web's; only who asks comes from the device's key. Sharing an
own day is the module teilen a second time, under ``/api/app/1/sharing``.
"""

from __future__ import annotations

from datetime import date as Day
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import Field

from ..deps import DbSession
from ..services import capsules, diary, feelings, prompts, streaks, vault
from . import ai as ai_routes
from . import avatars as avatar_routes
from . import book as book_routes
from . import capsules as capsule_routes
from . import family as family_routes
from . import review as review_routes
from . import sharing as sharing_routes
from . import stats as stats_routes
from .app1 import Shape, account_of
from .geraete import Device
from .prompts import language

router = APIRouter(prefix="/api/app/1", tags=["app"])


# --- AI ---------------------------------------------------------------------------------------------------------------


class AiOut(Shape):
    provider: str
    to: str
    model: str
    mine: bool
    allowed: bool
    auto_allowed: bool
    #: How many questions "ask me first" may bring (0 to 5); 0: no such button.
    followups: int
    available: bool


class FormulatedOut(Shape):
    title: str
    text: str
    length: str


class FollowupOut(Shape):
    question: str
    #: The note the question is about, and when it was written.
    note_id: str
    at: str


class QuestionsOut(Shape):
    questions: list[FollowupOut]


@router.get("/ai", response_model=AiOut, summary="Whether the AI can write a day up for this person, and where to")
def ai_state(caller: Device, db: DbSession) -> dict[str, Any]:
    return ai_routes.state(account_of(db, caller), db)


@router.post("/ai/formulate", response_model=FormulatedOut, summary="A suggestion for the page of a day, never kept")
def formulate(payload: ai_routes.FormulateIn, caller: Device, request: Request, db: DbSession) -> dict[str, str]:
    """The AI reads the notes on the server: the app sends the waiting notes of the day first."""
    return ai_routes.formulate(payload, account_of(db, caller), db, request)


@router.post("/ai/followups", response_model=QuestionsOut, summary="Up to two questions on the notes")
def followups(payload: ai_routes.FollowupsIn, caller: Device, request: Request, db: DbSession) -> dict[str, Any]:
    return ai_routes.followups(payload, request, account_of(db, caller), db)


# --- Looking back, statistics, the streak -----------------------------------------------------------------------------


class TeaserOut(Shape):
    teaser: dict[str, Any] | None


class PeriodOut(Shape):
    kind: str
    start: str
    end: str
    days: list[dict[str, Any]]
    written: int
    total: int


class SummaryOut(Shape):
    text: str


class StatsOut(Shape):
    today: str
    pages: int
    tiles: dict[str, Any]
    calendar: Any
    series: Any
    weekdays: Any
    tags: Any
    extremes: Any
    #: Since 0.22.0 (``hello.features`` names ``feeling_stats``): the fields by week, the feelings named most, the
    #: main value per field and the fields by the part of the day.
    feelings: Any = None


class StreakOut(Shape):
    unit: str
    goal: int
    current: int
    longest: int
    today_done: bool
    shields: int


@router.get("/review/teaser", response_model=TeaserOut, summary="Last week or last month, when there is something")
def teaser(caller: Device, db: DbSession) -> dict[str, Any]:
    return review_routes.teaser(account_of(db, caller), db)


@router.get("/review/{kind}", response_model=PeriodOut, summary="A week or a month of the own pages")
def period(kind: Literal["week", "month"], caller: Device, db: DbSession,
           start: Annotated[str, Query(max_length=10)] = "") -> dict[str, Any]:
    return review_routes.period(kind, account_of(db, caller), db, start)


@router.post("/review/{kind}/summary", response_model=SummaryOut, summary="The period in a few sentences, by the AI")
def summary(kind: Literal["week", "month"], payload: review_routes.SummaryIn, caller: Device, request: Request,
            db: DbSession) -> dict[str, str]:
    return review_routes.summary(kind, payload, request, account_of(db, caller), db)


@router.get("/stats", response_model=StatsOut, summary="The statistics of the own days")
def stats(caller: Device, request: Request, db: DbSession) -> dict[str, Any]:
    return stats_routes.get_stats(request, account_of(db, caller), db)


@router.get("/streak", response_model=StreakOut, summary="The streak, the shields and the week towards the goal")
def streak(caller: Device, db: DbSession) -> dict[str, Any]:
    account = account_of(db, caller)
    return streaks.state(db, account.id, vault.dek_for(account.id), diary.today_of(account),
                         streaks.goal_of(account.profile))


# --- The book of a year -----------------------------------------------------------------------------------------------


class BookOut(Shape):
    id: str
    year: int
    state: str


@router.post("/book", status_code=202, response_model=BookOut, summary="Start setting the book of a year")
def book_start(payload: book_routes.BookIn, caller: Device, request: Request, db: DbSession) -> dict[str, Any]:
    return book_routes.start(payload, request, account_of(db, caller), db)


@router.get("/book/{job_id}", response_model=BookOut, summary="How far the own book is")
def book_status(job_id: str, caller: Device, db: DbSession) -> dict[str, Any]:
    return book_routes.status(job_id, account_of(db, caller))


@router.get("/book/{job_id}/pdf", response_model=None, summary="The finished book as a PDF, once")
def book_pdf(job_id: str, caller: Device, db: DbSession) -> StreamingResponse:
    return book_routes.pdf(job_id, account_of(db, caller))


@router.delete("/book/{job_id}", status_code=204, response_model=None, summary="Give up the own book")
def book_discard(job_id: str, caller: Device, db: DbSession) -> Response:
    return book_routes.discard(job_id, account_of(db, caller))


# --- Time capsules ----------------------------------------------------------------------------------------------------


class CapsuleAppIn(capsule_routes.CapsuleIn):
    #: The day the app wrote it, when it moves its own capsules to the server (not after today).
    written_on: str | None = Field(default=None, max_length=10)


class CapsulesOut(Shape):
    today: str
    for_me: list[dict[str, Any]]
    from_me: list[dict[str, Any]]
    new: int


class CapsuleOut(Shape):
    id: str
    opens_on: str
    written_on: str


class CapsulePhotoOut(Shape):
    id: str


@router.get("/capsules", response_model=CapsulesOut, summary="The time capsules for me and the ones I sent")
def capsule_lists(caller: Device, db: DbSession) -> dict[str, Any]:
    return capsule_routes.lists(account_of(db, caller), db)


@router.post("/capsules", response_model=CapsuleOut, summary="Close a new time capsule; the same id twice keeps one")
def capsule_create(payload: CapsuleAppIn, response: Response, caller: Device, db: DbSession) -> dict[str, Any]:
    account = account_of(db, caller)
    from ..services import brakes

    brakes.take("capsule", account.id)
    capsule, new = capsules.create(db, account, payload.id.lower(), payload.to, payload.opens_on, payload.title,
                                   payload.text, payload.photos, written_on=payload.written_on, by_id=True)
    response.status_code = 201 if new else 200
    return capsule


@router.post("/capsules/photos", response_model=CapsulePhotoOut, summary="A photo for a capsule not closed yet")
async def capsule_upload(request: Request, response: Response, caller: Device, db: DbSession,
                         upload_id: Annotated[str, Query(max_length=36)]) -> dict[str, Any]:
    return await capsule_routes.upload(request, response, account_of(db, caller), db, upload_id)


@router.delete("/capsules/photos/{photo_id}", status_code=204, summary="A photo chosen for a capsule, not wanted")
def capsule_drop_upload(photo_id: str, caller: Device, db: DbSession) -> None:
    capsule_routes.drop_upload(photo_id, account_of(db, caller), db)


@router.get("/capsules/{capsule_id}", response_model=CapsuleOut, summary="One time capsule, as far as I may see it")
def capsule_one(capsule_id: str, caller: Device, db: DbSession) -> dict[str, Any]:
    return capsule_routes.one(capsule_id, account_of(db, caller), db)


@router.put("/capsules/{capsule_id}", response_model=CapsuleOut, summary="Change a capsule I sent, before it opened")
def capsule_change(capsule_id: str, payload: capsule_routes.CapsuleChangeIn, caller: Device,
                   db: DbSession) -> dict[str, Any]:
    return capsule_routes.change(capsule_id, payload, account_of(db, caller), db)


@router.delete("/capsules/{capsule_id}", status_code=204, summary="Take a time capsule back, before it opened")
def capsule_withdraw(capsule_id: str, caller: Device, db: DbSession) -> None:
    capsule_routes.withdraw(capsule_id, account_of(db, caller), db)


@router.post("/capsules/{capsule_id}/read", status_code=204, summary="Mark a time capsule for me as read")
def capsule_read(capsule_id: str, caller: Device, db: DbSession) -> None:
    capsule_routes.read(capsule_id, account_of(db, caller), db)


@router.get("/capsules/{capsule_id}/photos/{photo_id}", response_model=None, summary="A photo of a time capsule")
def capsule_photo(capsule_id: str, photo_id: str, caller: Device, db: DbSession) -> Response:
    return capsule_routes.photo(capsule_id, photo_id, account_of(db, caller), db)


@router.get("/capsules/{capsule_id}/photos/{photo_id}/preview", response_model=None,
            summary="The smaller copy of a photo of a time capsule")
def capsule_preview(capsule_id: str, photo_id: str, caller: Device, db: DbSession) -> Response:
    return capsule_routes.preview(capsule_id, photo_id, account_of(db, caller), db)


# --- The family question ----------------------------------------------------------------------------------------------


class FamilyOut(Shape):
    date: str
    question: dict[str, Any]
    people: list[dict[str, Any]]
    mine: dict[str, Any] | None
    answers: list[dict[str, Any]] | None


@router.get("/family", response_model=FamilyOut, summary="The family question of today and the answers after the own")
def family_today(caller: Device, request: Request, db: DbSession) -> dict[str, Any]:
    return family_routes.today(request, account_of(db, caller), db)


@router.get("/family/day/{date}", response_model=FamilyOut | None,
            summary="The family question of a date with its answers, for a person who answered then")
def family_day(date: str, caller: Device, request: Request, db: DbSession) -> dict[str, Any] | None:
    return family_routes.of_date(date, request, account_of(db, caller), db)


@router.put("/family/answer", response_model=FamilyOut, summary="Answer today's family question; it is final")
def family_answer(payload: family_routes.AnswerIn, caller: Device, request: Request, db: DbSession) -> dict[str, Any]:
    return family_routes.put_answer(payload, request, account_of(db, caller), db)


# --- Days shared with me ----------------------------------------------------------------------------------------------


class SharedEntry(Shape):
    date: str
    title: str
    new: bool


class SharedDayOut(Shape):
    date: str
    title: str
    text: str
    photos: list[dict[str, Any]]
    with_values: bool
    with_notes: bool


class HeartOut(Shape):
    heart: Any


@router.get("/shared", response_model=list[SharedEntry], summary="The days others shared with me, newest first")
def shared(caller: Device, db: DbSession) -> list[dict[str, Any]]:
    return sharing_routes.shared_with_me(account_of(db, caller), db)


@router.get("/shared/{owner}/{date}", response_model=SharedDayOut, summary="A day shared with me, read only")
def shared_day(owner: str, date: str, caller: Device, db: DbSession) -> dict[str, Any]:
    return sharing_routes.shared_day(owner, date, account_of(db, caller), db)


@router.post("/shared/{owner}/{date}/seen", status_code=204, summary="A day shared with me was opened")
def shared_seen(owner: str, date: str, caller: Device, db: DbSession) -> None:
    sharing_routes.shared_seen(owner, date, account_of(db, caller), db)


@router.put("/shared/{owner}/{date}/heart", response_model=HeartOut, summary="Send a heart for a day shared with me")
def heart(owner: str, date: str, caller: Device, db: DbSession) -> dict[str, Any]:
    return sharing_routes.heart(owner, date, account_of(db, caller), db)


@router.delete("/shared/{owner}/{date}/heart", response_model=HeartOut, summary="Take the heart back")
def unheart(owner: str, date: str, caller: Device, db: DbSession) -> dict[str, Any]:
    return sharing_routes.unheart(owner, date, account_of(db, caller), db)


@router.get("/shared/{owner}/{date}/photos/{photo_id}", response_model=None, summary="A photo of a day shared with me")
def shared_photo(owner: str, date: str, photo_id: str, caller: Device, db: DbSession) -> Response:
    return sharing_routes.shared_photo(owner, date, photo_id, account_of(db, caller), db)


@router.get("/shared/{owner}/{date}/photos/{photo_id}/preview", response_model=None,
            summary="The smaller copy of a photo of a day shared with me")
def shared_preview(owner: str, date: str, photo_id: str, caller: Device, db: DbSession) -> Response:
    return sharing_routes.shared_preview(owner, date, photo_id, account_of(db, caller), db)


# --- The question of the day, pictures of people ----------------------------------------------------------------------


class QuestionOut(Shape):
    question: dict[str, Any] | None
    pool: list[dict[str, Any]]


@router.get("/question", response_model=QuestionOut, summary="The question of a day and the questions to insert")
def question(caller: Device, request: Request, db: DbSession,
             date: Annotated[str, Query(max_length=10)]) -> dict[str, Any]:
    account = account_of(db, caller)
    day = Day.fromisoformat(diary.check_date(account, date))
    dek = vault.dek_for(account.id)
    words = language(account, request)
    return {"question": prompts.question_of_day(db, account.id, dek, day, words),
            "pool": prompts.pool(db, account.id, dek, day, words)}


class FeelingWord(Shape):
    id: str
    de: str
    en: str
    # ``fr`` comes along once the French words are given.


class FeelingField(Shape):
    id: str
    words: list[FeelingWord]


class FeelingsOut(Shape):
    quadrants: list[FeelingField]


@router.get("/feelings", response_model=FeelingsOut, summary="The feelings one may name, by their four fields")
def feeling_list(caller: Device) -> dict[str, Any]:
    """The same list the app carries (``docs/pruefsaetze/gefuehle.json``): ids are kept, the words are shown."""
    return feelings.catalogue_view()


@router.get("/avatars/{account_id}", response_model=None, summary="A profile picture, for those who may see it")
def avatar(account_id: int, caller: Device, db: DbSession) -> Response:
    return avatar_routes.get_avatar(account_id, account_of(db, caller), db)


#: The addresses of this part of the surface (``tests/test_app1_contract.py`` takes them in); the module teilen's own
#: under ``/api/app/1/sharing`` are its contract's.
PROMISED = (
    "/api/app/1/ai",
    "/api/app/1/ai/formulate",
    "/api/app/1/ai/followups",
    "/api/app/1/review/teaser",
    "/api/app/1/review/{kind}",
    "/api/app/1/review/{kind}/summary",
    "/api/app/1/stats",
    "/api/app/1/streak",
    "/api/app/1/book",
    "/api/app/1/book/{job_id}",
    "/api/app/1/book/{job_id}/pdf",
    "/api/app/1/capsules",
    "/api/app/1/capsules/photos",
    "/api/app/1/capsules/photos/{photo_id}",
    "/api/app/1/capsules/{capsule_id}",
    "/api/app/1/capsules/{capsule_id}/read",
    "/api/app/1/capsules/{capsule_id}/photos/{photo_id}",
    "/api/app/1/capsules/{capsule_id}/photos/{photo_id}/preview",
    "/api/app/1/family",
    "/api/app/1/family/day/{date}",
    "/api/app/1/family/answer",
    "/api/app/1/shared",
    "/api/app/1/shared/{owner}/{date}",
    "/api/app/1/shared/{owner}/{date}/seen",
    "/api/app/1/shared/{owner}/{date}/heart",
    "/api/app/1/shared/{owner}/{date}/photos/{photo_id}",
    "/api/app/1/shared/{owner}/{date}/photos/{photo_id}/preview",
    "/api/app/1/question",
    "/api/app/1/feelings",
    "/api/app/1/avatars/{account_id}",
)
