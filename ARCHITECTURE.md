# Architecture and security
32 approved technical requirements; library choices are candidates until validated.

1. Local web app, separate frontend, API and processing engine.
2. Python backend, React/TypeScript frontend; FastAPI and Tailwind candidates.
3. Encrypted SQLite database for sessions, preferences, contacts and history.
4. Independent configurable cleanup rules with individual tests.
5. Independent platform adapters for iCloud, Outlook, Google and generic vCard.
6. Preserve raw original records alongside structured editable data.
7. Deterministic local rules initially; optional AI only in future.
8. All core features offline.
9. Bind local server to loopback only; no LAN access.
10. OS authentication initially with optional application lock; protect local HTTP endpoints with per-launch session secret, strict origin/host validation, CSRF protection and no permissive CORS.
11. OS secure key storage (Windows/macOS) and documented key recovery strategy.
12. Encrypt internal backups, downloadable exact original VCF after decryption.
13. Minimize temporary files; remove when no longer needed.
14. Exclude personal data from diagnostic logs.
15. Validate file types, sizes and structures; never execute input. Bound parser resource use, archive decompression, photo decoding and spreadsheet sizes; avoid fetching external references.
16. Support large databases with configurable safety limits and performance tests.
17. Background processing within app with progress, cancellation and safe recovery.
18. Interchangeable lookup adapters with explicit consent and cost limits.
19. Secure external credentials; never expose in browser code or logs. Commercial shared secrets cannot be safely embedded in distributed apps.
20. Collect predefined non-identifying analytics events, disclose and offer opt-out; no contact data, filenames, free text, persistent device IDs or identifiable metadata. Validate legal consent obligations before commercial rollout; do not promise anonymity without verifying network/provider handling.
21. Verified signed release packages, user-approved installation.
22. Standalone Windows and macOS installers bundling runtime and dependencies.
23. Commercial-compatible licences, inventory including transitive dependencies.
24. Private GitHub repository, versioned releases.
25. Separate development, testing and production builds.
26. Synthetic test data by default; real data only explicitly authorized local testing, never commit contacts.
27. Core independent of future licensing/entitlement module.
28. Future public website favors browser-local processing where practical; Python backend may need adaptation.
29. Future iOS prioritizes on-device processing; evaluate porting engine rather than assume Python runs natively.
30. Maintain architecture, setup, rules, API and testing documentation.
31. Automated dependency vulnerability checks and controlled updates.
32. Remove application-controlled data when requested; disclose limits from backups, SSDs and OS recovery.

## Implementation guidance (proposed)
Use stable internal contact and property IDs, source record bytes and structured representation with provenance. Preserve property groups, order, parameters, unknown properties, multi-values, encodings, escaping and folded lines. Separate immutable import snapshot from mutable state and export adapters. Use transactional changesets with inverse operations, decision fingerprints and dependency-aware undo. Use verified backup before any processing mutation. Persist session state atomically; test interruption and recovery. Explicitly track intentional deletions versus accidental loss. Validate destination adapters independently from internal parser. Avoid exposing raw contact values in telemetry or error reports. Encrypt database, journals, temporary storage and internal backups as applicable; test key loss and recovery. Exported files are user-controlled plaintext unless user explicitly chooses separate encryption. No cloud uploads except authorized minimum-data lookup and approved analytics events. No commercial infrastructure in initial milestone.

## Open technical decisions
Select and pin compatible dependency versions; test SQLCipher Python bindings, packaging, key lifecycle, backup portability, platform-specific import/export formats, safe spreadsheet field mapping, and future runtime portability. Do not silently downgrade encryption. Outlook variants may not support bulk VCF import/export; verify actual supported workflows. No security guarantees until tested.

## Initial-release precedence
INITIAL_RELEASE_SCOPE.md governs implementation scope. Do not build network analytics, online lookup or updater services initially. Retain offline core, encrypted storage, backup verification, secure local server, and signed release requirements for distributed builds. Other architecture safeguards remain mandatory.
