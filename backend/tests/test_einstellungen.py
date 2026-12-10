"""nexdiary's side of the settings pass (plan "Einstellungen", konten 1.1.0): deleting with 30 days to bring an account
back, the storage limit per account that replaces the server's "GB per person" (and what the way of before still does),
the rights as the module's, the sign-in card's rules, "Ready for the internet?" with nexdiary's own points, the theme at
the account, and the additions on a database of 0.12.0."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient

from app import db as database
from app.db import SessionLocal
from app.models import Account, Day
from app.services import quota

from .conftest import PASSWORD, make_account, new_client, purge_now
from .test_konten import _released
from .test_schema import scratch  # noqa: F401 - fixture


def test_a_deleted_account_keeps_its_diary_for_thirty_days_and_comes_back(client: TestClient,
                                                                          operator: Account) -> None:
    anna = make_account("anna")
    with new_client(anna) as browser:
        assert browser.put("/api/days/2026-11-20", json={"title": "Geheim", "text": "Nur fuer mich"}).status_code in (
            200, 201)
    assert client.request("DELETE", f"/api/accounts/{anna.id}", json={"current_password": PASSWORD}).status_code == 204
    listed = {row["name"]: row for row in client.get("/api/accounts").json()}
    assert listed["anna"]["deleted_at"] and listed["anna"]["purge_at"]
    # Gone for everybody: no sign-in, its sessions ended; its page is still there.
    with new_client() as stranger:
        refused = stranger.post("/api/auth/login", json={"name": "anna", "password": PASSWORD})
        assert refused.status_code in (401, 403)
    with SessionLocal() as db:
        assert db.query(Day).filter_by(user_id=anna.id).count() == 1
    back = client.post(f"/api/accounts/{anna.id}/restore", json={"current_password": PASSWORD})
    assert back.status_code == 200, back.text
    with new_client(anna) as browser:
        signed = browser.post("/api/auth/login", json={"name": "anna", "password": PASSWORD})
        assert signed.status_code == 200
        assert browser.get("/api/days/2026-11-20").json()["title"] == "Geheim"


def test_bringing_back_needs_the_password_and_ends_after_the_thirty_days(client: TestClient,
                                                                       operator: Account) -> None:
    anna = make_account("anna")
    assert client.request("DELETE", f"/api/accounts/{anna.id}", json={"current_password": PASSWORD}).status_code == 204
    wrong = client.post(f"/api/accounts/{anna.id}/restore", json={"current_password": PASSWORD + "x"})
    assert wrong.status_code == 401
    purge_now(anna.id)
    gone = client.post(f"/api/accounts/{anna.id}/restore", json={"current_password": PASSWORD})
    assert gone.status_code == 404


def test_the_storage_limit_is_the_accounts_own(client: TestClient, operator: Account) -> None:
    anna, ben = make_account("anna"), make_account("ben")
    assert anna.storage_limit == 5 * quota.GB, "a new account starts with the server's 5 GB of before"
    answer = client.put(f"/api/accounts/{anna.id}/storage-limit", json={"limit": 1000, "current_password": PASSWORD})
    assert answer.status_code == 200 and answer.json()["storage_limit"] == 1000
    with SessionLocal() as db:
        assert quota.limit_bytes(db, anna.id) == 1000
        assert quota.limit_bytes(db, ben.id) == 5 * quota.GB
    # The limit holds for anna alone: a page past it is refused for her, not for ben.
    big = "x" * 4000
    with new_client(anna) as browser:
        refused = browser.put("/api/days/2026-11-20", json={"title": "T", "text": big})
        assert refused.status_code == 409 and refused.json()["detail"]["code"] == "storage_full"
    with new_client(ben) as browser:
        assert browser.put("/api/days/2026-11-20", json={"title": "T", "text": big}).status_code in (200, 201)
    none = client.put(f"/api/accounts/{anna.id}/storage-limit", json={"limit": None, "current_password": PASSWORD})
    assert none.status_code == 200 and none.json()["storage_limit"] is None
    assert client.put(f"/api/accounts/{anna.id}/storage-limit",
                      json={"limit": 1000, "current_password": "wrong one"}).status_code == 401


def test_the_way_of_before_still_sets_one_limit_for_everybody(client: TestClient, operator: Account) -> None:
    anna = make_account("anna")
    assert client.put("/api/settings", json={"storage_per_person_gb": 2}).status_code == 200
    with SessionLocal() as db:
        assert quota.limit_bytes(db, anna.id) == 2 * quota.GB
        assert quota.limit_bytes(db, operator.id) == 2 * quota.GB
        assert quota.default_limit(db) == 2 * quota.GB


def test_storage_for_new_accounts_is_the_default_of_new_ones_only(client: TestClient, operator: Account) -> None:
    anna = make_account("anna")
    # Never saved: the "GB per person" of before (5 from the start), which it took over.
    assert client.get("/api/settings").json()["new_account_storage_gb"] == 5
    saved = client.put("/api/settings", json={"new_account_storage_gb": 2.5})
    assert saved.status_code == 200 and saved.json()["new_account_storage_gb"] == 2.5
    assert saved.json()["storage_per_person_gb"] == 5, "the field of before keeps its value"
    ben = make_account("ben")
    with SessionLocal() as db:
        assert quota.limit_bytes(db, anna.id) == 5 * quota.GB, "an account there keeps its own"
        assert quota.limit_bytes(db, ben.id) == int(2.5 * quota.GB)
    # Empty: no limit for new accounts.
    assert client.put("/api/settings", json={"new_account_storage_gb": 0}).json()["new_account_storage_gb"] == 0
    carl = make_account("carl")
    with SessionLocal() as db:
        assert quota.limit_bytes(db, carl.id) is None and quota.limit_bytes(db, ben.id) == int(2.5 * quota.GB)
    assert client.put("/api/settings", json={"new_account_storage_gb": -1}).status_code == 422
    # The way of before still means everybody, new accounts too (question 5).
    assert client.put("/api/settings", json={"storage_per_person_gb": 3}).json()["new_account_storage_gb"] == 3
    with SessionLocal() as db:
        assert {quota.limit_bytes(db, row.id) for row in (anna, ben, carl, operator)} == {3 * quota.GB}


def test_the_rights_save_through_the_module_and_the_old_answer_stays(client: TestClient, operator: Account) -> None:
    anna = make_account("anna")
    answer = client.put(f"/api/accounts/{anna.id}/permissions", json={"ai_allowed": False})
    assert answer.status_code == 200 and answer.json() == {"ai_allowed": False, "immich_allowed": True}
    with SessionLocal() as db:
        row = db.get(Account, anna.id)
        assert row is not None and row.ai_allowed is False and row.immich_allowed is True


def test_several_operators_and_never_the_last_one(client: TestClient, operator: Account) -> None:
    anna = make_account("anna")
    made = client.put(f"/api/accounts/{anna.id}/role", json={"role": "operator", "current_password": PASSWORD})
    assert made.status_code == 200 and made.json()["role"] == "operator"
    own = client.put(f"/api/accounts/{operator.id}/role", json={"role": "member", "current_password": PASSWORD})
    assert own.status_code == 409 and own.json()["detail"]["code"] == "cannot_demote_self"


def test_the_sign_in_card_keeps_the_operator_from_locking_out(client: TestClient, operator: Account) -> None:
    view = client.get("/api/server/sign-in").json()
    assert view["factor_may_go_on"] is False and view["password_may_go_off"] is False
    refused = client.put("/api/server/sign-in", json={"factor_required": True})
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "own_second_factor_first"
    refused = client.put("/api/server/sign-in", json={"password_login": False})
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "provider_first"
    assert client.put("/api/server/sign-in", json={"passkeys_allowed": False}).json()["passkeys_allowed"] is False


def test_the_second_factor_for_everybody_goes_off_only_with_the_password(client: TestClient,
                                                                         operator: Account) -> None:
    from app.services import totp

    from .conftest import require_second_factor

    with SessionLocal() as db:
        row = db.get(Account, operator.id)
        assert row is not None
        row.totp_secret_enc = totp.seal_seed(totp.generate_seed())
        db.commit()
    require_second_factor(True)
    without = client.put("/api/server/sign-in", json={"factor_required": False})
    assert without.status_code == 401
    done = client.put("/api/server/sign-in", json={"factor_required": False, "current_password": PASSWORD})
    assert done.status_code == 200 and done.json()["factor_required"] is False


def test_ready_for_the_internet_has_nexdiarys_points_in_their_places(client: TestClient, operator: Account) -> None:
    found = client.get("/api/server/readiness").json()
    keys = [point["key"] for point in found["points"]]
    assert keys == ["address", "factorForAll", "ownAccount", "brake", "encryption", "cookies", "proxy",
                    "master_key_saved"]
    saved = next(point for point in found["points"] if point["key"] == "master_key_saved")
    assert saved["state"] == "warn" and saved["title"] == "ready.master_key_saved.title"
    with new_client(make_account("anna")) as member:
        assert member.get("/api/server/readiness").status_code == 403


def test_the_theme_is_kept_at_the_account(client: TestClient, operator: Account) -> None:
    assert client.put("/api/me/theme", json={"theme": "dark"}).json() == {"theme": "dark"}
    assert client.get("/api/auth/me").json()["profile"]["mode"] == "dark"
    assert client.put("/api/me/theme", json={"theme": "purple"}).status_code == 422


def test_a_database_of_0_12_0_gives_every_account_the_limit_it_had(scratch: Path) -> None:  # noqa: F811
    _released(scratch, accounts=2)
    with closing(sqlite3.connect(scratch)) as connection:
        connection.execute("INSERT INTO settings (key, value) VALUES ('storage_per_person_gb', '3')")
        connection.commit()
    database.init_db()
    with closing(sqlite3.connect(scratch)) as connection:
        rows = connection.execute("SELECT storage_limit, deleted_at FROM users ORDER BY name").fetchall()
    assert rows == [(3 * quota.GB, None), (3 * quota.GB, None)]


def test_the_notice_of_a_removed_provider_link_is_a_letter_in_the_accounts_language(client: TestClient,
                                                                                    operator: Account) -> None:
    import json

    from app.models import MailOutbox
    from app.services import notices, settings_service

    with SessionLocal() as db:
        settings_service.save(db, {"smtp_host": "mail.example.com", "smtp_from": "diary@example.com"})
        anna = Account(name="anna", email="anna@example.com", email_confirmed=True, language="de")
        db.add(anna)
        db.commit()
        db.refresh(anna)
        db.expunge(anna)
    notices.provider_unlinked(anna, "tester", "Pocket ID")
    notices.settle()
    with SessionLocal() as db:
        [row] = db.query(MailOutbox).all()
    letter = json.loads(row.letter)
    assert letter["to"] == "anna@example.com" and letter["kind"] == "sign_in_way_removed"
    assert letter["subject"] == "Eine Anmeldeverknüpfung deines nexdiary-Kontos wurde gelöst"
    assert "Pocket ID" in letter["text"] and "cid:logo" in letter["html"]
    assert ["Content-Language", "de"] in letter["headers"]


def test_the_old_key_routes_go_through_the_key_module_in_their_old_form(client: TestClient, operator: Account) -> None:
    assert client.put("/api/settings", json={"api_tokens_allowed": True}).status_code == 200
    made = client.post("/api/api-tokens", json={"name": "nexdeck", "days": 90})
    assert made.status_code == 201, made.text
    token = made.json()["token"]
    assert set(made.json()) == {"token", "secret", "second_factor_pending"}
    assert set(token) == {"id", "name", "level", "prefix", "created_at", "last_used_at", "expires_at", "blocked"}
    # The same key on the card of the module, and the other way round.
    shown = client.get("/api/connections/keys").json()["keys"]
    assert [key["name"] for key in shown] == ["nexdeck"]
    other = client.post("/api/connections/keys", json={"kind": "api", "name": "home assistant", "right": "read"})
    assert other.status_code == 201, other.text
    listed = client.get("/api/api-tokens").json()
    assert [row["name"] for row in listed["tokens"]] == ["nexdeck", "home assistant"]
    assert listed["allowed"] is True and listed["second_factor_pending"] is False
    # The module's refusals under the codes of before.
    for number in range(18):
        assert client.post("/api/api-tokens", json={"name": f"key {number}"}).status_code == 201
    too_many = client.post("/api/api-tokens", json={"name": "one more"})
    assert too_many.status_code == 409 and too_many.json()["detail"]["code"] == "too_many_tokens"
    assert client.post("/api/api-tokens", json={"name": "x", "days": 7}).json()["detail"]["code"] == "invalid_input"
    assert client.delete("/api/api-tokens/999999").json()["detail"]["code"] == "not_found"
    # The operator's list and blocking, as before: the account's name, never the key's.
    every = client.get("/api/admin/api-tokens").json()
    assert len(every) == 20 and {row["account"] for row in every} == {operator.name}
    blocked = client.post(f"/api/admin/api-tokens/{token['id']}/block")
    assert blocked.status_code == 200 and blocked.json()["blocked"] is True and blocked.json()["account"] == operator.name
    on_the_card = {key["id"]: key for key in client.get("/api/connections/keys").json()["keys"]}
    assert on_the_card[token["id"]]["blocked"] is True
    assert client.delete(f"/api/api-tokens/{token['id']}").status_code == 204
    assert len(client.get("/api/api-tokens").json()["tokens"]) == 19


def test_a_deleted_account_gets_no_mail_in_its_thirty_days(client: TestClient, operator: Account) -> None:
    from datetime import UTC, datetime

    from app.models import MailOutbox
    from app.services import kontenpost, notices, settings_service
    from app.services.post_store import PostStore
    from app.vendor import nexkonten

    with SessionLocal() as db:
        settings_service.save(db, {"smtp_host": "mail.example.com", "smtp_from": "diary@example.com"})
        anna = Account(name="anna", email="anna@example.com", email_confirmed=True, language="de",
                       deleted_at=datetime.now(UTC))
        db.add(anna)
        db.commit()
        db.refresh(anna)
        db.expunge(anna)
    notices.provider_unlinked(anna, "tester", "Pocket ID")
    notices.factor_reset(anna, "tester")
    notices.settle()
    with SessionLocal() as db:
        assert db.query(MailOutbox).count() == 0
        assert PostStore(db).recipient(anna.id) is None
        mail = nexkonten.Mail(nexkonten.MAIL_FACTOR_RESET, "anna@example.com", anna.id, "anna", "")
        assert kontenpost.send_now(db, mail) is False
        # Brought back, she hears of it again.
        db.get(Account, anna.id).deleted_at = None  # type: ignore[union-attr]
        db.commit()
        assert PostStore(db).recipient(anna.id) is not None


def test_a_blocked_or_deleted_account_gets_no_push_and_no_immich_until_it_is_back(
        client: TestClient, operator: Account, push_service: object) -> None:
    from app.models import PushDevice
    from app.services import immich_store, push
    from app.services.settings_service import save as save_settings

    from .test_push import sign_up

    anna = make_account("anna")
    with new_client(anna) as browser:
        sign_up(browser, push_service)  # type: ignore[arg-type]

    def pushed() -> int:
        return push.send_to_person(anna.id, lambda lang: push.Message("Hallo", "Text", "/", "probe")).sent

    def immich_held() -> bool:
        """Immich open on the server, anna allowed and not linked: ``immich_not_connected`` while she is in."""
        from app.vendor import neximmich

        with SessionLocal() as db:
            try:
                neximmich.link.usable(immich_store.ImmichStore(db), immich_store.viewer_of(anna))
            except neximmich.ImmichError as refused:
                assert refused.code in ("immich_not_allowed", "immich_not_connected"), refused.code
                return refused.code == "immich_not_allowed"
        raise AssertionError("anna has no link to Immich")

    with SessionLocal() as db:
        save_settings(db, {"immich_allowed": True, "immich_address": "https://photos.example.com"})
    assert pushed() == 1 and not immich_held()
    for out, back in (("block", "unblock"), ("delete", "restore")):
        if out == "block":
            assert client.post(f"/api/accounts/{anna.id}/block", json={"current_password": PASSWORD}).status_code == 204
        else:
            assert client.request("DELETE", f"/api/accounts/{anna.id}",
                                  json={"current_password": PASSWORD}).status_code == 204
        assert pushed() == 0 and immich_held(), out
        with SessionLocal() as db:
            assert db.query(PushDevice).filter_by(user_id=anna.id).count() == 1, "the browser stays signed up"
        answer = client.post(f"/api/accounts/{anna.id}/{back}", json={"current_password": PASSWORD})
        assert answer.status_code in (200, 204), answer.text
        assert pushed() == 1 and not immich_held(), back


def test_mails_pushes_and_answers_name_the_places_of_today(client: TestClient, operator: Account) -> None:
    """E39: what nexdiary sends and answers names the settings as they are called now, never "account settings" or an
    API token."""
    from app.services import notices

    assert "Mein Konto › Sicherheit" in notices.UNLINKED_TEXTS["de"][1]
    assert "My account › Security" in notices.UNLINKED_TEXTS["en"][1]
    assert "Mein Konto › Sicherheit" in notices.UNLINKED_MAIL["de"][1][1]
    assert "My account › Security" in notices.UNLINKED_MAIL["en"][1][1]
    assert "Mon compte › Sécurité" in notices.UNLINKED_TEXTS["fr"][1]
    assert "Mon compte › Sécurité" in notices.UNLINKED_MAIL["fr"][1][1]
    words = str(notices.UNLINKED_TEXTS) + str(notices.UNLINKED_MAIL)
    assert "Kontoeinstellungen" not in words and "account settings" not in words
    answer = client.get("/api/v1/me", headers={"Authorization": "Bearer nxa_nothing"})
    assert answer.json()["detail"]["message"] == "The operator has not switched API keys on."
    assert client.put("/api/settings", json={"api_tokens_allowed": True}).status_code == 200
    answer = client.get("/api/v1/me", headers={"Authorization": "Bearer nxa_nothing"})
    assert answer.json()["detail"] == {"code": "token_invalid", "message": "No valid API key."}


def test_the_security_answer_says_whether_a_passkey_can_be_added(client: TestClient, operator: Account) -> None:
    """konten 1.1.0 (E49): the box "Passkeys" offers "Add a passkey" where the server can add one."""
    from app.services import settings_service

    def can_add(host: str) -> bool:
        return bool(client.get("/api/auth/me", headers={"Host": host}).json()["passkeys_can_add"])

    with SessionLocal() as db:
        settings_service.save(db, {"public_url": ""})
    assert can_add("localhost:8550") is True
    assert can_add("192.168.1.20:8550") is False
    with SessionLocal() as db:
        settings_service.save(db, {"public_url": "https://diary.example.com"})
    assert can_add("192.168.1.20:8550") is True


def test_the_old_way_takes_a_language_as_before(client: TestClient, operator: Account) -> None:
    """E52: the profile language takes exactly what 0.12.0 took (shipped, or a file of the operator that can be read),
    the shared module sprachen changes nothing there; a code without a file stays refused (422) as before."""
    import json

    from app.services import locales

    folder = locales.locales_dir()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "nl.json").write_text(json.dumps({"_meta": {"name": "Nederlands"}, "save": "Opslaan"}), encoding="utf-8")
    (folder / "it.json").write_text("{not json", encoding="utf-8")
    locales.forget()
    try:
        for code in ("de", "en", "nl", ""):
            answer = client.put("/api/me/language", json={"language": code})
            assert answer.status_code == 200, (code, answer.text)
        for code in ("xx", "it", "NL"):
            refused = client.put("/api/me/language", json={"language": code})
            assert refused.status_code == 422 and refused.json()["detail"]["code"] == "unknown_language", code
        # The page's language by header: an added language is known, an unknown one is not.
        named = client.get("/api/auth/me", headers={"X-Nexdiary-Language": "nl"})
        assert named.status_code == 200
    finally:
        for name in ("nl.json", "it.json"):
            (folder / name).unlink(missing_ok=True)
        locales.forget()


def test_a_public_address_on_localhost_with_http_offers_no_passkeys(client: TestClient, operator: Account) -> None:
    """E52: the account module's rule (``passkeys.can_add``): a public address counts alone and only with https, so
    http://localhost as the public address offers no passkeys, on localhost neither (nexdiary offered them before)."""
    from app.services import settings_service

    with SessionLocal() as db:
        settings_service.save(db, {"public_url": "http://localhost:8550"})
    for host in ("localhost:8550", "diary.example.com"):
        assert client.get("/api/auth/me", headers={"Host": host}).json()["passkeys_can_add"] is False, host
        assert client.get("/api/auth/methods", headers={"Host": host}).json()["passkeys"] is False, host
