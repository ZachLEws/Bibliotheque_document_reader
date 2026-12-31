"""What the home view of a project shows. Everything is only read: no project command is run,
and Git is optional. No window code here."""
# Path from repository root: bureau/overview.py
import os
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path

from . import cards, filetypes, todos
from .i18n import tr

RECENT, GIT_TIMEOUT, SHOWN = 15, 15, 20
# repository settings that make Git start programs chosen by the repository
RUNS_PROGRAMS = re.compile(r"^\s*\[\s*(filter|include|includeif)\b", re.MULTILINE | re.IGNORECASE)


def collect(folder, cancelled=None):
    """{"error": why nothing can be shown, or None, "readme", "manifests", "recent",
    "languages", "framework", "git", "problems"}."""
    folder = Path(folder)
    result = {"error": None, "readme": None, "manifests": [], "recent": [], "languages": [], "framework": "",
              "git": None, "problems": []}
    try:
        files = todos.project_files(folder, result["problems"], cancelled)
    except OSError:
        result["error"] = tr("Ce dossier n’existe plus ou n’est pas accessible.")
        return result
    for path in filetypes.key_files(folder):
        if path.name.casefold() in filetypes.READMES:
            result["readme"] = path
        else:
            result["manifests"].append(path)
    newest = sorted(files.items(), key=lambda x: -x[1][0])[:RECENT]
    result["recent"] = [(name, values[0] / 1e9) for name, values in newest]
    counts = Counter(cards.LANGUAGES[s] for s in (os.path.splitext(n)[1].lower() for n in files) if s in cards.LANGUAGES)
    result["languages"] = counts.most_common()
    result["framework"] = cards.project_info(str(folder))["framework"]
    result["git"] = git_info(folder)
    return result


def _text(path, limit=65536):
    with open(path, "rb") as file:
        return file.read(limit).decode("utf-8", "replace")


def find_repository(folder):
    """(top folder, .git folder) of the repository holding a folder, or None. The home folder
    is not searched above a project inside it."""
    home = os.path.normcase(os.path.realpath(Path.home()))
    folder = Path(os.path.realpath(folder))
    for candidate in (folder, *folder.parents):
        if candidate != folder and os.path.normcase(str(candidate)) == home:
            return None
        dot = candidate / ".git"
        try:
            if dot.is_dir():
                return candidate, dot
            if dot.is_file():  # a worktree or a submodule
                link = _text(dot).partition("gitdir:")[2].strip()
                return (candidate, (candidate / link).resolve()) if link else None
        except OSError:
            return None


def git_program(folder):
    """The installed Git, never one found in the current folder or in the project."""
    found = shutil.which("git")
    if found and os.path.isabs(found) and not Path(os.path.realpath(found)).is_relative_to(os.path.realpath(folder)):
        return found


def _safe_to_ask(gitdir):
    common = gitdir
    if (gitdir / "commondir").is_file():
        common = (gitdir / _text(gitdir / "commondir").strip()).resolve()
    for config in (common / "config", gitdir / "config.worktree"):
        if config.exists() and (config.stat().st_size > 1024 ** 2 or RUNS_PROGRAMS.search(_text(config, 1024 ** 2))):
            return False
    return True


def parse_status(output):
    """Counts and names from `git status --porcelain=v1 -z --branch`."""
    result = {"staged": 0, "modified": 0, "untracked": 0, "conflicts": 0, "tracking": "", "files": []}
    entries = iter(output.split("\0"))
    for entry in entries:
        if entry.startswith("## "):
            found = re.search(r"\[(.*)\]$", entry)
            if found:
                result["tracking"] = found[1].replace("ahead", tr("en avance de")).replace("behind", tr("en retard de"))
            continue
        if len(entry) < 4:
            continue
        code, name = entry[:2], entry[3:]
        if "R" in code or "C" in code:
            next(entries, None)  # the former name
        if code == "??":
            result["untracked"] += 1
        elif "U" in code or code in ("AA", "DD"):
            result["conflicts"] += 1
        else:
            result["staged"] += code[0] != " "
            result["modified"] += code[1] != " "
        result["files"].append(f"{code} {name}")
    return result


def git_info(folder):
    """None without a repository, else {"branch", "status": parse_status or None,
    "why": why there is no status, "parent": the repository's folder if it is above}."""
    repository = find_repository(folder)
    if repository is None:
        return None
    top, gitdir = repository
    result = {"branch": "inconnue", "status": None, "why": "",
              "parent": str(top) if os.path.normcase(str(top)) != os.path.normcase(os.path.realpath(folder)) else ""}
    try:
        head = _text(gitdir / "HEAD").strip()
        if head.startswith("ref:"):
            result["branch"] = head[4:].strip().removeprefix("refs/heads/")
        elif head:
            result["branch"] = tr("détachée ({0})").format(head[:8])
        safe = _safe_to_ask(gitdir)
    except OSError:
        result["why"] = tr("Le dossier .git est illisible.")
        return result
    program = git_program(top)
    if not program:
        result["why"] = tr("Git n’est pas installé : la branche vient du dossier .git, l’état n’est pas disponible.")
    elif not safe:
        result["why"] = (tr("L’état n’est pas demandé à Git : la configuration de ce dépôt peut lancer des programmes "
                         "(filtres ou inclusions)."))
    else:
        environment = {k: v for k, v in os.environ.items()
                       if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_CONFIG_PARAMETERS")}
        environment.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")  # nothing is written
        command = [program, "--no-optional-locks", "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}",
                   "-C", str(folder), "status", "--porcelain=v1", "-z", "--branch", "--ignore-submodules=all",
                   "--", "."]
        try:
            done = subprocess.run(command, capture_output=True, timeout=GIT_TIMEOUT, env=environment,
                                  stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if done.returncode:
                message = done.stderr.decode("utf-8", "replace").strip().splitlines()
                result["why"] = tr("Git n’a pas pu donner l’état : ") + (message[0] if message else tr("erreur"))
            else:
                result["status"] = parse_status(done.stdout.decode("utf-8", "replace"))
        except (OSError, subprocess.TimeoutExpired) as error:
            result["why"] = tr("Git n’a pas pu donner l’état : {0}").format(error)
    return result
