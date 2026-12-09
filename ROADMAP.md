# Roadmap
Build in milestones; don't implement all 309 requirements in one task. Scope and priority proposed by assistant; product owner may revise.
1. Foundation: repository structure, local server, basic UI, dependency and encryption feasibility spikes, test harness, synthetic fixtures, CI on Windows/macOS. No real contacts.
2. Core processing: import/backup/raw preservation, stable IDs, lossless round-trip validation, export; gate before cleanup.
3. Cleanup engine: implement rules in category batches, deterministic evidence, tests and configurable modes.
4. Contact management: editor, approval/manual queues, duplicate review, undo/history.
5. Excel/CSV: full round-trip, mapping, snapshots, approval, raw export.
6. Settings and session management: profiles, preferences, dictionaries, recovery, storage controls.
7. Migration: platform adapters, compatibility warnings, migration-only and optional lookup adapters.
8. Packaging/release: encrypted persistence and full security verification, signed installers, platform tests, performance, documentation. Encryption and safety are required from first real-data use, not postponed to packaging.
9. Future commercial expansion: licensing/payment, public website, iOS, optional AI. Validate demand before spending on commercial infrastructure.

## Dependencies and references (preliminary, not audited)
- https://github.com/py-vobject/vobject — parser candidate; verify supported vCard versions and preservation, licence and maintenance.
- https://github.com/daviddrysdale/python-phonenumbers — local phone metadata/formatting.
- https://github.com/rapidfuzz/RapidFuzz — similarity matching, not merge decision.
- https://openpyxl.readthedocs.io/ — XLSX.
- https://github.com/sqlcipher/sqlcipher — encrypted SQLite candidate; verify community licensing, Python bindings and packaging.
- https://github.com/SysAdminDoc/OrganizeContacts — Windows C# reference, not app foundation.
- https://github.com/nesiler/vcard-editor — Python reference for selective reuse after audit.
- https://github.com/brookite/pyvcard — secondary parser candidate, verify maturity.
- https://github.com/wdbm/CardFile2 — GPL reference only; do not incorporate code without licensing review.
- https://github.com/soplinger/cardindex — no confirmed reuse licence; do not copy.
Use standard Python libraries for CSV, checksums and safe file operations as appropriate. Candidate tools: FastAPI, React, TypeScript, Tailwind, pytest, Playwright. Audit actual licences, pinned versions, dependencies, vulnerabilities and source/tests before reuse; preserve notices. No source audit or benchmark completed yet.

## Competitor research leads
vCard Editor (vcardeditor.com), Contacts Optimizer (MOBILedit), Contacts Toolkit, Contaxo, ContactKeeper. Prior research was preliminary; independently verify features and pricing before commercial decisions. Proposed differentiation: guided complete cleanup, reversible changes, local privacy and lossless spreadsheet workflow.

## Approved scope revision
INITIAL_RELEASE_SCOPE.md is authoritative for initial milestone deliverables. Implement only retained or simplified behavior, not all 155 full rules in milestone 3. Defer external lookups, telemetry, updater, advanced mapping and reconciliation, advanced profiles/dictionaries and other listed features. Planning estimate for streamlined initial application: 30–55 hours including testing/iteration; not measured Codex runtime or guaranteed credits. Future deferred features require approval.
