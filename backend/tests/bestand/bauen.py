"""Builds the "Bestand" test database with the code that is checked out right now.

The test ``tests/test_bestand.py`` loads what this script wrote and checks that every way in that worked in that
version still works in the running one, and that the sealed diaries still open. That only means something if the
database comes from the OLD code. So:

    git worktree add ../nexdiary-0.12.0 v0.12.0
    cd ../nexdiary-0.12.0/backend
    <venv>/python tests/bestand/bauen.py --ziel <this repo>/backend/tests/bestand

⚠️ **Never rebuild it with a newer version and commit the result.** The script refuses to run when ``__version__`` is
not ``FASSUNG``; a fixture for a later version gets its own file name.

Every account is made the way a person makes it in 0.12.0, through the routes and with the second factor the
operator requires from the start: the operator by the setup with the code, members by invitations (with and without
an address), one through the provider only, one blocked by the operator. Two accounts with one address: 0.12.0 takes
the address of an invitation without asking whether another account has it, so two invitations (one after the other,
the address in two spellings) make it. Pages of days are written and sealed with each person's data key; one day is
shared. The master key is not kept: it follows from ``fixture_key()``, as in ``fixtures/v17/make.py``.

Only invented people and ``example.*`` addresses. Values the test needs (sessions, links, token, seeds) are made
predictable by replacing ``secrets`` in the modules that draw them. Stored as gzip'ed SQL with ``PRAGMA user_version``
in the JSON (a dump does not carry it).
"""

from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
import os
import secrets
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlencode, urlsplit

HIER = Path(__file__).resolve().parent
FASSUNG = "0.12.0"
TESTSCHLUESSEL = "test-secret-key-for-the-test-run-only"
EINRICHTUNGSCODE = "test-setup-code"
ISSUER = "https://sso.example.com"
CLIENT_ID = "nexdiary-bestand"
CLIENT_GEHEIMNIS = "bestand-client"
KUERZEL = "sso"
OEFFENTLICHE_ADRESSE = "https://diary.example.com"
TAG = "2026-11-20"
GETEILT = "2026-11-21"


def dump_datei(ordner: Path = HIER) -> Path:
    return ordner / f"bestand-{FASSUNG}.sql.gz"


def manifest_datei(ordner: Path = HIER) -> Path:
    return ordner / f"bestand-{FASSUNG}.json"


def fixture_key() -> bytes:
    """The master key of the fixture: derived from a phrase, never written down."""
    return hashlib.sha256(b"nexdiary fixture bestand 0.12.0").digest()


def totp_geheimnis(etikett: str) -> str:
    return base64.b32encode(hashlib.sha256(f"bestand-totp-{etikett}".encode()).digest()[:20]).decode().rstrip("=")


class FesterZufall:
    """Stands in for ``secrets`` where the test must know a value: ``bestand-<etikett>-<n>-festwert``; ``choice``
    walks the alphabet (recovery codes)."""

    def __init__(self) -> None:
        self.etikett = "unbenannt"
        self._zaehler = 0
        self._schritt = 0

    def token_urlsafe(self, nbytes: int | None = None) -> str:
        self._zaehler += 1
        return f"bestand-{self.etikett}-{self._zaehler:03d}-festwert"

    def choice(self, folge):
        self._schritt += 1
        return folge[(self._schritt * 7) % len(folge)]

    def __getattr__(self, name: str):
        return getattr(secrets, name)


def bauen(ziel: Path) -> None:
    daten = Path(tempfile.mkdtemp(prefix="nexdiary-bestand-"))
    os.environ.update({
        "NEXDIARY_DATA_DIR": str(daten), "NEXDIARY_MEDIA_DIR": str(daten / "media"),
        "NEXDIARY_LOCALES_DIR": str(daten / "locales"), "NEXDIARY_DISABLE_BACKGROUND": "1",
        "NEXDIARY_FRONTEND_DIST": str(daten / "no-frontend"), "NEXDIARY_SECRET_KEY": TESTSCHLUESSEL,
        "NEXDIARY_SETUP_TOKEN": EINRICHTUNGSCODE, "NEXDIARY_LOG_LEVEL": "", "NEXDIARY_API_DOCS": "false",
        "NEXDIARY_ARGON2_TIME": "1", "NEXDIARY_ARGON2_MEMORY_KIB": "1024", "NEXDIARY_ARGON2_PARALLELISM": "1",
        "NEXDIARY_UPDATE_URL": "http://127.0.0.1:9/releases/latest",
    })
    backend = HIER.parent.parent
    sys.path.insert(0, str(backend))
    sys.path.insert(0, str(backend / "tests" / "nexoidc"))

    import oidc_fakes as fakes
    from fastapi.testclient import TestClient

    from app import __version__, security
    from app.config import get_settings
    from app.db import SessionLocal, engine
    from app.main import app
    from app.models import Account
    from app.services import accounts, apitokens, mailer, resets, settings_service, totp, vault
    from app.vendor import nexoidc
    from app.vendor.nexoidc import attempt, protocol

    if __version__ != FASSUNG:
        sys.exit(f"This is nexdiary {__version__}; the fixture describes {FASSUNG}. Check out v{FASSUNG} first.")

    (daten / "keys").mkdir(exist_ok=True)
    (daten / "keys" / "master.key").write_bytes(vault._encode(fixture_key()))
    zufall = FesterZufall()
    for modul in (security, accounts, apitokens, resets, totp):
        modul.secrets = zufall  # type: ignore[attr-defined]
    totp.generate_seed = lambda: totp_geheimnis(zufall.etikett)
    post: list[dict] = []

    def senden(db, message):
        body = message.get_body(("plain",))
        post.append({"an": str(message["To"]), "text": body.get_content() if body else str(message)})

    mailer._send = senden

    netz = fakes.Network()
    nexoidc.use_transport(netz.transport())
    protocol.clear_caches()
    attempt.forget_used_states()
    anbieter = netz.add(fakes.FakeProvider(ISSUER, client_id=CLIENT_ID, client_secret=CLIENT_GEHEIMNIS))

    konten: list[dict] = []
    offen: dict[str, str] = {}
    start = TestClient(app, base_url=OEFFENTLICHE_ADRESSE)
    start.__enter__()
    tabs = iter(range(1, 100))

    def browser() -> TestClient:
        return TestClient(app, base_url=OEFFENTLICHE_ADRESSE, follow_redirects=False,
                          headers={"X-Nexdiary-Client": f"tab-bestand{next(tabs):02d}"})

    def ok(antwort, *codes: int):
        assert antwort.status_code in (codes or (200,)), (antwort.status_code, antwort.text[:300])
        return antwort.json() if antwort.content else None

    def faktor(klient: TestClient, etikett: str, passwort: str) -> list[str]:
        """The second factor the operator requires, right after the first sign-in, and the codes confirmed."""
        zufall.etikett = etikett
        ok(klient.post("/api/auth/totp/begin"))
        bestaetigt = ok(klient.post("/api/auth/totp/confirm", json={
            "code": totp.code_at(totp_geheimnis(etikett), time.time()), "password": passwort}))
        zufall.etikett = f"sitzung-{etikett}"
        ok(klient.post("/api/auth/setup/done"))
        return bestaetigt["recovery_codes"]

    def einladen(etikett: str, email: str = "", tage: int = 7) -> str:
        zufall.etikett = f"einladung-{etikett}"
        return ok(betrieb.post("/api/invites", json={"days": tage, "email": email}), 201)["link"].rsplit("/", 1)[-1]

    def annehmen(schluessel: str, name: str, passwort: str) -> TestClient:
        klient = browser()
        zufall.etikett = f"vorlaeufig-{name}"
        ok(klient.post(f"/api/invite/{schluessel}", json={"name": name, "password": passwort}))
        return klient

    # The operator: setup with the code, the second factor, a page.
    betrieb = browser()
    zufall.etikett = "vorlaeufig-betrieb"
    ok(betrieb.post("/api/setup", json={"name": "betrieb", "password": "Bestand-betr-26", "language": "de",
                                        "code": EINRICHTUNGSCODE}))
    codes = faktor(betrieb, "betrieb", "Bestand-betr-26")
    with SessionLocal() as db:
        settings_service.save(db, {"public_url": OEFFENTLICHE_ADRESSE, "smtp_host": "smtp.example.com",
                                   "smtp_from": "diary@example.com", "api_tokens_allowed": True})
    ok(betrieb.put("/api/me/profile", json={"display_name": "Betrieb"}))
    ok(betrieb.put(f"/api/days/{TAG}", json={"title": "Erster Tag", "text": "Der Server läuft."}))
    konten.append({"name": "betrieb", "passwort": "Bestand-betr-26", "email": "", "rolle": "operator",
                   "zweiter_faktor": "betrieb", "wiederherstellung": codes[0], "tag": TAG,
                   "text": "Der Server läuft."})
    ok(betrieb.post("/api/oidc/admin/providers", json={"label": "SSO", "slug": KUERZEL, "issuer": ISSUER,
                                                       "client_id": CLIENT_ID, "client_secret": CLIENT_GEHEIMNIS}),
       201)

    # Jonas: an address from the invitation, the second factor, a page, a shared day, an API token.
    jonas = annehmen(einladen("jonas", "jonas@example.net"), "jonas", "Bestand-jonas26")
    codes = faktor(jonas, "jonas", "Bestand-jonas26")
    ok(jonas.put(f"/api/days/{TAG}", json={"title": "Wanderung", "text": "Am Fluss entlang, die Kastanien fallen."}))
    ok(jonas.put(f"/api/days/{GETEILT}", json={"title": "Geteilt", "text": "Für Erika zum Lesen."}))
    zufall.etikett = "token-jonas"
    offen["token_jonas"] = ok(jonas.post("/api/api-tokens", json={"name": "Dashboard"}), 201)["secret"]
    konten.append({"name": "jonas", "passwort": "Bestand-jonas26", "email": "jonas@example.net", "rolle": "member",
                   "zweiter_faktor": "jonas", "wiederherstellung": codes[0], "tag": TAG,
                   "text": "Am Fluss entlang, die Kastanien fallen."})

    # Erika: no address, the second factor, a page; Jonas shares a day with her; an open link of the operator.
    erika = annehmen(einladen("erika"), "erika-muster", "Bestand-erika26")
    codes = faktor(erika, "erika", "Bestand-erika26")
    ok(erika.put(f"/api/days/{TAG}", json={"title": "Garten", "text": "Die Rosen sind geschnitten."}))
    with SessionLocal() as db:
        ids = {row.name: row.id for row in db.query(Account).all()}
    ok(jonas.put(f"/api/days/{GETEILT}/shares", json={"to": [ids["erika-muster"]]}))
    offen["sitzung_erika"] = erika.cookies.get(security.SESSION_COOKIE)
    konten.append({"name": "erika-muster", "passwort": "Bestand-erika26", "email": "", "rolle": "member",
                   "zweiter_faktor": "erika", "wiederherstellung": codes[0], "tag": TAG,
                   "text": "Die Rosen sind geschnitten."})

    # Kim and Lou: one address in two spellings, from two invitations.
    kim = annehmen(einladen("kim", "familie@example.net"), "kim", "Bestand-kim-26")
    faktor(kim, "kim", "Bestand-kim-26")
    lou = annehmen(einladen("lou", "Familie@Example.net"), "lou", "Bestand-lou-26")
    faktor(lou, "lou", "Bestand-lou-26")
    konten += [
        {"name": "kim", "passwort": "Bestand-kim-26", "email": "familie@example.net", "rolle": "member",
         "zweiter_faktor": "kim"},
        {"name": "lou", "passwort": "Bestand-lou-26", "email": "Familie@Example.net", "rolle": "member",
         "zweiter_faktor": "lou"},
    ]

    # Robin: through the provider only, by an invitation; no second factor of his own.
    robin_person = {"sub": "bestand-robin", "preferred_username": "robin.sso", "name": "Robin Beispiel",
                    "email": "robin@example.org"}
    robin = browser()
    anbieter.person = dict(robin_person)
    zufall.etikett = "sitzung-robin"
    weiter = robin.get(f"/api/oidc/{KUERZEL}/start", params={"invite": einladen("robin")}).headers["location"]
    pfad = urlsplit(fakes.query_of(weiter)["redirect_uri"]).path
    zurueck = robin.get(f"{pfad}?{urlencode(anbieter.authorize(weiter))}")
    assert zurueck.status_code in (302, 303) and "error=" not in zurueck.headers["location"], zurueck.headers
    ok(robin.put(f"/api/days/{TAG}", json={"title": "Über den Anbieter", "text": "Kein Passwort hier."}))
    with SessionLocal() as db:
        robin_email = db.query(Account).filter(Account.name == "robin.sso").one().email
    konten.append({"name": "robin.sso", "passwort": "", "email": robin_email, "rolle": "member",
                   "anbieter": robin_person, "tag": TAG, "text": "Kein Passwort hier."})

    # Blocked by the operator, with a page.
    gesperrt = annehmen(einladen("gesperrt", "gesperrt@example.com"), "gesperrt", "Bestand-sperr26")
    faktor(gesperrt, "gesperrt", "Bestand-sperr26")
    ok(gesperrt.put(f"/api/days/{TAG}", json={"title": "Vorher", "text": "Noch offen."}))
    with SessionLocal() as db:
        ids = {row.name: row.id for row in db.query(Account).all()}
    ok(betrieb.post(f"/api/accounts/{ids['gesperrt']}/block", json={"current_password": "Bestand-betr-26"}), 204)
    konten.append({"name": "gesperrt", "passwort": "Bestand-sperr26", "email": "gesperrt@example.com",
                   "rolle": "member", "zweiter_faktor": "gesperrt", "gesperrt": True})

    # What waits: an invitation (30 days, an address), the operator's link for erika, jonas's own link by mail.
    offen["einladung"] = einladen("gast", "gast@example.org", tage=30)
    zufall.etikett = "link-erika"
    gemacht = ok(betrieb.post(f"/api/accounts/{ids['erika-muster']}/reset-link",
                              json={"current_password": "Bestand-betr-26"}))
    offen["link_erika"] = gemacht["link"].rsplit("/", 1)[-1]
    zufall.etikett = "link-jonas"
    ok(browser().post("/api/auth/forgot", json={"name": "jonas"}), 202)

    start.__exit__(None, None, None)
    nexoidc.use_transport(None)
    engine.dispose()

    datenbank = get_settings().database_path
    verbindung = sqlite3.connect(str(datenbank))
    try:
        version = verbindung.execute("PRAGMA user_version").fetchone()[0]
        virtuell = {z[0] for z in verbindung.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND sql LIKE 'CREATE VIRTUAL TABLE%'")}
        zeilen = [z for z in verbindung.iterdump()
                  if not z.startswith("PRAGMA writable_schema")
                  and not any(f'"{n}' in z or f"'{n}" in z or f"TABLE {n}" in z for n in virtuell)]
    finally:
        verbindung.close()
    links = [m for m in post if "/reset/" in m["text"]]
    ziel.mkdir(parents=True, exist_ok=True)
    dump_datei(ziel).write_bytes(gzip.compress(("\n".join(zeilen) + "\n").encode("utf-8"), mtime=0))
    manifest = {
        "fassung": FASSUNG,
        "schema": version,
        "oeffentliche_adresse": OEFFENTLICHE_ADRESSE,
        "anbieter": {"kuerzel": KUERZEL, "issuer": ISSUER, "client_id": CLIENT_ID, "client_geheimnis": CLIENT_GEHEIMNIS},
        "konten": konten,
        "geteilt": {"von": "jonas", "an": "erika-muster", "tag": GETEILT, "text": "Für Erika zum Lesen."},
        "offen": {**offen, "link_jonas": next(m["text"].split("/reset/", 1)[1].split()[0] for m in links
                                              if m["an"] == "jonas@example.net")},
    }
    manifest_datei(ziel).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {dump_datei(ziel)} ({len(zeilen)} lines, schema {version}) and {manifest_datei(ziel)}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ziel", type=Path, default=HIER, help="where the .sql.gz and .json go (default: here)")
    bauen(parser.parse_args().ziel)
