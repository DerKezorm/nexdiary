"""Whether a newer nexdiary is out: the shared module updates (``vendor/nexupdates``, plan "Update-Prüfung" U1 to U21).

At most once a day the public GitHub API is asked for the newest release, and only while the operator's switch
``update_check`` is on (stored as before; nothing stored means on, as every installation from before had it). Nothing
goes out but the question itself: no names, no entries, no settings, not even the version of this server.

nexdiary has no bell. Since the module geraete a paired device of an operator may want to hear of new versions
(U24, G56): only then does the background look, at most once a day (U19); else the question goes out only when an
operator opens "Über" (or presses "Jetzt nachsehen"). A member sees only the own version (U15). The project page row
stays out while the project pages are switched off (U18).

The names of the module stand here (``parse``, ``is_newer``, ``state``, ``forget``, ``State`` …), as the file had them.
"""

from __future__ import annotations

from ..config import get_settings
from ..db import SessionLocal
from ..models import Setting
from ..vendor.nexupdates import *
from ..vendor.nexupdates import AppConfig, configure

REPO = "DerKezorm/nexdiary"
REPO_URL = f"https://github.com/{REPO}"
RELEASES_URL = f"{REPO_URL}/releases"
#: The project page; empty while the project pages are switched off (the about page leaves the row out, U18).
PROJECT_URL = ""
API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
#: Where the switch lives, as before the module.
SWITCH = "update_check"


def _read_switch() -> bool | None:
    """The switch as stored; None while nothing is (an installation that never switched: on, as before)."""
    with SessionLocal() as db:
        row = db.get(Setting, SWITCH)
        return None if row is None or row.value is None else bool(row.value)


def _write_switch(on: bool) -> None:
    from . import settings_service

    with SessionLocal() as db:
        settings_service.save(db, {SWITCH: bool(on)})


#: The version the operators' devices were last told about (``on_devices``), so nobody hears of one twice.
TOLD = "update_told"


def _read_told() -> str | None:
    with SessionLocal() as db:
        row = db.get(Setting, TOLD)
        return str(row.value) if row is not None and row.value else None


def _write_told(version: str) -> None:
    from . import settings_service

    with SessionLocal() as db:
        settings_service.save(db, {TOLD: version})


def _running() -> str:
    from .. import __version__

    return __version__


def _devices_want() -> bool:
    """``devices_want`` (G56, U24): a device of an operator understands and wants "a new version is out"."""
    from . import geraete

    return geraete.update_wanted()


def _on_devices(version: str) -> None:
    """``on_devices`` (G56): the operators' devices that want it hear "nexdiary <version> is out", once per version,
    naming the running version and leading to "Über"."""
    from . import geraete, settings_service

    with SessionLocal() as db:
        url = f"{settings_service.public_url(db)}/settings/about"
    geraete.newer(version.strip().removeprefix("v"), _running(), url)


def configure_updates() -> AppConfig:
    """The module set up for nexdiary (at import, and again where a test starts the app anew)."""
    return configure(AppConfig(
        app_name="nexdiary",
        version=_running,
        repo=REPO,
        project_url=PROJECT_URL,
        update_url=lambda: get_settings().update_url,
        read_switch=_read_switch,
        write_switch=_write_switch,
        read_told=_read_told,
        write_told=_write_told,
        # No bell in nexdiary: no background look (U19); an operator's visit of "Über" asks at most once a day.
        on_newer=None,
        # Paired devices of operators that want it (module geraete, G56): a bell of their own for U19.
        devices_want=_devices_want,
        on_devices=_on_devices,
    ))


CONFIG = configure_updates()
