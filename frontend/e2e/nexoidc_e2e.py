"""Sign-in through an OpenID Connect provider, end to end in a headless browser against the built
app: a stand-in provider that speaks OpenID Connect (discovery, authorize, token with an RS256 id token, keys,
userinfo) runs next to it on a port of its own, never the network.

33. Sign-in through the stand-in provider until there is a session: the button on the sign-in page, the provider, the
    way back, signed in.
34. As the operator: add a provider, edit it, remove it after the question with the numbers; the authentik card shows
    the list of steps (with a reason for the one that failed).

Then under a name of the home network over plain http (``nexdiary.test``, mapped to this machine inside the browser):

- an account without a password moves to a second provider: confirmed at the old one, linked at the new one, the old one
  unlinked, the last way in stays, a sign-in through the new one opens the same account;
- an account with a password links a provider with it, and takes the address the provider knows;
- a change refused for want of a fresh sign-in leads to the provider and back to the page, from a dialog too;
- the names of the providers stand whole at 1440, 420 and 360 pixels.

The stand-in sends the browser back from a page of its own, as a real provider does after its form: after a bare
redirect the browser would send even a ``SameSite=strict`` session cookie along, and the run would not notice.

    python frontend/e2e/nexoidc_e2e.py [--dist frontend/dist] [--port 18651] [--provider-port 18652] [--shots folder]

Needs Python with ``playwright`` and ``cryptography`` (``python -m playwright install chromium``) and the backend's
virtual environment. Exit code 0 only when every check held; everything it started is stopped again.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import secrets
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
TAB = {"X-Nexdiary-Client": "tab-e2eoidc0"}
CLIENT_ID = "nexdiary-e2e"
#: nexdiary under a name of the home network: over plain http, and another site than the providers under 127.0.0.1.
HOME_NAME = "nexdiary.test"
PERSON = {"sub": "person-e2e", "preferred_username": "robin", "name": "Robin Example", "email": "robin@example.com"}


def code_of(seed: str) -> str:
    key = base64.b32decode(seed + "=" * (-len(seed) % 8))
    digest = hmac.new(key, struct.pack(">Q", int(time.time()) // 30), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    return str((struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000).zfill(6)


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


class StandInProvider:
    """An OpenID Connect provider in memory, served over plain HTTP on 127.0.0.1."""

    def __init__(self, port: int, secret: str) -> None:
        self.issuer = f"http://127.0.0.1:{port}"
        self.secret = secret
        #: Whoever signs in next.
        self.person: dict[str, str] = dict(PERSON)
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.codes: dict[str, dict[str, str]] = {}
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args: Any) -> None:
                return

            def answer(self, status: int, body: Any, headers: dict[str, str] | None = None) -> None:
                data = json.dumps(body).encode() if body is not None else b""
                self.send_response(status)
                for name, value in (headers or {}).items():
                    self.send_header(name, value)
                if body is not None:
                    self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
                parts = urlsplit(self.path)
                query = {key: values[0] for key, values in parse_qs(parts.query).items()}
                if parts.path == "/.well-known/openid-configuration":
                    self.answer(200, provider.discovery())
                elif parts.path == "/jwks":
                    self.answer(200, {"keys": [provider.jwk()]})
                elif parts.path == "/userinfo":
                    self.answer(200, provider.person)
                elif parts.path == "/authorize":
                    code = secrets.token_urlsafe(16)
                    provider.codes[code] = query
                    back = f"{query['redirect_uri']}?{urlencode({'code': code, 'state': query['state']})}"
                    leave = f"<script>location.replace({json.dumps(back)})</script>"
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.end_headers()
                    self.wfile.write(f"<!doctype html><title>Stand-in</title>{leave}".encode())
                else:
                    self.answer(404, {"error": "not_found"})

            def do_POST(self) -> None:  # noqa: N802 - the name http.server calls
                length = int(self.headers.get("Content-Length") or 0)
                form = {key: values[0] for key, values in parse_qs(self.rfile.read(length).decode()).items()}
                grant = provider.codes.pop(form.get("code", ""), None)
                if self.path != "/token" or grant is None:
                    self.answer(400, {"error": "invalid_grant"})
                    return
                self.answer(200, {"access_token": secrets.token_urlsafe(16), "token_type": "Bearer",
                                  "id_token": provider.id_token(grant)})

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def discovery(self) -> dict[str, Any]:
        return {"issuer": self.issuer, "authorization_endpoint": self.issuer + "/authorize",
                "token_endpoint": self.issuer + "/token", "jwks_uri": self.issuer + "/jwks",
                "userinfo_endpoint": self.issuer + "/userinfo", "id_token_signing_alg_values_supported": ["RS256"],
                "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post"]}

    def jwk(self) -> dict[str, str]:
        numbers = self.key.public_key().public_numbers()

        def raw(value: int) -> str:
            return b64(value.to_bytes((value.bit_length() + 7) // 8, "big"))

        return {"kty": "RSA", "kid": "e2e", "use": "sig", "alg": "RS256", "n": raw(numbers.n), "e": raw(numbers.e)}

    def id_token(self, asked: dict[str, str]) -> str:
        now = int(time.time())
        claims = {**self.person, "iss": self.issuer, "aud": CLIENT_ID, "iat": now, "exp": now + 300,
                  "nonce": asked["nonce"]}
        if "max_age" in asked:  # Asked with it (confirming a linking), a provider says when the person signed in.
            claims["auth_time"] = now
        head = b64(json.dumps({"alg": "RS256", "typ": "JWT", "kid": "e2e"}).encode())
        body = b64(json.dumps(claims).encode())
        signature = self.key.sign(f"{head}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256())
        return f"{head}.{body}.{b64(signature)}"

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def free(port: int) -> bool:
    with socket.socket() as probe:
        return probe.connect_ex(("127.0.0.1", port)) != 0


def home_network(browser: Any, api: Any, app_url: str, home: str, old: StandInProvider, new: StandInProvider,
                 secret: str, check: Callable[[bool, str], None], shots: str) -> None:
    """The own account and its providers, the whole way over plain http under a name. ``api``: the operator's calls."""

    def add(label: str, slug: str, provider: StandInProvider, **more: Any) -> int:
        made = api.post(app_url + "/api/oidc/admin/providers", headers=TAB, data={
            "label": label, "slug": slug, "issuer": provider.issuer, "client_id": CLIENT_ID, "client_secret": secret,
            **more})
        assert made.ok, made.text()
        return int(made.json()["id"])

    def person(width: int = 1280) -> Any:
        context = browser.new_context(locale="de-DE", timezone_id="Europe/Berlin",
                                      viewport={"width": width, "height": 900})
        return context.new_page()

    def me(page: Any) -> dict[str, Any]:
        # The browser's own request: Playwright's do not know the name.
        return dict(page.evaluate("fetch('/api/auth/me').then((answer) => answer.json())"))

    def visits(page: Any) -> list[Any]:
        seen: list[Any] = []
        page.on("request", lambda sent: seen.append(sent) if sent.is_navigation_request() else None)
        return seen

    def where(sent: Any) -> str:
        return sent.url.split("?")[0]

    def pictures(page: Any, name: str) -> None:
        if not shots:
            return
        for width in (1440, 420, 360):
            for scheme in ("light", "dark"):
                page.emulate_media(color_scheme=scheme)
                page.evaluate("(mode) => document.documentElement.setAttribute('data-mode', mode)", scheme)
                page.set_viewport_size({"width": width, "height": 900})
                page.wait_for_timeout(300)
                page.get_by_test_id("my-providers").scroll_into_view_if_needed()
                page.screenshot(path=str(Path(shots) / f"{name}-{width}-{scheme}.png"))
        page.set_viewport_size({"width": 1280, "height": 900})

    saved = api.put(app_url + "/api/settings", headers=TAB, data={"public_url": home, "confirm_address": True})
    assert saved.ok, saved.text()
    ids = [add("Alt", "alt", old, auto_create=True), add("Neu", "neu", new)]

    # --- Without a password: from one provider to another ---------------------------------------------------------
    old.person = {"sub": "anna-old", "preferred_username": "anna"}
    new.person = {"sub": "anna-new", "preferred_username": "anna"}
    anna = person()
    anna.goto(home + "/login")
    anna.get_by_role("button", name="Mit Alt anmelden").click()
    anna.wait_for_url(home + "/")
    anna.goto(home + "/settings/security")
    box = anna.get_by_test_id("my-providers")
    rows = {name: box.get_by_role("listitem").filter(has=anna.get_by_text(name, exact=True)) for name in ("Alt", "Neu")}
    expect(rows["Alt"]).to_contain_text("Dieses Konto meldet sich nur über Alt an.")
    expect(rows["Alt"].get_by_role("button")).to_have_count(0)
    pictures(anna, "providers-no-password")
    rows["Neu"].get_by_role("button", name="Verknüpfen: Neu").click()
    asking = anna.get_by_role("dialog")
    expect(asking.locator("input")).to_have_count(0)
    seen = visits(anna)
    asking.get_by_role("button", name="Verknüpfen", exact=True).click()
    expect(anna.get_by_text("Dein Konto ist jetzt mit Neu verknüpft.")).to_be_visible(timeout=15000)
    way = [where(sent) for sent in seen]
    check(way[:4] == [old.issuer + "/authorize", home + "/api/oidc/alt/callback", new.issuer + "/authorize",
                      home + "/api/oidc/neu/callback"],
          "one click: confirmed at the old provider, linked at the new one, over plain http")
    rows["Alt"].get_by_role("button", name="Lösen: Alt").click()
    expect(rows["Neu"]).to_contain_text("Dieses Konto meldet sich nur über Neu an.")
    expect(rows["Neu"].get_by_role("button")).to_have_count(0)
    check(True, "the old one is unlinked, the last way in stays")
    anna.context.close()
    again = person()
    again.goto(home + "/login")
    again.get_by_role("button", name="Mit Neu anmelden").click()
    again.wait_for_url(home + "/")
    check(me(again)["name"] == "anna", "a sign-in through the new provider opens the same account")

    # --- A change that needs a fresh sign-in, on a phone -----------------------------------------------------------
    # A sign-in counts as fresh for five minutes: the first refusal is put in by hand, in the server's words (the
    # refusal itself is tested in the backend); everything after it is the server's own.
    again.set_viewport_size({"width": 420, "height": 900})
    refusal = {"detail": {"code": "sign_in_again", "message": "", "minutes": 5,
                          "providers": [{"slug": "neu", "label": "Neu"}]}}
    again.route("**/api/me/profile", lambda route: route.fulfill(status=403, json=refusal), times=1)
    again.goto(home + "/settings/profile")

    def save_address() -> None:
        again.get_by_label("E-Mail", exact=True).fill("anna@example.com")
        again.get_by_test_id("profile-save").click()
        again.get_by_role("dialog").get_by_role("button", name="Speichern", exact=True).click()

    save_address()
    way_back = again.get_by_test_id("sign-in-again").get_by_role("button", name="Mit Neu anmelden")
    expect(way_back).to_be_in_viewport()
    if shots:
        again.screenshot(path=str(Path(shots) / "sign-in-again-420-light.png"))
    seen = visits(again)
    way_back.click()
    again.wait_for_url(home + "/settings/profile")
    expect(again.get_by_label("E-Mail", exact=True)).to_be_visible()
    check("prompt=login" in next(sent.url for sent in seen if where(sent) == new.issuer + "/authorize"),
          "the provider is asked for the sign-in again, and leads back to the page")
    save_address()
    expect(again.get_by_test_id("sign-in-again")).to_have_count(0)
    expect(again.get_by_text("Gespeichert.")).to_be_visible()
    check(me(again)["email"] == "anna@example.com", "then the change goes through")

    # The same way out in a dialog of "Security". An account without a password has a second factor here only from
    # before it lost its password: the page is told so by hand.
    told = {**me(again), "two_factor": True, "totp": True, "factor_state": "active", "two_factor_recovery_left": 5}
    again.route("**/api/auth/me", lambda route: route.fulfill(json=told))
    again.route("**/api/auth/totp/recovery", lambda route: route.fulfill(status=403, json=refusal), times=1)
    again.goto(home + "/settings/security")
    again.get_by_test_id("recovery-codes-new").click()
    codes = again.get_by_test_id("recovery-codes-dialog")
    check("Passwort" not in codes.inner_text(), "the dialog asks an account without a password for none")
    codes.get_by_role("button", name="Neue Codes", exact=False).last.click()
    way_back = codes.get_by_test_id("sign-in-again").get_by_role("button", name="Mit Neu anmelden")
    expect(way_back).to_be_in_viewport()
    if shots:
        again.screenshot(path=str(Path(shots) / "sign-in-again-dialog-420-light.png"))
        again.set_viewport_size({"width": 1440, "height": 900})
        again.screenshot(path=str(Path(shots) / "sign-in-again-dialog-1440-light.png"))
    seen = visits(again)
    way_back.click()
    again.wait_for_url(home + "/settings/security")
    expect(again.get_by_test_id("security-card")).to_be_visible()
    check("prompt=login" in next(sent.url for sent in seen if where(sent) == new.issuer + "/authorize"),
          "a dialog of Security leads to the provider too, and back to the page")
    again.context.close()

    # --- With a password: link, and take the address ----------------------------------------------------------------
    invite = api.post(app_url + "/api/invites", headers=TAB, data={"days": 1})
    assert invite.ok, invite.text()
    token = str(invite.json()["link"]).rstrip("/").rsplit("/", 1)[1]
    password = secrets.token_urlsafe(18)
    homer = person()
    homer.goto(home + "/login")
    joined = homer.evaluate(
        "([path, body, head]) => fetch(path, {method: 'POST', headers: {...head, 'Content-Type': 'application/json'},"
        " body: JSON.stringify(body)}).then((answer) => answer.status)",
        [f"/api/invite/{token}", {"display_name": "Homer", "name": "homer", "email": "", "password": password,
                                  "password_confirm": password}, TAB])
    check(joined in (200, 201), "homer joins with an invitation and a password")
    old.person = {"sub": "homer-old", "preferred_username": "someone", "email": "homer@work.example.com"}
    homer.goto(home + "/settings/security")
    homer.get_by_role("button", name="Verknüpfen: Alt").click()
    asking = homer.get_by_role("dialog")
    asking.get_by_label("Passwort").fill("not the password")
    asking.get_by_role("button", name="Verknüpfen", exact=True).click()
    expect(asking).to_contain_text("Das Passwort stimmt nicht.")
    asking.get_by_label("Passwort").fill(password)
    seen = visits(homer)
    asking.get_by_role("button", name="Verknüpfen", exact=True).click()
    expect(homer.get_by_text("Dein Konto ist jetzt mit Alt verknüpft.")).to_be_visible(timeout=15000)
    heads = [sent.all_headers() for sent in seen if where(sent) == home + "/api/oidc/alt/callback"]
    check(len(heads) == 1 and "sec-fetch-site" not in heads[0] and "nexdiary_session" in heads[0].get("cookie", ""),
          "over plain http the return brings the session along, without the header a browser only sends over https")
    pictures(homer, "providers-password")
    homer.context.close()
    # The address is offered from the next sign-in through the provider on.
    homer = person()
    homer.goto(home + "/login")
    homer.get_by_role("button", name="Mit Alt anmelden").click()
    homer.wait_for_url(home + "/")
    homer.goto(home + "/settings/profile")
    offer = homer.get_by_test_id("mail-offer")
    expect(offer).to_contain_text("homer@work.example.com")
    offer.get_by_role("button").first.click()
    homer.get_by_role("dialog").get_by_label("Aktuelles Passwort").fill(password)
    homer.get_by_role("dialog").locator("button[type=submit]").click()
    expect(homer.get_by_text("Die Adresse des Anbieters gilt jetzt für dein Konto.")).to_be_visible()
    check(me(homer)["email"] == "homer@work.example.com", "the provider's address is the account's once taken")

    # --- The names on a phone ----------------------------------------------------------------------------------------
    names = ["Pocket ID", "Die Anmeldung der Familie Beispiel zu Hause"]
    ids += [add(name, f"schmal{index}", new) for index, name in enumerate(names)]
    for width in (1440, 420, 360):
        homer.set_viewport_size({"width": width, "height": 900})
        homer.goto(home + "/settings/security")
        for name in names:
            row = homer.get_by_test_id("my-providers").get_by_role("listitem").filter(has_text=name)
            expect(row.get_by_role("button")).to_be_visible()
            cut = row.get_by_text(name, exact=True).evaluate("(element) => element.scrollWidth - element.clientWidth")
            wide = homer.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
            check(cut <= 0 and wide <= 0, f"'{name}' stands whole at {width} pixels")
    pictures(homer, "providers-names")
    homer.context.close()
    for entry in ids:
        api.delete(f"{app_url}/api/oidc/admin/providers/{entry}", headers=TAB)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dist", default=str(ROOT / "frontend" / "dist"))
    parser.add_argument("--port", type=int, default=18651)
    parser.add_argument("--provider-port", type=int, default=18652)
    parser.add_argument("--other-provider-port", type=int, default=18653)
    parser.add_argument("--shots", default="", help="a folder for pictures of the box of providers")
    args = parser.parse_args()
    for port in (args.port, args.provider_port, args.other_provider_port):
        if not free(port):
            print(f"port {port} is taken")
            return 2
    app_url = f"http://localhost:{args.port}"
    python = ROOT / "backend" / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    data = Path(tempfile.mkdtemp(prefix="nexdiary-e2e-oidc-"))
    setup_code = secrets.token_urlsafe(16)
    password = secrets.token_urlsafe(18)
    client_secret = secrets.token_urlsafe(24)
    env = {**os.environ, "NEXDIARY_DATA_DIR": str(data), "NEXDIARY_FRONTEND_DIST": args.dist,
           "NEXDIARY_SETUP_TOKEN": setup_code, "NEXDIARY_DISABLE_BACKGROUND": "1",
           "NEXDIARY_UPDATE_URL": "http://127.0.0.1:9/none", "NEXDIARY_COOKIE_SUFFIX": "_e2e"}
    for name in ("NEXDIARY_MEDIA_DIR", "NEXDIARY_LOCALES_DIR", "NEXDIARY_MASTER_KEY_FILE", "NEXDIARY_PUBLIC_URL"):
        env.pop(name, None)
    provider = StandInProvider(args.provider_port, client_secret)
    provider.start()
    other = StandInProvider(args.other_provider_port, client_secret)
    other.start()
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
                urllib.request.urlopen(app_url + "/api/health", timeout=2)
                break
            except OSError:
                time.sleep(0.3)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=[f"--host-resolver-rules=MAP {HOME_NAME} 127.0.0.1"])
            operator = browser.new_context(locale="de-DE", timezone_id="Europe/Berlin")
            api = operator.request
            # The setup of the shared account module: display name, username, address, the password twice.
            api.post(app_url + "/api/setup", headers=TAB,
                     data={"display_name": "Jule", "name": "jule", "email": "", "password": password,
                           "password_confirm": password, "code": setup_code, "language": "de"})
            seed = api.post(app_url + "/api/auth/totp/begin", headers=TAB).json()["secret"]
            # A new installation asks no second factor of anybody (the account module): the session is a full one, and
            # the authenticator is set up like on the page "Security", with the password.
            api.post(app_url + "/api/auth/totp/confirm", headers=TAB, data={"code": code_of(seed), "password": password})
            state = api.get(app_url + "/api/auth/me", headers=TAB).json()
            check(state.get("two_factor") is True and state.get("session_stage") == "full",
                  "operator set up with a second factor")

            # --- 34: the provider list in the interface ---------------------------------------------------------
            page = operator.new_page()
            errors: list[str] = []
            page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
            page.goto(app_url + "/einstellungen/anmeldung")  # the address of before leads to /settings/sign-in
            page.wait_for_url(app_url + "/settings/sign-in", timeout=20000)
            expect(page.get_by_role("heading", name="Anmeldeanbieter")).to_be_visible(timeout=20000)
            expect(page.get_by_text("Noch kein Anbieter.")).to_be_visible(timeout=15000)
            check(True, "an empty list says so")
            page.get_by_role("button", name="Anbieter hinzufügen").click()
            dialog = page.get_by_role("dialog")
            dialog.get_by_label("Name auf dem Knopf").fill("E2E Login")
            check(dialog.get_by_label("Kurzname").input_value() == "e2e-login", "the short name follows the name")
            dialog.get_by_label("Aussteller (Issuer)").fill(provider.issuer)
            dialog.get_by_label("Client-ID").fill(CLIENT_ID)
            dialog.get_by_label("Client-Geheimnis").fill(client_secret)
            dialog.get_by_role("checkbox", name="Neue Personen bekommen ein Konto").click()
            dialog.get_by_role("button", name="Speichern").click()
            listed = page.get_by_test_id("provider-list")
            expect(listed).to_contain_text("E2E Login", timeout=15000)
            check(listed.inner_text().count("aktiv") == 1, "the new entry is listed, on")
            page.get_by_role("button", name="Bearbeiten: E2E Login", exact=True).click()
            page.get_by_role("dialog").get_by_label("Name auf dem Knopf").fill("E2E Anbieter")
            page.get_by_role("dialog").get_by_role("button", name="Speichern").click()
            expect(listed).to_contain_text("E2E Anbieter", timeout=15000)
            check(True, "the entry is edited")

            # --- 33: sign-in through the provider until there is a session ------------------------------------
            visitor = browser.new_context(locale="de-DE", timezone_id="Europe/Berlin")
            person = visitor.new_page()
            person.goto(app_url + "/login")
            person.get_by_role("button", name="Mit E2E Anbieter anmelden").click()
            person.wait_for_url(app_url + "/", timeout=20000)
            me = person.request.get(app_url + "/api/auth/me", headers=TAB)
            check(me.ok and me.json()["name"] == "robin" and me.json()["session_stage"] == "full",
                  "33: through the provider to a session as robin")
            visitor.close()

            # --- 34 continued: remove with the question, the authentik card's steps ---------------------------
            page.reload()
            page.get_by_role("button", name="Entfernen: E2E Anbieter", exact=True).click()
            question = page.get_by_role("dialog")
            expect(question).to_contain_text("1 Konto verliert die Verknüpfung", timeout=15000)
            question.get_by_role("button", name="Entfernen").click()
            expect(page.get_by_text("Noch kein Anbieter.")).to_be_visible(timeout=15000)
            check(True, "34: removed after the question with the number of accounts")
            page.get_by_label("Adresse von authentik").fill("http://127.0.0.1:9")
            page.get_by_label("API-Token").fill("e2e-token")
            page.get_by_role("button", name="Übernehmen und einrichten").click()
            steps = page.get_by_test_id("authentik-steps")
            expect(steps).to_contain_text("Verbindung zu authentik", timeout=30000)
            check("ist unter dieser Adresse nicht erreichbar" in steps.inner_text(),
                  "34: the authentik card lists its steps, with the reason of the failed one")
            check(not [text for text in errors if "Failed to load resource" not in text], f"no console errors {errors}")
            home_network(browser, api, app_url, f"http://{HOME_NAME}:{args.port}", provider, other, client_secret,
                         check, args.shots)
            operator.close()
            browser.close()
    except Exception as exc:  # noqa: BLE001 - the run reports and stops what it started
        check(False, f"{type(exc).__name__}: {str(exc)[:500]}")
    finally:
        server.terminate()
        try:
            server.wait(10)
        except subprocess.TimeoutExpired:
            server.kill()
        provider.stop()
        other.stop()
    print("ALL CHECKS HELD" if not failed else f"{len(failed)} CHECKS FAILED")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
