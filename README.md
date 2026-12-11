# Contact Manager

Private project for a privacy-focused cross-platform contact cleanup, migration and spreadsheet editing application. Initial target: local web app for Windows and macOS, with future public web and iOS options. Commercial distribution is a future objective; no product name or pricing is finalized.

## Documentation
- AGENTS.md: development instructions
- CLEANUP_RULES.md: 155 selected cleanup rules
- PRODUCT_REQUIREMENTS.md: backup, spreadsheet, workflow and settings requirements
- ARCHITECTURE.md: technical decisions and security
- TESTING.md: acceptance criteria
- ROADMAP.md: development sequencing and dependency candidates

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

`A` identifies proposals eligible for automatic correction, `P` requires approval, and `M` flags an issue for manual review. In this batch the scan previews all three without changing the vault or export. Use `--mode R001=P` to require approval for a more conservative run or `--mode R001=I` to ignore the rule. An override cannot bypass a rule's approval or manual-review requirement. Set `--name-order given-family` or `--name-order family-given` to check for an alternate display order. Import and export do not invoke cleanup, so migration-only use needs no scan.

Phone findings default to international display, such as `+1 306 555 0123`. Choose `--phone-format e164` for a compact base number. Phone URIs retain URI separators, and extension digits are preserved. Set `--phone-region CA` or another supported two-letter region to supply local country evidence. Conflicting evidence requires review.

Postal findings abbreviate regions, street suffixes and directions by default. Set `--region-style full` or `--street-style full` to expand the supported abbreviations. Email and postal checks validate supported syntax offline. They cannot establish delivery, ownership, geography, or a missing postal code.

Duplicate review uses original, verified records. Pair reports have an `other_contact` ID. A proposed pair lists retained property references, both sources when an occurrence is shared, and alternatives requiring resolution. Ambiguous pairs and crowded match keys go to manual review. Findings with `blocked_by` need review and a fresh scan before any later composition. Pair previews and single-contact findings are read-only, and the default report omits field values.

### Recover access

Use `--recovery` with a saved code when the operating system credential is unavailable or the vault has moved. On Windows and macOS, `python -m contact_manager --vault PATH recover-key` verifies the existing catalog before replacing the OS credential. If the catalog is damaged, `list-backups` lists the separate original IDs and `backup` recovers each verified original with the saved code. Copy the complete encrypted vault while the CLI is idle to protect against disk loss. Recovery requires the saved code or the corresponding OS credential.

## Run the foundation

Use Python 3.12 and Node.js 24. From the repository root:

```sh
cd frontend
npm ci --ignore-scripts
npm run build
cd ..
python -m contact_manager.server
```

Open the address printed by the server in a browser on the same machine. Use the numeric loopback address exactly as printed. The page displays “Local server connected” when the browser successfully calls the authenticated status API. Use `--port 0` to pick a free port or pass a specific port with `--port`.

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

## Initial release scope
[INITIAL_RELEASE_SCOPE.md](INITIAL_RELEASE_SCOPE.md) records the approved 21 deferrals and one included feature. It overrides conflicting baseline requirements for the first release; the full 309 requirements remain as the long-term baseline.
