# Progress
Planning baseline: 155 cleanup rules + 122 functional requirements + 32 technical requirements = 309. Testing criteria and safeguards additional. Documentation-only initial state. No app code, dependency audit, platform tests or security tests completed. Next: milestone 1 foundation. Track requirement IDs, milestone status, test evidence, decisions, blockers and known limitations here. Do not mark requirements implemented based solely on documentation.

## Approved scope revision (2026-12-09)
21 optimization items deferred/simplified, R054 domain inference included, none deleted. INITIAL_RELEASE_SCOPE.md records the binding initial-release overrides. No application code or tests completed. Next: milestone 1 only. Estimate 30–55 hours for streamlined initial application including testing and iteration; validate after foundation and parser feasibility work.

## Milestone 1 foundation (2026-12-09)

### Completed

- Built a React/TypeScript status page and a Python standard-library server. The server binds to IPv4 loopback, validates the exact Host and browser Origin and Fetch Metadata when supplied, and issues a new in-memory session secret at every launch. The read-only status API requires the secret in a custom header. The server serves only explicit routes, sets a restrictive Content Security Policy, and emits no request logs. These are foundation checks for architecture 1, 2, 8–10, 14 and 25. The local bootstrap page can be read by another process able to connect to loopback, so the session header is a browser-origin safeguard. The foundation does not establish isolation between local processes or OS users.
- Added Linux, Windows and macOS CI, locked dependencies, synthetic fixtures and ignore rules for contact files, databases and sidecars, secrets, backups and build outputs. Repository setup uses Python 3.12 and Node.js 24. See [README.md](README.md) for commands and [DEPENDENCY_AUDIT.md](DEPENDENCY_AUDIT.md) for source and license findings (architecture 23, 26, 30 and 31).
- Evaluated vObject on synthetic mixed vCard 2.1, 3.0 and 4.0 input. The tested values retained duplicate UIDs, grouped labels, repeated numbers and parameters, custom properties, folded and escaped notes, categories, binary photo bytes, a partial birth date and a group member URI. vObject decoded a legacy quoted-printable name, then omitted the encoding parameter and wrote literal text while retaining the legacy charset label. The serializer changed property order and synthesized a version for a versionless card. Open records and invalid property lines were rejected in the tested cases. Keep the original file bytes authoritative and consider parsing for a structured view. A bounded, byte-aware parser for record boundaries and untouched-property preservation remains an engineering decision (architecture 6 and 15, F001, F004, F012, F017, R119, R124, R129–R130, R138–R144, R148–R149 and R152).
- Evaluated the Linux wheel for `sqlcipher3` using SQLCipher 4.20.0 Community. A keyed BLOB round trip reproduced the original synthetic VCF bytes and SHA-256 digest. Standard SQLite, unkeyed SQLCipher and wrong keys failed to read the encrypted database. The committed WAL and active rollback journal contained no tested plaintext marker, rollback returned the original fixture, and an encrypted backup reopened with its own key. These are feasibility results for architecture 3, 11–13 and F021. The spike uses ephemeral random keys, temporary files and in-memory SQLite temp storage. OS key storage, recovery, standalone packaging and production crash recovery remain open.

### Scope and decisions

- The initial-release overlay takes precedence over baseline wording. Retained behavior for later authorized milestones includes local R054 suggestions with approval, sequential undo, one active session, stale workbook rejection, recognized headers and a blank template, and preservation-first handling of malformed records. Online lookup, telemetry, updater, heuristic malformed/encoding repair, advanced undo and spreadsheet reconciliation, and the other deferred portions remain deferred. The foundation contains no import, cleanup, export, spreadsheet tools, or persistent contact storage.
- Standard-library HTTP and unittest were sufficient for the local status page and isolated checks. The fixture results support keeping immutable originals separate from structured views. Per-version edit and export behavior still needs independent validation, including choices for ambiguous legacy encodings and invalid boundaries before allowing any edits.
- The tested wheel reported embedded OpenSSL 3.6.0, which is listed in CVE-2025-15467. Treat this wheel as a synthetic-test dependency. A maintained, patched build and platform dependency inventory are required before adopting SQLCipher for real contact data. [Dependency audit](DEPENDENCY_AUDIT.md)

### Validation

| Check | Observed result |
| --- | --- |
| Frozen dependency installation on Linux x86-64 | `npm ci --ignore-scripts` and hash-checked wheel-only pip installation passed. |
| Frontend | TypeScript and esbuild production-mode build passed. Headless Chromium 156 rendered the React page and confirmed “Local server connected” from the authenticated API. |
| Python suite | 19 passed on CPython 3.12.14. Eight cover the actual HTTP server, seven cover VCF behavior and four cover SQLCipher. Wrong-key authentication errors in the SQLCipher output are expected. |
| Registry advisory scans | npm audit and pip-audit returned zero package advisories. Native crypto version review found the OpenSSL issue above. |
| Windows/macOS and external formats | CI matrix configured. Platform jobs, standalone installers, OS key stores and real provider imports/exports have not been verified in this workspace. |

GitHub Actions run 48353040286 stopped before scheduling jobs because YAML parsed the trailing colon in `--only-binary=:all:` as a mapping delimiter. The workflow now uses a block scalar for that command. The matrix, wheel-only and hash checks, and test and audit commands are preserved.

In pull request run 48406852749, Linux and Windows passed. GitHub cancelled the macOS ARM64 job before assigning a runner and reported a capacity constraint. The macOS CI job now targets the standard macOS 26 Intel runner with the same build and tests. Apple Silicon still requires platform validation.

### Recommended next steps

1. Review milestone 1 and verify the Windows and macOS CI jobs. Review the chosen Python and frontend dependencies and the SQLCipher/OpenSSL finding.
2. After owner approval for milestone 2, select and verify a patched SQLCipher build, define OS-backed key storage and recovery, and prototype encrypted import with a verified immutable backup. Expand the synthetic corpus and use independent validation of destination format handling before enabling edits or export.

## Milestone 2 VCF processing (2026-12-09)

- Added a local CLI for encrypted import, inspection, exact original recovery, and reviewed generic VCF export. The browser continues to provide the status page. Contact values and keys stay out of the browser and diagnostic output. No cleanup rules, provider converters, spreadsheet features, or contact editing are included.
- Each import writes an independent SQLCipher original, closes and reopens it, and checks the stored bytes and SHA-256 before transactionally indexing the working session. Working coordinates and checksum are rechecked on every export. IDs are stable per snapshot, derived from an internal random session UUID and record ordinal. Duplicate or absent provider UIDs remain in the source and cannot merge or renumber contacts (F001–F004, F012, F017, F021, F023, architecture 3, 6, 11–15 and R143–R144).
- Retained exact original bytes, including line endings, BOM, unknown properties, parameter syntax, grouped properties, URI references and photo payloads. Unchanged full export is byte-for-byte. Selected export copies original spans in source order. Independent vObject reimport compares counts, versions and grouped property inventory. Exact byte verification preserves values that vObject normalizes or treats as opaque (F015–F017, R119, R124, R129–R130 and R148–R152).
- Parsing is bounded to 64 MiB, 50,000 cards, one million physical lines and 4 MiB per logical or physical line. Unsupported encodings, malformed records and invalid binary encodings block export while the original remains recoverable. Explicit supported legacy charsets and quoted-printable are decoded for inspection. Mixed versions and duplicate UIDs warn. No heuristic repair or remote photo fetch runs (R138–R142, R146–R149 and architecture 15–16).
- Added an audited source build with SQLCipher Community 4.21.0 and OpenSSL 3.5.10. The CLI rejects the earlier vulnerable wheel. Windows and macOS explicitly use their native credential stores. Linux uses hidden interactive recovery-code entry. Separately retained encrypted originals are accessible with the correct recovery code when the catalog is lost. Refer to the [dependency audit](DEPENDENCY_AUDIT.md) and [recovery instructions](README.md).
- Linux x86-64 validation verified the rebuilt crypto provider, exact original/export bytes, selected export, malformed and ambiguous input blocking, wrong-key rejection, encrypted journal/WAL checks, interrupted catalog transactions, simulated disk-full recovery, checksum mismatches and the CLI file workflow. The OS credential test requires Windows or an isolated macOS Keychain. Cross-platform results are tracked on the review pull request.

Remaining limits include provider import acceptance, Apple Silicon runner availability, signed installers, extended performance benchmarks, and power-loss guarantees on all destination filesystems. The independent reimport gate refuses output when vObject cannot reliably read it. After owner review, resolve any remaining platform limitations before beginning Milestone 3.
