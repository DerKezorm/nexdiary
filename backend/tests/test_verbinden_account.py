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


# --- An account gone for good ends its connections (verbinden SCHNITTSTELLE: ``nexverbinden.end_all``) -----------------


def connected(account_id: int, partner_base: str) -> str:
    """A connection of ``account_id`` with nextime as a consent leaves it; the refresh token nextime gave nexdiary."""
    import json
    from datetime import UTC, datetime, timedelta

    from app.vendor import nexverbinden

    now = datetime.now(UTC)
    with SessionLocal() as db:
        store = VerbindenStore(db)
        held = store.seal(json.dumps({"access": "nxtv_access", "refresh": "nxtv_refresh", "own": "https://diary.example.com",
                                      "expires": (now + timedelta(hours=1)).isoformat()}))
        store.save(nexverbinden.Connection(
            id="c-gone", account_id=account_id, partner="nextime", partner_base=partner_base, partner_account="kim",
            uses=("calendars.read",), grants=(), areas_granted=None, areas_used=None, held=held,
            issued_access_hash="a" * 64, issued_refresh_hash="b" * 64, issued_access_expires=now + timedelta(hours=1),
            created_at=now))
        db.commit()
    return "nxtv_refresh"


def gone_for_good(account_id: int) -> None:
    from datetime import UTC, datetime

    from tests.conftest import purge_now

    with SessionLocal() as db:
        row = db.get(Account, account_id)
        assert row is not None
        row.deleted_at = datetime.now(UTC)
        db.commit()
    purge_now(account_id)


def test_an_account_gone_for_good_tells_its_partners_the_end(client: TestClient, account: object,
                                                             monkeypatch: object) -> None:
    from app.models_verbinden import AppConnection, AppConnectionWaiting
    from app.vendor.nexverbinden import connect
    from tests.conftest import make_account

    kim = make_account("kim").id
    refresh = connected(kim, "https://calendar.example.com")
    asked: list[tuple[str, str, str, dict[str, str]]] = []

    def ask(config: object, store: object, base: str, method: str, path: str, **sent: object) -> object:
        asked.append((base, method, path, sent["form"]))  # type: ignore[arg-type]
        return None

    monkeypatch.setattr(connect, "_ask", ask)  # type: ignore[attr-defined]
    gone_for_good(kim)
    assert asked == [("https://calendar.example.com", "POST", f"{connect.PREFIX}/revoke",
                      {"token": refresh, "client_id": "https://diary.example.com"})]
    with SessionLocal() as db:
        assert db.query(AppConnection).count() == 0
        assert db.query(AppConnectionWaiting).count() == 0


def test_a_partner_out_of_reach_hears_the_end_later(client: TestClient, account: object) -> None:
    from app.models_verbinden import AppConnection, AppConnectionWaiting
    from tests.conftest import make_account

    kim = make_account("kim").id
    # In the own network, which the operator has not allowed: nextime is not reached, the revocation waits.
    connected(kim, "http://127.0.0.1:8080")
    gone_for_good(kim)
    with SessionLocal() as db:
        assert db.query(AppConnection).count() == 0
        waiting = db.query(AppConnectionWaiting).all()
        assert [(row.account_id, row.partner_base) for row in waiting] == [(kim, "http://127.0.0.1:8080")]
