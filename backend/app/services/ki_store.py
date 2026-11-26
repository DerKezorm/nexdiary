"""nexdiary's side of the shared module ki (``vendor/nexki``, plan "KI-Anbieter"): its configuration and a ``Store``
over its own settings and tables, with the names of before, so that no field wanders (K-plan "Alte Einstellungen
gelten weiter"):

- the operator's service stays where it was: ``ai_provider`` (``local`` counts as the OpenAI form, K9, and stays
  ``local`` while the operator keeps that form), ``ai_url``, ``ai_model``, ``ai_key_enc`` (sealed with the server's
  secret, context ``operator:ai-key``, as before);
- new beside them, never stored before: the main switch ``ai_enabled`` (K3: on after the update where a service is set
  up, ``settings.adopt``), ``ai_mode`` ("einer für alle" after the update, K17), ``ai_hosts``, the
  brakes ``ai_per_minute``/``ai_per_day``/``ai_server_day`` (nexdiary's 6 a minute and 60 a day per person are the
  defaults), ``ai_day``;
- an account's own service (way "jedes Konto selbst", K2, new here) in ``ai_own_access``, its key sealed with the
  server's secret for this account (``account:<id>:ai``);
- "KI erlaubt" of an account is ``users.ai_allowed`` (module konten), "KI für mich" the profile's ``ai`` (on unless
  the person switched it off);
- "what went out" (K5) in ``ai_events``; the text of a task started by a button is sealed with the person's own data
  key, like everything a person writes.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..models import Account, AiEvent, AiOwnAccess
from ..security import decrypt_secret, encrypt_secret
from ..vendor.nexki.model import Event, OwnAccess
from . import settings_service, vault

#: The module's settings under nexdiary's names.
SETTINGS = {
    "enabled": "ai_enabled",
    "mode": "ai_mode",
    "api": "ai_provider",
    "url": "ai_url",
    "model": "ai_model",
    "key": "ai_key_enc",
    "hosts": "ai_hosts",
    "per_minute": "ai_per_minute",
    "per_day": "ai_per_day",
    "server_day": "ai_server_day",
    "day": "ai_day",
    "hosts_adopted": "ai_hosts_adopted",
}
#: Sealed for an account with its data key: the text of what went out (``account:<id>:ai:events``).
_EVENTS = ":ai:events"
_DEK_MARK = "dek:"


def _account_of(context: str) -> int | None:
    if not context.startswith("account:") or not context.endswith(_EVENTS):
        return None
    try:
        return int(context[len("account:"):-len(_EVENTS)])
    except ValueError:
        return None


class KiStore:
    """``nexki.Store`` over nexdiary's settings, accounts and ``ai_events``, inside one session."""

    def __init__(self, db: Session) -> None:
        self.db = db

    # --- the operator's settings -------------------------------------------------------------------------------------

    def setting(self, name: str) -> Any:
        value = settings_service.get(self.db, SETTINGS[name])
        if name == "api":
            # "none" (from the start) is no service; "local" is the OpenAI form in the own network (K9).
            return None if value in (None, "", "none") else value
        return value

    def set_setting(self, name: str, value: Any) -> None:
        if name == "api":
            current = settings_service.get(self.db, "ai_provider")
            # The operator's local model stays "local" for nexdiary's older ways while the form stays the same.
            value = "local" if value == "openai" and current == "local" else (value or "none")
        settings_service.save(self.db, {SETTINGS[name]: value}, commit=False)

    # --- accounts ----------------------------------------------------------------------------------------------------

    def _account(self, account_id: Any) -> Account | None:
        return self.db.get(Account, int(account_id))

    def account_allowed(self, account_id: Any) -> bool:
        row = self._account(account_id)
        return row is not None and bool(row.ai_allowed)

    def account_out(self, account_id: Any) -> bool:
        row = self._account(account_id)
        return row is None or row.out

    def person_on(self, account_id: Any) -> bool:
        row = self._account(account_id)
        profile = row.profile if row is not None and isinstance(row.profile, dict) else {}
        return profile.get("ai") is not False

    def set_person_on(self, account_id: Any, on: bool) -> None:
        row = self._account(account_id)
        if row is None:
            return
        profile = dict(row.profile) if isinstance(row.profile, dict) else {}
        profile["ai"] = bool(on)
        row.profile = profile
        self.db.flush()

    # Own accesses (way "own", new in nexdiary: before the module there was only the operator's service).
    def own_access(self, account_id: Any) -> OwnAccess | None:
        row = self.db.get(AiOwnAccess, int(account_id))
        return None if row is None else OwnAccess(api=row.api, url=row.url, model=row.model, key=row.key_enc)

    def set_own_access(self, account_id: Any, access: OwnAccess | None) -> None:
        row = self.db.get(AiOwnAccess, int(account_id))
        if access is None:
            if row is not None:
                self.db.delete(row)
        else:
            if row is None:
                row = AiOwnAccess(account_id=int(account_id))
                self.db.add(row)
            row.api, row.url, row.model, row.key_enc = access.api, access.url, access.model, access.key
        self.db.flush()

    def own_access_urls(self) -> list[str]:
        return [url for url in self.db.scalars(select(AiOwnAccess.url)) if url]

    # --- sealing -----------------------------------------------------------------------------------------------------

    def seal(self, text: str, context: str) -> str:
        account_id = _account_of(context)
        if account_id is not None:
            # What a person sent goes under their own data key, like their notes.
            sealed = vault.seal_text(vault.dek_of(account_id), text, vault.aad(account_id, "ai_events", "sent", "-"))
            return _DEK_MARK + sealed.hex()
        return encrypt_secret(text, context)

    def unseal(self, sealed: str, context: str) -> str:
        account_id = _account_of(context)
        if account_id is not None and sealed.startswith(_DEK_MARK):
            try:
                return vault.open_text(vault.dek_of(account_id), bytes.fromhex(sealed[len(_DEK_MARK):]),
                                       vault.aad(account_id, "ai_events", "sent", "-"))
            except (vault.SealError, ValueError):
                return ""
        return decrypt_secret(sealed, context)

    # --- what went out -----------------------------------------------------------------------------------------------

    def add_event(self, event: Event) -> None:
        self.db.add(AiEvent(account_id=int(event.account_id), at=event.at, task=event.task[:40], to=event.to[:255],
                            model=event.model[:200], manual=event.manual, chars=event.chars,
                            outcome=event.outcome[:40], sent=event.sent))
        self.db.flush()

    def events(self, account_id: Any) -> list[Event]:
        rows = self.db.scalars(select(AiEvent).where(AiEvent.account_id == int(account_id))
                               .order_by(AiEvent.at.desc(), AiEvent.id.desc()))
        return [Event(account_id=row.account_id, at=row.at, task=row.task, to=row.to, model=row.model,
                      manual=row.manual, chars=row.chars, outcome=row.outcome, sent=row.sent, id=row.id)
                for row in rows]

    def clear_events(self, account_id: Any) -> int:
        gone = self.db.execute(delete(AiEvent).where(AiEvent.account_id == int(account_id)))
        self.db.flush()
        return int(gone.rowcount or 0)  # type: ignore[attr-defined]

    def drop_events(self, before: datetime, *, keep: int) -> int:
        gone = int(self.db.execute(delete(AiEvent).where(AiEvent.at < before)).rowcount or 0)  # type: ignore[attr-defined]
        crowded = self.db.execute(select(AiEvent.account_id).group_by(AiEvent.account_id)
                                  .having(func.count() > keep)).scalars().all()
        for account_id in crowded:
            kept = select(AiEvent.id).where(AiEvent.account_id == account_id).order_by(
                AiEvent.at.desc(), AiEvent.id.desc()).limit(keep)
            gone += int(self.db.execute(delete(AiEvent).where(AiEvent.account_id == account_id,
                                                              AiEvent.id.not_in(kept))).rowcount or 0)  # type: ignore[attr-defined]
        self.db.flush()
        return gone

    def commit(self) -> None:
        self.db.commit()


def store(db: Session) -> KiStore:
    return KiStore(db)


__all__ = ["SETTINGS", "KiStore", "store"]
