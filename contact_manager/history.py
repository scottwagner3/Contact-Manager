"""Private, paged views of encrypted before/after changesets."""

import json
import re

from . import working
from .merge_actions import _property_view
from .storage import StorageError, Vault, _database

KINDS = {"manual", "review", "automatic", "merge", "spreadsheet", "settings", "undo",
         "restore_contact", "restore_session", "create", "delete", "duplicate", "duplicate_decision"}
_PAGE = 20


def _number(value: str) -> int:
    if not re.fullmatch(r"[1-9][0-9]{0,8}", value):
        raise StorageError("Choose a valid history item or page.")
    return int(value)


def _names(data, identifier):
    return next((prop.text for prop in data[identifier].properties if prop.name == "FN" and prop.text),
                "Original contact")


def _decode(originals, contact, pair):
    original = originals.get(contact)
    if original is None:
        raise StorageError("A changeset refers to a contact outside this session.")
    refs = originals if any(pair) else None
    return tuple(working._decode(original, patch, refs) for patch in pair)


def _matches(entry, originals, query):
    if query in json.dumps(entry.get("detail", {}), ensure_ascii=False).casefold():
        return True
    if query in json.dumps(entry["decisions"], ensure_ascii=False).casefold():
        return True
    for contact, pair in entry["cards"].items():
        if query in contact or any(query in prop.text.casefold() for card in _decode(originals, contact, pair)
                                   for prop in card.properties if prop.text is not None and prop.name != "PHOTO"):
            return True
    return False


def _summary(identifier, timestamp, kind, undone, entry):
    return {"id": identifier, "timestamp": timestamp, "kind": kind, "undone": bool(undone),
            "contactCount": len(entry["cards"]), "decisionCount": len(entry["decisions"]),
            "detail": entry.get("detail", {})}


def page(vault: Vault, session: str, filters: dict[str, str]) -> dict:
    kind, contact, query = (filters.get(key, "") for key in ("kind", "contact", "search"))
    number = _number(filters.get("page", "1"))
    if (kind and kind not in KINDS or contact and not re.fullmatch(r"[0-9a-f-]{36}", contact) or len(query) > 200):
        raise StorageError("Choose valid history filters.")
    query = query.strip().casefold()
    offset = (number - 1) * _PAGE
    total = 0
    rows = []
    with _database(vault.catalog, vault.key, "ro") as conn:
        conn.execute("BEGIN")
        snapshot, _ = vault._verified_session(conn, session)
        originals = {record.id: record.card for record in snapshot.records}
        originals.update(working._membership(conn, snapshot)[0])
        if working._installed(conn):
            for identifier, timestamp, label, undone, data in conn.execute(
                "SELECT id, timestamp, kind, undone, changes FROM change_history "
                "WHERE session_id = ? AND (? = '' OR kind = ?) ORDER BY id DESC", (session, kind, kind)
            ):
                entry = json.loads(data)
                if contact and contact not in entry["cards"] and not any(
                    row and (row.get("contact") == contact or contact in row.get("contacts", ()))
                    for pair in entry["decisions"].values() for row in pair
                ):
                    continue
                if query and query not in label and not _matches(entry, originals, query):
                    continue
                if offset <= total < offset + _PAGE:
                    rows.append(_summary(identifier, timestamp, label, undone, entry))
                total += 1
    return {"events": rows, "total": total, "pageSize": _PAGE}


def _decision(row):
    if row is None:
        return None
    return {key: row.get(key) for key in ("contact", "status", "rule", "reason", "choice", "changes")}


def event(vault: Vault, session: str, filters: dict[str, str]) -> dict:
    identifier = _number(filters.get("id", ""))
    number = _number(filters.get("page", "1"))
    with _database(vault.catalog, vault.key, "ro") as conn:
        conn.execute("BEGIN")
        original, _ = vault._verified_session(conn, session)
        row = conn.execute("SELECT timestamp, kind, undone, changes FROM change_history WHERE session_id = ? AND id = ?",
                           (session, identifier)).fetchone() if working._installed(conn) else None
        if row is None:
            raise StorageError("That changeset does not belong to this session.")
        timestamp, kind, undone, data = row
        entry = json.loads(data)
        originals = {record.id: record.card for record in original.records}
        originals.update(working._membership(conn, original)[0])
        contacts = sorted(entry["cards"])
        start = (number - 1) * _PAGE
        details = []
        for contact in contacts[start:start + _PAGE]:
            before, after = _decode(originals, contact, entry["cards"][contact])
            merges = entry.get("merges", {}).get(contact, (None, None))
            present_before, present_after = entry.get("presence", {}).get(contact, (True, True))
            details.append({"contact": contact, "name": _names(originals, contact),
                            "before": [_property_view(prop) for prop in before.properties] if present_before else [],
                            "after": [_property_view(prop) for prop in after.properties] if present_after else [],
                            "beforeSurvivor": merges[0], "afterSurvivor": merges[1]})
        decisions = list(entry["decisions"].values())
        # A full restore may affect many decisions. Page those as well.
        return {**_summary(identifier, timestamp, kind, undone, entry), "contacts": details,
                "decisions": [[_decision(before), _decision(after)] for before, after in decisions[start:start + _PAGE]],
                "pageSize": _PAGE, "page": number}
