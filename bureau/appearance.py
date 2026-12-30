"""Appearance shared by every workspace, with optional overrides for one workspace.

For each setting: the workspace's override, else the global value, else the built-in default.
The global record is kept per user in the workspace registry, and an override in the settings
of its workspace under "appearance"; being there is what enables it. Each is a single value,
so it is written whole or not at all. The appearance values that older versions saved in "cfg"
are read once, to migrate them, and then left as they are."""
# Path from repository root: bureau/appearance.py
import json

from . import workspaces
from .config import CFG, DEFAULTS, read_saved, scheme_names
from .constants import BUILTIN

SCHEME_KEYS = ("theme", "light_scheme", "dark_scheme")
# Each of these can be overridden by a workspace
KEYS = (*SCHEME_KEYS, "size", "font", "text", "bold", "titles", "lines", "dots")
SHARED = ("schemes",)  # the colour schemes themselves are always global, so their names mean one thing
ALL = KEYS + SHARED
LOCAL = "appearance"  # the overrides, in the settings of a workspace


def record_key():
    user = workspaces.current_user()
    return "appearance" if user == workspaces.primary_user() else f"appearance-user-{user}"


def _read(store, name):
    """The appearance values saved under this name, or None if there is nothing readable."""
    try:
        data = json.loads(store.value(name, ""))
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    return {k: v for k, v in data.items() if k in ALL and type(v) is type(DEFAULTS[k])}


def _write(store, name, data):
    store.setValue(name, json.dumps(data))
    store.sync()


def overrides(store):
    return {k: v for k, v in (_read(store, LOCAL) or {}).items() if k in KEYS}


def _write_overrides(store, data):
    if data:
        _write(store, LOCAL, data)
    else:
        store.remove(LOCAL)
        store.sync()


def record():
    return _read(workspaces.registry(), record_key())


def _spaces():
    """(id, name, settings) of every workspace of the current user, the current one first."""
    spaces, here = workspaces.all_spaces(), workspaces.current()
    return [(key, spaces.get(key, {}).get("name", key), workspaces.store_for(key))
            for key in [here, *(k for k in spaces if k != here)]]


def _legacy(store):
    """What a version without global appearance had saved for one workspace."""
    saved = read_saved(store)
    found = {k: v for k, v in saved.items() if k in ALL and type(v) is type(DEFAULTS[k])}
    if "theme" in found:
        found["theme"] = {"light": "Clair", "dark": "Sombre"}.get(found["theme"], found["theme"])
    return found


def _changed(values):
    return {k: v for k, v in values.items() if v != DEFAULTS[k]}


def migrate():
    """Make the current workspace's appearance the global one. Another workspace keeps, as
    overrides, what was chosen there: values that are neither the built-in default nor the
    global value. The global record is written last: if this is interrupted, it runs again."""
    (_, _, first), *others = _spaces()
    base = _changed(_legacy(first))
    shared = dict(base.get("schemes", {}))
    _write_overrides(first, {})
    for _, name, store in others:
        mine = _legacy(store)
        renamed = {}
        for scheme, colors in mine.get("schemes", {}).items():
            theirs = {**BUILTIN.get(scheme, {}), **colors}
            if scheme not in BUILTIN and scheme not in shared:
                shared[scheme] = colors
            elif theirs != {**BUILTIN.get(scheme, {}), **shared.get(scheme, {})}:
                new, n = f"{scheme} ({name})", 2
                while new in BUILTIN or new in shared and shared[new] != theirs:
                    new, n = f"{scheme} ({name} {n})", n + 1
                shared[new], renamed[scheme] = theirs, new
        local = {}
        for key in KEYS:
            value = mine.get(key, DEFAULTS[key])
            if key in SCHEME_KEYS:
                value = renamed.get(value, value)
            if value != DEFAULTS[key] and value != base.get(key, DEFAULTS[key]):
                local[key] = value
        _write_overrides(store, local)
    data = {**base, **({"schemes": shared} if shared else {})}
    _write(workspaces.registry(), record_key(), data)
    return data


def _usable(key, value):
    """A colour scheme that no longer exists is passed over."""
    return key not in SCHEME_KEYS or value in scheme_names() or key == "theme" and value == "system"


def load(store):
    """Put the appearance of this workspace in CFG."""
    data = record()
    if data is None:
        data = migrate()
    local = overrides(store)
    CFG["schemes"] = data.get("schemes", {})
    for key in KEYS:
        CFG[key] = next((source[key] for source in (local, data) if key in source and _usable(key, source[key])),
                        DEFAULTS[key])


def save_value(store, key, value):
    """Keep a change where the value comes from: the override if there is one, else global."""
    local = overrides(store)
    if key in local:
        _write(store, LOCAL, {**local, key: value})
    else:
        _write(workspaces.registry(), record_key(), {**(record() or {}), key: value})


def set_override(store, key, on):
    """Give this workspace its own value, starting from the one in use, or go back to global."""
    local = overrides(store)
    if on:
        local[key] = CFG[key]
    else:
        local.pop(key, None)
    _write_overrides(store, local)
    load(store)


def reset(store):
    """Back to the global appearance for this workspace."""
    _write_overrides(store, {})
    load(store)


def apply_to_all(store):
    """Make what this workspace shows the global appearance, and drop every override."""
    shown = _changed({key: CFG[key] for key in ALL})
    _write(workspaces.registry(), record_key(), shown)  # first: an interruption changes nothing here
    for _, _, other in _spaces():
        _write_overrides(other, {})
    load(store)


def rename_schemes(renames):
    """Follow renamed (old, new) and deleted (old, None) colour schemes everywhere."""
    def follow(values):
        for old, new in renames:
            for key in SCHEME_KEYS:
                if values.get(key) == old:
                    if new:
                        values[key] = new
                    else:
                        del values[key]
        return values

    _write(workspaces.registry(), record_key(), follow(record() or {}))
    for _, _, store in _spaces():
        _write_overrides(store, follow(overrides(store)))


def save_cfg(store):
    """Save the settings of a workspace. The appearance it had before the migration stays."""
    try:
        saved = json.loads(store.value("cfg", "{}"))
    except ValueError:
        saved = {}
    kept = {k: v for k, v in CFG.items() if k not in ALL}
    store.setValue("cfg", json.dumps({**kept, **{k: saved[k] for k in ALL if k in saved}}))
    store.sync()


def snapshot(store):
    """What a workspace shows, as a global record. Nothing is written."""
    data = record()
    if data is None:
        data = _legacy(store)
    return {**data, **overrides(store)}
