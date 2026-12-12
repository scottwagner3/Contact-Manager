export type Setup = {name: string; source: string; destination: string; intent: "cleanup" | "migration" | "combined"};
export type Saved = {id: string; filename: string; imported_at: string; contacts: number; setup: Setup | null; backup_available?: boolean};
export type Issue = {code: string; line: number; blocking: boolean};
export type ReviewCounts = {pending: number; accepted: number; rejected: number; skipped: number; automatic: number; categories: Record<string, number>};
export type OperationStatus = {stage: string; cancelling: boolean; cancellable: boolean};
export type Active = Saved & {name: string; basis: string; backup_name: string; issues: Issue[];
  epoch: number; modified: boolean; mergedCount: number; undoAvailable: boolean; migrationOnly: boolean;
  preferences: {standard: Profile; overrides: Overrides; effective: Profile}; review: ReviewCounts;
  sourceInspection: SourceInspection; issueCategories: string[]; automaticError?: string;
  nextFinding?: {id: string | null; page: number}};
export type SourceInspection = {format: string; versions: Record<string, number>; provider: string | null;
  marked: number; message: string; mismatch: boolean; legacyTextCards: number; linkedCards: number; photoCards: number};
export type Provider = {name: string; formats: string[]; source: string; destination: string; help: string | null};
export type ProviderCatalog = {providers: Record<string, Provider>; formats: Record<string, string>};
export type ExportOptions = {destination: string; format: string; exclude: boolean};
type CompatibilityLevel = "block" | "warning" | "transform" | "exclude";
export type CompatibilityPreview = {token: string | null; count: number; format: string; rule: string;
  counts: Partial<Record<CompatibilityLevel, number>>; validation: string;
  findings: {level: CompatibilityLevel; code: string; message: string; field: string | null; count: number}[]};
export type ExportApproval = {acknowledgeWarnings: boolean; approveTransforms: boolean; approveExclusions: boolean};
export type Mode = "A" | "P" | "M" | "I";
export type Profile = {name_order: string | null; phone_format: string; phone_region: string | null;
  alternate_regions: string[]; region_style: string; street_style: string; modes: Record<string, Mode>};
export type Overrides = Partial<Omit<Profile, "modes">> & {modes?: Record<string, Mode | null>};
export type Display = {theme: "system" | "light" | "dark"; textSize: "standard" | "large";
  contrast: "standard" | "high"; sidebar: "expanded" | "compact"; columns: string[]; sort: string;
  dateFormat: "system" | "ymd" | "mdy" | "dmy"};
export type Settings = {revision: number; standard: Profile; display: Display; retentionDays: number; regionConfirmed: boolean};
export type SettingsChange = Partial<Omit<Settings, "revision" | "display">> & {display?: Partial<Display>};
export type RuleSpec = {id: string; category: string; default: Mode; allowed: Mode[]};
export type SettingsInfo = {settings: Settings; rules: RuleSpec[]; regions: string[]};
export type StorageInfo = {sessions: Saved[]; retentionDays: number;
  backups: {id: string; filename: string | null; imported_at: string | null; due: boolean; available: boolean}[]};
export type Decision = "accepted" | "rejected" | "skipped";
export type ReviewFilters = {category: string; rule: string; contact: string};
export type ReviewCursor = {finding: string; filters: ReviewFilters};
export type ReviewRow = {id: string; contact: string; contactName: string; revision: number; rule: string;
  category: string; reason: string; confidence: string; mode: "A" | "P" | "M"; blockedBy: string[];
  choices: string[]; eligible: boolean; status: "pending" | Decision; automatic?: boolean;
  fields: {name: string; index: number; value: string}[];
  changes: {field: {name: string; index: number | null}; before: string | null; after: string | null;
    parameters: [string, string][] | null}[]};
export type ReviewPage = {rows: ReviewRow[]; total: number; pageSize: number; rules: string[]; categories: string[]; counts: ReviewCounts};
export type Duplicate = {
  contacts: {id: string; name: string}[]; fingerprint: string | null; rules: string[]; reason: string;
  decisionKey: string; status: "pending" | "rejected" | "skipped"; revisions: Record<string, number>;
};
export type DuplicatePage = {items: Duplicate[]; total: number; pageSize: number; noticeCount: number};
export type PropertyPreview = {name: string; group: string; value: string; parameters: [string, string][]};
export type MergePreview = {
  pair: string[]; fingerprint: string; survivor: string; revisions: Record<string, number>;
  ready: boolean; blocked: string | null;
  fields: (PropertyPreview & {id: number; keep: boolean; sources: {contact: string; index: number}[]})[];
  conflicts: {id: string; reason: string; fields: number[]; options: string[]}[];
};
export type HistoryEvent = {id: number; timestamp: string; kind: string; undone: boolean;
  contactCount: number; decisionCount: number; detail: Record<string, unknown>};
type HistoricalDecision = null | {contact: string; status: string; rule: string; reason: string; choice: string | null};
export type HistoryPage = {events: HistoryEvent[]; total: number; pageSize: number};
export type HistoryDetail = HistoryEvent & {pageSize: number; page: number; decisions: HistoricalDecision[][];
  contacts: {contact: string; name: string; before: PropertyPreview[]; after: PropertyPreview[];
             beforeSurvivor: string | null; afterSurvivor: string | null}[]};
export type Home = {active: Active | null; sessions: Saved[]; recentSession: string | null; settings: Settings;
  providerCatalog: ProviderCatalog};
export type Contact = {id: string; name: string; organization: string; phone: string; email: string; kind: string};
export type List = {contacts: Contact[]; total: number; page: number; pageSize: number};
export type Field = {
  index: number; name: string; group: string; label: string; parts: string[] | null;
  editable: boolean; parameters: [string, string][]; original: string | null;
  truncated: boolean; binaryBytes: number | null;
};
export type Detail = {id: string; revision: number; version: string; basis: string; fields: Field[]; omittedFields: number};
export type Edit = {key: string; index: number | null; name: string; parts: string[] | null; label: string | null};
export type Draft = {revision?: number; token?: string; edits: Edit[]; staged: boolean; warnings: {edit: number; rule: string; message: string}[]};
export type SpreadsheetPreview = {
  token: string | null; standalone: boolean; edited: number; added: number; deleted: number; cleared: number;
  missing: string[]; recovered: number; cached: number;
  rows: {row: number | null; id: string | null; contact: string; action: "edit" | "add" | "delete";
    cells: {column: string; before: string; after: string}[]}[];
};

export function readPref(key: string, fallback: string) {
  try { return localStorage.getItem("cm-" + key) ?? fallback; } catch { return fallback; }
}

export function formatDate(value: string, order: Display["dateFormat"], time = false) {
  const date = new Date(value);
  if (order === "system") return time ? date.toLocaleString() : date.toLocaleDateString();
  const year = String(date.getFullYear());
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  const text = order === "ymd" ? `${year}-${month}-${day}` : order === "mdy" ? `${month}/${day}/${year}` : `${day}/${month}/${year}`;
  return time ? `${text} ${date.toLocaleTimeString()}` : text;
}

function accessToken() {
  const fragment = new URLSearchParams(location.hash.slice(1)).get("access");
  if (fragment !== null) {
    history.replaceState(null, "", location.pathname);
    if (/^[0-9a-f]{64}$/.test(fragment)) {
      try { sessionStorage.setItem("cm-access", fragment); } catch { /* Private mode may block storage. */ }
      return fragment;
    }
  }
  try { return sessionStorage.getItem("cm-access") ?? ""; } catch { return ""; }
}

const access = accessToken();
// A private link may be opened in the same tab as the public shell.
window.addEventListener("hashchange", () => {
  if (new URLSearchParams(location.hash.slice(1)).has("access")) location.reload();
});
const auth = {"X-Contact-Session": access};
let csrf = "";

async function checked(response: Response) {
  if (!response.ok) {
    if (response.status === 403) throw new Error("Open the private link printed when you started Contact Manager.");
    const error = await response.json().catch(() => null);
    throw new Error(error?.error ?? "The local server could not complete the request. Try again.");
  }
  return response;
}

async function request(path: string, data?: object, signal?: AbortSignal, operation?: string) {
  const headers: Record<string, string> = data === undefined ? {...auth} :
    {...auth, "Content-Type": "application/json", "X-Contact-CSRF": csrf};
  if (operation) headers["X-Contact-Operation"] = operation;
  return checked(await fetch(path, {
    method: data === undefined ? "GET" : "POST", signal, mode: "same-origin",
    headers,
    body: data === undefined ? undefined : JSON.stringify(data),
  }));
}

async function workbookUpload(path: string, active: Active | null, file: File, token?: string) {
  return checked(await fetch(path, {method: "POST", mode: "same-origin", body: file, headers: {
    ...auth, "Content-Type": "application/octet-stream", "X-Contact-CSRF": csrf,
    "X-Contact-Spreadsheet": JSON.stringify({session: active?.id ?? null, token, confirmed: !!token}),
  }}));
}

function basis(active: Active) {
  return {session: active.id, basis: active.basis, epoch: active.epoch};
}

async function saveDownload(response: Response, filename: string) {
  const url = URL.createObjectURL(await response.blob());
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function draftPayload(session: string, contact: Detail, edits: Edit[]) {
  return {session, contact: contact.id, basis: contact.basis, revision: contact.revision,
    edits: edits.map(({index, name, parts, label}) => ({index, name, parts, label}))};
}

export const api = {
  async connect() {
    const status: {csrf: string; vault: boolean} = await (await request("/api/status")).json();
    csrf = status.csrf;
    if (!status.vault) throw new Error("Start Contact Manager with an existing encrypted vault, then open its private link.");
    return api.home();
  },
  async home(): Promise<Home> { return (await request("/api/workspace")).json(); },
  async settings(signal: AbortSignal): Promise<SettingsInfo> { return (await request("/api/settings", undefined, signal)).json(); },
  async saveSettings(settings: Settings, changes: SettingsChange, apply?: Active): Promise<{settings: Settings; active: Active | null}> {
    return (await request("/api/settings", {revision: settings.revision, changes, apply: apply ? basis(apply) : null})).json();
  },
  async sessionSettings(active: Active, revision: number, overrides: Overrides, adoptStandard: boolean): Promise<Active> {
    return (await request("/api/settings/session", {...basis(active), revision, overrides, adoptStandard})).json();
  },
  async storage(signal?: AbortSignal): Promise<StorageInfo> {
    return (await request("/api/storage", undefined, signal)).json();
  },
  async storageDelete(id: string, action: "session" | "backup"): Promise<StorageInfo> {
    return (await request("/api/storage/delete", {id, action, confirm: id})).json();
  },
  async storedBackup(id: string) {
    const response = await request("/api/storage/backup?" + new URLSearchParams({id}));
    const encoded = response.headers.get("Content-Disposition")?.split("filename*=UTF-8''")[1];
    await saveDownload(response, encoded ? decodeURIComponent(encoded) : "original-backup.vcf");
  },
  async operationStatus(id: string, signal?: AbortSignal): Promise<OperationStatus> {
    return (await request("/api/operation", undefined, signal, id)).json();
  },
  async cancelOperation(id: string): Promise<OperationStatus> {
    // No request body is needed for cancellation. The normal POST credentials still apply.
    return checked(await fetch("/api/operation/cancel", {method: "POST", mode: "same-origin",
      headers: {...auth, "X-Contact-CSRF": csrf, "X-Contact-Operation": id}})).then(response => response.json());
  },
  async open(session: string, operation?: string): Promise<Active> {
    return (await request("/api/session/open", {session}, undefined, operation)).json();
  },
  async close(session: string) { await request("/api/session/close", {session}); },
  async contacts(query: Record<string, string>, signal: AbortSignal): Promise<List> {
    return (await request("/api/contacts?" + new URLSearchParams(query), undefined, signal)).json();
  },
  async detail(session: string, id: string, signal: AbortSignal): Promise<Detail> {
    return (await request("/api/contact?" + new URLSearchParams({session, id}), undefined, signal)).json();
  },
  async stage(session: string, contact: Detail, edits: Edit[]): Promise<{state: "staged"; token?: string; warnings: Draft["warnings"]}> {
    return (await request("/api/contact/validate", draftPayload(session, contact, edits))).json();
  },
  async save(session: string, contact: Detail, draft: Draft, resume?: ReviewCursor | null): Promise<Active> {
    return (await request("/api/contact/save", {...draftPayload(session, contact, draft.edits), token: draft.token,
      next: resume?.filters, finding: resume?.finding})).json();
  },
  async membership(active: Active, action: "create" | "delete" | "duplicate", name?: string, detail?: Detail):
    Promise<{active: Active; contact: Contact | null}> {
    return (await request("/api/contact/membership", {...basis(active), action, name, contact: detail?.id,
      revision: detail?.revision, confirm: action === "delete" ? detail?.id : undefined})).json();
  },
  async review(query: Record<string, string>, signal: AbortSignal): Promise<ReviewPage> {
    return (await request("/api/review?" + new URLSearchParams(query), undefined, signal)).json();
  },
  async decide(active: Active, rows: ReviewRow[], status: Decision, choice?: string, next?: ReviewFilters): Promise<Active> {
    return (await request("/api/review/decide", {
      session: active.id, basis: active.basis, epoch: active.epoch, choice, status, next,
      ids: rows.map(row => row.id), revisions: Object.fromEntries(rows.map(row => [row.contact, row.revision])),
    })).json();
  },
  async automatic(active: Active, operation?: string): Promise<Active> {
    return (await request("/api/review/automatic", basis(active), undefined, operation)).json();
  },
  async undo(active: Active): Promise<Active> {
    return (await request("/api/session/undo", {session: active.id, basis: active.basis, epoch: active.epoch})).json();
  },
  async duplicates(active: Active, page: number, status: Duplicate["status"], signal: AbortSignal): Promise<DuplicatePage> {
    return (await request("/api/duplicates?" + new URLSearchParams({session: active.id, page: String(page), status}),
      undefined, signal)).json();
  },
  async decideDuplicate(active: Active, pair: Duplicate, status: Duplicate["status"]): Promise<Active> {
    return (await request("/api/merge/decision", {...basis(active), decisionKey: pair.decisionKey,
      revisions: pair.revisions, status})).json();
  },
  async previewMerge(active: Active, fingerprint: string, survivor: string, selections: Record<string, string>,
    signal: AbortSignal): Promise<MergePreview> {
    return (await request("/api/merge/preview", {...basis(active), fingerprint, survivor, selections}, signal)).json();
  },
  async merge(active: Active, preview: MergePreview, selections: Record<string, string>): Promise<Active> {
    return (await request("/api/merge/apply", {...basis(active), confirmed: true,
      fingerprint: preview.fingerprint, survivor: preview.survivor, revisions: preview.revisions, selections})).json();
  },
  async restore(active: Active, contact?: string): Promise<Active> {
    return (await request("/api/session/restore", {...basis(active), confirmed: true,
      scope: contact ? "contact" : "all", contact: contact ?? null})).json();
  },
  async history(query: Record<string, string>, signal: AbortSignal): Promise<HistoryPage> {
    return (await request("/api/history?" + new URLSearchParams(query), undefined, signal)).json();
  },
  async historyEvent(active: Active, id: number, page: number, signal: AbortSignal): Promise<HistoryDetail> {
    return (await request("/api/history/event?" + new URLSearchParams({session: active.id, id: String(id),
      page: String(page)}), undefined, signal)).json();
  },
  async compatibility(active: Active, options: ExportOptions, selected: string[] | null, operation?: string): Promise<CompatibilityPreview> {
    return (await request("/api/session/export/preview", exportPayload(active, options, selected), undefined, operation)).json();
  },
  async compatibilityReport(active: Active, options: ExportOptions, selected: string[] | null, operation?: string) {
    await saveDownload(await request("/api/session/export/report", exportPayload(active, options, selected), undefined, operation),
      "contact-compatibility-report.json");
  },
  async export(active: Active, options: ExportOptions, selected: string[] | null, filename: string, token: string,
    approval: ExportApproval, operation?: string) {
    const response = await request("/api/session/export", {...exportPayload(active, options, selected), filename, token, ...approval},
      undefined, operation);
    await saveDownload(response, filename);
    return {count: Number(response.headers.get("X-Contact-Count")), hash: response.headers.get("X-Contact-SHA256")};
  },
  async backup(active: Active) {
    const response = await request("/api/session/backup?" + new URLSearchParams({session: active.id}));
    await saveDownload(response, active.backup_name);
  },
  async spreadsheetTemplate() {
    await saveDownload(await request("/api/spreadsheet/template"), "contact-template.xlsx");
  },
  async spreadsheetDownload(active: Active, format: "xlsx" | "csv", selected: string[] | null, acknowledged = false, operation?: string) {
    const response = await request("/api/spreadsheet/download", {...basis(active), format, selected, acknowledged}, undefined, operation);
    await saveDownload(response, format === "xlsx" ? "working-contacts.xlsx" : "original-contacts.csv");
  },
  async spreadsheetPreview(active: Active | null, file: File): Promise<SpreadsheetPreview> {
    return (await workbookUpload("/api/spreadsheet/preview", active, file)).json();
  },
  async spreadsheetApply(active: Active | null, file: File, token: string): Promise<Active> {
    return (await workbookUpload("/api/spreadsheet/apply", active, file, token)).json();
  },
  upload(file: File, setup: Setup, progress: (value: number | null) => void, operation?: string): Promise<Active> {
    return new Promise((resolve, reject) => {
      const call = new XMLHttpRequest();
      call.open("POST", "/api/import");
      call.responseType = "json";
      call.setRequestHeader("X-Contact-Session", access);
      call.setRequestHeader("X-Contact-CSRF", csrf);
      if (operation) call.setRequestHeader("X-Contact-Operation", operation);
      call.setRequestHeader("Content-Type", "application/octet-stream");
      call.setRequestHeader("X-Contact-Import", encodeURIComponent(JSON.stringify({...setup, filename: file.name})));
      call.upload.onprogress = (event) => {
        if (event.lengthComputable) progress(Math.min(100, Math.floor(100 * event.loaded / event.total)));
      };
      call.upload.onload = () => progress(null);
      call.onerror = () => reject(new Error("The upload connection was interrupted. Check the local server and try again."));
      call.onload = () => call.status === 201 ? resolve(call.response) :
        reject(new Error(call.response?.error ?? "The import failed. Check the private launch link and choose the file again."));
      progress(0);
      call.send(file);
    });
  },
};

function exportPayload(active: Active, options: ExportOptions, selected: string[] | null) {
  return {...basis(active), options, selected, scope: selected === null ? "all" : "selected"};
}

export function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "The local operation could not be completed.";
}
