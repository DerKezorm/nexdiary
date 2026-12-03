"""The paired app for the tests of ``/api/app/1``: a device key of an account, and a client that sends it."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import clock
from app.main import app as application

#: What the published app sends (``X-Nex-App``).
APP = {"X-Nex-App": "nexdiary-ios/1.0.0 (iPhone 16; iOS 26.1)"}
#: The moment of these tests: 3 December 2026, noon in UTC (no night, nothing to come).
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
TODAY = "2026-12-03"


def fixed(monkeypatch: pytest.MonkeyPatch, moment: datetime = NOW) -> None:
    monkeypatch.setattr(clock, "now", lambda: moment)


def key_of(browser: TestClient) -> str:
    """A device key of the account signed in on ``browser``, through the QR code."""
    started = browser.post("/api/app-pairing", json={})
    assert started.status_code == 201, started.text
    with TestClient(application, base_url="http://testserver") as device:
        picked = device.post(f"/api/app/1/pairing/{started.json()['id']}/key", headers=APP,
                             json={"secret": started.json()["secret"], "device_name": "Phone", "device_kind": "ios"})
        assert picked.status_code == 200, picked.text
        return str(picked.json()["token"])


@contextmanager
def phone(browser: TestClient) -> Iterator[TestClient]:
    """The app of the account signed in on ``browser``: every request carries its key."""
    token = key_of(browser)
    with TestClient(application, base_url="http://testserver",
                    headers={**APP, "Authorization": f"Bearer {token}"}) as device:
        yield device


def everything(device: TestClient, since: int = 0, limit: int = 100) -> tuple[list[dict[str, Any]], int]:
    """Every entry of ``changes`` above ``since``, page by page, and the cursor at the end."""
    items: list[dict[str, Any]] = []
    while True:
        answer = device.get("/api/app/1/changes", params={"since": since, "limit": limit})
        assert answer.status_code == 200, answer.text
        body = answer.json()
        items.extend(body["items"])
        since = body["cursor"]
        if not body["more"]:
            return items, since


def entry(items: list[dict[str, Any]], kind: str, key: str = "") -> dict[str, Any] | None:
    found = [item for item in items if item["kind"] == kind and item["id"] == key]
    assert len(found) <= 1, "each day or collection at most once"
    return found[0] if found else None
