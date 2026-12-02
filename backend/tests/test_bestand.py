"""Test "Bestand": every way in that worked in 0.12.0 still works in the running version, and every sealed diary
still opens, also after a new password.

The database comes from 0.12.0 itself (``tests/bestand/bauen.py``, ``bestand-0.12.0.sql.gz``; accounts, links and the
written pages in ``bestand-0.12.0.json``; the master key follows from ``bauen.fixture_key()``). Each test loads it in
place of the test database, puts the fixture's master key in place and starts the app like a container after an
update (migrations, the master key check). Then it signs in the way each account could before: name, password and
the second factor (any case of the name), a recovery code, the provider, an open session, an API token, the open
invitation, the operator's link and the link by mail; the blocked stays out. And it reads: each person's page of the
day, the day Jonas shares with Erika, and Erika's page after her new password.

⚠️ **Nothing here may be adapted to make a new version pass.** Only the strict ``xfail`` marks (``KOMMT``) go when the
account module brings what they describe. ⚠️ The fixture ages: sessions, invitations and links are pushed into the
future when loading, nothing else.
"""

from __future__ import annotations

import gzip
import json
import sqlite3
import sys
import time
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parent / "nexoidc"))
sys.path.insert(0, str(Path(__file__).resolve().parent / "bestand"))

import oidc_fakes as fakes
from bauen import dump_datei, fixture_key, manifest_datei, totp_geheimnis

from app.config import get_settings
from app.db import SessionLocal, engine
from app.main import app
from app.models import Account
from app.security import SESSION_COOKIE, brake
from app.services import brakes, totp, vault
from app.vendor import nexoidc
from app.vendor.nexoidc import attempt, protocol

MANIFEST = json.loads(manifest_datei().read_text(encoding="utf-8"))
KONTEN = MANIFEST["konten"]
OFFEN = MANIFEST["offen"]
ANBIETER = MANIFEST["anbieter"]
GETEILT = MANIFEST["geteilt"]
ADRESSE_DER_APP = MANIFEST["oeffentliche_adresse"]
MIT_PASSWORT = [k for k in KONTEN if k["passwort"] and not k.get("gesperrt")]
MIT_TEXT = [k for k in KONTEN if k.get("text")]
_ZAHL: dict[str, int] = {}
for _k in KONTEN:
    if _k["email"]:
        _ZAHL[_k["email"].lower()] = _ZAHL.get(_k["email"].lower(), 0) + 1
EINDEUTIGE_ADRESSE = [k for k in MIT_PASSWORT if k["email"] and _ZAHL[k["email"].lower()] == 1]
DOPPELTE_ADRESSE = [k for k in MIT_PASSWORT if k["email"] and _ZAHL[k["email"].lower()] > 1]
TAB = {"X-Nexdiary-Client": "tab-bestand0"}
ZAEHLEN = ("users", "auth_sessions", "invites", "password_resets", "oidc_links", "api_tokens", "days", "shares",
           "user_keys")


def _schema(datei: Path) -> tuple[dict[str, set[str]], dict[str, int], int]:
    verbindung = sqlite3.connect(str(datei))
    try:
        tabellen = [z[0] for z in verbindung.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
        spalten = {t: {z[1] for z in verbindung.execute(f'PRAGMA table_info("{t}")')} for t in tabellen}
        zahlen = {t: verbindung.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0]  # noqa: S608
                  for t in ZAEHLEN if t in spalten}
        version = verbindung.execute("PRAGMA user_version").fetchone()[0]
    finally:
        verbindung.close()
    return spalten, zahlen, version


@pytest.fixture
def bestand():
    """The 0.12.0 database and its master key in place of the test ones, then the start of the running version. The
    test run's own master key comes back afterwards."""
    engine.dispose()
    ziel = get_settings().database_path
    for rest in ("", "-wal", "-shm"):
        Path(str(ziel) + rest).unlink(missing_ok=True)
    verbindung = sqlite3.connect(str(ziel))
    try:
        verbindung.executescript(gzip.decompress(dump_datei().read_bytes()).decode("utf-8"))
        verbindung.execute(f"PRAGMA user_version = {int(MANIFEST['schema'])}")
        for tabelle in ("auth_sessions", "invites", "password_resets"):
            verbindung.execute(f"UPDATE {tabelle} SET expires_at = datetime('now', '+20 hours')")  # noqa: S608
        verbindung.commit()
    finally:
        verbindung.close()
    schluessel = vault.master_key_path()
    vorher_schluessel = schluessel.read_bytes() if schluessel.exists() else None
    schluessel.parent.mkdir(parents=True, exist_ok=True)
    schluessel.write_bytes(vault._encode(fixture_key()))
    vault.forget()
    vorher = _schema(ziel)
    with TestClient(app, base_url=ADRESSE_DER_APP, headers=TAB):
        pass
    brake.forget()
    brakes.forget()
    totp.forget()
    yield vorher
    vault.forget()
    if vorher_schluessel is None:
        schluessel.unlink(missing_ok=True)
    else:
        schluessel.write_bytes(vorher_schluessel)


@pytest.fixture
def anbieter():
    netz = fakes.Network()
    nexoidc.use_transport(netz.transport())
    protocol.clear_caches()
    attempt.forget_used_states()
    fake = netz.add(fakes.FakeProvider(ANBIETER["issuer"], client_id=ANBIETER["client_id"],
                                       client_secret=ANBIETER["client_geheimnis"]))
    yield fake
    nexoidc.use_transport(None)
    protocol.clear_caches()
    attempt.forget_used_states()


def browser() -> TestClient:
    return TestClient(app, base_url=ADRESSE_DER_APP, follow_redirects=False, headers=TAB)


def ich(klient: TestClient) -> dict | None:
    antwort = klient.get("/api/auth/me")
    return antwort.json() if antwort.status_code == 200 else None


def code_wieder_frei() -> None:
    with engine.begin() as verbindung:
        verbindung.exec_driver_sql("UPDATE users SET totp_last_step = 0")


def anmelden(klient: TestClient, konto: dict, eingabe: str | None = None, *, passwort: str | None = None,
             code: str | None = None) -> dict:
    """The sign-in form of 0.12.0: ``name`` and password, then the code from the app."""
    brake.forget()
    brakes.forget()
    antwort = klient.post("/api/auth/login", json={"name": eingabe or konto["name"],
                                                   "password": passwort or konto["passwort"]})
    assert antwort.status_code == 200, (konto["name"], eingabe, antwort.status_code, antwort.text)
    if antwort.json().get("second_factor"):
        for _versuch in range(2):
            zweiter = klient.post("/api/auth/login/totp", json={
                "code": code or totp.code_at(totp_geheimnis(konto["zweiter_faktor"]), time.time())})
            if zweiter.status_code == 200 or code is not None:
                break
            code_wieder_frei()  # made at the end of a 30-second step and checked in the next
        assert zweiter.status_code == 200, (konto["name"], zweiter.text)
    angemeldet = ich(klient)
    assert angemeldet is not None and angemeldet["name"] == konto["name"], angemeldet
    return angemeldet


def ueber_anbieter(klient: TestClient, fake, person: dict):
    fake.person = dict(person)
    weiter = klient.get(f"/api/oidc/{ANBIETER['kuerzel']}/start").headers["location"]
    pfad = urlsplit(fakes.query_of(weiter)["redirect_uri"]).path
    return klient.get(f"{pfad}?{urlencode(fake.authorize(weiter))}")


def konto_id(name: str) -> int:
    with SessionLocal() as db:
        return db.scalar(select(Account.id).where(Account.name == name))


def seite(klient: TestClient, konto: dict) -> str:
    antwort = klient.get(f"/api/days/{konto['tag']}")
    assert antwort.status_code == 200, (konto["name"], antwort.text)
    return antwort.json()["text"]


# --- Start and accounts ----------------------------------------------------------------------------------------------------


def test_the_start_only_adds(bestand):
    spalten_vorher, zahlen_vorher, version_vorher = bestand
    spalten_nachher, zahlen_nachher, version_nachher = _schema(get_settings().database_path)
    for tabelle, spalten in spalten_vorher.items():
        assert spalten <= spalten_nachher.get(tabelle, set()), tabelle
    assert zahlen_nachher == zahlen_vorher
    assert version_nachher >= version_vorher


def test_every_account_is_there_as_it_was(bestand):
    with SessionLocal() as db:
        for konto in KONTEN:
            zeile = db.scalar(select(Account).where(Account.name == konto["name"]))
            assert zeile is not None and (zeile.email, zeile.role) == (konto["email"], konto["rolle"]), konto["name"]
            assert (zeile.blocked_at is not None) == bool(konto.get("gesperrt")), konto["name"]


@pytest.mark.parametrize("konto", MIT_PASSWORT, ids=lambda k: k["name"])
def test_name_password_and_code_still_sign_in(bestand, konto):
    anmelden(browser(), konto)
    code_wieder_frei()
    anmelden(browser(), konto, konto["name"].upper())


@pytest.mark.parametrize("konto", [k for k in MIT_PASSWORT if k.get("wiederherstellung")], ids=lambda k: k["name"])
def test_a_recovery_code_still_counts(bestand, konto):
    anmelden(browser(), konto, code=konto["wiederherstellung"])


def test_a_wrong_password_and_the_blocked_stay_out(bestand):
    assert browser().post("/api/auth/login", json={"name": "jonas", "password": "not it at all"}).status_code == 401
    gesperrt = next(k for k in KONTEN if k.get("gesperrt"))
    brakes.forget()
    antwort = browser().post("/api/auth/login", json={"name": gesperrt["name"], "password": gesperrt["passwort"]})
    assert antwort.status_code in (401, 403), antwort.text


def test_the_provider_still_signs_in_the_same_account(bestand, anbieter):
    robin = next(k for k in KONTEN if k.get("anbieter"))
    klient = browser()
    zurueck = ueber_anbieter(klient, anbieter, robin["anbieter"])
    assert zurueck.status_code in (302, 303) and "error=" not in zurueck.headers["location"], zurueck.headers
    assert ich(klient)["name"] == "robin.sso"
    assert seite(klient, robin) == robin["text"]


def test_an_open_session_stays(bestand):
    klient = browser()
    klient.cookies.set(SESSION_COOKIE, OFFEN["sitzung_erika"])
    assert ich(klient)["name"] == "erika-muster"


def test_the_api_token_still_speaks_for_its_account(bestand):
    antwort = TestClient(app, base_url=ADRESSE_DER_APP).get(
        "/api/v1/me", headers={"Authorization": f"Bearer {OFFEN['token_jonas']}"})
    assert antwort.status_code == 200 and antwort.json()["name"] == "jonas", antwort.text


# --- The sealed diaries --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("konto", [k for k in MIT_TEXT if k["passwort"]], ids=lambda k: k["name"])
def test_every_sealed_page_still_opens(bestand, konto):
    klient = browser()
    anmelden(klient, konto)
    assert seite(klient, konto) == konto["text"]


def test_the_shared_day_still_opens_for_its_reader(bestand):
    erika = next(k for k in KONTEN if k["name"] == GETEILT["an"])
    klient = browser()
    anmelden(klient, erika)
    antwort = klient.get(f"/api/shared/{konto_id(GETEILT['von'])}/{GETEILT['tag']}")
    assert antwort.status_code == 200, antwort.text
    assert antwort.json()["text"] == GETEILT["text"]


def test_the_operators_link_gives_a_new_password_and_costs_no_page(bestand):
    """The data keys are wrapped with the master key, never with the password: a reset keeps every page."""
    erika = next(k for k in KONTEN if k["name"] == "erika-muster")
    link = OFFEN["link_erika"]
    assert browser().get(f"/api/reset/{link}").status_code == 200
    assert browser().post(f"/api/reset/{link}", json={"password": "Bestand-neu-2026"}).status_code == 204
    klient = browser()
    anmelden(klient, erika, passwort="Bestand-neu-2026")
    assert seite(klient, erika) == erika["text"]
    antwort = klient.get(f"/api/shared/{konto_id(GETEILT['von'])}/{GETEILT['tag']}")
    assert antwort.status_code == 200 and antwort.json()["text"] == GETEILT["text"]


def test_the_link_by_mail_gives_a_new_password_and_costs_no_page(bestand):
    jonas = next(k for k in KONTEN if k["name"] == "jonas")
    assert browser().post(f"/api/reset/{OFFEN['link_jonas']}", json={"password": "Bestand-neu-2026"}).status_code == 204
    klient = browser()
    anmelden(klient, jonas, passwort="Bestand-neu-2026")
    assert seite(klient, jonas) == jonas["text"]


# --- What waits ------------------------------------------------------------------------------------------------------------------


def test_the_open_invitation_still_makes_an_account_with_the_form_of_0_12_0(bestand):
    klient = browser()
    antwort = klient.post(f"/api/invite/{OFFEN['einladung']}", json={"name": "gast", "password": "Bestand-gast-26"})
    assert antwort.status_code == 200, antwort.text
    angemeldet = ich(klient)
    assert (angemeldet["name"], angemeldet["email"]) == ("gast", "gast@example.org")


@pytest.mark.parametrize("konto", EINDEUTIGE_ADRESSE, ids=lambda k: k["name"])
def test_forgot_with_a_unique_address_still_sends_the_link(bestand, post, konto):
    antwort = browser().post("/api/auth/forgot", json={"name": konto["email"].upper()})
    assert antwort.status_code == 202
    for _ in range(50):
        if post:
            break
        time.sleep(0.05)
    assert [m["an"] for m in post] == [konto["email"]]


@pytest.mark.parametrize("konto", DOPPELTE_ADRESSE, ids=lambda k: k["name"])
def test_forgot_by_name_still_reaches_a_shared_address(bestand, post, konto):
    """Rule 3: by the name, the link goes to the account's own address even when another account has it too."""
    assert browser().post("/api/auth/forgot", json={"name": konto["name"]}).status_code == 202
    for _ in range(50):
        if post:
            break
        time.sleep(0.05)
    assert [m["an"].lower() for m in post] == [konto["email"].lower()]


# --- What the module brought ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("konto", EINDEUTIGE_ADRESSE, ids=lambda k: k["name"])
def test_after_the_change_a_unique_address_signs_in(bestand, konto):
    anmelden(browser(), konto, konto["email"].upper())


def test_a_shared_address_signs_nobody_in(bestand):
    for konto in DOPPELTE_ADRESSE:
        antwort = browser().post("/api/auth/login", json={"name": konto["email"], "password": konto["passwort"]})
        assert antwort.status_code in (401, 422)


def test_after_the_change_a_shared_address_gets_no_link(bestand, post):
    """Rule 3. Today the link goes to every account with the address (up to five, ``resets.PER_MAIL``)."""
    for konto in DOPPELTE_ADRESSE:
        assert browser().post("/api/auth/forgot", json={"name": konto["email"]}).status_code == 202
    time.sleep(0.5)
    assert post == []


def test_after_the_change_a_renamed_account_keeps_its_diary_and_its_shares(bestand):
    jonas = next(k for k in KONTEN if k["name"] == "jonas")
    klient = browser()
    anmelden(klient, jonas)
    antwort = klient.put("/api/me/profile", json={"display_name": "", "name": "jonas-neu",
                                                   "password": jonas["passwort"]})
    assert antwort.status_code == 200, antwort.text
    assert ich(klient)["name"] == "jonas-neu"
    assert seite(klient, jonas) == jonas["text"]
    erika = next(k for k in KONTEN if k["name"] == GETEILT["an"])
    leser = browser()
    anmelden(leser, erika)
    assert leser.get(f"/api/shared/{konto_id('jonas-neu')}/{GETEILT['tag']}").json()["text"] == GETEILT["text"]


# --- AFTER_THE_CHANGE (plan E51, point 4) ------------------------------------------------------------------------------
# The only part that may change: how the test reaches what goes out by mail. 0.12.0 caught it at its own mailer
# (``app.services.mailer._send``); since post 1.1.0 every mail goes through the shared post module, and nexdiary has
# no mailer of its own any more. The fixture ``post`` catches the same mails there (``nexpost.testing.catch_mail``,
# the mails sent at once, as ``_send`` saw them), with the same fields: the address (``an``) and the plain text.


class _Gesendet:
    """The mails sent at once, read as the list of before (``[{"an": …, "text": …}]``) while they come in."""

    def __init__(self, caught):
        self._caught = caught

    def _list(self):
        return [{"an": letter.to, "text": letter.text} for letter in self._caught.sent]

    def __iter__(self):
        return iter(self._list())

    def __len__(self):
        return len(self._caught.sent)

    def __bool__(self):
        return bool(self._caught.sent)

    def __eq__(self, other):
        return self._list() == other


@pytest.fixture
def post():
    from app.vendor.nexpost.testing import catch_mail

    with catch_mail() as caught:
        yield _Gesendet(caught)


# --- konten 1.2.0: the language of an account's mails --------------------------------------------------------------------
# 0.12.0 knew no browser language at the account: the column comes with the start, empty for everybody, and an account
# without a language of its own gets its mails in the operator's as before, until a sign-in shows its browser's.

FRANZOESISCH = "fr-CH,fr;q=0.9"


@pytest.fixture
def briefe():
    from app.vendor.nexpost.testing import catch_mail

    with catch_mail() as caught:
        yield caught


def _sprache_der_mail(briefe, konto: dict) -> str:
    """"Forgot your password?" by the account's name: the language the link goes out in."""
    briefe.sent.clear()
    assert browser().post("/api/auth/forgot", json={"name": konto["name"]}).status_code == 202
    for _ in range(50):
        if briefe.sent:
            break
        time.sleep(0.05)
    [brief] = briefe.sent
    assert brief.to.lower() == konto["email"].lower()
    return brief.header("Content-Language")


def _sprachen(name: str) -> tuple[str, str]:
    with SessionLocal() as db:
        zeile = db.scalar(select(Account).where(Account.name == name))
        return zeile.language, zeile.browser_language


def test_konten_1_2_0_the_start_keeps_every_chosen_language_and_knows_no_browser_yet(bestand):
    with SessionLocal() as db:
        zeilen = {zeile.name: (zeile.language, zeile.browser_language) for zeile in db.scalars(select(Account))}
    assert zeilen["betrieb"] == ("de", "")
    assert all(browser_language == "" for _language, browser_language in zeilen.values())


def test_konten_1_2_0_without_a_language_of_its_own_the_mail_speaks_the_operators_as_before(bestand, briefe):
    jonas = next(k for k in KONTEN if k["name"] == "jonas")
    assert _sprachen("jonas") == ("", "")
    assert _sprache_der_mail(briefe, jonas) == "de"


def test_konten_1_2_0_a_sign_in_keeps_the_browsers_language_and_the_mails_speak_it(bestand, briefe):
    jonas = next(k for k in KONTEN if k["name"] == "jonas")
    klient = TestClient(app, base_url=ADRESSE_DER_APP, follow_redirects=False,
                        headers={**TAB, "Accept-Language": FRANZOESISCH})
    anmelden(klient, jonas)
    assert _sprachen("jonas") == ("", "fr")
    assert _sprache_der_mail(briefe, jonas) == "fr"
    # The operator's own language stays where it was, whatever browser it signs in from.
    betrieb = next(k for k in KONTEN if k["name"] == "betrieb")
    anmelden(TestClient(app, base_url=ADRESSE_DER_APP, follow_redirects=False,
                        headers={**TAB, "Accept-Language": FRANZOESISCH}), betrieb)
    assert _sprachen("betrieb") == ("de", "fr")
    kim = next(k for k in KONTEN if k["name"] == "kim")
    assert _sprache_der_mail(briefe, kim) == "de"
