"""French in what the server says by itself (issue #8): the pushes, the mails, the notifications of the paired devices
and the starting values speak French to a French account, line for line as German and English, with the same
placeholders; dates read "3 décembre 2026" ("1er" for the first); any other language still reads English. The French
says "vous" like the interface and uses typographic apostrophes."""

from __future__ import annotations

import ast
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from string import Formatter
from typing import Any

import pytest

from app.models import Account
from app.routers.auth import SHIPPED
from app.services import app_write, autowrite, book, capsules, diary, geraete, notices, reminders, teilen_store

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"

#: Every table of words the server keeps by language.
TABLES: dict[str, dict[str, Any]] = {
    "notices.TEXTS": notices.TEXTS,
    "notices.RESET_TEXTS": notices.RESET_TEXTS,
    "notices.UNLINKED_TEXTS": notices.UNLINKED_TEXTS,
    "notices.UNLINKED_MAIL": notices.UNLINKED_MAIL,
    "notices.MCP_TEXTS": notices.MCP_TEXTS,
    "notices.MCP_TOOLS": notices.MCP_TOOLS,
    "reminders.TEXTS": reminders.TEXTS,
    "capsules.TEXTS": capsules.TEXTS,
    "book.TEXTS": book.TEXTS,
    "autowrite.TEXTS": autowrite.TEXTS,
    "geraete.WORDS": geraete.WORDS,
    "diary.STARTING_VALUES": diary.STARTING_VALUES,
}
LANGUAGE_OF = (notices.language_of, reminders.language_of, capsules.language_of, geraete.language_of)


def _shape(value: Any) -> Any:
    """The form of a value with its placeholders in place of its words: two languages must have the same."""
    if isinstance(value, str):
        return sorted(name for _, name, _, _ in Formatter().parse(value) if name)
    if isinstance(value, dict):
        return {key: _shape(inner) for key, inner in value.items()}
    if isinstance(value, (tuple, list)):
        return [_shape(inner) for inner in value]
    return value


def _words(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [word for inner in value.values() for word in _words(inner)]
    if isinstance(value, (tuple, list)):
        return [word for inner in value for word in _words(inner)]
    return []


@pytest.mark.parametrize("name", list(TABLES))
def test_every_table_speaks_french_built_like_english(name: str) -> None:
    table = TABLES[name]
    assert set(table) == {"de", "en", "fr"}, name
    assert _shape(table["fr"]) == _shape(table["en"]) == _shape(table["de"]), name


@pytest.mark.parametrize("name", list(TABLES))
def test_the_french_says_vous_with_typographic_apostrophes(name: str) -> None:
    for line in _words(TABLES[name]["fr"]):
        assert not re.search(r"\b(tu|te|toi|ton|ta|tes)\b", line, re.IGNORECASE), line
        assert "'" not in line, line


def test_french_is_chosen_for_french_and_english_stays_the_fallback() -> None:
    for language_of in LANGUAGE_OF:
        assert [language_of(code) for code in ("fr", "fr-CA", "FR-fr", "de-AT", "en-GB", "es", "", "garbage")] == \
            ["fr", "fr", "fr", "de", "en", "en", "en", "en"]
    assert app_write.language_of(Account(language="fr-BE")) == "fr"
    assert app_write.language_of(Account(language="it")) == "en"


def test_dates_read_in_french_with_the_first_of_the_month() -> None:
    assert notices.date_words("2026-12-03", "fr") == "3 décembre 2026"
    assert notices.date_words("2026-12-01", "fr") == "1er décembre 2026"
    assert notices.date_words("2026-12-01", "en") == "1 December 2026"
    assert notices.date_words("2026-12-01", "de") == "1. Dezember 2026"
    assert geraete.date_words("2027-01-01", "fr") == "1er janvier 2027"
    assert geraete.date_words("2026-08-15", "fr") == "15 août 2026"
    assert teilen_store.date_words("2026-10-05", "fr-FR") == "5 octobre 2026"
    for months in (notices.MONTHS, geraete.MONTHS, app_write.MONTHS):
        assert set(months) == {"de", "en", "fr"} and all(len(names) == 12 for names in months.values())


def test_a_sign_in_and_a_version_say_the_moment_in_french() -> None:
    anna = Account(name="anna", language="fr", profile={"timezone": "Europe/Paris"})
    moment = datetime(2026, 12, 1, 13, 5, tzinfo=UTC)
    assert notices.when_of(moment, anna, "fr") == "1er décembre à 14:05"
    assert app_write.conflict_prompt(anna, what="note", saved=moment) == \
        "Autre version de cette note, enregistrée le 1er décembre 2026 à 14:05"
    assert app_write.conflict_prompt(anna, what="page", saved=moment, locked=True).endswith(
        ", le jour était déjà verrouillé")


def test_a_device_hears_its_notification_in_french() -> None:
    lea = Account(name="lea", language="fr")
    title, text = geraete.WORDS["fr"][geraete.SHARED]
    sent = geraete.message(lea, geraete.SHARED, geraete.SHARED, name="Mila", day="2026-12-01")
    assert title == "Jour partagé" and text.format(name="Mila", date="1er décembre 2026") in json.dumps(
        sent, ensure_ascii=False)


def test_the_reminders_say_what_the_interface_shows_in_its_preview() -> None:
    preview = json.loads((FRONTEND / "i18n" / "fr.json").read_text(encoding="utf-8"))["me"]["remind"]
    assert reminders.text("fr", "daily", 0, None) == preview["dailyText"]
    assert reminders.text("fr", "pause", 1, None) == preview["pauseText_one"]
    assert reminders.text("fr", "pause", 4, None) == preview["pauseText_other"].replace("{{count}}", "4")
    assert reminders.text("fr", "goal", 1, None) == preview["goalText_one"].replace("{{count}}", "1")
    assert reminders.text("fr", "goal", 2, None) == preview["goalText_other"].replace("{{count}}", "2")
    assert reminders.TEXTS["fr"]["asked"] == preview["asked"].replace("{{question}}", "{question}")


def test_a_french_account_starts_with_french_values() -> None:
    names = [entry["name"] for entry in diary.STARTING_VALUES["fr"]]
    assert names == ["Humeur", "Santé", "Sommeil", "Journée de travail", "Relation"]
    assert [entry["active"] for entry in diary.STARTING_VALUES["fr"]] == \
        [entry["active"] for entry in diary.STARTING_VALUES["en"]]


# --- A table that is added later ---------------------------------------------------------------------------------------

APP = Path(__file__).resolve().parents[1] / "app"


def _tables_in(source: str) -> list[tuple[int, set[str]]]:
    """Every dictionary by language in a source: a literal with the keys ``de`` and ``en`` and its own words (a row put
    together from variables, as in ``feelings``, is not one), with its line and its languages."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Dict):
            continue
        entries = {key.value: value for key, value in zip(node.keys, node.values, strict=True)
                   if isinstance(key, ast.Constant) and isinstance(key.value, str)}
        if {"de", "en"} <= set(entries) and not isinstance(entries["de"], ast.Name):
            found.append((node.lineno, set(entries)))
    return found


def test_no_table_of_the_server_forgets_a_shipped_language() -> None:
    """The book of the year had none in French up to 0.22.3: the interface showed a French preview, the PDF came in
    English."""
    counted, missing = 0, []
    for path in sorted(APP.rglob("*.py")):
        if "vendor" in path.parts:
            continue
        for line, languages in _tables_in(path.read_text(encoding="utf-8")):
            counted += 1
            missing += [f"{path.relative_to(APP)}:{line}: {code}" for code in SHIPPED if code not in languages]
    assert missing == []
    # The reading finds them: the ones there were when this was written, not a handful by accident.
    assert counted >= 30
    assert _tables_in('A = {"de": "Kopie", "en": "Copy"}') == [(1, {"de", "en"})]


def test_the_shipped_languages_of_server_and_interface_agree() -> None:
    assert {path.stem for path in (FRONTEND / "i18n").glob("??.json")} == set(SHIPPED)
