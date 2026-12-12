# Contact Manager

Private project for a privacy-focused cross-platform contact cleanup, migration and spreadsheet editing application. Initial target: local web app for Windows and macOS, with future public web and iOS options. Commercial distribution is a future objective; no product name or pricing is finalized.

## Documentation
- AGENTS.md: development instructions
- CLEANUP_RULES.md: 155 selected cleanup rules
- PRODUCT_REQUIREMENTS.md: backup, spreadsheet, workflow and settings requirements
- ARCHITECTURE.md: technical decisions and security
- TESTING.md: acceptance criteria
- ROADMAP.md: development sequencing and dependency candidates
- REQUIREMENTS_COVERAGE.md and RELEASE_READINESS.md: retained requirements, benchmark results and outstanding release gates

## Status
The local CLI uses an encrypted vault for offline VCF processing. The cleanup scan previews findings for names, phones, email, Canadian or US postal addresses, organization data and other contact fields on verified imports. Use synthetic data for development. See the [dependency audit](DEPENDENCY_AUDIT.md) and [progress](PROGRESS.md) for validation and platform limits.

## Set up encrypted storage

Use Python 3.12. Install a C compiler, Make, and Perl. On Windows use a matching Visual Studio Native Tools Command Prompt with Perl available. On macOS use Xcode Command Line Tools. Create and activate a virtual environment, then run:

```sh
python -m pip install --only-binary=:all: --require-hashes -r requirements-storage.txt
python tools/build_sqlcipher.py
```

The build downloads and verifies pinned sources. The CLI requires the resulting SQLCipher 4.21.0 Community build with OpenSSL 3.5.10. The package registry wheel from the milestone 1 feasibility experiment cannot open a contact vault. On this cloud Linux image use `CC=gcc` for the build because its Python distribution was built with Clang and only GCC is present.

## Import, verify, and export a VCF

1. Choose a new vault directory inside your private user profile. In a private terminal, run `python -m contact_manager --vault PATH init`. The CLI generates a random 256-bit recovery code. Save it in a password manager or another protected location separate from the vault, then re-enter the generated code at the hidden prompt to create the vault. This code unlocks all originals and the catalog. Treat it like a password and avoid recording the terminal output.
2. Windows Credential Manager or macOS Keychain stores the confirmed credential. On Linux, enter your saved code when prompted for each operation. On Windows and macOS, use `--recovery` before `init` to skip enrollment, or before a later subcommand to enter your saved code manually.
3. Run `python -m contact_manager --vault PATH import synthetic.vcf`. The command reports a session ID, SHA-256, internal contact IDs and issue codes. It writes and independently reads back an encrypted original before indexing contacts.
4. Use `python -m contact_manager --vault PATH inspect SESSION_ID` to review issues. Export is blocked when any issue affects data integrity. Mixed versions and duplicate provider UIDs require `--accept-warnings` after review.
5. Run `python -m contact_manager --vault PATH backup SESSION_ID --out original.vcf` to recover the verified original bytes, including quarantined input. Without `--out`, the backup uses a timestamped filename in your current directory.
6. Run `python -m contact_manager --vault PATH export SESSION_ID --all --out exported.vcf` for a full, original-version VCF. For a selected export, supply one or more `--contact ID` options. Selected records are exported in source order. Confirm destination import behavior and keep the original backup before using the export in another application.

Backups and exports written to a destination are plaintext VCF. The CLI verifies the staged bytes and refuses to overwrite an existing path. Use a local filesystem that supports hard links. If an export is abruptly interrupted, remove any leftover private `.contact-export-*` directory in the chosen destination after checking its contents.

### Preview cleanup

Run `python -m contact_manager --vault PATH scan SESSION_ID` after importing. The first JSON line identifies the verified snapshot. Each following line contains the internal contact ID, rule ID, affected property positions, confidence, evidence, and review mode. Use `--show-values` in a private terminal to see proposed before and after values or metadata changes. Avoid recording terminal output that contains contact information.

`A` identifies proposals eligible for automatic correction, `P` requires approval, and `M` flags an issue for manual review. The CLI scan previews all three against current working records without changing them. Use `--mode R001=P` to require approval for a more conservative run or `--mode R001=I` to ignore the rule. An override cannot bypass a rule's approval or manual-review requirement. Set `--name-order given-family` or `--name-order family-given` to check for an alternate display order. CLI import and export do not invoke cleanup. The workspace automatically analyzes verified cleanup and combined sessions. Migration-only sessions bypass that analysis.

Phone findings default to international display, such as `+1 306 555 0123`. Choose `--phone-format e164` for a compact base number. Phone URIs retain URI separators, and extension digits are preserved. Set `--phone-region CA` or another supported two-letter region to supply local country evidence. Conflicting evidence requires review.

Postal findings abbreviate regions, street suffixes and directions by default. Set `--region-style full` or `--street-style full` to expand the supported abbreviations. Email and postal checks validate supported syntax offline. They cannot establish delivery, ownership, geography, or a missing postal code.

Duplicate review uses the verified working records. Pair reports have an `other_contact` ID. A proposed pair lists retained property references, both sources when an occurrence is shared, and alternatives requiring resolution. Ambiguous pairs and crowded match keys go to manual review. Findings with `blocked_by` need review and a fresh scan before any later composition. Pair previews and single-contact findings are read-only, and the default report omits field values.

### Recover access

Use `--recovery` with a saved code when the operating system credential is unavailable or the vault has moved. On Windows and macOS, `python -m contact_manager --vault PATH recover-key` verifies the existing catalog before replacing the OS credential. If the catalog is damaged, `list-backups` lists the separate original IDs and `backup` recovers each verified original with the saved code. Copy the complete encrypted vault while the CLI is idle to protect against disk loss. Recovery requires the saved code or the corresponding OS credential.

## Run the graphical workspace

For an installable Windows or macOS development build, see [Installation and graphical recovery](INSTALLATION.md).

Use Python 3.12 and Node.js 24. Build the frontend, then start the loopback server with an existing vault. Use the CLI vault setup instructions above if you need to create one.

```sh
npm --prefix frontend ci --ignore-scripts
npm --prefix frontend run build
python -m contact_manager.server --vault PATH
```

On Windows and macOS the server uses the registered OS credential by default. Use `--recovery` to unlock with a saved recovery code. Linux prompts in the private terminal. Open the private launch URL printed by the server in a browser on the same machine. It contains a per-launch access credential, so keep the link private. Use `--port 0` for a free port. Restart the server to rotate the credential.

Use **New import** to choose a source, intended destination, workflow and vCard file. The workspace shows backup and analysis progress after upload. If you cancel after backup verification, reopen the saved session from the dashboard. A quarantined import offers the exact original download and read-only access to records that could be inspected. Select **Close session** before opening another saved import. The original backup download is plaintext VCF, so choose a private destination.

The contact list searches supported fields and lets you change sorting, filters and column visibility. Use **Add contact** to create a named working contact, then open the editor to add structured fields. **Duplicate contact** creates a new internal ID and omits known provider identifiers and synchronization fields. The copy is blocked when the source contains group membership, URI relationships, unresolved identity links or data that cannot pass verification. **Delete contact** requires confirmation. Keep a contact if another working card references it, including through an Apple group. Undo can reverse these actions, and the verified original remains available.

**Stage changes** validates a draft in the current tab. **Save changes** explicitly saves that exact draft to the encrypted working contact after verifying its revision. Closing or reloading the browser discards unsaved drafts. Original metadata shows protected identifiers, labels, parameters and groups. Grouped values and complex legacy encodings require manual review.

New cleanup and combined imports apply eligible automatic-mode corrections after verifying the backup. The dashboard shows how many were saved. **Run safe corrections** in Cleanup review can run a fresh pass. Ambiguous, overlapping and destructive proposals stay in review. **Undo last action** reverses the latest active changeset, including an entire automatic batch.

Use **Cleanup review** to filter findings by contact, category, rule or decision. Eligible approvals apply one proposal per contact. Bulk approval covers eligible proposals without a separate decision. Open the contact editor to resolve overlaps or unsupported choices. A saved review decision or manual correction advances to the next pending finding in the filtered queue. Reject and skip decisions belong to the session.

Use **Duplicates** to compare two directly corroborated contacts and their resulting properties. Select a survivor, resolve field conflicts and explicitly approve the pair. Use **Reject pair** or **Skip pair** to remove a pair from pending review while the evidence remains the same. The status filter lets you return it to pending. Unique data is retained by default. Unresolved provider identifiers, linked groups and compatibility conflicts can block a merge. Candidates are recomputed from the saved records, with additional direct evidence required when a surviving contact already has merge sources.

Use **Change history** to search and filter changesets, inspect before-and-after records and undo the latest action. **Restore original contact** resets an independent contact. A contact in an active merge requires sequential undo or a confirmed full-session restore so the merged data and identities are handled together. A full restore is also recorded and can be undone.

### Migrate to another contact application

Choose the source, intended destination and **Migration only** to move contacts without running cleanup. After verifying the encrypted backup, the app inspects the actual file, reports its vCard versions and flags linked fields, photos, legacy encoding and conflicting source evidence. Recognised producer markers indicate a likely source family. They can travel with the file and do not identify the original account. Imports require a vCard. Outlook CSV source files and arbitrary CSV mapping are outside the supported workflow.

| Destination | File created by Contact Manager | Manual import route |
| --- | --- | --- |
| Apple Contacts / iCloud | Conservative vCard 3.0 | In Contacts on iCloud.com, select **Import vCard** from the actions menu. Use **Export vCard** on the selected contacts to obtain a source file. [Apple Contacts help](https://support.apple.com/guide/icloud/import-export-and-print-contacts-mmfba748b2/icloud) |
| Google Contacts | Conservative vCard 3.0 | Use **Import → Select file** in Google Contacts. Choose vCard when exporting a source file. [Google Contacts help](https://support.google.com/contacts/answer/151473?hl=en) |
| Android with Google Contacts | Conservative vCard 3.0 | Find **Import from file** in the Google Contacts app and choose the destination account or device. Use **Export to file** to obtain a source vCard. Menus and file support vary in other Android contacts apps. [Google Contacts for Android help](https://support.google.com/contacts/answer/1069522?hl=en) |
| Classic Outlook for Windows | UTF-8 Outlook CSV for multiple contacts, or vCard 3.0 for one contact | Use **File → Open & Export → Import/Export**. Choose **Comma Separated Values** for bulk import or **Import a vCard file** for one contact. Check field mapping and duplicate handling. [Microsoft Outlook help](https://support.microsoft.com/en-us/office/import-contacts-to-outlook-bb796340-b58a-46c1-90c7-b549b8f3c5f8) |
| New Outlook for Windows and Outlook on the web / Outlook.com | UTF-8 Outlook CSV with English field headers | In **People**, open **Manage contacts → Import contacts**. Import the CSV directly to retain leading zeros and international phone prefixes. [Microsoft Outlook help](https://support.microsoft.com/en-us/office/import-contacts-to-outlook-bb796340-b58a-46c1-90c7-b549b8f3c5f8) |
| Outlook for Mac | No destination profile in this release | Check the contact import commands in the installed product and verify its format before choosing the generic export. |
| Generic vCard | Preserve current vCard versions, or choose the conservative vCard 3.0 projection | Review the receiving application's supported vCard versions. Use the preserve option to keep working fields and attachments in their current format. |

Open **Export contacts**, select all active contacts or a nonempty selection, and choose **Preview compatibility**. Download the R155 compatibility report to see all findings and their internal contact IDs and property positions. When necessary, use **Advanced compatibility settings** to propose explicit exclusions for fields the output cannot represent. Review warnings, transformations and exclusions separately before downloading. The Outlook CSV profile maps supported name, contact, organization, address and note fields. Photos, custom labels, unmatched or excess fields and unsupported values remain in the vault. Named profiles block ambiguous group records or duplicate UIDs in the selected output. You can review those records, narrow the selection or choose generic preservation where appropriate.

The app independently reimports the finished output and compares it with the intended projection. It blocks publication on mismatch. Generic vCard checks retain original bytes for unchanged properties and verify edited records. Export choices affect the downloaded file only. The exact archived source remains available through **Download original**. Provider routes have been simulated with synthetic data. Confirm the steps and accepted formats in your installed product. Back up its existing contacts and try a small synthetic import before a full migration to check duplicate handling and field retention.

### Edit in Excel

Open **Excel and CSV** and download a working XLSX for all active contacts or a selection. The Contacts table displays saved values as text and highlights detected issues. The Instructions worksheet explains the recognized headers, protected columns and repeated fields. You can reorder rows and recognized columns. Keep **Contact ID** and the hidden **Row proof** column with each row. Excel may require **Review → Unprotect Sheet** before sorting or rearranging the table. Save the edited file as a plain `.xlsx`.

Choose **Preview workbook changes** and review before-and-after values, additions, cleared cells and deletions. A missing editable column preserves existing values. Deleting a row affects only contacts included in that workbook. The app blocks deletion if a remaining card references the contact, even when that card is outside the workbook selection. Restore the affected row in the workbook to keep it. If the file is stale, keep your edited copy, download the current working workbook and carry over the changes you still intend to make. Apply the entire preview with explicit approval. The app saves one encrypted changeset, reruns cleanup, and allows undo through Change history. Attachments, linked properties and unsupported metadata stay in the vault.

Use the blank template to add contacts to a working session or start a new one. A new session made from the template has a verified vCard backup generated from the approved rows. It has no source vCard attachments or metadata. The app reads plain text and supported cached text results without executing formulas. If a cell is rejected, paste its intended value as text and re-enter any leading zeros lost by the spreadsheet editor.

**Raw original CSV** reports original vCard properties and their uncleaned values. It retains literal formula-like values, so import every column as text or view the file in a text editor. XLSX and CSV exports are plaintext. Use **Download original** for exact vCard bytes.

### Settings, saved sessions, and storage

Open **Settings** to edit the one Standard cleanup profile. New sessions start with a copy of those settings. To apply a Standard change to the current session, select the option to rescan it. Use **Current session overrides** for changes that should stay with one session. The app reanalyzes findings and duplicate candidates as applicable after a settings change. Contact edits still require approval. A workbook from before a session settings change must be downloaded again before reconciliation.

Choose an evidenced default phone region, optional fallback regions, and supported formatting for phones, names and US or Canadian addresses. The app can suggest a region from the device’s browser locale. Confirm it before using it. The review modes always respect the rule’s minimum approval level. Settings can be downloaded as a JSON file and imported into another unlocked vault. The file contains application preferences only.

Appearance, contrast, text size, the sidebar, session date format and contact table preferences are saved in the encrypted catalog. A session’s approved changes, decisions and undo history are also saved as they happen. **Close session** asks before discarding unsaved contact drafts. **Resume last session** reopens the last working session from its verified backup, even after a restart. Unsaved drafts, filters and screen position stay in the browser tab. One graphical workspace can open a vault at a time.

Use **Storage and recovery** to download exact originals or delete a closed working session. Working session deletion discards edits, decisions, settings and history while leaving the encrypted original available. A separate confirmation removes a detached original that no saved session needs. The retention period flags detached backups for manual review according to their original import date. It defaults to retaining all backups. An original from an interrupted import may also appear as detached. Download it to start a new verified import. If the catalog itself is unavailable, use the command-line recovery procedure above.

## Run the tests

Build the frontend first. From the repository root, create a Python virtual environment and activate it (`source .venv/bin/activate` on macOS/Linux or `.venv\Scripts\Activate.ps1` in Windows PowerShell).

```sh
python -m venv .venv
# Activate .venv before the next commands.
python -m pip install --only-binary=:all: --require-hashes -r requirements-storage.txt
python tools/build_sqlcipher.py
python -m unittest discover -s tests -v
```

GitHub Actions runs the build and suite on Linux, Windows and macOS Intel, with package advisory checks on Linux. The SQLCipher negative tests can print expected authentication errors when deliberately opening a file with the wrong key.

With Playwright and Chromium available in the development environment, run the synthetic browser interaction test from the repository root after building the frontend. Set `CONTACT_MANAGER_PYTHON` and `CONTACT_MANAGER_BROWSER` only if you need to select different installed executables.

```sh
node --test tools/workspace_browser.mjs
```


## Initial release scope
[INITIAL_RELEASE_SCOPE.md](INITIAL_RELEASE_SCOPE.md) records the approved 21 deferrals and one included feature. It overrides conflicting baseline requirements for the first release; the full 309 requirements remain as the long-term baseline.
