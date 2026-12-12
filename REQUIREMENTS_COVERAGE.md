# Initial-release requirements coverage

Milestone 8A reviewed the implementation at the Milestone 7 merge `91f8755`. Milestone 8A.2 updates the register from the Milestone 8A merge `9abf34d` for the priority workflow changes tested in this batch. The register covers all 309 baseline IDs and applies the initial-release overlay. Rule verification refers to the implemented finding or preservation behavior and its approval safeguards. The checklist identifies work that requires the packaged application, real provider products or manual platform testing. [Initial-release scope](INITIAL_RELEASE_SCOPE.md) · [Release-readiness checklist](RELEASE_READINESS.md)

| Classification | Meaning |
| --- | --- |
| Verified | Retained behavior is implemented and supported by a relevant local test, workflow or source inspection for a preservation/negative gate. |
| Partial | A retained behavior exists with a substantive limitation or incomplete workflow. |
| Missing | No supported implementation of the retained behavior was found. |
| Deferred | The initial-release overlay or the baseline roadmap places this behavior outside the initial release. |
| Manual | The implementation or local surrogate exists. An external product, installed platform, or hands-on check is needed to establish the required outcome. |

Coverage totals 190 verified, 83 partial, 15 manual, 19 deferred and 2 missing.

## Functional requirements

Evidence includes [storage and recovery](tests/test_storage.py), [working transactions](tests/test_working.py), [workspace routes](tests/test_workspace.py), [spreadsheet reconciliation](tests/test_spreadsheet.py), [session preferences](tests/test_preferences.py), [provider migration](tests/test_migration.py), and [Chromium](tools/workspace_browser.mjs).

| ID | Requirement | Status | Evidence or remaining gap |
| --- | --- | --- | --- |
| F001 | Automatically save original locally and offer exact downloadable VCF | Verified | Vault tests verify independent encrypted archive publication, checksum read-back and exact original download. |
| F002 | Name backup using original filename, backup designation and timestamp | Verified | Storage backup names use a sanitized original stem with UTC timestamp; HTTP and CLI exercise downloads. |
| F003 | User-configurable retention; default until manually deleted | Verified | Detached retention review is configurable and defaults to indefinite manual retention. Automatic expiry is not part of the confirmed deletion flow. |
| F004 | Mandatory checksum verification before modifications | Verified | Working writes, exports and session deletion reverify the independent original against the catalog. Storage and SQL failure tests exercise the gate. |
| F005 | Autosave after every change | Verified | Committed contact edits, decisions and display preferences persist immediately. Staged changes remain drafts until explicit approval. |
| F006 | Resume unfinished sessions exactly where stopped | Partial | Recent-session resume restores committed data, revisions, settings and decisions. Drafts, selection, filters and page position are tab-local. |
| F007 | Support multiple independent sessions | Verified | Preference, storage and loopback tests cover separate saved sessions, one active session and one graphical server per vault. |
| F008 | Individual, bulk and full-session undo | Verified | Sequential undo, contact restore and full-session restore with dependency checks are tested. Arbitrary historical undo is deferred. |
| F009 | Complete before/after history with timestamps | Verified | Encrypted changesets record values and decisions before and after, merge relationships and timestamps. History and rollback tests cover reads and undo. |
| F010 | Rescan preserving decisions unless affected | Verified | Review and preference regressions preserve applicable decisions and invalidate changed evidence, including recurring accepted findings. |
| F011 | Warn about pending recommendations; export without applying them | Verified | Workspace export previews warn about unresolved cleanup findings and do not apply them. Migration browser and API exercise the export flow. |
| F012 | Block unresolved integrity errors until resolved or explicitly acknowledged where safe; never silently lose data | Verified | Malformed import quarantine, revision checks, grouped conflicts and independent reimport failures block unsafe publication. Exact originals remain recoverable. |
| F013 | Destination-compatible export; ask source, destination and cleanup versus migration at setup. Migration-only skips optional cleanup, not backup or integrity validation | Manual | Migration setup, bypass and destination projections pass synthetic tests. Actual destination compatibility remains unverified. |
| F014 | Advanced export settings with compatibility warnings | Verified | Migration tests cover scope, format, optional exclusions, warnings and individually confirmed approval gates. |
| F015 | Suggested export filename, editable | Verified | Browser and HTTP tests use suggested names and reject incompatible extensions. Users can edit filenames. |
| F016 | All contacts default; optional selected-contact export | Verified | Storage and browser tests cover full and selected exports and reject empty selections and duplicate normalized IDs. |
| F017 | Mandatory internal reimport and comparison before release | Verified | vObject reimport and byte/property comparison gate VCF. XLSX and CSV use independent reading and comparisons. Tampering tests verify failure is closed. |
| F018 | Display summary and offer detailed downloadable report | Verified | Provider workflow displays a digest and count and offers the detailed R155 report. Browser test downloads both. |
| F019 | Platform-specific import and duplicate prevention instructions | Manual | Provider-specific instructions and duplicate prevention guidance exist. Menu accuracy, version limits and actual imports need manual verification. |
| F020 | Ask whether to retain or delete completed working session | Partial | Export leaves the session available and links to storage controls. There is no distinct retain-or-delete completion prompt. |
| F021 | Encrypt stored data with OS-backed key storage where supported | Manual | SQLCipher negative tests verify ciphertext and wrong-key handling. Windows and Intel macOS CI exercise native stores. Installed vault ACLs, Apple Silicon and recovery after relocation need manual verification. |
| F022 | Maintain local history of consented lookup inputs and results | Deferred | Online lookups and their consent histories are excluded by initial-release decision 3. |
| F023 | Recover last successfully saved state after crash | Manual | Transaction rollback, interrupted indexing and catalog-loss recovery are simulated. Forced application termination during installed workflows remains manual. |
| F024 | Warn to verify backup and destination import behavior before importing | Verified | Import and destination guidance warn about verified originals and small synthetic trials before migration. Tests verify backup is active before workflow access. |
| F025 | Support XLSX and CSV; CSV download is raw original data without cleanup | Verified | Worksheet and raw original CSV tests preserve original data and gate opening formula-like CSV content as text. |
| F026 | One comprehensive contact worksheet, one contact per row; include dedicated instructions worksheet | Verified | Workbook tests cover one contact row, a dedicated instruction sheet and fixed data/manifest layout. |
| F027 | Protect stable internal ID against accidental editing; protection is not security | Verified | Locked IDs and signed row proofs protect identity. Changed or duplicate identities are rejected. |
| F028 | All supported fields editable except identifiers and protected metadata | Partial | Supported plain fields are editable. Linked, unusually encoded or protected information stays internal and may require individual review. |
| F029 | Include standard fields even when empty | Verified | Workbook schema creates standard field columns even when empty. Templates and worksheet tests use the same registry. |
| F030 | Generate labeled extra phone columns as required | Verified | Repeated phone values reach separate numbered labeled columns. Synthetic round trips include more than one number. |
| F031 | Generate labeled extra email columns as required | Verified | Repeating email and label columns are generated from the snapshot. Worksheet and duplicate-ID paths cover multiple addresses. |
| F032 | Separate street, unit, city, region, postal code and country columns per address | Verified | Address fields use separate structured columns and retained postal text. |
| F033 | Preserve and allow editing custom labels | Partial | Unlinked standard and supported custom labels can be edited. Linked or complex metadata is preserved and protected. |
| F034 | Keep photos internally, not embedded in workbook | Verified | XLSX and VCF tests keep binary photos in the vault and verified VCF, outside the workbook. |
| F035 | Professional Excel table, filters, adjustable widths, frozen header row; recognizable provider field names such as First Name and Mobile mapped to actual vCard properties | Manual | Generated tables, widths and frozen rows are tested structurally. Native Excel filter, resize and protection behavior remains manual. |
| F036 | No redundant dropdowns for columns already representing field types; standard choices permitting custom values where applicable | Verified | Label-only validation lists supply standard choices and support custom text. Typed fields do not add redundant dropdowns. |
| F037 | Highlight affected cells and include issue descriptions | Verified | Workbook tests verify issue comments and highlighting for affected cells and duplication warnings. |
| F038 | Do not include proposed corrections in workbook | Verified | Workbook exports source working values and reasons. Proposed correction values are not written into cells. |
| F039 | Store phones, postal codes and similar identifiers as text | Verified | XLSX and Outlook CSV tests preserve phone and postal text, leading zeros and international characters within the export file. |
| F040 | Cleared cells remove corresponding fields upon consolidated import approval | Verified | Reconciliation previews cleared fields and requires consolidated approval before writing. |
| F041 | Deleted contact rows remove corresponding contacts upon consolidated approval; only within original workbook scope | Verified | Selected-workbook deletions stay inside the exact export scope. Preview and the write transaction check retained provider references across the active session. Tests cover an Apple group outside workbook scope, atomic rejection, undo and merge dependencies. |
| F042 | Support adding rows and validate new contacts | Verified | Workbook tests verify new-contact IDs, template import, data validation and undo. |
| F043 | Duplicate IDs: flag and ask merge, update or create new | Partial | Duplicate IDs are rejected with correction instructions. The baseline merge/update/create chooser is absent. |
| F044 | Modified or missing existing IDs: attempt match and request confirmation; genuinely new rows supported | Partial | Missing IDs can recover only from the original signed proof. The app rejects unknown or changed IDs. |
| F045 | Allow sorting and rearranging rows using IDs | Manual | Structural tests reorder rows and match proofs. Native Excel sorting with locked cells needs manual verification. |
| F046 | Allow rearranging columns using recognized headers and stable field mappings | Verified | Recognized reordered columns are mapped by their headers and tested. |
| F047 | Renamed or unrecognized columns: field mapping interface | Verified | Retained behavior rejects unknown or renamed headers. Arbitrary mapping is deferred. |
| F048 | Removed columns preserve original information and warn | Verified | Worksheet reconciliation warns on missing columns and preserves corresponding working values. |
| F049 | Import cached calculated formula values only; do not execute formulas; flag unavailable results | Partial | Bounded cached text is accepted for supported formula syntax without execution. Numeric, missing and unsupported cache cases require plain text values. |
| F050 | Show consolidated change summary and require approval of all changes together, including counts and details of deletions | Verified | Preview token and consolidated approval gate additions, edits, cleared fields and deleted rows together. Rollback is tested. |
| F051 | Rescan entire database after Excel reimport, preserve applicable decisions | Verified | Working workbook application rescans all active contacts, preserving relevant decisions and saved session rule overrides. |
| F052 | Standalone spreadsheet import with configurable mapping; CSV import subject to same safety checks | Verified | The retained standalone template can create a verified new session. Arbitrary workbook mapping and CSV import are deferred. |
| F053 | Provide blank downloadable template | Verified | Blank downloadable XLSX template shares the supported schema and is tested. |
| F054 | Older workbook: detect conflicts against original export snapshot and current state; ask which values to retain | Verified | Retained stale workbook detection rejects outdated snapshots without touching the edited workbook or saved contacts. Advanced reconciliation is deferred. |
| F055 | Dedicated instructions worksheet | Verified | Generated worksheets include dedicated instructions and workbook tests read the sheet. |
| F056 | Excel independent final export format | Manual | Standalone XLSX is produced and structurally verified. Native Excel acceptance after editing and resaving remains outstanding. |
| F057 | Home dashboard with new session, saved sessions, quick tools | Verified | Dashboard and storage browser flow cover new import, recent resume, saved sessions and tool navigation. |
| F058 | Persistent left sidebar with dashboard and session tools | Verified | Persistent sidebar is covered in Chromium, with supported compact and responsive layouts. |
| F059 | Guided step-by-step setup wizard | Verified | Browser exercises guided source, destination, file and verify steps. |
| F060 | Suggest session name with rename option | Verified | Import derives a suggested name from the filename and accepts a user edit. |
| F061 | Enable all cleanup categories by default; allow disabling | Verified | Registered cleanup categories are available by default and can disable optional rules. Migration and mandatory integrity gates remain separate. |
| F062 | Recommended defaults with individually configurable advanced rules | Verified | Standard rule modes and per-rule configuration are validated without bypassing safety floors. |
| F063 | Automatically scan after setup and verified backup | Verified | Workspace analyzes after a verified backup and bypasses optional work in migration-only sessions. |
| F064 | Apply automatic corrections, log and offer undo | Verified | Verified cleanup and combined imports apply one pass of high-confidence, non-conflicting automatic-mode corrections. A separate review action can run another pass. The encrypted changeset records decisions and values, and undo restores the batch. Tests cover conflicting suggestions, approval floors, skipped evidence, rollback and migration bypass. |
| F065 | Initial findings dashboard grouped by category | Verified | The review dashboard counts and groups cleanup findings by category. |
| F066 | Switch review by contact or category | Verified | Review supports category and contact filters, with browser and API coverage. |
| F067 | Side-by-side original and recommendation with explanation | Verified | Review cards show original and proposed values, explanations and blocking dependencies. |
| F068 | Show all related corrections together, individual and contact-level approval | Partial | Individual and eligible bulk choices use one finding per contact. No all-related or all-contact approval workflow. |
| F069 | Expand full contact record during review | Verified | The review flow opens the selected record in the structured editor with highlighted evidence. |
| F070 | Bulk accept/reject by selected contacts, rule or category; show count and conflicts | Partial | Bulk decisions use eligible findings explicitly selected from filters. Whole filtered-result selection and incompatible compositions are restricted. |
| F071 | Advance automatically to next unresolved recommendation | Verified | A decision, or saving an edit initiated from review, advances keyboard focus to the next pending recommendation under the same contact, category and rule filters. Tests cover a page boundary and browser focus after approval and correction. |
| F072 | Manual review highlights affected fields, explains issue, editable form | Verified | The review-to-editor flow highlights affected fields and requires staged validation before saving. |
| F073 | Skipped items remain pending and filterable | Verified | Session decisions persist and skipped issues remain unresolved and filterable. |
| F074 | High/Medium/Low confidence with evidence-based explanation | Verified | Review rows carry confidence and evidence-based reasoning. Browser exercises the side-by-side comparison. |
| F075 | Searchable sortable filtered contact table with editing | Verified | Contact lists support search, paging, sort and editing, with API and Chromium coverage. |
| F076 | Structured editor with expandable categories and add-field support | Verified | Editor sections accept supported field additions and enforce typed parts and metadata limits. |
| F077 | Common columns initially, customizable visibility | Verified | Contact columns are configurable and encrypted display choices persist across sessions. |
| F078 | Search all supported fields including notes, address, email, phone and organization | Partial | Search covers editable and related fields. Arbitrary unsupported properties, binary data and all labels are outside general search. |
| F079 | Filters for contact type, issue category, review status, missing information | Verified | Contact browsing combines type and missing-information filters with issue category and review status from current cleanup findings and saved approvals. Browser and API tests exercise the combined filters. |
| F080 | Add, edit, delete and duplicate contacts | Verified | The contact list creates named working records and the editor supports edits, copies and confirmed deletion. Tests cover stable IDs, metadata and attachment preservation, linked provider references, merge dependencies and undo. Group and ambiguous linked copies are blocked. |
| F081 | Side-by-side duplicate review with live merge preview | Verified | Retained pairwise live review, field conflicts and preservation are covered. Multi-contact groups are deferred. |
| F082 | Excel available at any cleanup stage | Verified | Excel is available throughout an eligible cleanup session, with quarantine and migration safety gates. |
| F083 | Live counts of contacts, automatic changes, accepted, declined and unresolved | Verified | The dashboard separates automatic corrections, manual approvals, rejects, skips and pending findings. Counts update after transactions and undo. The browser workflow exercises import and review summaries. |
| F084 | Searchable/filterable before-after history with undo | Verified | History supports search, action/contact filters, details and sequential undo, with role and dependency tests. |
| F085 | Guided export with validation, summary, format and instructions | Verified | Guided export includes format, compatibility preview, required approvals, verified digest and import instructions. |
| F086 | Light, dark and system themes | Verified | Browser verifies system, light/dark controls and persisted settings paths. |
| F087 | Responsive desktop-first layout, adaptable to mobile | Manual | Responsive Chromium layout is checked at desktop and 390 CSS px. Native browser and high-zoom checks remain. |
| F088 | Keyboard navigation, scalable text, accessible contrast, descriptive controls | Manual | Keyboard skip link, focus indicators, labels and text size are covered in part. Full keyboard, screen-reader and accessibility contrast checks remain manual. |
| F089 | Contextual help and optional details | Partial | Contextual explanations, provider instructions and recovery help exist. Full walkthrough and assistive announcements need review. |
| F090 | Quick conversion utilities with backup and validation | Partial | Verified session exports and standalone template are available. Dedicated quick conversion tools are not implemented. |
| F091 | English initially; translation-ready architecture | Partial | The app ships English text. Runtime translation infrastructure has not been implemented. |
| F092 | Optional guided introduction with fictional sample contacts | Missing | No optional interactive tutorial using fictional contacts. Synthetic test fixtures are development assets only. |
| F093 | Autosave preferences | Verified | Appearance and retention autosave. Profile and session changes use explicit saves and adopt confirmations. |
| F094 | Detect OS region and confirm on first launch | Partial | The browser locale may suggest a region in settings. There is no mandatory OS-region confirmation step during first launch. |
| F095 | Primary country plus additional preferred countries | Verified | Settings and phone tests cover primary and bounded fallback regions without weakening dial safeguards. |
| F096 | International phone format default; customization with warning explaining country codes and compatibility | Verified | International format is default, compact output is configurable, and regional inference retains approval requirements. |
| F097 | Regional date format with override | Partial | Application date display format is configurable. Imported contact dates preserve source syntax during global date-display preference changes. |
| F098 | Intelligent capitalization and customizable exceptions | Verified | Retained built-in casing is tested. Permanent exceptions and learning are deferred. |
| F099 | Permanent spelling/capitalization exceptions | Deferred | Persistent spelling and capitalization exception lists are deferred. |
| F100 | Local dictionary of recognized businesses | Deferred | A persistent business dictionary is deferred. Built-in domain inference is covered in R054. |
| F101 | Offer to remember recurring accepted corrections as explicit rules | Deferred | Learning from recurring accepted corrections is deferred. |
| F102 | Offer permanent exceptions on decline | Deferred | Permanent exceptions from declines are deferred. Session decisions are retained. |
| F103 | Multiple named cleanup profiles | Deferred | Multiple named profiles are deferred. The single Standard profile is covered below. |
| F104 | Standard, Conservative, Aggressive profiles with explanations; none bypass mandatory safeguards | Verified | One Standard profile supports safe configurable modes with enforced floors. Named alternatives are deferred. |
| F105 | Session-specific overrides without changing saved profiles | Verified | Session overrides use independent snapshots and reanalysis without changing the Standard profile. |
| F106 | On rule changes ask whether to apply to current session and rescan affected contacts | Verified | Saving Standard to an existing session requires explicit adoption. Epoch changes invalidate stale review and export approval. |
| F107 | Searchable categorized settings | Verified | Advanced cleanup rule settings can filter by category and search rule IDs or categories. |
| F108 | Reset individual rules, categories or all settings | Partial | Individual, category, Standard, session and display resets are available. A single all-application settings reset is absent. |
| F109 | Export/import preferences and profiles without contact data; custom dictionaries may contain personal data, exclude or explicitly review before export | Verified | Portable app settings omit contact data, originals, decisions and session overrides. Browser exercises export. |
| F110 | Online lookups disabled by default; consent per lookup or session | Deferred | External lookups, consent controls and stored lookup credentials are deferred. |
| F111 | Continue offline, mark lookup unavailable or pending | Verified | Retained local workflows remain offline. There is no service lookup UI or pending lookup status. |
| F112 | Secure local backup directory with optional custom location | Manual | Private vault roots are enforced on POSIX. Windows installed ACL, relocated vault path and backup policy need manual verification. |
| F113 | Default retain backups until manually deleted | Verified | Default indefinite retention and explicit detached deletion are tested. |
| F114 | Browser download behavior with save-location choice where supported | Manual | The browser receives downloadable blobs. Save-location prompts, permission behavior and handling of previous downloads vary by browser and OS. |
| F115 | In-app notifications for important events and errors | Verified | Browser and API tests cover progress, inline alerts and meaningful operation status. |
| F116 | Customize routine confirmations, retain mandatory safeguards | Missing | Routine confirmation preferences are not implemented. Required safety confirmations remain enforced. |
| F117 | Remember theme, table columns, sorting and sidebar state | Verified | Encrypted theme, sidebar, column and sort choices persist; Chromium exercises display persistence. |
| F118 | Notify of available updates; manual installation | Deferred | Update polling and automated update delivery are deferred. Distribution is manual. |
| F119 | Automatically collect predefined non-identifying usage statistics with disclosure and opt-out, no contact data; offline core unaffected | Deferred | External telemetry and analytics collection are deferred and absent. |
| F120 | Storage dashboard with sizes, retention and deletion controls | Verified | Retained basic storage and retention controls are tested. Advanced storage sizes and dashboard are deferred. |
| F121 | Separate confirmed deletion controls for contacts, sessions, backups and settings | Partial | Closed working sessions and detached originals have separate confirmations. Contact removal is through worksheet changes and there is no dedicated settings deletion action. |
| F122 | Basic and advanced settings separated; advanced collapsed by default | Verified | Basic preferences and initially collapsed advanced rule settings are implemented. |

## Cleanup rules

Evidence includes [names](tests/test_name_rules.py), [phone, email and postal fields](tests/test_contact_field_rules.py), [organizations and remaining fields](tests/test_organization_and_remaining_rules.py), [duplicate planning](tests/test_duplicate_rules.py), [merge and modified export](tests/test_milestone4c.py), and [provider migration](tests/test_migration.py).

| ID | Requirement | Status | Evidence or remaining gap |
| --- | --- | --- | --- |
| R001 | Incorrect capitalization | Partial | Names tests cover obvious case and preserve uncertain localised spelling. No general name lexicon. |
| R002 | Unnecessary spacing | Verified | Names tests cover redundant spacing and preservation of meaningful whitespace. |
| R003 | Name prefixes | Partial | Names tests cover explicit titles and existing prefix conflicts. Limited affix vocabulary. |
| R004 | Name suffixes | Partial | Names tests cover explicit suffixes and existing suffix conflicts. Limited affix vocabulary. |
| R005 | Both names in one field | Partial | Names tests cover corroborated splits. Ambiguous names stay for review. |
| R006 | Reversed names | Partial | Names tests cover explicit comma evidence and refusal to guess ordinary name order. |
| R007 | Nicknames within names | Verified | Names tests cover explicit nickname extraction and existing nickname preservation. |
| R008 | Special capitalization | Partial | Names tests cover bounded capitalization proposals. Ambiguous and brand-specific forms stay unchanged. |
| R009 | Missing last name | Verified | Names tests cover mononym and business exemptions. |
| R010 | Unusual characters and emojis | Partial | Names tests cover standalone decorations. Unclear characters are preserved. |
| R011 | Missing country code | Partial | Phone tests cover NANP, region evidence, verified trunk handling and preserved dial semantics. Ambiguity stays for manual review. |
| R012 | Inconsistent formatting | Verified | Phone tests cover configurable international formatting without losing calling codes, digits or extensions. |
| R013 | International dialing prefix | Verified | Phone tests cover recognized dialing prefixes held for review. |
| R014 | Existing international number | Verified | Phone tests verify preservation of existing international codes through formatting. |
| R015 | Incorrect number length | Verified | Phone tests cover bounds and manual review of invalid lengths. |
| R016 | Duplicate phone numbers within one contact | Verified | Phone and repeats tests compare equivalent numbers, extensions and metadata. |
| R017 | Same number with different labels | Partial | Different labels are surfaced for review. Consolidation uses manual editing or pair conflict controls. |
| R018 | Phone extensions | Verified | Phone tests verify preserved digits and extension normalization where supported. |
| R019 | Multiple numbers in one field | Partial | Phone tests cover bounded unambiguous lists. Ambiguous dialing separators are preserved. |
| R020 | Incorrect field placement | Partial | Supported labeled note lines propose separate phone values with original retention. Arbitrary placement is unhandled. |
| R021 | Phone number labels | Verified | Phone tests cover recognized standard label normalization. |
| R022 | Alphabetical phone numbers | Partial | Phone tests cover ASCII vanity conversion, extension preservation and ambiguous dialing semantics. No unsupported keypad inference. |
| R023 | Invalid phone field content | Verified | Phone tests cover invalid fields and non-phone content held for review. |
| R024 | Contacts without phone numbers | Verified | Phone tests verify no missing-phone warning. |
| R025 | Shared phone numbers across contacts | Verified | Phone tests verify shared-number findings without automatic merging. |
| R026 | Leading or trailing spaces | Verified | Email tests cover safe removal of outer spacing and preservation of ambiguous syntax. |
| R027 | Capitalized email domain | Verified | Email and session tests cover domain case correction and explicit approval path. |
| R028 | Capitalized email username | Verified | Email tests cover known consumer local-part casing and approval for custom domains. |
| R029 | Common domain spelling mistakes | Partial | Email tests cover known typo candidates and legitimate alternate domains. No arbitrary domain verification. |
| R030 | Missing @ symbol | Partial | Email tests cover missing delimiters only with corroboration. Ambiguous input stays unchanged. |
| R031 | Missing domain extension | Partial | Email tests cover corroborated extensions and preserve unresolvable addresses. |
| R032 | Internal spaces | Partial | Email tests cover safe surrounding delimiter spacing rather than general whitespace repair. |
| R033 | Duplicate emails within a contact | Verified | Email tests cover equivalence, case and metadata-aware duplicate detection. |
| R034 | Same email with different labels | Partial | Email tests flag different labels. User resolves via editing rather than a field-specific consolidation flow. |
| R035 | Multiple emails in one field | Partial | Email tests cover bounded lists, preserve unsupported delimiters and malformed values. |
| R036 | Email stored in incorrect field | Partial | Explicitly labeled note extraction is implemented and tested. Other contexts are unsupported. |
| R037 | Inconsistent standard email labels | Verified | Email tests verify recognized standard label variants and metadata preservation. |
| R038 | Invalid email field content | Verified | Email tests verify invalid or unsupported syntax goes to manual review. |
| R039 | Shared email across contacts | Verified | Email tests verify shared-address findings preserve aliases and meaningful custom case. |
| R040 | Missing email address | Verified | Email tests verify absent addresses stay unchanged. |
| R041 | Email aliases | Verified | Email and shared-value tests verify complete aliases are preserved. |
| R042 | Recognizable business in personal name field | Verified | Organization tests cover explicit business evidence and preservation of display names. Broad detection deferred. |
| R043 | Business suffix detection | Verified | Organization tests cover supported legal suffix evidence and approval. Broad detection deferred. |
| R044 | Business name split between personal fields | Partial | Organization tests cover bounded split-field cases. Other organization names remain for review. |
| R045 | Personal name and company combined | Partial | Only corroborated combinations are offered. Complex personal/business parsing remains deferred. |
| R046 | Company name in last name field | Partial | Only explicit supported patterns are proposed. Uncertain family fields remain intact. |
| R047 | Duplicate organization information | Partial | Redundant name reduction requires exact corroboration and existing organization. Other combinations stay intact. |
| R048 | Job title stored in name field | Verified | Explicit title cues are tested and require approval. Advanced extraction remains deferred. |
| R049 | Department stored in organization field | Verified | Explicit organization unit patterns are tested. Compound department inference remains deferred. |
| R050 | Inconsistent organization capitalization | Partial | Only clear case patterns are offered. Brand casing and ambiguous variants are preserved. |
| R051 | Organization acronyms | Verified | Organization tests verify acronym preservation. |
| R052 | Inconsistent company names across contacts | Partial | Duplicate tests cover corroborated wording choices within pairs. No broad cross-contact standardization. |
| R053 | Business location included in company name | Partial | Bounded business location review preserves information. Broader recognition is deferred. |
| R054 | Company inferred from email domain | Verified | Organization tests cover local word and acronym proposals, exclusions for public email providers, ambiguity and mandatory approval. |
| R055 | Company information stored in notes | Partial | Explicit note evidence produces a proposal with the note kept. No free-text extraction. |
| R056 | Ambiguous business or personal name | Verified | Organization tests cover ambiguous markers held for review without rewriting names. |
| R057 | Business contact without personal name | Verified | Organization and name tests cover the business-only exemption. |
| R058 | Unnecessary organization spacing | Partial | Outer spacing and corroborated interior spacing are covered. Ambiguous formatting is preserved. |
| R059 | Legal company suffix standardization | Verified | Organization tests cover legal suffix spelling preservation. |
| R060 | Unnecessary spaces | Verified | Postal tests cover safe spacing for retained US and Canadian syntax. |
| R061 | Incorrect capitalization | Verified | Postal tests preserve acronyms, culturally sensitive spellings and ambiguous casing. |
| R062 | Street suffix standardization | Verified | Postal tests cover US/Canadian suffix formatting per preference. |
| R063 | Street direction formatting | Verified | Postal tests cover unambiguous direction formatting and preservation otherwise. |
| R064 | Canadian province abbreviation | Verified | Postal tests cover Canadian province formatting according to preference. |
| R065 | US state abbreviation | Verified | Postal tests cover US state formatting according to preference. |
| R066 | Canadian postal code formatting | Verified | Postal tests cover Canadian postal code normalization with local syntax. |
| R067 | US ZIP code formatting | Verified | Postal and workbook tests cover leading zeros and supported ZIP formats. |
| R068 | Missing country with recognizable address | Verified | Postal tests cover country inference only with consistent local evidence. |
| R069 | Inconsistent country names | Verified | Postal tests cover supported US/Canadian variants. Broad international interpretation is deferred. |
| R070 | Conflicting address information | Verified | Postal tests flag conflicting local evidence. Geographic disambiguation is deferred. |
| R071 | Invalid postal or ZIP code | Verified | Postal tests flag invalid local codes. Consented online verification is deferred. |
| R072 | Entire address stored in one field | Partial | Bounded local parsing and manual review are covered. Only supported complete street forms can be separated. |
| R073 | Apartment or unit information | Partial | Covered local unit proposals preserve the unit. Complex formats are held for review. |
| R074 | Address information in incorrect fields | Partial | Local field repair uses explicit evidence. Geographic candidate selection is deferred. |
| R075 | Address stored in notes | Partial | Only labeled and unambiguous note content is offered, with original retention. |
| R076 | Duplicate addresses within one contact | Verified | Postal tests cover exact equivalent addresses with matching metadata. |
| R077 | Identical addresses with different labels | Partial | Different labels are reported. Consolidation requires manual editing or pair conflict review. |
| R078 | Missing address components | Verified | Postal tests flag missing components without guessing. Online lookup is deferred. |
| R079 | PO boxes and rural addresses | Verified | Postal tests verify non-civic and rural data preservation. |
| R080 | International address conventions | Verified | Postal tests verify preservation of other countries' conventions. |
| R081 | Contact without an address | Verified | Postal tests verify missing addresses produce no required-field cleanup warning. |
| R082 | Inconsistent standard address labels | Verified | Postal tests cover standard address-label normalization. |
| R083 | Shared address across contacts | Verified | Postal tests verify shared addresses alone do not flag or merge a pair. |
| R084 | Completely identical contacts | Verified | Duplicate and merge tests cover exact metadata-aware pairs, explicit confirmation, encrypted provenance and undo. |
| R085 | Same name and phone number | Verified | Duplicate tests cover same-name and direct phone corroboration. |
| R086 | Same name and email address | Verified | Duplicate tests cover same-name and direct email corroboration. |
| R087 | Same name, different contact information | Verified | Duplicate tests cover manual review of same names with conflicting coordinates. |
| R088 | Different names, same mobile number | Verified | Duplicate tests require strong additional evidence for different names sharing a mobile number. |
| R089 | Different names, shared home number | Verified | Duplicate tests keep shared home-number contacts separate. |
| R090 | Nickname match | Verified | Duplicate tests cover the retained explicit nickname and corroborating contact evidence. Advanced matching deferred. |
| R091 | Minor spelling differences | Partial | One bounded spelling difference with independent evidence is covered. Broad name similarity is unverified. |
| R092 | Reversed name fields | Verified | Duplicate tests cover exact structured name reversal with corroboration. |
| R093 | Complementary contact information | Verified | Duplicate tests keep same-name complementary records in manual review. |
| R094 | One contact contains more information | Verified | Merge tests verify retained unique fields and provenance. |
| R095 | Conflicting phone numbers | Verified | Merge tests cover preservation and explicit resolution of competing phone values. |
| R096 | Conflicting addresses | Verified | Merge tests cover competing addresses and keep-both or selection. |
| R097 | Conflicting birthdays | Verified | Merge tests block approval until competing birthdays are resolved. |
| R098 | Different notes | Verified | Merge tests retain distinct notes and metadata. |
| R099 | Different contact photos | Verified | Merge tests verify explicit photo choice, unchanged original and undo. |
| R100 | Duplicate business contacts | Partial | Matching needs supported business markers, complete location and direct phone. Ambiguous branches remain separate. |
| R101 | Different branches of same business | Verified | Duplicate tests keep distinct business locations separate. |
| R102 | Personal and business contact overlap | Verified | Duplicate tests preserve overlapping personal and organization contacts as separate records. |
| R103 | Multiple potential duplicates | Verified | Retained direct pair flow is previewed and recomputed, and transitive chains are blocked. Group merging is deferred. |
| R104 | Conflicting custom fields or labels | Verified | Merge tests expose conflicts and preserve compatible custom, grouped and labeled data. |
| R105 | Previously declined duplicate recommendation | Verified | An encrypted, session-specific decision suppresses rejected or skipped pairs from pending review while their merge evidence matches. Separate filters show those pairs and can return them to pending. Tests verify reopening, stale evidence, undo and protected originals. |
| R106 | Website stored in notes | Partial | Explicit HTTP(S) website note labels can propose extraction with original retention. General notes parsing is unsupported. |
| R107 | Website stored in email field | Partial | Clearly supported URLs can move out of email fields. Grouped or conflicting metadata stays unchanged. |
| R108 | Missing website protocol | Verified | Field tests preserve scheme-less websites. |
| R109 | Duplicate websites | Verified | Repeats tests cover exact eligible URL repeats with matching metadata. |
| R110 | Birthday stored in notes | Deferred | Birth date extraction from notes is deferred. Existing dates are covered by R111–R113. |
| R111 | Birthday without birth year | Verified | Field and VCF tests preserve supported partial birth dates. Named destinations can require explicit exclusion. |
| R112 | Ambiguous date formatting | Partial | Recognized ambiguous date shapes are flagged. There is no dedicated date interpretation chooser. |
| R113 | Invalid calendar dates | Verified | Field tests detect impossible values in supported calendar syntax. |
| R114 | Anniversary stored in notes | Deferred | Anniversary extraction from notes is deferred. |
| R115 | Relationship information in name fields | Deferred | Relationship extraction from name fields is deferred. Originals retain the data. |
| R116 | Relationship information in notes | Deferred | Relationship extraction from notes is deferred. Originals retain the data. |
| R117 | Social media profiles stored in notes | Partial | Labeled HTTP(S) social links can be suggested. Provider-specific social storage is unverified. |
| R118 | Inconsistent standard field labels | Verified | Field tests verify recognized label normalization and preserved custom values. |
| R119 | Meaningful custom field labels | Verified | Field, merge and export tests preserve custom labels and linked metadata. |
| R120 | Missing field labels | Partial | Eligible unlabeled phone fields can be proposed as Mobile. There is no separate preference toggle. |
| R121 | Incorrect field labels | Partial | Explicit standard and linked label conflicts are reviewed. Ambiguous labels need manual correction. |
| R122 | Repeated identical notes | Partial | Exact repeated ungrouped note properties are covered. Repetition within meaningful note text is preserved. |
| R123 | Excessive whitespace in notes | Partial | Conservative whitespace fixes retain paragraphs. No general multiline reflow. |
| R124 | Information stored in unsupported fields | Verified | Backup, working storage and independent export tests cover preservation of unsupported properties. |
| R125 | Empty optional fields | Partial | Only supported empty optional properties can be removed. Intentional empties and protected metadata are kept. |
| R126 | Multiple values in a single-value field | Partial | Selected known singleton and date lists are flagged. Broad field multiplicity inspection is missing. |
| R127 | Display name inconsistent with contact fields | Partial | Display-name proposals rely on definite sources and preserve intentionally different display names. |
| R128 | Inconsistent display name order | Verified | Explicit display-order configuration and limited evidence proposals are tested. |
| R129 | Contact group or category membership | Partial | Original group metadata is preserved. Incompatible named migration profiles block or require explicit exclusion. Provider import retention is unverified. |
| R130 | Contact field ordering | Verified | Original verification and merge tests protect order and preferred-slot metadata. |
| R131 | Completely empty contacts | Partial | Sparse and apparently empty contacts are reported conservatively. No automatic record removal. |
| R132 | Contact with only a phone number | Verified | Field tests flag only-phone records without altering fields. |
| R133 | Contact with only an email address | Verified | Field tests flag only-email records without altering fields. |
| R134 | Contact with only notes | Partial | Only-note records are flagged. Dedicated copy/delete/keep controls are absent. |
| R135 | Placeholder names | Verified | Field tests cover explicit placeholder review without guessing names. |
| R136 | Accidental punctuation | Partial | Selected corroborated punctuation artifacts can be proposed. Ambiguous text stays unchanged. |
| R137 | Invisible characters | Partial | Corroborated controls can be removed in supported contexts. Meaningful invisible characters are preserved. |
| R138 | Corrupted character encoding | Verified | Supported decoding and suspicious encoding detection are tested. Heuristic repair is deferred. |
| R139 | Accented and international characters | Verified | Legacy and Unicode fixtures verify accented and international text preservation. |
| R140 | Malformed vCard record | Verified | Malformed input quarantine, exact recovery and export blocking are verified. Repair is deferred. |
| R141 | Missing vCard version | Verified | Missing-version quarantine and exact recovery are verified. Version guessing is deferred. |
| R142 | Mixed vCard versions | Verified | Mixed versions are flagged and retained or explicitly projected to supported output. Repair is deferred. |
| R143 | Duplicate contact identifiers | Partial | Duplicate provider UIDs are reported or blocked where unsafe. Known local links protect deletion and copying, including Apple group membership. Reference-safe UID replacement still requires more evidence, including links outside the vault. |
| R144 | Missing contact identifiers | Verified | Stable internal IDs are independent of provider UIDs and live through edits, merge undo and reopen. |
| R145 | Missing required display name | Partial | Inspectable contacts can propose or export a corroborated display name. Malformed missing-required records stay quarantined. |
| R146 | Corrupted contact photo | Partial | Known corrupt image headers produce photo-only review. Coverage is limited to recognized formats and damage cases. |
| R147 | Large contact photos | Deferred | Photo compression is deferred. Valid originals remain intact. |
| R148 | Valid embedded contact photos | Verified | Binary and data-URI photo fixtures verify exact retained attachment payloads. |
| R149 | Externally linked contact photos | Verified | Remote references are preserved without fetching in scans and compatible exports. |
| R150 | Missing or outdated modification timestamp | Verified | Working and export preservation tests protect existing revision data. |
| R151 | Outdated contact information | Verified | No stale-value inference rule is active. Preservation is covered by field and export tests. |
| R152 | Suspicious or malformed custom properties | Partial | Suspicious known property and metadata cases are flagged. Opaque extensions remain preserved. |
| R153 | Excessively long contact fields | Partial | Selected long fields are flagged. Original values stay intact. Display and workbook limits remain. |
| R154 | Duplicate single-value properties | Partial | Conflicts in known singleton fields are exposed. General standalone selection needs manual editing. |
| R155 | Unsupported destination properties | Manual | Compatibility reports, gates and approved projections passed synthetic tests. Real provider field retention remains manual. |

## Architecture

Evidence includes [loopback security](tests/test_server.py), [storage and recovery](tests/test_storage.py), [working transactions](tests/test_working.py), [workbooks](tests/test_spreadsheet.py), the [dependency audit](DEPENDENCY_AUDIT.md), and the [benchmark and manual gates](RELEASE_READINESS.md).

| ID | Requirement | Status | Evidence or remaining gap |
| --- | --- | --- | --- |
| A01 | Local web app, separate frontend, API and processing engine | Verified | Local HTTP service, TypeScript frontend and Python processing modules are distinct and tested through the normal workspace. |
| A02 | Python backend, React/TypeScript frontend; FastAPI and Tailwind candidates | Verified | Python and React/TypeScript stack builds on CI. Framework candidates are optional. |
| A03 | Encrypted SQLite database for sessions, preferences, contacts and history | Verified | Pinned SQLCipher stores archives, catalog, settings and transactional history. Ciphertext and rollback tests verify the storage paths. |
| A04 | Independent configurable cleanup rules with individual tests | Verified | Offline rule registry and per-session modes enforce safety floors with focused rule tests. |
| A05 | Independent platform adapters for iCloud, Outlook, Google and generic vCard | Manual | Local generic, Apple, Google, Android and Outlook projections are tested synthetically. Real product and format support requires manual validation. |
| A06 | Preserve raw original records alongside structured editable data | Verified | Original encrypted bytes and independent structured records coexist. Tests cover custom fields, source spans and revisions. |
| A07 | Deterministic local rules initially; optional AI only in future | Verified | Deterministic local rules and proposals are covered through the CLI and GUI. Future AI is outside release scope. |
| A08 | All core features offline | Verified | Core operations use bundled data and local storage. Chromium records no external runtime requests in its scenario. |
| A09 | Bind local server to loopback only; no LAN access | Verified | Server binds IPv4 loopback and tests check exact Host and hostile origins. Installed firewall and LAN checks remain manual. |
| A10 | OS authentication initially with optional application lock; protect local HTTP endpoints with per-launch session secret, strict origin/host validation, CSRF protection and no permissive CORS | Partial | Per-launch token, strict Host/Origin/fetch-site and CSRF checks are tested. Optional app lock and a separate browser reauthentication mechanism are absent. |
| A11 | OS secure key storage (Windows/macOS) and documented key recovery strategy | Manual | Windows Credential Manager and macOS Keychain have native CI coverage. Installed recovery, relocation and Apple Silicon remain manual. |
| A12 | Encrypt internal backups, downloadable exact original VCF after decryption | Verified | Independent encrypted original storage, digest checks and byte-exact downloads are tested. |
| A13 | Minimize temporary files; remove when no longer needed | Verified | Vault staging is encrypted, parser work stays in memory, and only user-requested export files are plaintext. OS recovery limits remain. |
| A14 | Exclude personal data from diagnostic logs | Verified | Local request logs are suppressed and UI errors are value-free. User-controlled downloads, terminal recovery codes, process memory and OS diagnostics remain sensitive. |
| A15 | Validate file types, sizes and structures; never execute input. Bound parser resource use, archive decompression, photo decoding and spreadsheet sizes; avoid fetching external references | Partial | Request, VCF, ZIP/XML and formula bounds are enforced and tested. Heavy parsing is in-process. Worst-case input and provider behavior still require validation. |
| A16 | Support large databases with configurable safety limits and performance tests | Partial | 500, 5,000 and 50,000 synthetic VCF contacts were measured. Limits are fixed, full XLSX is capped and performance is not characterized for lower-spec installed systems. |
| A17 | Background processing within app with progress, cancellation and safe recovery | Partial | Authenticated progress and cooperative cancellation cover import analysis, session opening, a safe-correction pass and verified exports. Cancellation preserves committed originals and blocks delivery before publication. CPU-bound phases still hold the workspace lock, and installed interruption and responsiveness checks remain. |
| A18 | Interchangeable lookup adapters with explicit consent and cost limits | Deferred | External lookup adapters, budgets and consent are deferred. |
| A19 | Secure external credentials; never expose in browser code or logs. Commercial shared secrets cannot be safely embedded in distributed apps | Deferred | There are no external service credentials in the offline application. Release signing credentials will need a separate operator-controlled workflow. |
| A20 | Collect predefined non-identifying analytics events, disclose and offer opt-out; no contact data, filenames, free text, persistent device IDs or identifiable metadata. Validate legal consent obligations before commercial rollout; do not promise anonymity without verifying network/provider handling | Deferred | Analytics and telemetry are deferred and absent. |
| A21 | Verified signed release packages, user-approved installation | Partial | Development installers have verified hashes and native macOS application binaries are ad-hoc signed. Trusted Windows Authenticode and macOS Developer ID and notarization remain release gates. |
| A22 | Standalone Windows and macOS installers bundling runtime and dependencies | Partial | Development installers bundle CPython, the verified native storage build and compiled frontend for Windows x64, Intel macOS and Apple Silicon. Native install and smoke outcomes are tracked in packaging CI. Interactive clean-device acceptance remains manual. |
| A23 | Commercial-compatible licences, inventory including transitive dependencies | Manual | The development packaging workflow emits a per-platform SBOM, runtime notices and a hashed bundle file inventory. Final attribution and production redistribution review remain manual. |
| A24 | Private GitHub repository, versioned releases | Partial | Version history and review PRs exist. The repository is temporarily public by owner direction, and there is no signed distribution release. |
| A25 | Separate development, testing and production builds | Partial | CI builds clearly labeled development installers for synthetic tests. A signed, separately verified production distribution remains outstanding. |
| A26 | Synthetic test data by default; real data only explicitly authorized local testing, never commit contacts | Verified | The automated suite and benchmarks use synthetic fixtures exclusively, and contact file patterns are ignored by Git. |
| A27 | Core independent of future licensing/entitlement module | Verified | Core code has no licensing or entitlement dependency. |
| A28 | Future public website favors browser-local processing where practical; Python backend may need adaptation | Deferred | Future public website and browser-local processing are outside the initial desktop release. |
| A29 | Future iOS prioritizes on-device processing; evaluate porting engine rather than assume Python runs natively | Deferred | Future iOS portability is outside the initial desktop release. |
| A30 | Maintain architecture, setup, rules, API and testing documentation | Verified | Project specifications, usage, tests, dependency audit and the retained coverage register are documented. |
| A31 | Automated dependency vulnerability checks and controlled updates | Verified | Hash-pinned runtime dependencies and CI advisory checks are in place. Native source versions are independently reviewed before release. |
| A32 | Remove application-controlled data when requested; disclose limits from backups, SSDs and OS recovery | Partial | Confirmed working and detached-backup deletion exists with recovery disclosures. Full per-category wipe and OS artifact erasure are unverified or outside app control. |
