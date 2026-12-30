# PyInstaller one-folder build. Keep user data out of this bundle.
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

project_root = Path(SPECPATH)
src_dir = project_root / "src"
icon_file = project_root / "assets" / "images" / ("biblio.ico" if sys.platform == "win32" else "biblio.icns")
datas = [(str(project_root / "index.json"), ".")]
assets_dir = project_root / "assets"

for current_dir, _, filenames in os.walk(assets_dir):
    for filename in filenames:
        source = Path(current_dir) / filename
        destination = Path("assets") / source.relative_to(assets_dir).parent
        datas.append((str(source), str(destination)))

a = Analysis(
    [str(src_dir / "main.py")],
    pathex=[str(project_root), str(src_dir)],
    binaries=[],
    datas=datas,
    hiddenimports=collect_submodules("pygments.lexers"),  # loaded by name
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Bibliotheque",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    icon=str(icon_file),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    name="Bibliotheque",
)
