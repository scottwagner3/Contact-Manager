# Milestone 1 dependency audit

Reviewed on 2026-12-09 for development on Python 3.12 and Node.js 24. The frontend uses a pinned npm lockfile. The Python feasibility dependencies and their transitive dependencies are hash-pinned and installed as wheels. The HTTP server and test runner use the Python standard library. Review distribution notices and repeat the advisory checks for the exact artifacts before shipping.

## Foundation and spike inventory

| Dependency and reviewed version | License | Source and decision |
| --- | --- | --- |
| React and React DOM 19.3.1, Scheduler 0.28.0 | MIT | Registry tarballs and locked dependency metadata. React mounts one local view, React DOM renders it, and Scheduler comes through React DOM. Keep upstream attribution with any distributed bundle. [React source](https://github.com/facebook/react) |
| TypeScript 5.9.3 | Apache-2.0 | Locked compiler used for type checking. The npm tarball provides the compiler and license notices. [TypeScript source](https://github.com/microsoft/TypeScript) |
| `@types/react` 19.3.3, `@types/react-dom` 19.3.0, `csstype` 3.2.4 | MIT | Locked declaration files used at build time. DOM declarations use React types, which pull in CSS types. [DefinitelyTyped](https://github.com/DefinitelyTyped/DefinitelyTyped) · [CSSType](https://github.com/frenic/csstype) |
| esbuild 0.28.2 and matching optional `@esbuild/*` platform packages | MIT | Registry lockfile enumerates native packages by OS and CPU. The build uses the installed native executable. Installation with lifecycle scripts disabled was verified on Linux x86-64. [esbuild source](https://github.com/evanw/esbuild) |
| vObject 0.9.12 | Apache-2.0 | Wheel license and source inspected. `base.py` unfolds logical lines, handles quoted-printable and reorders properties during serialization. `vcard.py` has a vCard 3.0 behavior and photo handling. Mixed input parses in the tested cases, with confirmed serialization differences. Candidate for structured interpretation during future evaluation. [vObject source](https://github.com/py-vobject/vobject) |
| python-dateutil 4.0.0, pytz 2026.6, six 1.17.0, tzdata 2026.6 | BSD-3-Clause, MIT, MIT, Apache-2.0 plus public-domain IANA data, respectively | Matched locked versions to wheel metadata and license notices. These support vObject's date/time and compatibility paths. [vObject wheel metadata](https://pypi.org/project/vobject/0.9.12/) · [tzdata license](https://github.com/python/tzdata/blob/master/LICENSE) |
| sqlcipher3 0.6.5, built with SQLCipher 4.20.0 Community on tested Linux wheel | Binding has a zlib-style license, SQLCipher Community has BSD-style terms | Reviewed the binding's tagged build recipe and license and the SQLCipher Community notice. The recipe compiles the amalgamation with `SQLITE_HAS_CODEC` and bundles a crypto provider for wheels. PyPI lists CPython 3.12 wheels for Linux, Windows and macOS. Used for synthetic spikes only. [Binding build recipe](https://github.com/coleifer/sqlcipher3/blob/0.6.5/setup.py) · [Binding license](https://github.com/coleifer/sqlcipher3/blob/0.6.5/LICENSE) · [SQLCipher license](https://github.com/sqlcipher/sqlcipher/blob/v4.20.0/LICENSE.md) · [Wheel inventory](https://pypi.org/project/sqlcipher3/0.6.5/#files) |
| OpenSSL 3.6.0, embedded in the tested Linux SQLCipher wheel | Apache-2.0 | SQLCipher reported this version via `PRAGMA cipher_provider_version`. The OpenSSL advisory for CVE-2025-15467 lists 3.6.0 as affected on paths that parse untrusted CMS data. The spike uses SQLCipher's database primitives with synthetic input and does not invoke CMS. Treat the wheel as feasibility-only. Select a patched, maintained build and inventory crypto libraries on each target before integrating persistent storage. [OpenSSL license](https://github.com/openssl/openssl/blob/openssl-3.6.0/LICENSE.txt) · [Vendor advisory](https://openssl-library.org/news/secadv/20260127.txt) |

The npm lockfile audit and pip-audit over the six Python pins returned zero registry advisories. These checks look up package versions. The separate native-provider check found the OpenSSL advisory above. The older `sqlcipher3-binary` 0.6.0 release offered a Linux x86-64 wheel for Python 3.12, so the feasibility matrix uses `sqlcipher3` with published wheels across all three OS families. The GitHub CI definitions use pinned commits for Checkout, Setup Python and Setup Node, each distributed under MIT.

## Roadmap candidates and references

These are initial source and license screens for components outside the implemented foundation. No reference code was copied. No compatibility, security, or license clearance for integration is implied by the screen.

| Candidate | Assessment |
| --- | --- |
| phonenumbers 9.0.45 | Apache-2.0 package for local number parsing and metadata. Revisit when phone rules are authorized and verify metadata attribution and offline operation. [Source](https://github.com/daviddrysdale/python-phonenumbers) |
| RapidFuzz 3.14.7 | MIT package with native wheels. Revisit similarity and performance once duplicate review is authorized. Similarity scores supply evidence for review. [Source](https://github.com/rapidfuzz/RapidFuzz) |
| openpyxl 3.1.5 | MIT Python workbook reader/writer. Review ZIP/XML bounds, formulas with missing caches, transitive dependencies and platform tests when workbook support is authorized. [Source](https://foss.heptapod.net/openpyxl/openpyxl) |
| FastAPI, Tailwind, pytest, Playwright | FastAPI and Tailwind are MIT. pytest is MIT and Playwright is Apache-2.0. Standard-library HTTP and tests, local CSS, and an installed Chromium smoke check cover the milestone. Revisit frameworks and browser automation when project needs justify the extra dependencies. [FastAPI](https://github.com/fastapi/fastapi) · [Tailwind](https://github.com/tailwindlabs/tailwindcss) · [pytest](https://github.com/pytest-dev/pytest) · [Playwright](https://github.com/microsoft/playwright) |
| OrganizeContacts | MIT reference for modeled-field round trips and a C# desktop workflow. Its stated round trips do not establish exact original-byte preservation for our fixtures. [Source and license](https://github.com/SysAdminDoc/OrganizeContacts) |
| nesiler/vcard-editor | MIT Python GUI reference with vCard and iOS-oriented output. Platform and preservation behavior need independent testing before any reuse. [Source and license](https://github.com/nesiler/vcard-editor) |
| brookite/pyvcard | MIT. Upstream describes its parser as early alpha, and the project name did not resolve on PyPI. Candidate for a future comparison against the preservation corpus. [Source and license](https://github.com/brookite/pyvcard) |
| CardFile2 | GPL-3.0 reference for a 3.0-focused editor with grouped and repeated fields. No code reuse. [Source and license](https://github.com/wdbm/CardFile2) |
| cardindex | Offline CLI with a forgiving parser and a normalizing rewrite. No reuse license verified. [Source](https://github.com/soplinger/cardindex) |

## Milestone 2 encrypted storage and independent validation

The upstream `sqlcipher3` 0.6.5 wheel remains a historical feasibility artifact. The runtime build combines the tagged Python binding with the latest SQLCipher Community release inspected for this milestone, **4.21.0**, and the most recent OpenSSL 3.5 LTS release available at review, **3.5.10**. OpenSSL fixed CVE-2025-15467 in earlier maintenance releases. The build verifies SHA-256 for each source archive, generates the current SQLCipher amalgamation, and links OpenSSL statically by archive path. SQLite loadable extensions are disabled and SQLite temporary data is configured for memory. Storage verifies the exact runtime SQLCipher and crypto-provider versions in an in-memory probe before opening any vault. Licenses and applicable notices are included with the local build. Maintain the pins and revisit native advisories on update. [SQLCipher release](https://github.com/sqlcipher/sqlcipher/releases/tag/v4.21.0) · [OpenSSL release](https://github.com/openssl/openssl/releases/tag/openssl-3.5.10) · [Advisory](https://openssl-library.org/news/secadv/20260127.txt)

| Dependency | License and use |
| --- | --- |
| keyring 25.7.0 | MIT. Explicit macOS Security.framework and Windows Credential Manager backends. The implementation calls native APIs through ctypes or pywin32-ctypes. |
| pywin32-ctypes 0.2.3 | BSD-3-Clause. Platform API bridge for Windows credentials. |
| jaraco.classes 3.4.0, jaraco.context 6.1.2, jaraco.functools 4.6.0, more-itertools 11.2.1 | MIT. Transitive support for keyring. |
| setuptools 84.2.1 | MIT. Build-time packaging tool for the patched SQLCipher extension. |
| vObject 0.9.12 and existing date/time dependencies | Independent reimport and comparison of vCard structure. The export writer uses original byte ranges. It does not call vObject's serializer. |

The contact CLI works offline after installation. The build tool requires a native compiler, Make and Perl. Native runtime version checks and the package audit cover different artifacts. See the source pins in [tools/build_sqlcipher.py](tools/build_sqlcipher.py) and the hashed Python dependency lock in [requirements-storage.txt](requirements-storage.txt).

## Milestone 3B offline telephone metadata

Adopted `phonenumbers==9.0.45`, the current PyPI release inspected for this batch. It is the Apache-2.0 Python port of Google's libphonenumber and declares no runtime dependencies. The platform-independent wheel was SHA-256 verified against the pinned lock before installation. The wheel includes its license and generated national numbering-plan metadata. Retain the notice with redistributed artifacts. The scan uses bundled metadata through parsing, region/type validation, formatting, and keypad conversion. These operations require no network access and do not establish reachability or ownership. PyPI and the full pinned `pip-audit` run reported no known advisories. [PyPI release](https://pypi.org/project/phonenumbers/9.0.45/) · [Source and license](https://github.com/daviddrysdale/python-phonenumbers)

Email and postal rules use the Python standard library. Postal formatting implements a limited local subset of the Canadian and US addressing conventions, with syntax checks and Canadian provincial prefix consistency. There is no external postal dataset or lookup. [Canada Post addressing standards](https://www.canadapost-postescanada.ca/cpc/en/support/articles/addressing-guidelines/civic-address.page) · [USPS Publication 28](https://pe.usps.com/text/pub28/welcome.htm)

## Milestone 5 spreadsheet processing

| Pin | License and role |
| --- | --- |
| `openpyxl==3.1.5` | MIT. Writes literal text cells, Excel tables, protection and comments. Application imports do not call `openpyxl.load_workbook` on uploaded files. The hash-pinned wheel includes its license. [PyPI release](https://pypi.org/project/openpyxl/3.1.5/) |
| `et-xmlfile==2.0.0` | MIT, with PSFL notices for ElementTree-derived portions. Transitive XML writer used by openpyxl. The wheel ships both notices. [PyPI release](https://pypi.org/project/et-xmlfile/2.0.0/) |
| `defusedxml==0.7.1` | PSFL. Parses the limited set of OOXML data parts and rejects DTDs, entities and external references. The wheel includes its license. [PyPI release](https://pypi.org/project/defusedxml/0.7.1/) |

All three platform-independent wheel hashes were checked during installation. `pip-audit` 2.10.1 over the complete hash-pinned storage requirements reported no known advisories. The npm lockfile audit reported zero vulnerabilities. Keep the bundled notices when distributing the app.

The application checks ZIP entry names, compression, sizes and relationships before reading bounded worksheet XML from memory. The independent reader verifies generated workbooks and accepts compatible worksheets, shared strings and supported cached text only. It does not evaluate formulas, resolve links or read embedded attachments. Raw CSV uses the standard-library CSV writer and retains literal original values behind an explicit unsafe-opening warning. The checks apply to the pinned versions and the supported workbook format.

## Milestone 8A pre-release review

The npm lockfile and hash-pinned Python storage requirements reported no known package advisories. The release audit also inspected the upstream 3.5 LTS OpenSSL tags, stable SQLCipher release, and Python binding tags directly. As of December 11, 2026 the audited pins were the latest published 3.5 LTS patch and stable SQLCipher release observed in those sources. SQLCipher 5 was a release candidate. The Cloud Linux build reported `sqlcipher3 0.6.5+contactmanager.1`, `4.21.0 community`, OpenSSL `3.5.10` and embedded SQLite `3.54.1`. Compile options confirmed `OMIT_LOAD_EXTENSION` and `TEMP_STORE=3`. Package audits do not cover the native amalgamation, host runtimes, the browser, or an eventual installer. Compare all exact bundled versions against current advisories when artifacts are built. [SQLCipher releases](https://github.com/sqlcipher/sqlcipher/releases) · [OpenSSL 3.5.10 security release](https://github.com/openssl/openssl/releases/tag/openssl-3.5.10) · [Binding tags](https://github.com/coleifer/sqlcipher3/tags)

The locally installed binding includes its upstream license plus the SQLCipher and OpenSSL license files. Runtime wheel notices were present for vObject, phonenumbers, defusedxml, openpyxl, et-xmlfile, python-dateutil, pytz, six and tzdata. Windows and macOS keyring dependencies are hash-pinned with platform markers. Installed native runtime contents still need checking on those platforms. React, React DOM and Scheduler are shipped as a bundled browser asset. TypeScript, esbuild, npm, the standalone test runner and feasibility-only wheels should be accounted for as build or test inputs when they are absent from the installed runtime. If the release bundles Python, setuptools or another tool, include the relevant upstream and vendored notices.

Before redistribution, produce an SBOM and third-party notice inventory for each exact artifact. Verify MIT, BSD, PSFL, Apache-2.0 and zlib conditions as applicable, preserve copyright and attribution, retain the required time-zone data notices, record local modifications to the SQLCipher binding, and verify system runtime redistribution terms such as the applicable Windows CRT. Check notice availability after installation and confirm the final artifacts on the target OS. [Release-readiness checklist](RELEASE_READINESS.md)
