"""Feelings a person may name: one on any note, one for the whole day (issue #9).

The words are arranged by two axes, energy (high or low) and how pleasant the feeling is, into four fields. The list is
nexdiary's own. A feeling is kept by its id (an English word in lower case), never by the words shown: the words may
change and come in every language the interface has, the id stays. A note keeps its feeling sealed in ``notes``
(``feeling_enc``), a day keeps its own in the sealed content of the page (``feeling``).

The interface shows the words from its own language files (``frontend/src/i18n``, ``feelings.words``) and the order from
``frontend/src/lib/feelings.json``; ``tests/test_feelings.py`` holds them to this list. French comes from a person who
speaks it (``FRENCH``); a word missing there is said in English (``word``). The app gets the list in
``docs/pruefsaetze/gefuehle.json``.
"""

from __future__ import annotations

from typing import Any

from ..errors import error

#: The four fields, in the order they are shown: high energy first, pleasant first.
QUADRANTS: tuple[str, ...] = ("high_pleasant", "high_unpleasant", "low_pleasant", "low_unpleasant")

#: The words of each field: id, German, English (French in ``FRENCH``). In the order they are shown.
WORDS: dict[str, list[tuple[str, str, str]]] = {
    "high_pleasant": [
        ("happy", "glücklich", "happy"),
        ("cheerful", "fröhlich", "cheerful"),
        ("excited", "begeistert", "excited"),
        ("eager", "voller Vorfreude", "eager"),
        ("energetic", "voller Energie", "full of energy"),
        ("motivated", "motiviert", "motivated"),
        ("inspired", "inspiriert", "inspired"),
        ("curious", "neugierig", "curious"),
        ("proud", "stolz", "proud"),
        ("hopeful", "zuversichtlich", "hopeful"),
        ("playful", "übermütig", "playful"),
        ("in_love", "verliebt", "in love"),
    ],
    "high_unpleasant": [
        ("stressed", "gestresst", "stressed"),
        ("nervous", "nervös", "nervous"),
        ("anxious", "ängstlich", "anxious"),
        ("worried", "besorgt", "worried"),
        ("restless", "unruhig", "restless"),
        ("overwhelmed", "überfordert", "overwhelmed"),
        ("annoyed", "genervt", "annoyed"),
        ("irritable", "gereizt", "irritable"),
        ("frustrated", "frustriert", "frustrated"),
        ("angry", "wütend", "angry"),
        ("jealous", "eifersüchtig", "jealous"),
        ("startled", "erschrocken", "startled"),
    ],
    "low_pleasant": [
        ("calm", "ruhig", "calm"),
        ("relaxed", "entspannt", "relaxed"),
        ("content", "zufrieden", "content"),
        ("at_peace", "gelassen", "at peace"),
        ("balanced", "ausgeglichen", "balanced"),
        ("cosy", "gemütlich", "cosy"),
        ("safe", "geborgen", "safe"),
        ("grateful", "dankbar", "grateful"),
        ("relieved", "erleichtert", "relieved"),
        ("touched", "gerührt", "touched"),
        ("loved", "geliebt", "loved"),
        ("carefree", "unbeschwert", "carefree"),
    ],
    "low_unpleasant": [
        ("tired", "müde", "tired"),
        ("exhausted", "erschöpft", "exhausted"),
        ("listless", "lustlos", "listless"),
        ("bored", "gelangweilt", "bored"),
        ("sad", "traurig", "sad"),
        ("lonely", "einsam", "lonely"),
        ("disappointed", "enttäuscht", "disappointed"),
        ("hurt", "gekränkt", "hurt"),
        ("discouraged", "mutlos", "discouraged"),
        ("wistful", "wehmütig", "wistful"),
        ("ashamed", "beschämt", "ashamed"),
        ("empty", "leer", "empty"),
    ],
}

#: French words by id, in the order of ``WORDS``. An adjective takes the gender of the person in French; nexdiary
#: knows none, so these are the masculine forms. A missing one is said in English.
FRENCH: dict[str, str] = {
    "happy": "heureux", "cheerful": "joyeux", "excited": "enthousiaste", "eager": "impatient",
    "energetic": "plein d’énergie", "motivated": "motivé", "inspired": "inspiré", "curious": "curieux", "proud": "fier",
    "hopeful": "confiant", "playful": "enjoué", "in_love": "amoureux",
    "stressed": "stressé", "nervous": "nerveux", "anxious": "anxieux", "worried": "inquiet", "restless": "agité",
    "overwhelmed": "débordé", "annoyed": "agacé", "irritable": "à cran", "frustrated": "frustré", "angry": "en colère",
    "jealous": "jaloux", "startled": "effrayé",
    "calm": "calme", "relaxed": "détendu", "content": "satisfait", "at_peace": "serein", "balanced": "équilibré",
    "cosy": "confortable", "safe": "en sécurité", "grateful": "reconnaissant", "relieved": "soulagé",
    "touched": "ému", "loved": "aimé", "carefree": "insouciant",
    "tired": "fatigué", "exhausted": "épuisé", "listless": "démotivé", "bored": "ennuyé", "sad": "triste",
    "lonely": "seul", "disappointed": "déçu", "hurt": "blessé", "discouraged": "découragé", "wistful": "nostalgique",
    "ashamed": "honteux", "empty": "vide",
}

#: Every feeling by its id: its field and its words.
CATALOGUE: dict[str, dict[str, str]] = {
    fid: {"quadrant": quadrant, "de": de, "en": en}
    for quadrant, words in WORDS.items() for fid, de, en in words
}

#: The group of the questions of the day the field of a day leans to (``prompts.order_of_day``).
LEANS: dict[str, str] = {
    "high_pleasant": "schoen",
    "high_unpleasant": "gefuehle",
    "low_pleasant": "dank",
    "low_unpleasant": "gefuehle",
}

ID_MAX = 24


def known(value: Any) -> bool:
    return isinstance(value, str) and value in CATALOGUE


def check(value: Any) -> str | None:
    """A feeling as it may be kept: a known id, or None for none. ``feeling_unknown`` for anything else."""
    if value is None:
        return None
    if not known(value):
        raise error("feeling_unknown", "There is no such feeling.", 422)
    return str(value)


def kept(value: Any) -> str | None:
    """A feeling as stored, as it may be shown: a known id, else none (a word a newer nexdiary had, a damaged value)."""
    return value if known(value) else None


def quadrant_of(value: Any) -> str | None:
    return CATALOGUE[value]["quadrant"] if known(value) else None


def word(value: Any, language: str) -> str | None:
    """The word of a feeling in a language (German, English, French; any other: English)."""
    if not known(value):
        return None
    code = (language or "").split("-")[0].lower()
    if code == "fr":
        return FRENCH.get(value) or CATALOGUE[value]["en"]
    return CATALOGUE[value]["de" if code == "de" else "en"]


def of_day(day_feeling: Any, notes: list[dict[str, Any]]) -> str | None:
    """The field of a day: the one of the feeling named for the whole day, else the one of the feeling named last on a
    note (notes oldest first), else none."""
    if known(day_feeling):
        return quadrant_of(day_feeling)
    for note in reversed(notes):
        if known(note.get("feeling")):
            return quadrant_of(note["feeling"])
    return None


def catalogue_view() -> dict[str, Any]:
    """The list as the app reads it: the fields in order, each with its words in order (id, German, English, French
    where it is given)."""
    return {"quadrants": [
        {"id": quadrant, "words": [{"id": fid, "de": de, "en": en, **({"fr": FRENCH[fid]} if fid in FRENCH else {})}
                                   for fid, de, en in WORDS[quadrant]]}
        for quadrant in QUADRANTS
    ]}


__all__ = ["CATALOGUE", "LEANS", "QUADRANTS", "WORDS", "catalogue_view", "check", "kept", "known", "of_day",
           "quadrant_of", "word"]
