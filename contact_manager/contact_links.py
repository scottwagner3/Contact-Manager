"""Preserve provider identity and membership links during contact membership changes."""

import re
from urllib.parse import unquote

from .contact_fields import split_value, unescape
from .storage import StorageError

_PROVIDER_IDS = {"UID", "X-ABUID", "X-ADDRESSBOOKSERVER-UID", "X-UID", "X-ANDROID-ID",
                 "X-GOOGLE-CONTACT-ID", "X-MICROSOFT-CONTACT-ID"}
_COPY_EXCLUDED = _PROVIDER_IDS | {"SOURCE", "REV", "CLIENTPIDMAP"}
_MEMBERS = {"MEMBER", "X-ADDRESSBOOKSERVER-MEMBER"}
_REFERENCES = _MEMBERS | {"RELATED"}
_GROUP_KINDS = {"KIND", "X-ADDRESSBOOKSERVER-KIND"}
_APPLE_ABUID = re.compile(r"([a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}):ab(?:person|group)")


def _custom_identifier(name):
    return name.startswith("X-") and name.rsplit("-", 1)[-1] in {"ID", "UID", "GUID", "PID"}


def _key(value):
    value = unescape(value).strip().casefold()
    if value.startswith("mailto:"):
        mailbox = unquote(value.removeprefix("mailto:").partition("?")[0]).casefold()
        return "mailto:" + mailbox
    return value.removeprefix("urn:uuid:")


def _text_relationship(prop):
    return prop.name == "RELATED" and tuple(value.strip(b'"').upper() for key, value in prop.parameters
                                           if key == "VALUE") == (b"TEXT",)


def check_deletions(records, removed):
    """Check all remaining working contacts, including those outside a selected workbook."""
    if not removed:
        return
    removed = set(removed)
    targets = set()
    mailboxes = set()
    opaque_identity = False
    for record in records:
        if record.id not in removed:
            continue
        for prop in record.card.properties:
            if prop.name in _PROVIDER_IDS or prop.name == "SOURCE" or _custom_identifier(prop.name):
                if prop.text is None:
                    opaque_identity = True
                elif key := _key(prop.text):
                    targets.add(key)
                    if prop.name == "X-ABUID" and (match := _APPLE_ABUID.fullmatch(key)):
                        targets.add(match[1])
            elif prop.name == "EMAIL" and prop.text:
                mailboxes.add("mailto:" + _key(prop.text))
    if not (targets or mailboxes or opaque_identity):
        return

    for record in records:
        if record.id in removed:
            continue
        for prop in record.card.properties:
            if prop.name not in _REFERENCES:
                continue
            if prop.text is None or (opaque_identity and prop.text.strip() and not _text_relationship(prop)):
                raise StorageError("A working contact has an unresolved provider reference. Keep the linked contacts.")
            values = [prop.text]
            if prop.name in _MEMBERS and "," in prop.text:
                values.extend(split_value(prop.text, ","))
            keys = {_key(value) for value in values}
            if keys & targets or not _text_relationship(prop) and keys & mailboxes:
                raise StorageError("Another working contact references a contact being deleted. Keep the linked contacts.")


def copy_properties(card):
    for prop in card.properties:
        if prop.name in _MEMBERS or prop.name in _GROUP_KINDS and (
            prop.text is None or _key(prop.text) == "group"
        ):
            raise StorageError("Group membership cannot be copied safely. Keep the original group.")
        if ((prop.name == "RELATED" and not _text_relationship(prop))
                or any(key == "PID" for key, _ in prop.parameters)
                or prop.name in _COPY_EXCLUDED and (prop.group or prop.text is None)
                or prop.name not in _COPY_EXCLUDED and _custom_identifier(prop.name)):
            raise StorageError("This contact has linked or unrecognized provider identifiers and cannot be copied safely.")
    return tuple(prop for prop in card.properties if prop.name not in _COPY_EXCLUDED)
