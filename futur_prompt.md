# Future development prompts

Run these prompts **one at a time, in order**. Each is scoped to a Claude-sized implementation. Before each change, inspect the current code and reuse its patterns; do not assume the architecture described here still matches the repository. Keep changes focused, preserve existing teacher/PDF behavior and user data, add focused tests, and run the smallest relevant test/build command. Do not silently swallow errors or make destructive changes to user files.

~~## 1. Support more file types and project entries

In this desktop library app (`main.py` / `bureau`), extend scanning and document metadata beyond PDFs. Support common documents, presentations, spreadsheets, images, code/text files, archives, and media as library entries; keep loose files as individual entries. Detect a directory as one Project entry when it contains markers such as `.git`, `pyproject.toml`, `package.json`, `Cargo.toml`, `go.mod`, `.vscode`, or `.sln`. Ignore dependency, build, cache, and VCS folders such as `.git`, `node_modules`, `.venv`, `venv`, `__pycache__`, `dist`, `build`, and `.pytest_cache`.

Keep existing `index.json`, `modifications.json`, PDF keys, and metadata backward-compatible. Audit import/drop, signatures, scanning, grids, previews, detached windows, and Planner code for PDF-only assumptions; non-PDF and Project entries must not reach PDF-only operations. Add focused tests for format detection, project detection, exclusions, and safe handling of non-PDF entries.

## 2. Add configurable library scope

Add a Settings control for scanning the designated library folder (the unchanged default), common user document folders, or a user-managed list of extra folders. Resolve standard folders portably on Windows, macOS, and Linux. Canonicalize roots and avoid duplicate results when roots overlap. For broad scans, skip hidden/system/cache/dependency folders and temporary files; handle permission and I/O errors without crashing.

Show a source-root indicator when useful. Broad scans must run incrementally/asynchronously or provide clear progress and cancellation. Switching scope must never delete files or erase metadata, indexes, or overrides. Keep project-root searches bounded by the active root or home directory. Add focused tests for root normalization, overlap, and safe scan failures.

## 3. Index and search file contents

Extend indexing and search to non-PDF files and Project entries while preserving current PDF text extraction, Tesseract OCR, and FTS5 behavior. Index plain text, Markdown, code, CSV, JSON, and XML. Support DOCX/PPTX/XLSX only when suitable optional packages are installed, with an explicit, safe fallback when unavailable. For Project entries, index README files and key manifests. Store kind, extension, and applicable project root/language metadata so entries can be filtered.

Users must be able to find a file by words inside it (for example, searching `cucumber` should find a code or document file even if its filename lacks that word). Show the matching passage as a result snippet, with useful filters for kind, folder/project, and date. Integrate these new filters into the existing saved views, which already preserve queries and filters; do not build a separate saved-search system. Use the active roots and exclusions configured in Prompt 2. Keep indexing local and incremental, and do not silently upload file contents. Preserve existing search syntax and test content matches, unsupported/unreadable files, and unchanged PDF/OCR search.

## 4. Create format-aware thumbnails and cards

Replace PDF-first cover assumptions with cached, format-aware cards while keeping existing PDF cover caching intact. Render scaled image previews; render PDF first pages as today; when LibreOffice is installed, optionally convert supported office documents for thumbnails and otherwise show a clear fallback. Show Project cards with folder name, detected primary language/framework, and optionally a short README excerpt. Give code/config files a language/extension card and spreadsheets, archives, media, and unknown types distinct safe badges/icons.

Use existing UI drawing and cache patterns where possible. Do not require optional converters or libraries for the app to start. Verify cards render safely for empty, missing, and unsupported files.

## 5. Add per-extension app routing

Add a Settings editor for opening files by extension/language (for example `.py` in VS Code, `.md` in Obsidian or vscode or ask the person and save so you ask do you to open md in notepad, vscode or ... and save what the user answers do that for every file type (if able before asking look at what available app the person can use for that file format also add option for default system app that the person already uses), `.xlsx` in Excel), including a system-default option and executable/argument configuration. Support safe `{file}`, `{project_root}`, and `{line}` placeholders. For code files, walk upward for a project marker, bounded by the library root or home; offer opening the project or only the selected file. Preserve the existing PDF `CFG["open"]` behavior.

Launch through safe argument handling (not shell-string execution), and show a useful error if a configured program is missing or fails. Keep unconfigured formats on the OS default route. Test placeholder handling, project-root bounds, and launch errors.

## 6. Integrate previews and actions across the app

Bring multi-format actions consistently to the main grid, detached windows, and Planner. Keep **Open** on the configured default route; add project-root/file-only launch actions where relevant, internal quick preview, **Open with…**, and **Copy path**. Make quick preview easy to invoke from the keyboard (for example, Space on a selected item). Previews should support zoomable images, readable text/code, simple CSV/JSON tables, and Project README content, with useful context such as the file's location and modified date. Respect per-file overrides in every surface.

Printing/export must continue to handle PDFs as before. Convert supported document/image formats where available; otherwise clearly warn or skip unsupported formats and Project entries rather than failing silently. Test the shared actions and ensure no PDF-only code is called for other entry types.

## 7.

## 8. Expand printing and exports

Upgrade PDF printing/export while keeping existing 1-up, 2-up, and booklet behavior. Add optional configurable header/footer stamps (class/project, date, page X/Y, draft/corrected); zine/brochure layout; contact sheets; page/hidden-annex filtering; and merging with a cover and generated table of contents. From lists, Smart Views, and Planner weeks, export a clean CSV, Markdown table, or standalone HTML syllabus with titles, categories/subjects, page/copy counts, tags, and notes.

Keep current PDF and correction-page semantics. Make unsupported sources explicit, prevent overwriting an input by accident, and test page filtering/imposition and representative syllabus output.

## 9. Add a programmer workspace preset

Add a **Programmer** workspace preset alongside the teacher and other existing presets. Give it useful project-oriented groups/tags and language/framework metadata, plus Smart Views for active projects, recently changed projects, and loose code/config files. Make README/manifests easy to search and preview, and provide project-root and file-only editor actions using the routing feature.

Reuse workspace isolation and taxonomy conventions; do not change the teacher preset or existing workspaces. Keep user data and workspace settings backward-compatible. Add focused tests for the preset and verify switching workspaces does not leak categories or settings.

## 10. Add Simple/Advanced/Custom interface modes

Add first-launch onboarding and a Settings selector for **Simple**, **Advanced**, and **Custom** UI modes. Simple should emphasize browsing, basic search, quick preview, and basic printing; Advanced exposes the full feature set; Custom lets users choose feature groups such as OCR, advanced search, Planner, detached windows, project/multi-format tools, routing, and advanced print/export.

Apply visibility consistently to menus, toolbar, cards, Settings, detached windows, and Planner, with an obvious path back to Advanced. Changing modes must affect only interface visibility and ergonomics: never delete or alter indexes, metadata, overrides, or files. Migrate existing settings conservatively and test mode persistence and data preservation.

## 11. Make appearance settings global

Audit visual settings (theme/colors, fonts/scaling, density, badges, and card styling) and make global appearance the default across workspaces, dialogs, detached windows, and Planner. Existing workspace appearance values must be migrated safely or treated as explicit overrides. Define and implement precedence: explicitly enabled workspace override → global value → built-in default.

Label global controls clearly; make workspace-specific appearance opt-in with reset-to-global and, where relevant, apply-to-all actions. Apply changes live and persist atomically. Preserve all existing workspace and UI-mode data; add focused migration/precedence tests.

## 12. Add syntax highlighting to code previews

Upgrade the internal code/text preview with VS Code-like syntax highlighting. Prefer Pygments when installed and use a lightweight fallback otherwise. Choose a lexer by extension, then shebang/content where appropriate. Include Dark+ and Light+ colors matching the app theme, monospace font, four-space tabs, optional line numbers, current-line highlight, read-only selection/copy, and Ctrl+F.

Keep large files responsive: cap immediate preview size and show a clear message plus an editor-launch action for oversized files. Respect UI mode, global font/scale settings, and project-root routing. Add tests for language selection, missing optional dependencies, and large-file handling.

## 13. Add safe in-app text and code editing

Let users make small changes to code, plain text, Markdown, CSV, and JSON inside Bibliothèque without launching an external editor. Add an **Edit** action beside preview and opening. Reuse the syntax-highlighting preview as a lightweight editor with find, undo/redo, and appropriate indentation. Clearly identify formats that remain preview-only or require an external app.

Protect edits: preserve encoding and line endings where possible, save atomically, detect when a file changed externally, and ask before overwriting. Warn about unsaved changes and offer Save As and a safe recovery/backup path. Keep editing optional; files should still open in their configured external app. Test a one-line code edit, cancel/unsaved flows, external-change conflicts, and reopening the saved file.

## 14. Add in-app editing for word-processing documents

Add basic editing inside Bibliothèque for DOCX, ODT, and RTF so users can make small text and formatting changes without opening Word or another office app. Support legacy DOC files only if they can be edited safely; otherwise identify them as read-only and offer the external-app route. Use a format-aware implementation that preserves document structure, common styles, paragraphs, and tables. Do not silently flatten a document or discard unsupported formatting.

Reuse Prompt 13's save, backup, unsaved-change, and external-modification protections. Test opening, editing, and saving representative documents with headings, styles, and tables, and verify unsupported content is preserved or the document is not offered for editing.

## 15. Add in-app spreadsheet editing

Let users make basic edits to XLSX, ODS, CSV, and TSV files inside Bibliothèque. Provide a usable cell/table editor for changing values and adding/removing rows or columns. Support legacy XLS files only if they can be edited safely; otherwise identify them as read-only and offer the external-app route. Preserve workbook sheets, formulas, cell types, and common formatting where supported; warn rather than risking loss of unsupported workbook features.

Reuse Prompt 13's save protections. Test cell edits, formulas, multiple sheets, delimiters/encoding for CSV/TSV, and that unsupported workbook content is preserved or editing is disabled.

## 16. Add in-app presentation editing

Let users make basic edits to PPTX and ODP presentations inside Bibliothèque, such as editing slide text and changing slide order. Support legacy PPT files only if they can be edited safely; otherwise identify them as read-only and offer the external-app route. Preserve slide layouts, themes, images, and speaker notes where supported. Clearly disclose unsupported elements and do not save a flattened or damaged presentation.

Reuse Prompt 13's save protections. Test text edits, slide reordering, presentations with images and notes, and preservation of unsupported content.

## 17.

## 18. Integrate with the operating system's file explorer

Make Bibliothèque useful alongside the file explorer people already use. Add an opt-in **Preview/Search with Bibliothèque** action for selected files or folders, starting with the best-supported operating system integration and keeping the core app usable on Windows, macOS, and Linux. Also support drag-and-drop into the app; consider folder watching only if it can avoid duplicate work and excessive background scanning.

Installation and removal must be safe and reversible: request consent before registering shell actions, never change the user's default file associations, and explain how to disable or uninstall the integration. Handle unavailable platform features clearly. Test path quoting, cancellation, and operation when integration is not installed.

## 19. Make first-run setup trustworthy and easy to adopt

Polish the first-run experience around the core promise: search inside supported files, preview before opening, and organize safely. Explain which file types are supported and which features need optional dependencies such as converters, OCR, or a local model. Keep the app useful offline and make optional setup guidance clear. Coordinate first-run choices with the workspace mode and library-scope settings rather than adding duplicate controls.

Never modify source files as part of indexing or preview. Test first-run defaults, offline operation, and behavior when optional dependencies are absent.

## 20. Add a skippable, repeatable first-launch tutorial

On first launch, offer a short interactive tutorial that introduces the library, content search, preview/open/edit actions, organization, and relevant workspace features. Let users skip it at any point without blocking setup or changing their files. Persist completion so it does not appear on every launch, but add a clearly discoverable **Help → Show tutorial** or Settings action so users can start it again whenever they want. Include a way to restart the tutorial and make its steps adapt to available features and the selected interface mode.

Coordinate with the existing first-run setup and Simple/Advanced/Custom mode prompts; do not duplicate their dialogs or force users to choose options twice. Make all steps keyboard-accessible and available in supported UI languages. Test first launch, skip, completion, reopening, restart, and behavior for upgraded users with existing settings.

## 21. Extend duplicate review across file types

Extend the existing duplicate finder, which currently detects byte-identical PDFs, to supported non-PDF files. Show locations, sizes, and potential space savings. Optionally flag likely near-duplicates using explainable comparisons, clearly separated from exact matches. Reuse the existing review and trash flow where possible; never delete, move, or overwrite files automatically, and ensure at least one copy remains. Test exact matches across formats, false positives, and cancellation.

## 22. Compare file versions

Extend the PDF viewer's existing side-by-side comparison to text and code files. Show line-level changes for text/code and retain current PDF comparison behavior; identify unsupported formats clearly. Never modify either source. Test identical files, changed content, and files with different page counts or encodings.

~~

## 23. Add a library health check

Provide a report for missing or moved files, unreadable items, stale index entries, and files that could not be indexed. Where possible, offer a safe relink or re-index action with a preview and confirmation. Never remove metadata or search data merely because a file is temporarily unavailable; distinguish a scan error from a confirmed missing file. Test permission errors, moved files, and recovery without data loss.

## 24. Extend similar-document suggestions to all formats

Extend the existing local similar-document feature beyond PDFs to the newly indexed file types and Project entries. Reuse its similarity scoring and shared-term explanations; do not add a second related-file engine. Let users inspect results and add selected items to an existing list without moving or copying files. Test non-PDF matches, explanations, and that suggestions never modify or automatically group files.

## 25. Add safe batch metadata editing

Let users select multiple items and apply or remove categories, tags, and notes in one operation. Before saving, show which values will change; support undo or a clear reversal path. Keep metadata changes separate from file names and paths, preserve existing per-file overrides, and never alter file contents. Test mixed existing values, cancellation, and undo.

## 26. Smartly reorganize a selected group or subgroup

Let the user select a group or subgroup and ask Bibliothèque to suggest a better organization of the items in that scope. Use available filenames, metadata, and indexed content to recommend existing subgroups or clearly named new subgroups. Show a warning explaining that suggestions may be wrong, list every affected item with its proposed destination and reason, and require confirmation before changing category metadata. Never move, rename, delete, or change file contents. Keep the operation undoable. Show another warning that doing that may change paths and make some apps unsuable.

Before analyzing, check whether content indexing is complete for the selected items. If it is not, explain that content-based suggestions need indexing and offer a **Temporarily index this group/subgroup** button. On confirmation, index only items in the selected scope into an isolated temporary index, with progress and cancellation. Do not alter the permanent FTS index, `index.json`, or `modifications.json`; remove the temporary index and its temporary OCR data after the operation, including on cancellation or error. Reuse existing indexed data when it is complete. Test warnings, scoped indexing, cancellation/cleanup, suggestion review, and undo.

## 27. Extend shareable list export to more formats

Extend the existing ZIP list export/import, which currently packages PDFs and a list manifest, to supported non-PDF files and richer metadata. Include titles, filenames, tags/categories, and relevant notes in the manifest. Keep old ZIP lists importable. Never move or change originals; prevent accidental overwrite and clearly report files that could not be included. Test old-format compatibility, manifest contents, missing files, and overwrite cancellation.

## 28. Improve accessibility and language support

Make Bibliothèque usable with keyboard-only navigation and assistive technology. Audit the main library, search, preview/editors, dialogs, Settings, and Planner for logical tab order, visible focus, accessible names/states, screen-reader announcements, and shortcuts that do not conflict with text editing. Check contrast, font scaling, and layout at larger text sizes. Provide consistent French and English UI wording, including dialogs, errors, onboarding, and format-support messages; use the project's existing localization patterns or introduce a small maintainable approach if none exist.

Do not change file or metadata behavior. Test key journeys by keyboard, validate accessible labels and focus behavior in representative widgets, and check both languages for missing or clipped text.

## 29. Prepare a safe public release and beta feedback

Prepare Bibliothèque for people outside the development environment. Verify clean install, upgrade from an existing version with user data, and uninstall on each supported platform; uninstall must not remove user libraries or settings without explicit consent. Document system requirements, supported file formats, optional dependencies, known limitations, and safe backup/recovery steps. Check that release packages contain required resources and no development-only files or secrets.

Add a simple, optional way to send feedback or report a problem. Keep it disabled unless the user initiates it, show exactly what will be shared, and exclude document contents, paths, and personal data by default. If diagnostics are attached, let users review them first and redact sensitive values. Test install/upgrade/uninstall scenarios, feedback cancellation, and privacy defaults.

## 30. Add a read-only programmer project dashboard

Give each detected Programmer project a home view showing its README, important manifests, recently changed files, detected languages/frameworks, and Git branch/status when Git metadata is available. Keep the dashboard informational: do not run project commands, modify repository files, or require Git to be installed. Handle missing, inaccessible, or non-Git project folders with clear fallbacks. Test projects with and without Git, missing README/manifests, and inaccessible paths.

## 31. Add safe batch file renaming

Let users preview and apply batch filename changes using simple patterns such as date, project name, or document title. Show old and proposed names, invalid names, duplicate/colliding destinations, and any effects on file extensions before confirmation. Never rename without explicit confirmation. Preserve file contents and update all affected metadata, indexes, saved lists, and references consistently; provide undo or a safe rollback if any rename fails. Keep this distinct from metadata-only editing. Test collisions, cancellation, partial failures, undo, and preservation of existing references.

## 32. Add a file-type support center

Add a searchable Settings/help view describing what Bibliothèque supports for each file type: indexing/search, preview, in-app editing, external opening, and printing/export. Clearly explain optional dependencies and their availability (for example OCR or office conversion), and provide setup guidance without installing anything automatically. Keep the support matrix in sync with actual capabilities and platform limitations; avoid claiming support when a feature is unavailable. Test representative formats and missing optional dependencies.

## 33. Add a read-only Project TODO dashboard

For detected projects, collect `TODO` and `FIXME` comments from supported, indexed code files and show each item with project, file, line number, and a short excerpt. Selecting an item should open the file at that location through the configured editor route. Exclude dependency/build/VCS directories and binary or oversized files; do not modify code or run project commands. Make scanning incremental and handle encoding errors. Test comment extraction, line numbers, exclusions, large files, and missing/unreadable files.

## 34. Add Simple/Advanced/Custom interface modes

Add first-launch onboarding and a Settings selector for **Simple**, **Advanced**, and **Custom** UI modes. Simple should emphasize browsing, basic search, quick preview, and basic printing; Advanced exposes the full feature set; Custom lets users choose feature groups such as OCR, advanced search, Planner, detached windows, project/multi-format tools, routing, and advanced print/export.

Apply visibility consistently to menus, toolbar, cards, Settings, detached windows, and Planner, with an obvious path back to Advanced. Changing modes must affect only interface visibility and ergonomics: never delete or alter indexes, metadata, overrides, or files. Migrate existing settings conservatively and test mode persistence and data preservation.

## 35. Add basic, safe Git actions to projects

When Git is available and a detected project contains a Git repository, offer a small Git panel for common actions: view status and diffs, inspect recent commits, fetch, pull, stage selected files, create a commit with a user-written message, and push. Keep the existing project dashboard read-only; put repository-changing actions in this separate, clearly labeled panel. Show the repository root, current branch, and exact files/changes involved before each action.

Never run arbitrary project commands, expose credentials, stage or commit files without explicit user selection/confirmation, or force-push. Before pull or other actions that may conflict with local changes, warn and require confirmation; report conflicts without attempting risky automatic resolution. Use the user's configured Git authentication and do not store credentials. Handle missing Git, detached HEAD, conflicts, and remote errors clearly. Test actions in a temporary local repository, including uncommitted changes, cancelled operations, and failed push/pull; ensure no command runs against a non-Git folder.

## 36. Add an informational disk-space map

Show an interactive breakdown of storage use by folder and file type, with filters and a drill-down list of the largest files. Make it clear when totals are incomplete because of inaccessible folders, unsupported roots, or files still being scanned. Offer a safe review action that opens selected files or existing duplicate-review tools, but never delete, move, compress, or modify files automatically. Keep scans responsive and respect configured library roots and exclusions. Test size totals, filters, inaccessible paths, and cancellation.

## 37. Browse ZIP archives like folders

Let users open ZIP files in Bibliothèque and browse their directory tree without extracting the whole archive. Show each entry's path, size, modified date, and detected file type; handle nested folders, encrypted entries, malformed archives, and very large archives with clear limits and errors. Treat archive paths as untrusted data: prevent path traversal and do not execute archived files. Keep browsing read-only. Test nested paths, malicious names, corrupt archives, and large-entry limits.

## 38. Preview supported files inside ZIP archives

From the ZIP browser, allow read-only previews of supported images, PDFs, plain text, and code without extracting them into a user-selected folder. Use bounded temporary data or in-memory reads, enforce size and decompression limits, clean up temporary resources after closing or errors, and never execute archive contents. Clearly route unsupported, encrypted, or oversized entries to safe extraction or the external-app workflow. Test each preview type, limits, cancellation, and cleanup.

## 39. Safely extract selected ZIP entries

Let users select files or folders inside an archive and extract only those entries to a chosen destination. Normalize and validate every output path so entries cannot escape the destination through `..`, absolute paths, drive prefixes, or symlinks. Preview destinations, warn about existing files, require confirmation before overwriting, and provide progress, cancellation, and per-file error reporting. Apply limits to entry count, expanded size, and compression ratio to reduce archive-bomb risk. Test malicious paths, overwrite cancellation, partial failures, and cleanup.

## 40. Create general-purpose ZIP archives

Let users select files and folders to create a standard ZIP archive independently of the existing shareable-list ZIP format. Before creation, show the archive's planned folder structure and let users preserve relative paths or flatten selected files; detect duplicate names and collisions. Never move or modify source files, prevent accidental overwrite, and report unreadable or skipped files. Make creation cancellable and safe for large inputs. Test path preservation, flattening, collisions, cancellation, and archive readability.

## 41. Add reading mode and text-to-speech

Add a distraction-free reading view for supported text-based documents and PDFs, with adjustable text size, line spacing, and optional text-to-speech using an available local/system voice. Let users pause/resume speech and remember the last reading position per file. Preserve normal preview and external-open behavior, and do not send document text to an online service. Clearly handle scanned PDFs without OCR text and unsupported formats. Test navigation, resume position, speech unavailable, and unchanged source files.

## 42. Search text inside images

Extend indexing to OCR supported images and screenshots so their visible text can be found through library search. Keep image files unchanged, store OCR text in the app's index, and show the matching image region when available. Reuse existing OCR infrastructure and language settings where possible; make missing OCR dependencies explicit. Apply size limits and incremental indexing, and test image text matches, unreadable/large images, OCR absence, and index cleanup.

## 43. Add local email archive support

Support `.eml` files as library entries: preview message headers and body, index searchable text, group messages into threads when reliable identifiers exist, and list attachment names without uploading email or automatically extracting/opening attachments. Sanitize rendered message content and treat attachments as untrusted. Make indexing respect configured roots and exclusions. Test malformed messages, encoded headers, HTML/script content, threading, and attachment safety.

## 44. Add code outline navigation

For supported code and markup files, provide a clickable outline of classes, functions, methods, and headings, with navigation to the correct line in the internal preview or configured editor. Prefer available parsing libraries and use a clear fallback for unsupported languages; do not execute project code. Keep large files responsive and report incomplete parsing. Test nested symbols, duplicate names, unsupported syntax, and line accuracy.

## 45. Add a local pre-sharing privacy scan

Before exporting or sharing selected files, offer an opt-in scan for likely personal or confidential data such as email addresses, phone numbers, and account or ID-like numbers. Show each finding with file and page/line context, explain that detections can be false positives or misses, and let the user review results before proceeding. Run locally, never alter source files, and do not claim this replaces formal redaction. Test common patterns, false positives, no-match results, and cancellation.

## 46. Add a project dependency and license inventory

Extend the Programmer project dashboard to read known dependency manifests and lockfiles and summarize detected packages, versions, and license identifiers when available. Do not install packages, run project scripts, or contact online services. Mark missing, ambiguous, or unknown license data clearly and link each result to its source manifest. Test supported manifest formats, malformed files, duplicate dependencies, and unknown licenses.

## 47. Add a designer asset inspector

Show useful properties for selected assets: image dimensions, color profile, transparency, and dominant colors; for PDFs, page sizes and embedded-font information. Read metadata without changing the asset, label unavailable properties accurately, and keep inspection responsive for large files. Test representative image/PDF formats, missing metadata, and unreadable files.

## 48. Detect document languages

Identify likely languages for supported indexed documents and make language available as a library filter. Reuse the detected language to suggest OCR languages for scanned files, but let users override the suggestion. Keep detection local, mark uncertain or mixed-language results as such, and avoid changing existing OCR text or source files. Test supported languages, short text, mixed-language documents, and missing optional detection libraries.

## 49. Run a cross-feature regression pass

Review the completed file-explorer-helper work as one application. Run the relevant automated tests and build checks; fix only issues caused by these changes. Verify the essential user journeys: first-launch tutorial skip and later reopen, existing teacher PDF search/OCR/print, finding text in documents and images, reading-mode resume, safe email preview/search, code-outline navigation, reviewing pre-share privacy findings, project dependency/license inventory, asset inspection, language filters, previewing and editing a code file in-app, editing Word, spreadsheet, and presentation files without losing supported content, reviewing and undoing group-reorganization suggestions, temporary group indexing that cleans up without changing the permanent index, project dashboard and TODO navigation, safe batch rename with metadata/reference preservation, basic Git actions with confirmation and conflict handling, disk-space totals and filters, safe ZIP browsing/preview/extraction/creation, project-root launch, scope switching without data loss, and use of both Teacher and Programmer workspaces.

Report exactly what was tested, any failures that remain, and any optional system dependencies or limitations. Do not claim a feature works unless you exercised or tested it.
