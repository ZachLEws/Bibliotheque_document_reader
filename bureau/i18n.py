"""Interface language. French is the source text; English is looked up in i18n_en.

Only what is shown is translated. Stored values (tags, group and folder names, colour scheme
names, tracker values, keys of JSON files) stay as they are in both languages, so changing the
language never changes a file or a setting.

The entry points call choose() before the rest of the application is imported: some labels are
built at import time, which is also why a change of language takes effect at the next start."""
# Path from repository root: bureau/i18n.py
import os

from .i18n_en import EN

ENV = "BIBLIOTHEQUE_LANG"  # also passed on to the processes this one starts
LANGUAGES = ("fr", "en")


def language():
    value = os.environ.get(ENV)
    return value if value in LANGUAGES else "fr"


def tr(text):
    """The text in the interface language. Values go in after: tr("{0} fichier(s)").format(n)."""
    return EN.get(text, text) if language() == "en" else text


def _store():
    from PySide6.QtCore import QSettings
    return QSettings("bibliotheque", "workspaces")


def saved_choice():
    """"fr", "en", or "" to follow the computer."""
    value = _store().value("language", "")
    return value if value in LANGUAGES else ""


def save_choice(value):
    store = _store()
    store.setValue("language", value)
    store.sync()


def choose():
    """Settle the language of this process: the one already passed to it, else the saved
    choice, else English on an English computer and French on any other."""
    if os.environ.get(ENV) in LANGUAGES:
        return
    from PySide6.QtCore import QLocale
    os.environ[ENV] = saved_choice() or ("en" if QLocale.system().name().startswith("en") else "fr")


def install_qt_translation(app):
    """Qt's own words (Yes, Cancel, the file dialogs) are English unless a translation is loaded."""
    if language() != "fr":
        return
    from PySide6.QtCore import QLibraryInfo, QTranslator
    translator = QTranslator(app)
    if translator.load("qtbase_fr", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(translator)


_MONTHS = ("January February March April May June July August September October November December").split()


def _french_month(number):
    from .constants import MONTHS
    return MONTHS[number - 1]


def month_day(day):
    """"1er mars", "March 1"."""
    if language() == "en":
        return f"{_MONTHS[day.month - 1]} {day.day}"
    return f"{day.day}{'er' if day.day == 1 else ''} {_french_month(day.month)}"


def long_date(day):
    """"1er mars 2026", "March 1, 2026"."""
    return f"{month_day(day)}{',' if language() == 'en' else ''} {day.year}"


def school_year(number):
    """"3e année", "Year 3"."""
    if language() == "en":
        return f"Year {number}"
    return f"{number}{'re' if number == 1 else 'e'} année"


def decimal(text):
    """A number written with a point, as the interface language writes it."""
    return text if language() == "en" else text.replace(".", ",")
