export type Setup = {name: string; source: string; destination: string; intent: "cleanup" | "migration" | "combined"};
export type Saved = {id: string; filename: string; imported_at: string; contacts: number; setup: Setup | null};
export type Issue = {code: string; line: number; blocking: boolean};
export type ReviewCounts = {pending: number; accepted: number; rejected: number; skipped: number; categories: Record<string, number>};
export type Active = Saved & {name: string; basis: string; backup_name: string; issues: Issue[];
  epoch: number; modified: boolean; undoAvailable: boolean; migrationOnly: boolean; review: ReviewCounts};
export type Decision = "accepted" | "rejected" | "skipped";
export type ReviewRow = {id: string; contact: string; contactName: string; revision: number; rule: string;
  category: string; reason: string; confidence: string; mode: "A" | "P" | "M"; blockedBy: string[];
  choices: string[]; eligible: boolean; status: "pending" | Decision;
  fields: {name: string; index: number; value: string}[];
  changes: {field: {name: string; index: number | null}; before: string | null; after: string | null;
    parameters: [string, string][] | null}[]};
export type ReviewPage = {rows: ReviewRow[]; total: number; pageSize: number; rules: string[]; categories: string[]; counts: ReviewCounts};
export type Home = {active: Active | null; sessions: Saved[]};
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

export const providers: Record<string, string> = {
  generic: "Generic vCard", icloud: "Apple Contacts / iCloud", google: "Google Contacts",
  outlook: "Outlook", android: "Android", unknown: "Unknown",
};

export function readPref(key: string, fallback: string) {
  try { return localStorage.getItem("cm-" + key) ?? fallback; } catch { return fallback; }
}

export function writePref(key: string, value: string) {
  try { localStorage.setItem("cm-" + key, value); } catch { /* Optional browser preference. */ }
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

async function request(path: string, data?: object, signal?: AbortSignal) {
  const response = await fetch(path, {
    method: data === undefined ? "GET" : "POST", signal, mode: "same-origin",
    headers: data === undefined ? auth : {...auth, "Content-Type": "application/json", "X-Contact-CSRF": csrf},
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  if (!response.ok) {
    if (response.status === 403) throw new Error("Open the private link printed when you started Contact Manager.");
    const error = await response.json().catch(() => null);
    throw new Error(error?.error ?? "The local server could not complete the request. Try again.");
  }
  return response;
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
  async open(session: string): Promise<Active> { return (await request("/api/session/open", {session})).json(); },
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
  async save(session: string, contact: Detail, draft: Draft): Promise<Active> {
    return (await request("/api/contact/save", {...draftPayload(session, contact, draft.edits), token: draft.token})).json();
  },
  async review(query: Record<string, string>, signal: AbortSignal): Promise<ReviewPage> {
    return (await request("/api/review?" + new URLSearchParams(query), undefined, signal)).json();
  },
  async decide(active: Active, rows: ReviewRow[], status: Decision, choice?: string): Promise<Active> {
    return (await request("/api/review/decide", {
      session: active.id, basis: active.basis, epoch: active.epoch, choice, status,
      ids: rows.map(row => row.id), revisions: Object.fromEntries(rows.map(row => [row.contact, row.revision])),
    })).json();
  },
  async undo(active: Active): Promise<Active> {
    return (await request("/api/session/undo", {session: active.id, basis: active.basis, epoch: active.epoch})).json();
  },
  async backup(active: Active) {
    const response = await request("/api/session/backup?" + new URLSearchParams({session: active.id}));
    const url = URL.createObjectURL(await response.blob());
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = active.backup_name;
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  },
  upload(file: File, setup: Setup, progress: (value: number | null) => void): Promise<Active> {
    return new Promise((resolve, reject) => {
      const call = new XMLHttpRequest();
      call.open("POST", "/api/import");
      call.responseType = "json";
      call.setRequestHeader("X-Contact-Session", access);
      call.setRequestHeader("X-Contact-CSRF", csrf);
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

export function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "The local operation could not be completed.";
}
