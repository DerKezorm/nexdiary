"""Writes the test sets for the app (``docs/pruefsaetze/*.json``): inputs and what the server computes for them.

The iPhone and iPad app computes some things itself, always when it keeps the diary on the device and without a
connection otherwise (contract ``vertrag-app1.md`` 9): the streak, the cover it suggests, the question of the day, the
short entry, words and excerpts, the shape of a templated text, the family question, the feelings in the
statistics. Its ports read these files in their own tests and must come to the same results. Every value here is
computed by the server's own functions, so the files are the server's word; ``tests/test_pruefsaetze.py`` fails while
they do not match the code.

Only made-up input. After a change of those functions:

    python scripts/pruefsaetze.py
"""

from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parent.parent
TARGET = BACKEND.parent / "docs" / "pruefsaetze"
sys.path.insert(0, str(BACKEND))

from app.services import covers, diary, family, feelings, prompts, short_entry, stats, streaks, templates  # noqa: E402


def _plain(value: Any) -> Any:
    """Dates as ``YYYY-MM-DD``, tuples as lists: JSON as the app reads it."""
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        items = sorted(value) if isinstance(value, set | frozenset) else value
        return [_plain(item) for item in items]
    return value


# --- The streak ------------------------------------------------------------------------------------------------------


def _history(start: str, pattern: str, long_every: int = 0) -> dict[str, int]:
    """Written days from ``start`` on: ``x`` written, ``.`` not; every ``long_every``-th written page is long."""
    first = date.fromisoformat(start)
    out: dict[str, int] = {}
    count = 0
    for offset, mark in enumerate(pattern):
        if mark == "x":
            count += 1
            out[(first + timedelta(days=offset)).isoformat()] = 320 if long_every and count % long_every == 0 else 40
    return out


STREAK_CASES: list[tuple[str, dict[str, int], str, int]] = [
    ("nothing written", {}, "2026-12-03", 7),
    ("today only", {"2026-12-03": 12}, "2026-12-03", 7),
    ("yesterday only, today still open", {"2026-12-02": 12}, "2026-12-03", 7),
    ("ten days in a row earn a shield", _history("2026-11-20", "xxxxxxxxxxxxxx"), "2026-12-03", 7),
    ("a missed day eats a shield", _history("2026-11-10", "xxxxxxxxxxxx.xxxxxxxxx"), "2026-12-03", 7),
    ("two missed days without shields end it", _history("2026-11-20", "xxxxx..xxxxxx"), "2026-12-03", 7),
    ("long pages earn shields too", _history("2026-11-01", "xxx.xxxx.xxx..xxxxxxxxxxxxxxxxx", 3), "2026-12-01", 7),
    ("a weekly goal of three", _history("2026-10-05", "xx.x...x.xx...xxx.....x.x.x..xxx..x...xx.xx.x....x"),
     "2026-11-23", 3),
    ("a weekly goal of one, a week missed", _history("2026-10-05", "x......x..............x......x......x"),
     "2026-11-10", 1),
    ("the longest one lies in the past", _history("2026-09-01", "x" * 25 + "..." + "xxxx"), "2026-09-29", 7),
    ("a year across the turn", _history("2025-12-20", "x" * 20), "2026-01-08", 5),
]


def streak_set() -> dict[str, Any]:
    cases = []
    for name, written, today, goal in STREAK_CASES:
        result = streaks.compute({date.fromisoformat(day): words for day, words in written.items()},
                                 date.fromisoformat(today), goal)
        cases.append({"name": name, "written": written, "today": today, "goal": goal, "expect": _plain(result)})
    return {"function": "streaks.compute", "long_page_words": streaks.LONG_WORDS, "cases": cases}


# --- The cover suggested --------------------------------------------------------------------------------------------


def cover_set() -> dict[str, Any]:
    cases = []
    for day in ("2026-01-15", "2026-03-01", "2026-05-31", "2026-06-01", "2026-08-31", "2026-09-01", "2026-11-30",
                "2026-12-01"):
        for tags, time in (([], covers.DEFAULT_TIME), (["familie", "kochen"], "morgen"), (["arbeit", "work"], "nacht"),
                           (["Sport", "sport"], "tag"), (["urlaub"], "unbekannt"), (["Urlaub"], "tag")):
            cases.append({"day": day, "tags": tags, "time": time, "expect": covers.suggest(day, tags, time)})
    return {"function": "covers.suggest", "suggestions": covers.SUGGESTIONS, "default_time": covers.DEFAULT_TIME,
            "times": list(covers.TIMES), "seasons": list(covers.SEASONS),
            "motifs": list(covers.MOTIFS), "tag_motifs": [list(pair) for pair in covers.TAG_MOTIFS],
            "defaults": list(covers.DEFAULTS), "cases": cases}


# --- The question of the day ----------------------------------------------------------------------------------------


def prompts_set() -> dict[str, Any]:
    ordered = []
    for key in (1, 2, 42, "installation-6f1c"):
        ids = ["schoen.0", "schoen.1", "schoen.2", "schoen.3", "own.0123456789ab", "dank.0"]
        ordered.append({"key": key, "ids": ids, "expect": prompts._ordered(key, ids)})
    all_sets = [entry["id"] for entry in prompts.SETS]
    on_sets = [entry["id"] for entry in prompts.SETS if entry["on"]]
    own = [{"id": "own.0123456789ab", "text": "Was hat dich gefreut?"}]
    days = []
    for key in (7, "installation-6f1c"):
        for day in ("2026-12-03", "2026-12-06", "2026-12-07"):
            for sets, shift_day, shift, answered in ((on_sets, None, 0, []), (all_sets, day, 2, []),
                                                    (on_sets, day, 1, ["schoen.0", "own.0123456789ab"]),
                                                    ([], None, 0, [])):
                choice = {"on": True, "sets": sets, "own": own, "day": shift_day, "shift": shift}
                days.append({"key": key, "day": day, "choice": choice, "answered": answered,
                             "expect": prompts.order_of_day(key, choice, date.fromisoformat(day), set(answered))})
    # The field of the day's feeling leans the order to one group (``lean``, by ``feelings.LEANS``).
    leaning = []
    for key in (7, "installation-6f1c"):
        for day in ("2026-12-03", "2026-12-06"):
            for sets, lean, answered in ((on_sets, "dank", []), (on_sets, "gefuehle", ["gefuehle.1"]),
                                         (all_sets, "schoen", []), (all_sets, "rueckblick", []),
                                         ([entry for entry in on_sets if entry != "dank"], "dank", [])):
                choice = {"on": True, "sets": sets, "own": own, "day": None, "shift": 0}
                leaning.append({"key": key, "day": day, "choice": choice, "answered": answered, "lean": lean,
                                "expect": prompts.order_of_day(key, choice, date.fromisoformat(day), set(answered),
                                                               lean)})
    return {
        "functions": ["prompts._ordered", "prompts.order_of_day"],
        "hash": "SHA-256 of '<key>|<question id>' as UTF-8, sorted by the digest bytes",
        "sunday_group": prompts.SUNDAY,
        "sets": [{"id": entry["id"], "on": entry["on"], "de": {"name": entry["de"][0], "questions": entry["de"][1]},
                  "en": {"name": entry["en"][0], "questions": entry["en"][1]},
                  "fr": {"name": entry["fr"][0], "questions": entry["fr"][1]}} for entry in prompts.SETS],
        "ordered": ordered,
        "days": days,
        "leaning": leaning,
    }


# --- Feelings ---------------------------------------------------------------------------------------------------------


def feelings_set() -> dict[str, Any]:
    """The words one may name, their fields, where the field of a day leans the question of the day, and which field a
    day has (``feelings.of_day``: the feeling of the whole day, else the one named last on a note)."""
    cases = []
    for name, day_feeling, notes in (
        ("nothing named", None, []),
        ("the day's own feeling", "tired", [{"feeling": "excited"}]),
        ("the last note with a feeling", None, [{"feeling": "calm"}, {"feeling": None}, {"feeling": "angry"},
                                               {"feeling": None}]),
        ("a word this list does not know counts as none", "sparkly", [{"feeling": "grateful"}]),
    ):
        cases.append({"name": name, "day_feeling": day_feeling, "notes": notes,
                      "expect": feelings.of_day(day_feeling, notes)})
    return {
        "functions": ["feelings.of_day"],
        **feelings.catalogue_view(),
        "leans": feelings.LEANS,
        "cases": cases,
    }


def _feeling_case(name: str, today: str, main: str | None, days: list[dict[str, Any]],
                  namings: list[dict[str, Any]]) -> dict[str, Any]:
    """One case of ``stats.feeling_stats``: days with the feeling of the whole day and the main value's rating, the
    feelings named on notes with the hour they were named in (None: written on another day)."""
    pages = [stats.Page(date.fromisoformat(day["date"]), False, 0, (),
                        {main: day["value"]} if main and day.get("value") is not None else {}, False, "",
                        feelings.kept(day.get("feeling"))) for day in days]
    found = [stats.Naming(date.fromisoformat(item["date"]), item["feeling"], item["hour"]) for item in namings]
    return {"name": name, "today": today, "main": main, "days": days, "namings": namings,
            "expect": stats.feeling_stats(pages, found, main, date.fromisoformat(today))}


def _rated_days(first: str, pattern: list[tuple[str | None, int | None]]) -> list[dict[str, Any]]:
    start = date.fromisoformat(first)
    return [{"date": (start + timedelta(days=index)).isoformat(), "feeling": feeling, "value": value}
            for index, (feeling, value) in enumerate(pattern)]


def feeling_stats_set() -> dict[str, Any]:
    """The feelings in the statistics (``stats.feeling_stats``): weeks by field, the words named most, the main value
    per field, the fields by the part of the day."""
    calm_days = _rated_days("2026-11-23", [("calm", 8), ("happy", 9), ("at_peace", 7), ("tired", 3), ("relaxed", 7),
                                           ("calm", 6), (None, 5), ("grateful", 9), ("sparkly", 4), ("tired", 4)])
    return {
        "functions": ["stats.feeling_stats", "stats.daytime"],
        "weeks": stats.FEELING_WEEKS, "top": stats.TOP_FEELINGS, "min_group": stats.MIN_GROUP,
        "daytimes": [{"hour": hour, "part": stats.daytime(hour)} for hour in range(24)],
        "cases": [
            _feeling_case("nothing named", "2026-12-11", "v1",
                          [{"date": "2026-12-10", "feeling": None, "value": 6}], []),
            _feeling_case("no value asked", "2026-12-11", None,
                          [{"date": "2026-12-10", "feeling": "calm", "value": None}],
                          [{"date": "2026-12-10", "feeling": "angry", "hour": 9}]),
            _feeling_case("days and notes over two weeks", "2026-12-02", "v1", calm_days, [
                {"date": "2026-11-23", "feeling": "nervous", "hour": 4},
                {"date": "2026-11-23", "feeling": "excited", "hour": 5},
                {"date": "2026-11-25", "feeling": "content", "hour": 10},
                {"date": "2026-11-25", "feeling": "angry", "hour": 11},
                {"date": "2026-11-27", "feeling": "stressed", "hour": 16},
                {"date": "2026-11-29", "feeling": "sad", "hour": 17},
                {"date": "2026-11-29", "feeling": "lonely", "hour": None},
                {"date": "2026-12-01", "feeling": "nervous", "hour": 23},
                {"date": "2026-12-02", "feeling": "nervous", "hour": 0},
            ]),
            _feeling_case("a tie is broken by the id, older than a year is left out of the weeks", "2026-12-11", "v1",
                          [{"date": "2025-12-01", "feeling": "proud", "value": 6},
                           {"date": "2025-12-08", "feeling": "bored", "value": 2},
                           {"date": "2026-12-11", "feeling": "angry", "value": 4}],
                          [{"date": "2026-12-11", "feeling": "bored", "hour": 12},
                           {"date": "2026-12-11", "feeling": "proud", "hour": 20},
                           {"date": "2026-12-11", "feeling": "cheerful", "hour": 7},
                           {"date": "2026-12-11", "feeling": "hopeful", "hour": 7}]),
        ],
    }


# --- Short entry, words, excerpt, templates, the family question -----------------------------------------------------


TEXTS = [
    "", "Ein Satz.", "# Kein Titel", "- keine Liste", "1. auch nicht", "> kein Zitat", "*Stern* und _Strich_",
    "[Link](https://example.com) & &amp;", "Zeile mit \\ Backslash", "  2) eingerückt", "Emoji 🌨️ und Umlaute äöü",
    "Viele    Leerzeichen\tund Tab", "Hallo, Welt! Wie geht's?", "don't stop-believing 3,5 Kilo",
]

MARKDOWN = [
    "", "Nur ein Absatz.", "## Morgens\nSchnee.\n\n## Abends\nTee und *Kekse*.",
    "Text mit ![Bild](photo:0123456789abcdef) darin.", "> Zitat\n\n- eins\n- zwei\n\n1. erst",
    "Ein [Link](nexfolk:ab12) zu jemandem.", "**fett** und \\*kein Stern\\*", "Wort " * 120,
]


def text_set() -> dict[str, Any]:
    return {
        "short_entry": {"function": "short_entry.as_paragraph", "max": short_entry.TEXT_MAX,
                        "cases": [{"sentence": value, "expect": short_entry.as_paragraph(value)} for value in TEXTS]},
        "words": {"function": "diary.words_in",
                  "cases": [{"text": value, "expect": diary.words_in(value)} for value in TEXTS + MARKDOWN]},
        "excerpt": {"function": "diary.excerpt", "max": diary.EXCERPT_MAX,
                    "cases": [{"markdown": value, "expect": diary.excerpt(value)} for value in MARKDOWN]},
    }


SHAPES = [
    ("## Morgens\nSchnee.\n\n## Abends\nTee.", ["Morgens", "Abends"]),
    ("## Abends\nTee.\n\n## Morgens\nSchnee.", ["Morgens", "Abends"]),
    ("Vorweg.\n\n## Morgens\nSchnee.", ["Morgens", "Mittags", "Abends"]),
    ("## Morgens\neins\n\n## Morgens\nzwei", ["Morgens"]),
    ("## Etwas anderes\nText.", ["Morgens"]),
    ("## morgens!\nKlein geschrieben.", ["Morgens!"]),
    ("Gar keine Überschrift.", ["Was war", "Was kommt"]),
]


def templates_set() -> dict[str, Any]:
    return {"function": "templates.shape",
            "cases": [{"text": value, "headings": headings, "expect": templates.shape(value, headings)}
                      for value, headings in SHAPES]}


def family_set() -> dict[str, Any]:
    first = date(2026, 1, 1)
    days = [(first + timedelta(days=offset)).isoformat() for offset in range(0, 400, 7)]
    return {"functions": ["family.question_of", "family.words_of"],
            "rule": "questions[order[toordinal(day) % len(order)]], toordinal counting 0001-01-01 as 1",
            "prefix": family.PREFIX, "order": list(family._ORDER),
            "questions": [{"de": german, "en": english, "fr": french}
                          for (german, english), french in zip(family.QUESTIONS, family.FRENCH, strict=True)],
            "days": [{"day": day, "expect": family.question_of(day)} for day in days]}


SETS = {
    "serie.json": streak_set,
    "titelbild.json": cover_set,
    "fragen.json": prompts_set,
    "texte.json": text_set,
    "vorlagen.json": templates_set,
    "familienfrage.json": family_set,
    "gefuehle.json": feelings_set,
    "gefuehle_statistik.json": feeling_stats_set,
}


def build() -> dict[str, str]:
    """Every file with what it holds, as written."""
    return {name: json.dumps(make(), ensure_ascii=False, indent=1) + "\n" for name, make in SETS.items()}


def main() -> int:
    TARGET.mkdir(parents=True, exist_ok=True)
    for name, content in build().items():
        (TARGET / name).write_text(content, encoding="utf-8", newline="\n")
        print(f"{name}: {len(content)} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
