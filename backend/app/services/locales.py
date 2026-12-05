"""The operator's own languages, from the shared module ``sprachen`` (``vendor/nexsprachen``, bauplaene/sprachen
1.0.0): JSON files in ``<data_dir>/locales`` (``NEXDIARY_LOCALES_DIR``), one per language, named after its code.

German, English and French ship inside the frontend; a file for one of them lays its texts over the shipped ones. The folder
stays where it was in 0.12.0, so every file there keeps working. The names of before (``available``, ``load``,
``valid_code``, ``save``, ``remove``, ``MAX_BYTES``, ``LocaleError``) come from the module unchanged.
"""

from __future__ import annotations

from pathlib import Path

from ..config import get_settings
from ..vendor.nexsprachen import *  # the module's names are this service's names
from ..vendor.nexsprachen import AppConfig, configure

#: The languages nexdiary ships, each named in itself, in the order of the menus.
BUILT_IN = {"de": "Deutsch", "en": "English", "fr": "Français"}


def _folder() -> Path:
    folder = get_settings().locales_dir
    if folder is None:  # the settings validator fills it; this only satisfies the type
        raise RuntimeError("locales_dir is not set")
    return folder


configure(AppConfig(app_name="nexdiary", folder=_folder, built_in=BUILT_IN))
# ``tidy_at_start`` runs at the app's start (``main.lifespan``), once the folder is there.
