"""Offline provider routes and conservative vCard source evidence."""

import re
from collections import Counter
from dataclasses import asdict, dataclass


@dataclass(frozen=True, slots=True)
class Provider:
    name: str
    formats: tuple[str, ...]
    source: str
    destination: str
    help: str | None = None


_MICROSOFT = "https://support.microsoft.com/en-us/office/import-contacts-to-outlook-bb796340-b58a-46c1-90c7-b549b8f3c5f8"
_CSV_SOURCE = "Export contacts as CSV from People. CSV source import is outside the app's supported vCard and workbook workflows."
_CSV_DESTINATION = "Open People, choose Manage contacts, then Import contacts and select the UTF-8 CSV. Use the English headers in the sample mapping."
PROVIDERS = {
    "generic": Provider("Generic vCard", ("vcf-original", "vcf3"),
                        "Export contacts as a .vcf file from the source application.",
                        "Choose the receiving application's vCard import command. Check which vCard versions it accepts."),
    "icloud": Provider("Apple Contacts / iCloud", ("vcf3",),
                       "In Contacts on iCloud.com, select your contacts and choose Export vCard from the actions menu.",
                       "In Contacts on iCloud.com, open the actions menu and choose Import vCard. Import into Contacts before organizing lists.",
                       "https://support.apple.com/guide/icloud/import-export-and-print-contacts-mmfba748b2/icloud"),
    "google": Provider("Google Contacts", ("vcf3",),
                       "In Google Contacts, choose Export and choose the vCard format.",
                       "In Google Contacts on the web, choose Import, then Select file, and choose the vCard.",
                       "https://support.google.com/contacts/answer/151473?hl=en"),
    "android": Provider("Android (Google Contacts app)", ("vcf3",),
                         "In the Google Contacts app, use Fix & manage or Organize, then Export to file and save a .vcf.",
                         "In the Google Contacts app, open Fix & manage or Organize, then Import from file. Confirm the destination account or device. Other Android apps can differ.",
                         "https://support.google.com/contacts/answer/1069522?hl=en"),
    "outlook-classic": Provider("Classic Outlook for Windows", ("csv-outlook", "vcf3"),
                                 "Use a saved individual vCard. Classic Outlook can also export CSV, which this app does not import.",
                                 "For bulk CSV, use File → Open & Export → Import/Export, choose Import from another program or file, then Comma Separated Values and Contacts. For a single vCard, choose Import a vCard file instead. Review duplicate handling and field mapping.",
                                 _MICROSOFT),
    "outlook-new": Provider("New Outlook for Windows", ("csv-outlook",), _CSV_SOURCE, _CSV_DESTINATION, _MICROSOFT),
    "outlook-web": Provider("Outlook on the web / Outlook.com", ("csv-outlook",), _CSV_SOURCE, _CSV_DESTINATION, _MICROSOFT),
    "outlook-mac": Provider("Outlook for Mac", (),
                              "Use an individual .vcf only if your installed Outlook version can export one.",
                              "Check the contact import options in your installed Outlook for Mac. This app has no Outlook for Mac compatibility profile."),
    "outlook": Provider("Outlook (version unspecified)", (),
                          "Inspect the actual source file and select the Outlook product where known.",
                          "Choose the exact Outlook product before exporting to Outlook."),
    "unknown": Provider("Unknown provider", (), "Use a saved vCard from the source application.",
                          "Choose the destination application or Generic vCard before exporting."),
}
FORMAT_LABELS = {"vcf-original": "vCard · preserve current versions", "vcf3": "vCard 3.0",
                 "csv-outlook": "Outlook CSV · English headers, UTF-8"}


def catalog():
    return {"providers": {key: asdict(provider) for key, provider in PROVIDERS.items()}, "formats": FORMAT_LABELS}


_PRODUCERS = (
    (re.compile(r"^-//Apple (?:Inc\.|Computer, Inc\.)//[^/]+//[A-Za-z-]+$", re.I), "icloud"),
    (re.compile(r"^-//Google (?:Inc\.|LLC)//Google Contacts[^/]*//[A-Za-z-]+$", re.I), "google"),
    (re.compile(r"^-//Google (?:Inc\.|LLC)//Android[^/]*//[A-Za-z-]+$", re.I), "android"),
    (re.compile(r"^-//Microsoft Corporation//(?:Microsoft )?Outlook[^/]*//[A-Za-z-]+$", re.I), "outlook"),
)


def _family(provider):
    return "outlook" if provider.startswith("outlook-") else provider


_CARD_MARKER_ISSUES = frozenset({"nested-or-unclosed-record", "unclosed-record", "record-count-limit", "missing-version",
                                "duplicate-version", "unsupported-version", "misplaced-version", "invalid-component",
                                "invalid-property", "invalid-parameter", "invalid-binary-value", "ambiguous-encoding",
                                "invalid-quoted-printable", "unsupported-encoding", "missing-required-property",
                                "orphan-continuation", "logical-line-limit"})


def source_report(snapshot, selected):
    versions = Counter()
    marked = Counter()
    apple_style = legacy = groups = photos = 0
    other_producer = False
    for record in snapshot.records:
        card = record.card
        versions[card.version] += 1
        candidates = set()
        for prop in card.properties:
            if prop.name == "PRODID" and not prop.group and not prop.parameters and prop.text and len(prop.text) <= 256:
                producer = next((key for pattern, key in _PRODUCERS if pattern.fullmatch(prop.text)), None)
                if producer:
                    candidates.add(producer)
                else:
                    other_producer = True
        marked.update(candidates)
        apple_style += any(prop.name.startswith(("X-AB", "X-APPLE-")) for prop in card.properties)
        legacy += any(key in {"CHARSET", "ENCODING"} for prop in card.properties if prop.text is not None
                      for key, _ in prop.parameters)
        groups += any(prop.group or prop.name == "MEMBER" for prop in card.properties)
        photos += any(prop.name == "PHOTO" for prop in card.properties)
    recognised = next(iter(marked)) if len(marked) == 1 and not other_producer else None
    conflict = bool(recognised and selected not in {"generic", "unknown"} and _family(selected) != recognised)
    if recognised:
        message = "A recognised producer marker suggests the file's origin. It does not prove which account or application exported every record."
    elif len(marked) > 1 or marked and other_producer:
        message = "Producer markers are mixed. The source remains undetermined."
    elif apple_style:
        message = "Apple-style properties are present. They may have been copied between providers."
    else:
        message = "The file has no conclusive provider marker."
    return {"format": "vCard" if versions or any(issue.code in _CARD_MARKER_ISSUES for issue in snapshot.issues) else "Unrecognised",
            "versions": dict(sorted(versions.items())), "provider": recognised, "marked": sum(marked.values()),
            "message": message, "mismatch": conflict, "legacyTextCards": legacy, "linkedCards": groups, "photoCards": photos}
