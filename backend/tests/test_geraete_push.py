"""nexdiary's own notifications to the paired app (module geraete): a day shared with you (``shared``), somebody
answered the family question (``family``), a time capsule came or opened (``capsule``).

Each goes beside the push to the browsers, sealed for the one device by the module, and carries a name, a date and
the ids that open the thing in the app: never a title, a text, an answer or a word of a letter. The relay is the
recorder of the contract (``geraete.Hooks.send``); the words made for each test are searched in everything it got."""

from __future__ import annotations

import json
import secrets
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app import clock
from app.main import app as application
from app.models import Account
from app.services import capsules, family, geraete, notices
from app.services.teilen_store import day_id
from app.vendor.nexgeraete import seal

from . import test_sharing as sharing_tests
from .conftest import make_account, new_client
from .test_sharing import DAY, Family, share

family_of_jule = sharing_tests.family
fixed_clock = sharing_tests.fixed_clock

#: What the published app sends with a device of its own (``X-Nex-App``).
APP = {"X-Nex-App": "nexdiary-ios/1.0.0 (iPhone 16; iOS 26.1)"}
KINDS = [geraete.SHARED, geraete.FAMILY, geraete.CAPSULE]


@dataclass
class Relay:
    sent: list[dict[str, Any]]

    def __call__(self, _url: str, body: dict[str, Any]) -> int:
        self.sent.append(body)
        return 200


@dataclass
class Phone:
    token: str
    private: str
    ticket: str


@pytest.fixture
def relay() -> Iterator[Relay]:
    recorder = Relay([])
    geraete.Hooks.send = recorder
    try:
        yield recorder
    finally:
        geraete.Hooks.send = None


def pair(browser: TestClient, *, understands: list[str] | None = None) -> Phone:
    """The app paired with the QR code of ``browser``'s account, signed up for notifications."""
    started = browser.post("/api/app-pairing", json={})
    assert started.status_code == 201, started.text
    with TestClient(application, base_url="http://testserver") as device:
        picked = device.post(f"/api/app/1/pairing/{started.json()['id']}/key", headers=APP,
                             json={"secret": started.json()["secret"], "device_name": "Phone", "device_kind": "ios"})
        assert picked.status_code == 200, picked.text
        token = str(picked.json()["token"])
        private, public = seal.key_pair()
        ticket = "ticket-" + secrets.token_hex(4)
        body: dict[str, Any] = {"ticket": ticket, "key": public}
        if understands is not None:
            body["understands"] = understands
        signed_up = device.put("/api/app/1/push", json=body, headers={**APP, "Authorization": f"Bearer {token}"})
        assert signed_up.status_code == 204, signed_up.text
    return Phone(token, private, ticket)


def heard(relay: Relay, phone: Phone) -> list[dict[str, Any]]:
    notices.settle()
    return [json.loads(seal.unseal(body["enc"], phone.private, geraete.CONFIG.push_info))
            for body in relay.sent if body.get("ticket") == phone.ticket]


def everything(relay: Relay) -> str:
    notices.settle()
    return json.dumps(relay.sent)


# --- A shared day ---------------------------------------------------------------------------------------------------


def test_a_new_share_tells_the_person_s_devices_who_and_which_day_and_nothing_of_it(
        family_of_jule: Family, relay: Relay) -> None:
    ben, jules_own, mias = pair(family_of_jule.ben, understands=KINDS), pair(family_of_jule.jule, understands=KINDS), \
        pair(family_of_jule.mia, understands=KINDS)
    where = f"/api/sharing/day/{day_id(family_of_jule.jule_id, DAY)}/people/{family_of_jule.ben_id}"
    assert family_of_jule.jule.put(where, json={"level": "read"}).status_code == 200
    told = heard(relay, ben)
    assert len(told) == 1
    message = told[0]
    assert message["type"] == "shared"
    assert message["owner"] == family_of_jule.jule_id and message["date"] == DAY
    assert message["day_id"] == f"{family_of_jule.jule_id}-{DAY}"
    assert "jule" in message["text"] and "2026" in message["text"]
    sealed_and_open = everything(relay) + json.dumps(told)
    assert family_of_jule.word not in sealed_and_open and family_of_jule.secret not in sealed_and_open
    assert heard(relay, jules_own) == [] and heard(relay, mias) == []
    # Another switch on the same share is no new share: nothing again.
    assert family_of_jule.jule.put(where, json={"level": "read", "options": {"with_notes": True}}).status_code == 200
    assert len(heard(relay, ben)) == 1


def test_the_way_of_before_tells_only_who_sees_the_day_newly(family_of_jule: Family, relay: Relay) -> None:
    ben, mia = pair(family_of_jule.ben, understands=KINDS), pair(family_of_jule.mia, understands=KINDS)
    share(family_of_jule)
    share(family_of_jule, notes=True)
    assert len(heard(relay, ben)) == 1 and heard(relay, mia) == []
    share(family_of_jule, to=[family_of_jule.ben_id, family_of_jule.mia_id])
    assert len(heard(relay, ben)) == 1
    assert [message["type"] for message in heard(relay, mia)] == ["shared"]
    assert family_of_jule.word not in everything(relay)


def test_a_device_that_switched_the_kind_off_or_never_knew_it_hears_nothing(family_of_jule: Family,
                                                                            relay: Relay) -> None:
    switched_off = pair(family_of_jule.ben, understands=KINDS)
    older_app = pair(family_of_jule.ben)
    off = TestClient(application, base_url="http://testserver").put(
        "/api/app/1/push/kinds", json={"shared": False},
        headers={**APP, "Authorization": f"Bearer {switched_off.token}"})
    assert off.status_code == 200, off.text
    share(family_of_jule)
    assert heard(relay, switched_off) == [] and heard(relay, older_app) == []


# --- The family question --------------------------------------------------------------------------------------------

NOON = datetime(2026, 10, 9, 12, 0, tzinfo=UTC)
TODAY = "2026-10-09"


@pytest.fixture
def family_question(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock, "now", lambda: NOON)
    monkeypatch.setattr(family, "server_zone", lambda: ZoneInfo("UTC"))


def joined(name: str) -> TestClient:
    browser = new_client(make_account(name))
    assert browser.put("/api/me/preferences", json={"timezone": "UTC", "family": True}).status_code == 200
    return browser


def test_an_answer_tells_the_others_who_take_part_never_the_answer(family_question: None, relay: Relay) -> None:
    words = "Kp" + secrets.token_hex(5) + "Wt"
    with joined("jule") as jule, joined("tom") as tom, new_client(make_account("mia")) as mia:
        toms, jules, mias = pair(tom, understands=KINDS), pair(jule, understands=KINDS), pair(mia, understands=KINDS)
        note = str(uuid.uuid4())
        given = jule.put("/api/family/answer", json={"date": TODAY, "text": words, "note_id": note})
        assert given.status_code == 200, given.text
        told = heard(relay, toms)
        assert [(message["type"], message["date"]) for message in told] == [("family", TODAY)]
        assert "jule" in told[0]["text"]
        assert heard(relay, jules) == [] and heard(relay, mias) == [], "not the one who answered, not who stays out"
        # The same press again (a lost reply) is no second answer.
        assert jule.put("/api/family/answer", json={"date": TODAY, "text": words, "note_id": note}).status_code == 200
        assert len(heard(relay, toms)) == 1
        assert words not in everything(relay) + json.dumps(told)


# --- Time capsules --------------------------------------------------------------------------------------------------


def test_a_capsule_tells_its_coming_and_its_opening_never_a_word_of_it(monkeypatch: pytest.MonkeyPatch,
                                                                       relay: Relay) -> None:
    monkeypatch.setattr(clock, "now", lambda: NOON)
    title, text = "Tt" + secrets.token_hex(5) + "Kp", "Xx" + secrets.token_hex(5) + "Qz"
    tom_row: Account = make_account("tom")
    with new_client(make_account("jule")) as jule, new_client(tom_row) as tom:
        for browser in (jule, tom):
            assert browser.put("/api/me/preferences", json={"timezone": "UTC"}).status_code == 200
        toms, jules = pair(tom, understands=KINDS), pair(jule, understands=KINDS)
        closed = jule.post("/api/capsules", json={"id": str(uuid.uuid4()), "to": [tom_row.id], "opens_on": "2026-12-24",
                                                  "title": title, "text": text, "photos": []})
        assert closed.status_code == 201, closed.text
        uid = closed.json()["id"]
        told = heard(relay, toms)
        assert [(m["type"], m["event"], m["id"], m["capsule"], m["opens_on"]) for m in told] == [
            ("capsule", "arrived", uid, uid, "2026-12-24")]
        assert "jule" in told[0]["text"]
        capsules.run_once(datetime(2026, 12, 24, 9, 0, tzinfo=UTC))
        told = heard(relay, toms)
        assert [(m["event"], m["id"]) for m in told] == [("arrived", uid), ("opened", uid)]
        assert heard(relay, jules) == []
        assert title not in everything(relay) + json.dumps(told) and text not in json.dumps(told)


def test_a_letter_to_oneself_opens_as_any_other_capsule(monkeypatch: pytest.MonkeyPatch, relay: Relay) -> None:
    monkeypatch.setattr(clock, "now", lambda: NOON)
    jule_row: Account = make_account("jule")
    with new_client(jule_row) as jule:
        assert jule.put("/api/me/preferences", json={"timezone": "UTC"}).status_code == 200
        jules = pair(jule, understands=KINDS)
        closed = jule.post("/api/capsules", json={"id": str(uuid.uuid4()), "to": [jule_row.id], "opens_on": "2026-12-24",
                                                  "title": "Brief", "text": "An mich.", "photos": []})
        assert closed.status_code == 201, closed.text
        capsules.run_once(datetime(2026, 12, 24, 9, 0, tzinfo=UTC))
        told = heard(relay, jules)
        assert [(m["type"], m["event"], m["id"]) for m in told][-1] == ("capsule", "opened", closed.json()["id"])
        assert "jule" not in told[-1]["text"], "the words of a letter to oneself name nobody"
