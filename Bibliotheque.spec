# PyInstaller one-folder build. Keep user data out of this bundle.
import os
from pathlib import Path

project_root = Path(SPECPATH)
src_dir = project_root / "src"
datas = [(str(project_root / "index.json"), ".")]
assets_dir = project_root / "assets"

for current_dir, _, filenames in os.walk(assets_dir):
    for filename in filenames:
        source = Path(current_dir) / filename
        destination = Path("assets") / source.relative_to(assets_dir).parent
        datas.append((str(source), str(destination)))

a = Analysis(
    [str(src_dir / "main.py")],
    pathex=[str(src_dir)],
    binaries=[],
    datas=datas,
    hiddenimports=[],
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
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    name="Bibliotheque",
)
