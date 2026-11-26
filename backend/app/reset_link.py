"""A link to set a new password, made on the server itself: the way back in for whoever cannot sign in at all.

The operator sends links from the interface, but an operator who forgot their own password, on a server without mail,
has nobody to send one. Whoever can run a command in the container holds the database and the master key anyway, so
this gives them nothing they did not have::

    docker exec -it -u nexdiary nexdiary python -m app.reset_link <name>

It prints a link like the one the interface makes (once, one open link per account; 1, 7 or 30 days with ``--days``,
one by default) and writes a line to the log. The account is found by its username or by its address that counts.
The link is made by the shared account module (``resets.server_reset_link``, kept as made "on the server"). Using it
lifts the lock after failed sign-ins; the second factor stays, the recovery codes still work.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import SCHEMA_VERSION, SessionLocal, engine, schema_version
from .models import OPERATOR, Account
from .services import logs, settings_service
from .services.konten_store import KontenStore
from .vendor import nexkonten
from .vendor.nexkonten import resets
from .vendor.nexlog.handlers import _ContextFilter

ROOT_REFUSED = (
    "Run this as the user nexdiary, not as root: files root makes in /data the server could not open any more.\n"
    "  From the host:            docker exec -it -u nexdiary <container> python -m app.reset_link <name>\n"
    "  From a console inside:    gosu nexdiary python -m app.reset_link <name>"
)


logger = logging.getLogger("nexdiary.auth")


def _make(db: Session, account: Account, days: int) -> str:
    """The link, with a line in the server's log, appended: the rotating handler belongs to the server's process."""
    handler = logging.FileHandler(logs.log_file(), encoding="utf-8")
    handler.setFormatter(logging.Formatter(logs.LOG_FORMAT, logs.DATE_FORMAT))
    handler.addFilter(_ContextFilter())
    root = logging.getLogger("nexdiary")
    level = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    try:
        token = resets.server_reset_link(KontenStore(db), account.name, days=days).token
        logger.warning("Password link made on the server with python -m app.reset_link name=%s", account.name)
    finally:
        root.removeHandler(handler)
        root.setLevel(level)
        handler.close()
    return token


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.reset_link",
        description="Print a link to set a new password for an account. It works once.",
    )
    parser.add_argument(
        "name", nargs="?",
        help="the username or the address the account signs in with; without it, the accounts are listed",
    )
    parser.add_argument("--days", type=int, choices=resets.OPERATOR_DAYS, default=resets.OPERATOR_DAYS_DEFAULT,
                        help="how long the link holds (default: 1 day)")
    args = parser.parse_args(argv)

    if hasattr(os, "getuid") and os.getuid() == 0:
        print(ROOT_REFUSED, file=sys.stderr)
        return 2
    if not get_settings().database_path.exists():
        print("There is no database yet. Start nexdiary once and set it up.", file=sys.stderr)
        return 1
    with engine.connect() as connection:
        version = schema_version(connection)
    if version != SCHEMA_VERSION:
        print(f"The database has schema {version}, this nexdiary expects {SCHEMA_VERSION}. Start the server once, "
              "then try again.", file=sys.stderr)
        return 1

    with SessionLocal() as db:
        accounts = list(db.scalars(select(Account).order_by(Account.name)))
        if not args.name:
            for row in accounts:
                role = "operator" if row.role == OPERATOR else "member"
                state = ", deleted" if row.deleted_at is not None else ", blocked" if row.blocked_at is not None else ""
                print(f"{row.name}  ({role}{state})")
            return 0
        found = nexkonten.login.resolve_login(KontenStore(db), args.name)
        account = db.get(Account, int(found.id)) if found is not None else None
        if account is None:
            names = ", ".join(row.name for row in accounts) or "none"
            print(f"No account with the username or address '{args.name}'. Accounts: {names}", file=sys.stderr)
            return 1
        if account.deleted_at is not None:
            print(f"The account '{account.name}' is deleted. An operator can bring it back under Server › Accounts.",
                  file=sys.stderr)
            return 1
        if account.blocked_at is not None:
            print(f"The account '{account.name}' is blocked. An operator can unblock it under Server › Accounts.",
                  file=sys.stderr)
            return 1
        if account.role != OPERATOR and not settings_service.get(db, "password_login"):
            print("Signing in with a password is switched off on this server; a link works only for an operator.",
                  file=sys.stderr)
            return 1

        token = _make(db, account, args.days)
        base = settings_service.public_url(db)
        link = f"{base}/reset/{token}" if base else ""

    if link:
        print(link)
    else:
        print(f"/reset/{token}")
        print("Open this path at the address you use for nexdiary, for example http://192.0.2.10:8550/reset/...",
              file=sys.stderr)
    hours = "24 hours" if args.days == 1 else f"{args.days} days"
    print(f"The link works once and for {hours}. Your second factor stays: sign in with the new password, then with "
          "the code from your app, a passkey or one of your recovery codes.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
