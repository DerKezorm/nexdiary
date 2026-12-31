"""Notes that ended up on the wrong day (issue 13), end to end in a headless browser against the built app, each step
from the click to what a reload shows:

- on the reading page of a past day one note is deleted, one is moved to a chosen day, the rest go all at once; the
  entry, its photo, its attachment, its rating and its feeling stay;
- on the writing page the photo of a note that was just put into the text stays when all notes go;
- on a day without an entry the notes are found and deleted from the writing page;
- a locked day offers nothing, and the server refuses;
- a draft that holds nothing but a picture is saved after it was opened again;
- "Today" shows menu and bin of a note without the pointer over it and deletes all notes at once, in its three layouts;
- everything by keyboard once, and nothing runs out of the page at 1440, 420 and 360 pixels.

    python frontend/e2e/notes_e2e.py [--dist frontend/dist] [--port 18661] [--shots folder]

Needs Python with ``playwright`` and the backend's virtual environment. Exit code 0 only when every check held;
everything it started is stopped again.
"""

from __future__ import annotations

import argparse
import os
import secrets
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
import zlib
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
TAB = {"X-Nexdiary-Client": "tab-e2enotes"}
ZONE = "Europe/Berlin"


#: Whether the middle of every line of the open menu is that line, not something that covers it or cuts it off.
REACHED = """[...document.querySelectorAll('[role=menuitem]')].every((item) => {
  const box = item.getBoundingClientRect()
  return item.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2))
})"""


#: Whether the buttons of every note can be seen as they stand.
SEEN = """[...document.querySelectorAll('[data-note-actions] button')]
  .every((button) => getComputedStyle(button).opacity === '1')"""


#: How far the hint of the field for a new note runs out of the field, and which hint it is.
HINT = """() => {
  const field = [...document.querySelectorAll('textarea')].find((one) => one.getAttribute('aria-label').startsWith('Was geht dir'))
  return { cut: field.scrollHeight - field.clientHeight, words: field.placeholder, wide: field.clientWidth }
}"""


def png(width: int, height: int, colour: tuple[int, int, int]) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    rows = (b"\x00" + bytes(colour) * width) * height
    head = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", default=str(ROOT / "frontend" / "dist"))
    parser.add_argument("--port", type=int, default=18661)
    parser.add_argument("--shots", default="")
    args = parser.parse_args()
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", args.port)) == 0:
            print(f"port {args.port} is taken")
            return 2
    url = f"http://localhost:{args.port}"
    python = ROOT / "backend" / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    setup_code, password = secrets.token_urlsafe(16), secrets.token_urlsafe(18)
    env = {**os.environ, "NEXDIARY_DATA_DIR": tempfile.mkdtemp(prefix="nexdiary-e2e-notes-"),
           "NEXDIARY_FRONTEND_DIST": args.dist, "NEXDIARY_SETUP_TOKEN": setup_code, "NEXDIARY_DISABLE_BACKGROUND": "1",
           "NEXDIARY_UPDATE_URL": "http://127.0.0.1:9/none", "NEXDIARY_COOKIE_SUFFIX": "_e2e"}
    for name in ("NEXDIARY_MEDIA_DIR", "NEXDIARY_LOCALES_DIR", "NEXDIARY_MASTER_KEY_FILE", "NEXDIARY_PUBLIC_URL"):
        env.pop(name, None)
    server = subprocess.Popen([str(python), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port",
                               str(args.port), "--no-proxy-headers"], cwd=ROOT / "backend", env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    failed: list[str] = []

    def check(condition: bool, what: str) -> None:
        print(("ok:    " if condition else "FAILED:"), what, flush=True)
        if not condition:
            failed.append(what)

    try:
        for _ in range(200):
            try:
                urllib.request.urlopen(url + "/api/health", timeout=2)
                break
            except OSError:
                time.sleep(0.3)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            walk(browser, url, setup_code, password, check, args.shots)
            browser.close()
    except Exception as exc:  # noqa: BLE001 - the run reports and stops what it started
        check(False, f"{type(exc).__name__}: {str(exc)[:700]}")
    finally:
        server.terminate()
        try:
            server.wait(10)
        except subprocess.TimeoutExpired:
            server.kill()
    print("ALL CHECKS HELD" if not failed else f"{len(failed)} CHECKS FAILED")
    return 0 if not failed else 1


def walk(browser: Any, url: str, setup_code: str, password: str, check: Any, shots: str) -> None:
    context = browser.new_context(locale="de-DE", timezone_id=ZONE, viewport={"width": 1280, "height": 900})
    api = context.request

    def call(method: str, path: str, **more: Any) -> Any:
        answer = api.fetch(url + path, method=method, headers=TAB, **more)
        assert answer.ok, f"{method} {path}: {answer.status} {answer.text()}"
        return answer.json() if answer.status != 204 else None

    call("POST", "/api/setup", data={"display_name": "Jule", "name": "jule", "email": "", "password": password,
                                     "password_confirm": password, "code": setup_code, "language": "de"})
    call("PUT", "/api/me/preferences", data={"timezone": ZONE})
    today = date.fromisoformat(call("GET", "/api/today")["date"])
    past, target, empty, shut = (str(today - timedelta(days=days)) for days in (6, 20, 8, 10))

    def note(day: str, text: str, photo: str | None = None) -> str:
        return str(call("POST", "/api/notes", data={"id": str(uuid.uuid4()), "text": text, "date": day,
                                                    **({"photo_id": photo} if photo else {})})["id"])

    def photo(day: str, *, of_a_note: bool, colour: tuple[int, int, int]) -> str:
        query = f"upload_id={uuid.uuid4()}&date={day}" + ("&note=true" if of_a_note else "")
        return str(call("POST", f"/api/photos?{query}", data=png(320, 200, colour))["id"])

    def texts(day: str) -> list[str]:
        return [item["text"] for item in call("GET", f"/api/notes?date={day}")]

    def photos(day: str) -> set[str]:
        return {item["id"] for item in call("GET", f"/api/photos?date={day}")}

    def fill(day: str) -> tuple[str, str]:
        own = photo(day, of_a_note=False, colour=(150, 170, 120))
        came = photo(day, of_a_note=True, colour=(190, 140, 90))
        note(day, "Kastanien mit Mia gesammelt")
        note(day, "Suppe gekocht, die Küche sah danach entsprechend aus", came)
        note(day, "Das gehört eigentlich zu einem anderen Tag")
        note(day, "Abends lange telefoniert")
        return own, came

    page = context.new_page()
    errors: list[str] = []
    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)

    def pictures(name: str) -> None:
        """The page as it stands, in both schemes and all widths; nothing may run out of it sideways."""
        for width in (1440, 420, 360):
            page.set_viewport_size({"width": width, "height": 900})
            for scheme in ("light", "dark"):
                page.emulate_media(color_scheme=scheme)
                page.evaluate("(mode) => document.documentElement.setAttribute('data-mode', mode)", scheme)
                if page.get_by_role("dialog").count() == 0:
                    page.locator("[data-note-actions]").last.scroll_into_view_if_needed()
                if page.get_by_role("menu").count():
                    # Opened anew where it stands now: it looks for its room when it opens.
                    page.keyboard.press("Escape")
                    page.locator("button[aria-label='Mehr zur Notiz']:focus").click()
                page.wait_for_timeout(300)
                if page.get_by_role("menu").count():
                    check(page.evaluate(REACHED), f"{name}: every line of the menu can be reached at {width} pixels")
                if shots:
                    page.screenshot(path=str(Path(shots) / f"{name}-{width}-{scheme}.png"))
            wide = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
            check(wide <= 0, f"{name}: nothing runs out of the page at {width} pixels")
        page.set_viewport_size({"width": 1280, "height": 900})

    # --- The reading page of a past day with an entry ------------------------------------------------------------
    own, came = fill(past)
    value = call("GET", "/api/values")[0]["id"]
    call("PUT", f"/api/days/{past}", data={"title": "Kastanientag", "text": "Ein langer, guter Tag."})
    call("PUT", f"/api/days/{past}/values", data={"values": {value: 8}})
    call("PUT", f"/api/days/{past}/feeling", data={"feeling": "relieved"})
    call("POST", "/api/attachments/link", data={"date": past, "url": "https://example.com/rezept", "title": "Rezept",
                                                "upload_id": str(uuid.uuid4())})
    entry = call("GET", f"/api/days/{past}")
    unfold = page.get_by_role("button", name="Deine Notizen von dem Tag")
    page.goto(f"{url}/tag/{past}")
    unfold.click()
    rows = page.locator("li", has=page.locator("[data-note-actions]"))
    expect(rows).to_have_count(4)
    pictures("notes-entry")

    rows.filter(has_text="Abends").get_by_role("button", name="Notiz löschen").click()
    dialog = page.get_by_role("dialog", name="Notiz löschen?")
    expect(dialog).to_contain_text("Dein Tagebucheintrag bleibt, wie er ist")
    pictures("notes-delete-one")
    dialog.get_by_role("button", name="Abbrechen").click()
    expect(rows).to_have_count(4)
    rows.filter(has_text="Abends").get_by_role("button", name="Notiz löschen").click()
    dialog.get_by_role("button", name="Löschen").click()
    expect(rows).to_have_count(3)
    expect(page.get_by_text("Notiz gelöscht.")).to_be_visible()
    page.reload()
    unfold.click()
    expect(rows).to_have_count(3)
    check("Abends lange telefoniert" not in texts(past), "one note is deleted, also after a reload")

    # Moving, by keyboard alone.
    trigger = rows.filter(has_text="anderen Tag").get_by_role("button", name="Mehr zur Notiz")
    trigger.focus()
    page.keyboard.press("Enter")
    expect(page.get_by_role("menu")).to_be_visible()
    pictures("notes-menu")
    page.get_by_role("menuitem", name="Auf einen anderen Tag verschieben").focus()
    page.keyboard.press("Enter")
    dialog = page.get_by_role("dialog", name="Notiz verschieben")
    expect(dialog.get_by_label("Datum")).to_be_focused()
    expect(dialog.get_by_label("Datum")).to_have_value(str(today))
    pictures("notes-move")
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    expect(trigger).to_be_focused()
    check(True, "a dialog closed with Escape gives the focus back")
    page.keyboard.press("Enter")
    page.get_by_role("menuitem", name="Auf einen anderen Tag verschieben").focus()
    page.keyboard.press("Enter")
    dialog.get_by_label("Datum").fill(target)
    page.keyboard.press("Enter")
    expect(rows).to_have_count(2)
    page.reload()
    unfold.click()
    expect(rows).to_have_count(2)
    check(texts(target) == ["Das gehört eigentlich zu einem anderen Tag"] and len(texts(past)) == 2,
          "a note is moved to the chosen day by keyboard, also after a reload")

    page.get_by_role("button", name="Alle Notizen löschen").click()
    dialog = page.get_by_role("dialog", name="2 Notizen löschen?")
    expect(dialog).to_contain_text("Das Foto an der Notiz geht mit.")
    pictures("notes-delete-all")
    dialog.get_by_role("button", name="Löschen").click()
    expect(page.get_by_text("2 Notizen gelöscht.")).to_be_visible()
    page.reload()
    expect(page.get_by_text("Ein langer, guter Tag.")).to_be_visible()
    expect(unfold).to_have_count(0)
    expect(page.get_by_text("Rezept")).to_be_visible()
    left = call("GET", f"/api/days/{past}")
    check(texts(past) == [] and left == entry, "all notes are gone, the entry with rating and feeling is untouched")
    check(photos(past) == {own}, "the photo of the day stays, the one that came with a note went with it")

    # --- The writing page: a photo of a note just put into the text stays -----------------------------------------
    own, came = fill(empty)
    page.goto(f"{url}/tag/{empty}/schreiben")
    expect(rows).to_have_count(4)
    pictures("notes-write")
    page.locator(".ProseMirror").click()
    page.keyboard.type("Ein paar Worte dazu.")
    page.locator("aside li img").first.click()
    picture = page.locator(f".ProseMirror img[src*='{came}']")
    expect(picture).to_be_visible()
    page.get_by_role("button", name="Alle Notizen löschen").click()
    page.get_by_role("dialog").get_by_role("button", name="Löschen").click()
    expect(page.get_by_text("Keine Notizen an diesem Tag.")).to_be_visible()
    expect(picture).to_be_visible()
    check(photos(empty) == {own, came}, "a photo of a note that stands in the unsaved text stays")
    page.reload()
    expect(picture).to_be_visible()
    page.get_by_role("button", name="Speichern").first.click()
    page.wait_for_url(lambda there: "schreiben" not in there)
    text = call("GET", f"/api/days/{empty}")["text"]
    check(came in text and "Worte" in text, f"saved, the picture is in the entry {text!r}")

    # --- A locked day, and today ------------------------------------------------------------------------------------
    kept = note(shut, "bleibt für immer")
    note(shut, "auch")
    call("PUT", f"/api/days/{shut}", data={"title": "Zu", "text": "Fertig."})
    call("POST", f"/api/days/{shut}/lock")
    page.goto(f"{url}/tag/{shut}")
    unfold.click()
    expect(page.get_by_text("bleibt für immer")).to_be_visible()
    check(page.locator("[data-note-actions], [data-delete-all-notes]").count() == 0, "a locked day offers nothing")
    refused = [api.fetch(url + path, method="POST", headers=TAB, data=data).status for path, data in (
        ("/api/notes/delete", {"date": shut, "ids": [kept]}), (f"/api/notes/{kept}/move", {"date": target}))]
    check(refused == [409, 409] and len(texts(shut)) == 2, "and the server refuses it")

    # --- A draft of nothing but a picture ----------------------------------------------------------------------------
    alone = str(today - timedelta(days=12))
    came = photo(alone, of_a_note=True, colour=(120, 150, 190))
    note(alone, "Nur ein Bild", came)
    page.goto(f"{url}/tag/{alone}/schreiben")
    page.locator("aside li img").first.click()
    picture = page.locator(f".ProseMirror img[src*='{came}']")
    expect(picture).to_be_visible()
    expect(page.get_by_text("Entwurf gesichert").first).to_be_visible(timeout=15000)
    page.reload()
    expect(picture).to_be_visible()
    check(page.get_by_text("Schreib einfach los").count() == 0, "no placeholder stands over the picture")
    pictures("draft-picture")
    save = page.get_by_role("button", name="Speichern").first
    expect(save).to_be_enabled()
    save.click()
    page.wait_for_url(lambda there: "schreiben" not in there)
    check(came in call("GET", f"/api/days/{alone}")["text"], "a draft of nothing but a picture is saved")

    # --- "Today" in its three layouts: seen without the pointer, all notes at once -----------------------------------
    for layout in ("columns", "chat", "page"):
        call("PUT", "/api/me/preferences", data={"layout": layout})
        for words in ("Kastanien gesammelt", "Suppe gekocht", "Lange telefoniert"):
            note(str(today), words)
        page.goto(url + "/")
        tools = page.locator("[data-note-actions]")
        expect(tools).to_have_count(3)
        page.mouse.move(0, 0)
        seen = page.evaluate(SEEN)
        check(seen, f"{layout}: menu and bin are there without the pointer")
        pictures(f"notes-today-all-{layout}")
        for width in (1440, 1280, 1024, 768, 640, 420, 390, 360):
            page.set_viewport_size({"width": width, "height": 900})
            page.wait_for_timeout(150)
            hint = page.evaluate(HINT)
            check(hint["cut"] <= 0, f"{layout}: the hint of the field stands whole at {width} pixels ({hint})")
        page.set_viewport_size({"width": 1280, "height": 900})
        page.get_by_role("button", name="Alle Notizen löschen").click()
        dialog = page.get_by_role("dialog", name="3 Notizen löschen?")
        dialog.get_by_role("button", name="Löschen").click()
        expect(tools).to_have_count(0)
        page.reload()
        expect(page.get_by_role("textbox").first).to_be_visible()
        check(tools.count() == 0 and texts(str(today)) == [],
              f"{layout}: all notes of today are gone, also after a reload")

    note(str(today), "Heute aus Versehen notiert")
    page.goto(url + "/")
    expect(rows).to_have_count(1)
    check(page.locator("[data-delete-all-notes]").count() == 0, "a single note has only its own button")
    rows.get_by_role("button", name="Mehr zur Notiz").click()
    pictures("notes-today")
    page.keyboard.press("Escape")
    rows.get_by_role("button", name="Notiz löschen").click()
    dialog = page.get_by_role("dialog", name="Notiz löschen?")
    check("Tagebucheintrag" not in dialog.inner_text(), "without an entry the question does not speak of one")
    dialog.get_by_role("button", name="Löschen").click()
    expect(rows).to_have_count(0)
    page.reload()
    expect(page.get_by_role("heading", name="Heute notiert")).to_be_visible()
    check(rows.count() == 0 and texts(str(today)) == [], "a note of today goes after the question")
    check(not [text for text in errors if "Failed to load resource" not in text], f"no console errors {errors}")
    context.close()


if __name__ == "__main__":
    sys.exit(main())
