# Testing and acceptance criteria
See [PROGRESS.md](PROGRESS.md) for executed milestone checks. Use synthetic fixtures and automated tests at each milestone. Every R001–R155 rule must have positive, negative, ambiguity, preservation and configurable-mode cases as relevant. Map each functional and architecture requirement to an acceptance test or documented manual verification. Test approval gates, decline, skip, edits, bulk conflicts, confidence evidence, review queue, search, settings persistence, full undo and reanalysis. Migration-only must never run optional cleanup.

## Mandatory integrity gates
- Verify original backup byte-for-byte via SHA-256 before mutations.
- Account for all added, removed, merged and exported records; compare properties, parameters, labels, photos, notes, custom fields, UID and group membership.
- Unmodified records should round-trip byte-for-byte when compatible; otherwise demonstrate semantic preservation and disclose differences.
- Validate exported VCF by reimport and comparing intended values; avoid relying solely on same parser as proof of external compatibility.
- Milestone 2 independently reimports unmodified records and verifies their original bytes. Future exports that modify contacts must independently verify the intended changes and the preservation of all unaffected properties and metadata before release.
- Milestone 3A tests every active name rule on synthetic cards, including ambiguous evidence, approval modes, and preservation cases. Integration tests require a verified, non-quarantined snapshot before producing findings and compare vault and export bytes after scanning.
- Milestone 3B adds isolated phone, email and postal rule tests, including strict approval escalation, international and ambiguous values, preservation of labels and extensions, and exact shared-value warnings. Integration tests run all batches against one verified import and prove the scan leaves both encrypted files and exported VCF bytes unchanged.
- Milestone 3C tests explicit business markers, conflicting or existing organization data, approval-only offline domain inference, and preservation of names, organization units, labels, dates, photos, notes and custom metadata. The combined scan test exercises the CLI and verifies the original, encrypted archive, catalog and independently reimported export.
- Milestone 3D tests direct pair evidence, shared households, distinct branches, metadata and conflict preservation, bounded candidate growth, overlapping rules, stale decisions and read-only CLI output. The combined duplicate regression compares the encrypted files and independently verified export. Run `python -m tools.benchmark_duplicates` for the synthetic detection and preview benchmarks.
- Test vCard 2.1, 3.0, 4.0, mixed versions, malformed records, UTF-8 and legacy encodings, line folding, escape sequences, duplicate UIDs, unknown properties, partial dates, binary photos and repeated fields.
- Excel round-trip: preserve original-only data; text identifiers, row/column rearrangement, custom labels, added and deleted rows, cleared cells, missing columns, changed IDs, stale workbooks, formulas with absent cache, standalone mapping, selected export scope and consolidated approval. Raw CSV export should reflect original field values and document formula-injection risk.
- Crash/failure: disk full, interruption during scan/import/export, corrupt session, lost key, backup checksum mismatch; no silent loss. Test transactional recovery.

## Platform and performance
Actual imports/exports with iCloud/Apple Contacts, Outlook variants, Google Contacts and generic vCard 2.1/3.0/4.0. Use synthetic accounts or explicitly authorized local data. Record unsupported properties and platform limits; no compatibility claims before testing. Test Windows and macOS installations, browser support, keyboard and accessible contrast. Benchmark 10, 100, 500, 2500, 10000 and 50000 contacts; measure time/memory and set targets from results. Test large photos and duplicates worst case; responsiveness, cancellation and recovery.

## Security
Offline core; loopback isolation and hostile webpage requests; authentication/session secret, origin/host/CSRF checks; encrypted database/journals/backups and key recovery; no personal data in diagnostic logs or telemetry; consented minimized lookup; malicious input rejection without code execution; safe HTML rendering and export; signed updates; dependency scan; deletion behavior and limitations.

## Release gates
All mandatory tests pass; no known critical vulnerabilities or unintended data-loss defects; both OS installers verified; real platform migration tests; backup, recovery, undo verified; dependency licences reviewed; user and technical docs completed. Record evidence and unresolved limitations. Block unsafe releases.

## Initial-release acceptance overlay
Apply INITIAL_RELEASE_SCOPE.md before creating tests or release gates. Test retained and simplified behavior, negative gates preventing deferred functionality, and all mandatory data integrity/security safeguards. Record full deferred requirements as deferred, not implemented. Do not require tests of unimplemented advanced functionality to pass for this scoped release; retain them as future acceptance criteria. Verify no external analytics, lookup or updater calls. Test stale workbook rejection, single active session, sequential undo and safe pairwise merging.
