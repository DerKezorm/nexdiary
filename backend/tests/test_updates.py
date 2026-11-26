"""The about page and the update check (block X2), since the shared module updates in nexdiary (plan "Update-Prüfung").

The check is a side matter: when GitHub is slow, gone or answers rubbish, the page shows no answer and nothing else
changes. No test here reaches GitHub; the conftest points the address at a port that refuses. The module's own
contract runs in ``tests/nexupdates``; here what is nexdiary's: its addresses, a member who learns nothing (U15), no
look in the background without a bell (U19), the box of the setup (U1).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Self

import httpx
import pytest
from fastapi.testclient import TestClient

from app import __version__
from app.models import Account
from app.services import updates
from app.vendor.nexupdates import check

from .conftest import SETUP_CODE, new_client, person

#: The real client, before any test puts a stand-in in its place.
REAL_CLIENT = httpx.Client


def answers(monkeypatch: pytest.MonkeyPatch, tag: str | None) -> list[int]:
    asked: list[int] = []

    def ask() -> str | None:
        asked.append(1)
        return tag

    monkeypatch.setattr(check, "ask", ask)
    return asked


@pytest.mark.parametrize(
    ("latest", "current", "expected"),
    [
        ("v0.2.0", "0.1.0", True),
        ("0.1.0", "0.1.0", False),
        ("v0.1.0", "0.2.0", False),
        # What a comparison of text gets wrong, exactly once: at the tenth minor version.
        ("v0.10.0", "0.9.0", True),
        ("v0.9.0", "0.10.0", False),
        ("v1.0.0", "0.99.0", True),
        ("not-a-tag", "0.1.0", False),
        ("", "0.1.0", False),
    ],
)
def test_versions_are_compared_as_numbers(latest: str, current: str, expected: bool) -> None:
    assert updates.is_newer(latest, current) is expected


def test_the_about_page_names_version_licence_and_where_it_comes_from(client: TestClient, account: Account) -> None:
    about = client.get("/api/about").json()
    assert about["version"] == __version__
    assert about["license"] == "AGPL-3.0"
    assert about["repo_url"] == "https://github.com/DerKezorm/nexdiary"
    assert about["releases_url"] == "https://github.com/DerKezorm/nexdiary/releases"
    assert about["project_url"] == "", "no project page yet: the about page leaves the row out"


def test_only_the_operator_sees_the_answer_switches_or_asks(
    client: TestClient, account: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    """U15, U21: a member gets the form of before with every field empty and ``hidden``, and never makes a question go
    out; the operator sees the answer."""
    asked = answers(monkeypatch, "v99.0.0")
    anna = person("anna")
    hidden = anna.get("/api/about/updates")
    assert hidden.status_code == 200
    assert hidden.json() == {"update_check": False, "checked": False, "latest": None, "newer": False,
                             "checked_at": None, "release_url": None, "hidden": True}
    assert asked == [], "a member's look never asks"
    seen = client.get("/api/about/updates").json()
    assert (seen["update_check"], seen["checked"], seen["latest"], seen["newer"]) == (True, True, "v99.0.0", True)
    assert seen["release_url"] == "https://github.com/DerKezorm/nexdiary/releases/tag/v99.0.0"
    assert seen["hidden"] is False
    assert anna.get("/api/about/updates").json()["latest"] is None, "not even after the operator's look"
    assert anna.post("/api/about/updates/check").status_code == 403
    assert anna.put("/api/about/updates", json={"update_check": False}).status_code == 403
    # Without an account: nothing.
    assert TestClient(client.app).get("/api/about/updates").status_code == 401


def test_on_by_default_asked_once_a_day_and_again_when_a_day_is_over(
    client: TestClient, account: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = answers(monkeypatch, "v0.0.1")
    first = client.get("/api/about/updates").json()
    assert (first["update_check"], first["checked"], first["newer"]) == (True, True, False)
    client.get("/api/about/updates")
    client.get("/api/about/updates")
    assert len(asked) == 1
    # A day later the next look asks again.
    old = check._known
    assert old is not None and old.checked_at is not None
    check._known = updates.State(
        current=old.current, latest=old.latest, checked_at=old.checked_at - timedelta(hours=25)
    )
    client.get("/api/about/updates")
    assert len(asked) == 2


def test_off_means_not_by_itself_and_the_button_still_asks(
    client: TestClient, account: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = answers(monkeypatch, "v99.0.0")
    off = client.put("/api/about/updates", json={"update_check": False}).json()
    assert (off["update_check"], off["checked"], off["latest"]) == (False, False, None)
    assert client.get("/api/about/updates").json()["checked"] is False
    assert asked == []
    now = client.post("/api/about/updates/check").json()
    assert (now["update_check"], now["checked"], now["newer"]) == (False, True, True)
    assert len(asked) == 1
    # Switched on again: from then on by itself.
    assert client.put("/api/about/updates", json={"update_check": True}).json()["update_check"] is True


def test_the_button_asks_even_within_the_day(
    client: TestClient, account: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = answers(monkeypatch, "v0.0.1")
    client.get("/api/about/updates")
    client.post("/api/about/updates/check")
    assert len(asked) == 2


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ConnectError("no network"),
        httpx.ReadTimeout("slow"),
        httpx.InvalidURL("bad address"),  # not an httpx.HTTPError: a list of names would miss it
        ValueError("not JSON"),
        RuntimeError("anything else"),
    ],
)
def test_a_failure_at_github_breaks_nothing(
    client: TestClient, account: Account, monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    class Broken:
        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def get(self, *args: object, **kwargs: object) -> httpx.Response:
            raise failure

    monkeypatch.setattr(check.httpx, "Client", Broken)
    answer = client.get("/api/about/updates")
    assert answer.status_code == 200
    assert (answer.json()["checked"], answer.json()["latest"], answer.json()["newer"]) == (True, None, False)
    assert client.post("/api/about/updates/check").status_code == 200


def test_a_private_repository_or_an_error_page_is_no_answer(
    client: TestClient, account: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    def transport(status: int, body: object) -> type:
        def make(*args: object, **kwargs: object) -> httpx.Client:
            return REAL_CLIENT(transport=httpx.MockTransport(lambda request: httpx.Response(status, json=body)))

        return make  # type: ignore[return-value]

    # While the repository is private GitHub says "not found".
    monkeypatch.setattr(check.httpx, "Client", transport(404, {"message": "Not Found"}))
    assert client.post("/api/about/updates/check").json()["latest"] is None
    monkeypatch.setattr(check.httpx, "Client", transport(200, {"tag_name": "v9.9.9"}))
    shown = client.post("/api/about/updates/check").json()
    assert (shown["latest"], shown["newer"]) == ("v9.9.9", True)
    # An error page is no answer, whatever it carries; what the last good check found stays (review before 1.0.0).
    monkeypatch.setattr(check.httpx, "Client", transport(503, {"tag_name": "v1.2.3"}))
    assert client.post("/api/about/updates/check").json()["latest"] == "v9.9.9"
    updates.forget()
    assert client.post("/api/about/updates/check").json()["latest"] is None
    monkeypatch.setattr(check.httpx, "Client", transport(200, ["not", "a", "release"]))
    assert client.post("/api/about/updates/check").json()["latest"] is None


def test_the_question_goes_to_the_releases_of_nexdiary_and_carries_nothing_else(
    client: TestClient, account: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[httpx.Request] = []

    def make(*args: object, **kwargs: object) -> httpx.Client:
        def handle(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json={"tag_name": "v0.0.1"})

        return REAL_CLIENT(transport=httpx.MockTransport(handle))

    monkeypatch.setattr(check.httpx, "Client", make)
    monkeypatch.setattr(updates, "get_settings", lambda: type("S", (), {"update_url": ""})())
    client.post("/api/about/updates/check")
    assert [str(request.url) for request in seen] == ["https://api.github.com/repos/DerKezorm/nexdiary/releases/latest"]
    assert seen[0].method == "GET" and seen[0].content == b""
    assert "cookie" not in seen[0].headers and "authorization" not in seen[0].headers


def test_without_a_bell_nothing_looks_in_the_background(
    client: TestClient, account: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    """U19: nexdiary has no bell, so the daily look has nobody to tell and asks nothing, also with the switch on."""
    asked = answers(monkeypatch, "v99.0.0")
    assert check.switch_on() is True
    assert check.look_once() is None
    assert asked == []


def _set_up(update_check: bool | None) -> None:
    body: dict[str, object] = {"code": SETUP_CODE, "display_name": "Boss", "name": "boss", "email": "",
                               "password": "a long enough password", "language": "de"}
    if update_check is not None:
        body["update_check"] = update_check
    with new_client() as browser:
        assert browser.post("/api/setup", json=body).status_code == 200


@pytest.mark.parametrize("ticked", [True, False])
def test_the_setup_stores_the_box_look_for_new_versions(ticked: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    """U1: the answer to "Nach neuen Versionen sehen" is stored with the first account; unticked, nothing goes out."""
    asked = answers(monkeypatch, "v99.0.0")
    _set_up(ticked)
    from app.db import SessionLocal
    from app.models import Setting

    with SessionLocal() as db:
        row = db.get(Setting, "update_check")
        assert row is not None and row.value is ticked
    assert check.switch_on() is ticked
    assert asked == []


def test_a_setup_page_of_before_stores_nothing_and_the_check_stays_on() -> None:
    """A page of 0.12.0 sends no box: nothing is stored, and the check is on as it always was."""
    _set_up(None)
    from app.db import SessionLocal
    from app.models import Setting

    with SessionLocal() as db:
        assert db.get(Setting, "update_check") is None
    assert check.switch_on() is True


def test_the_routes_keep_their_names_of_before() -> None:
    """E53: the module's routes under ``/api/about`` carry the operation ids and summaries of 0.12.0; the answer only
    gains ``hidden``."""
    from app.main import app

    paths = app.openapi()["paths"]
    named = {(path, method): (op["operationId"], op["summary"])
             for path, methods in paths.items() if path.startswith("/api/about") for method, op in methods.items()}
    assert named == {
        ("/api/about", "get"): ("about_api_about_get", "About nexdiary"),
        ("/api/about/updates", "get"): ("update_state_api_about_updates_get",
                                        "Whether a newer nexdiary is out (asked once a day)"),
        ("/api/about/updates/check", "post"): ("check_now_api_about_updates_check_post",
                                               "Ask now, also with the daily check off"),
        ("/api/about/updates", "put"): ("switch_api_about_updates_put", "Switch the daily check"),
    }
