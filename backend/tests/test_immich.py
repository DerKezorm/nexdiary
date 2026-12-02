"""nexdiary's side of the shared module immich (``services/immich_store.py``, ``services/immich_days.py``, since
0.15.0). What the module does itself (the address and its checks against SSRF, the key and its rights, the dialog,
the states of the card) its contract tests hold (``tests/neximmich``); here what nexdiary adds and keeps:

- the move from nexdiary's own Immich of 0.14.0 (the list of hosts becomes the one address, the connection is sealed
  again in the module's form and keeps working, "Fotos des Tages vorschlagen" goes into the profile) (B31);
- taking a photo for a day, a note or the text, drawn anew without anything but its pixels, the same photo again the
  photo that stands, also one taken before the move; a RAW original from the large picture; a locked day loads
  nothing (B30);
- the photos of a day and what was uploaded lately, marked when taken, switched off in the profile (B32).
"""

from __future__ import annotations

import io
import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select

from app import clock
from app.db import SessionLocal
from app.models import Account, Day, ImmichLink, Photo, Setting, utcnow
from app.services import backups, immich_days, immich_store, settings_service, vault

from .conftest import make_account, new_client

sys.path.insert(0, str(Path(__file__).resolve().parent / "neximmich"))
from fake_immich import Asset, FakeImmich, made_key

DAY = "2026-11-21"
NOW = datetime(2026, 11, 21, 18, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def moment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock, "now", lambda: NOW)


@pytest.fixture
def fake() -> Iterator[FakeImmich]:
    found = FakeImmich()
    try:
        yield found
    finally:
        found.close()


def code(answer: Any) -> str:
    return str(answer.json()["detail"]["code"])


def jpeg_with_a_place(width: int = 60, height: int = 40) -> bytes:
    """A JPEG that carries a camera and a place, as a phone's photo does."""
    image = Image.new("RGB", (width, height), (90, 140, 60))
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"
    exif[0x8825] = {1: "N", 2: (52.0, 31.0, 12.0)}
    out = io.BytesIO()
    image.save(out, "JPEG", exif=exif)
    return out.getvalue()


def open_immich(operator: TestClient, fake: FakeImmich) -> None:
    answer = operator.put("/api/immich/admin", json={"allowed": True, "address": fake.address})
    assert answer.status_code == 200, answer.text


def connect(browser: TestClient, fake: FakeImmich, *assets: Asset, permissions: tuple[str, ...] | None = None) -> str:
    key = made_key()
    if permissions is None:
        fake.library(key, *assets)
    else:
        fake.library(key, *assets, permissions=permissions)
    answer = browser.put("/api/immich", json={"key": key})
    assert answer.status_code == 200 and answer.json()["state"] == "connected", answer.text
    return key


def take(browser: TestClient, asset: Asset, **target: Any) -> Any:
    return browser.post(f"/api/immich/assets/{asset.id}/take", json={"form": "original", "target": target})


def photo(taken: str = f"{DAY}T10:00:00+00:00", **more: Any) -> Asset:
    return Asset(taken=taken, original=jpeg_with_a_place(), mime="image/jpeg", name="IMG_0007.JPG", **more)


# --- Taking a photo (B30) -------------------------------------------------------------------------------------------


def test_a_photo_taken_is_drawn_anew_without_place_or_camera_and_kept_once(
        client: TestClient, operator: Account, fake: FakeImmich) -> None:
    open_immich(client, fake)
    shot = photo()
    connect(client, fake, shot)
    first = take(client, shot, date=DAY)
    assert first.status_code == 201, first.text
    kept = first.json()
    assert kept["source"] == "immich" and kept["date"] == DAY and not kept["on_note"] and not kept["for_text"]
    original = client.get(f"/api/photos/{kept['id']}")
    assert original.status_code == 200
    with Image.open(io.BytesIO(original.content)) as image:
        assert not image.getexif().get(0x8825) and not image.getexif().get(0x010F)
    # The same photo for the same day is the photo that stands; for a note it is a photo of its own.
    assert take(client, shot, date=DAY).json()["id"] == kept["id"]
    note = take(client, shot, date=DAY, note=True).json()
    assert note["id"] != kept["id"] and note["on_note"] is True
    with SessionLocal() as db:
        assert db.scalar(select(Photo.asset_id).where(Photo.uid == kept["id"])) != shot.id


def test_a_picture_for_the_text_stays_marked_until_it_is_chosen_on_purpose(
        client: TestClient, operator: Account, fake: FakeImmich) -> None:
    open_immich(client, fake)
    shot = photo()
    connect(client, fake, shot)
    text = take(client, shot, date=DAY, text=True).json()
    assert text["for_text"] is True
    assert take(client, shot, date=DAY, text=True).json() == text
    chosen = take(client, shot, date=DAY).json()
    assert chosen["id"] == text["id"] and chosen["for_text"] is False
    # Chosen first, then for the text: never marked.
    second = photo(f"{DAY}T11:00:00+00:00")
    fake.libraries[next(iter(fake.libraries))].append(second)
    assert take(client, second, date=DAY).json()["for_text"] is False
    assert take(client, second, date=DAY, text=True).json()["for_text"] is False
    refused = take(client, shot, date=DAY, text=True, note=True)
    assert refused.status_code == 422 and code(refused) == "invalid_input"


def test_a_photo_taken_before_the_move_is_found_again(client: TestClient, operator: Account,
                                                     fake: FakeImmich) -> None:
    """The keyed hash of before (``asset|day|purpose`` under the person's data key) is the one the store looks for."""
    open_immich(client, fake)
    shot = photo()
    connect(client, fake, shot)
    with SessionLocal() as db:
        dek = vault.dek_for(operator.id)
        key = immich_days.asset_key(dek, shot.id, DAY, "day")
    before = take(client, shot, date=DAY).json()
    with SessionLocal() as db:
        assert db.scalar(select(Photo.asset_id).where(Photo.uid == before["id"])) == key


def test_an_original_nexdiary_cannot_draw_comes_from_the_large_picture(
        client: TestClient, operator: Account, fake: FakeImmich) -> None:
    open_immich(client, fake)
    raw = Asset(taken=f"{DAY}T09:00:00+00:00", original=b"II*\x00" + b"\x00" * 400, mime="image/x-adobe-dng",
                name="DSC_0001.DNG")
    connect(client, fake, raw)
    kept = take(client, raw, date=DAY)
    assert kept.status_code == 201, kept.text
    assert (kept.json()["width"], kept.json()["height"]) == (64, 48)
    assert fake.calls(f"/api/assets/{raw.id}/original") == 1 and fake.calls(f"/api/assets/{raw.id}/thumbnail") == 1


def test_a_locked_day_or_a_day_too_far_ahead_loads_nothing(client: TestClient, operator: Account,
                                                          fake: FakeImmich) -> None:
    open_immich(client, fake)
    shot = photo()
    connect(client, fake, shot)
    with SessionLocal() as db:
        db.add(Day(user_id=operator.id, date=DAY, content_enc=b"-", locked_at=utcnow()))
        db.commit()
    locked = take(client, shot, date=DAY)
    assert locked.status_code == 409 and code(locked) == "day_locked"
    ahead = take(client, shot, date="2026-12-24")
    assert ahead.status_code == 422
    assert fake.calls("/original") == 0


def test_only_photos_and_a_larger_one_as_immich_s_large_picture(client: TestClient, operator: Account,
                                                               fake: FakeImmich) -> None:
    """immich 0.1.3, B37: an original larger than an upload may be is not loaded; the large picture Immich made of it
    comes instead, drawn and kept like any photo (nexdiary draws at 2560 px at most anyway), as before the move."""
    open_immich(client, fake)
    video = Asset(taken=f"{DAY}T08:00:00+00:00", type="VIDEO", original=b"\x00" * 64, mime="video/mp4")
    large = photo(size=30 * 1024 * 1024)
    connect(client, fake, video, large)
    state = client.get("/api/immich").json()
    assert state["picker"] == {"accepts": ["image"], "limit": 20 * 1024 * 1024, "forms": ["original"],
                               "albums": True, "people": False, "preview_over_limit": True}
    assert code(take(client, video, date=DAY)) == "immich_kind_refused"
    kept = take(client, large, date=DAY)
    assert kept.status_code == 201, kept.text
    assert (kept.json()["width"], kept.json()["height"]) == (64, 48) and kept.json()["source"] == "immich"
    assert fake.calls(f"/api/assets/{large.id}/original") == 0
    assert fake.calls(f"/api/assets/{large.id}/thumbnail") == 1
    # Taken again for the same day: the photo that stands, the same key as for an original.
    assert take(client, large, date=DAY).json()["id"] == kept.json()["id"]


# --- The photos of a day and what came lately (B32) -----------------------------------------------------------------


def test_the_photos_of_a_day_in_the_persons_zone_marked_when_taken(client: TestClient, operator: Account,
                                                                   fake: FakeImmich) -> None:
    open_immich(client, fake)
    client.put("/api/me/preferences", json={"timezone": "Europe/Berlin"})
    morning = photo(f"{DAY}T06:00:00+00:00")
    # 23:30 UTC of the day before is half past midnight of the day in Berlin; 23:30 UTC of the day is the next day.
    before = photo("2026-11-20T23:30:00+00:00")
    after = photo(f"{DAY}T23:30:00+00:00")
    video = Asset(taken=f"{DAY}T07:00:00+00:00", type="VIDEO", original=b"\x00" * 8, mime="video/mp4")
    connect(client, fake, morning, before, after, video)
    day = client.get("/api/immich/day", params={"date": DAY})
    assert day.status_code == 200, day.text
    assert [entry["id"] for entry in day.json()["photos"]] == [before.id, morning.id]
    assert all(entry["photo_id"] is None for entry in day.json()["photos"])
    kept = take(client, morning, date=DAY).json()
    marked = {entry["id"]: entry["photo_id"] for entry in client.get("/api/immich/day",
                                                                     params={"date": DAY}).json()["photos"]}
    assert marked == {before.id: None, morning.id: kept["id"]}


def test_a_photo_of_another_day_is_never_offered_even_when_immich_sends_it(client: TestClient, operator: Account,
                                                                          fake: FakeImmich) -> None:
    """An Immich that ignores the window of the day (an older one, a proxy in between): nexdiary checks the day in the
    person's zone itself."""
    open_immich(client, fake)
    client.put("/api/me/preferences", json={"timezone": "Europe/Berlin"})
    today, other = photo(f"{DAY}T10:00:00+00:00"), photo("2026-11-19T10:00:00+00:00")
    connect(client, fake, today, other)

    def everything(handler: Any, path: str) -> bool:
        if path != "/api/search/metadata":
            return False
        handler.send_json(200, {"assets": {"items": [today.json(), other.json()], "nextPage": None}})
        return True

    fake.misbehave = everything
    day = client.get("/api/immich/day", params={"date": DAY})
    assert [entry["id"] for entry in day.json()["photos"]] == [today.id]


def test_lately_is_by_the_time_of_upload_and_marked_for_the_day(client: TestClient, operator: Account,
                                                                fake: FakeImmich) -> None:
    open_immich(client, fake)
    old_shot = photo("2026-08-01T10:00:00+00:00", uploaded="2026-11-21T12:00:00+00:00")
    old_upload = photo(f"{DAY}T05:00:00+00:00", uploaded="2026-11-01T12:00:00+00:00")
    connect(client, fake, old_shot, old_upload)
    lately = client.get("/api/immich/lately", params={"date": DAY})
    assert lately.status_code == 200, lately.text
    assert [entry["id"] for entry in lately.json()["photos"]] == [old_shot.id]
    kept = take(client, old_shot, date=DAY).json()
    assert client.get("/api/immich/lately", params={"date": DAY}).json()["photos"][0]["photo_id"] == kept["id"]


def test_switched_off_suggestions_ask_immich_nothing(client: TestClient, operator: Account, fake: FakeImmich) -> None:
    open_immich(client, fake)
    connect(client, fake, photo())
    assert client.get("/api/auth/me").json()["profile"]["immich_suggest"] is True
    assert client.put("/api/me/preferences", json={"immich_suggest": False}).status_code == 200
    asked = len(fake.requests)
    for path in ("/api/immich/day", "/api/immich/lately"):
        answer = client.get(path, params={"date": DAY})
        assert answer.status_code == 409 and code(answer) == "immich_suggest_off"
    assert len(fake.requests) == asked


def test_without_a_connection_the_suggestions_say_so(client: TestClient, operator: Account, fake: FakeImmich) -> None:
    assert code(client.get("/api/immich/day", params={"date": DAY})) == "immich_off"
    open_immich(client, fake)
    assert code(client.get("/api/immich/lately", params={"date": DAY})) == "immich_not_connected"


def test_an_account_shut_out_reaches_no_immich(client: TestClient, operator: Account, fake: FakeImmich) -> None:
    open_immich(client, fake)
    anna = make_account("anna")
    with new_client(anna) as browser:
        shot = photo()
        connect(browser, fake, shot)
        immich_store.hold(anna.id)
        assert browser.get("/api/immich").json()["state"] == "off"
        assert code(take(browser, shot, date=DAY)) == "immich_not_allowed"
        immich_store.release(anna.id)
        assert take(browser, shot, date=DAY).status_code == 201


def test_the_small_pictures_have_a_brake(client: TestClient, operator: Account, fake: FakeImmich) -> None:
    from app.services import brakes

    open_immich(client, fake)
    shot = photo()
    connect(client, fake, shot)
    for _ in range(brakes.LIMITS["immich_thumb"]):
        assert client.get(f"/api/immich/assets/{shot.id}/thumbnail").status_code == 200
    stopped = client.get(f"/api/immich/assets/{shot.id}/thumbnail")
    assert stopped.status_code == 429 and code(stopped) == "immich_too_often"


# --- The move from nexdiary's own Immich (B31) ----------------------------------------------------------------------


def _link_of_before(account_id: int, url: str, key: str, *, suggest: bool = True) -> None:
    """A connection as nexdiary 0.14.0 kept it: address and key of the person's own, sealed with the data key."""
    with SessionLocal() as db:
        dek = vault.dek_for(account_id)
        sealed = vault.seal_json(dek, {"url": url, "key": key, "suggest": suggest, "email": "kim@example.com",
                                       "version": "1.140.1"},
                                 vault.aad(account_id, "immich_links", "content", str(account_id)))
        db.add(ImmichLink(user_id=account_id, content_enc=sealed, updated_at=datetime(2026, 10, 7, 18, 34, tzinfo=UTC)))
        db.commit()


def _settings_of_before(hosts: list[str], allowed: bool = True) -> None:
    with SessionLocal() as db:
        for name in ("immich_moved", "immich_address"):
            row = db.get(Setting, name)
            if row is not None:
                db.delete(row)
        db.commit()
        settings_service.save(db, {"immich_hosts": hosts, "immich_allowed": allowed})


def test_the_move_keeps_a_connection_working_and_asks_its_rights_once(
        client: TestClient, operator: Account, fake: FakeImmich, monkeypatch: pytest.MonkeyPatch) -> None:
    shot = photo()
    key = made_key()
    fake.library(key, shot)
    _settings_of_before([f"127.0.0.1:{fake.port}"])
    _link_of_before(operator.id, fake.address, key, suggest=False)
    made: list[str] = []
    monkeypatch.setattr(backups, "create", lambda **kind: made.append(kind["note"]))
    assert immich_store.migrate() == {"moved": 1, "unreadable": 0}
    assert made == ["before Immich as the shared module"]
    with SessionLocal() as db:
        assert settings_service.get(db, "immich_address") == fake.address
        assert db.get(Account, operator.id).profile["immich_suggest"] is False  # type: ignore[union-attr]
        sealed = db.get(ImmichLink, operator.id).content_enc  # type: ignore[union-attr]
        assert key.encode() not in sealed
    # The first reading of the card asks the kept key once which rights it has; after that it is connected as before.
    state = client.get("/api/immich").json()
    assert state["state"] == "connected" and state["account"]["email"] == "kim@example.com"
    assert fake.calls("/api/api-keys/me") == 1
    client.get("/api/immich")
    assert fake.calls("/api/api-keys/me") == 1
    assert take(client, shot, date=DAY).status_code == 201
    # Once: a second start leaves everything as it is.
    assert immich_store.migrate() is None


def test_a_moved_key_that_lacks_a_right_now_needed_says_which(client: TestClient, operator: Account,
                                                              fake: FakeImmich) -> None:
    key = made_key()
    fake.library(key, photo(), permissions=("asset.read", "asset.view", "asset.download"))
    _settings_of_before([f"127.0.0.1:{fake.port}"])
    _link_of_before(operator.id, fake.address, key)
    immich_store.migrate(backup=False)
    state = client.get("/api/immich").json()
    assert state["state"] == "refused" and state["problem"] == "rights_missing"
    assert state["missing"] == ["album.read", "user.read"]


def test_a_connection_to_a_host_other_than_the_one_address_must_be_made_anew(
        client: TestClient, operator: Account, fake: FakeImmich) -> None:
    anna = make_account("anna")
    _settings_of_before([f"127.0.0.1:{fake.port}", "photos.example.com"])
    _link_of_before(operator.id, fake.address, made_key())
    _link_of_before(anna.id, "https://photos.example.com", made_key())
    assert immich_store.migrate(backup=False) == {"moved": 2, "unreadable": 0}
    with SessionLocal() as db:
        assert settings_service.get(db, "immich_address") == fake.address
    with new_client(anna) as browser:
        state = browser.get("/api/immich").json()
        assert state["state"] == "refused" and state["problem"] == "moved"


@pytest.mark.parametrize(("hosts", "address"), [
    (["immich.example.com"], "https://immich.example.com"),
    (["immich.example.com:2283"], "https://immich.example.com:2283"),
    (["a.example.com", "b.example.com"], ""),
    ([], ""),
])
def test_without_a_connection_the_one_host_becomes_the_address(hosts: list[str], address: str) -> None:
    _settings_of_before(hosts)
    immich_store.migrate(backup=False)
    with SessionLocal() as db:
        assert settings_service.get(db, "immich_address") == address
        assert settings_service.get(db, "immich_allowed") is True


def test_a_connection_that_does_not_open_stays_and_counts(operator: Account) -> None:
    _settings_of_before(["immich.example.com"])
    with SessionLocal() as db:
        db.add(ImmichLink(user_id=operator.id, content_enc=b"not sealed here", updated_at=utcnow()))
        db.commit()
    assert immich_store.migrate(backup=False) == {"moved": 0, "unreadable": 1}


def test_a_new_server_moves_nothing_and_needs_no_backup(monkeypatch: pytest.MonkeyPatch) -> None:
    made: list[str] = []
    monkeypatch.setattr(backups, "create", lambda **kind: made.append(kind["note"]))
    with SessionLocal() as db:
        for name in ("immich_moved",):
            row = db.get(Setting, name)
            if row is not None:
                db.delete(row)
        db.commit()
    assert immich_store.migrate() == {"moved": 0, "unreadable": 0}
    assert made == []
    with SessionLocal() as db:
        assert settings_service.get(db, "immich_address") == "" and settings_service.get(db, "immich_moved") is True


def test_the_routes_of_before_are_gone(client: TestClient, operator: Account) -> None:
    for method, path in (("POST", "/api/immich/photos/0b0b0b0b-0000-4000-8000-000000000000"),
                         ("GET", "/api/immich/photos"), ("GET", "/api/settings/immich"),
                         ("POST", "/api/immich/probe")):
        assert client.request(method, path, json={}).status_code in (404, 405), path

