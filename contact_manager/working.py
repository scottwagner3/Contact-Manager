"""Encrypted working-record revisions, history and sequential undo."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone

from . import contact_links, preferences, vcf
from .storage import Record, Snapshot, StorageError, Vault, _database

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
    """CREATE TABLE IF NOT EXISTS session_merges (
        session_id TEXT NOT NULL REFERENCES imports(id), source TEXT NOT NULL REFERENCES records(id),
        survivor TEXT NOT NULL REFERENCES records(id), CHECK(source != survivor),
        PRIMARY KEY(session_id, source))""",
    """CREATE TABLE IF NOT EXISTS spreadsheet_membership (
        session_id TEXT NOT NULL REFERENCES imports(id), contact_id TEXT NOT NULL REFERENCES records(id),
        baseline BLOB, present INTEGER NOT NULL CHECK(present IN (0, 1)),
        PRIMARY KEY(session_id, contact_id))""",
)


def _installed(conn) -> bool:
    return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'working_cards'").fetchone())


def _merges(conn, session: str) -> dict[str, str]:
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'session_merges'").fetchone() is None:
        return {}
    return dict(conn.execute("SELECT source, survivor FROM session_merges WHERE session_id = ?", (session,)))


def _membership(conn, original: Snapshot) -> tuple[dict[str, vcf.Card], set[str]]:
    expected = set(row[0] for row in conn.execute(
        "SELECT id FROM records WHERE session_id = ? AND ordinal < 0 AND start = -1 AND end = -1", (original.id,)))
    originals = {record.id for record in original.records}
    added = {}
    removed = set()
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'spreadsheet_membership'").fetchone():
        for key, baseline, present in conn.execute(
            "SELECT contact_id, baseline, present FROM spreadsheet_membership WHERE session_id = ?", (original.id,)
        ):
            if baseline is not None and key in expected:
                inspection = vcf.inspect(baseline)
                if not inspection.exportable or len(inspection.cards) != 1:
                    raise StorageError("An added contact baseline failed integrity validation.")
                added[key] = inspection.cards[0]
            elif baseline is not None or key not in originals:
                raise StorageError("Working contact membership does not match the verified index.")
            if not present:
                removed.add(key)
    if added.keys() != expected:
        raise StorageError("An added contact baseline is missing.")
    return added, removed


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def _protected(prop: vcf.Property) -> bool:
    return (prop.name not in EDITABLE or bool(prop.group) or prop.text is None
            or any(key not in {"TYPE", "PREF", "VALUE"}
                   and not (not value and key in {"HOME", "WORK", "VOICE", "CELL", "FAX"})
                   for key, value in prop.parameters))


def _check_card(original: vcf.Card, card: vcf.Card, *, preserve_protected: bool = True):
    if ((original.start, original.end, original.version) != (card.start, card.end, card.version)
            or preserve_protected and tuple(p for p in original.properties if _protected(p))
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


def _encode(original: vcf.Card, edited: vcf.Card, sources: dict[str, vcf.Card]) -> str | None:
    _check_card(original, edited, preserve_protected=not sources)
    if edited.properties == original.properties:
        return None
    positions = {id(prop): i for i, prop in enumerate(original.properties)}
    references = {id(prop): [identifier, i] for identifier, card in sources.items()
                  for i, prop in enumerate(card.properties)}
    pieces = []
    for prop in edited.properties:
        if id(prop) in positions:
            pieces.append(positions[id(prop)])
        elif id(prop) in references:
            pieces.append(references[id(prop)])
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


def _decode(original: vcf.Card, patch: str | None, sources: dict[str, vcf.Card] | None = None) -> vcf.Card:
    if patch is None:
        return original
    try:
        if len(patch) > _MAX_PATCH:
            raise ValueError
        props = []
        used = set()
        remote = set()
        for row in json.loads(patch):
            if type(row) is int:
                if row < 0 or row in used:
                    raise ValueError
                props.append(original.properties[row])
                used.add(row)
            elif isinstance(row, list) and len(row) == 2:
                identifier, index = row
                if not sources or identifier not in sources or type(index) is not int or index < 0:
                    raise ValueError
                reference = (identifier, index)
                if reference in remote:
                    raise ValueError
                props.append(sources[identifier].properties[index])
                remote.add(reference)
            else:
                group, name, params, value, body = row
                prop = vcf.Property(group, name, tuple((key, bytes.fromhex(val)) for key, val in params),
                                    bytes.fromhex(value), body)
                if _protected(prop):
                    raise ValueError
                props.append(_wire(prop, original.version))
        card = replace(original, properties=tuple(props))
        _check_card(original, card, preserve_protected=not sources)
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
    merged: dict[str, str] = field(default_factory=dict)
    added: dict[str, vcf.Card] = field(default_factory=dict)
    removed: set[str] = field(default_factory=set)
    configuration: preferences.Session = field(default_factory=preferences.Session)

    def baselines(self) -> dict[str, vcf.Card]:
        return {**{record.id: record.card for record in self.original.records}, **self.added}


@dataclass(frozen=True, slots=True)
class Update:
    cards: dict[str, vcf.Card]
    decisions: dict[str, dict | None]
    revisions: dict[str, int]
    merges: dict[str, str | None] = field(default_factory=dict)
    detail: dict = field(default_factory=dict)
    presence: dict[str, bool] = field(default_factory=dict)
    additions: dict[str, bytes] = field(default_factory=dict)


def _sources(originals: dict[str, vcf.Card], merged: dict[str, str]) -> dict[str, dict[str, vcf.Card]]:
    result: dict[str, dict[str, vcf.Card]] = {}
    for source, survivor in merged.items():
        if (source not in originals or survivor not in originals or survivor in merged
                or originals[source].version != originals[survivor].version):
            raise StorageError("The saved merge dependencies are invalid.")
        result.setdefault(survivor, {})[source] = originals[source]
    return result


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
            "SELECT coalesce(max(id), 0), max(kind NOT IN ('undo', 'settings') AND undone = 0) "
            "FROM change_history WHERE session_id = ?",
            (original.id,)).fetchone()
    added, removed = _membership(conn, original)
    originals = {**{record.id: record.card for record in original.records}, **added}
    if cards.keys() - originals.keys():
        raise StorageError("A working record does not belong to the verified import.")
    merged = _merges(conn, original.id)
    if removed.intersection(merged) or removed.intersection(merged.values()):
        raise StorageError("A removed contact is still part of a merge.")
    sources = _sources(originals, merged)
    decoded = {key: _decode(originals[key], patch, sources.get(key)) for key, (_, patch) in cards.items()}
    records = tuple(Record(key, decoded.get(key, baseline)) for key, baseline in originals.items()
                    if key not in merged and key not in removed)
    patches = {key: patch for key, (_, patch) in cards.items()}
    return State(original, replace(original, records=records), {key: rev for key, (rev, _) in cards.items()},
                 patches, decisions, epoch, bool(merged or removed.difference(added) or added.keys() - removed)
                 or any(patch is not None for patch in patches.values()),
                 bool(undo_available), intent == ("migration",), merged, added, removed,
                 preferences.session(conn, original.id))


def read(vault: Vault, session: str) -> State:
    with _database(vault.catalog, vault.key, "ro") as conn:
        conn.execute("BEGIN")
        original, _ = vault._verified_session(conn, session)
        return _state(conn, original)


def reopen(vault: Vault, session: str) -> State:
    with _database(vault.catalog, vault.key, "rw") as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        original, _ = vault._verified_session(conn, session)
        state = _state(conn, original)
        preferences.remember(conn, session)
        return state


def _store_card(conn, session, contact, revision, patch):
    conn.execute("""INSERT INTO working_cards VALUES (?, ?, ?, ?)
        ON CONFLICT(session_id, contact_id) DO UPDATE SET revision=excluded.revision, patch=excluded.patch""",
        (session, contact, revision, patch))


def _store_merge(conn, session, source, survivor):
    if survivor is None:
        conn.execute("DELETE FROM session_merges WHERE session_id = ? AND source = ?", (session, source))
    else:
        conn.execute("""INSERT INTO session_merges VALUES (?, ?, ?)
            ON CONFLICT(session_id, source) DO UPDATE SET survivor=excluded.survivor""",
            (session, source, survivor))


def _store_presence(conn, session, contact, present):
    conn.execute("""INSERT INTO spreadsheet_membership VALUES (?, ?, NULL, ?)
        ON CONFLICT(session_id, contact_id) DO UPDATE SET present=excluded.present""", (session, contact, present))


def _add_baselines(conn, session, additions):
    if not additions:
        return
    ordinal, = conn.execute("SELECT min(0, coalesce(min(ordinal), 0)) FROM records WHERE session_id = ?",
                            (session,)).fetchone()
    for contact, baseline in additions.items():
        ordinal -= 1
        conn.execute("INSERT INTO records VALUES (?, ?, ?, -1, -1)", (session, ordinal, contact))
        conn.execute("INSERT INTO spreadsheet_membership VALUES (?, ?, ?, 0)", (session, contact, baseline))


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


def _begin(conn, vault, session, basis, epoch, *, transaction_started=False):
    if not transaction_started:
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


def configure(conn, vault, session, basis, epoch, *, standard=None, overrides=None, adopt=False,
              standard_revision=None, transaction_started=False):
    """Change analysis inputs in the same revision stream used by approvals."""
    state = _begin(conn, vault, session, basis, epoch, transaction_started=transaction_started)
    if adopt:
        application = preferences.application(conn)
        if type(standard_revision) is not int or standard_revision != application.revision:
            raise StorageError("The Standard profile changed. Refresh settings and review it again.")
        standard = application.standard
    next_ = preferences.Session(standard if standard is not None else state.configuration.standard,
                                preferences.parse_overrides(overrides) if overrides is not None else state.configuration.overrides)
    next_.effective()
    if next_.public() != state.configuration.public():
        preferences.save_session(conn, session, next_)
        _history(conn, session, "settings", {"cards": {}, "decisions": {},
                 "detail": {"before": state.configuration.public(), "after": next_.public()}})
    return _state(conn, state.original)


def transact(vault: Vault, session: str, basis: str, epoch: int | None, kind: str,
             prepare: Callable[[State], Update]) -> State:
    with _database(vault.catalog, vault.key, "rw") as conn, conn:
        state = _begin(conn, vault, session, basis, epoch)
        update = prepare(state)
        if update.cards.keys() | update.presence.keys() != update.revisions.keys() or any(
            type(revision) is not int or revision != state.revisions.get(identifier, 0)
            for identifier, revision in update.revisions.items()
        ):
            raise StorageError("The contact revision changed. Reopen the contact and review the current values.")
        originals = state.baselines()
        current = {record.id: record.card for record in state.snapshot.records}
        merges = dict(state.merged)
        changes = {"cards": {}, "decisions": {}, "merges": {}, "presence": {}, "detail": update.detail}
        touched = set()
        restoring = kind in {"restore_contact", "restore_session"}
        if update.merges and (kind not in {"merge", "restore_session"}
                              or kind == "merge" and len(update.merges) != 1):
            raise StorageError("A merge changes exactly one source dependency.")
        for source, survivor in update.merges.items():
            before = merges.get(source)
            if before == survivor:
                continue
            if (survivor is None) != restoring:
                raise StorageError("Only a full-session restore can clear merge dependencies.")
            if not {item for item in (source, before, survivor) if item is not None} <= update.cards.keys():
                raise StorageError("Every affected merge contact requires a verified revision.")
            touched.update(item for item in (source, before, survivor) if item is not None)
            changes["merges"][source] = [before, survivor]
            if survivor is None:
                merges.pop(source)
            elif before is not None or source not in current or survivor not in current:
                raise StorageError("A merged source must stay bound to its surviving contact.")
            else:
                merges[source] = survivor
        sources = _sources(originals, merges)
        if (update.presence and kind not in {"spreadsheet", "restore_session", "restore_contact", "create", "delete", "duplicate"}
                or update.additions and kind not in {"spreadsheet", "create", "duplicate"}
                or update.additions.keys() & originals.keys()
                or any(update.presence.get(key) is not True for key in update.additions)):
            raise StorageError("Invalid working contact membership change.")
        for contact, present in update.presence.items():
            if ((contact not in originals and contact not in update.additions) or type(present) is not bool
                    or contact in merges or contact in sources):
                raise StorageError("Undo the active merge or restore the session before removing this contact.")
            before = contact not in state.removed and contact in originals
            if before != present:
                changes["presence"][contact] = [before, present]
                touched.add(contact)
        if kind in {"delete", "spreadsheet"}:
            contact_links.check_deletions(state.snapshot.records, {
                contact for contact, (_, present) in changes["presence"].items() if not present})
        _add_baselines(conn, session, update.additions)
        for contact, card in update.cards.items():
            if contact not in originals or not restoring and contact not in current:
                raise StorageError("The contact does not belong to the active working records.")
            if restoring:
                if card != originals[contact]:
                    raise StorageError("A restore must use the verified original record.")
            elif contact not in changes["merges"] and contact not in touched:
                _check_card(current[contact], card)
            before = state.patches.get(contact)
            after = _encode(originals[contact], card, sources.get(contact, {}))
            if before != after or contact in touched:
                _store_card(conn, session, contact, state.revisions.get(contact, 0) + 1, after)
                changes["cards"][contact] = [before, after]
        for contact, (_, present) in changes["presence"].items():
            _store_presence(conn, session, contact, present)
            if contact not in changes["cards"]:
                patch = state.patches.get(contact)
                _store_card(conn, session, contact, state.revisions.get(contact, 0) + 1, patch)
                changes["cards"][contact] = [patch, patch]
        for source, (_, survivor) in changes["merges"].items():
            _store_merge(conn, session, source, survivor)
        for key, row in update.decisions.items():
            before = state.decisions.get(key)
            if before != row:
                _store_decision(conn, session, key, row)
                changes["decisions"][key] = [before, row]
        if changes["cards"] or changes["decisions"] or changes["merges"]:
            _history(conn, session, kind, changes)
        return _state(conn, state.original)


def undo(vault: Vault, session: str, basis: str, epoch: int) -> State:
    with _database(vault.catalog, vault.key, "rw") as conn, conn:
        state = _begin(conn, vault, session, basis, epoch)
        entry = conn.execute("""SELECT id, changes FROM change_history
            WHERE session_id = ? AND kind NOT IN ('undo', 'settings') AND undone = 0 ORDER BY id DESC LIMIT 1""", (session,)).fetchone()
        if entry is None:
            raise StorageError("There is no change to undo.")
        id_, data = entry
        changes = json.loads(data)
        originals = state.baselines()
        inverse = {"cards": {}, "decisions": {}, "merges": {}, "presence": {}, "detail": {"undoes": id_}}
        for contact, (before, after) in changes["cards"].items():
            if state.patches.get(contact) != after or contact not in originals:
                raise StorageError("The latest edit no longer matches the undo history.")
            _store_card(conn, session, contact, state.revisions.get(contact, 0) + 1, before)
            inverse["cards"][contact] = [after, before]
        for key, (before, after) in changes["decisions"].items():
            if state.decisions.get(key) != after:
                raise StorageError("The latest decision no longer matches the undo history.")
            _store_decision(conn, session, key, before)
            inverse["decisions"][key] = [after, before]
        for source, (before, after) in changes.get("merges", {}).items():
            if state.merged.get(source) != after:
                raise StorageError("The latest merge no longer matches the undo history.")
            _store_merge(conn, session, source, before)
            inverse["merges"][source] = [after, before]
        for contact, (before, after) in changes.get("presence", {}).items():
            if (contact not in state.removed) != after:
                raise StorageError("The latest membership action no longer matches undo history.")
            _store_presence(conn, session, contact, before)
            inverse["presence"][contact] = [after, before]
        conn.execute("UPDATE change_history SET undone = 1 WHERE id = ?", (id_,))
        _history(conn, session, "undo", inverse)
        return _state(conn, state.original)


def restoration(state: State, contact: str | None) -> Update:
    originals = state.baselines()
    if contact is None:
        affected = {key for key, patch in state.patches.items() if patch is not None}
        affected.update(state.merged)
        affected.update(state.merged.values())
        decisions = {key: None for key in state.decisions}
        merges = dict.fromkeys(state.merged)
        presence = {**dict.fromkeys(state.added.keys() - state.removed, False),
                    **dict.fromkeys(state.removed - state.added.keys(), True)}
    else:
        if contact not in originals or contact in state.added:
            raise StorageError("That contact does not belong to this session.")
        if contact in state.merged or contact in state.merged.values():
            raise StorageError("This contact belongs to an active merge. Undo the merge or restore the whole session.")
        affected = {contact} if state.patches.get(contact) is not None else set()
        decisions = {key: None for key, row in state.decisions.items()
                     if row.get("contact") == contact or contact in row.get("contacts", ())}
        merges = {}
        presence = {contact: True} if contact in state.removed else {}
    return Update({key: originals[key] for key in sorted(affected)}, decisions,
                  {key: state.revisions.get(key, 0) for key in affected | presence.keys()}, merges,
                  {"contact": contact} if contact is not None else {}, presence)
