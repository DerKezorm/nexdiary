"""The test sets the app's own ports are measured against (``docs/pruefsaetze``, ``scripts/pruefsaetze.py``): they must
say what the server's functions say today, or an app would learn a rule the server no longer keeps."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from datetime import date
from pathlib import Path
from types import ModuleType
from typing import Any

from app.services import covers, family, streaks

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "pruefsaetze.py"


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("pruefsaetze", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _written(name: str) -> dict[str, Any]:
    return dict(json.loads((_script().TARGET / name).read_text(encoding="utf-8")))


def test_the_files_say_what_the_code_says() -> None:
    script = _script()
    built = script.build()
    assert set(built) == {path.name for path in script.TARGET.glob("*.json")}
    stale = [name for name, content in built.items()
             if (script.TARGET / name).read_text(encoding="utf-8") != content]
    assert not stale, f"Out of date, run python scripts/pruefsaetze.py: {stale}"


def test_the_streak_cases_carry_the_rules_they_are_named_for() -> None:
    cases = {case["name"]: case["expect"] for case in _written("serie.json")["cases"]}
    assert cases["nothing written"]["current"] == 0
    assert cases["yesterday only, today still open"]["current"] == 1
    assert cases["ten days in a row earn a shield"]["shields"] == 1
    assert cases["a missed day eats a shield"]["current"] == 21 and cases["a missed day eats a shield"]["rescues"]
    assert cases["two missed days without shields end it"]["current"] == 6
    assert cases["a weekly goal of three"]["unit"] == "weeks"
    assert cases["the longest one lies in the past"]["longest"] == 25
    again = streaks.compute({date(2026, 12, 3): 12}, date(2026, 12, 3), 7)
    assert cases["today only"] == json.loads(json.dumps(again, default=str))


def test_the_order_of_questions_is_the_hash_the_file_names() -> None:
    for case in _written("fragen.json")["ordered"]:
        by_hash = sorted(dict.fromkeys(case["ids"]),
                         key=lambda qid, key=case["key"]: hashlib.sha256(f"{key}|{qid}".encode()).digest())
        assert case["expect"] == by_hash


def test_the_family_question_follows_the_rule_the_file_names() -> None:
    written = _written("familienfrage.json")
    for case in written["days"]:
        index = written["order"][date.fromisoformat(case["day"]).toordinal() % len(written["order"])]
        assert case["expect"] == f"{written['prefix']}.{index}"
        assert family.words_of(case["expect"], "de") == written["questions"][index]["de"]


def test_a_cover_suggestion_starts_with_the_motif_of_a_tag() -> None:
    cases = _written("titelbild.json")["cases"]
    season = covers.season_of("2026-01-15")
    tagged = next(case for case in cases if case["tags"] == ["familie", "kochen"] and case["day"] == "2026-01-15")
    # In the order of the table, not of the tags.
    assert tagged["expect"][:2] == [f"kaffee.morgen.{season}", f"haus.morgen.{season}"]
    twice = next(case for case in cases if case["tags"] == ["arbeit", "work"] and case["day"] == "2026-01-15")
    assert [name.split(".")[0] for name in twice["expect"]].count("stadt") == 1
    upper = next(case for case in cases if case["tags"] == ["Urlaub"] and case["day"] == "2026-01-15")
    assert upper["expect"][0] == f"{covers.DEFAULTS[0]}.tag.{season}", "tags are matched as written"
    assert all(len(case["expect"]) == covers.SUGGESTIONS for case in cases)
