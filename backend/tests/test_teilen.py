"""Sharing a day through the shared module teilen (since 0.14.0): the dialog of a day, the switches of one person's
share, the mail, leaving, and the shares of before.

The family of ``test_sharing.py``: Jule shares, Ben and Mia are two more people, a word of the run stands in the title
and the text, another in the names of her values and in her notes. Whatever the module answers, mails or keeps names
the day by its date and never by a word of the page: the page is sealed with Jule's key and stays so. The clock stands
still (``fixed_clock`` from ``test_sharing.py``)."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Account, Day, MailOutbox, Share
from app.services import diary
from app.services.teilen_store import date_words, parse_day_id
from app.vendor.nexpost import testing

from . import test_bestand as bestand_tests
from . import test_sharing as sharing_tests
from .test_sharing import DAY, OTHER_DAY, Family, count, share

# The family and the still clock of ``test_sharing.py``, the 0.12.0 database of ``test_bestand.py``.
family = sharing_tests.family
fixed_clock = sharing_tests.fixed_clock
bestand = bestand_tests.bestand

GERMAN = {"X-Nexdiary-Language": "de"}


def _id(family: Family, day: str = DAY) -> str:
    return f"{family.jule_id}-{day}"


def _at(family: Family, day: str = DAY, rest: str = "") -> str:
    return f"/api/sharing/day/{_id(family, day)}{rest}"


def _put(family: Family, person: int, options: dict[str, Any] | None = None, *, level: str = "read") -> Any:
    body: dict[str, Any] = {"level": level, **({"options": options} if options is not None else {})}
    return family.jule.put(_at(family, rest=f"/people/{person}"), json=body)


def _row(answer: dict[str, Any], person: int) -> dict[str, Any]:
    return next(row for row in answer["people"] if row["person"]["id"] == person)


def _code(answer: Any) -> str:
    return str(answer.json()["detail"]["code"])


def _address(account_id: int, address: str) -> None:
    with SessionLocal() as db:
        row = db.get(Account, account_id)
        assert row is not None
        row.email, row.email_confirmed = address, True
        db.commit()


# --- The dialog -------------------------------------------------------------------------------------------------------


def test_the_dialog_names_the_day_by_its_date_and_offers_reading_with_two_switches(family: Family) -> None:
    answer = family.jule.get(_at(family), headers=GERMAN)
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["thing"] == {"kind": "day", "id": _id(family), "name": "5. Oktober 2026"}
    assert body["levels"] == ["read"] and body["default_level"] == "read"
    assert body["options"] == [{"key": "with_values", "words": {"de": "Werte", "en": "Values", "fr": "Valeurs"}, "default": False},
                               {"key": "with_notes", "words": {"de": "Notizen", "en": "Notes", "fr": "Notes"}, "default": False}]
    assert body["owner"]["id"] == family.jule_id and body["people"] == []
    assert body["me"]["level"] == "owner" and body["guest"] == {"offered": False, "allowed": False, "link": None}
    assert family.word not in answer.text and family.secret not in answer.text
    assert family.jule.get(_at(family)).json()["thing"]["name"] == "5 October 2026"


def test_tapping_a_person_shares_text_and_photos_and_each_switch_adds_its_part_for_that_person(family: Family) -> None:
    shared = _put(family, family.ben_id)
    assert shared.status_code == 200, shared.text
    assert _row(shared.json(), family.ben_id)["options"] == {"with_values": False, "with_notes": False}
    day = family.ben.get(family.path).json()
    assert family.word in day["text"] and "values" not in day and "notes" not in day
    assert family.secret not in family.ben.get(family.path).text
    _put(family, family.mia_id)
    with_values = _put(family, family.ben_id, {"with_values": True})
    assert with_values.status_code == 200
    assert _row(with_values.json(), family.ben_id)["options"] == {"with_values": True, "with_notes": False}
    assert _row(with_values.json(), family.mia_id)["options"] == {"with_values": False, "with_notes": False}
    day = family.ben.get(family.path).json()
    assert [value["value"] for value in day["values"]] == [8] and "notes" not in day
    _put(family, family.ben_id, {"with_notes": True})
    day = family.ben.get(family.path).json()
    assert "values" in day and any(family.secret in note["text"] for note in day["notes"])
    mia = family.mia.get(f"/api/shared/{family.jule_id}/{DAY}")
    assert mia.status_code == 200 and family.secret not in mia.text
    # The list of before shows each person with its own switches.
    people = {person["id"]: person for person in family.jule.get(f"/api/days/{DAY}/shares").json()["people"]}
    assert (people[family.ben_id]["with_values"], people[family.ben_id]["with_notes"]) == (True, True)
    assert (people[family.mia_id]["with_values"], people[family.mia_id]["with_notes"]) == (False, False)
    # A level alone keeps the switches; a switch that does not exist or is no yes/no is refused.
    assert _row(_put(family, family.ben_id).json(), family.ben_id)["options"] == {"with_values": True,
                                                                                  "with_notes": True}
    assert _code(_put(family, family.ben_id, {"with_photos": True})) == "share_option_invalid"
    assert _put(family, family.ben_id, {"with_values": 1}).status_code == 422
    assert _code(_put(family, family.ben_id, level="edit")) == "share_level_invalid"


def test_the_mail_names_the_date_and_nothing_of_the_page(family: Family) -> None:
    _address(family.ben_id, "ben@example.com")
    with testing.catch_mail() as caught:
        assert family.jule.put(_at(family, rest=f"/people/{family.ben_id}"), json={"level": "read"},
                               headers=GERMAN).status_code == 200
        _put(family, family.ben_id, {"with_values": True, "with_notes": True})
        _put(family, family.mia_id)
    letters = [letter for letter in caught.letters if letter.kind == "share"]
    assert [letter.to for letter in letters] == ["ben@example.com"], "one mail, to who has an address, at once"
    text = letters[0].subject + letters[0].text + letters[0].html
    assert "5. Oktober 2026" in letters[0].subject and f"/geteilt/{family.jule_id}/{DAY}" in letters[0].text
    for word in (family.word, family.secret, "Am See"):
        assert word not in text
    # Nor in the outbox of the database, nor in the shares: only the date and two switches leave the sealed page.
    with SessionLocal() as db:
        kept = " ".join(db.scalars(select(MailOutbox.letter)))
        assert "Oktober" in kept and family.word not in kept and family.secret not in kept
        rows = db.execute(select(Share.day_date, Share.with_values, Share.with_notes)
                          .where(Share.to_user_id == family.ben_id)).all()
        assert [tuple(row) for row in rows] == [(DAY, True, True)]
        assert db.scalar(select(Day.id).where(Day.user_id == family.ben_id)) is None, "nothing copied to Ben"


def test_only_the_owner_sees_the_dialog_and_nobody_reaches_a_day_that_is_not_theirs(family: Family) -> None:
    _put(family, family.ben_id)
    seen = family.ben.get(_at(family))
    assert seen.status_code == 403 and _code(seen) == "share_not_allowed"
    assert family.mia.get(_at(family)).status_code == 404
    # A date without a page, a page of somebody else, ids that only look like a day: not found, like nothing.
    assert _code(family.jule.get(_at(family, "2026-09-01"))) == "share_not_found"
    assert family.ben.put(_at(family, rest=f"/people/{family.mia_id}"), json={"level": "read"}).status_code == 403
    for wrong in (f"0{family.jule_id}-{DAY}", f"{family.jule_id}-2026-13-01", f"{family.jule_id}-{DAY}x", DAY, "x"):
        assert family.jule.get(f"/api/sharing/day/{wrong}").status_code == 404, wrong
    assert family.jule.get(f"/api/sharing/day/{family.ben_id}-{DAY}").status_code == 404
    # Nobody shares with the owner, and nobody with a blocked account.
    assert _code(_put(family, family.jule_id)) == "share_owner"
    with SessionLocal() as db:
        row = db.get(Account, family.mia_id)
        assert row is not None
        row.blocked_at = diary.now()
        db.commit()
    assert _code(_put(family, family.mia_id)) == "share_person_not_found"
    assert count(Share) == 1


def test_the_people_are_every_other_account_with_its_shown_name_and_picture_and_no_address(family: Family) -> None:
    _address(family.ben_id, "ben@example.com")
    with SessionLocal() as db:
        row = db.get(Account, family.ben_id)
        assert row is not None
        row.display_name = "Ben Sommer"
        row.avatar, row.avatar_at = b"picture", diary.now()
        db.commit()
    answer = family.jule.get("/api/sharing/people")
    people = {person["id"]: person for person in answer.json()["people"]}
    assert set(people) == {family.ben_id, family.mia_id, family.operator_id}
    assert people[family.ben_id]["name"] == "Ben Sommer"
    assert people[family.ben_id]["picture"].startswith(f"/api/avatars/{family.ben_id}?v=")
    assert family.jule.get(people[family.ben_id]["picture"]).status_code == 200
    assert "ben@example.com" not in answer.text
    found = family.jule.get("/api/sharing/people", params={"address": "BEN@example.com"})
    assert [person["id"] for person in found.json()["people"]] == [family.ben_id]
    # An address two accounts carry finds neither.
    _address(family.mia_id, "ben@example.com")
    assert family.jule.get("/api/sharing/people", params={"address": "ben@example.com"}).json()["people"] == []


def test_a_block_between_the_check_and_the_write_shares_nothing(family: Family, monkeypatch: pytest.MonkeyPatch) -> None:
    """The module found Mia active, then the operator blocked her, then the share is written: nothing, and a 404."""
    from app.services import teilen_store

    seen = teilen_store.TeilenStore.person

    def found_then_blocked(store: Any, account: Any) -> Any:
        person = seen(store, account)
        if person is not None and person.id == family.mia_id:
            with SessionLocal() as db:
                row = db.get(Account, family.mia_id)
                assert row is not None
                row.blocked_at = diary.now()
                db.commit()
        return person

    monkeypatch.setattr(teilen_store.TeilenStore, "person", found_then_blocked)
    answer = _put(family, family.mia_id)
    assert answer.status_code == 404 and _code(answer) == "share_person_not_found"
    assert count(Share) == 0


def test_a_person_leaves_a_day_shared_with_it_and_the_owner_takes_one_back(family: Family) -> None:
    _put(family, family.ben_id)
    _put(family, family.mia_id)
    left = family.ben.delete(_at(family, rest=f"/people/{family.ben_id}"))
    assert left.status_code == 204
    assert family.ben.get("/api/shared").json() == [] and family.ben.get(family.path).status_code == 404
    back = family.jule.delete(_at(family, rest=f"/people/{family.mia_id}"))
    assert back.status_code == 200 and back.json()["people"] == []
    assert family.mia.get("/api/shared").json() == []
    assert family.jule.get(f"/api/days/{DAY}/shares").json()["people"] == []
    stays = family.jule.delete(_at(family, rest=f"/people/{family.jule_id}"))
    assert stays.status_code == 422 and _code(stays) == "share_owner"


def test_a_deleted_page_is_no_day_to_share_any_more(family: Family) -> None:
    _put(family, family.ben_id)
    with SessionLocal() as db:
        diary.delete_day(db, family.jule_id, DAY)
    assert family.jule.get(_at(family)).status_code == 404
    assert family.jule.put(_at(family, rest=f"/people/{family.mia_id}"), json={"level": "read"}).status_code == 404
    assert count(Share) == 0
    assert family.jule.get(_at(family, OTHER_DAY)).status_code == 200


def test_the_way_of_before_and_the_module_hold_the_same_shares(family: Family) -> None:
    share(family, to=[family.ben_id, family.mia_id], values=True)
    answer = family.jule.get(_at(family)).json()
    assert {row["person"]["id"]: row["options"] for row in answer["people"]} == {
        family.ben_id: {"with_values": True, "with_notes": False},
        family.mia_id: {"with_values": True, "with_notes": False},
    }
    _put(family, family.mia_id, {"with_values": False})
    family.jule.delete(_at(family, rest=f"/people/{family.ben_id}"))
    before = family.jule.get(f"/api/days/{DAY}/shares").json()
    assert [(person["id"], person["with_values"]) for person in before["people"]] == [(family.mia_id, False)]


def test_a_day_id_is_the_owner_and_the_date() -> None:
    assert parse_day_id("12-2026-10-05") == (12, "2026-10-05")
    for wrong in ("012-2026-10-05", "12-2026-02-30", "12_2026-10-05", "-2026-10-05", "12-26-10-05", "１2-2026-10-05"):
        with pytest.raises(ValueError):
            parse_day_id(wrong)
    assert date_words("2026-03-01", "de") == "1. März 2026" and date_words("2026-03-01", "en-GB") == "1 March 2026"


# --- The shares of 0.12.0 ----------------------------------------------------------------------------------------------


def test_a_share_of_0_12_0_stands_in_the_dialog_and_can_be_left(bestand: Any) -> None:
    from .conftest import sign_in
    from .test_bestand import ADRESSE_DER_APP, GETEILT, TAB, konto_id

    jonas, erika = konto_id(GETEILT["von"]), konto_id(GETEILT["an"])
    with SessionLocal() as db:
        rows = {name: db.get(Account, number) for name, number in (("jonas", jonas), ("erika", erika))}
        for row in rows.values():
            db.expunge(row)
    with TestClient(app_of(), base_url=ADRESSE_DER_APP, headers=TAB) as owner, \
            TestClient(app_of(), base_url=ADRESSE_DER_APP, headers=TAB) as reader:
        sign_in(owner, rows["jonas"])
        sign_in(reader, rows["erika"])
        where = f"/api/sharing/day/{jonas}-{GETEILT['tag']}"
        answer = owner.get(where)
        assert answer.status_code == 200, answer.text
        assert [(row["person"]["id"], row["options"]) for row in answer.json()["people"]] == [
            (erika, {"with_values": False, "with_notes": False})]
        assert reader.get(f"/api/shared/{jonas}/{GETEILT['tag']}").json()["text"] == GETEILT["text"]
        assert owner.put(f"{where}/people/{erika}", json={"level": "read", "options": {"with_notes": True}}
                         ).status_code == 200
        assert "notes" in reader.get(f"/api/shared/{jonas}/{GETEILT['tag']}").json()
        assert reader.delete(f"{where}/people/{erika}").status_code == 204
        assert reader.get("/api/shared").json() == []


def app_of() -> Any:
    from app.main import app

    return app



def test_the_dialog_waits_for_the_second_factor_like_every_other_route(family: Family) -> None:
    from .conftest import require_second_factor

    require_second_factor(True)
    refused = family.jule.get(_at(family))
    assert refused.status_code == 403 and _code(refused) == "second_factor_setup_required"
    assert family.jule.get("/api/sharing/people").status_code == 403
    assert TestClient(app_of(), headers={"X-Nexdiary-Client": "tab-tests000"}).get(_at(family)).status_code == 401
