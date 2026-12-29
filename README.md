# Bibliotheque_document_reader

## Build the application

Install the application dependencies and PyInstaller in the build environment:

```powershell
py -m pip install -r requirements.txt
py -m PyInstaller --clean --noconfirm Bibliotheque.spec
```

The local one-folder build is created at `dist\Bibliotheque\Bibliotheque.exe`
on Windows. The spec bundles root `index.json` and files under `assets\`.
GitHub Actions also builds and packages Windows and macOS versions using
`.github/workflows/build.yml`.

## Runtime folders

- **Bundled resources:** PyInstaller's application resource directory contains
  `index.json` and `assets\`. They are read through `resource_path.py`; they are
  never used for writable application state.
- **Default library:** On first launch, the app creates a `Bibliotheque\`
  folder inside the Windows Documents location reported by Qt, with
  `index.json` (copied from the bundled index) and `bibliothèque\` for PDFs.
  This may be redirected, for example to `%USERPROFILE%\OneDrive\Documents\`.
  The library folder can be changed in the app settings. Existing library
  folders can also be opened by passing their path to the application.
- **Cache:** SQLite search data and generated thumbnails go to Qt's
  per-application cache location, in a subfolder keyed to the library path.
  On Windows this is under `%LOCALAPPDATA%\bibliotheque\bureau\cache\libraries\`.
  It is safe to delete this cache; the app can rebuild it from the library.

The PDF collection itself is not included in this repository or in the
PyInstaller bundle. The bundled index is metadata; place the corresponding PDFs
in the library's `bibliothèque\` folder.

## Use a different PDF collection

The app only lists PDFs named in the library's `index.json`. To ship a different
collection, edit the repository's root `index.json` before building; that file
is bundled and copied into the default library on first launch. Add the
corresponding PDFs to `bibliothèque\` as well.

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
