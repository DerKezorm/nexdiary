""""Ready for the internet?": what nexdiary checks about itself before it is reachable from outside.

Each point is ``ok``, ``warn`` or ``bad`` with the values its sentence needs; the interface says what it means and
what helps. Checked at every call, from the request that asks and the server as it stands: nothing is remembered but
when the master key was last saved.
"""

from __future__ import annotations

import ipaddress
import os
import stat
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from fastapi import Request
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Account
from ..security import Brake
from . import settings_service, totp, vault

OK, WARN, BAD = "ok", "warn", "bad"
#: Whether file modes say anything here: Windows has no owner-only mode to read, the folder's rights decide there.
CHECK_MODE = os.name != "nt"


#: Networks a reverse proxy may sit in: the machine itself, a home or office network, a container network, a VPN.
#: ``X-Forwarded-For`` from anywhere else is not to be believed, whatever the operator wrote.
PRIVATE_NETWORKS = tuple(ipaddress.ip_network(network) for network in (
    "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "100.64.0.0/10",
    "::1/128", "fc00::/7", "fe80::/10",
))


@dataclass
class Point:
    key: str
    state: str
    values: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {"key": self.key, "state": self.state, "values": self.values}


def came_over_https(request: Request) -> bool:
    """The request reached nexdiary over https, or a trusted proxy in front says it did (``ForwardedProtoMiddleware``
    set the scheme then). What anybody else writes into ``X-Forwarded-Proto`` does not count: the cookies would not be
    ``Secure`` for it either."""
    return request.url.scheme == "https"


def _https(db: Session, request: Request) -> Point:
    public = settings_service.public_url(db)
    if urlsplit(public).scheme != "https":
        return Point("https", BAD, {"address": public})
    if not came_over_https(request):
        return Point("https", WARN, {"address": public})
    return Point("https", OK, {"address": public})


def _two_factor(db: Session) -> Point:
    """Required, and for every active sign-in provider: one whose entry says "The provider checks the second factor
    itself" lets its people in without nexdiary's code, on the provider's word (a warning with their names)."""
    if not settings_service.get(db, "two_factor_required"):
        return Point("two_factor", BAD)
    from .oidc_store import SqlStore

    trusted = [entry.label for entry in SqlStore(db).list_providers() if entry.enabled and entry.trusts_second_factor]
    if trusted:
        return Point("two_factor", WARN, {"providers": ", ".join(trusted), "count": len(trusted)})
    return Point("two_factor", OK)


def _own_account(db: Session, operator: Account) -> Point:
    return Point("own_account", OK if totp.has_second_factor(db, operator) else BAD)


def public_proxy_networks(spec: str) -> list[str]:
    """The entries of the list of trusted proxies that are not inside a private network: ``0.0.0.0/0``, ``::/0``, any
    public address or network. Whoever sends from there could write any sender into ``X-Forwarded-For``, and the
    brake against guessing would count a made-up one. Entries that are no address are ignored, as at sign-in."""
    found = []
    for entry in spec.split(","):
        entry = entry.strip()
        if not entry:
            continue
        try:
            network = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            continue
        if not any(network.version == private.version and network.subnet_of(private) for private in PRIVATE_NETWORKS):
            found.append(str(network))
    return found


def brake_works() -> bool:
    """Whether the brake against guessing does what it is for, tried on a copy of its own: after the failures it lets
    pass, the sender waits; another sender does not; and the wait ends the sender's count when it is told of a
    success. The brake sign-ins use is not touched."""
    probe = Brake(quiet=True)
    guesser, other = "probe:guesser", "probe:other"
    for _ in range(Brake.FREE):
        if probe.wait_seconds(guesser):
            return False
        probe.failed(guesser)
    held = probe.wait_seconds(guesser) > 0 and probe.wait_seconds(other) == 0
    probe.succeeded(guesser)
    return held and probe.wait_seconds(guesser) == 0


def _brake(unknown_proxy: bool) -> Point:
    # Checked, not taken for granted: the mechanism is tried on a copy, and the list of proxies must not let a
    # stranger choose the sender the brake counts. Behind a proxy nexdiary was not told about, every sender looks
    # alike and only the lock per account is left.
    public = public_proxy_networks(get_settings().trusted_proxies)
    if public:
        return Point("brake", BAD, {"networks": ", ".join(public)})
    if not brake_works():
        return Point("brake", BAD, {"broken": True})
    return Point("brake", WARN if unknown_proxy else OK)


def _encryption() -> Point:
    path = vault.master_key_path()
    try:
        info = path.stat()
    except OSError:
        return Point("encryption", BAD, {"path": str(path), "missing": True})
    if not CHECK_MODE:
        return Point("encryption", OK, {"path": str(path), "mode": None})
    mode = stat.S_IMODE(info.st_mode)
    open_to_others = bool(mode & 0o077)
    return Point("encryption", BAD if open_to_others else OK, {"path": str(path), "mode": f"{mode:04o}"})


def _cookies(request: Request) -> Point:
    mode = get_settings().cookie_secure.lower()
    if mode == "off":
        return Point("cookies", BAD, {"mode": mode})
    if not came_over_https(request):
        return Point("cookies", WARN, {"mode": mode})
    return Point("cookies", OK, {"mode": mode})


def _proxy(request: Request, unknown_proxy: bool) -> Point:
    if unknown_proxy:
        peer = request.client.host if request.client else ""
        return Point("proxy", WARN, {"proxy": peer})
    trusted = get_settings().trusted_proxies.strip()
    public = public_proxy_networks(trusted)
    if public:
        return Point("proxy", BAD, {"proxies": trusted, "networks": ", ".join(public)})
    return Point("proxy", OK, {"proxies": trusted, "forwarded": bool(request.headers.get("x-forwarded-for"))})


def _master_key_saved(db: Session) -> Point:
    when = settings_service.get(db, "master_key_saved_at")
    return Point("master_key_saved", OK if when else WARN, {"when": when})


def check(db: Session, request: Request, operator: Account, unknown_proxy: bool) -> dict[str, Any]:
    points = [
        _https(db, request),
        _two_factor(db),
        _own_account(db, operator),
        _brake(unknown_proxy),
        _encryption(),
        _cookies(request),
        _proxy(request, unknown_proxy),
        _master_key_saved(db),
    ]
    return {"points": [point.as_dict() for point in points], "open": sum(point.state != OK for point in points)}


# --- konten 1.1.0: the module's card ---------------------------------------------------------------------------------


def _short_date(value: object, language: str) -> str:
    """A saved moment as the card says it: the day, in the operator's language."""
    from datetime import datetime

    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return str(value)
    if language.startswith("de"):
        return f"{moment.day}.{moment.month}.{moment.year}"
    return moment.strftime("%d %b %Y").lstrip("0")


def own_points(db: Session, operator: Account) -> list[Any]:
    """nexdiary's own points of "Ready for the internet?" (plan "Einstellungen", Sign-in): "Entries encrypted" after the
    brake against guessing, "Master key saved" at the end. Their words stay nexdiary's (``ready.encryption.*``,
    ``ready.master_key_saved.*``)."""
    from ..vendor.nexkonten import readiness as module

    encryption = _encryption()
    variant = encryption.state
    if variant == BAD:
        variant = "missing" if encryption.values.get("missing") else "bad"
    saved = _master_key_saved(db)
    values = dict(saved.values)
    if values.get("when"):
        values["when"] = _short_date(values["when"], operator.language or "en")
    return [
        module.Point("encryption", encryption.state, "ready.encryption.title", f"ready.encryption.{variant}",
                     {key: value for key, value in encryption.values.items() if key != "missing"}, after="brake"),
        module.Point("master_key_saved", saved.state, "ready.master_key_saved.title",
                     f"ready.master_key_saved.{saved.state}", values),
    ]


def module_check(db: Session, request: Request, operator: Account) -> dict[str, Any]:
    """The card of the shared account module (``nexkonten.readiness``): its six common points in its words, then
    nexdiary's own. Checked at every call."""
    from ..vendor.nexkonten import readiness as module
    from ..vendor.nexkonten import signin
    from .konten_store import KontenStore
    from .oidc_store import SqlStore

    settings = get_settings()
    checking = [entry.label for entry in SqlStore(db).list_providers() if entry.enabled and entry.trusts_second_factor]
    found = module.check(
        public_url=settings_service.public_url(db),
        request_https=came_over_https(request),
        factor_required=bool(settings_service.get(db, "two_factor_required")),
        own_factor=signin.has_own_factor(KontenStore(db), operator.id),
        trusted_proxies=[entry.strip() for entry in settings.trusted_proxies.split(",") if entry.strip()],
        peer=request.client.host if request.client else "",
        forwarded=bool(request.headers.get("x-forwarded-for")),
        cookie_secure=settings.cookie_secure,
        providers_checking=checking,
        extra=own_points(db, operator),
    )
    return found.as_dict()
