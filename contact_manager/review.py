"""Deterministic, session-specific review over verified working revisions."""

import json
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, replace
from hashlib import sha256

from . import preferences, vcf, working
from .cleanup import Confidence, Finding, Mode
from .storage import StorageError

PAGE_SIZE = 25
MAX_SELECTION = 50
_TERMINAL = {"accepted", "rejected", "skipped"}
_LABEL_KEYS = {"TYPE", "HOME", "WORK", "PREF", "VOICE", "CELL", "FAX", "PAGER", "OTHER", "MOBILE"}


@dataclass(frozen=True, slots=True)
class Candidate:
    row: dict
    finding: Finding
    prior_declines: tuple[str, ...] = ()


def _text(prop: vcf.Property) -> str:
    if prop.text is None or prop.name == "PHOTO":
        return "Protected attachment"
    return prop.text[:4096]


def _fingerprint(contact: str, card: vcf.Card, finding: Finding) -> str:
    fields = set(finding.evidence.fields) | {change.field for change in finding.evidence.changes}
    indexes = {field.index for field in fields if field.index is not None}
    source = [(i, prop.group, prop.name, [(key, val.hex()) for key, val in prop.parameters],
               sha256(prop.value).hexdigest()) for i, prop in enumerate(card.properties) if i in indexes or not indexes]
    payload = json.dumps([contact, card.version, asdict(finding), source], sort_keys=True)
    return sha256(payload.encode()).hexdigest()


def _safe_parameters(old, parameters):
    if parameters is None:
        return old
    try:
        updated = tuple((key, value.encode("ascii")) for key, value in parameters)
    except UnicodeError:
        raise StorageError("The proposal contains unsupported label metadata.") from None
    if (tuple(item for item in updated if item[0] not in _LABEL_KEYS)
            != tuple(item for item in old if item[0] not in _LABEL_KEYS)):
        raise StorageError("The proposal affects protected property parameters.")
    return updated


def _apply(card: vcf.Card, finding: Finding, choice: str | None = None) -> vcf.Card:
    evidence = finding.evidence
    if finding.mode not in {Mode.AUTOMATIC, Mode.APPROVAL} or finding.blocked_by or not evidence.changes:
        raise StorageError("This finding requires manual review and fresh analysis.")
    if evidence.choices and (choice != "keep-note" or choice not in evidence.choices):
        raise StorageError("Confirm that the original note will be retained.")
    updates = {}
    appended = []
    for change in evidence.changes:
        name, index = change.field.name, change.field.index
        if name not in working.EDITABLE:
            raise StorageError("The proposal targets a protected field.")
        old = None
        if index is not None:
            if not 0 <= index < len(card.properties) or index in updates:
                raise StorageError("The proposal no longer matches its source fields.")
            old = card.properties[index]
            if old.name != name or old.text != change.before or working._protected(old):
                raise StorageError("The proposal would overwrite a protected or changed field.")
        elif change.before is not None or change.after is None:
            raise StorageError("The proposed addition has invalid source evidence.")
        if change.after is None:
            updates[index] = None
            continue
        if len(change.after) > 4096 or any(ord(ch) < 32 or 127 <= ord(ch) <= 159 for ch in change.after):
            raise StorageError("The proposed property value needs manual review.")
        params = _safe_parameters(old.parameters if old else (), change.parameters)
        prop = vcf.Property(old.group if old else "", name, params, change.after.encode(), change.after)
        working._wire(prop, card.version)
        if working._protected(prop):
            raise StorageError("The proposed property metadata needs manual review.")
        if index is None:
            appended.append(prop)
        else:
            updates[index] = prop
    props = tuple(field for index, prop in enumerate(card.properties)
                  if (field := updates.get(index, prop)) is not None) + tuple(appended)
    result = replace(card, properties=props)
    working._check_card(card, result)
    if result == card:
        raise StorageError("The proposal would not change this contact.")
    return result


def _row(contact: str, card: vcf.Card, revision: int, finding: Finding) -> dict:
    evidence = finding.evidence
    choice = "keep-note" if "keep-note" in evidence.choices else None
    try:
        _apply(card, finding, choice)
        eligible = True
    except StorageError:
        eligible = False
    return {"id": _fingerprint(contact, card, finding), "contact": contact, "revision": revision,
            "rule": finding.rule_id, "category": preferences.category(finding.rule_id),
            "mode": finding.mode, "confidence": evidence.confidence, "reason": evidence.reason,
            "blockedBy": list(finding.blocked_by), "choices": list(evidence.choices), "eligible": eligible,
            "status": "pending",
            "fields": [{"name": field.name, "index": field.index, "value": _text(card.properties[field.index])}
                       for field in evidence.fields if field.index is not None and 0 <= field.index < len(card.properties)],
            "changes": [asdict(change) for change in evidence.changes]}


def candidates(state: working.State, checkpoint=None) -> dict[str, Candidate]:
    if state.migration_only or any(issue.blocking for issue in state.original.issues):
        return {}
    records = state.snapshot.records
    result = {}
    engine = preferences.engine(state.configuration.effective())
    declining_contacts = {row["contact"] for row in state.decisions.values()
                          if "contact" in row and row["status"] in {"rejected", "skipped"}}
    for index, (record, findings) in enumerate(zip(records, engine.scan_session(record.card for record in records), strict=True)):
        if checkpoint and index % 128 == 0:
            checkpoint()
        for finding in findings:
            row = _row(record.id, record.card, state.revisions.get(record.id, 0), finding)
            declined = []
            if record.id in declining_contacts:
                # A stricter preference can change a finding's mode without changing its evidence.
                # Retain declines for the same evidence and blockers while preserving legacy IDs.
                variants = (row["id"], *(_fingerprint(record.id, record.card, replace(finding, mode=mode))
                                         for mode in (Mode.AUTOMATIC, Mode.APPROVAL) if mode != finding.mode))
                declined = [key for key in variants if state.decisions.get(key, {}).get("status") in {"rejected", "skipped"}]
                if declined:
                    row["status"] = state.decisions[declined[0]]["status"]
            result[row["id"]] = Candidate(row, finding, tuple(declined))
    return result


def _approval_id(row: dict) -> str:
    return f'{row["id"]}:accepted:{row["revision"]}'


def available(state: working.State, found: dict[str, Candidate]) -> tuple[dict, ...]:
    rows = [candidate.row for candidate in found.values()]
    rows.extend({**decision, "id": _approval_id(decision)} for decision in state.decisions.values()
                if decision["status"] == "accepted")
    return tuple(rows)


def counts(rows) -> dict:
    status = Counter(row["status"] for row in rows)
    categories = Counter(row["category"] for row in rows if row["status"] in {"pending", "skipped"})
    automatic = sum(row.get("automatic", False) for row in rows)
    return {"pending": status["pending"], "skipped": status["skipped"], "accepted": status["accepted"] - automatic,
            "rejected": status["rejected"], "categories": dict(categories),
            "automatic": automatic}


def automatic(state: working.State, found: dict[str, Candidate]) -> working.Update:
    """Plan one independent, reversible pass using the current session profile."""
    by_contact = defaultdict(list)
    for candidate in found.values():
        by_contact[candidate.row["contact"]].append(candidate)
    cards, decisions, revisions = {}, {}, {}
    rules = Counter()
    for record in state.snapshot.records:
        if not (findings := by_contact.get(record.id)):
            continue
        readers = defaultdict(set)
        writers = defaultdict(set)
        for i, candidate in enumerate(findings):
            evidence = candidate.finding.evidence
            for field in {*evidence.fields, *(change.field for change in evidence.changes)}:
                readers[field].add(i)
            for change in evidence.changes:
                writers[change.field].add(i)
        card = record.card
        for i, candidate in enumerate(findings):
            row, finding = candidate.row, candidate.finding
            evidence = finding.evidence
            targets = {change.field for change in evidence.changes}
            if (row["status"] != "pending" or not row["eligible"] or finding.mode != Mode.AUTOMATIC
                    or evidence.minimum_mode != Mode.AUTOMATIC or evidence.confidence != Confidence.HIGH
                    or evidence.choices or finding.blocked_by
                    or any(not change.after or not change.after.strip() for change in evidence.changes)
                    or any(readers[field] - {i} for field in targets)
                    or any(writers[field] - {i} for field in evidence.fields)):
                continue
            # No removals, so subsequent edits retain their verified source positions.
            card = _apply(card, finding)
            decisions[_approval_id(row)] = {**row, "status": "accepted", "automatic": True, "choice": None}
            rules[row["rule"]] += 1
        if card != record.card:
            cards[record.id] = card
            revisions[record.id] = state.revisions.get(record.id, 0)
    return working.Update(cards, decisions, revisions, detail={"rules": dict(rules)})


def _filtered(rows, filters):
    category, rule, contact, status = (filters.get(key, "") for key in ("category", "rule", "contact", "status"))
    if (
        not all(isinstance(value, str) for value in (category, rule, contact, status))
        or category and category not in {spec["category"] for spec in preferences.rule_specs()}
        or rule and not re.fullmatch(r"R[0-9]{3}", rule)
        or status not in {"", "pending", "all", *_TERMINAL}
        or contact and not re.fullmatch(r"[a-f0-9-]{36}", contact)
    ):
        raise StorageError("Choose valid review filters.")
    return [row for row in rows if (not category or row["category"] == category)
            and (not rule or row["rule"] == rule) and (not contact or row["contact"] == contact)
            and (status == "all" or row["status"] == (status or "pending"))]


def page(rows, filters: dict[str, str]) -> dict:
    number = filters.get("page", "1")
    if not re.fullmatch(r"[1-9][0-9]{0,4}", number):
        raise StorageError("Choose a valid review page.")
    selected = _filtered(rows, filters)
    offset = (int(number) - 1) * PAGE_SIZE
    return {"rows": selected[offset:offset + PAGE_SIZE], "total": len(selected),
            "pageSize": PAGE_SIZE, "rules": sorted({row["rule"] for row in rows}),
            "categories": [name for name in dict.fromkeys(spec["category"] for spec in preferences.rule_specs())
                           if any(row["category"] == name for row in rows)],
            "counts": counts(rows)}


def next_pending(previous, current, identifiers, filters):
    pending = _filtered(current, {**filters, "status": "pending"})
    positions = {row["id"]: i for i, row in enumerate(pending)}
    last = max((i for i, row in enumerate(previous) if row["id"] in identifiers), default=-1)
    next_id = next((row["id"] for row in previous[last + 1:] if row["id"] in positions),
                   pending[0]["id"] if pending else None)
    return {"id": next_id, "page": positions.get(next_id, 0) // PAGE_SIZE + 1}


def update(state: working.State, identifiers, status, choice, revisions) -> working.Update:
    if (not isinstance(status, str) or status not in _TERMINAL or not isinstance(identifiers, list)
            or not 1 <= len(identifiers) <= MAX_SELECTION
            or not all(isinstance(key, str) and re.fullmatch(r"[0-9a-f]{64}", key) for key in identifiers)
            or len(identifiers) != len(set(identifiers)) or not isinstance(revisions, dict)
            or choice not in (None, "keep-note")):
        raise StorageError("Choose a valid review action, revision and selection.")
    found = candidates(state)
    cards = {record.id: record.card for record in state.snapshot.records}
    updates = {}
    expected = {}
    decisions = {}
    for key in identifiers:
        candidate = found.get(key)
        if not candidate:
            raise StorageError("A finding changed or was resolved. Refresh the review queue.")
        row = candidate.row
        contact, rev = row["contact"], row["revision"]
        if type(revisions.get(contact)) is not int or revisions[contact] != rev:
            raise StorageError("A contact changed. Refresh the review queue.")
        if status == "accepted":
            if not row["eligible"] or contact in updates or len(identifiers) > 1 and row["choices"]:
                raise StorageError("Approve one eligible suggestion per contact. Resolve choices individually.")
            updates[contact] = _apply(cards[contact], candidate.finding, choice)
            expected[contact] = rev
        previous = state.decisions.get(key)
        decisions.update(dict.fromkeys(candidate.prior_declines))
        if previous and previous["status"] == "accepted":
            # Preserve approvals stored under the plain fingerprint by earlier builds.
            decisions[_approval_id(previous)] = previous
        if status == "accepted":
            decisions[_approval_id(row)] = {**row, "status": status, "choice": choice}
            if previous:
                decisions[key] = None
        else:
            decisions[key] = {**row, "status": status, "choice": None}
    return working.Update(updates, decisions, expected)
