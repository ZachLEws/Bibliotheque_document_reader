# Path from repository root: bureau/__main__.py
from . import i18n

i18n.choose()  # before the labels built at import time
from .app import run

run()
