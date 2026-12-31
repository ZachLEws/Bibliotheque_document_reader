"""Check a built package: `python tools/check_package.py dist/Bibliotheque` (or the .app).

Fails on a missing resource, a development or private file, an unrelated package collected
from the build computer, or text that looks like a secret."""
# Path from repository root: tools/check_package.py
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRIVATE_NAMES = {".git", ".claude", ".github", ".env", ".pypirc", "workspaces.txt", "modifications.json", "signets.json",
                 "suivi.json", "archives.json", "library.db", "id_rsa", "id_ed25519", "futur_prompt.md",
                 "prompt_before_release.md"}
# development tools: their presence means the build was not made in a clean environment
FOREIGN = {"ipython", "jupyter", "notebook", "pytest", "_pytest", "pip", "pyinstaller", "cv2", "torch", "huggingface_hub"}
SECRET = re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|\bghp_[A-Za-z0-9]{36}|\bgithub_pat_\w{40}|"
                    rb"\bsk-[A-Za-z0-9_-]{40}|\bAKIA[0-9A-Z]{16}\b")
TEXT = {".txt", ".json", ".ini", ".cfg", ".yml", ".yaml", ".toml", ".py", ".md", ".pem", ".key", ".env", ""}


def required():
    """The resources of the source tree, as paths relative to the resource folder."""
    assets = [p.relative_to(ROOT).as_posix() for p in (ROOT / "assets").rglob("*") if p.is_file()]
    return ["index.json", *sorted(assets)]


def holds_secret(path):
    """Text only: a compiled library (no suffix on macOS) names the key headers it can read."""
    data = path.read_bytes()
    return b"\0" not in data and bool(SECRET.search(data))


def problems(package):
    package = Path(package)
    files = [p for p in package.rglob("*") if p.is_file()]
    names = [p.relative_to(package).as_posix() for p in files]
    found = [f"missing: {wanted}" for wanted in required()
             if not any(name == wanted or name.endswith("/" + wanted) for name in names)]
    private = PRIVATE_NAMES | {p.name for p in (ROOT / "tests").glob("*.py")}  # by name: libraries have tests too
    for path, name in zip(files, names):
        parts = name.split("/")
        if private.intersection(parts):
            found.append(f"development or private file: {name}")
        elif FOREIGN.intersection(part.lower() for part in parts[:-1]):
            found.append(f"unrelated package: {name}")
        elif path.suffix.lower() in TEXT and path.stat().st_size < 5_000_000 and holds_secret(path):
            found.append(f"looks like a secret: {name}")
    return found


if __name__ == "__main__":
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_dir():
        sys.exit("usage: check_package.py <package folder>")
    found = problems(sys.argv[1])
    print("\n".join(found[:50]) if found else "Package OK")
    sys.exit(1 if found else 0)
