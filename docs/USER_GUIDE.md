# Bibliothèque: installing, backing up and reporting problems

[Version française](GUIDE_UTILISATEUR.md)

Bibliothèque is a beta. Back up your library before you install a new version.

## System requirements

| Platform | Requirement | Download |
| --- | --- | --- |
| Windows | Windows 10 (1809 or later) or Windows 11, 64-bit Intel/AMD | `Bibliotheque-Setup-<version>.exe` |
| macOS, Apple Silicon | macOS 14.4 or later | `Bibliotheque-macos-silicon.dmg` |
| macOS, Intel | macOS 14.4 or later | `Bibliotheque-macos-intel.dmg` |
| Linux | No package; run from source (see the README) | |

No account, network connection or administrator rights are needed. Allow about
250 MB for the application, plus room for your files and the search index.

## Install, upgrade, uninstall

Downloads are on the project's
[Releases page](https://github.com/ZachLEws/Bibliotheque_document_reader/releases).
They are not signed or notarized: Windows SmartScreen may show « Windows protected
your PC » (**More info › Run anyway**), and macOS Gatekeeper may ask you to allow
the app in **System Settings › Privacy & Security**. Download only from that page.

- **Install.** Windows: run the setup file; it installs for your account only.
  macOS: open the DMG and drag the app to Applications.
- **Upgrade.** Close Bibliothèque, then install the new version over the old one
  (macOS: choose **Replace**). Libraries and settings are reused. Going back to an
  older version is not supported: restore your backup if you need to.
- **Uninstall.** Windows: **Settings › Apps › Installed apps**. macOS: move the app
  to the Trash. This removes the program, its shortcuts and, on Windows, its
  right-click entries. **Your libraries, settings, editor backups and cache stay.**

To erase everything after uninstalling, delete these yourself. This cannot be undone.

| What | Windows | macOS |
| --- | --- | --- |
| Libraries (your files) | `Documents\Bibliotheque*` | `~/Documents/Bibliotheque*` |
| Settings and lists | registry key `HKCU\Software\bibliotheque` | `~/Library/Preferences/com.bibliotheque.*.plist` |
| Editor backups | `%APPDATA%\bibliotheque` | `~/Library/Application Support/bibliotheque` |
| Cache (can be rebuilt) | `%LOCALAPPDATA%\bibliotheque` | `~/Library/Caches/bibliotheque` |

`Documents` may be inside OneDrive. A library you moved elsewhere is where you put it.

## Supported files

The exact list for your computer is in **Help › Formats and optional tools**.

- **Search inside and preview:** PDF, text, code, Markdown, CSV, TSV, JSON, Word,
  PowerPoint, Excel, OpenDocument, RTF and EPUB. Outside the « Utilisateur » and
  « Programmeur » workspaces, search reads the content of PDFs only; other files
  are found by name.
- **Edit in the app:** text and code, DOCX, ODT, RTF, XLSX, ODS, CSV, TSV, PPTX, ODP.
- **Read only:** old `.doc`, `.xls`, `.ppt`, `.pps`, and PDFs.
- **Images:** preview; search of their visible text with Tesseract.
- **Archives:** ZIP only is browsed and extracted.
- Other files are opened with your own applications.

## Optional tools

| Tool | Adds | Without it |
| --- | --- | --- |
| [Tesseract](https://github.com/tesseract-ocr/tesseract) with French and English | search in scanned PDFs and images | they are found by name |
| [LibreOffice](https://www.libreoffice.org/) | first-page pictures, printing and PDF export of office files | text preview and search work |
| Git | repository status for programmers | the branch name is still shown |

Restart Bibliothèque after installing one. After Tesseract, also use
**Settings › Library › Run / redo indexing…**.

## Backup

A complete backup has two parts. Close Bibliothèque first.

1. **Libraries.** Copy every `Bibliotheque*` folder in Documents, and any library
   or added folder you keep elsewhere. Copy the whole folder: besides your files it
   holds tags, notes, bookmarks and follow-up (`*.json`).
2. **Settings, favorites, lists and planner.**
   - Windows, in PowerShell:
     `reg export HKCU\Software\bibliotheque "$HOME\bibliotheque-settings.reg"`
   - macOS: copy `~/Library/Preferences/com.bibliotheque.*.plist`.

The **Back up my lists** button saves only favorites, lists, planner and saved
views of one workspace. It does **not** contain your files, tags or notes.

## Recovery

- **After a reinstall or on a new computer:** install, close the app, copy the
  library folders back to Documents, then import the settings
  (`reg import "$HOME\bibliotheque-settings.reg"`; on macOS put the `.plist` files
  back and restart the session). Settings record full folder paths: if the account
  name changed, choose the library folder again in Settings.
- **Lists only:** **Restore a backup**, then choose **Merge** to add to what you
  have or **Replace** to return to the backup.
- **Search is wrong or incomplete:** **Run / redo indexing…**. Deleting the cache
  folder is safe.
- **A file was moved outside the app and lost its tags:** **Help › Check library
  health**.
- **A bad edit:** **Backup copies**, in the editor, keeps the last 10 versions.
- **Damaged `.json` file:** keep a copy of it, then replace it with the one from
  your backup. The app also leaves `*.backup-*.json` copies next to some files it
  rewrites.

## Known limitations

- Beta: no automatic updates.
- Downloads are unsigned (see above).
- Right-click entries in the file manager and the global search shortcut are
  Windows only.
- The Windows setup program mixes French and English. Its workspace choice applies
  to a first installation only; later, use « Gérer les espaces… ».
- Very large files are limited: the app says when a preview, edit or index is cut
  or refused.
- Password-protected, signed and macro documents are not edited.
- Editing keeps document structure but shows no page or slide layout.
- A language change applies at the next start.
- An unreachable network share can freeze the window until the system gives up.

## Report a problem or give feedback

**Help › Report a problem or give feedback…** builds a text report. The app sends
nothing: you copy it, save it, or open the project's issue page and paste it
there. That page is **public** and needs a GitHub account.

The preview shows exactly what will be shared. Technical information (versions,
a few settings, where an error happened in the app's code) is added only if you
tick the box. Paths, file names, email addresses and account names are hidden
automatically, but a student's name or a sentence from a document that you type
yourself is not recognized: reread before sending.
