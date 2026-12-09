# Product requirements

Approved selections, consolidated from the planning conversation. The 155 cleanup rules are in CLEANUP_RULES.md. The following 122 requirements plus 32 architecture requirements bring the baseline to 309. Mandatory integrity safeguards override optional cleanup settings.

## Backup, recovery and export

- **F001** — Automatically save original locally and offer exact downloadable VCF.
- **F002** — Name backup using original filename, backup designation and timestamp.
- **F003** — User-configurable retention; default until manually deleted.
- **F004** — Mandatory checksum verification before modifications.
- **F005** — Autosave after every change.
- **F006** — Resume unfinished sessions exactly where stopped.
- **F007** — Support multiple independent sessions.
- **F008** — Individual, bulk and full-session undo.
- **F009** — Complete before/after history with timestamps.
- **F010** — Rescan preserving decisions unless affected.
- **F011** — Warn about pending recommendations; export without applying them.
- **F012** — Block unresolved integrity errors until resolved or explicitly acknowledged where safe; never silently lose data.
- **F013** — Destination-compatible export; ask source, destination and cleanup versus migration at setup. Migration-only skips optional cleanup, not backup or integrity validation.
- **F014** — Advanced export settings with compatibility warnings.
- **F015** — Suggested export filename, editable.
- **F016** — All contacts default; optional selected-contact export.
- **F017** — Mandatory internal reimport and comparison before release.
- **F018** — Display summary and offer detailed downloadable report.
- **F019** — Platform-specific import and duplicate prevention instructions.
- **F020** — Ask whether to retain or delete completed working session.
- **F021** — Encrypt stored data with OS-backed key storage where supported.
- **F022** — Maintain local history of consented lookup inputs and results.
- **F023** — Recover last successfully saved state after crash.
- **F024** — Warn to verify backup and destination import behavior before importing.

## Excel and CSV

- **F025** — Support XLSX and CSV; CSV download is raw original data without cleanup.
- **F026** — One comprehensive contact worksheet, one contact per row; include dedicated instructions worksheet.
- **F027** — Protect stable internal ID against accidental editing; protection is not security.
- **F028** — All supported fields editable except identifiers and protected metadata.
- **F029** — Include standard fields even when empty.
- **F030** — Generate labeled extra phone columns as required.
- **F031** — Generate labeled extra email columns as required.
- **F032** — Separate street, unit, city, region, postal code and country columns per address.
- **F033** — Preserve and allow editing custom labels.
- **F034** — Keep photos internally, not embedded in workbook.
- **F035** — Professional Excel table, filters, adjustable widths, frozen header row; recognizable provider field names such as First Name and Mobile mapped to actual vCard properties.
- **F036** — No redundant dropdowns for columns already representing field types; standard choices permitting custom values where applicable.
- **F037** — Highlight affected cells and include issue descriptions.
- **F038** — Do not include proposed corrections in workbook.
- **F039** — Store phones, postal codes and similar identifiers as text.
- **F040** — Cleared cells remove corresponding fields upon consolidated import approval.
- **F041** — Deleted contact rows remove corresponding contacts upon consolidated approval; only within original workbook scope.
- **F042** — Support adding rows and validate new contacts.
- **F043** — Duplicate IDs: flag and ask merge, update or create new.
- **F044** — Modified or missing existing IDs: attempt match and request confirmation; genuinely new rows supported.
- **F045** — Allow sorting and rearranging rows using IDs.
- **F046** — Allow rearranging columns using recognized headers and stable field mappings.
- **F047** — Renamed or unrecognized columns: field mapping interface.
- **F048** — Removed columns preserve original information and warn.
- **F049** — Import cached calculated formula values only; do not execute formulas; flag unavailable results.
- **F050** — Show consolidated change summary and require approval of all changes together, including counts and details of deletions.
- **F051** — Rescan entire database after Excel reimport, preserve applicable decisions.
- **F052** — Standalone spreadsheet import with configurable mapping; CSV import subject to same safety checks.
- **F053** — Provide blank downloadable template.
- **F054** — Older workbook: detect conflicts against original export snapshot and current state; ask which values to retain.
- **F055** — Dedicated instructions worksheet.
- **F056** — Excel independent final export format.

## Application workflow and interface

- **F057** — Home dashboard with new session, saved sessions, quick tools.
- **F058** — Persistent left sidebar with dashboard and session tools.
- **F059** — Guided step-by-step setup wizard.
- **F060** — Suggest session name with rename option.
- **F061** — Enable all cleanup categories by default; allow disabling.
- **F062** — Recommended defaults with individually configurable advanced rules.
- **F063** — Automatically scan after setup and verified backup.
- **F064** — Apply automatic corrections, log and offer undo.
- **F065** — Initial findings dashboard grouped by category.
- **F066** — Switch review by contact or category.
- **F067** — Side-by-side original and recommendation with explanation.
- **F068** — Show all related corrections together, individual and contact-level approval.
- **F069** — Expand full contact record during review.
- **F070** — Bulk accept/reject by selected contacts, rule or category; show count and conflicts.
- **F071** — Advance automatically to next unresolved recommendation.
- **F072** — Manual review highlights affected fields, explains issue, editable form.
- **F073** — Skipped items remain pending and filterable.
- **F074** — High/Medium/Low confidence with evidence-based explanation.
- **F075** — Searchable sortable filtered contact table with editing.
- **F076** — Structured editor with expandable categories and add-field support.
- **F077** — Common columns initially, customizable visibility.
- **F078** — Search all supported fields including notes, address, email, phone and organization.
- **F079** — Filters for contact type, issue category, review status, missing information.
- **F080** — Add, edit, delete and duplicate contacts.
- **F081** — Side-by-side duplicate review with live merge preview.
- **F082** — Excel available at any cleanup stage.
- **F083** — Live counts of contacts, automatic changes, accepted, declined and unresolved.
- **F084** — Searchable/filterable before-after history with undo.
- **F085** — Guided export with validation, summary, format and instructions.
- **F086** — Light, dark and system themes.
- **F087** — Responsive desktop-first layout, adaptable to mobile.
- **F088** — Keyboard navigation, scalable text, accessible contrast, descriptive controls.
- **F089** — Contextual help and optional details.
- **F090** — Quick conversion utilities with backup and validation.
- **F091** — English initially; translation-ready architecture.
- **F092** — Optional guided introduction with fictional sample contacts.

## User settings and preferences

- **F093** — Autosave preferences.
- **F094** — Detect OS region and confirm on first launch.
- **F095** — Primary country plus additional preferred countries.
- **F096** — International phone format default; customization with warning explaining country codes and compatibility.
- **F097** — Regional date format with override.
- **F098** — Intelligent capitalization and customizable exceptions.
- **F099** — Permanent spelling/capitalization exceptions.
- **F100** — Local dictionary of recognized businesses.
- **F101** — Offer to remember recurring accepted corrections as explicit rules.
- **F102** — Offer permanent exceptions on decline.
- **F103** — Multiple named cleanup profiles.
- **F104** — Standard, Conservative, Aggressive profiles with explanations; none bypass mandatory safeguards.
- **F105** — Session-specific overrides without changing saved profiles.
- **F106** — On rule changes ask whether to apply to current session and rescan affected contacts.
- **F107** — Searchable categorized settings.
- **F108** — Reset individual rules, categories or all settings.
- **F109** — Export/import preferences and profiles without contact data; custom dictionaries may contain personal data, exclude or explicitly review before export.
- **F110** — Online lookups disabled by default; consent per lookup or session.
- **F111** — Continue offline, mark lookup unavailable or pending.
- **F112** — Secure local backup directory with optional custom location.
- **F113** — Default retain backups until manually deleted.
- **F114** — Browser download behavior with save-location choice where supported.
- **F115** — In-app notifications for important events and errors.
- **F116** — Customize routine confirmations, retain mandatory safeguards.
- **F117** — Remember theme, table columns, sorting and sidebar state.
- **F118** — Notify of available updates; manual installation.
- **F119** — Automatically collect predefined non-identifying usage statistics with disclosure and opt-out, no contact data; offline core unaffected.
- **F120** — Storage dashboard with sizes, retention and deletion controls.
- **F121** — Separate confirmed deletion controls for contacts, sessions, backups and settings.
- **F122** — Basic and advanced settings separated; advanced collapsed by default.

## Workflow notes
Start with source and destination selection (iCloud, Outlook, Google Contacts, Android/generic, unknown detection where possible), intended operation (cleanup, migration only, or both), import, verified backup, source inspection. Cleanup mode scans, applies safe rules, presents review queues, supports manual editing and spreadsheet round-trip, then compatibility checks and export. Migration-only bypasses optional cleanup. Inspect actual file regardless of selected source. Platform support must be established by testing; Outlook product variants may require alternative formats. CSV is raw original values, not an Excel-style report; escape delimiters correctly and address spreadsheet formula injection without silently altering raw data (warn and document safe opening). A standalone spreadsheet lacks original VCF-only data; disclose this. Preserve unknown properties and avoid truncating values beyond Excel limits; warn and keep originals internally.

## Initial-release precedence
INITIAL_RELEASE_SCOPE.md supersedes conflicting baseline requirements for the initial release. This file retains the original 122 functional requirements as a long-term baseline. Refer to the scope overlay for exact affected IDs and simplified behaviors.
