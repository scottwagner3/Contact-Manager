# Cleanup rules (155)

A = automatically correct; P = recommend and request approval; M = flag for manual review; I = ignore (preserve). Defaults are configurable. All changes logged and reversible. No automatic correction when evidence is ambiguous; defer to review. Migration-only skips optional cleanup but not integrity checks. Local-only business recognition; addresses local by default with explicit consent for narrowly scoped online lookups. International address/display formats configurable; duplicates balanced by default, user configurable, preserve unique information and resolve conflicts. Relocation from notes: ask whether to retain original. Rules below consolidate selected behavior and previously disclosed safeguards; examples are illustrative, not exhaustive.

## Names

| ID | Mode | Rule | Behavior |
|---|---|---|---|
| R001 | A | Incorrect capitalization | Correct obvious casing; preserve intentional and language-specific casing, flag uncertain cases. |
| R002 | A | Unnecessary spacing | Trim and collapse unintended spaces. |
| R003 | P | Name prefixes | Move Dr. etc. to prefix. |
| R004 | P | Name suffixes | Move Jr. etc. to suffix. |
| R005 | P | Both names in one field | Propose split into first and last. |
| R006 | P | Reversed names | Propose corrected field order. |
| R007 | P | Nicknames within names | Extract nickname. |
| R008 | P | Special capitalization | McDonald, O'Brien, particles; preserve legitimate spelling. |
| R009 | M | Missing last name | Flag; exempt business-only contacts and avoid treating mononyms as invalid. |
| R010 | P | Unusual characters and emojis | Propose removal; preserve until accepted. |

## Phone numbers

| ID | Mode | Rule | Behavior |
|---|---|---|---|
| R011 | P | Missing country code | Automatically assign +1 for valid unambiguous NANP numbers with recognized area code and no conflicting country evidence; otherwise recommend when supported or flag ambiguity. Local metadata, not online search. |
| R012 | A | Inconsistent formatting | Default international formatting +1 306 555 0123; configurable. |
| R013 | M | International dialing prefix | Flag 011/00 etc. rather than guessing origin. |
| R014 | I | Existing international number | Preserve country code; formatting rule may apply without changing digits. |
| R015 | M | Incorrect number length | Flag incomplete or invalid number. |
| R016 | A | Duplicate phone numbers within one contact | Deduplicate only equivalent number, extension, labels and metadata. |
| R017 | P | Same number with different labels | Let user retain labels or consolidate. |
| R018 | A | Phone extensions | Preserve extension; normalize only with resolved country. |
| R019 | P | Multiple numbers in one field | Suggest separate phone fields. |
| R020 | P | Incorrect field placement | Suggest extraction from notes etc.; user chooses retention. |
| R021 | A | Phone number labels | Normalize equivalent standard labels. |
| R022 | P | Alphabetical phone numbers | Suggest vanity-number conversion. |
| R023 | M | Invalid phone field content | Flag non-phone text. |
| R024 | I | Contacts without phone numbers | No warning. |
| R025 | M | Shared phone numbers across contacts | Flag; no automatic merge. |

## Email addresses

| ID | Mode | Rule | Behavior |
|---|---|---|---|
| R026 | A | Leading or trailing spaces | Trim. |
| R027 | A | Capitalized email domain | Lowercase domain. |
| R028 | A | Capitalized email username | Lowercase standard consumer addresses; custom-domain local parts require approval as previously disclosed due to case sensitivity. |
| R029 | A | Common domain spelling mistakes | Only obvious unambiguous typos of hotmail.com, gmail.com, outlook.com, icloud.com; other domains require approval; never change an already valid known alternate domain blindly. |
| R030 | P | Missing @ symbol | Suggest repair only with evidence. |
| R031 | P | Missing domain extension | Suggest likely completion. |
| R032 | A | Internal spaces | Remove when unambiguous and produces one valid address. |
| R033 | A | Duplicate emails within a contact | Deduplicate equivalent address and matching metadata. |
| R034 | P | Same email with different labels | Ask how to retain labels. |
| R035 | P | Multiple emails in one field | Separate. |
| R036 | P | Email stored in incorrect field | Extract; user chooses original retention. |
| R037 | A | Inconsistent standard email labels | Normalize equivalent standard labels. |
| R038 | M | Invalid email field content | Flag. |
| R039 | M | Shared email across contacts | Flag without merging. |
| R040 | I | Missing email address | Leave unchanged. |
| R041 | I | Email aliases | Preserve plus aliases and complete address. |

## Businesses and organizations

| ID | Mode | Rule | Behavior |
|---|---|---|---|
| R042 | P | Recognizable business in personal name field | Move to organization, preserve display name. |
| R043 | P | Business suffix detection | Recognize Ltd., Inc. etc.; propose move. |
| R044 | P | Business name split between personal fields | Propose organization. |
| R045 | P | Personal name and company combined | Separate person and company. |
| R046 | P | Company name in last name field | Move company to organization. |
| R047 | P | Duplicate organization information | Remove redundant personal name when approved. |
| R048 | P | Job title stored in name field | Extract title. |
| R049 | P | Department stored in organization field | Separate department. |
| R050 | A | Inconsistent organization capitalization | Correct obvious errors, preserve brand styling and acronyms. |
| R051 | I | Organization acronyms | Preserve. |
| R052 | P | Inconsistent company names across contacts | Suggest consistent name without conflating branches. |
| R053 | P | Business location included in company name | Preserve location when separating. |
| R054 | P | Company inferred from email domain | Suggest only; local inference. |
| R055 | P | Company information stored in notes | Extract with original retention choice. |
| R056 | M | Ambiguous business or personal name | Flag. |
| R057 | I | Business contact without personal name | Valid; exempt missing-name warning. |
| R058 | A | Unnecessary organization spacing | Trim and collapse unintended spaces. |
| R059 | I | Legal company suffix standardization | Preserve legal suffix spelling. |

## Physical addresses

| ID | Mode | Rule | Behavior |
|---|---|---|---|
| R060 | A | Unnecessary spaces | Normalize unintended spacing. |
| R061 | A | Incorrect capitalization | Correct obvious casing, respect locale. |
| R062 | A | Street suffix standardization | Apply country-specific user-selected formatting. |
| R063 | A | Street direction formatting | Normalize directional suffix only when unambiguous. |
| R064 | A | Canadian province abbreviation | Normalize per preference. |
| R065 | A | US state abbreviation | Normalize per preference. |
| R066 | A | Canadian postal code formatting | Uppercase and insert standard space. |
| R067 | A | US ZIP code formatting | Preserve leading zero and format ZIP+4. |
| R068 | A | Missing country with recognizable address | Infer only from consistent local evidence. |
| R069 | A | Inconsistent country names | Normalize recognized variants. |
| R070 | M | Conflicting address information | Flag. |
| R071 | P | Invalid postal or ZIP code | If full street/city/region known, optional consented online postal lookup and approval; otherwise flag. |
| R072 | A | Entire address stored in one field | Split only if unambiguous; otherwise review. |
| R073 | P | Apartment or unit information | Preserve unit; propose formatting. |
| R074 | A | Address information in incorrect fields | Reorganize if known; present province/state choices for ambiguous city. |
| R075 | P | Address stored in notes | Extract with original retention choice. |
| R076 | A | Duplicate addresses within one contact | Deduplicate only equivalent addresses and metadata. |
| R077 | P | Identical addresses with different labels | Ask whether to retain both. |
| R078 | P | Missing address components | Consented postal lookup for known street; for business missing street, offer online address candidates for approval; for partially complete personal street address flag manual review; never invent. |
| R079 | I | PO boxes and rural addresses | Preserve. |
| R080 | I | International address conventions | Preserve local conventions. |
| R081 | I | Contact without an address | No warning. |
| R082 | A | Inconsistent standard address labels | Normalize equivalent labels. |
| R083 | I | Shared address across contacts | Do not flag based solely on address. |

## Duplicate contacts

| ID | Mode | Rule | Behavior |
|---|---|---|---|
| R084 | A | Completely identical contacts | Merge only if all meaningful properties and metadata identical; preserve provenance and undo. |
| R085 | P | Same name and phone number | Propose merge retaining unique data. |
| R086 | P | Same name and email address | Propose merge. |
| R087 | M | Same name, different contact information | Flag. |
| R088 | P | Different names, same mobile number | Propose only with context; user resolves names. |
| R089 | M | Different names, shared home number | Flag shared number, no merge recommendation solely on that basis. |
| R090 | P | Nickname match | Propose merge with matching evidence; preserve nickname. |
| R091 | P | Minor spelling differences | Propose merge with evidence; select spelling. |
| R092 | P | Reversed name fields | Propose merge with matching phone etc. |
| R093 | M | Complementary contact information | Same name alone insufficient. |
| R094 | P | One contact contains more information | Preserve unique fields. |
| R095 | P | Conflicting phone numbers | Retain both unless user chooses otherwise. |
| R096 | P | Conflicting addresses | Show both, user resolves. |
| R097 | M | Conflicting birthdays | Require resolution before merge. |
| R098 | P | Different notes | Combine unique notes, no overwrite. |
| R099 | P | Different contact photos | User selects photo; original backup retains both. |
| R100 | P | Duplicate business contacts | Propose with matching location and phone. |
| R101 | I | Different branches of same business | Preserve separate records. |
| R102 | M | Personal and business contact overlap | Flag shared number, preserve separate records. |
| R103 | P | Multiple potential duplicates | Present group together; prevent transitive weak-match merges. |
| R104 | P | Conflicting custom fields or labels | Preserve compatible fields, resolve conflicts. |
| R105 | A | Previously declined duplicate recommendation | Suppress same recommendation for session unless relevant data changes. |

## Field organization

| ID | Mode | Rule | Behavior |
|---|---|---|---|
| R106 | P | Website stored in notes | Suggest extraction; user chooses retention. |
| R107 | A | Website stored in email field | Move only clearly identifiable URL, preserve metadata. |
| R108 | I | Missing website protocol | Leave unchanged. |
| R109 | A | Duplicate websites | Deduplicate exact equivalent with same metadata. |
| R110 | P | Birthday stored in notes | Extract with approval. |
| R111 | I | Birthday without birth year | Preserve partial date. |
| R112 | M | Ambiguous date formatting | Ask which date was intended. |
| R113 | M | Invalid calendar dates | Flag. |
| R114 | P | Anniversary stored in notes | Extract with approval. |
| R115 | P | Relationship information in name fields | Move to related-person field if supported. |
| R116 | P | Relationship information in notes | Extract with approval. |
| R117 | P | Social media profiles stored in notes | Suggest social or website field per compatibility. |
| R118 | A | Inconsistent standard field labels | Normalize equivalent standard labels. |
| R119 | I | Meaningful custom field labels | Preserve. |
| R120 | A | Missing field labels | Generic/unlabeled phone defaults to Mobile as user preference, not verified type; preserve meaningful labels. |
| R121 | P | Incorrect field labels | Review conflicts. |
| R122 | P | Repeated identical notes | Suggest removing repeated text. |
| R123 | A | Excessive whitespace in notes | Preserve paragraphs and meaningful whitespace. |
| R124 | I | Information stored in unsupported fields | Preserve raw properties; compatibility checks independent. |
| R125 | A | Empty optional fields | Remove only if semantically safe. |
| R126 | M | Multiple values in a single-value field | Flag. |
| R127 | P | Display name inconsistent with contact fields | Suggest update, preserve intentional preference. |
| R128 | P | Inconsistent display name order | Suggest configured order. |
| R129 | I | Contact group or category membership | Preserve where supported. |
| R130 | I | Contact field ordering | Preserve order and primary designations. |

## Data quality and integrity

| ID | Mode | Rule | Behavior |
|---|---|---|---|
| R131 | A | Completely empty contacts | Remove only if no meaningful standard/custom data; reversible. |
| R132 | M | Contact with only a phone number | Flag. |
| R133 | M | Contact with only an email address | Flag. |
| R134 | M | Contact with only notes | Recommend separate notes app; Copy Text, Delete Contact, Keep Contact controls. |
| R135 | M | Placeholder names | Flag. |
| R136 | A | Accidental punctuation | Remove clearly unintended punctuation only, preserve legitimate punctuation. |
| R137 | A | Invisible characters | Remove only confirmed unintended control/zero-width characters; preserve language-specific characters. |
| R138 | P | Corrupted character encoding | Suggest reversible repair if confident. |
| R139 | I | Accented and international characters | Preserve. |
| R140 | P | Malformed vCard record | Recover only unambiguous boundaries; otherwise flag. |
| R141 | P | Missing vCard version | Suggest inferred version, request approval. |
| R142 | P | Mixed vCard versions | Preserve per-record versions; flag and propose compatibility resolution. |
| R143 | P | Duplicate contact identifiers | Propose new identifier where safe, preserve references. |
| R144 | A | Missing contact identifiers | Generate internal stable ID; don't unnecessarily change exported UID. |
| R145 | A | Missing required display name | Generate from existing name/organization where unambiguous. |
| R146 | P | Corrupted contact photo | Offer deletion of photo only; preserve original backup. |
| R147 | P | Large contact photos | Offer compression, no change without approval. |
| R148 | I | Valid embedded contact photos | Preserve original bytes. |
| R149 | I | Externally linked contact photos | Preserve URL; never automatically fetch. |
| R150 | I | Missing or outdated modification timestamp | Preserve unless actual modification and format requires update. |
| R151 | I | Outdated contact information | Do not infer obsolescence. |
| R152 | M | Suspicious or malformed custom properties | Preserve, flag compatibility risk. |
| R153 | M | Excessively long contact fields | Flag, never truncate silently. |
| R154 | P | Duplicate single-value properties | Present conflicting values for selection. |
| R155 | M | Unsupported destination properties | Warn based on selected source and destination; no silent deletion. |

## Initial-release precedence
INITIAL_RELEASE_SCOPE.md supersedes conflicting rule behavior for the initial release. Preserve all 155 original rule definitions as a long-term baseline. Apply only retained/simplified behaviors, including R054 local domain inference with approval, and record deferred behavior separately.
