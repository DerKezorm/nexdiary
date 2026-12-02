"""From Immich in the browser (the shared module immich, since 0.15.0), against a stand-in for Immich: the operator
allows Immich and names its one address under Server › Verbindungen, the person connects a key of their own under
Mein Konto › Verbindungen, "Today" suggests what came lately, "Alle Fotos" takes several at once for the day (one
larger than an upload as Immich's large picture, "Zu diesem Tag" in the timeline: immich 0.1.3), the
camera button of a note takes one for the note, the picture button of the editor one into the text. Counter check:
disconnected, nothing of it is offered. Runs headless against the built app on a data folder of its own, then stops
what it started; with ``--shots`` it keeps screenshots there (light, dark, phone width).

    python frontend/e2e/immich_e2e.py [--dist frontend/dist] [--port 18582] [--shots <folder>]

Needs Python with ``playwright`` and the backend's virtual environment. Exit code 0 only when every check held.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import os
import secrets
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "tests" / "neximmich"))
from fake_immich import Asset, FakeImmich, made_key, png

TAB = {"X-Nexdiary-Client": "tab-e2e00000"}


def code_of(seed: str) -> str:
    key = base64.b32decode(seed + "=" * (-len(seed) % 8))
    digest = hmac.new(key, struct.pack(">Q", int(time.time()) // 30), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    return str((struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000).zfill(6)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dist", default=str(ROOT / "frontend" / "dist"))
    parser.add_argument("--port", type=int, default=18582)
    parser.add_argument("--shots", default="")
    args = parser.parse_args()
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", args.port)) == 0:
            print(f"port {args.port} is taken")
            return 2
    shots = Path(args.shots) if args.shots else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    app_url = f"http://localhost:{args.port}"
    python = ROOT / "backend" / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    data = Path(tempfile.mkdtemp(prefix="nexdiary-e2e-immich-"))
    setup_code = secrets.token_urlsafe(16)
    password = secrets.token_urlsafe(18)
    env = {**os.environ, "NEXDIARY_DATA_DIR": str(data), "NEXDIARY_FRONTEND_DIST": args.dist,
           "NEXDIARY_SETUP_TOKEN": setup_code, "NEXDIARY_DISABLE_BACKGROUND": "1",
           "NEXDIARY_UPDATE_URL": "http://127.0.0.1:9/none", "NEXDIARY_COOKIE_SUFFIX": "_e2e"}
    for name in ("NEXDIARY_MEDIA_DIR", "NEXDIARY_LOCALES_DIR", "NEXDIARY_MASTER_KEY_FILE", "NEXDIARY_PUBLIC_URL"):
        env.pop(name, None)
    server = subprocess.Popen([str(python), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port",
                               str(args.port)], cwd=ROOT / "backend", env=env, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL)
    immich = FakeImmich()
    now = datetime.now(UTC)
    lately = Asset(taken=(now - timedelta(days=40)).isoformat(), uploaded=(now - timedelta(hours=2)).isoformat(),
                   original=png(64, 48, (40, 120, 200)), name="IMG_2001.PNG")
    older = [Asset(taken=(now - timedelta(days=days)).isoformat(), original=png(64, 48, colour), name=f"IMG_{days}.PNG",
                   uploaded=(now - timedelta(days=days)).isoformat())
             for days, colour in ((3, (200, 80, 40)), (9, (90, 160, 70)), (20, (150, 90, 170)))]
    # Larger than an upload may be (Immich names 30 MB): it comes as Immich's large picture (immich 0.1.3).
    big = Asset(taken=(now - timedelta(days=5)).isoformat(), original=png(64, 48, (60, 60, 60)), name="IMG_BIG.PNG",
                size=30 * 1024 * 1024, uploaded=(now - timedelta(days=5)).isoformat())
    key = made_key()
    immich.library(key, lately, *older, big)
    failed: list[str] = []

    def check(condition: bool, what: str) -> None:
        print(("ok:    " if condition else "FAILED:"), what, flush=True)
        if not condition:
            failed.append(what)

    def shot(page: Page, name: str) -> None:
        if shots:
            page.screenshot(path=str(shots / f"{name}.png"), full_page=False)

    def loaded(page: Page) -> None:
        """Until the small pictures in the dialog are there (they come through nexdiary, a few at a time)."""
        page.wait_for_function("() => [...document.querySelectorAll('[data-testid=immich-tiles] img')]"
                               ".every((item) => item.complete && item.naturalWidth > 0)", timeout=15000)

    def pick(page: Page, *assets: Asset) -> None:
        dialog = page.get_by_test_id("immich-picker")
        expect(dialog).to_be_visible(timeout=15000)
        for asset in assets:
            dialog.get_by_test_id(f"immich-asset-{asset.id}").click()
        dialog.get_by_test_id("immich-take").click()
        expect(dialog).to_be_hidden(timeout=15000)

    try:
        for _ in range(200):
            try:
                urllib.request.urlopen(app_url + "/api/health", timeout=2)
                break
            except OSError:
                time.sleep(0.3)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            context = browser.new_context(locale="de-DE", timezone_id="Europe/Berlin", viewport={"width": 1280,
                                                                                                  "height": 900})
            api = context.request
            api.post(app_url + "/api/setup", headers=TAB,
                     data={"display_name": "Jule", "name": "jule", "email": "", "password": password,
                           "password_confirm": password, "code": setup_code, "language": "de"})
            seed = api.post(app_url + "/api/auth/totp/begin", headers=TAB).json()["secret"]
            api.post(app_url + "/api/auth/totp/confirm", headers=TAB, data={"code": code_of(seed), "password": password})
            api.put(app_url + "/api/me/preferences", headers=TAB, data={"timezone": "Europe/Berlin"})
            today = api.get(app_url + "/api/today", headers=TAB).json()["date"]
            page = context.new_page()

            # The operator: Server › Verbindungen, the card "Immich" between "Andere nex-Apps" and "Schnittstellen".
            page.goto(app_url + "/settings/server-connections")
            card = page.get_by_test_id("immich-operator")
            expect(card).to_be_visible(timeout=20000)
            order = page.evaluate("() => [...document.querySelectorAll('main [id]')].map((item) => item.id)"
                                  ".filter((id) => ['nex-apps', 'immich', 'interfaces'].includes(id))")
            check(order == ["nex-apps", "immich", "interfaces"], f"Server › Verbindungen in the order {order}")
            allowed = card.get_by_test_id("immich-allowed")
            (allowed if allowed.evaluate("(item) => item.tagName") == "INPUT" else allowed.locator("input")).check()
            card.get_by_test_id("immich-address").fill(immich.address)
            card.get_by_test_id("immich-save").click()
            expect(card.get_by_test_id("immich-saved")).to_be_visible(timeout=15000)
            shot(page, "server-verbindungen")
            # The area of before leads here.
            page.goto(app_url + "/settings/immich")
            page.wait_for_url("**/settings/server-connections**", timeout=15000)
            check(page.url.endswith("/settings/server-connections#immich"), "Server › Immich of before leads to the card")

            # The person: Mein Konto › Verbindungen, a key of one's own, no address to type.
            page.goto(app_url + "/settings/connections")
            mine = page.get_by_test_id("immich-card")
            expect(mine).to_be_visible(timeout=20000)
            check("Fotos aus deinem Immich zu Tagen, Notizen und in den Text nehmen." in mine.inner_text(),
                  "the card speaks nexdiary's own sentence")
            if not mine.get_by_test_id("immich-connect").is_visible():
                mine.locator("button").first.click()
            mine.get_by_test_id("immich-connect").click()
            connect = page.get_by_test_id("immich-connect-dialog")
            check(connect.locator("input[type=url]").count() == 0, "no address to type for the person")
            connect.get_by_test_id("immich-key").fill(key)
            connect.get_by_test_id("immich-connect-submit").click()
            expect(page.get_by_test_id("immich-state")).to_have_text("Verbunden", timeout=15000)
            expect(page.locator("#immich-suggest")).to_be_visible()
            shot(page, "mein-konto-verbindungen")

            # "Today": what came lately as suggestions, "Alle Fotos" takes two for the day.
            page.goto(app_url + "/")
            suggestions = page.locator("[data-photo-suggestions]")
            expect(suggestions).to_be_visible(timeout=20000)
            check(suggestions.locator("img").count() == 1, "one suggestion: what came lately")
            page.get_by_role("button", name="Alle Fotos").click()
            loaded(page)
            tile = page.get_by_test_id(f"immich-asset-{big.id}")
            check(tile.is_enabled() and tile.get_by_test_id("immich-as-preview").inner_text() == "Als Vorschau",
                  "a photo larger than an upload says it comes as the preview")
            this_day = page.get_by_test_id("immich-this-day")
            check(this_day.inner_text() == "Zu diesem Tag", "the timeline offers the day being written")
            shot(page, "dialog-heute")
            pick(page, older[0], older[1], big)
            expect(page.locator("[data-photos-today] img")).to_have_count(3, timeout=15000)
            check(True, "three photos of the collection kept for today, the large one among them")
            photos = api.get(app_url + f"/api/photos?date={today}", headers=TAB).json()
            check(len(photos) == 3 and all(item["source"] == "immich" for item in photos), "the server keeps all three")
            check(immich.calls(f"/api/assets/{big.id}/original") == 0, "the large original was never loaded")
            suggestions.locator("button").first.click()
            expect(page.locator("[data-photos-today] img")).to_have_count(4, timeout=15000)
            check(page.locator("[data-photo-suggestions]").count() == 0, "a taken suggestion moves up")

            # The camera button of a note: one photo for the note.
            page.get_by_role("button", name="Foto anhängen").first.click()
            page.locator("[data-photo-menu]").get_by_role("menuitem", name="Aus Immich").click()
            check(page.get_by_test_id("immich-copies").inner_text() == "Wird für deine Notiz kopiert, so wie ein "
                  "hochgeladenes.", "the dialog says the photo is for the note")
            pick(page, older[2])
            notes = [item for item in api.get(app_url + f"/api/photos?date={today}", headers=TAB).json()
                     if item["on_note"]]
            check(len(notes) == 1, "the photo is kept for the note")

            # The picture button of the editor: one into the text.
            page.goto(app_url + f"/tag/{today}/schreiben")
            expect(page.get_by_label("Überschrift", exact=True)).to_be_visible(timeout=20000)
            page.get_by_role("button", name="Bild einfügen").click()
            page.get_by_text("Aus Immich", exact=True).first.click()
            pick(page, lately)
            expect(page.locator("figure.diary-photo-edit img")).to_have_count(1, timeout=15000)
            check(True, "a picture of Immich stands in the text")

            # Phone width, dark: the dialog with its fixed foot ("Today", not the quick note a phone opens on).
            api.put(app_url + "/api/me/preferences", headers=TAB, data={"quick_start": False})
            phone = browser.new_context(locale="de-DE", timezone_id="Europe/Berlin", color_scheme="dark",
                                        viewport={"width": 390, "height": 844}, storage_state=context.storage_state())
            small = phone.new_page()
            small.goto(app_url + "/")
            small.get_by_role("button", name="Alle Fotos").click()
            expect(small.get_by_test_id("immich-picker")).to_be_visible(timeout=15000)
            loaded(small)
            foot = small.get_by_test_id("immich-foot").bounding_box()
            check(foot is not None and foot["y"] + foot["height"] <= 844, "the foot of the dialog stays on a phone")
            shot(small, "dialog-handy-dunkel")
            phone.close()

            # Counter check: disconnected, nothing of Immich is offered.
            api.delete(app_url + "/api/immich", headers=TAB)
            page.goto(app_url + "/")
            expect(page.locator("[data-photo-actions]")).to_be_visible(timeout=20000)
            check(page.get_by_role("button", name="Alle Fotos").count() == 0, "counter check: no \"Alle Fotos\"")
            check(page.locator("[data-photo-suggestions]").count() == 0, "counter check: no suggestions")
            page.get_by_role("button", name="Foto anhängen").first.click()
            check(page.locator("[data-photo-menu]").count() == 0, "counter check: the camera opens the device at once")
            context.close()
            browser.close()
    except Exception as exc:  # noqa: BLE001 - the run reports and stops what it started
        check(False, f"{type(exc).__name__}: {str(exc)[:500]}")
    finally:
        server.terminate()
        try:
            server.wait(10)
        except subprocess.TimeoutExpired:
            server.kill()
        immich.close()
    print("passed" if not failed else f"{len(failed)} failed", flush=True)
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
