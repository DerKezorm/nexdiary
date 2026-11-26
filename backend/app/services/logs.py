"""Logging, from the shared module ``log`` (``app/vendor/nexlog``, bauplaene/log 1.0.0).

nexdiary writes its log to ``data/logs/nexdiary.log``. The file rolls over at a size limit, three older files are
kept, and files older than 14 days are deleted. Four levels (``quiet``, ``normal``, ``detailed``, ``trace``); the two
deep ones switch themselves off; ``NEXDIARY_LOG_LEVEL`` overrides the stored level. All of it lives in the module now;
this file only tells it what is nexdiary's own and keeps the names every caller used (``from app.services import
logs``).

Messages are English on purpose: log lines end up in bug reports and web searches. ``tests/test_log_language.py``
keeps that rule.

⚠️ What never goes into the log, at any level: anything written in a diary (texts, notes, values, tags, photos),
search terms, passwords, tokens, keys, session identifiers. Sizes, counts, accounts and results do.
``tests/test_log_secrets.py`` scans the code for the obvious mistakes; the module's blacking out is the net below that
rule.
"""

from __future__ import annotations

from pathlib import Path

from .. import private
from ..config import get_settings
from ..vendor import nexlog

# The names of the module, as nexdiary's callers know them.
from ..vendor.nexlog import *

#: nexdiary's API tokens, MCP keys and the tokens and codes of programs: what follows the prefix never reaches the log.
KEY_PREFIXES = ("nxa_", "nxdm_", "nxdr_", "nxdc_")
#: Pillow says a lot about every picture it opens; it stays at WARNING whatever the level (as before the module).
SILENT_LOGGERS = ("PIL",)


def configure(log_dir: Path | None = None) -> None:
    """What the module needs of nexdiary: its name, folder, environment variable and rules. Done once on import, so
    every caller (the start, the tests, ``reset_link``) finds it configured. ``log_dir``: another folder (the contract
    tests)."""
    nexlog.configure(
        nexlog.AppConfig(
            app_name="nexdiary",
            log_dir=log_dir if log_dir is not None else (lambda: get_settings().data_dir / "logs"),
            env_level=lambda: get_settings().log_level or "",
            key_prefixes=KEY_PREFIXES,
            silent_loggers=SILENT_LOGGERS,
            tighten=private.tighten,
        )
    )


configure()
