"""Sign-in through providers as nexdiary puts it around the shared module (``vendor/nexoidc``): what the contract tests
in ``tests/nexoidc`` cannot see because it is nexdiary's own. The second factor with its session stages, the device
cookie, the brake, the routes beside the entries, the scheme from a proxy, the public address, "Ready for the
internet?", the operator's unlinking, and above all: a sign-in through a provider opens the diary of exactly the account
its link names, and nothing about providers ever touches a person's data key."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from typing import Any
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.config import get_settings
from app.db import SessionLocal
from app.main import app
from app.middleware import ForwardedProtoMiddleware, forwarded_proto
from app.models import SIGN_IN_OIDC, Account, AuthSession, OidcLink, OidcProvider, UserKey, utcnow
from app.security import DEVICE_COOKIE, SESSION_COOKIE, decrypt_secret, encrypt_secret, start_session
from app.services import apitokens, kontenpost, mcp_store, notices, oidc_store, settings_service, totp, verbinden_store
from app.vendor.nexoidc import secret_context
from app.vendor.nexoidc.config import current

from .conftest import PASSWORD, TAB, make_account, require_second_factor, sign_in
from .oidc_helpers import (
    FakeProvider,
    add_provider,
    come_back,
    configure,
    error_in,
    fresh_browser,
    link,
    location,
    sign_in_via_oidc,
    start,
)
from .test_passkeys import ORIGIN, SoftKey, add_key, passkey_sign_in

DAY = "2026-10-01"


@pytest.fixture
def boss(client: TestClient) -> Account:
    """The signed-in operator ``boss``, with a second factor of its own (so that "Require a second factor" can go on)."""
    row = make_account("boss", "operator")
    with SessionLocal() as db:
        stored = db.get(Account, row.id)
        assert stored is not None
        stored.totp_secret_enc = totp.seal_seed(totp.generate_seed())
        db.commit()
    sign_in(client, row)
    return row


def link_directly(name: str, slug: str, subject: str) -> None:
    """A link of the account ``name`` at the entry ``slug``, as the module would have made it."""
    with SessionLocal() as db:
        store = oidc_store.SqlStore(db)
        entry = store.provider_by_slug(slug)
        account = db.scalar(select(Account).where(Account.name == name))
        assert entry is not None and account is not None
        db.add(OidcLink(provider_id=entry.id, subject=subject, account_id=account.id, issuer=entry.issuer))
        db.commit()


def me_of(browser: TestClient) -> dict[str, Any]:
    answer = browser.get("/api/auth/me")
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def provider_only(name: str) -> Account:
    with SessionLocal() as db:
        row = Account(name=name, role="member", sign_in=SIGN_IN_OIDC, password_hash="")
        db.add(row)
        db.commit()
        db.expunge(row)
    return row


# --- The second factor ("Require a second factor") ----------------------------------------


def test_through_a_provider_that_checks_it_a_password_account_is_not_sent_to_set_one_up_but_with_its_password_it_is(
    client: TestClient, boss: Account, provider: FakeProvider
) -> None:
    configure(client, provider, auto_create=False, trusts_second_factor=True)
    make_account("alex")
    link_directly("alex", "sso", "person-1")
    require_second_factor()
    browser = fresh_browser()
    answer = sign_in_via_oidc(browser, provider, sub="person-1")
    assert location(answer) == "/"
    seen = me_of(browser)
    assert seen["name"] == "alex" and seen["session_stage"] == "full" and seen["second_factor_setup_required"] is False
    assert browser.get(f"/api/days/{DAY}").status_code == 404, "the diary is open: the day just does not exist yet"
    # The same account with its password: sent to set one up, as before.
    other = fresh_browser()
    signed = other.post("/api/auth/login", json={"name": "alex", "password": PASSWORD})
    assert signed.status_code == 200 and signed.json()["session_stage"] == "setup"
    held = other.get(f"/api/days/{DAY}")
    assert held.status_code == 403 and held.json()["detail"]["code"] == "second_factor_setup_required"


def test_through_a_provider_that_does_not_check_it_a_password_account_sets_one_up_and_one_with_a_factor_gives_the_code(
    client: TestClient, boss: Account, provider: FakeProvider
) -> None:
    configure(client, provider, auto_create=False, trusts_second_factor=False)
    make_account("alex")
    link_directly("alex", "sso", "person-1")
    require_second_factor()
    browser = fresh_browser()
    answer = sign_in_via_oidc(browser, provider, sub="person-1")
    assert location(answer) == "/login", "a password account without a factor sets one up first"
    assert me_of(browser)["session_stage"] == "setup"
    # With a factor of its own: the code is asked, nothing opens before.
    with SessionLocal() as db:
        row = db.scalar(select(Account).where(Account.name == "alex"))
        assert row is not None
        row.totp_secret_enc = totp.seal_seed(totp.generate_seed())
        db.commit()
    later = fresh_browser()
    answer = sign_in_via_oidc(later, provider, sub="person-1")
    assert location(answer) == "/login?step=code"
    assert later.get("/api/auth/me").status_code == 401


@pytest.mark.parametrize("trusts", [True, False])
def test_an_account_through_providers_only_sets_up_a_passkey_unless_its_provider_is_trusted_with_the_factor(
    client: TestClient, boss: Account, provider: FakeProvider, trusts: bool
) -> None:
    """konten 1.4.0 (E70): with a public https address an account without a password owes a passkey like every other;
    a provider whose entry checks the second factor spares that session."""
    settings_service_save({"public_url": "https://diary.example.com"})
    configure(client, provider, auto_create=False, trusts_second_factor=trusts)
    provider_only("olga")
    link_directly("olga", "sso", "person-1")
    require_second_factor()
    # The cookies of the sign-in go out secure where the public address is https.
    browser = TestClient(app, base_url="https://testserver", follow_redirects=False, headers=TAB)
    answer = sign_in_via_oidc(browser, provider, sub="person-1")
    seen = me_of(browser)
    if trusts:
        assert location(answer) == "/"
        assert seen["name"] == "olga" and seen["session_stage"] == "full" and seen["second_factor_setup_required"] is False
        assert seen["factor_state"] == "none"
    else:
        assert location(answer) == "/login", "the sign-in page sends it to add a passkey"
        assert seen["session_stage"] == "setup" and seen["second_factor_setup_required"] is True
        assert seen["factor_state"] == "required"
        held = browser.get(f"/api/days/{DAY}")
        assert held.status_code == 403 and held.json()["detail"]["code"] == "second_factor_setup_required"


def test_an_account_through_providers_only_is_never_sent_to_set_one_up_without_an_https_address(
    client: TestClient, boss: Account, provider: FakeProvider
) -> None:
    configure(client, provider, auto_create=False, trusts_second_factor=False)
    provider_only("olga")
    link_directly("olga", "sso", "person-1")
    require_second_factor()
    browser = fresh_browser()
    answer = sign_in_via_oidc(browser, provider, sub="person-1")
    assert location(answer) == "/"
    seen = me_of(browser)
    assert seen["name"] == "olga" and seen["session_stage"] == "full" and seen["second_factor_setup_required"] is False


def test_tokens_of_an_account_sheltered_by_its_provider_wait_for_its_own_factor_and_say_so(
    client: TestClient, boss: Account, provider: FakeProvider
) -> None:
    configure(client, provider, auto_create=False, trusts_second_factor=True)
    settings_service_save({"api_tokens_allowed": True})
    make_account("alex")
    link_directly("alex", "sso", "person-1")
    require_second_factor()
    browser = fresh_browser()
    sign_in_via_oidc(browser, provider, sub="person-1")
    made = browser.post("/api/api-tokens", json={"name": "Dashboard"})
    assert made.status_code == 201 and made.json()["second_factor_pending"] is True
    assert browser.get("/api/api-tokens").json()["second_factor_pending"] is True
    with SessionLocal() as db:
        assert apitokens.authenticate(db, made.json()["secret"]) is None


def settings_service_save(values: dict[str, Any]) -> None:
    with SessionLocal() as db:
        settings_service.save(db, values)


# --- konten 1.4.0, round 2: the passkey after a provider, devices and keys of an account without a password -----------


def https_browser() -> TestClient:
    """A browser under the public https address, where passkeys can be added (the sign-in cookies go out secure)."""
    return TestClient(app, base_url="https://testserver", follow_redirects=False, headers=TAB)


def session_of(row: Account, *, provider_checked: bool = False) -> TestClient:
    """A browser with a full session of ``row`` begun a moment ago (``provider_checked``: through a provider whose
    entry checks the second factor itself)."""
    with SessionLocal() as db:
        stored = db.get(Account, row.id)
        assert stored is not None
        token = start_session(db, stored, "127.0.0.1", "tests", provider_checked=provider_checked)
    browser = https_browser()
    browser.cookies.set(SESSION_COOKIE, token)
    return browser


def with_passkey(row: Account, password: str = "") -> SoftKey:
    """``row`` adds a passkey in a session of its own (its recovery codes come with it)."""
    key = SoftKey()
    added = add_key(session_of(row), key, password=password)
    assert added.status_code == 201, added.text
    return key


def pair_device(browser: TestClient) -> str:
    """The app paired with the QR code of ``browser``'s account: the device's key."""
    started = browser.post("/api/app-pairing", json={})
    assert started.status_code == 201, started.text
    with TestClient(app, base_url="http://testserver") as device:
        picked = device.post(f"/api/app/1/pairing/{started.json()['id']}/key",
                             json={"secret": started.json()["secret"], "device_name": "Phone", "device_kind": "ios"})
        assert picked.status_code == 200, picked.text
    return str(picked.json()["token"])


def device_answer(token: str) -> Any:
    with TestClient(app, base_url="http://testserver") as device:
        return device.get("/api/app/1/me", headers={"Authorization": f"Bearer {token}"})


def no_recovery_codes(name: str) -> None:
    with SessionLocal() as db:
        row = db.scalar(select(Account).where(Account.name == name))
        assert row is not None
        row.totp_recovery = ""
        db.commit()


@pytest.mark.parametrize("trusts", [False, True])
def test_after_a_provider_an_account_without_a_password_gives_its_passkey_unless_the_provider_checks_it(
    client: TestClient, boss: Account, provider: FakeProvider, trusts: bool
) -> None:
    """As after the password (``common.next_step``): a passkey is the second step after a provider that is not trusted
    with the second factor; the code field stays while recovery codes are left; a trusted provider lets it in."""
    settings_service_save({"public_url": ORIGIN})
    configure(client, provider, auto_create=False, trusts_second_factor=trusts)
    olga = provider_only("olga")
    link_directly("olga", "sso", "person-1")
    key = with_passkey(olga)
    require_second_factor()
    browser = https_browser()
    answer = sign_in_via_oidc(browser, provider, sub="person-1")
    if trusts:
        assert location(answer) == "/"
        assert me_of(browser)["session_stage"] == "full"
        return
    assert location(answer) == "/login?step=code&passkey=1", "recovery codes left: the code field stays"
    assert browser.get("/api/auth/me").status_code == 401, "nothing opens before the passkey"
    no_recovery_codes("olga")
    later = https_browser()
    answer = sign_in_via_oidc(later, provider, sub="person-1")
    assert location(answer) == "/login?step=code&passkey=1&code=0"
    assert later.get("/api/auth/me").status_code == 401
    done, _ = passkey_sign_in(later, key)
    assert done.status_code == 200, done.text
    assert done.json()["name"] == "olga" and done.json()["session_stage"] == "full"
    assert later.get(f"/api/days/{DAY}").status_code == 404, "the diary is open: the day just does not exist yet"


def test_after_a_provider_that_does_not_check_it_a_password_account_with_a_passkey_alone_waits_for_it(
    client: TestClient, boss: Account, provider: FakeProvider
) -> None:
    settings_service_save({"public_url": ORIGIN})
    configure(client, provider, auto_create=False, trusts_second_factor=False)
    alex = make_account("alex")
    link_directly("alex", "sso", "person-1")
    key = with_passkey(alex, PASSWORD)
    require_second_factor()
    browser = https_browser()
    answer = sign_in_via_oidc(browser, provider, sub="person-1")
    assert location(answer) == "/login?step=code&passkey=1"
    assert browser.get("/api/auth/me").status_code == 401
    done, _ = passkey_sign_in(browser, key)
    assert done.status_code == 200 and done.json()["session_stage"] == "full", done.text


@pytest.mark.parametrize("untrusted_too", [False, True])
def test_devices_and_keys_of_an_account_linked_to_trusted_providers_only_stay_where_a_factor_is_required(
    client: TestClient, boss: Account, provider: FakeProvider, untrusted_too: bool
) -> None:
    """konten 1.4.0 (``trusted_providers_only``): an account without a password whose every provider checks the second
    factor itself keeps its paired devices and keys as its sign-ins; one more provider that does not check it, and
    they wait for a factor of its own as before."""
    settings_service_save({"public_url": ORIGIN, "api_tokens_allowed": True})
    configure(client, provider, auto_create=False, trusts_second_factor=True)
    olga = provider_only("olga")
    link_directly("olga", "sso", "person-1")
    if untrusted_too:
        other = provider.network.add(FakeProvider("https://other.example.com"))  # type: ignore[attr-defined]
        add_provider(client, other, slug="other", label="Other", trusts_second_factor=False)
        link_directly("olga", "other", "person-2")
    browser = session_of(olga, provider_checked=True)
    device = pair_device(browser)
    made = browser.post("/api/api-tokens", json={"name": "Dashboard"})
    assert made.status_code == 201, made.text
    require_second_factor()
    assert me_of(browser)["factor_state"] == "none"
    held = device_answer(device)
    with SessionLocal() as db:
        token_caller = apitokens.authenticate(db, made.json()["secret"])
        mcp_may = mcp_store.McpStore(db).account_may(olga.id)
    if untrusted_too:
        assert held.status_code == 401 and held.json()["detail"]["code"] == "second_factor_required", held.text
        assert token_caller is None and mcp_may is False
    else:
        assert held.status_code == 200, held.text
        assert token_caller is not None and mcp_may is True


def test_a_held_account_without_a_password_makes_no_key_that_works_and_its_devices_wait(
    client: TestClient, boss: Account, provider: FakeProvider
) -> None:
    """Devices and keys follow ``factor.state`` without a provider (as in every app): an account without a password
    that owes a passkey cannot make an API key that works at once, and its paired devices wait for the factor."""
    settings_service_save({"public_url": ORIGIN, "api_tokens_allowed": True})
    configure(client, provider, auto_create=False, trusts_second_factor=False)
    olga = provider_only("olga")
    link_directly("olga", "sso", "person-1")
    browser = session_of(olga)
    device = pair_device(browser)
    require_second_factor()
    assert me_of(browser)["factor_state"] == "required"
    made = browser.post("/api/api-tokens", json={"name": "Dashboard"})
    assert made.status_code == 201 and made.json()["second_factor_pending"] is True, made.text
    held = device_answer(device)
    assert held.status_code == 401 and held.json()["detail"]["code"] == "second_factor_required", held.text
    with SessionLocal() as db:
        assert apitokens.authenticate(db, made.json()["secret"]) is None
        assert mcp_store.McpStore(db).account_may(olga.id) is False
        assert verbinden_store.VerbindenStore(db).account_may(olga.id) is False
    refused = browser.post("/api/app-pairing", json={})
    assert refused.status_code >= 400, "no new device while the factor is owed"


# --- The device cookie, the brake, the routes -------------------------------------------------------------------------


def test_the_device_cookie_of_a_provider_sign_in_lies_where_every_return_comes_back(
    client: TestClient, boss: Account, provider: FakeProvider
) -> None:
    configure(client, provider, auto_create=True)
    browser = fresh_browser()
    answer = sign_in_via_oidc(browser, provider, sub="person-1", preferred_username="newcomer")
    paths = sorted(line.lower().split("path=")[1].split(";")[0] for line in answer.headers.get_list("set-cookie")
                   if line.startswith(DEVICE_COOKIE + "="))
    assert paths == ["/api/auth", "/api/oidc"]


def test_a_return_without_an_attempt_of_ours_never_costs_its_sender_a_try(
    client: TestClient, boss: Account, provider: FakeProvider
) -> None:
    """A bare ``?error=``, a slug nobody has, a made-up cookie: free for anybody to send. Counted, they would let a
    stranger lock everybody behind one proxy out of signing in through a provider."""
    configure(client, provider)
    stranger = fresh_browser()
    for _ in range(40):
        assert error_in(stranger.get("/api/oidc/sso/callback?error=access_denied")) == "oidc_provider_error"
        assert error_in(stranger.get("/api/oidc/nobody/callback?code=x&state=y")) == "oidc_not_configured"
        stranger.cookies.set("nexdiary_oidc", "made-up", path="/api/oidc")
        assert error_in(stranger.get("/api/oidc/sso/callback?code=x&state=y")) == "oidc_state_mismatch"
    assert "error=" not in start(fresh_browser())
    assert location(sign_in_via_oidc(fresh_browser(), provider, sub="person-1", preferred_username="newcomer")) == "/"


def test_the_entry_named_authentik_reaches_its_own_routes_beside_the_fixed_ones(
    client: TestClient, boss: Account, provider: FakeProvider
) -> None:
    add_provider(client, provider, slug="authentik", label="authentik", auto_create=True)
    assert client.get("/api/oidc/authentik/address").status_code == 200, "the operator's fixed route"
    browser = fresh_browser()
    answer = sign_in_via_oidc(browser, provider, slug="authentik", sub="person-1", preferred_username="newcomer")
    assert location(answer) == "/" and me_of(browser)["name"] == "newcomer"
    member = fresh_browser()
    sign_in(member, make_account("alex"))
    linking = member.post("/api/oidc/authentik/link", json={"password": PASSWORD})
    assert linking.status_code == 200 and "url" in linking.json()


# --- The scheme from a proxy (module README "Hinter einem Proxy") -----------------------------------------------------


def test_the_scheme_counts_only_from_a_trusted_proxy_and_then_its_rightmost_value(monkeypatch: pytest.MonkeyPatch) -> None:
    def scope(peer: str, *values: str, kind: str = "http") -> dict[str, Any]:
        return {"type": kind, "client": (peer, 1234), "headers": [(b"x-forwarded-proto", v.encode()) for v in values]}

    monkeypatch.setattr(get_settings(), "trusted_proxies", "")
    assert ForwardedProtoMiddleware._scheme(scope("10.0.0.2", "https")) == "", "nobody is trusted from the start"
    monkeypatch.setattr(get_settings(), "trusted_proxies", "10.0.0.2")
    assert ForwardedProtoMiddleware._scheme(scope("203.0.113.5", "https")) == "", "a stranger is not believed"
    assert ForwardedProtoMiddleware._scheme(scope("10.0.0.2", "https")) == "https"
    assert ForwardedProtoMiddleware._scheme(scope("10.0.0.2", "https, http")) == "http", "the rightmost value"
    assert ForwardedProtoMiddleware._scheme(scope("10.0.0.2", "http", "HTTPS")) == "https", "the last line, any case"
    assert ForwardedProtoMiddleware._scheme(scope("10.0.0.2", "javascript")) == ""
    assert ForwardedProtoMiddleware._scheme(scope("10.0.0.2", "https", kind="websocket")) == "wss"
    assert ForwardedProtoMiddleware._scheme(scope("10.0.0.2", "http", kind="websocket")) == "ws"
    assert forwarded_proto([(b"x-forwarded-proto", b"https, http")]) == "http"


def test_behind_a_trusted_proxy_the_authentik_card_sees_https(
    client: TestClient, boss: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "trusted_proxies", "10.0.0.2")
    with TestClient(app, base_url="http://diary.example.com", client=("10.0.0.2", 4000),
                    headers={"X-Nexdiary-Client": "tab-proxytest"}) as behind:
        sign_in(behind, boss)
        seen = behind.get("/api/oidc/authentik/address", headers={"X-Forwarded-Proto": "http, https"}).json()
    assert seen["seen"].startswith("https://diary.example.com")


# --- The public address -----------------------------------------------------------------------------------------------


def test_emptying_the_public_address_asks_first_while_a_provider_by_hand_is_on(
    client: TestClient, boss: Account, provider: FakeProvider
) -> None:
    settings_service_save({"public_url": "https://diary.example.com"})
    configure(client, provider)
    asked = client.put("/api/settings", json={"public_url": ""})
    assert asked.status_code == 409 and asked.json()["detail"]["code"] == "public_url_change"
    assert asked.json()["detail"]["hand"] == 1
    with SessionLocal() as db:
        assert settings_service.get(db, "public_url") == "https://diary.example.com", "nothing saved before the answer"
    done = client.put("/api/settings", json={"public_url": "", "confirm_address": True})
    assert done.status_code == 200 and done.json()["public_url"] == ""


def test_password_sign_in_goes_off_only_while_a_provider_is_on(
    client: TestClient, boss: Account, provider: FakeProvider
) -> None:
    refused = client.put("/api/settings", json={"password_login": False})
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "provider_first"
    entry = configure(client, provider, enabled=False)
    assert client.put("/api/settings", json={"password_login": False}).status_code == 409, "an entry that is off"
    client.put(f"/api/oidc/admin/providers/{entry['id']}", json={
        "label": "Test SSO", "issuer": provider.issuer, "client_id": provider.client_id, "enabled": True})
    assert client.put("/api/settings", json={"password_login": False}).status_code == 200


# --- "Ready for the internet?" --------------------------------------------------------------------------------------


def test_ready_for_the_internet_names_the_providers_that_check_the_second_factor(
    client: TestClient, boss: Account, provider: FakeProvider
) -> None:
    require_second_factor()

    def two_factor() -> dict[str, Any]:
        points = client.get("/api/settings/readiness").json()["points"]
        return next(point for point in points if point["key"] == "two_factor")

    assert two_factor()["state"] == "ok"
    entry = configure(client, provider, trusts_second_factor=False)
    assert two_factor()["state"] == "ok", "the code is asked after this provider"
    client.put(f"/api/oidc/admin/providers/{entry['id']}", json={
        "label": "Test SSO", "issuer": provider.issuer, "client_id": provider.client_id, "trusts_second_factor": True})
    point = two_factor()
    assert point["state"] == "warn" and point["values"]["providers"] == "Test SSO"
    require_second_factor(False)
    assert two_factor()["state"] == "bad"


def test_ready_for_the_internet_does_not_count_a_provider_that_is_switched_off(
    client: TestClient, boss: Account, provider: FakeProvider
) -> None:
    require_second_factor()
    entry = configure(client, provider, trusts_second_factor=True)

    def two_factor() -> dict[str, Any]:
        points = client.get("/api/settings/readiness").json()["points"]
        return next(point for point in points if point["key"] == "two_factor")

    assert two_factor()["state"] == "warn"
    off = client.put(f"/api/oidc/admin/providers/{entry['id']}", json={
        "label": "Test SSO", "issuer": provider.issuer, "client_id": provider.client_id,
        "trusts_second_factor": True, "enabled": False})
    assert off.status_code == 200 and off.json()["enabled"] is False
    assert two_factor() == {"key": "two_factor", "state": "ok", "values": {}}, "nobody comes in through it"


# --- The operator takes a link ----------------------------------------------------------------------------------------


def test_the_operator_takes_a_link_only_with_the_own_password_and_the_person_is_told(
    client: TestClient, boss: Account, provider: FakeProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    told: list[tuple[str, str, str]] = []
    monkeypatch.setattr(notices, "provider_unlinked", lambda account, by, label: told.append((account.name, by, label)))
    entry = configure(client, provider)
    alex = make_account("alex")
    link_directly("alex", "sso", "person-1")
    path = f"/api/oidc/admin/accounts/{alex.id}/links/{entry['id']}"
    wrong = client.request("DELETE", path, json={"current_password": "not the password"})
    assert wrong.status_code == 401 and told == []
    marks = {row["name"]: row["providers"] for row in client.get("/api/accounts").json()}
    assert [mark["label"] for mark in marks["alex"]] == ["Test SSO"]
    assert client.request("DELETE", path, json={"current_password": PASSWORD}).status_code == 204
    assert told == [("alex", "boss", "Test SSO")]
    assert client.get("/api/accounts").json()[-1]["providers"] == []


# --- The diaries behind the links (Verschlüsselung je Person) ---------------------------------------------------------


@pytest.fixture
def two_diaries(client: TestClient, boss: Account, provider: FakeProvider) -> Iterator[dict[str, Any]]:
    """alex and bob, each with a page of their own; bob has the address and the name the provider will send."""
    configure(client, provider, auto_create=True)
    pages = {}
    for name, email in (("alex", "alex@example.com"), ("bob", "shared@example.com")):
        row = make_account(name)
        with SessionLocal() as db:
            stored = db.get(Account, row.id)
            assert stored is not None
            stored.email = email
            db.commit()
        browser = fresh_browser()
        sign_in(browser, row)
        text = f"Nur für {name}: {name}-geheim"
        assert browser.put(f"/api/days/{DAY}", json={"text": text}).status_code == 200
        pages[name] = text
    link_directly("alex", "sso", "person-1")
    yield pages


def keys() -> dict[int, bytes]:
    with SessionLocal() as db:
        return {row.user_id: bytes(row.wrapped_dek) for row in db.scalars(select(UserKey))}


def test_a_provider_sign_in_opens_the_diary_of_the_linked_account_and_no_other(
    two_diaries: dict[str, Any], provider: FakeProvider
) -> None:
    before = keys()
    # The identity has bob's address (confirmed, even) and bob's name: it is alex all the same, by its link.
    browser = fresh_browser()
    answer = sign_in_via_oidc(browser, provider, sub="person-1", preferred_username="bob", email="shared@example.com",
                              email_verified=True)
    assert location(answer) == "/" and me_of(browser)["name"] == "alex"
    assert browser.get(f"/api/days/{DAY}").json()["text"] == two_diaries["alex"]
    assert "bob-geheim" not in browser.get("/api/days").text
    assert keys() == before


def test_no_address_name_or_invitation_address_reaches_the_key_of_another_account(
    client: TestClient, two_diaries: dict[str, Any], provider: FakeProvider
) -> None:
    before = keys()
    # A new identity with bob's address and name: a new account (auto_create), its own empty diary, never bob's.
    browser = fresh_browser()
    answer = sign_in_via_oidc(browser, provider, sub="stranger-1", preferred_username="bob",
                              email="shared@example.com", email_verified=True)
    assert location(answer) == "/"
    seen = me_of(browser)
    assert seen["name"] == "bob-2" and seen["email"] == "", "the address another account has never moves"
    assert browser.get(f"/api/days/{DAY}").status_code == 404
    assert browser.get("/api/days").json() == [] or "bob-geheim" not in browser.get("/api/days").text
    # An invitation to bob's address is refused since the shared account module (an address belongs to one account);
    # one without an address, followed with bob's address at the provider: a new account again, never bob.
    taken = client.post("/api/invites", json={"days": 7, "email": "shared@example.com"})
    assert taken.status_code == 409 and taken.json()["detail"]["code"] == "email_taken"
    invite = client.post("/api/invites", json={"days": 7}).json()["link"].rsplit("/", 1)[1]
    invited = fresh_browser()
    answer = sign_in_via_oidc(invited, provider, invite=invite, sub="stranger-2", preferred_username="bob",
                              email="shared@example.com")
    assert location(answer) == "/"
    assert me_of(invited)["name"] == "bob-3" and invited.get(f"/api/days/{DAY}").status_code == 404
    old = {key: value for key, value in keys().items() if key in before}
    assert old == before, "the keys of alex and bob stay as they were"


def test_unlinking_another_issuer_and_the_migration_leave_every_data_key_as_it_was(
    client: TestClient, two_diaries: dict[str, Any], provider: FakeProvider
) -> None:
    before = keys()
    entry = client.get("/api/oidc/admin/providers").json()[0]
    alex = next(row for row in client.get("/api/accounts").json() if row["name"] == "alex")
    assert client.request("DELETE", f"/api/oidc/admin/accounts/{alex['id']}/links/{entry['id']}",
                          json={"current_password": PASSWORD}).status_code == 204
    link_directly("alex", "sso", "person-1")
    other = provider.network.add(FakeProvider("https://other.example.com"))  # type: ignore[attr-defined]
    changed = client.put(f"/api/oidc/admin/providers/{entry['id']}", json={
        "label": "Test SSO", "issuer": other.issuer, "client_id": other.client_id, "client_secret": other.client_secret})
    assert changed.status_code == 200 and changed.json()["dropped"] == 1
    oidc_store.migrate_settings(backup=False)
    oidc_store.migrate_settings(backup=False)
    assert keys() == before
    browser = fresh_browser()
    sign_in(browser, make_account("carol"))
    for name in ("alex", "bob"):
        with SessionLocal() as db:
            row = db.scalar(select(Account).where(Account.name == name))
            assert row is not None
        owner = fresh_browser()
        sign_in(owner, row)
        assert owner.get(f"/api/days/{DAY}").json()["text"] == two_diaries[name]


# --- The migration of 0.6's one provider -----------------------------------------------------------------------------


def legacy(provider: FakeProvider, *, trusted: bool, subjects: dict[str, str]) -> None:
    """As 0.6 kept its provider: the settings (the secret sealed without a context), the switch, the column."""
    settings_service_save({
        "oidc_issuer": provider.issuer,
        "oidc_client_id": provider.client_id,
        "oidc_client_secret_enc": encrypt_secret(provider.client_secret),
        "oidc_provider_name": "authentik",
        "oidc_second_factor_by_provider": trusted,
        "oidc_list_migrated": False,
    })
    with SessionLocal() as db:
        for name, subject in subjects.items():
            row = db.scalar(select(Account).where(Account.name == name))
            assert row is not None
            row.oidc_subject = subject
        db.commit()


@pytest.mark.parametrize("trusted", [False, True])
def test_the_migrated_entry_keeps_how_0_6_treated_the_second_factor(
    client: TestClient, boss: Account, provider: FakeProvider, trusted: bool
) -> None:
    make_account("alex")
    legacy(provider, trusted=trusted, subjects={"alex": "person-1"})
    oidc_store.migrate_settings(backup=False)
    with SessionLocal() as db:
        entry = oidc_store.SqlStore(db).provider_by_slug("oidc")
        assert entry is not None and entry.trusts_second_factor is trusted and entry.label == "authentik"
        row = db.scalar(select(provider_secret_column()))
        # The secret sealed anew, under the context of the entry: without it, it opens nothing.
        assert decrypt_secret(row, secret_context(entry.id)) == provider.client_secret
        assert decrypt_secret(row) == ""
        # The way back: in full only when the provider is trusted (an entry that asks the code is "off" for 0.6).
        assert bool(settings_service.get(db, "oidc_second_factor_by_provider")) is trusted
        assert bool(settings_service.get(db, "oidc_client_id")) is trusted
    browser = fresh_browser()
    answer = sign_in_via_oidc(browser, provider, slug="oidc", sub="person-1")
    assert location(answer) == "/" and me_of(browser)["name"] == "alex", "/api/oidc/callback still signs in"


def provider_secret_column() -> Any:
    from app.models import OidcProvider

    return OidcProvider.client_secret_enc


def test_0_6_turning_its_switch_off_makes_the_entry_ask_the_code_again(
    client: TestClient, boss: Account, provider: FakeProvider
) -> None:
    make_account("alex")
    legacy(provider, trusted=True, subjects={"alex": "person-1"})
    oidc_store.migrate_settings(backup=False)
    # 0.6, after a way back: the switch off, the rest as the mirror wrote it.
    settings_service_save({"oidc_second_factor_by_provider": False})
    oidc_store.migrate_settings(backup=False)
    with SessionLocal() as db:
        entry = oidc_store.SqlStore(db).provider_by_slug("oidc")
        assert entry is not None and entry.trusts_second_factor is False
        assert settings_service.get(db, "oidc_client_id") == "", "now off for 0.6 as well"
    # A third start changes nothing.
    oidc_store.migrate_settings(backup=False)
    with SessionLocal() as db:
        entry = oidc_store.SqlStore(db).provider_by_slug("oidc")
        assert entry is not None and entry.trusts_second_factor is False and entry.enabled


def test_a_backup_goes_before_taking_over_what_0_6_changed_and_only_then(
    client: TestClient, boss: Account, provider: FakeProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import backups

    make_account("alex")
    make_account("olga")
    legacy(provider, trusted=True, subjects={"alex": "person-1"})
    oidc_store.migrate_settings(backup=False)
    made: list[str] = []
    monkeypatch.setattr(backups, "create", lambda **kwargs: made.append(str(kwargs.get("note", ""))))
    # Nothing changed in 0.6 since the fingerprint: a start takes nothing over and saves nothing.
    oidc_store.migrate_settings(backup=True)
    assert made == []
    # 0.6 linked another person: the start takes it over, and a backup goes first.
    with SessionLocal() as db:
        olga = db.scalar(select(Account).where(Account.name == "olga"))
        assert olga is not None
        olga.oidc_subject = "person-2"
        db.commit()
    oidc_store.migrate_settings(backup=True)
    assert made == ["before taking over the old sign-in settings"]
    with SessionLocal() as db:
        entry = oidc_store.SqlStore(db).provider_by_slug("oidc")
        assert entry is not None
        assert [link.subject for link in oidc_store.SqlStore(db).links_of_provider(entry.id)] == ["person-1", "person-2"]
    # The next start finds nothing new again.
    oidc_store.migrate_settings(backup=True)
    assert len(made) == 1


# --- Trusting a provider with the second factor asks no password --------------------------------------


def test_trusting_a_provider_with_the_second_factor_asks_no_password_of_the_operator(
    client: TestClient, boss: Account, provider: FakeProvider
) -> None:
    entry = configure(client, provider, trusts_second_factor=False)
    form = {"label": "Test SSO", "issuer": provider.issuer, "client_id": provider.client_id}
    turned_on = client.put(f"/api/oidc/admin/providers/{entry['id']}", json={**form, "trusts_second_factor": True})
    assert turned_on.status_code == 200 and turned_on.json()["trusts_second_factor"] is True
    added = client.post("/api/oidc/admin/providers", json={**form, "slug": "other", "trusts_second_factor": True})
    assert added.status_code == 201 and added.json()["trusts_second_factor"] is True


# --- Two starts at once ----------------------------------------------------------------------------------------------


def test_a_start_that_meets_the_row_of_another_start_reads_everything_again(monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlalchemy.exc import IntegrityError

    calls: list[int] = []
    real = oidc_store._migrate_once

    def once(backup: bool) -> bool:
        calls.append(1)
        if len(calls) == 1:
            raise IntegrityError("INSERT INTO settings", {}, Exception("UNIQUE constraint failed: settings.key"))
        return real(backup)

    monkeypatch.setattr(oidc_store, "_migrate_once", once)
    oidc_store.migrate_settings(backup=False)
    assert len(calls) == 2


def test_starts_at_once_make_one_entry_and_no_error(boss: Account, provider: FakeProvider) -> None:
    import threading

    make_account("alex")
    legacy(provider, trusted=False, subjects={"alex": "person-1"})
    failed: list[BaseException] = []
    gate = threading.Barrier(4, timeout=10)

    def start() -> None:
        try:
            gate.wait()
            oidc_store.migrate_settings(backup=False)
        except BaseException as exc:  # noqa: BLE001 - the test reports whatever went wrong
            failed.append(exc)

    threads = [threading.Thread(target=start) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert failed == []
    with SessionLocal() as db:
        assert [entry.slug for entry in oidc_store.SqlStore(db).list_providers()] == ["oidc"]


def test_a_linking_ends_only_in_a_full_session_of_the_account_that_started_it(
    client: TestClient, boss: Account, provider: FakeProvider
) -> None:
    """A session that may only set up its second factor links nothing: the link is a way in."""
    from app.models import STAGE_SETUP
    from app.security import SESSION_COOKIE, start_session

    from .oidc_helpers import come_back

    configure(client, provider)
    alex = make_account("alex")
    member = fresh_browser()
    sign_in(member, alex)
    started = member.post("/api/oidc/sso/link", json={"password": PASSWORD})
    assert started.status_code == 200
    with SessionLocal() as db:
        row = db.get(Account, alex.id)
        assert row is not None
        member.cookies.set(SESSION_COOKIE, start_session(db, row, "127.0.0.1", "tests", stage=STAGE_SETUP))
    provider.person = {"sub": "person-1"}
    answer = come_back(member, provider, started.json()["url"])
    assert error_in(answer) == "oidc_link_mismatch"
    with SessionLocal() as db:
        assert db.scalar(select(OidcLink.id)) is None


# --- Another provider for the own account (oidc 1.4.0) ----------------------------------------------------------------


def _olga_and_another_provider(client: TestClient, provider: FakeProvider, browser: TestClient) -> FakeProvider:
    """``olga`` came through ``sso`` and has no password; ``new`` is a second active provider."""
    configure(client, provider)
    other = provider.network.add(FakeProvider("https://new.example.com"))  # type: ignore[attr-defined]
    other.person = {"sub": "olga-new", "preferred_username": "olga"}
    add_provider(client, other, slug="new", label="New")
    provider_only("olga")
    link_directly("olga", "sso", "olga-old")
    assert location(sign_in_via_oidc(browser, provider, sub="olga-old")) == "/"
    assert me_of(browser)["name"] == "olga"
    return other


def _subjects(name: str) -> set[str]:
    with SessionLocal() as db:
        return set(db.scalars(select(OidcLink.subject).join(Account, Account.id == OidcLink.account_id)
                              .where(Account.name == name)))


def _rows(browser: TestClient) -> list[tuple[str, str, bool]]:
    return [(row["confirm"], row["confirm_label"], row["only"]) for row in browser.get("/api/oidc/me").json()]


def test_the_account_says_how_it_confirms_a_linking_never_the_request(
    client: TestClient, boss: Account, provider: FakeProvider
) -> None:
    olga = fresh_browser()
    other = _olga_and_another_provider(client, provider, olga)
    tom = fresh_browser()
    sign_in(tom, make_account("tom"))
    link_directly("tom", "sso", "tom-old")
    assert _rows(tom) == [("password", "", False), ("password", "", False)]
    # tom has a password: none sent is a wrong one, although his provider could confirm him.
    refused = tom.post("/api/oidc/new/link", json={"password": ""})
    assert refused.status_code == 401 and refused.json()["detail"]["code"] == "wrong_password", refused.text
    assert "set-cookie" not in refused.headers
    straight = tom.post("/api/oidc/new/link", json={"password": PASSWORD}).json()["url"]
    assert straight.startswith(f"{other.base}/authorize?")
    assert _rows(olga) == [("provider", "Test SSO", True), ("provider", "Test SSO", False)]
    # olga has none: one sent along changes nothing, her provider confirms her.
    for sent in ("", PASSWORD):
        url = olga.post("/api/oidc/new/link", json={"password": sent}).json()["url"]
        assert url.startswith(f"{provider.base}/authorize?") and "max_age=300" in url


def test_an_account_without_a_password_moves_to_another_provider_and_keeps_its_last_way_in(
    client: TestClient, boss: Account, provider: FakeProvider
) -> None:
    olga = fresh_browser()
    other = _olga_and_another_provider(client, provider, olga)
    onward = location(come_back(olga, provider, olga.post("/api/oidc/new/link", json={"password": ""}).json()["url"]))
    assert _subjects("olga") == {"olga-old"}, "confirmed, not linked yet"
    assert location(come_back(olga, other, onward)) == f"{current().account_page}?linked=new"
    assert _subjects("olga") == {"olga-old", "olga-new"}
    assert olga.delete("/api/oidc/sso/link").status_code == 204
    last = olga.delete("/api/oidc/new/link")
    assert last.status_code == 409 and last.json()["detail"]["code"] == "oidc_only_account"
    assert _subjects("olga") == {"olga-new"}
    again = fresh_browser()
    assert location(sign_in_via_oidc(again, other, slug="new", sub="olga-new")) == "/"
    assert me_of(again)["name"] == "olga"


@pytest.mark.parametrize(("step", "owes"), [("confirm", False), ("confirm", True), ("link", False), ("link", True)])
def test_a_session_that_still_owes_its_second_factor_finishes_neither_step_of_a_linking(
    client: TestClient, boss: Account, provider: FakeProvider, step: str, owes: bool
) -> None:
    settings_service_save({"public_url": "https://diary.example.com"})
    require_second_factor(False)
    olga = TestClient(app, base_url="https://testserver", follow_redirects=False, headers=TAB)
    other = _olga_and_another_provider(client, provider, olga)
    # The sign-in that counts here is one at a provider nexdiary does not trust with the second factor.
    with SessionLocal() as db:
        db.execute(update(OidcProvider).values(trusts_second_factor=False))
        db.commit()
    assert location(sign_in_via_oidc(olga, provider, sub="olga-old")) == "/"
    url, fake = olga.post("/api/oidc/new/link", json={"password": ""}).json()["url"], provider
    if step == "link":
        url, fake = location(come_back(olga, provider, url)), other
        assert url.startswith(f"{other.base}/authorize?")
    # The operator asks a second factor of everybody while the browser is away at the provider.
    require_second_factor(owes)
    assert me_of(olga)["second_factor_setup_required"] is owes
    onward = location(come_back(olga, fake, url))
    if owes:
        assert onward == f"{current().account_page}?error=oidc_link_mismatch"
    elif step == "confirm":
        assert onward.startswith(f"{other.base}/authorize?")
    else:
        assert onward == f"{current().account_page}?linked=new"
    assert _subjects("olga") == ({"olga-old", "olga-new"} if step == "link" and not owes else {"olga-old"})


# --- The way to a fresh sign-in ----------------------------------------------------------------------------------------


def test_a_refused_change_without_a_password_names_the_provider_and_a_fresh_sign_in_there_opens_it(
    client: TestClient, boss: Account, provider: FakeProvider
) -> None:
    olga = fresh_browser()
    _olga_and_another_provider(client, provider, olga)
    with SessionLocal() as db:
        account_id = db.scalar(select(Account.id).where(Account.name == "olga"))
        db.execute(update(AuthSession).where(AuthSession.account_id == account_id)
                   .values(created_at=utcnow() - timedelta(minutes=6)))
        db.commit()
    changes = ({"name": "olga.new"}, {"email": "olga@example.com"})
    for change in changes:
        refused = olga.put("/api/me/profile", json=change)
        assert refused.status_code == 403, refused.text
        detail = refused.json()["detail"]
        assert detail["code"] == "sign_in_again"
        assert detail["providers"] == [{"slug": "sso", "label": "Test SSO"}]
    plain = start(olga)
    assert "prompt=" not in plain, "an ordinary sign-in lets the provider's session through"
    started = start(olga, fresh="1", next="/settings/profile")
    assert "prompt=login" in started and "max_age" not in started
    assert started.startswith(plain.split("?")[0])
    assert location(come_back(olga, provider, started)) == "/settings/profile"
    for change in changes:
        saved = olga.put("/api/me/profile", json=change)
        assert saved.status_code == 200, saved.text


@pytest.mark.parametrize("with_password", [True, False])
@pytest.mark.parametrize("with_mail", [True, False])
def test_the_address_of_a_provider_counts_at_once_without_a_mail_server_and_waits_for_its_link_with_one(
    client: TestClient, boss: Account, provider: FakeProvider, monkeypatch: pytest.MonkeyPatch,
    with_mail: bool, with_password: bool
) -> None:
    sent: list[Any] = []
    monkeypatch.setattr(kontenpost, "can_mail", lambda _db: with_mail)
    monkeypatch.setattr(kontenpost, "send_later", lambda mail: sent.append(mail) if mail else None)
    configure(client, provider, auto_create=False)
    browser = fresh_browser()
    if with_password:
        sign_in(browser, make_account("olga"))
    else:
        provider_only("olga")
    link_directly("olga", "sso", "olga-old")
    with SessionLocal() as db:
        # An account without a password follows its provider by itself; an offer from before may still stand there.
        standing = {} if with_password else {"offered_email": "olga@example.com", "offered_email_provider": "Test SSO"}
        db.execute(update(Account).where(Account.name == "olga").values(email="own@example.org", **standing))
        db.commit()
    assert location(sign_in_via_oidc(browser, provider, sub="olga-old", email="olga@example.com")) == "/"
    me = me_of(browser)
    assert (me["email"], me["provider_email"], me["provider_email_from"]) == (
        "own@example.org", "olga@example.com", "Test SSO")
    if with_password:
        for wrong in ({}, {"password": "not the password"}):
            refused = browser.post("/api/oidc/me/address", json=wrong)
            assert refused.status_code == 401 and refused.json()["detail"]["code"] == "wrong_password", refused.text
    taken = browser.post("/api/oidc/me/address", json={"password": PASSWORD} if with_password else {})
    assert taken.status_code == 200, taken.text
    me = me_of(browser)
    assert (me["email"], me["pending_email"] or "", me["provider_email"] or "") == (
        ("own@example.org", "olga@example.com", "") if with_mail else ("olga@example.com", "", ""))
    assert ("olga@example.com" in [mail.to for mail in sent]) is with_mail


# --- A direct link survives the provider ------------------------------------------------------------------------------

#: The pairing of the iPhone app in the browser: the page the app opens, with its query.
PAIRING = "/app-connect?state=s-1&challenge=c-1"


def next_cookie_of(browser: TestClient) -> str | None:
    value = browser.cookies.get("nexdiary_oidc_next")
    return value.strip('"') if value is not None else None


def test_a_direct_link_survives_the_provider_and_the_page_is_forgotten_afterwards(
    client: TestClient, boss: Account, provider: FakeProvider
) -> None:
    configure(client, provider)
    browser = fresh_browser()
    provider.person = {"sub": "person-1", "preferred_username": "newcomer"}
    target = start(browser, next=PAIRING)
    assert next_cookie_of(browser) == PAIRING
    answer = come_back(browser, provider, target)
    assert location(answer) == PAIRING
    assert me_of(browser)["session_stage"] == "full"
    assert next_cookie_of(browser) is None, "the page goes with the attempt"


def test_a_direct_link_survives_the_code_step_and_the_setup_of_a_second_factor_after_a_provider(
    client: TestClient, boss: Account, provider: FakeProvider
) -> None:
    configure(client, provider, auto_create=False, trusts_second_factor=False)
    make_account("alex")
    link_directly("alex", "sso", "person-1")
    require_second_factor()
    provider.person = {"sub": "person-1"}
    # Without a factor of its own: the sign-in page sets one up first and lands on the page afterwards.
    browser = fresh_browser()
    answer = come_back(browser, provider, start(browser, next=PAIRING))
    assert location(answer) == f"/login?next={quote(PAIRING, safe='')}"
    assert me_of(browser)["session_stage"] == "setup"
    # With one: the code step takes the page along.
    with SessionLocal() as db:
        row = db.scalar(select(Account).where(Account.name == "alex"))
        assert row is not None
        row.totp_secret_enc = totp.seal_seed(totp.generate_seed())
        db.commit()
    later = fresh_browser()
    answer = come_back(later, provider, start(later, next=PAIRING))
    assert location(answer) == f"/login?step=code&next={quote(PAIRING, safe='')}"
    assert later.get("/api/auth/me").status_code == 401
    assert next_cookie_of(later) is None


@pytest.mark.parametrize("foreign", [
    "https://evil.example/x", "//evil.example/x", "/\\evil.example", "/%2F%2Fevil.example", "/api/auth/me",
    "/API/auth/me", "/%61pi/auth/me", "/./api/x", "/tag/../api/x", "/", "tag/2026-10-01", "/" + "a" * 600,
])
def test_a_page_not_of_nexdiary_never_goes_along(
    client: TestClient, boss: Account, provider: FakeProvider, foreign: str
) -> None:
    configure(client, provider)
    browser = fresh_browser()
    provider.person = {"sub": "person-1", "preferred_username": "newcomer"}
    target = start(browser, next=foreign)
    assert next_cookie_of(browser) is None
    assert location(come_back(browser, provider, target)) == "/"


def test_a_start_without_a_page_forgets_the_page_of_an_earlier_start(
    client: TestClient, boss: Account, provider: FakeProvider
) -> None:
    configure(client, provider)
    browser = fresh_browser()
    start(browser, next="/tag/2026-10-01")
    assert next_cookie_of(browser) == "/tag/2026-10-01"
    provider.person = {"sub": "person-1", "preferred_username": "newcomer"}
    target = start(browser)
    assert next_cookie_of(browser) is None
    assert location(come_back(browser, provider, target)) == "/"


def test_a_refused_sign_in_keeps_the_page_for_the_next_try(
    client: TestClient, boss: Account, provider: FakeProvider
) -> None:
    configure(client, provider)
    wanted = f"next={quote(PAIRING, safe='')}"
    # Refused on the way out (no such entry) and on the way back (the provider's own error).
    assert location(fresh_browser().get("/api/oidc/nobody/start", params={"next": PAIRING})) == \
        f"/login?error=oidc_not_configured&{wanted}"
    browser = fresh_browser()
    target = start(browser, next=PAIRING)
    answer = come_back(browser, provider, target, error="access_denied")
    assert location(answer) == f"/login?error=oidc_provider_error&{wanted}"
    assert next_cookie_of(browser) is None


def test_linking_keeps_its_own_page_whatever_page_an_earlier_start_asked_for(
    client: TestClient, boss: Account, provider: FakeProvider
) -> None:
    configure(client, provider)
    alex = make_account("alex")
    member = fresh_browser()
    sign_in(member, alex)
    start(member, next=PAIRING)
    answer = link(member, provider, PASSWORD, sub="person-9")
    assert location(answer) == f"{current().account_page}?linked=sso"
    assert next_cookie_of(member) is None


@pytest.mark.parametrize(("value", "kept"), [
    ("/tag/2026-10-01", True), (PAIRING, True), ("/schnell?geteilt=abc", True), ("/apix", True),
    (None, False), ("", False), ("/", False), ("//evil", False), ("/\\evil", False), ("/%5Cevil", False),
    ("/%252F/evil", False), ("/Api", False), ("/a b", False), ("javascript:alert(1)", False),
])
def test_safe_next_takes_only_pages_of_nexdiary(value: str | None, kept: bool) -> None:
    from app.services.landing import safe_next

    assert safe_next(value) == (value if kept else None)
