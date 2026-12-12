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
- Retained exact original bytes, including line endings, BOM, unknown properties, parameter syntax, grouped properties, URI references and photo payloads. Full export requires `--all` and is byte-for-byte. Selected export requires at least one contact and copies original spans in source order. Independent vObject reimport compares counts, versions and grouped property inventory for unmodified records, and exact byte verification covers their property values. For future modified-contact exports, independently verify intended changes and preservation of unaffected properties and metadata (F015–F017, R119, R124, R129–R130 and R148–R152).
- Parsing is bounded to 64 MiB, 50,000 cards, one million physical lines and 4 MiB per logical or physical line. Unsupported encodings, malformed records and invalid binary encodings block export while the original remains recoverable. Explicit supported legacy charsets and quoted-printable are decoded for inspection. Mixed versions and duplicate UIDs warn. No heuristic repair or remote photo fetch runs (R138–R142, R146–R149 and architecture 15–16).
- Added an audited source build with SQLCipher Community 4.21.0 and OpenSSL 3.5.10. The CLI rejects the earlier vulnerable wheel. Vault initialization generates a cryptographically random 256-bit key and requires the user to save and confirm its recovery code before writing the vault. Windows and macOS explicitly use their native credential stores. Linux uses hidden interactive recovery-code entry. Existing saved codes still unlock their vaults and separately retained originals. Refer to the [dependency audit](DEPENDENCY_AUDIT.md) and [recovery instructions](README.md).
- Linux x86-64 validation verified the rebuilt crypto provider, exact original/export bytes, selected export, malformed and ambiguous input blocking, wrong-key rejection, encrypted journal/WAL checks, interrupted catalog transactions, simulated disk-full recovery, checksum mismatches and the CLI file workflow. [Milestone 2 CI run 48435764937](https://github.com/scottwagner3/Contact-Manager/actions/runs/48435764937) passed on Linux x86-64, Windows and macOS 26 Intel, including the native credential checks on Windows and macOS. Apple Silicon and provider interoperability remain outstanding validation requirements.
- Measured synthetic import and verified export on the Linux development machine. At 10, 100, 500, 2,500, 10,000 and 50,000 simple cards, import took 0.01, 0.02, 0.03, 0.12, 0.45 and 2.91 seconds. Export took 0.03, 0.01, 0.05, 0.27, 1.13 and 7.22 seconds. These runs used simple records without large photos. They do not represent memory or worst-case performance.
- The initial dependency scan flagged the build-only setuptools pin. Upgraded to 84.2.1 and reran the Python and npm advisories with no reported vulnerabilities.

Remaining limits include provider import acceptance, Apple Silicon runner availability, signed installers, extended performance benchmarks, and power-loss guarantees on all destination filesystems. The independent reimport gate refuses output when vObject cannot reliably read it. After owner review, resolve any remaining platform limitations before beginning Milestone 3.

## Milestone 3A name cleanup

Batch 3A adds the reusable `Rule`, `Engine`, `Finding`, and evidence/change contracts (architecture 4, 6–8, F061–F062, F067, F072, F074 and the retained built-in part of F098). Rules consume original parsed cards and identify affected properties by original position. Findings are reproducible and carry an effective mode, confidence and source evidence. Per-scan overrides can require more review or ignore a rule. They cannot bypass approval. There are no new dependencies or vault schema changes.

| Rules | Behavior covered |
| --- | --- |
| R001–R002 | Conservative casing on simple structured names and ASCII spacing. Contradictory casing is flagged for review. Declared non-English casing, special spelling, escaped whitespace and Unicode layout are protected. |
| R003–R007 | Approval proposals for recognized affixes in structured names, two-word splits, reversal supported by a comma-marked display, and explicit nicknames. Existing destinations, conflicting annotations, and uncertain parsing trigger review. |
| R008–R010 | Approval for supported Mc, O-apostrophe and corroborated particle casing. Manual review for missing structured family evidence, with mononym and business exemptions. Approval to remove standalone decorations or emoji. |
| R127–R128 | Approval to align display text with structured names. Reordering requires an explicit display preference and matching name components. |
| R135–R137 | Manual review for explicit placeholders. Propose safe corrections for repeated trailing punctuation or a leading embedded BOM only when removal exactly matches the structured display. |
| R139, R145 | Preserve accented and international characters. Offer a display value from clear name or organization evidence on inspectable cards. Missing required fields in malformed cards remain quarantined. |

The `scan` command reuses encrypted vault inspection and checksum verification. A blocking VCF issue prevents the scan. Default evidence omits raw values, and showing before and after values requires a private terminal. Scans are read-only, including findings eligible for automatic correction. Application, persisted decisions, undo and modified-contact export validation remain separate from the preview. Import and export do not call the cleanup engine. Phone, email, address, business, remaining field and duplicate rules stay with later approved batches.

Linux x86-64 ran 59 tests with 58 passed and the native credential-store test skipped on that platform. New tests exercise every active rule, approval and ambiguity gates, Unicode preservation, deterministic report output, and quarantine and checksum failures. Integration tests compare the encrypted catalog, archive and independently verified export before and after scanning. The review PR records cross-platform CI. Apple Silicon and provider interoperability remain outstanding.

## Milestone 3B phone, email and postal cleanup

Extended the existing read-only scan and rule engine (architecture 4, 6–8, 14 and F061–F062, F067, F072, F074, F095–F096). Prepared rule inputs are reused within each scan. Exact shared-value checks produce review findings only. Proposals can refer to field removal, label metadata and a choice that still needs approval. They remain separate from the encrypted catalog, original VCF, backups and export. No schema change, write path, remote lookup or provider-specific logic was added.

| Retained rules | Implemented behavior and boundaries |
| --- | --- |
| R011–R015, R018 | Bundled numbering metadata permits an automatic candidate for a valid geographic NANP area code without conflicting evidence. Other evidenced country-code proposals require approval. Unresolved cases and dialing prefixes go to review. Default international formatting keeps the calling code, digits and extension. URI-backed values retain URI syntax. A formatting candidate is withheld when the parser would discard digits. |
| R016–R017, R019–R025, phone portion of R120 | Within-card duplicates require an equivalent number, extension and matching metadata. Different labels require a decision. Approval gates apply to multiple values, labeled note extraction and vanity conversion. Invalid text and exact shared phones are review findings. Standard labels normalize locally, and the Mobile default is disclosed as a preference. Empty phone fields are preserved. |
| R026–R041 | Syntax-only checks preserve plus aliases and restrict automatic local-part casing to known consumer providers. Potentially valid provider variants and corroborated custom typos require approval. Missing delimiters need evidence. Exact duplicate and shared-value comparisons preserve custom-domain local-part case, aliases and metadata. Unsupported or ambiguous syntax goes to review. |
| R060–R075 | Canadian/US formatting covers supported civic suffixes, terminal directions, province/state aliases, postal syntax, and leading ZIP zeros. R061 sends uncertain street or locality capitalization to review. Country inference needs matching region and postal evidence. Local syntax and Canadian first-letter/province checks surface conflicts. Only an explicitly delimited civic address or a clearly swapped province/state and postal pair can be reorganized automatically. Unit moves and labeled note extraction require approval. No address repair, missing-code lookup or city disambiguation service is used. |
| R076–R083 | Duplicate local civic addresses require equivalent structured values and matching metadata. Different labels need a decision. Missing components go to manual review. PO boxes, rural, foreign, and empty addresses are preserved. Shared addresses alone do not flag a contact. |

Ignored preservation rules R014, R024, R040–R041, R079–R081 and R083 are covered through the surrounding rules and their tests. Attachment metadata, grouped fields, aliases, alternate domains, and unresolved values are preserved. The initial-release overlays for R071/R078 and R060–R080 govern local validation. Exact shared phone/email warnings are included without contact similarity, merge proposals, business classification or field interactions from later batches. Scan preferences are per invocation. See the [dependency audit](DEPENDENCY_AUDIT.md) for the hash-pinned `phonenumbers` review.

The local Python suite ran 80 tests. 79 passed and the platform-native credential-store test was skipped on Linux. New synthetic tests cover the individual rule IDs, international numbers, conflicting region evidence, ambiguous postal/email cases, preserved metadata, and the existing name rules. The combined scan test verifies encrypted catalog and backup bytes, exact VCF export, and default output privacy. The pinned Python advisory check passed. The review PR tracks cross-platform CI. Apple Silicon, actual postal deliverability and provider interoperability remain outside this validation.

### Independent review follow-up for PR #4

- R011 now checks the exact national digits and carrier metadata before recommending a country code. A recognized trunk prefix can be removed only when the remaining digits and the numbering plan's national display both agree. International output preserves the full extension syntax. R022 maps only vanity letters to digits and verifies the resulting number and any explicit extension. Carrier or text-relay prefixes, unsupported URI controls, and ambiguous extension syntax go to manual review.
- R061 treats uniform casing as insufficient evidence to change a street or locality name. It preserves acronyms, distinctive capitalization, and localized spelling. Potential issues require manual review. Street suffix and direction rules retain their separate formatting checks.
- Checked the exploratory number's vanity and dialed forms against the checkout, fixtures, PR commit trees and available project application and test logs. The searches found zero matches. The follow-up tests and parser probes use synthetic or reserved fictional numbers.
- The follow-up Linux suite ran 83 tests with 82 passed and the platform-native credential test skipped. New regressions cover Australian carrier selection, UK text relay and trunk prefixes, exact extension retention, ambiguous vanity input, acronyms, special capitalization and locale safeguards. PR #4 records the cross-platform result.

## Milestone 3C business and remaining contact fields

Extended the existing cleanup engine and CLI scan (architecture 4, 6–8, 14–16, F061–F062, F067, F072 and F074). Findings reference original properties and run on the verified, immutable snapshot. The engine retains approval and review gates. Scanning leaves contacts, encrypted files and exported bytes unchanged. There are no new dependencies, storage migrations, network lookups or learned rules.

| Rules | Implemented behavior and boundaries |
| --- | --- |
| R042–R046, R056 | Approval for narrowly defined business-name patterns using explicit organization kind, labels, legal suffixes or corroborating display text. Preserve the display and personal name parts outside the explicit business fragment. Flag conflicting or ambiguous evidence for review. |
| R048–R051, R053, R055, R057–R059 | Approval for explicit job titles and department labels in vCard organization units. Existing titles and linked metadata remain protected. Explicit location separation requires a matching address locality. Explicit organization note lines carry a retention choice. Casing and spacing candidates use corroborating display text for internal changes. Preserve acronyms, brands, suffixes and business records that have no personal name. |
| R054 | Approval-only organization candidate from one locally recognizable email-domain token, including single words, possible acronyms and hyphenated names. Common consumer, ISP and relay providers are excluded. Existing organization values and metadata are protected. Ambiguous tokens, conflicting or unresolved addresses, and domain tokens that repeat an existing name go to review. Coverage is deliberately limited to common suffixes and recognizable token shapes. A domain cannot establish affiliation. |
| R106–R108, R111–R113, R117 | Approval for labeled website and social URLs in notes, with original retention choice. Clear HTTP(S) URLs in email can move with supported labels intact. Preserve scheme-less URLs, partial birthdays and explicit date text. Review ambiguous or impossible calendar values. |
| R118–R119, R121, R123–R126, R129–R130 | Normalize equivalent standard URL and messaging labels. Review explicit label conflicts. Scope note spacing and optional emptiness to safe cases. Flag multiple date values in one property. Preserve custom labels, unknown fields, categories, groups, ordering and preference metadata. |
| R131–R134 | Review empty or phone-only, email-only and note-only records. Unknown properties and attached metadata keep a record from being treated as empty. Record deletion and note-only actions await the approval workflow. |
| R138–R142, R144–R146, R148–R153 | Detect selected encoding artifacts, suspicious custom property metadata and long text without rewriting them. Retain the existing parser quarantine, mixed-version warning, internal ID and display-name safeguards. Flag certain embedded image header problems and offer approval to remove a proven truncated, ungrouped photo only. Header inspection has limited format coverage. Preserve photos, remote references and timestamps. |

Outstanding for Batch 3D are R047, R052, R084–R105, R109, R122, R143 and R154, including organization redundancy, cross-contact consistency, other duplicate decisions and rule interactions. Existing duplicate-UID warnings remain active. R155 needs destination compatibility data from the migration milestone. R110, R114–R116 and R147 extraction and compression remain deferred. Initial-release decisions 11, 15–16 and 22 also defer broad business classification, encoding and record repair, and advanced title or department extraction. Applying suggestions, undo and independently verifying modified exports require the later approval and edit workflow.

Linux x86-64 ran 98 tests. 97 passed and the native credential-store test was skipped on Linux. The frontend type check and build passed. The combined CLI test verifies the catalog, encrypted original and byte-exact independently reimported export with all cleanup batches active. Cross-platform results are tracked in the review PR. Apple Silicon and provider interoperability remain outstanding.

### Independent review follow-up for PR #5

- R054 keeps a straightforward single-word token whole and can present a short token as a possible acronym without expanding it. Recognizable hyphenated tokens still use the explicit separators. The candidate requires approval, and the domain alone cannot verify affiliation or preferred styling.
- Ambiguous shapes, unsupported suffixes or subdomains, and tokens that repeat the contact name with spaces removed go to manual review. Known consumer, ISP and relay domains are excluded locally. Existing organization values and the original email fields remain protected.
- The Linux regression suite ran 100 tests with 99 passed and the native credential-store test skipped. Focused synthetic cases cover single words, possible acronyms, ambiguous tokens, provider exclusions, and conflicting evidence. PR #5 tracks cross-platform verification for this revision.

## Milestone 3D duplicate detection and merge planning

### Checkpoint 1: direct duplicate detection

Implemented offline, indexed comparison for R084–R093 and R100–R102. Exact identity compares every ordered original property, group, parameter and logical value, including UID, revision, unknown fields and photos. Probable pairs require independent contact evidence. Shared household or business numbers and incomplete evidence produce manual findings. Distinct business locations remain separate. Common keys have a bounded comparison bucket and produce review notices for R103. Duplicate provider UIDs are indexed for R143 without changing internal IDs.

The first six isolated synthetic tests passed. Merge previews, session decline fingerprints, rule interaction planning, remaining field rules, CLI integration, the full rule inventory and scale validation remain for the next checkpoints.

### Checkpoint 2: preservation previews and rule interactions

Pair previews account for every original property by contact ID and position. Exact ungrouped occurrences and identical linked groups can share a retained item with both sources. Conflicting values, groups and labels remain available as alternatives. Multiple viable partners are independent pair decisions and require reanalysis. Declines use caller-held fingerprints of the pair, its source properties and competing partners. No decisions are written to the vault.

Added R047 for redundant business-only names, R109 and R122 for exact repeats with matching metadata, and R154 for repeated known singleton properties. R052 supplies a review choice only for corroborated business spelling variants. R143 exposes collisions and blocks unsafe UID decisions; rewriting provider UIDs requires reference resolution. The scan reports overlapping writes or source dependencies and escalates automatic candidates that need review. Indexes bound both overused keys and contacts that accumulate many possible partners.

The full Linux suite ran 118 tests. 117 passed and the platform-native credential-store test was skipped. Integration exercises existing rules, conflicting birthday and UID evidence, report privacy, and unchanged catalog, encrypted backup and independently verified export. The full rule inventory, scale benchmark and cross-platform CI remain at this checkpoint.

### Cleanup rule inventory against the initial-release scope

The statuses below describe the read-only processing and review layer. **Implemented** means the retained behavior is represented at this layer, including preservation-only rules. **Partial** identifies bounded coverage or a dependency beyond this layer. **Deferred** follows the initial-release overlay. **Outstanding** denotes retained behavior still awaiting its roadmap milestone. Any accepted change, rejection history, undo and export of edited records require the Milestone 4 workflow and its integrity gates.

| Rule IDs | Status | Coverage and limits |
| --- | --- | --- |
| R001–R008 | Partial | Proposals cover bounded casing, spacing, affixes, split/reversed names, explicit nicknames and supported punctuation conventions. Ambiguous spelling and combined names stay for review. |
| R009 | Implemented | Last-name review exempts business-only names and supported mononyms. |
| R010 | Partial | Review or approval for selected standalone decorations; preserve ambiguous characters. |
| R011–R013 | Partial | Safe NANP and locale-evidenced phone parsing, international formatting and dialing-prefix review; unresolved dialing semantics are preserved. |
| R014–R018 | Implemented | Preserve calling codes and extensions, check supported lengths and validity, and compare supported equivalent numbers with metadata. |
| R019–R023 | Partial | Bounded list separation, explicit note extraction, standard labels, safe vanity conversion and syntax review. |
| R024–R025 | Implemented | Preserve phone omission and flag recognized shared identities. |
| R026–R028 | Implemented | Trim supported email syntax and apply domain/local-case gates. Custom-domain username changes need approval. |
| R029–R032 | Partial | Only known or corroborated spelling/delimiter repairs and safe surrounding spaces. |
| R033–R035 | Implemented | Compare parsed identities with labels and review unambiguous lists. |
| R036–R039 | Partial | Extraction is limited to labeled note lines. Normalize standard labels and warn on unsupported syntax or recognized shared addresses. |
| R040–R041 | Implemented | Preserve absent addresses and plus aliases. |
| R042–R046 | Partial | Explicit business labels, kinds, suffixes and supported separations. Advanced detection is deferred by decision 11. |
| R047 | Partial | Redundancy preview requires an explicit organization and exact corroboration by both display and organization fields. |
| R048–R050 | Partial | Explicit title and organization unit patterns and corroborated generic casing. Advanced extraction is deferred by decision 22. |
| R051 | Implemented | Preserve acronyms and brand casing. |
| R052–R056 | Partial | Same-location/phone organization spelling choices, explicit location and note evidence, bounded offline domain inference and ambiguity review. Broad business inference is deferred. |
| R057 | Implemented | Preserve and exempt established business-only cards. |
| R058 | Partial | Trim outer ASCII spacing and require display corroboration to collapse internal spaces. |
| R059 | Implemented | Preserve legal suffix spelling. |
| R060–R070 | Partial | Local formatting and validation of supported Canadian and US civic address syntax. Preserve foreign or unresolved fields under decisions 17–18. |
| R071–R078 | Partial | Local syntax checks, bounded rearrangement, unit and note proposals, metadata-aware equivalence, and manual review of incomplete addresses. External lookup and geographic disambiguation remain deferred. |
| R079–R083 | Implemented | Preserve rural, foreign, empty and shared locations; normalize supported standard labels. |
| R084 | Partial | Detect exact ordered logical properties and provide a two-source preview. Applying the merge, provenance history and sequential undo require Milestone 4. |
| R085–R087 | Implemented | Same-name phone/email corroboration or manual review for conflicting coordinates. |
| R088–R092 | Partial | Differing names need direct evidence; preserve explicit shared-home labels. Use explicit nickname, one bounded spelling difference or exact field reversal. Advanced nickname matching remains deferred. |
| R093–R099 | Implemented | Review complementary information and preserve unique fields, both phones, competing addresses, birthdays, distinct notes and photo alternatives. |
| R100 | Partial | Business pair requires an explicitly identified business, one complete matching location and a direct phone. Unresolved branches stay separate. |
| R101–R102 | Implemented | Preserve distinct locations and personal/business overlap. |
| R103 | Partial | Direct pair review and fresh analysis only. Group merging remains deferred. Large shared keys and high-degree contacts require manual review. |
| R104 | Implemented | Preserve custom, grouped and labeled properties and expose conflicting alternatives. |
| R105 | Partial | Caller-held decline fingerprints are invalidated by changed pair inputs or competing candidates. The CLI has no decision workflow or persisted decisions. |
| R106–R107 | Partial | Recognize supported HTTP(S) values and explicit website note labels, with metadata and note retention gates. |
| R108–R109 | Implemented | Preserve scheme-less websites; propose removal only for exact ungrouped repeated properties with matching metadata. |
| R110 | Deferred | Birthday extraction from notes. |
| R111–R113 | Partial | Preserve partial dates and flag ambiguous or impossible values in supported calendar forms. |
| R114–R116 | Deferred | Anniversary and relationship extraction; preserve existing data. |
| R117–R118 | Partial | Explicit social URL note lines and recognized standard labels. Destination-specific social mapping awaits migration support. |
| R119 | Implemented | Preserve meaningful custom labels. |
| R120–R121 | Partial | Mobile is the configured preview default for supported unlabeled phone properties; explicit standard/link label conflicts require review. |
| R122–R123 | Partial | Propose removal of exact repeated note properties or safe single-line trailing spacing. Interior text and repeating paragraphs are preserved. |
| R124 | Implemented | Preserve original unsupported properties. |
| R125–R128 | Partial | Remove only safe optional empties in previews; flag supported multiple date values; preview supported display updates and ordering. |
| R129–R130 | Implemented | Originals and previews preserve group membership, source ordering and primary metadata. |
| R131–R137 | Partial | Flag inspectable sparse records and explicit placeholders. Preview only corroborated punctuation/control character changes. Record deletion and note-only actions require Milestone 4. |
| R138–R142 | Partial | Flag selected encoding symptoms and enforce existing quarantine and mixed-version warnings. Encoding and malformed-record repairs remain deferred. |
| R143 | Partial | Report shared provider identifiers and preserve all references for review. Replacement requires proving reference safety in the editing workflow, including external references. |
| R144 | Implemented | Internal stable IDs stay independent of provider UIDs. |
| R145–R146 | Partial | Preview a missing display only on inspectable cards. Photo corruption review checks supported embedded headers, with photo-only choices where safe. |
| R147 | Deferred | Photo compression. |
| R148–R151 | Implemented | Preserve embedded photos, remote references, timestamps and apparently stale values. |
| R152–R154 | Partial | Flag selected custom metadata risks, oversized values and repeated known singletons. Preserve the original positions and values for review. |
| R155 | Outstanding | Destination-dependent warnings require Milestone 7 adapters and validation. |

The resulting proposals are snapshots of original inputs, including exact metadata and internal source positions. A later change requires fresh analysis. Findings that share a write target or depend on a proposed change carry `blocked_by` rule IDs. Choose one supported proposal and revalidate before another decision. Some equivalent changes can also require review because the planner does not automatically compose them. Apple Silicon and provider interoperability still need validation.

### Checkpoint 3: validation and scale baseline

The combined synthetic regressions cover identical and probable duplicates, unsafe transitive chains, household and business boundaries, varied input metadata, conflicts, and stale findings. The standalone scan still checks quarantine and original backup integrity. The final local Linux run covered all 120 Python tests, with 119 passes and the expected platform-native credential-store skip. No dependencies or lockfiles changed. GitHub CI tracks the complete Linux, Windows and macOS Intel matrix for the review branch.

`python -m tools.benchmark_duplicates` measures detection and preview after parsing; elapsed times include Python allocation tracing. The memory values are peak Python allocations during analysis and exclude the parsed fixture. Sparse input has one directly evidenced pair per ten contacts. Crowded input puts all records on the same name and email key. Packed input uses independent groups of 24 with shared name and email evidence. These measurements are a baseline for the synthetic shapes, including their candidate-count bounds.

| Contacts | Sparse seconds | Sparse MiB | Compared pairs | Crowded seconds | Crowded MiB | Compared pairs |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 10 | 0.003 | 0.02 | 1 | 0.020 | 0.10 | 45 |
| 100 | 0.024 | 0.21 | 10 | 0.017 | 0.17 | 0 |
| 500 | 0.118 | 1.04 | 50 | 0.080 | 0.82 | 0 |
| 2,500 | 0.608 | 4.95 | 250 | 0.422 | 4.09 | 0 |
| 10,000 | 2.617 | 20.07 | 1,000 | 1.853 | 16.78 | 0 |
| 50,000 | 13.508 | 99.96 | 5,000 | 9.665 | 85.00 | 0 |

| Packed contacts | Seconds | Peak Python MiB | Compared pairs | Previews | Review notices |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 10 | 0.022 | 0.12 | 45 | 45 | 0 |
| 100 | 0.515 | 2.63 | 1,110 | 1,110 | 0 |
| 500 | 2.690 | 13.46 | 5,710 | 5,710 | 0 |
| 2,500 | 12.938 | 61.34 | 28,710 | 25,000 | 332 |
| 10,000 | 21.303 | 96.05 | 100,000 | 25,000 | 7,832 |
| 50,000 | 32.615 | 218.80 | 100,000 | 25,000 | 47,832 |

The final hardening checkpoint caps each analysis at 100,000 pair comparisons and 200,000 input-property references across its previews. Omitted comparisons or previews are explicitly flagged for manual review. A custom telephone label with uncertain meaning requires independent corroboration. Compatible repeated properties, such as an extra email alongside an identical one, retain their unique and shared occurrences without a conflict.

The crowded 50,000-contact case emitted 50,000 value-free review notices. Groups above 24 contacts and contacts reaching 24 candidate partners use bounded review. Real-world latency, large-photo workloads and provider behavior still need validation. The CLI accepts stricter modes for matching rules. Mandatory preview conflict and UID safeguards remain active regardless of matching preferences.

## Milestone 4A contact workspace

### Checkpoint 1 · verified workspace API

Started from the Milestone 3D merge at `c6790d8`. Added browser uploads to the existing vault import transaction. Each upload is archived and checksum-verified before its working records and setup metadata are indexed. Legacy CLI imports still reopen. One active session is enforced by the server. Browsing uses a verified snapshot and exposes source positions, linked labels and protected metadata.

API requests use a per-launch capability supplied through the private launch URL. The public application shell contains no secret. POST requests additionally require exact origin and host checks and a distinct CSRF token. The browser can validate structured drafts against an original snapshot without persisting changes. Where applicable, draft warnings reuse the existing cleanup engine. A blocking import issue disables staging while keeping the original recoverable.

Six workspace integration tests passed, including authentication, search, malformed imports, migration-only bypass, unchanged encrypted files and exact VCF download/export. The frontend connection, interaction tests and mandatory matrix are next.

### Checkpoint 2 · graphical workspace and browser verification

The React workspace now has a dashboard, session navigation, a source/destination import wizard with real upload progress, and a pageable, sortable, searchable contacts table. Structured drafts support repeated contact channels, addresses, organization units and other supported text fields. Original metadata displays linked/custom labels, identifiers, parameters, unsupported properties and photo provenance. Draft changes and validation warnings belong to the current tab. The saved view and verified original remain authoritative.

| Retained requirements | 4A coverage and boundaries |
| --- | --- |
| F001–F002, F004, F012, F021, F114 | Reuses verified encrypted VCF import and exact original download. A blocking issue permits inspection and backup recovery while gating staging. |
| F013, F019, F024, F057–F060, F115 | Guided source, destination, workflow, filename and suggested session name. Dashboard reopens verified imports, enforces one active session and reports progress and failures. Provider interoperability and migration adapters remain later checks. |
| F027–F033, F069, F075–F080 | Original IDs and metadata are protected. The editor and contact table support saved details, searchable fields, sort, common columns, contact type and missing-information filters, and staged value/field edits. Spreadsheet coverage, issue/review filters, persistent edits and whole-contact add/delete/duplicate actions are outstanding. |
| F086–F089, F091, F117 | Light, dark and system themes, responsive layout, keyboard controls, descriptive labels and contextual guidance. Appearance, columns and sorting are preference-only browser storage. Additional platform and assistive technology testing remains outstanding. |
| Architecture 3, 6–16, 26 | Loopback-only API authenticated with a per-launch capability. POST requires the exact origin and distinct CSRF token. Browser imports go directly to the encrypted vault. Browse and stage operate against a verified, immutable snapshot. Migration-only staging skips optional cleanup analysis. |

A local Chromium interaction test passed on a synthetic encrypted vault, including the unauthenticated app shell, the three-step import, search and filtering, stored metadata markup rendered as text, repeated fields, draft warnings, backup bytes, reopen, theme and mobile layout. The browser run uses the installed Playwright runner without changing application dependencies. The existing frontend type check/build and Python regression suite are mandatory on the three CI platforms.

Cleanup review and approval queues, automated application, persisted decisions, editing transactions, undo/history, duplicate merging and independently validated modified exports remain for 4B/4C. Staging uses snapshot and property references. A future apply operation must reverify the backup and original inputs inside its transaction. Provider verification, Apple Silicon and other browser/assistive technology combinations remain unverified.

Local validation completed the frontend type check and bundle, the 126-test Python regression suite with 125 passes and the Linux native-credential skip, and the Chromium interaction test at desktop and narrow viewport widths. The browser exercised the same production API and verified the backup bytes, draft isolation, absence of external requests and absence of page script errors. The review PR tracks the existing cross-platform CI matrix.

## Milestone 4B cleanup review and safe editing

### Checkpoint 1 · encrypted revision and undo foundation

Started at the 4A merge, `03cc1a3`. Added encrypted working property overlays that reference exact immutable original properties and store only edited logical values. Stable contact IDs, protected properties and original bytes are preserved. Before any write, an immediate catalog transaction verifies the independent backup, original index, session basis and expected working revision. The same transaction records before/after snapshots and decisions. Sequential undo records an inverse event and advances revisions. Existing full and selected exports reject sessions with edited records. This gate allows the exact unmodified export again once sequential undo restores the original. The explicit original-backup path stays available.

The initial storage suite and four new foundation regressions passed. Tests include storage reopen, stale revisions, a failing history trigger that rolls back all cards and decisions, protected metadata, exact backups, export gating and sequential undo. Application controls remain disconnected at this checkpoint.

### Checkpoint 2 · review decisions and contact saves

Registered one shared set of cleanup rules for the CLI and the workspace. The workspace runs the rules against verified working data. Review identities combine the session-scoped contact ID with the rule result and its affected source properties. Requests carry the session epoch and contact revision. Eligible bulk approval accepts at most one current proposal per contact and commits the whole selection as one changeset. Overlapping proposals, protected metadata and unsupported choices stay in manual review. Note extraction that can be applied requires explicit original-note retention. Rejecting or skipping a finding stores a session decision without writing contact properties. Unrelated edits preserve applicable decisions, and accepted changes are reanalyzed.

Staged editor payloads are bound to the exact contact revision, fields and values by a per-launch token. The save transaction validates them again against the current working record. Grouped fields and unresolved metadata stay protected. Cleanup-only and combined sessions can review and edit; migration-only retains staging for inspection, bypasses the cleanup engine, and keeps saved records original. Existing exact backup download remains separate from the edited-export gate.

Added authenticated integration cases for approval, decline/skip, reopen, overlapping suggestion protection, note retention, revision checks, and migration-only bypass. The tests exercise the existing loopback, session token, exact origin and CSRF defenses on the new mutation routes.

### Checkpoint 3 · graphical review and validation

The dashboard shows categorized pending and skipped findings plus approval and rejection counts. The review queue filters by contact, category, rule or status. Rows show original and proposed values, explanations, confidence, and the available decisions. The editor highlights affected fields and maintains a clear distinction between an in-tab draft and a saved working contact. Both the dashboard and review queue offer sequential undo. Confirmed saves, approvals, rejections, skips and undo survive reopening the session.

| Requirements | 4B coverage and limits |
| --- | --- |
| F004–F006, F008–F010, F012, F021, F023, F027 | Verified original inside write transactions, per-contact revisions, atomic encrypted working changes and decisions, append-only before/after records, and sequential inverse changesets. General history browser, record/session restoration commands and dependency management for interactive merging remain for 4C. |
| F061–F068, F070–F074, F083 | Shared default rules analyze verified cleanup and combined imports. Review counts and categories, original/proposed values, individual decisions, eligible bulk actions, and review of impacted fields are available. Automatic-mode candidates require explicit approval in this batch. The queue refreshes after each action. Advanced rule controls and permanent preference learning are outside 4B. |
| F013, F017, F028, F075–F079 | Checkout supports cleanup-only, combined and migration-only choices. Migration bypasses cleanup and preserves the original path. Safe supported properties can be saved through the staged editor. UID, grouped and unsupported metadata stay protected. Edited-session exports are gated until independent validation is available. |

The synthetic Chromium flow verifies approval, skip and reject filters, drafting and saving, exact original download, encrypted session reopen and sequential undo. The local Python suite ran 134 tests with 133 passes and the expected Linux native credential-store skip. The frontend type check and build passed. Cross-platform verification is tracked in the review PR.

Interactive duplicate merges, full filtering and inspection of history, independent modified-export validation, Excel, provider-adapter verification, Apple Silicon and broader browser accessibility validation remain outstanding. The implementation adds no application dependency.

### Independent review follow-up for PR #8

A finding emitted by the current rules becomes actionable when a manual edit recreates it, even if its evidence fingerprint matches an earlier approval. Accepted occurrences are recorded per contact revision. They remain visible in the accepted queue and in encrypted changeset history alongside any recurring pending finding. Rejections and skips continue to follow unchanged evidence. Approving a dismissed finding clears its current dismissal, and sequential undo restores the previous decision and values atomically.

Two synthetic regressions cover repeated approval across reopen, preservation of unrelated rejection and skip decisions, both approval events in history, sequential undo, exact original export after restoration, and undo of a prior skip. The frontend build and Chromium working-contact flow passed. The local Python suite reported 135 passes and the expected Linux native-credential skip. PR #8 tracks cross-platform verification for this follow-up.

## Milestone 4C merge, history, restoration and export

### Checkpoint 1 · transactional pairwise merge and restoration

Started from the Milestone 4B merge at `2327af3`. Merges now retain one stable survivor ID and archive the source in a reversible encrypted relationship. Working properties can reference either verified original without rewriting attachments, grouped labels or custom bytes. Each commit recomputes the candidate, rechecks both contact revisions and requires explicit conflict choices. Different provider UIDs, incompatible versions and unresolved linked groups block the merge. A survivor can take another source only when direct evidence supports the original survivor and every prior source against the new source. Sequential undo restores both contacts and their working values. Individual restore is blocked for active merge participants. Full-session restore clears the dependencies atomically and can itself be undone.

Focused synthetic tests cover conflicting field selection, stable IDs, stale revisions, unsafe transitive candidates, protected UID and group conflicts, full restoration and rollback after a failing history write. The graphical controls and independent modified-export gate follow in later checkpoints.

### Checkpoint 2 · modified export verification and history API

Full and selected edited exports now read the verified working snapshot at one catalog epoch. Exports retain original physical lines for every referenced property, exact bytes for untouched records, and distinct identities for active contacts only. Validation compares the full parsed property sequence and references, then independently reimports the output with the pinned vObject parser and compares intended values, groups, parameters, encodings, custom fields and binary attachment signatures. Export fails closed when the independent parser rejects legacy syntax, when signatures differ, or when the result contains blocking issues or duplicate provider UIDs. The exact backup endpoint remains available in those cases.

Added authenticated preview, approval, restore, timeline and export endpoints. History is read from encrypted changesets with filterable event summaries and paginated before/after detail. Tests exercise full and selected exports, folded legacy text and photos, unchanged property bytes, independent value/metadata/attachment mismatch, unsupported legacy parsing and stale export epochs.

### Checkpoint 3 · graphical tools and verification

The workspace offers **Duplicates**, **Change history** and **Export vCard**. Live duplicate previews show both inputs, the surviving ID and property-level conflict selections. Approval rechecks the same plan against verified working revisions. History exposes searchable action summaries and before/after records, decisions and merge relationships. Explicit contact or session restore and sequential undo are available from the workspace. The export flow supports a pageable contact selection, editable filename, warning acknowledgement, and a verified count and digest after delivery.

| Retained requirements | 4C coverage |
| --- | --- |
| F004, F008–F010, F021, F023, F084 | Encrypted merge and restore changesets preserve before/after values and decision context. Undo advances revisions and restores source identities. Individual restore requires an independent contact; full restore resets dependencies together. |
| F081, R084–R104, R143 | Direct pair previews, explicit conflict decisions and surviving original IDs. Recompute candidates after each merge. Shared evidence from a prior merge alone cannot authorize another merge. Conflicting provider UIDs, incompatible versions and unresolved linked groups require separate review. |
| F011–F018, F085 | Explicit full or selected export, warnings for unresolved suggestions and compatibility issues, independent reimport comparison, and validated count/checksum feedback. Exact original backup remains separately downloadable. |
| F028, F080 | Supports editing, merging and restoring existing contacts. Standalone creation, deletion and duplication remain outstanding. |

Linux ran 146 Python tests with 145 passes and the expected OS credential-store skip. The frontend build and Chromium workflow passed. Browser coverage includes conflict selection, changeset search and detail, full and selected modified downloads, full-session restore, and byte-exact original download. API tests verify stale requests and protected routes. A synthetic independent reimport failure returns an error without a downloadable payload. Mandatory cross-platform CI is tracked in the review PR.

The independent parser can reject otherwise inspectable legacy layouts, such as unindented vCard 2.1 base64 continuations. Edited export fails closed for those layouts. Provider-specific migration acceptance, signed installers, Apple Silicon and extended performance validation are outstanding. Multi-contact group merging, arbitrary historical undo and spreadsheet work remain outside this batch.

### Checkpoint 4 · cross-platform validation

The GitHub Actions rerun for PR #9 passed on Linux (`ubuntu-latest`), Windows (`windows-latest`), and macOS Intel (`macos-26-intel`) at implementation commit `fcac646`. All three jobs built the frontend and ran the mandatory Python regression suite with SQLCipher. The Linux job also passed the npm and hash-pinned Python dependency audits. The rerun cleared the earlier billing blocker without application or test changes. [Successful CI rerun](https://github.com/scottwagner3/Contact-Manager/actions/runs/48786600229/attempts/3)

Local Chromium workflow coverage is recorded above. Apple Silicon and provider interoperability remain outstanding validation requirements.

## Milestone 5 · Excel and CSV integration

### Checkpoint 1 · bounded workbook processing and encrypted membership

Started from `26b2d62` after Milestone 4C merged. Added the recognized XLSX field model, a literal-text workbook writer, a bounded independent OOXML reader, signed working snapshots and row identities, and a read-only reconciliation plan. Added encrypted membership and immutable baselines for spreadsheet-added contacts so edits, deletions and additions can share the existing revision, history and sequential undo transaction. The original vCard index and bytes remain independently verified. The eight Milestone 4C tests passed locally. A synthetic standalone template row passed independent vCard validation. The authenticated API, workspace interface, focused spreadsheet tests, dependency audit and mandatory matrix are pending.

### Checkpoint 2 · workspace integration and validation

The **Excel and CSV** workspace supports all-contact and selected working XLSX downloads, a blank template, verified original CSV, and read-only previews before reconciliation. Applying an exact approved workbook creates one encrypted changeset and rescans all active contacts. The pairwise duplicate view uses refreshed working records. The original encrypted archive and exact original-vCard download remain separate. A template can also start a new session with a verified vCard generated from its approved rows.

| Retained requirements | Milestone 5 coverage |
| --- | --- |
| F025–F039, F055–F056, F082, F085 | Verified workbook delivery with one contact per row, text cells, a filterable table, instructions, issue highlights and explanations, standard and numbered fields, editable unlinked labels and protected contact identities. CSV reports raw original property rows behind a text-only opening acknowledgment. |
| F004–F005, F008–F010, F040–F042, F048, F050–F051, F084 | Preview all additions, deletions and changed cells before one revision-checked transaction. Missing fields stay untouched. Deletions are limited to the signed export scope, and merged survivors require dependency review. History, sequential undo and full-session restoration preserve original and created identities. Cleanup is skipped in migration-only workflows. |
| F043–F044 | Duplicate, changed and unknown IDs block import with correction instructions. A blank ID can be recovered from its original row proof. A genuinely new working-workbook row requires an explicit Add marker. No speculative identity matching or duplicate-ID merge interface. |
| F045–F049, F052–F054 | Recognized reordered headers and blank templates are supported. Unknown headers require correction. Stale snapshots fail closed and the user's workbook remains available. Supported simple formulas can contribute cached text for review, without calculation. Numeric, absent and unsupported formula results require pasting the intended value as text. Arbitrary workbook and CSV mapping remain deferred. |

Local Linux validation passed the frontend build, the complete 156-case Python suite (155 passed, native credential-store test skipped), the Chromium workflow, npm audit and the complete hash-pinned Python audit. Ten focused tests cover round-trip data integrity, unsafe archive and formula rejection, signed identities, stale files, selected scope, merge dependencies, original bytes, rollback and undo. Chromium also checks approval gating, the raw CSV warning and stale reimport. The [mandatory matrix checks](https://github.com/scottwagner3/Contact-Manager/actions/workflows/foundation.yml?query=branch%3Amilestone-5-spreadsheet-integration) cover Linux, Windows and macOS Intel.

Native Excel and other spreadsheet editor interoperability have yet to be verified, including protected-table sorting and editor-specific workbook rewrites. Round trips were tested using the generated files and synthetic edits made with openpyxl. Grouped or unusually encoded values, nonstandard labels and attachment bytes remain internal and protected. Import is bounded to 16 MiB compressed, 64 MiB expanded, 10,000 data rows, 256 columns and 500,000 worksheet cells. Use smaller selections for larger workbooks. Spreadsheet workbooks and CSV downloads are plaintext. Apple Silicon, provider interoperability and later milestone functionality remain outstanding.

### Checkpoint 3 · Excel text escaping

The XLSX reader and writer preserve literal escape markers and Excel-escaped UTF-16 characters. A synthetic regression covers both directions. The final local Linux suite ran 157 cases (156 passed, one platform skip), and Chromium passed on the corrected implementation. This checkpoint supersedes the earlier PR head for CI.

## Milestone 6 · Settings, sessions and recovery

### Checkpoint 1 · encrypted settings and session lifecycle

Started from the Milestone 5 merge `b7c9129`. Added one Standard profile and encrypted per-session snapshots and overrides. Application settings include formatting, regional evidence, theme, text size, contrast, table and sidebar preferences and a retention review period. Cleanup queues, duplicate matching and merge revalidation, CLI scans and spreadsheet issue annotations read the session settings. Settings updates advance the session epoch while leaving contact values, prior approvals and contact undo intact. Added a persistent resume pointer and a per-vault workspace lock. Session deletion verifies and retains its original, and backup removal refuses any archive still required by a saved session. Backup publication and deletion serialize through the encrypted catalog. The existing 157-case Python suite passed locally with one expected native credential-store skip. Settings and storage screens, focused tests, Chromium and the mandatory matrix are pending.

### Checkpoint 2 · workspace controls and validation

| Retained requirements | Milestone 6 coverage |
| --- | --- |
| F004–F010, F021, F023, F057, F105–F106 | Reopen the last committed working session from its verified original. The encrypted catalog retains every saved contact ID, decision, override and changeset. The GUI admits one workspace per vault and one active session in that workspace. Close confirms loss of browser drafts. Changing session preferences advances the epoch and audits the change without editing contacts or changing the sequence of contact undo. |
| F061–F062, F094–F098, F104–F108, F122 | One Standard profile seeded into new sessions, with explicit adoption and sparse local overrides. Searchable rule modes and category resets retain approval floors and locked preservation findings. Support name order, international phone formatting, a confirmed browser-region suggestion, bounded fallback regions, supported US and Canadian formatting and regional display dates. Cleanup review, duplicate evaluation, CLI and spreadsheet workflows share the saved policy. |
| F086, F088, F093, F109, F117 | Encrypted autosave for theme, contrast, text size, sidebar, table sorting and visible columns. Explicit profile saves preserve existing sessions unless the user applies the changes. Portable JSON contains application preferences without contact data or session overrides. |
| F003, F112–F113, F120–F121 and architecture 11–14, 32 | Private vault folder, confirmed working-session deletion and separate verified detached-backup deletion. The retention period flags detached originals for manual review and defaults to indefinite retention. Attached archives block deletion. Independently encrypted originals survive interrupted indexing. The workspace and CLI document original recovery and OS credential re-enrollment. |

The frontend type check and build, local Linux Python suite (167 cases, 166 passes and one expected native credential-store skip), Chromium workflow, npm audit and full hash-pinned Python audit passed. Ten focused regressions exercise settings persistence and isolation, revision conflicts, unsafe modes, decision preservation, contact undo, duplicate and spreadsheet reanalysis, recovery, archive races, deletion rollback and authenticated routes. The final malformed backup request guard was verified by the focused suite. Chromium covered appearance persistence, explicit Standard adoption, draft close confirmation, resume and both deletion confirmations. No dependencies changed. The Linux, Windows and macOS Intel [mandatory matrix results](https://github.com/scottwagner3/Contact-Manager/actions/workflows/foundation.yml?query=branch%3Amilestone-6-settings-recovery) are tracked on the review pull request.

Resume restores committed data and decisions. Transient drafts, filters and screen position are tab-local. The app uses browser locale as a hint and formats application dates without rewriting vCard date fields. A deleted or damaged catalog can be rebuilt only as fresh sessions from recovered originals unless a complete vault copy is available. Retention requires manual review and confirmation. Forensic erasure, an advanced storage dashboard, saved alternate profiles, permanent learning and provider migration remain outside this milestone. Apple Silicon and provider interoperability remain outstanding.

## Milestone 7 · Provider migration and destination compatibility

### Checkpoint 1 · offline export plans and verification

Started from the Milestone 6 merge `bc86784`. Added provider route metadata, conservative producer-marker inspection and revision-bound destination plans using the verified encrypted working snapshot. The generic route retains original/current vCard versions. Named vCard routes target a conservative vCard 3.0 projection. Outlook profiles distinguish classic Windows single-card vCard and bulk CSV from new Windows and web CSV. Outlook for Mac requires product-specific validation before an adapter can publish to it. Export approval is separate from saved contact edits. The existing 167-case Python suite passed locally with one expected native credential-store skip. The Cloud network denied access to vendor support pages. Manual provider interoperability, destination-specific automated tests, the workspace controls and cross-platform validation are pending.

### Checkpoint 2 · migration workspace and simulated provider validation

| Retained requirements | Milestone 7 coverage |
| --- | --- |
| F001, F004, F012–F013, F021, R138–R142 | The importer verifies the independent original before showing the detected vCard formats, producer evidence and possible mismatch. Malformed or unrecognised content remains quarantined and recoverable. Migration-only sessions bypass optional cleanup and still run backup, identity, compatibility and export verification gates. |
| F011–F018, F085, R143, R155 | Choose the destination, format, scope and filename. Review blocking and advisory findings and download the detailed report. Approve transformations and exclusions separately. The preview token binds the options and selection to the exact saved epoch. Independent vCard or CSV reimport verifies the intended output, and a failed comparison publishes no file. |
| F019–F020, F024 and architecture 5–6, 8, 12, 15 | Offline provider instructions and duplicate prevention guidance. The verified export receipt shows record count and digest and links to storage controls. Destination changes are export-only, preserving working IDs, attached data, custom fields, decisions, history, preferences and exact original bytes. |

Supported local projections are generic vCard with current versions retained, conservative vCard 3.0 for Apple/iCloud, Google Contacts and the Google Contacts app on Android, and classic Outlook for Windows single-card vCard 3.0. The Outlook CSV format uses UTF-8 with BOM and an English column subset for classic Windows, new Windows and web/Outlook.com. Unsupported or excess values, custom labels and attachments appear in the exclusions report before approval. CSV source import remains out of scope. The Outlook for Mac and unspecified Outlook profiles provide guidance and require choosing a supported route before publishing an export.

Local Linux validation passed the frontend build, the 179-case Python suite (178 passes and one expected native credential-store skip), the Chromium workflow and the npm audit. Twelve focused synthetic tests cover source evidence, provider format gates, safe transformations, ranked preferences, group preservation, legacy encoding, international text and numbers, CSV injection safeguards, stale or forged approvals, migration-only bypass, independent failure blocking and exact archive recovery. No dependencies changed. The [mandatory cross-platform matrix](https://github.com/scottwagner3/Contact-Manager/actions/workflows/foundation.yml?query=branch%3Amilestone-7-provider-migration) results are tracked on the review pull request.

Manual interoperability remains outstanding for iCloud Contacts, Google Contacts on the web, the Android Google Contacts app, classic Outlook single-vCard and bulk CSV, new Outlook CSV, and Outlook web/Outlook.com CSV. Verify header mapping across Outlook languages, duplicate handling, name/address components, labels, attachment and custom field retention, and export behavior on an installed Outlook for Mac version before enabling a profile. The vendor support pages could not be retrieved under the Cloud network policy. The route guidance and synthetic tests do not establish real-provider interoperability. Apple Silicon validation remains outstanding.

## Milestone 8A · Pre-release validation

### Checkpoint 1 · narrow hardening

Reviewed the Milestone 7 merge `91f8755`. Limited concurrent loopback handlers, enforced a total deadline for upload bodies, and rejected ambiguous JSON approval payloads. Cached formula token validation now consumes tokens without backtracking. Confirmed selected exports reject duplicate contact identities even when the same UUID is supplied in two textual forms. The keyboard skip link now places focus in the workspace. These changes have focused regressions and do not alter release packaging or runtime dependency pins.

### Checkpoint 2 · coverage, scale and release gates

The [coverage register](REQUIREMENTS_COVERAGE.md) classifies all 309 baseline items against the initial-release scope. It records 184 verified, 86 partial, 15 requiring manual validation, 19 deferred and 5 missing items. The [release-readiness checklist](RELEASE_READINESS.md) consolidates the security and integrity findings, manual native Excel/provider/platform tests, accessibility checks, unresolved scope and Milestone 8B signing and packaging prerequisites. No packaging, signing setup or purchase was performed.

The synthetic Linux benchmark tested 500, 5,000 and 50,000 contacts. At 50,000, opening and cleanup took 49.866 seconds with a 321.98 MiB process high-water mark at that phase. The independent VCF export matched the input bytes and completed in 14.427 seconds, ending at a cumulative peak of 455.98 MiB. Full XLSX at 50,000 exceeds the current row limit. At 5,000, workbook export took 13.158 seconds and reached a 222.91 MiB cumulative peak. Backend operations are synchronous and still need installed-hardware and worst-case input validation.

Local Linux validation passed the frontend build, Chromium workflow and 183-case Python suite (182 passed, one native credential-store test skipped), including four new focused regressions. npm and hash-pinned Python audits reported no known vulnerabilities. The [dependency audit](DEPENDENCY_AUDIT.md) records runtime pin and license checks and package-level redistribution obligations. The [Linux, Windows and Intel macOS CI matrix](https://github.com/scottwagner3/Contact-Manager/actions/workflows/foundation.yml?query=branch%3Amilestone-8a-release-audit) is tracked on the review PR. Native Excel, actual provider interoperability, Apple Silicon, clean installed recovery and signed distributions remain release gates.

## Milestone 8A.2 · Priority retained gaps

### Checkpoint 1 · working actions and browser integration

Started from the Milestone 8A merge `9abf34d`. Cleanup and combined imports now apply one verified pass of high-confidence, independent automatic-mode corrections as one encrypted changeset. Approval-floor, ambiguous, conflicting, skipped, rejected and destructive findings require review. The original archive is verified inside the write transaction. Reopening, undo and changes to preferences or records do not apply automatic corrections. A separate review action runs a fresh pass when requested.

The workspace now supports standalone contact creation, duplication and confirmed working deletion. The actions share encrypted membership, stable IDs, epoch and revision validation, history and sequential undo with the spreadsheet workflow. Copies preserve independently verified content and omit known provider identifiers and synchronization fields. Contacts with unresolved linked identifiers or active merge dependencies are protected. Review decisions advance to the next pending finding in the filtered queue. Duplicate pair decisions persist with their evidence fingerprints. Contact browsing now includes issue category and review status filters.

Local operation status and cancellation use the existing launch authentication and CSRF checks. Cancellation is cooperative at analysis and export boundaries. Once an encrypted commit begins, the UI reports that saving is in progress and lets the transaction finish.

### Checkpoint 2 · focused verification and remaining release gates

The local SQLCipher Python suite ran 189 tests with 188 passes and the expected Linux native credential-store skip. The frontend production build and Chromium workflow passed. Focused cases include eligibility and overlap gates, rollback of automatic corrections and deletion, merge dependency protection, verified copies with attachments and linked labels, distinct identities and sequential undo, session-bound duplicate decisions with evidence changes, filtered review navigation and rejection of unauthenticated cancellation. Cancelling analysis after backup keeps the exact saved original. Cancelling a verified export before delivery returns no file.

The [coverage register](REQUIREMENTS_COVERAGE.md) now records F064, F071, F079, F080, F083 and R105 as verified. A17 remains partial. Parsing and verification still run synchronously and some library calls must finish before cancellation can take effect. The [release checklist](RELEASE_READINESS.md) retains native recovery, Excel, provider interoperability, accessibility and installed scale checks. The optional introduction, routine confirmation preferences and broader batch-review gaps remain open. No dependencies or packaging changed. The [mandatory Linux, Windows and Intel macOS CI matrix](https://github.com/scottwagner3/Contact-Manager/actions/workflows/foundation.yml?query=branch%3Amilestone-8a-2-retained-gaps) is tracked on the review PR.

### PR #14 review follow-up · provider references during deletion

Standalone deletion and spreadsheet reconciliation now share a provider-reference check inside the verified write transaction. Workbook preview also checks every remaining working contact, including cards outside the selected export. The check recognizes standard MEMBER and RELATED links, Apple X-ADDRESSBOOKSERVER-MEMBER links, supported provider identifier fields and Apple ABUID aliases. A batch can remove both ends of a link when no remaining card refers to either. Ambiguous local link evidence blocks the action. Existing merge dependencies, sequential undo and byte-exact original backups remain protected. Duplication omits recognized provider identifiers and blocks group membership and unresolved relationship or identity links. This check covers the working session. Live provider references outside the vault and undocumented link formats still require manual review.

Three focused synthetic regressions cover linked standalone operations, selected-workbook preview and transaction rejection, safe removal of a group and its members, undo and backup preservation. The local Python suite ran 192 tests with 191 passes and the expected Linux native credential-store skip. The frontend build and Chromium workflow passed. The mandatory platform matrix is recorded on PR #14.

## Milestone 8B · Development desktop distribution

### Checkpoint 1 · native launcher and vault lifecycle

Started from the Milestone 8A.2 merge `a6d81fb`. The native launcher provides first-run recovery-code confirmation, explicit OS credential enrollment and recovery, a browser launch for the existing authenticated workspace, and catalog-independent original recovery. The per-user app directory is separate from installed binaries. Restart and quit wait for the local request threads before releasing the existing vault lock. A separate desktop lock protects first-run setup and Windows Setup checks the launcher mutex. The original vault format, SQLCipher version gate, credential backends and loopback request authentication remain in use.

### Checkpoint 2 · standalone development installers and smoke checks

Pinned PyInstaller 6.22.3 freezes the compiled frontend, CPython, Tcl/Tk, audited runtime wheels and the verified SQLCipher/OpenSSL extension. Windows uses a per-user Inno Setup installer and Start shortcut. macOS uses native PKGs for Intel and Apple Silicon and an ad-hoc-signed app. Packaging uses CPython 3.14.11 on Windows and macOS to avoid redistributing the older final 3.12 binaries on those systems. Linux keeps the source baseline. The workflow publishes only after the installation smoke passes and includes the SHA-256 manifest, runtime SBOM, licenses, installed-file inventory and recorded tool versions.

The local Linux Python suite ran 192 tests with 191 passes and the expected native credential-store skip. The frozen Linux smoke passed using the packaged frontend, verified SQLCipher 4.21.0 and OpenSSL 3.5.10, loopback import and editing, independent export and recovery after catalog removal. The local Linux test ran headless with no native credential backend. Windows and macOS installer, GUI initialization, credential storage, reinstall and removal evidence is tracked in the [development packaging matrix](https://github.com/scottwagner3/Contact-Manager/actions/workflows/foundation.yml?query=branch%3Amilestone-8b-desktop-packaging). Local packaging build dependency audits reported no known advisories. Interactive first launch and real-device trust, recovery and provider tests remain manual. No signing accounts, purchases, production release or later milestone work were undertaken.

### Checkpoint 3 · hosted availability and installer evidence

Windows x64 and Intel macOS built development installers and passed clean install, native credential enrollment, synthetic workspace and recovery, reinstall, removal and encrypted-data retention checks. Linux passed the mandatory source and dependency audits. The macOS 15 arm64 job was canceled before runner assignment. GitHub reported hosted arm64 capacity constraints. The matrix now requests the alternate supported macOS 26 arm64 image. The packaging check records the installer digest and installed smoke result in its log as well as in the downloadable artifact. The Intel macOS artifact was listed by GitHub. The Cloud environment returned a 403 on the artifact download redirect, so local re-download could not provide a second checksum comparison. [First packaging run](https://github.com/scottwagner3/Contact-Manager/actions/runs/48906014128)
