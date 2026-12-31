## 57. Browse drives and USB devices

Provide a drive/location picker for available local drives, removable USB devices, and supported network locations, including locations outside the user folder. Browsing a drive must not automatically add or index it: offer a separate explicit action to add a location to library scope, with exclusions and progress for large roots. Handle disconnection without treating files as deleted, and refresh safely when a device reconnects. Test removable-device disconnect/reconnect, inaccessible/network paths, and scope consent.

## 28. Improve accessibility and language support

Make Bibliothèque usable with keyboard-only navigation and assistive technology. Audit the main library, search, preview/editors, dialogs, Settings, and Planner for logical tab order, visible focus, accessible names/states, screen-reader announcements, and shortcuts that do not conflict with text editing. Check contrast, font scaling, and layout at larger text sizes. Provide consistent French and English UI wording, including dialogs, errors, onboarding, and format-support messages; use the project's existing localization patterns or introduce a small maintainable approach if none exist.

Do not change file or metadata behavior. Test key journeys by keyboard, validate accessible labels and focus behavior in representative widgets, and check both languages for missing or clipped text.

## 29. Prepare a safe public release and beta feedback

Prepare Bibliothèque for people outside the development environment. Verify clean install, upgrade from an existing version with user data, and uninstall on each supported platform; uninstall must not remove user libraries or settings without explicit consent. Document system requirements, supported file formats, optional dependencies, known limitations, and safe backup/recovery steps. Check that release packages contain required resources and no development-only files or secrets.

Add a simple, optional way to send feedback or report a problem. Keep it disabled unless the user initiates it, show exactly what will be shared, and exclude document contents, paths, and personal data by default. If diagnostics are attached, let users review them first and redact sensitive values. Test install/upgrade/uninstall scenarios, feedback cancellation, and privacy defaults.

## 58. Run a cross-feature regression pass

Review the completed file-explorer-helper work as one application. Run the relevant automated tests and build checks; fix only issues caused by these changes. Verify the essential user journeys: first-launch tutorial skip and later reopen, existing teacher PDF search/OCR/print, finding text in documents and images, reading-mode resume, safe email preview/search, code-outline navigation, reviewing pre-share privacy findings, project dependency/license inventory, asset inspection, language filters, previewing and editing a code file in-app, editing Word, spreadsheet, and presentation files without losing supported content, reviewing and undoing group-reorganization suggestions, temporary group indexing that cleans up without changing the permanent index, project dashboard and TODO navigation, safe batch rename with metadata/reference preservation, basic Git actions with confirmation and conflict handling, Downloads review, Show in Explorer, global shortcut conflict/disable behavior, prompt filesystem updates, safe file operations, navigation history, tabs/two-pane state, removable-drive disconnect/reconnect, disk-space totals and filters, safe ZIP browsing/preview/extraction/creation, project-root launch, scope switching without data loss, and use of both Teacher and Programmer workspaces.

Report exactly what was tested, any failures that remain, and any optional system dependencies or limitations. Do not claim a feature works unless you exercised or tested it.
