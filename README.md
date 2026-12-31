# Bibliothèque

A local, offline desktop app to find, read, edit, organize and print your files,
for Windows and macOS (Linux from source). The interface is in French or English.
No account, no network connection and no AI model: your files stay on your computer.

It started as a small helper for a teacher to search and print their PDFs. It grew
from there: more file formats, editors, a file explorer, workspaces for
programmers and for your whole user folder, and much more. The teacher tools are
still here, as one part of a general-purpose library. It is
[open source](#open-source): do what you like with it.

It is a beta: back up your library before installing a new version.

[Download](https://github.com/ZachLEws/Bibliotheque_document_reader/releases) ·
[user guide](docs/USER_GUIDE.md) (install, system requirements, backup, known
limitations, problem reports) · [guide d’utilisation](docs/GUIDE_UTILISATEUR.md)

## Features

**Find**
- Search inside PDFs, text, code, Word, PowerPoint, Excel, OpenDocument, RTF and
  EPUB files (which formats are searched depends on the workspace).
- OCR for scanned PDFs and for text inside images and screenshots (with Tesseract).
- Phrases, exclusions, field filters, « OU », synonyms, highlighted matches and
  similar documents.
- Filter chips, coloured tags, subjects, saved views and Smart Views.
- Windows-wide search shortcut (off by default).

**Read and preview**
- Cover grid with thumbnails, quick preview with Space, preview panel that can be
  detached, side-by-side comparison of documents and of text or code files.
- Built-in PDF viewer with outline, search matches, bookmarks and excerpt export.
- Distraction-free reading view that can read aloud with a voice of your computer.
- Code highlighting and code outline (classes, functions, headings).
- ZIP browsing, preview and safe extraction.

**Edit**
- Text, code, Markdown, CSV, TSV and JSON.
- DOCX, ODT and RTF text; XLSX and ODS cells; PPTX and ODP slide text, notes and
  order. What the editor does not show is kept, with backups and crash recovery.
- PDF tools: rotate, extract, split and remove blank pages (copies by default).

**Organize**
- Groups that are real folders, favorites, lists, tags and notes.
- Edit many entries at once, or rename many files from a pattern, both with undo.
- Weekly planner with notes, time slots and a printable schedule.
- Optional follow-up of dates, reading, warranties, contracts and coursework.
- Archive, trash history, duplicate review, library health check and Downloads
  cleanup.

**Manage files**
- File explorer with tabs, two panes, history, pinned folders, copy, move and
  drag-and-drop.
- Drives, USB devices and network locations; extra scanned folders.
- Show in Explorer or Finder, and optional Windows right-click entries.

**Teach**
- Print exercises or answer keys, booklets, leaflets, mini-zines, contact sheets,
  headers and footers.
- Merged PDF with cover and table of contents, list syllabus (CSV, Markdown,
  HTML), ZIP sharing of lists.

**Program**
- Projects found automatically, project home (README, manifests, languages, Git
  branch and status) and a `TODO` / `FIXME` list.
- Open a project or a single file in your editor, at the matching line.

**Make it yours**
- Workspaces (teacher, programmer, whole user folder and more) and several users.
- Simple, Teacher, Advanced or Custom interface modes.
- Themes, colour schemes, fonts, shortcuts and an application per file format.
- Keyboard navigation and screen reader support, first-run tutorial.
- Problem report that you review and send yourself; the app sends nothing.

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

Build releases in a fresh virtual environment (`py -m venv`), otherwise unrelated
packages installed on the computer can be collected. Check the result with
`py tools/check_package.py dist\Bibliotheque`; `Bibliotheque.exe --self-test report.txt`
checks a built copy without touching settings or libraries. The release workflow
also runs `tools/test_install.ps1` and `tools/test_install_macos.sh`, which install
for real and are meant for throwaway machines only.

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

## How changes are noticed

New, changed, renamed and deleted files are picked up from filesystem
notifications (the `watchdog` package), and only the paths reported are read
again. A whole folder is read again only when notifications were lost, after it
reconnects, and every 30 minutes as a safety net.

Network shares, removable and optical drives (on macOS, anything under
`/Volumes`) are not watched, since watching would hold a removable drive open.
They are read every 5 minutes instead (the library folder every 5 seconds), and
the window says which folders are in that case. The same applies if a watch
can't be set up or `watchdog` is not installed. A folder that is unplugged or
unreachable keeps its files and index.

OCR applies to scanned PDFs and to images; the
built-in viewer and PDF tools apply to PDFs only. A project opens in a window of its own.

**Aide › Formats et outils facultatifs** (also in Settings) shows, for every
extension, what can be searched, previewed, edited, opened and printed on this
computer, and how to install the optional tools. It installs nothing.

### Text inside images

With OCR on and Tesseract installed (French and English), the visible text of
PNG, JPEG, BMP, GIF, WebP and TIFF images, screenshots included, is found by the
library search. The preview panel and the quick preview highlight the matching
words. Images are only read; the text and word positions are kept in the app's
index, updated when a file changes and removed with it. Only the first frame or
page of an animated GIF or multi-page TIFF is read. Images over 20 MB or 40
megapixels are skipped, and the preview says so. SVG, HEIC and AVIF are found by
name only.

Without Tesseract, or with OCR off, images are found by name only and the
preview says why. They are read once OCR is available (restart after installing
Tesseract).

### Downloads cleanup

**Aide › Nettoyer les téléchargements** (also in Settings) reviews the Downloads
folder, or another folder outside the library: files 30 days old or more,
installers and programs, and files identical to another one there or in the
library. They can be grouped by age, type, size or duplicate status, each with
the reason it is listed and, when the file name contains a group or project name,
a suggested destination. Nothing happens until you choose an action, per file or
on a selection, and confirm the preview. Files with copies are removed only
through the duplicate review. Hidden files, unfinished downloads, online-only
files, links and, unless asked, subfolders are left out; projects are never
taken apart.

### Programmer projects

In the Programmer workspace, right-click a project and choose **Accueil du projet**
for its README, manifests, recently changed files, languages, framework, Git
branch and status, and its TODO list. The **TODO** button lists the `TODO` and
`FIXME` comments of every detected project (in the window of one project, those
of that project); opening one uses the editor set for
that format, at that line if the editor accepts a line number.

Both views only read. Dependency, build and version-control folders, files over
1 MB, binary and online-only files are not read, and only changed files are read
again. Git is optional: without it the branch is still shown. The status is not
asked of Git when the repository's own configuration could make it run programs.

### Renaming several files

Select several files, then choose **Renommer en lot** and type a pattern made of
`{nom}` (current name), `{titre}`, `{date}` (last modified), `{projet}`,
`{dossier}` and `{n}` (a number), plus any text. Every old and new name is shown
before you confirm. Extensions are kept (optionally in small letters). Invalid
names, two files getting the same name, and names already in use are refused; so
swapping names takes two passes. Favorites, lists, planner, notes, bookmarks and
the search index follow the files, and custom titles are not changed. If one
renaming fails, all are put back. **Annuler un renommage en lot** restores the
previous names (the last 20 batches are kept). If the app stops partway through a batch, it offers to put the old names back the next time.

### Browsing ZIP archives

Double-click a `.zip` file (or choose **Parcourir l’archive…** in its menu) to see
its folders and, for each entry, the path, size, date and type (from its name).
If you chose an application for `.zip` in « Applications par format », the
double-click still uses it, and the menu entry opens the browser.

- Selecting an image (PNG, JPEG, GIF, BMP, WebP), a PDF, a text or a code file
  previews it from memory: no temporary file is written and nothing is run. SVG
  is shown as text. Limits: 20 MB for an image, 50 MB for a PDF (first 10
  pages); longer text shows its first 400,000 bytes.
- **Extraire la sélection…** (or **Tout extraire…**) asks for a folder, lists every
  destination, and writes only after you confirm. Existing files are kept unless
  you answer yes to replacing them. Entries keep their path inside the archive.
  Cancelling keeps the files already finished and removes the unfinished one.
  On Windows, a « downloaded from the Internet » mark on the archive is copied to
  the extracted files.
- Refused: absolute paths, `..`, drive letters, names Windows cannot hold, symbolic
  links, duplicate names, and writing through a folder link or junction.
  Encrypted entries and compression other than « store » and « deflate » are
  listed but not read: use an external application.
- Limits: 50,000 entries to browse; 10,000 files and 2 GB per extraction; a file
  over 10 MB that expands more than 200 times is refused.

Only ZIP is browsed; 7z, RAR and TAR open in another application.

### Sharing as ZIP

A list or a selection can be exported as a ZIP with its files (PDFs and every
other supported format) and `liste.json`, which records each file's name, title,
type, groups, subjects, tags and answer-key pages. Your notes are included only
if you answer yes when asked. Projects, unsupported file types and missing or
unreadable files are left out and named at the end. Originals are only read, and
an existing ZIP is replaced only after you confirm.

Importing a ZIP copies its files into the library without replacing any: a taken
name gets a number, and a file you already have is reused with your own settings.
ZIP lists made by earlier versions still import; an earlier version importing a
new ZIP takes its PDFs only.

### Applications by format

The first time a file of a format other than PDF is opened, the app asks which
application to use, among the computer's default one, the installed applications
that handle the format, or a program you choose. The answer is remembered for
everyone using this computer account, and changed in Settings › Ouverture ›
« Applications par format ». Turn off « Demander l’application… » to use the
default application for everything not chosen. PDFs keep « Ouvrir les
documents ».

A program takes one argument per line, with `{file}`, `{project_root}` and
`{line}` (the first line matching the search, else 1). No shell is involved, and
`.bat` and `.cmd` programs are refused. In an argument that is a URL, such as
`obsidian://open?path={file}`, the values are percent-encoded; Obsidian opens
only files that are inside one of its vaults.

For a code file inside a project (the closest folder with a marker listed above,
up to the library or your user folder), an editor that has project arguments
offers to open the project or only the file. With the default application, a
script is never run: the app offers to open its folder.

### Cards

PDFs and images show a picture, cached with the other thumbnails. A project
card shows its folder name, main language or framework and the start of its
README. Code files show the logo of their language (from
[Devicon](https://devicon.dev), MIT) and common file types such as Word, Excel or
PDF show a picture (from
[Material Icon Theme](https://github.com/material-extensions/vscode-material-icon-theme),
MIT). Other entries show a drawn symbol, with their type and extension. If
[LibreOffice](https://www.libreoffice.org/) is installed, Word, PowerPoint,
OpenDocument and RTF files under 50 MB also show their first page; it is
optional and is looked for when the app starts.

## Previews and actions

A click selects a document; a double-click or Enter opens it.

A document's menu (grid and Planner), and the preview panel, attached or not,
offer « Ouvrir », « Aperçu rapide », « Ouvrir avec… » (once, or remembered for
the format), « Copier le chemin » and, for a code file in a project, opening the
project or only the file. Space shows the quick preview of the selected item:
PDFs and images with zoom (buttons or Ctrl+wheel), text and code, CSV, TSV and
simple JSON as tables, Markdown and a project's README formatted, and the text
of Word, PowerPoint, Excel, OpenDocument and EPUB files. It shows the location,
modified date, size, tags and notes, and never changes a file. Links and pictures
in Markdown are not loaded.

### Reading view and reading aloud

**Lire sans distraction**, in the menu of a document, shows its text alone in a
window of its own: PDFs page by page, and text, code, Markdown, Word,
OpenDocument, RTF and the other formats whose text the app can read. Layout,
pictures and tables of the original are not reproduced. Text size (**A−**, **A+**,
Ctrl+wheel), line spacing and full screen (F11, Escape to leave) are remembered,
and each file reopens where it was left. Renaming or moving it in the app keeps
that place.

**Lire à voix haute** (Ctrl+L) reads with a voice installed on the computer,
sentence by sentence, from the place shown or clicked; it can be paused, resumed
and stopped. No online service receives the text. Without a local voice the
button is disabled and reading on screen still works (on Windows, voices are added
in **Paramètres › Heure et langue › Voix**; on Linux, Speech Dispatcher or Flite
is needed).

A scanned PDF is readable only if its text was recognised while indexing (OCR,
which needs Tesseract); otherwise the window says so. Images, older Office formats,
media, archives and projects are not supported. The view only reads files, and
**Ouvrir** and the previews work as before. Very long text documents are cut at
400,000 characters, and the window says when this happens.

### Small edits

« Nouveau groupe » sits beside « Nouveau fichier » in the toolbar. Right-click a
group's title, or the empty space under an open group, to add a file or a
sub-group there. Empty folders show as empty groups.

« Nouveau fichier » in the toolbar, or « Nouveau fichier ici… » in that menu,
creates an empty text or code file in a group or sub-group and opens it in
the editor. An existing file is never replaced: the new one gets a number.

« Plan », above a code or markup file in the preview and the editor, lists its
classes, functions, methods and headings; choosing one goes to its line, and
« Ouvrir à cette ligne » in a preview does so in the chosen editor. It covers
Python, Markdown, HTML, LaTeX, JavaScript, TypeScript, Java, Kotlin, C, C++,
C#, Go, Rust, Swift, Scala, PHP, shell and PowerShell; other languages say they
have no outline. Files are only read, never run. Outside Python and HTML the
reading is approximate, and the panel says when it knows it is incomplete
(unbalanced braces, syntax errors, very long or truncated files).

« Modifier le texte », beside the preview and « Ouvrir », edits code, plain text,
Markdown, CSV, TSV and JSON files, including any such file of a project
(« Autre fichier du projet… » opens its folder), in a
small editor with highlighting, Ctrl+F, undo and redo, and automatic
indentation (Tab and Shift+Tab move the selected lines). DOCX, ODT and RTF
documents, XLSX, ODS, CSV and TSV tables, and PPTX and ODP presentations can be
edited too (see below). PDFs, images and other formats are preview-only, and
legacy `.doc`, `.xls`, `.ppt` and `.pps` files are read-only: « Ouvrir » uses the
external application, which stays available for every file.

- The encoding (UTF-8 with or without BOM, UTF-16, Windows-1252) and the line
  endings are kept. Files over 2 MB, binary files and files the editor could not
  write back exactly are not opened.
- Saving replaces the file in one step, after keeping a copy of the previous
  version (the last 10). If another program changed or removed the file, it asks
  before overwriting, and offers « Recharger » and « Enregistrer sous… ».
- Closing with unsaved text asks first. The text being typed is also kept every
  few seconds and offered again after a crash. « Copies de sauvegarde » opens the
  folder of these copies, which is in the application data of the computer
  account, outside the library.

#### Presentations

« Modifier le texte » opens a PPTX or ODP presentation as the list of its slides.
The selected slide shows one text box per shape or table cell, then its speaker
notes: one line per paragraph, Shift+Enter for a line break inside one. « Monter »
and « Descendre » change the order. The slide itself is not drawn, so check that
longer text still fits.

- Only the edited paragraphs, or the slide order, are rewritten: themes,
  layouts, images, charts, animations, transitions and notes are kept.
- Each slide lists what it holds that can't be edited here (images, charts,
  SmartArt, media…). Fields such as slide numbers are protected.
- Slides can't be added, removed or duplicated, and a slide without notes can't
  get some. A PPTX divided into sections keeps its order.
- Signed, password-protected and macro presentations are not opened.

#### Spreadsheets

« Modifier le texte » opens XLSX, ODS, CSV and TSV files as a grid, one tab per
sheet. Type in a cell (`=SUM(A1:A3)` for a formula: commas and English function
names), copy, paste or clear a selection, and add or remove rows and columns.
Undo, redo and search work in the grid.

- Only what changes is rewritten. Cell styles, other sheets and what the grid
  does not show (charts, images, conditional formats…) are kept.
- Formulas are shown instead of their results. After a change, the old results
  are dropped and the spreadsheet application computes them when it next opens
  the file; until then, the app's preview shows those cells empty.
- Rows and columns can be added or removed only when everything that points at
  them can follow. Otherwise, for example with charts, comments, structured
  tables or named ranges in ODS, the buttons are disabled and say why; cells
  stay editable.
- Protected sheets are read-only. Signed, password-protected or macro workbooks,
  and very large ones (over 100,000 filled cells), are not opened.
- Typing over a cell that had several formats within its text keeps the cell's
  style only.
- CSV and TSV keep their encoding, separator, quoting and line endings. A CSV
  file the grid cannot read is opened as text.

#### Word-processing documents

« Modifier le texte » opens a DOCX, ODT or RTF document as its list of
paragraphs, table cells included (shaded; the line below names the table, row
and column). You can change the text and set bold, italic and underline
(Ctrl+B, Ctrl+I, Ctrl+U). Enter starts a paragraph of the same style, Shift+Enter
a new line. The page layout is not shown.

- Only the edited text is rewritten: styles, tables, pictures, headers, footers,
  notes and anything the editor does not understand stay as they were.
- Pictures, notes, fields and other elements appear as `⟦…⟧` and can't be
  changed or removed. The document's own paragraphs can't be removed or joined.
- A document with tracked changes, a protection, a signature or a password, or
  too large, is not opened. Text in headers, footers, notes and text boxes can't
  be edited here.
- Before saving, the new file is read back and compared with what is shown;
  if they differ, nothing is written. Copies, recovery and conflicts work as for
  text files.

Printing and PDF export take PDFs as they are and convert images, and, with
LibreOffice, office documents and spreadsheets, into temporary copies. Projects,
text and code, and other formats are listed as left out.

### Print layouts, stamps and exports

The print preview offers 1 or 2 pages per side, a booklet, a three-panel
leaflet, an 8-page mini-zine (one side of one sheet; fold, and cut the middle of
the long fold) and contact sheets (16 thumbnails per side). « Pages » keeps
some pages of each document (`1-3, 5, 8-`), and combines with the choice of
exercises or answers (annexes). « En-tête et pied » adds a class or project
name, today's date, « Page X / Y » and a draft or corrected mark in the page
margins, over anything already there. Contact sheets are not stamped. Source
files are never changed.

« Exporter en PDF », also on a list's menu, applies the same filters and stamps
and can add a cover page and a table of contents with links.

A list (right-click its title), a saved view (« Vues enregistrées ») and a
Planner week can be exported as a syllabus: CSV (semicolon-separated), a
Markdown table or a standalone HTML page, chosen by the file type. It gives
titles, groups, subjects, page and copy counts, tags and notes. Page counts are
for PDFs only: other entries show `n/d`, and missing, unreadable or protected
files are named as such. An export never overwrites a listed document.

## First run

On a first installation, after the choice of workspaces, one welcome window
states what the app does, asks for the interface mode and for what to analyse
(the library folder only, the default, or also Documents, Desktop and
Downloads), and names the optional tools that are missing. Both answers are the
ordinary settings. Closing the window shows every feature and analyses the
library only.

« Formats et outils facultatifs… », in that window and in Settings ›
Bibliothèque, lists what is searched and previewed, and how to install what is
missing:

| Tool | Adds | Without it |
| --- | --- | --- |
| Tesseract, with French and English data | search inside scanned PDFs and images | they are found by name only |
| LibreOffice | first-page pictures, printing and PDF export of office files | text preview and search still work |

Both are looked for when the app starts. After installing Tesseract, restart and
use « Faire / refaire l’indexation… ». The app needs no network, account or AI
model.

## Tutorial

After the welcome window, a first installation offers a short tutorial beside the
library: files, search, preview and editing, organizing, and what the current
workspace and interface mode add. It is not modal, so things can be tried while
reading. « Passer » or Escape ends it, and it does not come back by itself.
« Aide › Revoir le tutoriel » starts it again, and « Recommencer » goes back to
the first step. Installations that already existed are not shown it. It is in
French, like the rest of the interface.

## Language

The interface is in French or English. It follows the computer (English on an
English system, French otherwise) unless one is chosen in Settings > Interface;
the change applies at the next start. Only what is shown is translated: tags,
group and folder names, colour scheme names and tracker values are stored as
before, so both languages read the same files.

To add or change a text, write it in French inside `tr("...")` and add its
English to `bureau/i18n_en.py`. Put values in afterwards
(`tr("{0} fichier(s)").format(n)`). `tests/test_access.py` fails if an English
entry is missing.

## Keyboard and screen readers

- Tab and Shift+Tab move through a window in the order it is laid out. The
  focused control has a thicker border, and the current cover or group a ring.
- In the list: arrows move, Enter opens, Space previews a file or opens and
  closes a group, the Menu key (or Shift+F10) opens the menu.
- In the text and document editors Tab writes; Ctrl+Tab and Ctrl+Shift+Tab
  leave the editor. In a spreadsheet grid, use Ctrl+Tab too.
- A screen reader is told the number of search results and what the editor
  reports after saving.

## Interface modes

Installations that already existed are not asked and keep showing everything.
Change the mode in Settings › Interface.

- **Simple**: browsing, search, quick preview, favourites, adding files and
  basic printing (1 or 2 pages per side).
- **Enseignant**: Simple plus printing the corrigé, the exercises or a booklet
  from the toolbar and the menu, corrigé pages, PDF tools, lists and
  differentiation tags, saved views, advanced printing and export, OCR settings,
  Planner and side-by-side comparison. Suggested on a first installation in the
  Enseignant workspace.
- **Avancé**: every feature.
- **Personnalisé**: Simple plus the groups you tick: organization, advanced
  search, advanced printing and export, OCR settings, Planner, detached preview
  and comparison, projects and PDF tools, applications by format, and
  customization, and teaching.

Outside the advanced mode, « Afficher toutes les fonctions » under the grid
brings everything back. The choice is shared by every workspace and user of the
computer account.

A mode only shows or hides controls: indexes, metadata, overrides, lists,
settings and files are left as they are. Indexing (OCR included) and the
applications already chosen for a format keep working. A filter, or a header and
footer, that is still in use stays visible so that it can be turned off.

## Windows Explorer and drag-and-drop

Settings › Ouverture › « Intégration à l’Explorateur de fichiers… » can add two
entries to the right-click menu, after you confirm. They are off by default:

- on files, **Aperçu avec Bibliothèque** shows them in a preview window. The
  library is not opened, nothing is indexed or copied, and a script is never
  run.
- on a folder, **Rechercher avec Bibliothèque** opens it in a temporary search
  window, like a project window. A folder that is not a project and has more
  than 300 files to read asks before indexing their content; without it, search
  finds names only. Closing the window stops the work and deletes its index.
  Renaming in that window renames on disk.

On Windows 11 the entries are under « Afficher plus d’options ». Explorer hides
them when more than 15 items are selected. They are written for your Windows
account only (`HKCU\Software\Classes`), need no administrator rights and change
no default application or file association. To remove them, use « Désactiver »
in the same window; uninstalling the installed Windows application removes them
too. If you move the application, or a copy run from source, turn them on again.
If the application was deleted without turning them off, delete the keys
`Bibliotheque.Preview` (under `HKCU\Software\Classes\*\shell`) and
`Bibliotheque.Search` (under `HKCU\Software\Classes\Directory\shell`).

macOS and Linux have no right-click entry yet. Everywhere, you can drop files on
the window to add copies to the library, or drop a folder to search it where it
is, without copying anything.

## Folders, copying and moving

**Explorateur**, beside the filters (or **Parcourir le dossier** in a file's
menu), opens a window showing folders as they are on disk. The library's filters
do not apply there, and browsing a folder neither adds it to the library nor
indexes it: a line under the path says what the library does with the folder, and
**Ajouter à l’analyse…** adds it, after you confirm.

- **Navigation**: back, forward and parent folder (Alt+Left, Right, Up), a
  clickable path, typed paths (Ctrl+L, full paths only) and pinned folders (☆).
  A folder that disappears or can't be opened stays where it is in the history and
  says so; nothing is taken for deleted.
- **Tabs and two panes**: Ctrl+T, Ctrl+W, Ctrl+Shift+T reopens a closed tab,
  Ctrl+Tab changes tab and F6 changes pane. Each tab keeps its path, history,
  selection and name filter, also after the window is closed.
- **Copy, cut and paste** (Ctrl+C, X, V) work between the grid, these folders and
  other applications. A drop inside the Explorer asks **Copier ici** or
  **Déplacer ici** (Ctrl copies, Shift moves). Dropping on the library grid adds
  copies. Dragging out to another application always copies.
- You can drop on a folder, a tab, a pinned folder or the path bar. In the grid,
  drop a file on a group to move or copy it there.
- A cut file shows pale until you paste. Escape, or cancelling the paste, gives
  up the cut.
- **Safety**: moving and replacing are confirmed. When a name is taken you choose
  to skip, keep both, replace or merge folders; a replaced file goes to the trash,
  and if there is no trash it is kept. A move to another drive removes each
  original only after its copy was read back. Cancelling leaves no half-written
  file, and what was already moved stays moved.
- **What follows a moved file**: favorites, lists, planner, groups, tags, notes,
  bookmarks, follow-up and the search index, also out of the library and back. A
  copy starts without them. A move interrupted by a crash is finished at the next
  start.

Links and junctions are not followed or copied. Moves made by another application
(including pasting there a file you cut here) are not seen as moves: use
**Aide › Vérifier la santé de la bibliothèque** to link the information again.
Files of another workspace's or user's library can be copied but not moved from
here.

### Drives, USB devices and network locations

The Explorer's side list shows the drives, removable devices and network drives
connected now, including those outside your user folder. **Emplacement réseau…**
(Windows) lets you type a `\\server\share` path. On macOS the list shows
`/Volumes`; on Linux, what is mounted under `/media`, `/mnt` or `/run/media`,
and network file systems. Listing and browsing them indexes nothing.

**Ajouter à l’analyse…** asks first and lets you tick subfolders to leave out (on
a whole disk, system folders are ticked). The number of items read is shown under
the library, and **Annuler** stops. Excluded folders can be changed later in
Settings › Bibliothèque › « Dossiers exclus de l’analyse ».

A disconnected device or share is never taken for a deletion: its index, tags and
notes are kept, and it is read again when it comes back. On Windows, if another
disk takes the same drive letter, it is not read in place of the first one; to use
it, remove the folder from « Dossiers ajoutés » and add it again. A device that
comes back under another letter must be added again. Opening an unreachable share
can freeze the window until the system gives up.

## Show in Explorer

The menu of any file or project has **Afficher dans l’Explorateur** (**dans le
Finder** on macOS, **dans le gestionnaire de fichiers** on Linux): the folder
holding the item opens with the item selected. It is also a button of the quick
preview, and a right-click in the duplicate, cleanup, health, follow-up, TODO
and similar-document lists. Nothing is launched and no file association changes.

On Linux the selection needs a file manager that answers the
`org.freedesktop.FileManager1` D-Bus service. Wherever the item can't be
selected, only its folder is opened and a message says so. If the item is gone,
you are offered its folder.

## Global search shortcut (Windows)

Off by default. Turn it on in **Paramètres › Recherche › Raccourci de recherche
global**; the proposed keys are `Ctrl+Shift+Space`. Pressing them over any
program opens a small search box: Enter opens, Ctrl+Enter previews, Escape
closes. It searches only the entries the library lists (current user and
workspace) and their index; archived entries, hidden categories and projects
found outside the scanned folders are left out.

The shortcut works while Bibliothèque is running, also minimized; closing the
app releases it until the next launch. If another program already holds the
keys, the app says so and keeps what you had. Windows reports only that
combination to the app (no keyboard hook), and nothing typed is logged or saved.
Turning it off releases it at once. Uninstalling keeps the saved choice with the
other settings.

## Appearance

The settings of Settings › Apparence (theme, colour schemes, font, text size,
thumbnail size, titles under thumbnails, bold categories and subject badges) are
global: they apply to every workspace of the current user, and to their dialogs,
detached windows and Planner. Tick « Cet espace seulement » next to a setting to
give the current workspace its own value. Each value comes from the workspace's
own setting if ticked, else the global one, else the built-in default.

« Revenir à l'apparence globale » unticks everything in the current workspace.
« Appliquer cette apparence à tous les espaces » makes what is shown global and
removes the other workspaces' own values. The colour schemes themselves are
always shared; group and subject colours stay with their workspace.

On the first start after this change, the appearance of the current workspace
becomes the global one. Another workspace keeps as its own the values that
differ from both the global value and the built-in default; a value left at its
default now follows the global one. Schemes with the same name but different
colours are both kept, the second with the workspace's name added.

## Groups are folders

A folder inside `bibliothèque\` is a group and its subfolders are sub-groups:
`cours_du_mardi\lecture\` is « cours du mardi › lecture ». Creating a group in
the app creates the empty folder. « Ranger dans un groupe (déplacer) » moves a
file into a group's folder after confirmation, and its favorites, lists, planner
entries, tags, bookmarks and search index follow. Importing a file with a single
group copies it into that folder. Renaming a group that has a folder (right-click
its title, or double-click it in « Catégories ») renames the folder, after
confirmation. The built-in school years only change their displayed name.
« Renommer le fichier… » renames a file on disk, keeping its extension.

## The « Programmeur » workspace

Has its own library folder (`Documents\Bibliotheque-programmeur`), groups
(Projets, Scripts & Outils, Extraits, Configuration, Documentation,
Apprentissage), coloured tags and the marks « Actif », « En pause » and
« Terminé ». Add it with « Gérer les espaces… ».

The projects of your user folder are found on their own and listed where they
are, under « Projets »: any folder holding `.git`, `.vscode`, `pyproject.toml`,
`package.json`, `Cargo.toml`, `go.mod` or a `.sln` file. Nothing is moved or
changed. The search runs in the background, again every few minutes, and the
last result shows at once the next time. Hidden, system and dependency folders,
game installations and the other workspaces' libraries are not searched. You can
also put project folders in the workspace's own `bibliothèque\` folder.

Three Smart Views are chips beside the filters. They combine with the search and
filters, and can be kept in « Vues enregistrées »:

- **Projets actifs**: marked « Actif », or changed in the last 60 days and not
  marked « En pause » or « Terminé ». Renaming these marks takes them out of
  this rule.
- **Projets modifiés récemment**: a file changed in the last 14 days, newest
  first within each group (only the first 2000 files of a project are looked
  at).
- **Code et config isolés**: code and configuration files that are not part of a
  project. Markdown, text, LaTeX and log files are not included.

Search finds words in text and code files, and in the README and manifests of
projects, as well as a language or framework name such as `django`. A project's
preview has a tab for its README and each manifest. Its menu opens the project
root in an editor, or one of these files alone, with the applications chosen in
« Applications par format ».

## The « Utilisateur » workspace

Shows the whole user folder (`C:\Users\<name>\`). Every folder is a group under
its real name, empty ones included, and every file type is listed. Search also
looks inside PDFs, text and code files, and Word, PowerPoint, Excel,
OpenDocument and EPUB files (the first 400 000 characters). Files inside
projects are found by searching too (not `vendor`, `node_modules` or build
folders); they only appear in results, under their folder. It is scanned
in the background, every five minutes (« Actualiser » does it at once). Hidden, system, `AppData`, cache, temporary and
dependency folders are skipped; a project folder is a single entry; `Epic Games`
and Steam folders appear as groups without their contents. Windows folders
(Documents, Desktop, Saved Games, OneDrive…) and the libraries of other
workspaces and users can't be renamed or moved.

## Users

The selector next to the workspace one switches user. Each has their own library
folder (`Documents\Bibliotheque-<name>`), groups, favorites and lists. The first
user takes the computer account's name and keeps the existing library.

## Indexing

In « Utilisateur » the index can take hundreds of MB, so the app asks before
building it, with an estimate (« Ne plus demander » makes it automatic). The
other workspaces index at launch without asking. « Indexer… » / « Faire ou
refaire l’indexation » and « Supprimer l’index » are beside « Actualiser » and in
Settings › Bibliothèque. Deleting it keeps every file, favorite and list, and
the app asks again at the next launch.

## Project windows

Opening a project (double-click) shows it in a second window, as a temporary
workspace: its folders are groups and all its files are listed, except hidden,
dependency and build items. Renaming there renames on disk. Favorites, lists,
tags and notes made in that window are discarded when it closes. Right-click a
project to open it in VS Code, or its folder in the file manager. A project
window also has an « Ouvrir dans VS Code » button.

## Scanned folders

Settings › Bibliothèque › « Analyser » chooses what is listed: the library folder
only (default), or also Documents, Desktop and Downloads, or also your own list
of folders. Outside folders are scanned in the background, with a button to
cancel or refresh, and again every five minutes. Hidden, system, cache,
dependency and temporary items are skipped, as are files that are only online
(they are listed but not read). Changing the scope never deletes a file, a tag
or a search index. Removing a folder from the list only stops showing its files.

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

## Open source

Bibliothèque began as a teacher’s PDF helper and became what you see here. Take it
wherever you want next: use it, copy it, change it, rename it, share it, sell it,
or build something completely different from it. You don’t need to ask, and you
don’t need to credit anyone. The code and documentation written for this project
are under [MIT No Attribution](LICENSE) (MIT-0), with no warranty.

This covers this project’s own work only. What it is built on keeps its own
license, which matters if you **distribute** the app or something made from it:

| Component | License |
| --- | --- |
| [PyMuPDF](https://github.com/pymupdf/PyMuPDF) (PDF engine) | AGPL-3.0, or a commercial license from Artifex |
| [PySide6 / Qt](https://doc.qt.io/qtforpython-6/) | LGPL-3.0, GPL or commercial |
| [watchdog](https://github.com/gorakhargosh/watchdog) | Apache-2.0 |
| [RapidFuzz](https://github.com/rapidfuzz/RapidFuzz) | MIT |
| [Pygments](https://pygments.org/) | BSD-2-Clause |
| [PyInstaller](https://pyinstaller.org/) (build only) | GPL with an exception for built applications |
| Language logos in `assets/languages` | [MIT](assets/languages/LICENSE) (Devicon); logos remain trademarks of their owners |
| File type icons in `assets/filetypes` | [MIT](assets/filetypes/LICENSE) (Material Icon Theme) |

In particular, because of PyMuPDF, a distributed build that includes it must follow
the AGPL (share the complete source with the people you give it to), unless you buy
a commercial license or replace PyMuPDF.
