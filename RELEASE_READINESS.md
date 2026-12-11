# Milestone 8A release-readiness audit

This audit covers the Milestone 7 merge `91f8755` and the small hardening changes in the 8A branch. Development and CI results use synthetic data. Installation, interoperability, and release approval are separate gates. [Requirement-by-requirement register](REQUIREMENTS_COVERAGE.md)

## Security and integrity findings

| Area | Evidence and remaining exposure |
| --- | --- |
| Loopback and request authentication | The server binds IPv4 `127.0.0.1`. Exact Host validation, Origin and fetch-site checks, independent per-launch access and CSRF secrets, and the absence of permissive CORS are covered by HTTP tests. Private responses use `no-store`, a restrictive CSP, same-origin resource policy and `no-referrer`. The frontend removes the access fragment and retains the token in that tab's session storage. A local process with access to the owner's browser or memory is outside these protections. There is no in-app idle lock. |
| Request availability | 8A caps concurrent clients at 16, adds a 30-second total upload deadline with a 5-second idle timeout, and rejects duplicate JSON keys and nonfinite constants before dispatch. Saturated connections are closed. Header parsing still uses an idle timeout, and connection limits do not guarantee availability against local resource exhaustion. The vault lock serializes application work. |
| Native encryption and keys | Vault operations require the reviewed SQLCipher 4.21.0 Community build with OpenSSL 3.5.10. The build disables SQLite extension loading and sets memory-only temporary storage. It uses independently encrypted original archives, encrypted catalog/history and explicit Windows Credential Manager or macOS Keychain backends. The recovery code uses 256 random bits. Wrong-key, archive recovery, rollback-journal and WAL tests exercise these properties. Current Windows ACLs, OS profile isolation, key access after relocation and Apple Silicon installation need manual checks. |
| Plaintext boundaries | SQLCipher protects persistent vault files. The unlocked process and authorized browser handle plaintext values. Exports, recovered originals and clipboard copies are plaintext when deliberately saved or copied. The CLI can hold a staged plaintext export in a private destination directory until publication or cleanup. Crash dumps, swap, browser download files and other OS or user-managed copies remain outside vault encryption and deletion. Avoid screenshots or logs containing a launch token, recovery code or contact data. |
| Original bytes and independent validation | Import and applicable writes verify the independent archive. The system keeps stable internal IDs and preserves original bytes and unsupported metadata. 8A rejects repeated export identities even when an ID is written in two valid UUID forms. VCF compares a separate vObject reimport as well as intended values and physical bytes. XLSX and CSV read back intended mappings. Forced value, metadata, count or attachment mismatches block output. Real provider behavior remains outside local reimport. |
| Transactional changes | Encrypted revisions and changesets gate manual and bulk edits, workbook reconciliation, pairwise merges and sequential undo. Tests simulate a failed changeset write, stale requests and invalidated workbook proofs. Merge dependencies prevent a retired source from disappearing or being restored independently. Recovery following forced termination of the installed application still needs manual validation. |
| File readers | Fixed VCF and XLSX limits gate file size, rows/cells, record count and decompression. OOXML forbids executable/unknown parts, external relationships, DTDs and entities. 8A makes cached formula token checks non-backtracking. The app reads supported cached text and never evaluates formulas. Raw CSV can contain literal formula text behind a warning; Outlook CSV excludes flagged cells only with approval. Very large XML parts are bounded by size but may still have a large in-memory representation. |
| Deletion and residual data | Confirmed working-session deletion verifies and retains the original. A separate operation deletes detached archives after a dependency check. The app cannot guarantee erasure from filesystem snapshots, SSD recovery, journals, OS backups or user exports. |
| Accessibility and usability | Chromium checks the keyboard skip link, labelled controls, appearance persistence, and a 390 CSS px contact layout. High-contrast and larger text preferences are available. Full keyboard operation at high zoom, screen-reader announcement order and contrast measurements across themes remain unverified. Clipboard, save prompts and key-store errors also vary by installed platform. |

The largest remaining architecture risk is synchronous import analysis and verification under the workspace lock. Other vault requests can receive a busy response during these operations. Current upload progress does not expose backend scan progress or allow cancellation. The performance results below establish an observed development baseline, not a supported production limit. [Dependency and licensing evidence](DEPENDENCY_AUDIT.md)

## Synthetic performance and memory

One run per tier in a fresh process on Cloud Linux x86-64, Python 3.12.14, Intel Xeon Platinum 8370C, 4-vCPU cgroup quota and 32 GiB memory limit. Data used deterministic `.invalid` addresses, reserved synthetic phone numbers, small embedded photo samples and approximately 5% directly corroborated pairs. Each run published and reopened an encrypted original, scanned, searched and rendered an independently verified untouched VCF. A full XLSX export and unchanged reconciliation ran where supported. The measurements include neither browser rendering nor operating-system provider imports. Peak RSS is a cumulative process high-water mark and includes native memory. Each cell shows elapsed seconds and cumulative peak MiB RSS. [Benchmark runner](tools/benchmark_release.py)

| Operation | 500 contacts | 5,000 contacts | 50,000 contacts |
| --- | ---: | ---: | ---: |
| Verified original publication and working index | 0.085 s / 29.12 MiB | 0.609 s / 41.21 MiB | 5.472 s / 154.61 MiB |
| Open, verify and analyze cleanup | 0.470 s / 31.13 MiB | 4.272 s / 56.60 MiB | 49.866 s / 321.98 MiB |
| Search and first page | 0.001 s / 31.13 MiB | 0.008 s / 56.60 MiB | 0.117 s / 321.98 MiB |
| Duplicate analysis | 0.060 s / 32.01 MiB | 0.573 s / 66.48 MiB | 6.882 s / 423.82 MiB |
| Independent original-version VCF export | 0.193 s / 35.01 MiB | 1.336 s / 73.31 MiB | 14.427 s / 455.98 MiB |
| Verified full XLSX export | 1.266 s / 50.66 MiB | 13.158 s / 222.91 MiB | Exceeds the 10,000-row limit |
| Unchanged workbook reconciliation | 0.294 s / 50.66 MiB | 2.401 s / 222.91 MiB | Exceeds the 10,000-row limit |

The duplicate pass compared 125, 250 and 2,500 pairs and reported 25, 250 and 2,500 candidate pairs. The 5,000- and 50,000-contact runs produced 500 and 5,000 review notices respectively for crowded keys. Full VCF output matched the generated bytes at all three sizes. The synthetic workbook at 5,000 records used materially more memory than the original-version export. Full-scale provider projections, repeated edits, large photos, pathological input, low-memory machines and actual Excel rendering were outside this run. Smaller XLSX selections remain available within the worksheet row, column and cell limits.

Reproduce the above workload from the repository root with the reviewed SQLCipher build. Each command runs in its own process.

```sh
python -m tools.benchmark_release 500
python -m tools.benchmark_release 5000
python -m tools.benchmark_release 50000
```

## Outstanding release checklist

### Installed application and recovery

- [ ] Windows x64 clean install on a supported desktop OS. Verify the installer trust chain, publisher, runtime, firewall behavior and loopback-only binding. Confirm native Credential Manager enrollment, vault file ACLs, wrong-user access denial, relocation with recovery and re-enrollment, and that the installer and app avoid writing secrets to OS logs.
- [ ] Intel macOS clean install from the actual notarized distribution. Verify Gatekeeper on a fresh quarantined copy, signature/stapling with network disconnected, bundled architecture, Keychain behavior under the current user, relocation/recovery, and proper deletion and permissions.
- [ ] Apple Silicon native install and the same checks, including arm64 build and native SQLCipher/OpenSSL identity. Test under native arm64. If universal artifacts are selected, verify both slices and test on actual devices rather than relying on translation.
- [ ] On both platforms, disconnect network after installation and repeat verified import, scan, edit, undo, export and recovery. Check that another machine cannot connect and that restarting invalidates the launch URL.
- [ ] Force termination after backup publication, during edits, during a merge, during XLSX reconciliation, and during a verified export. Verify the last committed state, stable IDs, exact archive hash, correct undo and safe treatment of partial downloads. Test low disk space, failed filesystem writes and deleted or corrupted catalog recovery with a saved code.
- [ ] Inspect installed vault and temp-directory permissions, rollback/WAL artifacts, crash and telemetry settings, saved data after uninstall, and documented deletion limits. Test reset/recovery procedures without logging keys, ordinary personal data or launch tokens.

### Native Excel and provider interoperability

- [ ] Open a selected and a full workbook in native Excel for Windows and macOS. Sort/filter protected rows, unprotect/reprotect, reorder recognized columns and confirm locked identity behavior. Save and reimport text with Unicode, leading zeros, international numbers, labels and multiline notes. Test formulas with cached text, cleared cells, deliberately removed columns, dead/stale copies, merged dependencies and explicit approval.
- [ ] Reimport synthetic vCard export into actual Apple Contacts/iCloud and Google Contacts. Verify displayed names, Unicode, phone extensions, multiple values, photos, custom labels, group behavior, UIDs and duplicate handling by re-exporting and comparing meaningful fields.
- [ ] Repeat the VCF workflow in the Google Contacts app on a supported Android device. Confirm account vs device storage, and document any OEM-app differences relevant to supported routes.
- [ ] Classic Outlook for Windows needs separate trials for the single VCF and bulk English UTF-8 CSV paths. Verify header mapping, text identifiers, address components, duplicate handling and omissions. Test new Outlook for Windows and Outlook on the web/Outlook.com separately using the CSV route. Confirm any alternate locales before claiming support. Check whether an installed Outlook for Mac version supplies a usable import route before enabling a profile.
- [ ] Verify provider menu names, supported versions, formats, batch sizes and exact before/after preservation. Record the app/OS version, fixture, export profile, expected losses and observed import outcome for each provider. Simulated tests do not establish any of these outcomes.

### Accessibility, scale and release policy

- [ ] Exercise all workflows using keyboard only and 200% browser zoom, including focus recovery after alerts, forms and destructive confirmations. Check tab order and accessible names, screen-reader announcements with NVDA or Narrator and VoiceOver, and contrast in light, dark and high-contrast modes. Test browser save prompts and a narrow viewport on supported browsers.
- [ ] Measure packaged applications on the intended lowest supported hardware, including large photos, high-degree duplicate distributions, approved bulk spreadsheet edits, destination verification and recovery under memory or disk pressure. Establish support limits and usable progress/cancellation expectations for long scans and exports.
- [ ] Review retained gaps before setting the initial release scope. Important gaps include automatic safe correction, next-unresolved navigation, persistent pair declines, standalone contact actions and user-facing cancellation. The ID-level audit separates these gaps from approved deferrals.
- [ ] Check the exact package pins, build/runtime toolchain, native crypto advisories, complete attribution and per-platform SBOM. Retain a signed checksum and release manifest. Verify authentication, permissions and recoverability against the actual build handed to testers.
- [ ] Review the temporarily public repository and build outputs for secrets or real contacts. Return to the intended distribution and repository visibility policy only with owner authorization.

## Milestone 8B prerequisites

These items are inputs to an approval decision. No installer, signing configuration, account, keys, certificate or purchase was created in 8A.

| Platform | Required inputs | Cost and access checks |
| --- | --- | --- |
| Windows | Supported Windows build runner, matching MSVC/Windows SDK, target CPU architecture, standalone installer format, and an Authenticode signer with public trust and timestamping. With Microsoft Azure Artifact Signing, obtain the approved Azure subscription/tenant, identity validation, Public Trust certificate profile and least-privilege signing role. A public CA code-signing certificate and permitted hardware or managed key storage are an alternative. Confirm publisher identity and test publisher trust and SmartScreen on a fresh device. | Artifact Signing has paid Basic and Premium tiers. Confirm local eligibility, current price, included signatures and overages before choosing; Basic has commonly been advertised around US$10/month. Public CA price, hardware/service fees and verification vary by provider. Budget Windows runner/device costs as applicable. [Microsoft setup](https://learn.microsoft.com/azure/artifact-signing/quickstart) · [Service pricing](https://azure.microsoft.com/pricing/details/artifact-signing/) |
| macOS Intel and Apple Silicon | Supported macOS build runners and Xcode tools, per-architecture or universal output, Apple Developer Program Team ID, Developer ID Application certificate, and Developer ID Installer certificate for signed PKG distribution. Configure protected notarization credentials and access without committing them. Sign bundled binaries and extensions, enable the appropriate hardened runtime, notarize and staple, and then test with fresh Gatekeeper evaluation. | Apple Developer Program membership is commonly US$99/year with regional pricing and possible waivers. Confirm current terms, legal identity, organization enrollment and any build hardware/runner costs. [Program enrollment](https://developer.apple.com/programs/enroll/) · [Notarization](https://developer.apple.com/documentation/security/notarizing_macos_software_before_distribution) |
| Both | Approve a distribution channel and signer, exact Python and native-source pins, installed directory and backup policies, versioning, signing-secret custody, emergency credential revocation and renewal. Produce clean, per-platform artifacts with archived hashes, notices and SBOM. Keep artifact-signing credentials separate from user vault recovery and from untrusted PR builds. | Obtain owner approval for paid accounts or services. This audit reviewed Microsoft setup material available in its public documentation repository. It did not independently verify regional quotes or prices at purchase. |
