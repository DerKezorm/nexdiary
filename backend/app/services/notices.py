"""A notice when an account signs in from a new device: a push to the person's devices and a mail, when a mail server
is set up and the account has an address.

New is a browser without the device cookie of this account (``security.devices_of``). Nothing is said for the very
first sign-in of an account (there is no other device to warn), nor when the person switched it off
(``profile.notify_login``, on from the start).

The notice names the browser on its system as its user agent says ("Firefox on Linux", the words of the shared account
module) and the time in the person's zone, never where it came from: no address and no network. Its link leads to the
own account, Security. Sent in the background: a slow push service or mail server never holds the sign-in up.
"""

from __future__ import annotations

import ipaddress
import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, wait
from datetime import date, datetime
from typing import Any

from .. import clock
from ..models import Account
from ..vendor.nexkonten.sessions import describe_browser
from . import diary, kontenpost, push

logger = logging.getLogger("nexdiary.notices")

#: Notices per account and hour, at most: a flood of sign-ins does not become a flood of mails.
PER_HOUR = 10
#: Where the link leads: the own account, Security.
SECURITY_PATH = "/settings/security"
TAG = "sign-in"

#: The networks of a home or an office: there, a new sign-in came from within.
OWN_NETWORKS = tuple(ipaddress.ip_network(network) for network in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16",
    "fc00::/7", "fe80::/10", "::1/128",
))
MONTHS = {
    "de": ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November",
           "Dezember"),
    "en": ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December"),
    "fr": ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre",
           "décembre"),
}
TEXTS = {
    "de": {
        "title": "Neue Anmeldung bei nexdiary",
        "body": "{device}, {when}. Warst du das nicht? Tippe hier.",
        "on": "{browser} unter {system}",
        "network": "Netz {network}",
        "own": "eigenes Netz {network}",
        "unknown": "unbekanntes Netz",
        "browser": "Ein Browser",
        "system": "einem unbekannten System",
    },
    "en": {
        "title": "New sign-in to nexdiary",
        "body": "{device}, {when}. Not you? Tap here.",
        "on": "{browser} on {system}",
        "network": "network {network}",
        "own": "own network {network}",
        "unknown": "unknown network",
        "browser": "A browser",
        "system": "an unknown system",
    },
    "fr": {
        "title": "Nouvelle connexion à nexdiary",
        "body": "{device}, {when}. Ce n’était pas vous ? Touchez ici.",
        "on": "{browser} sous {system}",
        "network": "réseau {network}",
        "own": "réseau privé {network}",
        "unknown": "réseau inconnu",
        "browser": "Un navigateur",
        "system": "un système inconnu",
    },
}


def language_of(code: str) -> str:
    base = (code or "").split("-")[0].lower()
    return base if base in ("de", "fr") else "en"


# --- What the notice says -------------------------------------------------------------------------------------------


def browser_of(agent: str) -> str | None:
    """The browser a user agent names, the usual ones only; None for anything else."""
    for mark, name in (("Edg/", "Edge"), ("EdgA/", "Edge"), ("EdgiOS/", "Edge"), ("OPR/", "Opera"),
                       ("SamsungBrowser/", "Samsung Internet"), ("Firefox/", "Firefox"), ("FxiOS/", "Firefox"),
                       ("CriOS/", "Chrome"), ("Chrome/", "Chrome"), ("Safari/", "Safari")):
        if mark in agent:
            return name
    return None


def system_of(agent: str) -> str | None:
    for mark, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("CrOS", "ChromeOS"),
                       ("Windows", "Windows"), ("Macintosh", "macOS"), ("Mac OS X", "macOS"), ("Linux", "Linux")):
        if mark in agent:
            return name
    return None


def device_name(agent: str, lang: str, installed: bool = False) -> str:
    """"Firefox unter Windows", "Safari on iPhone"; the app from the home screen says so."""
    words = TEXTS[language_of(lang)]
    agent = (agent or "")[:500]
    browser = browser_of(agent)
    system = system_of(agent)
    if installed:
        browser = "nexdiary"
    return words["on"].format(browser=browser or words["browser"], system=system or words["system"])


def network_of(address: str, lang: str) -> str:
    """The network an address lies in, never the address itself: an IPv4 address cut to its /24, IPv6 to its /48;
    an own network says so."""
    words = TEXTS[language_of(lang)]
    try:
        ip = ipaddress.ip_address(address.strip().split("%", 1)[0])
    except ValueError:
        return words["unknown"]
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    prefix = 24 if ip.version == 4 else 48
    network = str(ipaddress.ip_network(f"{ip}/{prefix}", strict=False))
    own = any(ip in net for net in OWN_NETWORKS if net.version == ip.version)
    return words["own" if own else "network"].format(network=network)


def when_of(moment: datetime, account: Account, lang: str) -> str:
    local = moment.astimezone(diary.zone_of(account))
    month = MONTHS[language_of(lang)][local.month - 1]
    if language_of(lang) == "de":
        return f"{local.day}. {month}, {local:%H:%M}"
    if language_of(lang) == "fr":
        return f"{day_of_month(local.day, 'fr')} {month} à {local:%H:%M}"
    return f"{local.day} {month}, {local:%H:%M}"


def day_of_month(day: int, lang: str) -> str:
    """The day before the month: "1er" in French for the first ("1er décembre"), else the number."""
    return "1er" if lang == "fr" and day == 1 else str(day)


def date_words(day: str, lang: str) -> str:
    """``2026-12-03`` as "3. Dezember 2026", "3 December 2026" or "3 décembre 2026" (``lang`` as ``language_of``
    gives it)."""
    moment = date.fromisoformat(day)
    month = MONTHS[lang][moment.month - 1]
    if lang == "de":
        return f"{moment.day}. {month} {moment.year}"
    return f"{day_of_month(moment.day, lang)} {month} {moment.year}"


# --- Sending --------------------------------------------------------------------------------------------------------


_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="nexdiary-notice")
_pending: set[Future[Any]] = set()
_lock = threading.Lock()
_recent: dict[int, deque[float]] = {}


def _room(account_id: int) -> bool:
    moment = time.monotonic()
    with _lock:
        seen = _recent.setdefault(account_id, deque())
        while seen and moment - seen[0] > 3600:
            seen.popleft()
        if len(seen) >= PER_HOUR:
            return False
        seen.append(moment)
        return True


def new_sign_in(account: Account, address: str, agent: str, *, first: bool, known: bool) -> bool:
    """Called at every sign-in, before the session is made. Sends the notice in the background when it is due;
    gives whether it is."""
    profile = account.profile if isinstance(account.profile, dict) else {}
    if first or known or profile.get("notify_login") is False:
        return False
    if not _room(account.id):
        logger.warning("Sign-in notice left out, too many this hour name=%s", account.name)
        return False
    future = _pool.submit(_send, account.id, address[:64], agent[:500], clock.now())
    with _lock:
        _pending.add(future)
    future.add_done_callback(_done)
    return True


def later(job: Callable[..., None], *args: Any) -> None:
    """Runs ``job`` in the background beside the notices (a mail that must not hold a request up, nor tell by its
    duration what it did). A failure is logged and touches nothing."""

    def run() -> None:
        try:
            job(*args)
        except Exception:
            logger.exception("A job in the background failed")

    future = _pool.submit(run)
    with _lock:
        _pending.add(future)
    future.add_done_callback(_done)


def _done(future: Future[Any]) -> None:
    with _lock:
        _pending.discard(future)


def settle(seconds: float = 30) -> None:
    """Waits for the notices on their way (tests; the end of the server)."""
    with _lock:
        pending = list(_pending)
    wait(pending, timeout=seconds)


def _send(account_id: int, address: str, agent: str, moment: datetime) -> None:
    from ..db import SessionLocal

    try:
        with SessionLocal() as db:
            account = db.get(Account, account_id)
            if account is None or account.deleted_at is not None:
                return  # a deleted account hears nothing in its 30 days
            db.expunge(account)
            mail_to = account.email if kontenpost.configured(db) and account.email_confirmed else ""

        def for_lang(lang: str) -> push.Message:
            chosen = language_of(lang or account.language)
            words = TEXTS[chosen]
            # Browser on its system and the moment, as the mail says it; never the network (decided 26.11.2026).
            body = words["body"].format(device=describe_browser(agent, chosen), when=when_of(moment, account, chosen))
            return push.Message(title=words["title"], body=body, url=SECURITY_PATH, desk=SECURITY_PATH, tag=TAG,
                                urgency="high")

        result = push.send_to_person(account_id, for_lang)
        logger.info("Sign-in notice pushed name=%s devices=%s", account.name, result.sent)
        if mail_to:
            _mail(account, agent)
    except Exception:
        # A notice that fails never touches the sign-in.
        logger.exception("A sign-in notice failed")


def _mail(account: Account, agent: str) -> None:
    """The mail "New sign-in" of the shared post module, in the account's language: the browser on its system, the
    moment in the person's time zone, the button to Security; never the network (``kontenpost.letter_of``). To an
    address that counts; a server that does not take it leaves it in the outbox."""
    from ..db import SessionLocal

    with SessionLocal() as db:
        mail = kontenpost.new_sign_in(db, account)
        if kontenpost.send_now(db, mail, where=agent):
            logger.info("Sign-in notice mailed name=%s", account.name)


# --- The operator took the second factor --------------------------------------------------------------------------

RESET_TEXTS = {
    "de": ("Zweiter Faktor zurückgesetzt", (
        "Der Betreiber hat deinen zweiten Faktor zurückgesetzt. Richte ihn bei der nächsten Anmeldung neu ein. "
        "Warst du das nicht? Sag dem Betreiber Bescheid.")),
    "en": ("Second factor reset", (
        "The operator reset your second factor. Set it up again at your next sign-in. "
        "Not asked for by you? Tell the operator.")),
    "fr": ("Second facteur réinitialisé", (
        "L’opérateur a réinitialisé votre second facteur. Configurez-le de nouveau à votre prochaine connexion. "
        "Vous ne l’avez pas demandé ? Prévenez l’opérateur.")),
}


def factor_reset(account: Account, by: str) -> None:
    """Tells the person that the operator took their second factor: by push to their devices and by mail. In the
    background, like the notice of a sign-in; a failure touches nothing."""
    future = _pool.submit(_send_reset, account.id, by)
    with _lock:
        _pending.add(future)
    future.add_done_callback(_done)


def _send_reset(account_id: int, by: str) -> None:
    from ..db import SessionLocal

    try:
        with SessionLocal() as db:
            account = db.get(Account, account_id)
            if account is None or account.deleted_at is not None:
                return  # a deleted account hears nothing in its 30 days
            db.expunge(account)
            mail_to = account.email if kontenpost.configured(db) and account.email_confirmed else ""

        def for_lang(lang: str) -> push.Message:
            title, body = RESET_TEXTS[language_of(lang or account.language)]
            return push.Message(title=title, body=body, url=SECURITY_PATH, desk=SECURITY_PATH, tag="factor-reset",
                                urgency="high")

        result = push.send_to_person(account_id, for_lang)
        logger.info("Second factor reset notice pushed name=%s devices=%s", account.name, result.sent)
        if mail_to:
            from ..vendor import nexkonten
        
            mail = nexkonten.Mail(nexkonten.MAIL_FACTOR_RESET, mail_to, account.id, account.name,
                                  account.display_name or "")
            with SessionLocal() as db:
                if kontenpost.send_now(db, mail, by=by):
                    logger.info("Second factor reset notice mailed name=%s", account.name)
    except Exception:
        logger.exception("A notice of a second factor reset failed")


# --- The operator took a link to a sign-in provider ---------------------------------------------------------------

UNLINKED_TEXTS = {
    "de": ("Verknüpfung gelöst", (
        "Der Betreiber hat die Verknüpfung deines Kontos mit {provider} gelöst. Über {provider} meldest du dich "
        "hier erst wieder an, wenn du dein Konto unter Mein Konto › Sicherheit neu verknüpfst.")),
    "en": ("Link removed", (
        "The operator removed the link between your account and {provider}. You sign in here through {provider} again "
        "only once you link your account anew under My account › Security.")),
    "fr": ("Liaison supprimée", (
        "L’opérateur a supprimé la liaison de votre compte avec {provider}. Vous ne vous reconnecterez ici via "
        "{provider} qu’après avoir relié votre compte de nouveau sous Mon compte › Sécurité.")),
}


#: The mail of a removed provider link (post 1.1.0: a letter of the module in the account's language; before, English
#: only): subject and paragraphs, with ``{by}``, ``{name}``, ``{provider}``.
UNLINKED_MAIL = {
    "de": ("Eine Anmeldeverknüpfung deines nexdiary-Kontos wurde gelöst", (
        "Der Betreiber ({by}) hat die Verknüpfung zwischen deinem nexdiary-Konto {name} und {provider} gelöst.",
        ("Über {provider} meldest du dich erst wieder an, wenn du dein Konto unter Mein Konto › Sicherheit neu "
         "verknüpfst."),
        "Hast du damit nicht gerechnet? Frag den Betreiber.",
    )),
    "en": ("A sign-in link of your nexdiary account was removed", (
        "The operator ({by}) removed the link between your nexdiary account {name} and {provider}.",
        "You sign in through {provider} again only once you link your account anew under My account › Security.",
        "If you did not expect this, ask the operator.",
    )),
    "fr": ("Une liaison de connexion de votre compte nexdiary a été supprimée", (
        "L’opérateur ({by}) a supprimé la liaison entre votre compte nexdiary {name} et {provider}.",
        ("Vous ne vous reconnecterez via {provider} qu’après avoir relié votre compte de nouveau sous Mon compte › "
         "Sécurité."),
        "Vous ne vous y attendiez pas ? Demandez à l’opérateur.",
    )),
}


def provider_unlinked(account: Account, by: str, provider: str) -> None:
    """Tells the person that the operator took their account's link to a sign-in provider (never unseen): by push to
    their devices and by mail. In the background; a failure touches nothing."""
    future = _pool.submit(_send_unlinked, account.id, by, provider)
    with _lock:
        _pending.add(future)
    future.add_done_callback(_done)


def _send_unlinked(account_id: int, by: str, provider: str) -> None:
    from ..db import SessionLocal

    try:
        with SessionLocal() as db:
            account = db.get(Account, account_id)
            if account is None or account.deleted_at is not None:
                return  # a deleted account hears nothing in its 30 days
            db.expunge(account)
            mail_to = account.email if kontenpost.configured(db) else ""

        def for_lang(lang: str) -> push.Message:
            title, body = UNLINKED_TEXTS[language_of(lang or account.language)]
            return push.Message(title=title, body=body.format(provider=provider), url=SECURITY_PATH,
                                desk=SECURITY_PATH, tag="provider-unlinked", urgency="high")

        result = push.send_to_person(account_id, for_lang)
        logger.info("Provider unlinked notice pushed name=%s devices=%s", account.name, result.sent)
        if mail_to:
            from ..vendor import nexpost
        
            with SessionLocal() as db:
                lang = kontenpost.language_for(db, account)
                subject, paragraphs = UNLINKED_MAIL[language_of(lang)]
                try:
                    letter = nexpost.app_letters.write(
                        mail_to, kind="sign_in_way_removed", subject=subject, language=lang,
                        paragraphs=[part.format(by=by, name=account.name, provider=provider) for part in paragraphs])
                except (nexpost.MailError, ValueError):
                    logger.warning("Provider unlinked notice not mailed name=%s", account.name)
                    return
                # Through the outbox: tried again when the server does not take it at once (post 1.1.0).
                kontenpost.queue(db, letter)
            logger.info("Provider unlinked notice mailed name=%s", account.name)
    except Exception:
        logger.exception("A notice of a removed provider link failed")


def forget() -> None:
    """For the tests."""
    settle()
    with _lock:
        _recent.clear()


# --- An AI program waits for a yes (MCP decision 14) -----------------------------------------------------------------

#: nexdiary has no bell: a request of an AI program waiting for the person goes to the person's browsers by push.
#: Only the program's name as the person gave it, never the arguments (they may hold what the person wrote).
MCP_TEXTS = {
    "de": {"title": "Ein Programm wartet auf dein Ja", "body": "„{key}“ möchte „{tool}“. Tippe hier zum Ansehen."},
    "en": {"title": "A program waits for your yes", "body": "“{key}” would like to “{tool}”. Tap here to look."},
    "fr": {"title": "Un programme attend votre accord",
           "body": "« {key} » voudrait « {tool} ». Touchez ici pour voir."},
}
MCP_TOOLS = {
    "de": {"add_note": "eine Notiz anlegen"},
    "en": {"add_note": "add a note"},
    "fr": {"add_note": "ajouter une note"},
}


def mcp_waiting(account_id: int, request_id: int, key_name: str, tool: str) -> bool:
    """In the background: a push to the person's browsers that a request of an AI program waits for them."""
    if not _room(account_id):
        return False
    later(_send_mcp, account_id, request_id, key_name, tool)
    return True


def _send_mcp(account_id: int, request_id: int, key_name: str, tool: str) -> None:
    from ..db import SessionLocal

    with SessionLocal() as db:
        account = db.get(Account, account_id)
        if account is None or account.out:
            return
        language = account.language

    def for_lang(lang: str) -> push.Message:
        chosen = language_of(lang or language)
        words = MCP_TEXTS[chosen]
        named = MCP_TOOLS[chosen].get(tool, tool)
        path = f"/mcp/requests/{request_id}"
        return push.Message(title=words["title"], body=words["body"].format(key=key_name[:60], tool=named), url=path,
                            desk=path, tag=f"mcp-{request_id}", urgency="high")

    result = push.send_to_person(account_id, for_lang)
    logger.info("MCP request pushed request_id=%s devices=%s", request_id, result.sent)
