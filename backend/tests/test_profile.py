"""A display name per account: changed by the account itself; the name stays what one signs in with."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.models import Account


def test_the_own_display_name_is_set_cleaned_and_taken_back(client: TestClient, account: Account) -> None:
    answer = client.put("/api/me/profile", json={"display_name": "  Tess   Ter  "})
    assert answer.status_code == 200
    assert answer.json()["display_name"] == "Tess Ter"
    assert client.get("/api/auth/me").json()["display_name"] == "Tess Ter"
    # The name to sign in with does not change.
    assert client.get("/api/auth/me").json()["name"] == "tester"
    assert client.put("/api/me/profile", json={"display_name": ""}).json()["display_name"] == ""


def test_a_display_name_is_not_too_long_and_has_no_control_characters(client: TestClient, account: Account) -> None:
    assert client.put("/api/me/profile", json={"display_name": "x" * 80}).status_code == 200
    long = client.put("/api/me/profile", json={"display_name": "x" * 81})
    assert (long.status_code, long.json()["detail"]["code"]) == (422, "display_name_too_long")
    control = client.put("/api/me/profile", json={"display_name": "Tess\nTer"})
    assert (control.status_code, control.json()["detail"]["code"]) == (422, "display_name_invalid")
    assert client.get("/api/auth/me").json()["display_name"] == "x" * 80


DEFAULTS = {"palette": "salbei", "mode": "system", "layout": "page", "quick_start": True, "journal": "blog", "timezone_source": "browser",
            "ai": True, "notify_login": True, "goal": 7, "family": False, "family_hint": True, "share_mail": True,
            "immich_suggest": True,
            "timezone": "",
            "reminder": {"mode": "daily", "time": "20:30", "days": 2, "skip_if_written": True, "with_prompt": True,
                         "goal_risk": False},
            "autowrite": {"on": False, "time": "07:00", "length": "long"}, "family_left": "", "family_waits": False}


def test_light_or_dark_is_kept_with_the_account(client: TestClient, account: Account) -> None:
    assert client.get("/api/auth/me").json()["profile"] == DEFAULTS
    saved = client.put("/api/me/preferences", json={"mode": "dark"})
    assert saved.status_code == 200 and saved.json() == {**DEFAULTS, "mode": "dark"}
    assert client.get("/api/auth/me").json()["profile"]["mode"] == "dark"
    for wrong in ({"mode": "sepia"}, {"mode": True}, {"palette": "neon"}, {"palette": 1}, {"palette": True}, {"mode": ["dark"]}):
        answer = client.put("/api/me/preferences", json=wrong)
        assert answer.status_code == 422 and answer.json()["detail"]["code"] == "bad_preference", wrong
    assert client.get("/api/auth/me").json()["profile"]["mode"] == "dark", "a refused value changes nothing"


def test_the_palette_is_kept_with_the_account_in_all_five_colours(client: TestClient, account: Account) -> None:
    assert client.get("/api/auth/me").json()["profile"]["palette"] == "salbei", "sage is the default"
    for palette in ("terrakotta", "pflaume", "altrosa", "tinte", "salbei"):
        saved = client.put("/api/me/preferences", json={"palette": palette})
        assert saved.status_code == 200 and saved.json()["palette"] == palette
        assert client.get("/api/auth/me").json()["profile"]["palette"] == palette
    # Only the colour changes; the mode chosen before stays.
    client.put("/api/me/preferences", json={"mode": "dark"})
    client.put("/api/me/preferences", json={"palette": "tinte"})
    assert client.get("/api/auth/me").json()["profile"]["mode"] == "dark"


def test_a_stored_palette_that_is_not_offered_any_more_shows_the_default(client: TestClient, account: Account) -> None:
    from app.routers.auth import profile_of

    assert profile_of({"palette": "gone"})["palette"] == "salbei"
    assert profile_of({"palette": ["tinte"]})["palette"] == "salbei"


def test_the_profile_is_the_own_account_s_only(client: TestClient, account: Account) -> None:
    from .conftest import person

    with person("mia") as mia:
        assert mia.put("/api/me/preferences", json={"mode": "light"}).status_code == 200
    assert client.get("/api/auth/me").json()["profile"]["mode"] == "system"


def test_the_layout_of_today_the_quick_start_and_the_time_zone_are_kept_with_the_account(
    client: TestClient, account: Account
) -> None:
    saved = client.put("/api/me/preferences", json={"layout": "chat", "quick_start": False, "timezone": "Asia/Tokyo"})
    assert saved.status_code == 200
    assert client.get("/api/auth/me").json()["profile"] == {
        **DEFAULTS, "layout": "chat", "quick_start": False, "timezone": "Asia/Tokyo"}
    for wrong in ({"layout": "seite"}, {"layout": 1}, {"quick_start": 1}, {"quick_start": "yes"},
                  {"timezone": "Mars/Olympus"}, {"timezone": "../../etc/passwd"}, {"timezone": 7}, {"timezone": ""},
                  {"timezone": "x" * 300}):
        answer = client.put("/api/me/preferences", json=wrong)
        assert answer.status_code == 422 and answer.json()["detail"]["code"] == "bad_preference", wrong
    assert client.get("/api/auth/me").json()["profile"]["timezone"] == "Asia/Tokyo"
    assert client.get("/api/auth/me").json()["profile"]["quick_start"] is False


def test_a_browser_does_not_overrule_a_time_zone_the_person_chose(client: TestClient, account: Account) -> None:
    chosen = client.put("/api/me/preferences", json={"timezone": "Asia/Tokyo", "timezone_source": "manual"})
    assert chosen.status_code == 200
    reported = client.put("/api/me/preferences", json={"timezone": "Europe/Berlin", "timezone_source": "browser"})
    assert reported.status_code == 200 and reported.json()["timezone"] == "Asia/Tokyo"
    assert reported.json()["timezone_source"] == "manual"
    # The person may go back to the browser's zone.
    back = client.put("/api/me/preferences", json={"timezone": "Europe/Berlin", "timezone_source": "manual"})
    assert back.json()["timezone"] == "Europe/Berlin"
    assert client.put("/api/me/preferences", json={"timezone_source": "phone"}).status_code == 422


def test_the_journal_is_a_blog_or_a_timeline_kept_with_the_account(client: TestClient, account: Account) -> None:
    assert client.get("/api/auth/me").json()["profile"]["journal"] == "blog"
    saved = client.put("/api/me/preferences", json={"journal": "timeline"})
    assert saved.status_code == 200 and saved.json()["journal"] == "timeline"
    assert client.get("/api/auth/me").json()["profile"]["journal"] == "timeline"
    for wrong in ({"journal": "zeitleiste"}, {"journal": True}, {"journal": ["blog"]}):
        answer = client.put("/api/me/preferences", json=wrong)
        assert answer.status_code == 422 and answer.json()["detail"]["code"] == "bad_preference", wrong
    assert client.get("/api/auth/me").json()["profile"]["journal"] == "timeline"
