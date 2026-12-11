"""Resolve one independently corroborated duplicate pair at a time."""

from dataclasses import dataclass, replace

from . import merge_planning, working
from .cleanup import Mode
from .storage import StorageError
from .vcf import Card, Property

_CHOOSE_ONE = {"N", "FN", "ORG", "TITLE", "ROLE", "BDAY", "ANNIVERSARY", "PHOTO", "GENDER", "KIND", "REV", "PRODID"}
_SINGLE = {"N", "BDAY", "ANNIVERSARY", "UID", "GENDER", "KIND", "REV", "PRODID", "VERSION"}
_SELECTABLE_REPEATS = {"TEL", "EMAIL", "ADR"}
_MAX_FIELDS = 2000


@dataclass(frozen=True, slots=True)
class Resolution:
    id: str
    reason: str
    fields: tuple[int, ...]
    options: tuple[str, ...]


def records(state: working.State) -> dict[str, Card]:
    return {record.id: record.card for record in state.snapshot.records}


def analyze(state: working.State) -> merge_planning.Analysis:
    if state.migration_only or any(issue.blocking for issue in state.original.issues):
        return merge_planning.Analysis((), (), 0)
    profile = state.configuration.effective()
    return merge_planning.analyze(records(state), overrides=profile.pair_modes(), phone_region=profile.phone_region)


def _direct(a: Card, b: Card, profile) -> bool:
    matches = merge_planning.evidence({"left": a, "right": b}, overrides=profile.pair_modes(),
                                      phone_region=profile.phone_region).matches
    return bool(matches and matches[0].mode in {Mode.AUTOMATIC, Mode.APPROVAL})


def _dependency_block(state, survivor, source, current):
    originals = state.baselines()
    if source in state.merged.values():
        return "Choose the existing surviving contact as the survivor. Its absorbed sources stay bound to it."
    previous = [identifier for identifier, target in state.merged.items() if target == survivor]
    profile = state.configuration.effective()
    if previous and (not _direct(originals[survivor], current[source], profile)
                     or not all(_direct(originals[identifier], current[source], profile) for identifier in previous)):
        return "Prior merge members lack direct evidence for this pair. Shared information from a prior merge is insufficient."
    return None


def _property_view(prop: Property) -> dict:
    if prop.text is None or prop.name == "PHOTO" and prop.value.lower().startswith(b"data:"):
        value = f"Embedded attachment ({len(prop.value):,} encoded bytes)"
    else:
        value = prop.text[:2048] if prop.text is not None else ""
        if prop.text is not None and len(prop.text) > 2048:
            value += "…"
    return {"name": prop.name, "group": prop.group, "value": value,
            "parameters": [[key, val.decode("utf-8", "replace")] for key, val in prop.parameters]}


def _options(rule: str, props: list[Property], fields: tuple[int, ...]) -> tuple[str, ...]:
    if rule in {"R142", "R143"}:
        return ()
    names = {prop.name for prop in props}
    if len(names) != 1:
        return ()
    name, = names
    if any(prop.group for prop in props):
        return ("all",) if name not in _SINGLE and name not in _CHOOSE_ONE else ()
    if name in _CHOOSE_ONE:
        return tuple(str(index) for index in fields)
    if name in _SELECTABLE_REPEATS:
        return ("all", *(str(index) for index in fields))
    return ("all",)


def _choice_plan(plan, cards, survivor, source):
    fields = []
    indexes = {}
    # The selected survivor provides the primary ordering and position identity.
    retained, group_conflicts = merge_planning._preview(survivor, source, cards[survivor], cards[source])
    for i, entry in enumerate(retained):
        ref = entry.sources[0]
        props = cards[ref.contact].properties
        prop = props[ref.field.index]
        fields.append((prop, entry.sources))
        for origin in entry.sources:
            indexes[origin] = i
    choices = []
    for conflict in plan.conflicts:
        targets = tuple(dict.fromkeys(indexes[source] for source in conflict.alternatives))
        props = [fields[i][0] for i in targets]
        if conflict in group_conflicts or conflict.rule == "R104" and any(
            set(conflict.alternatives) == set(item.alternatives) for item in group_conflicts
        ):
            options = ()
        elif len(targets) <= 1 and conflict.rule not in {"R142", "R143"}:
            continue
        else:
            options = _options(conflict.rule, props, targets)
        choices.append(Resolution(str(len(choices)), conflict.reason, targets, options))
    return fields, choices


def _resolve(state, plan, survivor, selections):
    cards = records(state)
    if survivor not in plan.match.contacts:
        raise StorageError("Choose one of the two verified contact IDs as the survivor.")
    source = next(identifier for identifier in plan.match.contacts if identifier != survivor)
    if not plan.retained or plan.fingerprint is None:
        raise StorageError("This pair needs manual review before it can be merged.")
    if len(plan.retained) > _MAX_FIELDS:
        raise StorageError("This pair exceeds the interactive property limit.")
    blocked = _dependency_block(state, survivor, source, cards)
    fields, conflicts = _choice_plan(plan, cards, survivor, source)
    known = {conflict.id for conflict in conflicts}
    if not isinstance(selections, dict) or selections.keys() - known:
        raise StorageError("The merge conflict selection changed. Refresh the pair.")
    excluded = set()
    selected = set()
    ready = not blocked
    for conflict in conflicts:
        choice = selections.get(conflict.id)
        if not conflict.options:
            blocked = blocked or conflict.reason
            ready = False
        elif choice not in conflict.options:
            ready = False
        else:
            kept = set(conflict.fields) if choice == "all" else {int(choice)}
            excluded.update(set(conflict.fields) - kept)
            selected.update(kept)
    if excluded & selected:
        blocked = "The selected resolutions conflict. Review the affected properties."
        ready = False
    props = tuple(prop for i, (prop, _) in enumerate(fields) if i not in excluded)
    base = cards[survivor]
    if ready:
        singleton = _SINGLE | ({"FN"} if base.version != "4.0" else set())
        for name in singleton:
            count = sum(prop.name == name for prop in props)
            if count > 1:
                blocked = "The merge would retain conflicting single-value properties."
                ready = False
                break
    card = replace(base, properties=props)
    if ready:
        working._check_card(base, card, preserve_protected=False)
    return source, card, fields, conflicts, excluded, ready, blocked


def preview(state: working.State, plan, survivor, selections) -> dict:
    _, _, fields, conflicts, excluded, ready, blocked = _resolve(state, plan, survivor, selections)
    return {
        "pair": plan.match.contacts, "fingerprint": plan.fingerprint, "survivor": survivor,
        "revisions": {key: state.revisions.get(key, 0) for key in plan.match.contacts},
        "reason": plan.match.reason, "rules": plan.match.rules,
        "fields": [{**_property_view(prop), "id": i, "keep": i not in excluded,
                    "sources": [{"contact": ref.contact, "index": ref.field.index} for ref in refs]}
                   for i, (prop, refs) in enumerate(fields)],
        "conflicts": [{"id": item.id, "reason": item.reason, "fields": item.fields, "options": item.options}
                      for item in conflicts],
        "ready": ready, "blocked": blocked,
    }


def find(analysis: merge_planning.Analysis, fingerprint) -> merge_planning.PairPlan:
    if not isinstance(fingerprint, str) or len(fingerprint) != 64:
        raise StorageError("Refresh the duplicate suggestions.")
    plan = next((plan for plan in analysis.pairs if plan.fingerprint == fingerprint), None)
    if plan is None:
        raise StorageError("This duplicate pair changed. Review the new candidates.")
    return plan


def decision_status(state, plan):
    return state.decisions.get("pair:" + plan.decision_key, {}).get("status", "pending")


def decide(state: working.State, payload: dict) -> working.Update:
    key, status, revisions = (payload.get(name) for name in ("decisionKey", "status", "revisions"))
    if not isinstance(key, str) or len(key) != 64 or status not in ("rejected", "skipped", "pending"):
        raise StorageError("Choose a valid duplicate review decision.")
    plan = next((item for item in analyze(state).pairs if item.decision_key == key), None)
    if plan is None:
        raise StorageError("This duplicate pair changed. Review the new candidates.")
    _check_revisions(state, plan, revisions)
    row = {"contacts": list(plan.match.contacts), "status": status, "rule": "R105", "reason": plan.match.reason}
    return working.Update({}, {"pair:" + key: None if status == "pending" else row}, {},
                          detail={"contacts": row["contacts"], "rules": plan.match.rules})


def _check_revisions(state, plan, revisions):
    if not isinstance(revisions, dict) or revisions.keys() != set(plan.match.contacts) or any(
        type(rev) is not int or rev != state.revisions.get(key, 0) for key, rev in revisions.items()
    ):
        raise StorageError("A contact revision changed. Reopen the duplicate pair.")


def commit(state: working.State, payload: dict) -> working.Update:
    if payload.get("confirmed") is not True:
        raise StorageError("Explicitly confirm the two-contact merge.")
    plan = find(analyze(state), payload.get("fingerprint"))
    if decision_status(state, plan) == "rejected":
        raise StorageError("Return the rejected pair to pending before approving a merge.")
    survivor = payload.get("survivor")
    revisions = payload.get("revisions")
    _check_revisions(state, plan, revisions)
    selections = payload.get("selections")
    source, card, _, _, _, ready, blocked = _resolve(state, plan, survivor, selections)
    if not ready:
        raise StorageError(blocked or "Resolve every merge conflict before approving.")
    return working.Update({survivor: card, source: records(state)[source]}, {}, revisions,
                          {source: survivor}, {"source": source, "survivor": survivor,
                                               "rules": plan.match.rules, "selections": selections})
