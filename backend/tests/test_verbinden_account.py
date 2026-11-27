"""Who is signed in on the consent page of the other nex apps (the shared module verbinden 0.1.8, B1, V43): nexdiary's
``Store.account_card`` gives the shown name, the user name and the own picture at the very address nexdiary's pages load
it from (``avatarUrl`` in ``frontend/src/api/client.ts``), and no colour of a person (nexdiary keeps none)."""

from __future__ import annotations

from urllib.parse import quote

from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.models import Account
from app.services.verbinden_store import VerbindenStore

from .test_avatars import me, person, photo

#: ``encodeURIComponent`` of the browser, as ``avatarUrl`` puts the time of the picture into the address.
URI_COMPONENT = "-_.!~*'()"


def card(account_id: int) -> dict[str, object] | None:
    with SessionLocal() as db:
        return VerbindenStore(db).account_card(account_id)


def test_the_card_names_the_account_and_shows_its_own_picture_at_the_pages_address(client: TestClient,
                                                                                  account: object) -> None:
    kim = person("kim")
    number = int(me(kim)["id"])  # type: ignore[call-overload]
    with SessionLocal() as db:
        row = db.get(Account, number)
        assert row is not None
        row.display_name = "Kim Example"
        db.commit()
    assert card(number) == {"name": "Kim Example", "username": "kim", "picture": None, "color": None}
    with SessionLocal() as db:
        assert VerbindenStore(db).account_name(number) == "kim"

    stamp = kim.put("/api/auth/avatar", content=photo()).json()["avatar"]
    picture = card(number)["picture"]  # type: ignore[index]
    assert picture == f"/api/avatars/{number}?v={quote(stamp, safe=URI_COMPONENT)}"
    shown = kim.get(str(picture))
    assert shown.status_code == 200 and shown.headers["content-type"] == "image/webp"

    kim.delete("/api/auth/avatar")
    assert card(number)["picture"] is None  # type: ignore[index]
    assert card(999_999) is None
