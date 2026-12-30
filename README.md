# Bibliotheque_document_reader

## Build the application

Install the application dependencies and PyInstaller in the build environment:

```powershell
py -m pip install -r requirements.txt
py -m PyInstaller --clean --noconfirm Bibliotheque.spec
```

The local one-folder build is created at `dist\Bibliotheque\Bibliotheque.exe`
on Windows. The spec bundles root `index.json` and files under `assets\`.
GitHub Actions builds and packages Windows, Apple Silicon macOS, and Intel
macOS versions using `.github/workflows/build.yml`.
The application icon is set from `assets\images\biblio.icns`; Windows uses its
generated `.ico` counterpart.

## Run from source

From the repository root, install `requirements.txt`, then launch with either
`py main.py` or `py -m bureau`. The original `src\main.py` entry point remains
available for existing build and launch commands.

GitHub Actions runs only when a version tag such as `v1.0.0` is pushed; pushes
to branches and manual dispatches do not start builds. Each platform builds and
attaches its installer independently, and the GitHub Release appears when the
tag is pushed, with assets arriving as each build finishes:

```powershell
git tag v1.0.0
git push origin v1.0.0
```

Windows gets a per-user setup executable with a Start-menu shortcut and an
optional desktop shortcut. Each macOS build gets a DMG with an Applications
shortcut. The PDF library remains in the user's Documents folder, separate from
the installation, so uninstalling the app does not remove it. macOS builds are
not signed or notarized; Gatekeeper may ask the user to confirm opening them.
The Apple Silicon build uses GitHub's older `macos-15` ARM64 runner and is
intended to run on newer Apple Silicon Macs, including M4 systems.

## Runtime folders

- **Bundled resources:** PyInstaller's application resource directory contains
  `index.json` and `assets\`. They are read through `bureau.paths.resource_path`;
  they are never used for writable application state.
- **Default library:** On first launch, the app creates a `Bibliotheque\`
  folder inside the Windows Documents location reported by Qt, with
  `index.json` (copied from the bundled index) and `bibliothèque\` for PDFs.
  This may be redirected, for example to `%USERPROFILE%\OneDrive\Documents\`.
  If the library is empty, the app offers to open the PDF folder in Explorer
  (or Finder on macOS) and shows where to add documents. The library folder can
  be changed in the app settings. Existing library folders can also be opened
  by passing their path to the application.
- **Cache:** SQLite search data and generated thumbnails go to Qt's
  per-application cache location, in a subfolder keyed to the library path.
  On Windows this is under `%LOCALAPPDATA%\bibliotheque\bureau\cache\libraries\`.
  It is safe to delete this cache; the app can rebuild it from the library.

The PDF collection itself is not included in this repository or in the
PyInstaller bundle. On a new computer, copy/sync your PDFs into the library's
`bibliothèque\` folder; the build can only transfer PDFs that are explicitly
included in the project or release.

## Supported files and projects

Besides PDFs, the `bibliothèque\` folder can hold documents, presentations,
spreadsheets, images, code and text files, archives, audio and video. Subfolders
are scanned. A subfolder containing `.git`, `.vscode`, `pyproject.toml`,
`package.json`, `Cargo.toml`, `go.mod` or a `.sln` file is listed as a single
project. Dependency, build, cache and version-control folders are skipped, and
links to other folders are not followed.

Text indexing, OCR, the built-in viewer, printing, PDF export, PDF tools and ZIP
sharing apply to PDFs only. Other entries open with the computer's default
application (a project opens its folder).

## Use a different PDF collection

The app discovers PDFs placed in the library's `bibliothèque\` folder; they do
not have to be listed in `index.json` to appear. The index provides optional
metadata such as grade levels and subjects. To ship a different set of metadata,
edit the repository's root `index.json` before building; that file is bundled
and copied into the default library on first launch.

For example, an index entry can look like this:

```json
"local:my-document.pdf": {
  "fichiers": ["my-document.pdf"],
  "niveaux": ["primaire_3"],
  "matieres": ["français"]
}
```

For an existing installation, update that library's own `index.json` instead.
The app does not replace an existing index with the bundled one.
