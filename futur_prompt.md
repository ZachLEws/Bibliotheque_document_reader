## 27. Extend shareable list export to more formats

Extend the existing ZIP list export/import, which currently packages PDFs and a list manifest, to supported non-PDF files and richer metadata. Include titles, filenames, tags/categories, and relevant notes in the manifest. Keep old ZIP lists importable. Never move or change originals; prevent accidental overwrite and clearly report files that could not be included. Test old-format compatibility, manifest contents, missing files, and overwrite cancellation.

## 28. Improve accessibility and language support

Make Bibliothèque usable with keyboard-only navigation and assistive technology. Audit the main library, search, preview/editors, dialogs, Settings, and Planner for logical tab order, visible focus, accessible names/states, screen-reader announcements, and shortcuts that do not conflict with text editing. Check contrast, font scaling, and layout at larger text sizes. Provide consistent French and English UI wording, including dialogs, errors, onboarding, and format-support messages; use the project's existing localization patterns or introduce a small maintainable approach if none exist.

Do not change file or metadata behavior. Test key journeys by keyboard, validate accessible labels and focus behavior in representative widgets, and check both languages for missing or clipped text.

## 31. Add safe batch file renaming

Let users preview and apply batch filename changes using simple patterns such as date, project name, or document title. Show old and proposed names, invalid names, duplicate/colliding destinations, and any effects on file extensions before confirmation. Never rename without explicit confirmation. Preserve file contents and update all affected metadata, indexes, saved lists, and references consistently; provide undo or a safe rollback if any rename fails. Keep this distinct from metadata-only editing. Test collisions, cancellation, partial failures, undo, and preservation of existing references.

## 32. Add a file-type support center

Add a searchable Settings/help view describing what Bibliothèque supports for each file type: indexing/search, preview, in-app editing, external opening, and printing/export. Clearly explain optional dependencies and their availability (for example OCR or office conversion), and provide setup guidance without installing anything automatically. Keep the support matrix in sync with actual capabilities and platform limitations; avoid claiming support when a feature is unavailable. Test representative formats and missing optional dependencies.

## 33. Add a read-only Project TODO dashboard

For detected projects, collect `TODO` and `FIXME` comments from supported, indexed code files and show each item with project, file, line number, and a short excerpt. Selecting an item should open the file at that location through the configured editor route. Exclude dependency/build/VCS directories and binary or oversized files; do not modify code or run project commands. Make scanning incremental and handle encoding errors. Test comment extraction, line numbers, exclusions, large files, and missing/unreadable files.

## 30. Add a read-only programmer project dashboard

Give each detected Programmer project a home view showing its README, important manifests, recently changed files, detected languages/frameworks, and Git branch/status when Git metadata is available. Keep the dashboard informational: do not run project commands, modify repository files, or require Git to be installed. Handle missing, inaccessible, or non-Git project folders with clear fallbacks. Test projects with and without Git, missing README/manifests, and inaccessible paths.

## 37. Browse ZIP archives like folders

Let users open ZIP files in Bibliothèque and browse their directory tree without extracting the whole archive. Show each entry's path, size, modified date, and detected file type; handle nested folders, encrypted entries, malformed archives, and very large archives with clear limits and errors. Treat archive paths as untrusted data: prevent path traversal and do not execute archived files. Keep browsing read-only. Test nested paths, malicious names, corrupt archives, and large-entry limits.

## 38. Preview supported files inside ZIP archives

From the ZIP browser, allow read-only previews of supported images, PDFs, plain text, and code without extracting them into a user-selected folder. Use bounded temporary data or in-memory reads, enforce size and decompression limits, clean up temporary resources after closing or errors, and never execute archive contents. Clearly route unsupported, encrypted, or oversized entries to safe extraction or the external-app workflow. Test each preview type, limits, cancellation, and cleanup.

## 39. Safely extract selected ZIP entries

Let users select files or folders inside an archive and extract only those entries to a chosen destination. Normalize and validate every output path so entries cannot escape the destination through `..`, absolute paths, drive prefixes, or symlinks. Preview destinations, warn about existing files, require confirmation before overwriting, and provide progress, cancellation, and per-file error reporting. Apply limits to entry count, expanded size, and compression ratio to reduce archive-bomb risk. Test malicious paths, overwrite cancellation, partial failures, and cleanup.

## 41. Add reading mode and text-to-speech

Add a distraction-free reading view for supported text-based documents and PDFs, with adjustable text size, line spacing, and optional text-to-speech using an available local/system voice. Let users pause/resume speech and remember the last reading position per file. Preserve normal preview and external-open behavior, and do not send document text to an online service. Clearly handle scanned PDFs without OCR text and unsupported formats. Test navigation, resume position, speech unavailable, and unchanged source files.

## 42. Search text inside images

Extend indexing to OCR supported images and screenshots so their visible text can be found through library search. Keep image files unchanged, store OCR text in the app's index, and show the matching image region when available. Reuse existing OCR infrastructure and language settings where possible; make missing OCR dependencies explicit. Apply size limits and incremental indexing, and test image text matches, unreadable/large images, OCR absence, and index cleanup.

## 44. Add code outline navigation

For supported code and markup files, provide a clickable outline of classes, functions, methods, and headings, with navigation to the correct line in the internal preview or configured editor. Prefer available parsing libraries and use a clear fallback for unsupported languages; do not execute project code. Keep large files responsive and report incomplete parsing. Test nested symbols, duplicate names, unsupported syntax, and line accuracy.

## 50. Add a Downloads cleanup review

Add a review view for old downloads, installers, and duplicates. Group candidates by age, type, size, and duplicate status, and suggest sensible destinations such as an existing library group or project. Show why each item was suggested and preview all proposed actions. Never move or delete files automatically; require per-item or clearly reviewed batch confirmation and reuse the existing duplicate-review flow. Test date boundaries, duplicate suggestions, excluded files, cancellation, and operation outside the configured library.

## 51. Add a Show in Explorer action

From any file or project item, provide **Show in Explorer** (or the platform equivalent) to open its containing folder and select the item when the OS supports selection. If selection is unavailable, open the folder and explain the fallback. Handle missing files and paths safely; do not launch the file itself or change associations. Test paths with spaces and Unicode, removed files, and each supported platform's fallback.

## 52. Add an optional global Windows search shortcut

Let users configure an opt-in Windows-wide keyboard shortcut that opens a small Bibliothèque search box over other apps. Search only configured library roots and indexed content, show results with preview/open actions, and provide a way to disable or change the shortcut. Register/unregister it safely, handle shortcut conflicts and app startup/shutdown, and do not capture or log unrelated keystrokes. Keep ordinary in-app search available on all platforms. Test conflict handling, disable/uninstall cleanup, and search when the app window is hidden.

## 53. Update indexed folders promptly

Replace reliance on long periodic rescans with filesystem notifications where available so new, changed, renamed, and deleted files appear promptly. Debounce event bursts, coalesce duplicate events, and update indexes incrementally without rescanning entire roots. Provide a clear fallback for network/removable roots or lost watcher events, and do not treat a temporarily disconnected root as mass deletion. Respect exclusions and cancellation. Test create/change/rename/delete, event storms, watcher failure, and disconnect/reconnect.

## 54. Add safe file operations

Support copy, cut/move, paste, and drag-and-drop between Bibliothèque, folders, and other apps for supported files. Show progress and provide explicit conflict choices such as skip, keep both/rename, replace, or merge folders; never overwrite silently. Preserve source files on copy, require confirmation for moves/replacements, and keep library metadata, indexes, saved lists, and project references consistent after operations. Handle cross-volume moves and partial failures with clear recovery. Test conflicts, cancellation, external drag/drop, and metadata consistency.

## 55. Add folder navigation controls

Provide back, forward, up, a clickable breadcrumb/path bar, and pinned folders for browsing locations. Keep navigation state predictable when folders disappear or become inaccessible, and distinguish browsing a folder from adding it to indexed library scope. Validate user-entered paths and avoid scanning a new location until the user chooses to browse or add it. Test navigation history, Unicode paths, inaccessible folders, and root boundaries.

## 56. Add tabs or a two-pane file view

Let users work in multiple folders using tabs or an optional two-pane layout. Each pane/tab should retain its path, selection, and navigation history; support safe drag-and-drop between panes and make copy versus move explicit. Integrate with existing library filters and detached windows without confusing indexed-library views with ordinary folder browsing. Test navigation state, closing/reopening tabs, pane-to-pane operations, and conflicts.

## 57. Browse drives and USB devices

Provide a drive/location picker for available local drives, removable USB devices, and supported network locations, including locations outside the user folder. Browsing a drive must not automatically add or index it: offer a separate explicit action to add a location to library scope, with exclusions and progress for large roots. Handle disconnection without treating files as deleted, and refresh safely when a device reconnects. Test removable-device disconnect/reconnect, inaccessible/network paths, and scope consent.

## 29. Prepare a safe public release and beta feedback

Prepare Bibliothèque for people outside the development environment. Verify clean install, upgrade from an existing version with user data, and uninstall on each supported platform; uninstall must not remove user libraries or settings without explicit consent. Document system requirements, supported file formats, optional dependencies, known limitations, and safe backup/recovery steps. Check that release packages contain required resources and no development-only files or secrets.

Add a simple, optional way to send feedback or report a problem. Keep it disabled unless the user initiates it, show exactly what will be shared, and exclude document contents, paths, and personal data by default. If diagnostics are attached, let users review them first and redact sensitive values. Test install/upgrade/uninstall scenarios, feedback cancellation, and privacy defaults.

## 58. Run a cross-feature regression pass

Review the completed file-explorer-helper work as one application. Run the relevant automated tests and build checks; fix only issues caused by these changes. Verify the essential user journeys: first-launch tutorial skip and later reopen, existing teacher PDF search/OCR/print, finding text in documents and images, reading-mode resume, safe email preview/search, code-outline navigation, reviewing pre-share privacy findings, project dependency/license inventory, asset inspection, language filters, previewing and editing a code file in-app, editing Word, spreadsheet, and presentation files without losing supported content, reviewing and undoing group-reorganization suggestions, temporary group indexing that cleans up without changing the permanent index, project dashboard and TODO navigation, safe batch rename with metadata/reference preservation, basic Git actions with confirmation and conflict handling, Downloads review, Show in Explorer, global shortcut conflict/disable behavior, prompt filesystem updates, safe file operations, navigation history, tabs/two-pane state, removable-drive disconnect/reconnect, disk-space totals and filters, safe ZIP browsing/preview/extraction/creation, project-root launch, scope switching without data loss, and use of both Teacher and Programmer workspaces.

Report exactly what was tested, any failures that remain, and any optional system dependencies or limitations. Do not claim a feature works unless you exercised or tested it.
