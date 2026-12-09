# Approved initial-release scope — 2026-12-09

Authoritative release overlay: the owner selected 21 DEFER, 1 INCLUDE, 0 DELETE in the 22-item optimization review. All 309 baseline requirements (155 R, 122 F, 32 architecture) remain documented for future development. This file supersedes conflicting baseline behavior for initial release, including tests and milestones. Do not implement deferred portions, build their UI, enable their network services, or spend time designing unnecessary infrastructure. Unaffected requirements remain in scope, subject to milestone approval. No deferral weakens mandatory integrity, backup, encryption, offline operation, recovery, compatibility warnings or export validation.

| Decision | Baseline references | Initial behavior; remainder deferred |
|---|---|---|
| 1 DEFER learning/dictionaries | F098–F102, F109 | Retain intelligent built-in capitalization and session decisions; no permanent user dictionaries, learning or permanent exceptions. Export settings without contact data. |
| 2 DEFER profiles | F103–F105, F109 | One customizable standard profile; session overrides retained, no multiple named or built-in alternative profiles. |
| 3 DEFER online verification | R071,R078,F022,F110–F111, architecture 18–19 | Local validation; incomplete or invalid postal/business addresses manual review. No online lookup calls, credentials, history or consent UI until feature authorized. |
| 4 DEFER analytics | F119, architecture 20 | No external analytics/telemetry; retain privacy-safe local diagnostics. |
| 5 DEFER advanced undo | F008,F064,F084,R084 | Sequential undo, original contact restoration, full-session restoration, complete history. Preserve atomicity and dependencies; restoration must not silently duplicate or lose merged records. No arbitrary historical/bulk undo engine. |
| 6 DEFER stale workbook reconciliation | F054,F050 | Detect outdated snapshot, reject safely, require fresh export; preserve current state and user's edited workbook. |
| 7 DEFER standalone mapping | F047,F052,F053 | Accept app-generated XLSX and blank template; recognized headers and reordered columns supported. Flag unrecognized/renamed columns; require correction rather than generalized mapper. CSV raw export retained; arbitrary CSV import deferred. |
| 8 DEFER updates | F118, architecture 21–22 | Manual release distribution/installation, no update polling or installation engine. Retain release signing/verification and standalone installers for distribution. |
| 9 DEFER concurrent session switching | F006–F007,F057 | Multiple independently saved sessions, one active at a time; save/close before opening another. Resume preserved. |
| 10 DEFER advanced storage dashboard | F120–F121,F003,F112–F113 | Basic confirmed session/backup deletion, secure storage and configurable retention; no detailed usage dashboard. Retain safe deletion and data recovery disclosures. |
| 11 DEFER advanced business detection | R042–R046,R052–R053,R056 | Simple explicit suffix/keyword patterns only; suggest changes requiring approval; flag uncertainty. No broad business classifier. |
| 12 INCLUDE domain inference | R054 | Local deterministic inference using known domains or clearly recognizable domain tokens; exclude generic providers; explain uncertainty, request approval, never silently overwrite organization. No external lookup or AI. |
| 13 DEFER relationship extraction | R115–R116 | Preserve existing relationships and text, no extraction. |
| 14 DEFER birthday/anniversary extraction | R110,R114 | Preserve dates and validate existing date fields; no extraction from notes. |
| 15 DEFER encoding repair | R138 | Detect suspicious corrupted text, flag manual review, preserve originals; still decode supported encodings correctly. |
| 16 DEFER malformed record repair | R140–R141, R142 where repair needed | Detect/report malformed records and missing versions; preserve originals, block unsafe exports. Valid mixed versions remain supported where feasible, with compatibility warnings. No heuristic repair engine. |
| 17 DEFER advanced international address interpretation | R060–R074,R075,R078–R080 | US/Canadian formatting and unambiguous local parsing initially; preserve other countries' address fields and conventions. International phone support unaffected. |
| 18 DEFER geographic disambiguation | R070,R074 | Flag ambiguous city/region combinations; no geographic candidate database or selection interface. |
| 19 DEFER photo compression | R147 | Preserve valid photo bytes; R146 corrupted-photo detection and approved photo-only removal retained. |
| 20 DEFER advanced nickname matching | R090 | Use basic name similarity and phone/email evidence, no nickname dictionary. Preserve existing nickname fields and R007 explicit nickname extraction. |
| 21 DEFER multi-contact grouping | R103,F081 | Pairwise duplicate review with live merge preview and unique-data preservation; recompute candidates after each merge, no transitive weak-match merges. |
| 22 DEFER advanced title/department extraction | R048–R049 | Basic clear patterns only, approval required; flag uncertain cases. |

## Acceptance and sequencing
Test initial behavior and negative gates for all deferred features; record deferred full behavior as not implemented, not failed or passed. Baseline release criteria apply to retained scope; do not claim complete 309-requirement implementation. No external analytics, lookup or updater network calls in initial release. Mandatory local protection from first real-data use. Preserve all unsupported fields and do not automatically modify ambiguous data. Initial roadmap remains sequential with owner approval before subsequent milestones. Estimates are planning judgments only: approximately 30–55 hours for streamlined initial application including testing and iteration, not a guaranteed Codex runtime or credit forecast. Actual effort depends on parser and encryption feasibility, platform compatibility and testing. Future deferred work requires explicit owner approval.
