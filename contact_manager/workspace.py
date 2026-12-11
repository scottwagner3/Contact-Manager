"""Read-only contact projections and draft validation over a verified vault session."""

import hmac
import json
import re
import secrets
import unicodedata
from dataclasses import asdict, dataclass, replace
from functools import lru_cache
from hashlib import sha256
from uuid import uuid4

from . import history, merge_actions, migration, modified_export, name_rules, preferences, providers, review, spreadsheet, vcf, working
from .contact_fields import split_value, unescape
from .storage import ImportSetup, Record, Snapshot, StorageError, Vault, _database, validate_filename, verified_working_vcf
from .vcf import Card, Property

EDITABLE = working.EDITABLE
PARTS = {"N": 5, "ADR": 7, "ORG": None}
REPEATABLE = {"TEL", "EMAIL", "ADR", "URL", "IMPP", "NOTE", "CATEGORIES", "ORG", "TITLE", "ROLE"}
MAX_DRAFT_EDITS = 200
MAX_EDITOR_CHARS = 4096
MAX_DETAIL_FIELDS = 500
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_LABEL = re.compile(r"[A-Za-z0-9-]{1,40}")
_SEARCH_FIELDS = EDITABLE | {"RELATED"}
_COPY_EXCLUDED = {"UID", "X-ABUID", "X-UID", "X-ANDROID-ID", "X-GOOGLE-CONTACT-ID",
                  "X-MICROSOFT-CONTACT-ID", "SOURCE", "REV", "CLIENTPIDMAP"}


class WorkspaceError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _quiet_progress(stage, **options):
    pass


def _key(value: str) -> str:
    return unicodedata.normalize("NFC", value.casefold())


def _searchable(value: str) -> str:
    return _key(unescape(value).replace(";", " "))


def _escaped(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")


def _parts(prop: Property) -> list[str] | None:
    if working._protected(prop) or prop.text is None or len(prop.text) > MAX_EDITOR_CHARS:
        return None
    # Legacy encoding and explicitly typed/grouped properties can carry
    # serialization requirements which the editor must preserve.
    value_types = {b"TEXT"}
    if prop.name in {"TEL", "URL", "IMPP"}:
        value_types.add(b"URI")
    if prop.name in {"BDAY", "ANNIVERSARY"}:
        value_types.update({b"DATE", b"DATE-TIME", b"DATE-AND-OR-TIME"})
    if any(key not in {"TYPE", "PREF"}
           and not (key == "VALUE" and value.strip(b'"').upper() in value_types)
           and not (not value and key in {"HOME", "WORK", "PREF", "VOICE", "CELL", "FAX"})
           for key, value in prop.parameters):
        return None
    if prop.name in PARTS:
        pieces = split_value(prop.text, ";")
        count = PARTS[prop.name]
        if count is not None and len(pieces) != count or len(pieces) > 20:
            return None
        if any(len(split_value(part, ",")) != 1 for part in pieces):
            return None
        return [unescape(part) for part in pieces]
    if prop.name in {"NICKNAME", "CATEGORIES"}:
        return [unescape(value) for value in split_value(prop.text, ",")] if prop.text else [""]
    if prop.name in {"TEL", "EMAIL", "URL", "IMPP", "BDAY", "ANNIVERSARY"}:
        return [prop.text] if "\\" not in prop.text else None
    return [unescape(prop.text)]


def _field(index: int, prop: Property, linked: dict[str, list[str]]) -> dict:
    labels = [value.decode("utf-8", "replace").strip('"') if value else key
              for key, value in prop.parameters if key == "TYPE" or not value]
    pieces = _parts(prop)
    return {
        "index": index, "name": prop.name, "group": prop.group, "parts": pieces,
        "label": ", ".join(labels + linked.get(prop.group, [])), "editable": pieces is not None,
        "parameters": [[key, value.decode("utf-8", "replace")] for key, value in prop.parameters],
        "original": prop.text[:MAX_EDITOR_CHARS] if prop.text is not None else None,
        "truncated": prop.text is not None and len(prop.text) > MAX_EDITOR_CHARS,
        "binaryBytes": len(prop.value) if prop.text is None else None,
    }


def _linked_labels(card: Card) -> dict[str, list[str]]:
    labels: dict[str, list[str]] = {}
    for prop in card.properties:
        if prop.name == "X-ABLABEL" and prop.group and prop.text is not None:
            clean = unescape(prop.text[:MAX_EDITOR_CHARS]).removeprefix("_$!<").removesuffix(">!$_")
            labels.setdefault(prop.group, []).append(clean)
    return labels


def _first(card: Card, name: str) -> str:
    return next((unescape(prop.text[:MAX_EDITOR_CHARS]) for prop in card.properties
                 if prop.name == name and prop.text), "")


def _summary(identifier: str, card: Card) -> dict:
    display, org, phone, email = (_first(card, name) for name in ("FN", "ORG", "TEL", "EMAIL"))
    names = name_rules.Names.read(card)
    kind = _first(card, "KIND").casefold()
    category = "business" if kind == "org" or (not kind and not names.person) else (
        "person" if kind in {"", "individual"} else "other")
    return {"id": identifier, "name": display or names.display() or org or "Unnamed contact",
            "organization": org.split(";", 1)[0], "phone": phone, "email": email, "kind": category}


@dataclass(frozen=True, slots=True)
class ActiveSession:
    snapshot: Snapshot
    setup: ImportSetup | None
    cards: dict[str, Card]
    summaries: tuple[dict, ...]
    search_values: dict[str, tuple[str, ...]]
    state: working.State
    source: dict

    @classmethod
    def from_state(cls, state: working.State, setup: ImportSetup | None):
        snapshot = state.snapshot
        cards = {record.id: record.card for record in snapshot.records}
        summaries = tuple(_summary(identifier, card) for identifier, card in cards.items())
        keywords = {identifier: tuple(_searchable(prop.text) for prop in card.properties
                                      if prop.name in _SEARCH_FIELDS and prop.text)
                    for identifier, card in cards.items()}
        source = providers.source_report(state.original, setup.source if setup else "unknown")
        return cls(snapshot, setup, cards, summaries, keywords, state, source)

    def public(self) -> dict:
        snapshot = self.snapshot
        return {"id": snapshot.id, "basis": snapshot.sha256, "filename": snapshot.filename,
                "name": self.setup.name if self.setup else snapshot.filename,
                "imported_at": snapshot.imported_at, "contacts": len(self.cards),
                "issues": [asdict(issue) for issue in snapshot.issues], "backup_name": snapshot.backup_name,
                "setup": asdict(self.setup) if self.setup else None,
                "epoch": self.state.epoch, "modified": self.state.modified, "undoAvailable": self.state.undo_available,
                "migrationOnly": self.state.migration_only, "mergedCount": len(self.state.merged),
                "preferences": self.state.configuration.public(), "sourceInspection": self.source}

    def get_card(self, identifier) -> Card:
        card = self.cards.get(identifier) if isinstance(identifier, str) else None
        if card is None:
            raise WorkspaceError("That contact does not belong to the active session.", 404)
        return card

    def detail(self, identifier: str) -> dict:
        card = self.get_card(identifier)
        linked = _linked_labels(card)
        return {"id": identifier, "version": card.version, "basis": self.snapshot.sha256,
                "revision": self.state.revisions.get(identifier, 0),
                "fields": [_field(i, prop, linked) for i, prop in enumerate(card.properties[:MAX_DETAIL_FIELDS])],
                "omittedFields": max(0, len(card.properties) - MAX_DETAIL_FIELDS)}

    def browse(self, options: dict[str, str], findings=()) -> dict:
        search = options.get("search", "")
        sort = options.get("sort", "name")
        direction = options.get("direction", "asc")
        category = options.get("filter", "all")
        issue_category, issue_status = (options.get(key, "") for key in ("issueCategory", "issueStatus"))
        page = options.get("page", "1")
        if (len(search) > 200 or sort not in {"name", "organization", "email"}
                or direction not in {"asc", "desc"} or category not in
                {"all", "person", "business", "other", "missing-phone", "missing-email"}
                or issue_category and issue_category not in {spec["category"] for spec in preferences.rule_specs()}
                or issue_status not in {"", "pending", "skipped", "accepted", "rejected"}
                or not re.fullmatch(r"[1-9][0-9]{0,4}", page)):
            raise WorkspaceError("Choose valid contact search, filter and sort options.")
        words = _key(search).split()
        rows = []
        matched = None
        if issue_category or issue_status:
            matched = {row["contact"] for row in findings if (not issue_category or row["category"] == issue_category)
                       and (not issue_status or row["status"] == issue_status)}
        for row in self.summaries:
            if matched is not None and row["id"] not in matched:
                continue
            if category.startswith("missing-"):
                if row[category.removeprefix("missing-")]:
                    continue
            elif category != "all" and row["kind"] != category:
                continue
            if all(any(word in text for text in self.search_values[row["id"]]) for word in words):
                rows.append(row)
        rows.sort(key=lambda row: (_key(row[sort]), row["id"]), reverse=direction == "desc")
        start = (int(page) - 1) * 30
        return {"total": len(rows), "page": int(page), "pageSize": 30, "contacts": rows[start:start + 30]}


class Workspace:
    def __init__(self, vault: Vault):
        self.vault = vault
        self.active: ActiveSession | None = None
        self._rows: tuple[dict, ...] = ()
        self._pairs = None
        self._draft_key = secrets.token_bytes(32)
        self._workbook_key = hmac.digest(vault.key, b"Contact Manager XLSX authentication", "sha256")

    def _activate(self, state: working.State, setup: ImportSetup | None, *, findings=None):
        active = ActiveSession.from_state(state, setup)
        rows = review.available(state, review.candidates(state) if findings is None else findings)
        self.active, self._rows, self._pairs = active, rows, None
        return self.public()

    def public(self):
        return ({**self.active.public(), "review": review.counts(self._rows),
                 "issueCategories": sorted({row["category"] for row in self._rows})} if self.active else None)

    def home(self) -> dict:
        if self.active:
            state = working.read(self.vault, self.active.snapshot.id)
            if state.epoch != self.active.state.epoch:
                self._activate(state, self.active.setup)
        return {"active": self.public(), "sessions": [asdict(saved) for saved in self.vault.sessions()],
                "recentSession": preferences.recent(self.vault), "settings": preferences.read(self.vault).public(),
                "providerCatalog": providers.catalog()}

    def browse(self, active, filters):
        return active.browse(filters, self._rows)

    def settings(self):
        return {"settings": preferences.read(self.vault).public(), "rules": preferences.rule_specs(),
                "regions": sorted(preferences.SUPPORTED_REGIONS)}

    def save_settings(self, payload):
        request = payload.get("apply")
        changes = payload.get("changes")
        if request is not None and (not isinstance(request, dict) or not isinstance(changes, dict) or "standard" not in changes):
            raise WorkspaceError("Select the exact Standard profile to apply to the current session.")
        active = self.require_active(request.get("session")) if request is not None else None
        with _database(self.vault.catalog, self.vault.key, "rw") as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            app = preferences.save_application(conn, payload.get("revision"), changes)
            if active:
                state = working.configure(conn, self.vault, active.snapshot.id, request.get("basis"),
                                          self._epoch(request), standard=app.standard, transaction_started=True)
        if active:
            self._activate(state, active.setup)
        return {"settings": app.public(), "active": self.public()}

    def configure_session(self, payload):
        active = self.require_active(payload.get("session"))
        adopt = payload.get("adoptStandard", False)
        overrides = payload.get("overrides")
        if type(adopt) is not bool or (overrides is not None and not isinstance(overrides, dict)):
            raise WorkspaceError("Choose valid session override settings.")
        with _database(self.vault.catalog, self.vault.key, "rw") as conn, conn:
            state = working.configure(conn, self.vault, active.snapshot.id, payload.get("basis"), self._epoch(payload),
                                      adopt=adopt, standard_revision=payload.get("revision"), overrides=overrides)
        return self._activate(state, active.setup)

    def storage(self):
        app = preferences.read(self.vault)
        return {"sessions": [asdict(saved) for saved in self.vault.sessions()],
                "backups": self.vault.detached_backups(app.retention_days), "retentionDays": app.retention_days}

    def delete_storage(self, payload):
        identifier, action = payload.get("id"), payload.get("action")
        if not isinstance(identifier, str) or payload.get("confirm") != identifier or action not in ("session", "backup"):
            raise WorkspaceError("Explicitly confirm the selected session or backup deletion.")
        if action == "session":
            if self.active and self.active.snapshot.id == identifier:
                raise WorkspaceError("Close the session before deleting its working contacts and history.", 409)
            self.vault.delete_session(identifier)
        else:
            self.vault.delete_detached_backup(identifier)
        return self.storage()

    def require_active(self, identifier) -> ActiveSession:
        if not self.active or identifier != self.active.snapshot.id:
            raise WorkspaceError("Open the matching session first.", 409)
        return self.active

    def _require_closed(self):
        if self.active is not None:
            raise WorkspaceError("Close the active session before opening another.", 409)

    def open(self, identifier, *, progress=_quiet_progress):
        self._require_closed()
        saved = next((item for item in self.vault.sessions() if item.id == identifier), None)
        if saved is None:
            raise WorkspaceError("That saved session could not be found.", 404)
        progress("Checking the original backup…")
        state = working.reopen(self.vault, saved.id)
        def checkpoint():
            progress("Analyzing saved working contacts…", cancelled="Opening cancelled. The saved session is still available.")
        checkpoint()
        findings = review.candidates(state, checkpoint)
        progress("Opening verified session…", cancellable=False, cancelled="Opening cancelled. The saved session is still available.")
        return self._activate(state, saved.setup, findings=findings)

    def import_bytes(self, filename: str, data: bytes, setup: ImportSetup, *, progress=_quiet_progress):
        self._require_closed()
        progress("Verifying and saving the original backup…", cancellable=False, cancelled="Import cancelled before saving.")
        snapshot = self.vault.import_bytes(filename, data, setup=setup)
        message = "Analysis cancelled. Open the saved session from the dashboard to resume. Its original backup was verified."
        def checkpoint():
            progress("Analyzing verified working contacts…", cancelled=message)
        checkpoint()
        state = working.read(self.vault, snapshot.id)
        if state.migration_only or any(issue.blocking for issue in state.original.issues):
            progress("Opening verified import…", cancellable=False, cancelled=message)
            return self._activate(state, setup)
        try:
            state, findings = self._automatic(state, progress, message)
        except (StorageError, OSError):
            return {**self._activate(working.read(self.vault, snapshot.id), setup),
                    "automaticError": "The backup was verified, but safe corrections could not be saved. Review the current findings."}
        progress("Rechecking findings after saved corrections…", cancellable=False)
        return self._activate(state, setup, findings=findings)

    def _automatic(self, state, progress, cancelled):
        findings = None

        def checkpoint():
            progress("Verifying eligible automatic corrections…", cancelled=cancelled)

        def prepare(current):
            nonlocal findings
            findings = review.candidates(current, checkpoint)
            result = review.automatic(current, findings)
            progress("Saving encrypted corrections and history…", cancellable=False, cancelled=cancelled)
            return result
        checkpoint()
        updated = working.transact(self.vault, state.snapshot.id, state.original.sha256, state.epoch, "automatic", prepare)
        return updated, findings if updated.epoch == state.epoch else None

    def apply_automatic(self, payload, *, progress=_quiet_progress):
        active = self.require_active(payload.get("session"))
        state = active.state
        if payload.get("basis") != state.original.sha256 or self._epoch(payload) != state.epoch:
            raise WorkspaceError("The workspace changed. Refresh the cleanup findings.", 409)
        state, findings = self._automatic(state, progress, "Cleanup cancelled. No corrections were saved.")
        progress("Rechecking findings after saved corrections…", cancellable=False)
        return self._activate(state, active.setup, findings=findings)

    def close(self, identifier):
        self.require_active(identifier)
        self.active = None
        self._rows = ()
        self._pairs = None
        return {"closed": True}

    def review_page(self, active, filters):
        result = review.page(self._rows, filters)
        names = {row["id"]: row["name"] for row in active.summaries}
        # Names are projected at request time and never enter the decision fingerprint.
        result["rows"] = [{**row, "contactName": names.get(row["contact"], "Contact")} for row in result["rows"]]
        return result

    @staticmethod
    def _epoch(payload):
        epoch = payload.get("epoch")
        if type(epoch) is not int or epoch < 0:
            raise WorkspaceError("Refresh the session revision before applying this action.", 409)
        return epoch

    def decide(self, payload):
        active = self.require_active(payload.get("session"))
        filters = payload.get("next")
        previous = self._review_cursor(filters)
        state = working.transact(self.vault, active.snapshot.id, payload.get("basis"), self._epoch(payload),
                                 "review", lambda state: review.update(
                                     state, payload.get("ids"), payload.get("status"), payload.get("choice"),
                                     payload.get("revisions")))
        result = self._activate(state, active.setup)
        if filters is not None:
            result["nextFinding"] = review.next_pending(previous, self._rows, set(payload["ids"]), filters)
        return result

    def _review_cursor(self, filters):
        if filters is None:
            return ()
        if not isinstance(filters, dict) or filters.keys() - {"category", "rule", "contact"}:
            raise WorkspaceError("Choose valid review navigation filters.")
        return review._filtered(self._rows, {**filters, "status": "all"})

    def undo(self, payload):
        active = self.require_active(payload.get("session"))
        state = working.undo(self.vault, active.snapshot.id, payload.get("basis"), self._epoch(payload))
        return self._activate(state, active.setup)

    def _duplicates(self, active):
        if self._pairs is None:
            self._pairs = merge_actions.analyze(active.state)
        return self._pairs

    def duplicate_page(self, active, filters):
        page = filters.get("page", "1")
        status = filters.get("status", "pending")
        if not re.fullmatch(r"[1-9][0-9]{0,4}", page) or status not in ("pending", "rejected", "skipped"):
            raise WorkspaceError("Choose a valid duplicate page and status.")
        analysis = self._duplicates(active)
        selected = [item for item in analysis.pairs if merge_actions.decision_status(active.state, item) == status]
        names = {row["id"]: row["name"] for row in active.summaries}
        start = (int(page) - 1) * 25
        return {"items": [
            {"contacts": [{"id": identifier, "name": names[identifier]} for identifier in item.match.contacts],
             "fingerprint": item.fingerprint, "rules": item.match.rules, "reason": item.match.reason,
             "decisionKey": item.decision_key, "status": status,
             "revisions": {identifier: active.state.revisions.get(identifier, 0) for identifier in item.match.contacts}}
            for item in selected[start:start + 25]
        ], "total": len(selected), "pageSize": 25,
                "noticeCount": len(analysis.notices)}

    def duplicate_decision(self, payload):
        active = self.require_active(payload.get("session"))
        state = working.transact(self.vault, active.snapshot.id, payload.get("basis"), self._epoch(payload),
                                 "duplicate_decision", lambda state: merge_actions.decide(state, payload))
        return self._activate(state, active.setup)

    def merge_preview(self, payload):
        active = self.require_active(payload.get("session"))
        if payload.get("basis") != active.snapshot.sha256 or self._epoch(payload) != active.state.epoch:
            raise WorkspaceError("The session changed. Refresh the merge preview.", 409)
        pair = merge_actions.find(self._duplicates(active), payload.get("fingerprint"))
        return merge_actions.preview(active.state, pair, payload.get("survivor"), payload.get("selections", {}))

    def merge(self, payload):
        active = self.require_active(payload.get("session"))
        state = working.transact(self.vault, active.snapshot.id, payload.get("basis"), self._epoch(payload),
                                 "merge", lambda state: merge_actions.commit(state, payload))
        return self._activate(state, active.setup)

    def restore(self, payload):
        active = self.require_active(payload.get("session"))
        scope, contact = payload.get("scope"), payload.get("contact")
        if (payload.get("confirmed") is not True or scope not in ("contact", "all")
                or scope == "contact" and not isinstance(contact, str)
                or scope == "all" and contact is not None):
            raise WorkspaceError("Confirm the exact contact or full-session restore.")
        kind = "restore_contact" if scope == "contact" else "restore_session"
        state = working.transact(self.vault, active.snapshot.id, payload.get("basis"), self._epoch(payload),
                                 kind, lambda state: working.restoration(state, contact))
        return self._activate(state, active.setup)

    def history_page(self, active, filters):
        return history.page(self.vault, active.snapshot.id, filters)

    def history_event(self, active, filters):
        return history.event(self.vault, active.snapshot.id, filters)

    def _export_selection(self, payload):
        active = self.require_active(payload.get("session"))
        if payload.get("basis") != active.snapshot.sha256:
            raise WorkspaceError("The verified source changed. Refresh the export selection.", 409)
        scope, selected = payload.get("scope"), payload.get("selected")
        if (scope not in ("all", "selected") or scope == "all" and selected is not None
                or scope == "selected" and (not isinstance(selected, list) or not selected
                    or not all(isinstance(identifier, str) for identifier in selected)
                    or len(set(selected)) != len(selected))):
            raise WorkspaceError("Choose all contacts or a nonempty contact selection.")
        return active, tuple(sorted(selected)) if selected is not None else None

    def _export_plan(self, state, records, options):
        plan = migration.plan(state.original, records, options)
        counts = review.counts(self._rows)
        if counts["pending"] + counts["skipped"]:
            plan.findings.add("warning", "pending-cleanup", "Pending cleanup suggestions will not be applied to this export.")
        return plan

    def _approval_token(self, state, selected, options):
        value = ["destination-export-v1", state.original.id, state.original.sha256, state.epoch, selected, asdict(options)]
        return hmac.digest(self._draft_key, json.dumps(value, sort_keys=True).encode(), "sha256").hex()

    def export_preview(self, payload, *, report=False, progress=_quiet_progress):
        progress("Checking backup and contact selection…")
        active, selected = self._export_selection(payload)
        options = migration.Options.parse(payload.get("options"))
        with self.vault.export_snapshot(active.snapshot.id, selected=selected, expected_epoch=self._epoch(payload)) as (state, _, records):
            if state.original.sha256 != payload.get("basis"):
                raise WorkspaceError("The verified source changed. Refresh the export selection.", 409)
            progress("Analyzing destination compatibility…")
            plan = self._export_plan(state, records, options)
            result = plan.public(full=report)
            progress("Preparing compatibility results…", cancellable=False)
            if report:
                return result
            result["token"] = None if result["counts"].get("block") else self._approval_token(state, selected, options)
            return result

    def export(self, payload, *, progress=_quiet_progress):
        progress("Checking backup and contact selection…")
        active, selected = self._export_selection(payload)
        filename = payload.get("filename")
        if "options" not in payload:
            if active.setup and active.setup.destination != "generic":
                raise WorkspaceError("Review the destination compatibility plan before exporting.", 409)
            validate_filename(filename)
            return filename, self.vault.export(active.snapshot.id, selected=selected, expected_epoch=self._epoch(payload),
                                               acknowledge_warnings=payload.get("acknowledgeWarnings") is True)

        options = migration.Options.parse(payload["options"])
        validate_filename(filename, extensions=(options.extension,))
        with self.vault.export_snapshot(active.snapshot.id, selected=selected, expected_epoch=self._epoch(payload)) as (state, data, records):
            token = payload.get("token")
            if (state.original.sha256 != payload.get("basis") or not isinstance(token, str)
                    or not re.fullmatch(r"[a-f0-9]{64}", token)
                    or not hmac.compare_digest(token, self._approval_token(state, selected, options))):
                raise WorkspaceError("Review the current destination, contact selection and format before exporting.", 409)
            progress("Analyzing destination compatibility…")
            plan = self._export_plan(state, records, options)
            counts = plan.findings.counts()
            if counts.get("block"):
                raise WorkspaceError("Resolve the blocking destination compatibility findings before exporting.", 409)
            if counts.get("warning") and payload.get("acknowledgeWarnings") is not True:
                raise WorkspaceError("Acknowledge the destination warnings before exporting.", 409)
            if counts.get("transform") and payload.get("approveTransforms") is not True:
                raise WorkspaceError("Approve the listed destination transformations before exporting.", 409)
            if counts.get("exclude") and payload.get("approveExclusions") is not True:
                raise WorkspaceError("Approve the listed exclusions before exporting.", 409)
            progress("Generating and independently validating export…")
            if options.format == "vcf-original":
                return filename, verified_working_vcf(state, data, records, all_contacts=selected is None,
                                                      acknowledge_warnings=True)
            return filename, migration.finish(plan, state.original, data)

    def spreadsheet_download(self, payload):
        active = self.require_active(payload.get("session"))
        state = working.read(self.vault, active.snapshot.id)
        if (payload.get("basis"), self._epoch(payload)) != (state.original.sha256, state.epoch):
            raise WorkspaceError("The session changed. Refresh the spreadsheet export.", 409)
        format_ = payload.get("format")
        if format_ == "csv":
            if payload.get("acknowledged") is not True:
                raise WorkspaceError("Acknowledge the original CSV safety warning before downloading.")
            return "original-contacts.csv", "text/csv; charset=utf-8", spreadsheet.raw_csv(state.original)
        selected = payload.get("selected")
        if format_ != "xlsx" or selected is not None and (not isinstance(selected, list)
                or not all(isinstance(identifier, str) for identifier in selected)):
            raise WorkspaceError("Choose a valid working workbook or raw original CSV export.")
        return "working-contacts.xlsx", XLSX_TYPE, spreadsheet.workbook(self._workbook_key, state, selected)

    def spreadsheet_template(self):
        return "contact-template.xlsx", XLSX_TYPE, spreadsheet.workbook(self._workbook_key)

    def spreadsheet_import(self, metadata, data, *, apply):
        identifier = metadata.get("session")
        if identifier is None:
            self._require_closed()
            state = None
        else:
            active = self.require_active(identifier)
            state = working.read(self.vault, active.snapshot.id)
        token = hmac.digest(self._draft_key, json.dumps(["spreadsheet", identifier, state.epoch if state else None,
                            sha256(data).hexdigest()], separators=(",", ":")).encode(), "sha256").hex()
        if apply and (metadata.get("confirmed") is not True or not isinstance(metadata.get("token"), str)
                      or not hmac.compare_digest(metadata["token"].encode(), token.encode())):
            raise WorkspaceError("The workbook or session changed. Keep your file and preview the workbook again.", 409)
        parsed = spreadsheet.parse(data, self._workbook_key)
        if not apply or state is None:
            plan = spreadsheet.plan(parsed, self._workbook_key, state)
            summary = plan.summary()
        if not apply:
            return {**summary, "token": token if plan.detail else None, "standalone": state is None}
        if state is None:
            if not plan.added:
                raise WorkspaceError("Enter at least one contact in the blank template.", 422)
            source = b"".join(plan.added)
            return self.import_bytes("spreadsheet-contacts.vcf", source,
                                     ImportSetup("Spreadsheet contacts", "generic", "generic", "cleanup"))

        def prepare(current):
            return spreadsheet.plan(parsed, self._workbook_key, current).update(current)

        updated = working.transact(self.vault, identifier, state.original.sha256, state.epoch, "spreadsheet", prepare)
        return self._activate(updated, active.setup)

    def _stage_token(self, payload):
        serialized = json.dumps({name: payload.get(name) for name in
                                 ("session", "basis", "contact", "revision", "edits")}, sort_keys=True)
        return hmac.digest(self._draft_key, serialized.encode(), "sha256").hex()

    def validate_draft(self, payload: dict):
        active = self.require_active(payload.get("session"))
        if payload.get("basis") != active.snapshot.sha256:
            raise WorkspaceError("The verified source changed. Reopen the contact and review the draft.", 409)
        if any(issue.blocking for issue in active.snapshot.issues):
            raise WorkspaceError("Import integrity issues must be resolved before staging edits.", 409)
        identifier = payload.get("contact")
        card = active.get_card(identifier)
        revision = payload.get("revision")
        if revision is not None and (type(revision) is not int or revision != active.state.revisions.get(identifier, 0)):
            raise WorkspaceError("The contact changed. Reopen it and review the current values.", 409)
        edited, targets = _validated_preview(card, payload.get("edits"))
        warnings = []
        if not active.state.migration_only:
            for finding in _checks(active.state.configuration.effective()).scan(edited):
                for field in finding.evidence.fields:
                    if field.index in targets:
                        warnings.append({"edit": targets[field.index], "rule": finding.rule_id,
                                         "message": finding.evidence.reason})
                        break
        result = {"state": "staged", "warnings": warnings}
        if revision is not None and not active.state.migration_only:
            result["token"] = self._stage_token(payload)
        return result

    def save_draft(self, payload):
        active = self.require_active(payload.get("session"))
        contact = payload.get("contact")
        active.get_card(contact)
        revision, token = payload.get("revision"), payload.get("token")
        if (type(revision) is not int or not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{64}", token)
                or not hmac.compare_digest(token, self._stage_token(payload))):
            raise WorkspaceError("Stage the current draft before saving it.", 409)
        filters, finding = payload.get("next"), payload.get("finding")
        previous = self._review_cursor(filters)
        if filters is not None and (not isinstance(finding, str) or not re.fullmatch(r"[0-9a-f]{64}", finding)):
            raise WorkspaceError("Choose a valid finding to resume review.")

        def prepare(state):
            card = next((record.card for record in state.snapshot.records if record.id == contact), None)
            if card is None or state.revisions.get(contact, 0) != revision:
                raise WorkspaceError("The contact changed. Reopen it and review the current values.", 409)
            edited, _ = _validated_preview(card, payload.get("edits"))
            return working.Update({contact: edited}, {}, {contact: revision})

        state = working.transact(self.vault, active.snapshot.id, payload.get("basis"), None, "manual", prepare)
        result = self._activate(state, active.setup)
        if filters is not None:
            result["nextFinding"] = review.next_pending(previous, self._rows, {finding}, filters)
        return result

    def contact_membership(self, payload):
        active = self.require_active(payload.get("session"))
        action, source = payload.get("action"), payload.get("contact")
        if action not in ("create", "delete", "duplicate") or action == "create" and source is not None:
            raise WorkspaceError("Choose a supported contact action.")
        if action == "delete" and payload.get("confirm") != source:
            raise WorkspaceError("Confirm deletion of this exact working contact.")
        identifier = str(uuid4()) if action != "delete" else source

        def prepare(state):
            revision = 0
            card = None
            if action != "create":
                if not isinstance(source, str):
                    raise WorkspaceError("Choose the original working contact.")
                card = merge_actions.records(state).get(source)
                revision = payload.get("revision")
                if card is None or type(revision) is not int or revision != state.revisions.get(source, 0):
                    raise WorkspaceError("The contact changed. Reopen it and review the current values.", 409)
                if source in state.merged.values():
                    raise WorkspaceError("Undo the active merge or restore the session before using this action.", 409)
            if action == "delete":
                uids = {p.text.casefold().removeprefix("urn:uuid:") for p in card.properties
                        if p.name == "UID" and p.text}
                if uids and any(p.name in {"RELATED", "MEMBER"} and p.text
                                and p.text.casefold().removeprefix("urn:uuid:") in uids
                                for record in state.snapshot.records if record.id != source for p in record.card.properties):
                    raise WorkspaceError("Another working contact references this provider ID. Keep this contact.", 409)
                return working.Update({}, {}, {source: revision}, presence={source: False})
            if len(state.snapshot.records) >= vcf.MAX_RECORDS:
                raise WorkspaceError("The working session has reached the contact limit.")
            if card is None:
                name = _edit_value("FN", [payload.get("name")])
                card = Card(0, 0, "4.0", (Property("", "VERSION", (), b"4.0", "4.0"),
                                          Property("", "FN", (), name.encode(), name)))
            else:
                if any(any(key == "PID" for key, _ in p.parameters)
                       or p.name in _COPY_EXCLUDED and p.group
                       or p.name.startswith("X-") and p.name not in _COPY_EXCLUDED
                       and p.name.rsplit("-", 1)[-1] in {"ID", "UID", "GUID", "PID"}
                       for p in card.properties):
                    raise WorkspaceError("This contact has linked or unrecognized provider identifiers and cannot be copied safely.", 409)
                card = replace(card, properties=tuple(p for p in card.properties if p.name not in _COPY_EXCLUDED))
            record = Record(identifier, card)
            try:
                data = modified_export.render(b"", (), (record,))
                modified_export.verify(data, b"", (), (record,))
            except vcf.VcfError:
                raise WorkspaceError("This contact could not be copied or created without changing its data or encoding.", 422) from None
            return working.Update({}, {}, {identifier: 0}, detail={"source": source} if source else {},
                                  presence={identifier: True}, additions={identifier: data})

        state = working.transact(self.vault, active.snapshot.id, payload.get("basis"), self._epoch(payload), action, prepare)
        result = self._activate(state, active.setup)
        contact = _summary(identifier, self.active.cards[identifier]) if action != "delete" else None
        return {"active": result, "contact": contact}


@lru_cache(maxsize=16)
def _checks(profile):
    from .cleanup import Engine
    from .rule_set import rules

    ids = {"R015", "R023", "R038", "R112", "R113"}
    # The editor's validation warnings remain visible even if optional review rules are hidden.
    return Engine(rule for rule in rules(**profile.engine_options()) if rule.id in ids)


def _edit_value(name: str, values) -> str:
    if (not isinstance(values, list) or not 1 <= len(values) <= 20
            or any(not isinstance(value, str) or len(value) > MAX_EDITOR_CHARS
                   or any((ord(char) < 32 and char != "\n") or 127 <= ord(char) <= 159
                          or 0xD800 <= ord(char) <= 0xDFFF for char in value)
                   or ("\n" in value and name != "NOTE") for value in values)
            or sum(map(len, values)) > MAX_EDITOR_CHARS):
        raise WorkspaceError(f"Review the size and characters of the {name} field.", 422)
    fixed = PARTS.get(name)
    if (fixed is not None and len(values) != fixed
            or name not in PARTS and name not in {"CATEGORIES", "NICKNAME"} and len(values) != 1):
        raise WorkspaceError(f"Review the number of components of the {name} field.", 422)
    if not any(value.strip() for value in values):
        raise WorkspaceError(f"Add a value to {name} or remove that field.", 422)
    if name in PARTS:
        return ";".join(map(_escaped, values))
    if name in {"CATEGORIES", "NICKNAME"}:
        return ",".join(map(_escaped, values))
    if name in {"TEL", "EMAIL", "URL", "IMPP", "BDAY", "ANNIVERSARY"}:
        return values[0]
    return _escaped(values[0])


def _validated_preview(card: Card, edits, *, spreadsheet_labels: bool = False) -> tuple[Card, dict[int, int]]:
    if not isinstance(edits, list) or len(edits) > MAX_DRAFT_EDITS:
        raise WorkspaceError("Stage up to 200 changes for one contact at a time.", 422)
    originals = list(card.properties)
    updates = {}
    additions = []
    for step, edit in enumerate(edits):
        if not isinstance(edit, dict) or set(edit) != {"name", "index", "parts", "label"}:
            raise WorkspaceError("The draft contains an invalid change.", 422)
        name, index, values, label = (edit[key] for key in ("name", "index", "parts", "label"))
        if not isinstance(name, str) or name not in EDITABLE:
            raise WorkspaceError("Protected properties cannot be edited.", 422)
        if spreadsheet_labels and label is not None:
            labels = label.split(",") if isinstance(label, str) and label else []
            if (name not in {"TEL", "EMAIL", "ADR"} or not isinstance(label, str) or len(labels) > 12
                    or any(not _LABEL.fullmatch(item) for item in labels)):
                raise WorkspaceError("Use comma-separated labels with letters, digits or hyphens.", 422)
        if index is None:
            if values is None or not spreadsheet_labels and label is not None and (
                not isinstance(label, str) or name not in {"TEL", "EMAIL", "ADR"} or not _LABEL.fullmatch(label)
            ):
                raise WorkspaceError("Use an optional label tag with letters, digits or hyphens.", 422)
            value = _edit_value(name, values)
            params = (("TYPE", label.encode("ascii")),) if label else ()
            additions.append((step, Property("", name, params, value.encode("utf-8"), value)))
        else:
            if (type(index) is not int or not 0 <= index < len(originals) or index in updates
                    or originals[index].name != name or _parts(originals[index]) is None
                    or label is not None and not spreadsheet_labels):
                raise WorkspaceError("The source field or its metadata is protected or out of date.", 422)
            old = originals[index]
            if values is None:
                if old.group:
                    raise WorkspaceError("A linked field must stay with its original group.", 422)
                updates[index] = (step, None)
            else:
                value = _edit_value(name, values)
                params = old.parameters
                if label is not None:
                    # Bare legacy tags and unusual TYPE forms have semantics beyond plain label tags.
                    if any(not raw or key == "TYPE" and not re.fullmatch(rb"[A-Za-z0-9,-]+", raw)
                           for key, raw in params):
                        raise WorkspaceError("The original label metadata requires manual review.", 422)
                    params = tuple((key, raw) for key, raw in params if key != "TYPE")
                    if label:
                        params += (("TYPE", label.encode("ascii")),)
                changed = replace(old, parameters=params)
                if values != _parts(old):
                    changed = replace(changed, value=value.encode("utf-8"), text=value)
                updates[index] = (step, changed)
    planned = []
    targets = {}
    for step, prop in [*(updates.get(i, (None, prop)) for i, prop in enumerate(originals)), *additions]:
        if prop is not None:
            if step is not None:
                targets[len(planned)] = step
            planned.append(prop)
    required = {"N"} if card.version == "2.1" else {"N", "FN"} if card.version == "3.0" else {"FN"}
    if not required <= {prop.name for prop in planned if not prop.group and prop.text}:
        raise WorkspaceError("Keep the required display or structured name fields.", 422)
    for _, prop in additions:
        if (prop.name not in REPEATABLE and not (prop.name == "FN" and card.version == "4.0")
                and sum(item.name == prop.name for item in planned) > 1):
            raise WorkspaceError(f"{prop.name} already exists. Edit that field instead.", 422)
    return replace(card, properties=tuple(planned)), targets
