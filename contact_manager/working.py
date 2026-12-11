"""Encrypted working-record revisions, history and sequential undo."""

import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timezone

from . import vcf
from .storage import Snapshot, StorageError, Vault, _database

EDITABLE = frozenset({"FN", "N", "NICKNAME", "ORG", "TITLE", "ROLE", "TEL", "EMAIL",
                      "ADR", "URL", "BDAY", "ANNIVERSARY", "IMPP", "NOTE", "CATEGORIES"})
_MAX_PATCH = 4 * 1024 * 1024

_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS working_cards (
        session_id TEXT NOT NULL REFERENCES imports(id), contact_id TEXT NOT NULL REFERENCES records(id),
        revision INTEGER NOT NULL CHECK(revision > 0), patch TEXT,
        PRIMARY KEY(session_id, contact_id))""",
    """CREATE TABLE IF NOT EXISTS review_decisions (
        session_id TEXT NOT NULL REFERENCES imports(id), fingerprint TEXT NOT NULL,
        evidence TEXT NOT NULL, PRIMARY KEY(session_id, fingerprint))""",
    """CREATE TABLE IF NOT EXISTS change_history (
        id INTEGER PRIMARY KEY, session_id TEXT NOT NULL REFERENCES imports(id),
        timestamp TEXT NOT NULL, kind TEXT NOT NULL, undone INTEGER NOT NULL DEFAULT 0,
        changes TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS change_history_session ON change_history(session_id, id)",
)


def _installed(conn) -> bool:
    return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'working_cards'").fetchone())


def has_edits(conn, session: str) -> bool:
    return _installed(conn) and bool(conn.execute(
        "SELECT 1 FROM working_cards WHERE session_id = ? AND patch IS NOT NULL LIMIT 1", (session,)
    ).fetchone())


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def _protected(prop: vcf.Property) -> bool:
    return (prop.name not in EDITABLE or bool(prop.group) or prop.text is None
            or any(key not in {"TYPE", "PREF", "VALUE"}
                   and not (not value and key in {"HOME", "WORK", "VOICE", "CELL", "FAX"})
                   for key, value in prop.parameters))


def _check_card(original: vcf.Card, card: vcf.Card):
    if ((original.start, original.end, original.version) != (card.start, card.end, card.version)
            or tuple(p for p in original.properties if _protected(p))
            != tuple(p for p in card.properties if _protected(p))):
        raise StorageError("The change would alter protected source properties.")
    required = {"N"} if card.version == "2.1" else {"N", "FN"} if card.version == "3.0" else {"FN"}
    if not required <= {prop.name for prop in card.properties if not prop.group and prop.value}:
        raise StorageError("The change would remove a required vCard property.")


def _wire(prop: vcf.Property, version: str) -> vcf.Property:
    # Validate only changed logical lines. Originals stay referenced directly.
    try:
        name = ".".join(filter(None, (prop.group, prop.name))).encode("ascii")
        params = b"".join(b";" + key.encode("ascii") + (b"=" + val if val else b"")
                          for key, val in prop.parameters)
        if any(byte in params or byte in prop.value for byte in (b"\r", b"\n", b"\x00")):
            raise ValueError
        parsed = vcf._property(name + params + b":" + prop.value, version)
        if parsed != prop:
            raise ValueError
        return parsed
    except (UnicodeError, ValueError):
        raise StorageError("The edited property cannot be represented safely.") from None


def _encode(original: vcf.Card, edited: vcf.Card) -> str | None:
    _check_card(original, edited)
    if edited.properties == original.properties:
        return None
    positions = {id(prop): i for i, prop in enumerate(original.properties)}
    pieces = []
    for prop in edited.properties:
        if id(prop) in positions:
            pieces.append(positions[id(prop)])
        else:
            if _protected(prop):
                raise StorageError("The change would rewrite protected metadata.")
            _wire(prop, edited.version)
            pieces.append([prop.group, prop.name, [[key, val.hex()] for key, val in prop.parameters],
                           prop.value.hex(), prop.text])
    result = _json(pieces)
    if len(result) > _MAX_PATCH:
        raise StorageError("This contact change exceeds the working record limit.")
    return result


def _decode(original: vcf.Card, patch: str | None) -> vcf.Card:
    if patch is None:
        return original
    try:
        if len(patch) > _MAX_PATCH:
            raise ValueError
        props = []
        used = set()
        for row in json.loads(patch):
            if type(row) is int:
                if row < 0 or row in used:
                    raise ValueError
                props.append(original.properties[row])
                used.add(row)
            else:
                group, name, params, value, body = row
                prop = vcf.Property(group, name, tuple((key, bytes.fromhex(val)) for key, val in params),
                                    bytes.fromhex(value), body)
                if _protected(prop):
                    raise ValueError
                props.append(_wire(prop, original.version))
        card = replace(original, properties=tuple(props))
        _check_card(original, card)
        return card
    except (IndexError, AttributeError, TypeError, ValueError, RecursionError):
        raise StorageError("The encrypted working contact failed integrity validation.") from None


@dataclass(frozen=True, slots=True)
class State:
    original: Snapshot
    snapshot: Snapshot
    revisions: dict[str, int]
    patches: dict[str, str | None]
    decisions: dict[str, dict]
    epoch: int
    modified: bool
    undo_available: bool
    migration_only: bool


@dataclass(frozen=True, slots=True)
class Update:
    cards: dict[str, vcf.Card]
    decisions: dict[str, dict | None]
    revisions: dict[str, int]


def _state(conn, original: Snapshot) -> State:
    cards = {}
    decisions = {}
    epoch = 0
    undo_available = False
    intent = None
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'import_setup'").fetchone():
        intent = conn.execute("SELECT intent FROM import_setup WHERE session_id = ?", (original.id,)).fetchone()
    if _installed(conn):
        cards = {key: (revision, patch) for key, revision, patch in conn.execute(
            "SELECT contact_id, revision, patch FROM working_cards WHERE session_id = ?", (original.id,))}
        decisions = {key: json.loads(evidence) for key, evidence in conn.execute(
            "SELECT fingerprint, evidence FROM review_decisions WHERE session_id = ?", (original.id,))}
        epoch, undo_available = conn.execute(
            "SELECT coalesce(max(id), 0), max(kind != 'undo' AND undone = 0) FROM change_history WHERE session_id = ?",
            (original.id,)).fetchone()
    if cards.keys() - {record.id for record in original.records}:
        raise StorageError("A working record does not belong to the verified import.")
    records = tuple(replace(record, card=_decode(record.card, cards[record.id][1]))
                    if record.id in cards else record for record in original.records)
    patches = {key: patch for key, (_, patch) in cards.items()}
    return State(original, replace(original, records=records), {key: rev for key, (rev, _) in cards.items()},
                 patches, decisions, epoch, any(patch is not None for patch in patches.values()),
                 bool(undo_available), intent == ("migration",))


def read(vault: Vault, session: str) -> State:
    with _database(vault.catalog, vault.key, "ro") as conn:
        conn.execute("BEGIN")
        original, _ = vault._verified_session(conn, session)
        return _state(conn, original)


def _store_card(conn, session, contact, revision, patch):
    conn.execute("""INSERT INTO working_cards VALUES (?, ?, ?, ?)
        ON CONFLICT(session_id, contact_id) DO UPDATE SET revision=excluded.revision, patch=excluded.patch""",
        (session, contact, revision, patch))


def _store_decision(conn, session, key, row):
    if row is None:
        conn.execute("DELETE FROM review_decisions WHERE session_id = ? AND fingerprint = ?", (session, key))
    else:
        conn.execute("""INSERT INTO review_decisions VALUES (?, ?, ?)
            ON CONFLICT(session_id, fingerprint) DO UPDATE SET evidence=excluded.evidence""",
            (session, key, _json(row)))


def _history(conn, session, kind, changes):
    timestamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    conn.execute("INSERT INTO change_history(session_id, timestamp, kind, changes) VALUES (?, ?, ?, ?)",
                 (session, timestamp, kind, _json(changes)))


def _begin(conn, vault, session, basis, epoch):
    conn.execute("BEGIN IMMEDIATE")
    # Verify the independently encrypted original within the write transaction.
    original, _ = vault._verified_session(conn, session)
    state = _state(conn, original)
    if original.sha256 != basis or (epoch is not None and state.epoch != epoch):
        raise StorageError("The workspace changed. Refresh it and review the current values.")
    if any(issue.blocking for issue in original.issues):
        raise StorageError("Resolve import integrity issues before making changes.")
    if state.migration_only:
        raise StorageError("Migration-only sessions keep their original contacts unchanged.")
    for statement in _SCHEMA:
        conn.execute(statement)
    return state


def transact(vault: Vault, session: str, basis: str, epoch: int | None, kind: str,
             prepare: Callable[[State], Update]) -> State:
    with _database(vault.catalog, vault.key, "rw") as conn, conn:
        state = _begin(conn, vault, session, basis, epoch)
        update = prepare(state)
        if update.cards.keys() != update.revisions.keys() or any(
            type(revision) is not int or revision != state.revisions.get(identifier, 0)
            for identifier, revision in update.revisions.items()
        ):
            raise StorageError("The contact revision changed. Reopen the contact and review the current values.")
        originals = {record.id: record.card for record in state.original.records}
        changes = {"cards": {}, "decisions": {}}
        for contact, card in update.cards.items():
            if contact not in originals:
                raise StorageError("The contact does not belong to this session.")
            before, after = state.patches.get(contact), _encode(originals[contact], card)
            if before != after:
                _store_card(conn, session, contact, state.revisions.get(contact, 0) + 1, after)
                changes["cards"][contact] = [before, after]
        for key, row in update.decisions.items():
            before = state.decisions.get(key)
            if before != row:
                _store_decision(conn, session, key, row)
                changes["decisions"][key] = [before, row]
        if changes["cards"] or changes["decisions"]:
            _history(conn, session, kind, changes)
        return _state(conn, state.original)


def undo(vault: Vault, session: str, basis: str, epoch: int) -> State:
    with _database(vault.catalog, vault.key, "rw") as conn, conn:
        state = _begin(conn, vault, session, basis, epoch)
        entry = conn.execute("""SELECT id, changes FROM change_history
            WHERE session_id = ? AND kind != 'undo' AND undone = 0 ORDER BY id DESC LIMIT 1""", (session,)).fetchone()
        if entry is None:
            raise StorageError("There is no change to undo.")
        id_, data = entry
        changes = json.loads(data)
        originals = {record.id: record.card for record in state.original.records}
        inverse = {"cards": {}, "decisions": {}}
        for contact, (before, after) in changes["cards"].items():
            if state.patches.get(contact) != after or contact not in originals:
                raise StorageError("The latest edit no longer matches the undo history.")
            _decode(originals[contact], before)
            _store_card(conn, session, contact, state.revisions.get(contact, 0) + 1, before)
            inverse["cards"][contact] = [after, before]
        for key, (before, after) in changes["decisions"].items():
            if state.decisions.get(key) != after:
                raise StorageError("The latest decision no longer matches the undo history.")
            _store_decision(conn, session, key, before)
            inverse["decisions"][key] = [after, before]
        conn.execute("UPDATE change_history SET undone = 1 WHERE id = ?", (id_,))
        _history(conn, session, "undo", inverse)
        return _state(conn, state.original)
