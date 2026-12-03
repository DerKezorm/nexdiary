"""nexdiary's own parts around the shared account module: the additions to a database of 0.12.0, the switch of the
second factor an installation keeps, the operator's list and acts, the numbers of the question before deleting, the
emergency hammer, and that no key of a diary moves with a new name or a new password."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import db as database
from app.config import get_settings
from app.db import SessionLocal
from app.main import app
from app.models import Account, Day, FormerName, Setting, UserKey
from app.services import settings_service, vault

from .conftest import PASSWORD, TAB, make_account, new_client, purge_now, sign_in
from .test_schema import scratch  # noqa: F401 - fixture

RECORDS = Path(__file__).parent / "schema"
NEW = "A-long-enough-password"


def _released(path: Path, *, accounts: int) -> None:
    """A database as 0.12.0 left it: its schema, ``accounts`` accounts, no row for the second factor."""
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript((RECORDS / "released" / "0.12.0.sql").read_text(encoding="utf-8"))
        connection.execute(f"PRAGMA user_version = {database.SCHEMA_VERSION}")
        for number in range(accounts):
            connection.execute(
                "INSERT INTO users (name, display_name, whats_new_seen, role, sign_in, password_hash, email, "
                "oidc_subject, language, created_at, failed_logins, totp_secret_enc, totp_recovery, totp_last_step, "
                "values_seeded, signed_in_before, passkey_handle, ai_allowed, immich_allowed) VALUES "
                "(?, '', '', 'member', 'oidc', '', ?, '', '', '2026-11-20 08:00:00', 0, '', '', 0, 0, 0, '', 1, 1)",
                (f"p{number}", f"p{number}@example.com"))
        connection.commit()


def test_an_installation_of_0_12_0_keeps_its_second_factor_switch_on(scratch: Path) -> None:  # noqa: F811
    _released(scratch, accounts=2)
    database.init_db()
    with closing(sqlite3.connect(scratch)) as connection:
        row = connection.execute("SELECT value FROM settings WHERE key = 'two_factor_required'").fetchone()
        assert row == ("true",)
        confirmed, proven, source = connection.execute(
            "SELECT email_confirmed, email_proven, email_source FROM users WHERE name = 'p0'").fetchone()
        # konten 1.1.0 (plan E23): addresses of before the update count and are proven; only a new one needs its link.
        assert (confirmed, proven, source) == (1, 1, "provider"), "every address of 0.12.0 counts and is proven"
        assert all(key for (key,) in connection.execute("SELECT device_key FROM users"))
    # A second start writes nothing more, and a saved "off" stays off.
    with closing(sqlite3.connect(scratch)) as connection:
        connection.execute("UPDATE settings SET value = 'false' WHERE key = 'two_factor_required'")
        connection.commit()
    database.init_db()
    with closing(sqlite3.connect(scratch)) as connection:
        assert connection.execute("SELECT value FROM settings WHERE key = 'two_factor_required'").fetchone() == (
            "false",)


def test_an_installation_of_0_12_0_without_accounts_starts_with_the_new_default(scratch: Path) -> None:  # noqa: F811
    _released(scratch, accounts=0)
    database.init_db()
    with closing(sqlite3.connect(scratch)) as connection:
        assert connection.execute("SELECT value FROM settings WHERE key = 'two_factor_required'").fetchone() is None
    assert settings_service.DEFAULTS["two_factor_required"] is False


def test_0_12_0_still_opens_the_database_it_made_after_the_additions(scratch: Path) -> None:  # noqa: F811
    """The way back for one version: no new schema number, and every column added has a default 0.12.0 relies on."""
    _released(scratch, accounts=1)
    database.init_db()
    with closing(sqlite3.connect(scratch)) as connection:
        assert connection.execute("PRAGMA user_version").fetchone() == (database.SCHEMA_VERSION,) == (18,)
        # What 0.12.0 writes, naming only its own columns, still goes in.
        connection.execute(
            "INSERT INTO users (name, display_name, whats_new_seen, role, sign_in, password_hash, email, oidc_subject, "
            "language, created_at, failed_logins, totp_secret_enc, totp_recovery, totp_last_step, values_seeded, "
            "signed_in_before, passkey_handle, ai_allowed, immich_allowed) VALUES ('old', '', '', 'member', "
            "'password', 'x', 'old@example.com', '', '', '2026-11-20 08:00:00', 0, '', '', 0, 0, 0, '', 1, 1)")
        connection.execute("INSERT INTO invites (token_hash, email, created_at, expires_at) VALUES "
                           "('h', '', '2026-11-20 08:00:00', '2026-11-27 08:00:00')")
        connection.execute("INSERT INTO password_resets (account_id, token_hash, created_at, expires_at) VALUES "
                           "(1, 'r', '2026-11-20 08:00:00', '2026-11-21 08:00:00')")
        connection.execute("INSERT INTO auth_sessions (token_hash, account_id, created_at, expires_at, last_seen_at, "
                           "ip, user_agent, uid, remember, stage, provider_checked) VALUES ('t', 1, "
                           "'2026-11-20 08:00:00', '2026-11-21 08:00:00', '2026-11-20 08:00:00', '', '', 'u', 1, "
                           "'full', 0)")
        connection.commit()
        assert connection.execute("SELECT email_confirmed FROM users WHERE name = 'old'").fetchone() == (1,)
        assert connection.execute("SELECT origin FROM password_resets").fetchone() == ("self",)
        assert connection.execute("SELECT kind FROM auth_sessions").fetchone() == ("browser",)


# --- The operator's list ---------------------------------------------------------------------------------------------


def test_the_list_says_what_the_module_needs_and_never_what_is_written(client: TestClient, operator: Account) -> None:
    anna = make_account("anna")
    lou = make_account("lou")
    with SessionLocal() as db:
        for row in (db.get(Account, anna.id), db.get(Account, lou.id)):
            assert row is not None
            row.email = "family@example.com"
        db.commit()
    listed = {row["name"]: row for row in client.get("/api/accounts").json()}
    assert listed["tester"]["self"] is True and listed["anna"]["self"] is False
    assert listed["anna"]["email_duplicate"] is True and listed["tester"]["email_duplicate"] is False
    for key in ("email_confirmed", "has_password", "blocked", "locked", "providers", "pending_email", "avatar",
                "ai_allowed", "immich_allowed", "totp", "passkeys", "last_seen_at"):
        assert key in listed["anna"], key
    assert "profile" not in listed["anna"]


def test_the_question_before_deleting_names_numbers_only(client: TestClient, operator: Account) -> None:
    anna = make_account("anna")
    with new_client(anna) as browser:
        assert browser.put("/api/days/2026-11-20", json={"title": "Geheim", "text": "Nur fuer mich"}).status_code in (
            200, 201)
    counts = client.get(f"/api/accounts/{anna.id}/remove-counts")
    assert counts.status_code == 200 and counts.json() == {"pages": 1, "photos": 0}
    assert "Geheim" not in counts.text and "Nur" not in counts.text
    with new_client(anna) as browser:
        assert browser.get(f"/api/accounts/{operator.id}/remove-counts").status_code == 403


def test_a_deleted_accounts_name_stays_reserved(client: TestClient, operator: Account) -> None:
    anna = make_account("anna")
    assert client.request("DELETE", f"/api/accounts/{anna.id}", json={"current_password": PASSWORD}).status_code == 204
    purge_now(anna.id)
    with SessionLocal() as db:
        assert db.scalar(select(FormerName.name).where(FormerName.account_id.is_(None))) == "anna"
    with new_client(make_account("ben")) as ben:
        taken = ben.put("/api/me/profile", json={"name": "anna", "password": PASSWORD})
        assert taken.status_code == 409 and taken.json()["detail"]["code"] == "name_taken"


def test_the_operator_renames_and_takes_an_address_away_with_the_own_password(
    client: TestClient, operator: Account
) -> None:
    anna = make_account("anna")
    with SessionLocal() as db:
        row = db.get(Account, anna.id)
        assert row is not None
        row.email = "anna@example.com"
        db.commit()
    wrong = client.put(f"/api/accounts/{anna.id}/name", json={"name": "anna-b", "current_password": "not it"})
    assert wrong.status_code == 401
    renamed = client.put(f"/api/accounts/{anna.id}/name", json={"name": "anna-b", "current_password": PASSWORD})
    assert renamed.status_code == 200 and renamed.json()["name"] == "anna-b"
    shown = client.put(f"/api/accounts/{anna.id}/display-name",
                       json={"display_name": "Anna B.", "current_password": PASSWORD})
    assert shown.status_code == 200 and shown.json()["display_name"] == "Anna B."
    gone = client.request("DELETE", f"/api/accounts/{anna.id}/email", json={"current_password": PASSWORD})
    assert gone.status_code == 200 and gone.json()["email"] == ""
    # The old name signs nobody in; the new one does.
    assert new_client().post("/api/auth/login", json={"name": "anna", "password": PASSWORD}).status_code == 401
    assert new_client().post("/api/auth/login", json={"name": "anna-b", "password": PASSWORD}).status_code == 200


def test_sign_out_everywhere_is_not_for_the_own_account_in_the_list(client: TestClient, operator: Account) -> None:
    own = client.post(f"/api/accounts/{operator.id}/sign-out")
    assert own.status_code == 409


# --- The keys of the diaries ---------------------------------------------------------------------------------------


def test_a_new_name_and_a_new_password_leave_the_data_key_as_it_is(client: TestClient) -> None:
    anna = make_account("anna")
    sign_in(client, anna)
    assert client.put("/api/days/2026-11-20", json={"text": "Mein Tag"}).status_code in (200, 201)
    with SessionLocal() as db:
        before = db.scalar(select(UserKey.wrapped_dek).where(UserKey.user_id == anna.id))
    assert before is not None
    renamed = client.put("/api/me/profile", json={"name": "anna-neu", "password": PASSWORD})
    assert renamed.status_code == 200, renamed.text
    assert client.put("/api/auth/password", json={"current": PASSWORD, "new": NEW}).status_code == 204
    with SessionLocal() as db:
        assert db.scalar(select(UserKey.wrapped_dek).where(UserKey.user_id == anna.id)) == before
        assert db.scalar(select(Day.user_id).where(Day.user_id == anna.id)) == anna.id
    assert client.get("/api/days/2026-11-20").json()["text"] == "Mein Tag"
    assert vault.master_key_path().exists()


# --- Signing in -------------------------------------------------------------------------------------------------------


def test_an_address_that_counts_signs_in_and_one_two_accounts_share_does_not(client: TestClient) -> None:
    anna, kim, lou = make_account("anna"), make_account("kim"), make_account("lou")
    with SessionLocal() as db:
        for account, address in ((anna, "Anna@Example.com"), (kim, "family@example.com"), (lou, "family@example.com")):
            row = db.get(Account, account.id)
            assert row is not None
            row.email = address
        db.commit()
    assert new_client().post("/api/auth/login", json={"name": "anna@example.com", "password": PASSWORD}
                             ).json()["name"] == "anna"
    shared = new_client().post("/api/auth/login", json={"name": "family@example.com", "password": PASSWORD})
    assert shared.status_code == 401 and shared.json()["detail"]["code"] == "wrong_credentials"


def test_the_emergency_hammer_asks_nobody_for_a_second_factor(client: TestClient, monkeypatch: pytest.MonkeyPatch
                                                              ) -> None:
    from app.services import totp

    anna = make_account("anna")
    with SessionLocal() as db:
        row = db.get(Account, anna.id)
        assert row is not None
        row.totp_secret_enc = totp.seal_seed(totp.generate_seed())
        db.add(Setting(key="two_factor_required", value=True)) if db.get(Setting, "two_factor_required") is None \
            else None
        db.commit()
    browser = new_client()
    assert browser.post("/api/auth/login", json={"name": "anna", "password": PASSWORD}).json()["second_factor"] is True
    monkeypatch.setattr(get_settings(), "second_factor_off", True)
    browser = new_client()
    signed = browser.post("/api/auth/login", json={"name": "anna", "password": PASSWORD})
    assert signed.status_code == 200 and signed.json()["session_stage"] == "full"
    assert browser.get("/api/auth/me").json()["second_factor_off"] is True


def test_the_answers_keep_the_fields_of_0_12_0(client: TestClient) -> None:
    anna = make_account("anna")
    sign_in(client, anna)
    me = client.get("/api/auth/me").json()
    for key in ("id", "name", "display_name", "role", "sign_in", "email", "language", "two_factor", "totp", "passkeys",
                "two_factor_recovery_left", "avatar", "profile", "ai_allowed", "immich_allowed", "session_stage",
                "second_factor_setup_required", "second_factor_required", "mail"):
        assert key in me, key
    with TestClient(app, base_url="http://testserver", headers=TAB) as fresh:
        assert set(fresh.get("/api/auth/methods").json()) == {"password", "providers", "passkeys", "forgot"}


def _waiting_for_the_app(account_id: int) -> tuple[int, int]:
    from app.models import AppCode, AppPairing

    with SessionLocal() as db:
        return (len(db.scalars(select(AppPairing.id).where(AppPairing.account_id == account_id)).all()),
                len(db.scalars(select(AppCode.code_hash).where(AppCode.account_id == account_id)).all()))


@pytest.mark.parametrize("way", ["block", "delete"])
def test_an_account_shut_out_leaves_no_code_for_the_app_waiting(client: TestClient, operator: Account,
                                                                 way: str) -> None:
    """As nextasks: blocking or deleting takes the QR codes and the one-time codes of the sign-in nobody used yet;
    they would only be refused, but nothing of the account waits for a device while it is out."""
    anna = make_account("anna")
    with new_client(anna) as browser:
        assert browser.post("/api/app-pairing", json={}).status_code == 201
        connected = browser.post("/api/app-connect", json={"state": "s" * 32, "challenge": "c" * 43})
        assert connected.status_code == 200, connected.text
    assert _waiting_for_the_app(anna.id) == (1, 1)
    if way == "block":
        shut = client.post(f"/api/accounts/{anna.id}/block", json={"current_password": PASSWORD})
    else:
        shut = client.request("DELETE", f"/api/accounts/{anna.id}", json={"current_password": PASSWORD})
    assert shut.status_code == 204, shut.text
    assert _waiting_for_the_app(anna.id) == (0, 0)
