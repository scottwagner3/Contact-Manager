import {useEffect, useState} from "react";
import {api, errorMessage, formatDate, type Active, type Display, type Duplicate, type DuplicatePage, type HistoryDetail,
  type HistoryPage, type List, type MergePreview, type PropertyPreview} from "./api";

export function Pager({page, total, size, update, busy}: {
  page: number; total: number; size: number; update: (value: number) => void; busy: boolean;
}) {
  if (total <= size) return null;
  return <div className="pagination">
    <button className="secondary" disabled={page === 1 || busy} onClick={() => update(page - 1)}>Previous</button>
    <span>Page {page} of {Math.ceil(total / size)}</span>
    <button className="secondary" disabled={page * size >= total || busy} onClick={() => update(page + 1)}>Next</button>
  </div>;
}

function PropertyList({items}: {items: PropertyPreview[]}) {
  return <dl className="property-list">{items.map((item, i) => <div key={i}>
    <dt>{item.group ? `${item.group}.` : ""}{item.name}</dt>
    <dd>{item.value || "Empty value"}</dd>
    {item.parameters.length > 0 && <dd className="muted small">{item.parameters.map(([key, value]) =>
      value ? `${key}=${value}` : key).join(" · ")}</dd>}
  </div>)}</dl>;
}

export function Duplicates({active, hasDrafts, saved, refresh}: {
  active: Active; hasDrafts: (ids: string[]) => boolean;
  saved: (active: Active, ids: string[]) => void; refresh: () => Promise<void>;
}) {
  const [list, setList] = useState<DuplicatePage | null>(null);
  const [page, setPage] = useState(1);
  const [attempt, setAttempt] = useState(0);
  const [error, setError] = useState("");
  const [pair, setPair] = useState<Duplicate | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setError("");
    setList(null);
    api.duplicates(active, page, controller.signal).then(setList).catch(failure => {
      if (!controller.signal.aborted) setError(errorMessage(failure));
    });
    return () => controller.abort();
  }, [active.id, active.epoch, page, attempt]);

  return <section className="panel review-panel" aria-label="Duplicate candidates">
    {error && <p role="alert" className="notice error">{error}</p>}
    {!list && !error && <p role="status">Recomputing duplicate candidates…</p>}
    {list && <p role="status">{list.total} duplicate pairs
      {list.noticeCount > 0 && ` · ${list.noticeCount} contacts need individual review`}</p>}
    {list && !list.items.length && <div className="empty"><h2>No duplicate pairs</h2>
      <p>Review remains limited to directly corroborated pairs.</p></div>}
    <ul className="sessions">
      {list?.items.map(item => <li key={item.contacts.map(contact => contact.id).join(":")}>
        <div><strong>{item.contacts.map(contact => contact.name).join(" / ")}</strong>
          <p>{item.reason} · {item.rules.join(", ")}</p></div>
        {item.fingerprint && <button className="secondary" onClick={() => setPair(item)}>Preview merge</button>}
      </li>)}
    </ul>
    {list && <Pager page={page} total={list.total} size={list.pageSize} update={setPage} busy={false}/>}
    {pair && <PairEditor key={pair.fingerprint} pair={pair} active={active} hasDrafts={hasDrafts}
      cancel={() => setPair(null)}
      refresh={async () => { setPair(null); await refresh(); setAttempt(value => value + 1); }}
      saved={(value, ids) => {setPair(null); setPage(1); saved(value, ids);}}/>}
  </section>;
}

function PairEditor({pair, active, hasDrafts, saved, refresh, cancel}: {
  pair: Duplicate; active: Active; hasDrafts: (ids: string[]) => boolean;
  saved: (active: Active, ids: string[]) => void; refresh: () => Promise<void>; cancel: () => void;
}) {
  const [survivor, setSurvivor] = useState(pair.contacts[0].id);
  const [selections, setSelections] = useState<Record<string, string>>({});
  const [preview, setPreview] = useState<MergePreview | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const names = new Map(pair.contacts.map(contact => [contact.id, contact.name]));

  useEffect(() => {
    const controller = new AbortController();
    setError("");
    setLoading(true);
    api.previewMerge(active, pair.fingerprint!, survivor, selections, controller.signal)
      .then(value => {setPreview(value); setLoading(false);}).catch(failure => {
        if (!controller.signal.aborted) {setError(errorMessage(failure)); setLoading(false);}
      });
    return () => controller.abort();
  }, [active.id, active.epoch, pair.fingerprint, survivor, selections]);

  async function apply() {
    if (!preview?.ready || loading || error || busy) return;
    const message = hasDrafts(preview.pair) ? "Approve this merge and discard drafts for both contacts?" :
      "Approve this merge and retain the selected surviving contact?";
    if (!window.confirm(message)) return;
    setBusy(true);
    setError("");
    try {saved(await api.merge(active, preview, selections), preview.pair);}
    catch (failure) {setError(errorMessage(failure));}
    finally {setBusy(false);}
  }

  return <section className="session-tool-detail" aria-label="Live merge preview">
    <div className="review-summary-heading"><h2>Live merge preview</h2>
      <button className="plain" disabled={busy} onClick={cancel}>Close preview</button></div>
    <label className="field">Surviving contact
      <select aria-label="Surviving contact" value={survivor} disabled={busy}
        onChange={event => {setSurvivor(event.target.value); setSelections({});}}>
        {pair.contacts.map(contact => <option key={contact.id} value={contact.id}>
          {contact.name} · {contact.id.slice(0, 8)}</option>)}
      </select>
    </label>
    {loading && <p role="status">Checking merge preview…</p>}
    {error && <div role="alert" className="notice error">{error} <button className="plain" onClick={refresh}>Refresh candidates</button></div>}
    {preview && <>
      {preview.blocked && <p role="alert" className="notice warning">{preview.blocked}</p>}
      <div className="comparison-grid">{pair.contacts.map(contact =>
        <details key={contact.id}><summary>{contact.name} · {contact.id.slice(0, 8)}</summary>
          <PropertyList items={preview.fields.filter(field => field.sources.some(ref => ref.contact === contact.id))
            .sort((a, b) => a.sources.find(ref => ref.contact === contact.id)!.index - b.sources.find(ref => ref.contact === contact.id)!.index)}/>
        </details>)}</div>
      {preview.conflicts.map(item => <div key={item.id} className="review-value">
        <p>{item.reason}</p>
        {item.options.length ? <label className="field">Resolution {Number(item.id) + 1}
          <select aria-label={`Resolution ${Number(item.id) + 1}`} value={selections[item.id] ?? ""} disabled={busy}
            onChange={event => {
              const value = event.target.value;
              setSelections(previous => {
                const next = {...previous};
                if (value) next[item.id] = value; else delete next[item.id];
                return next;
              });
            }}>
            <option value="">Choose how to resolve…</option>
            {item.options.map(option => {
              const field = preview.fields[Number(option)];
              return <option key={option} value={option}>{option === "all" ? "Keep all values" :
                `Keep ${field.name} · ${field.value.slice(0, 120)} · ${names.get(field.sources[0].contact)} (${field.sources[0].contact.slice(0, 8)})`}
              </option>;
            })}
          </select>
        </label> : <p className="muted small">This conflict requires separate review.</p>}
      </div>)}
      <details open><summary>Result · {preview.fields.filter(field => field.keep).length} retained properties</summary>
        <PropertyList items={preview.fields.filter(field => field.keep)}/>
      </details>
      <button className="primary" disabled={!preview.ready || busy || loading || !!error} onClick={apply}>
        {busy ? "Verifying and merging…" : "Approve merge"}
      </button>
    </>}
  </section>;
}

const kinds: Record<string, string> = {manual: "Manual edit", review: "Review decision", merge: "Merge",
  spreadsheet: "Spreadsheet import", settings: "Cleanup settings", undo: "Undo",
  restore_contact: "Contact restore", restore_session: "Session restore"};

export function History({active, contact, busy, undo, restore, dateFormat}: {
  active: Active; contact: string; busy: boolean; undo: () => void; restore: () => void;
  dateFormat: Display["dateFormat"];
}) {
  const [results, setResults] = useState<HistoryPage | null>(null);
  const [kind, setKind] = useState("");
  const [search, setSearch] = useState("");
  const [onlyContact, setOnlyContact] = useState(contact);
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<number | null>(null);
  const [detailPage, setDetailPage] = useState(1);
  const [detail, setDetail] = useState<HistoryDetail | null>(null);
  const [error, setError] = useState("");
  const [detailError, setDetailError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    setResults(null);
    setError("");
    const timer = window.setTimeout(() => {
      api.history({session: active.id, search, kind, contact: onlyContact, page: String(page)}, controller.signal)
        .then(setResults).catch(failure => {if (!controller.signal.aborted) setError(errorMessage(failure));});
    }, search ? 180 : 0);
    return () => {window.clearTimeout(timer); controller.abort();};
  }, [active.id, active.epoch, search, kind, page, onlyContact]);
  useEffect(() => {
    const controller = new AbortController();
    setDetail(null);
    setDetailError("");
    if (selected !== null) api.historyEvent(active, selected, detailPage, controller.signal)
      .then(setDetail).catch(failure => {if (!controller.signal.aborted) setDetailError(errorMessage(failure));});
    return () => controller.abort();
  }, [active.id, active.epoch, selected, detailPage]);

  return <section className="panel review-panel" aria-label="Change history">
    <div className="actions session-tools-actions">
      <button className="secondary" disabled={busy || !active.undoAvailable} onClick={undo}>Undo last action</button>
      <button className="secondary" disabled={busy || !active.undoAvailable || active.migrationOnly}
        onClick={restore}>Restore entire session</button>
    </div>
    <div className="field-grid">
      <label className="field">Search history<input type="search" value={search} maxLength={200}
        placeholder="Names, values, rules or decisions" onChange={event => {setSearch(event.target.value); setPage(1);}}/></label>
      <label className="field">Action type<select aria-label="Action type" value={kind}
        onChange={event => {setKind(event.target.value); setPage(1);}}>
        <option value="">All actions</option>
        {Object.entries(kinds).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select></label>
    </div>
    {onlyContact && <div className="actions"><span className="badge">Filtered to one contact</span>
      <button className="plain" onClick={() => {setOnlyContact(""); setPage(1);}}>Show all contacts</button></div>}
    {error && <p className="notice error" role="alert">{error}</p>}
    {!results && !error && <p role="status">Loading history…</p>}
    {results && <p className="status-line" role="status">{results.total} changesets</p>}
    <ul className="sessions">{results?.events.map(event => <li key={event.id}>
      <div><strong>{kinds[event.kind] ?? event.kind} #{event.id}</strong>
        <p>{formatDate(event.timestamp, dateFormat, true)} · {event.contactCount} contacts · {event.decisionCount} decisions
          {event.undone ? " · Undone" : ""}</p></div>
      <button className="secondary" onClick={() => {setSelected(event.id); setDetailPage(1);}}>View changeset {event.id}</button>
    </li>)}</ul>
    {results && <Pager page={page} size={results.pageSize} total={results.total} busy={false} update={setPage}/>}
    {detailError && <p className="notice error" role="alert">{detailError}</p>}
    {detail && <section className="session-tool-detail" aria-label="Changeset details">
      <div className="review-summary-heading"><h2>{kinds[detail.kind]} #{detail.id}</h2>
        <button className="plain" onClick={() => setSelected(null)}>Close changeset</button></div>
      {Object.entries(detail.detail).length > 0 && <dl className="property-list">
        {Object.entries(detail.detail).map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{JSON.stringify(value)}</dd></div>)}
      </dl>}
      {detail.contacts.map(item => <div key={item.contact} className="review-value">
        <h3>{item.name} · {item.contact.slice(0, 8)}</h3>
        {item.beforeSurvivor !== item.afterSurvivor && <p className="muted small">
          {item.afterSurvivor ? `Retired into ${item.afterSurvivor.slice(0, 8)}` : "Source contact restored"}
        </p>}
        <div className="comparison-grid">
          <div><h3>Before</h3><PropertyList items={item.before}/></div>
          <div><h3>After</h3><PropertyList items={item.after}/></div>
        </div>
      </div>)}
      {detail.decisions.map(([before, after], i) => <div key={i} className="review-value">
        <h3>{(after ?? before)?.rule} decision</h3>
        <p>{before?.status ?? "Pending"} → {after?.status ?? "Pending"}</p>
        <p className="muted small">{(after ?? before)?.reason}</p>
      </div>)}
      <Pager page={detail.page} total={Math.max(detail.contactCount, detail.decisionCount)}
        size={detail.pageSize} busy={false} update={setDetailPage}/>
    </section>}
  </section>;
}

export function ExportSelection({active, selected, setSelected, busy, onError}: {
  active: Active; selected: Set<string>; setSelected: (ids: Set<string>) => void; busy: boolean;
  onError: (message: string) => void;
}) {
  const [contacts, setContacts] = useState<List | null>(null);
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  useEffect(() => {
    const controller = new AbortController();
    setContacts(null);
    const timer = window.setTimeout(() => {
      api.contacts({session: active.id, search, page: String(page)}, controller.signal)
        .then(setContacts).catch(failure => {if (!controller.signal.aborted) onError(errorMessage(failure));});
    }, search ? 180 : 0);
    return () => {window.clearTimeout(timer); controller.abort();};
  }, [active.id, active.epoch, search, page, onError]);

  return <div>
    <label className="field">Search export contacts<input type="search" value={search} maxLength={200}
      onChange={event => {setSearch(event.target.value); setPage(1);}}/></label>
    <p>{selected.size} selected</p>
    <ul className="sessions">{contacts?.contacts.map(contact => <li key={contact.id}>
      <label><input type="checkbox" checked={selected.has(contact.id)} onChange={event => {
        const next = new Set(selected);
        if (event.target.checked) next.add(contact.id); else next.delete(contact.id);
        setSelected(next);
      }}/> {contact.name}</label>
    </li>)}</ul>
    {contacts && <Pager page={page} size={contacts.pageSize} total={contacts.total} update={setPage} busy={busy}/>}
  </div>;
}

export function ExportContacts({active, refresh}: {active: Active; refresh: () => Promise<void>}) {
  const [scope, setScope] = useState("all");
  const [filename, setFilename] = useState(() => active.filename.replace(/\.(vcf|vcard)$/i, "").slice(0, 230) + "-contacts.vcf");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [warnings, setWarnings] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<{count: number; hash: string | null} | null>(null);

  async function download() {
    setBusy(true);
    setError("");
    setResult(null);
    try {setResult(await api.export(active, filename, scope === "all" ? null : [...selected], warnings));}
    catch (failure) {setError(errorMessage(failure));}
    finally {setBusy(false);}
  }

  const blocked = !active.contacts || active.issues.some(issue => issue.blocking);
  return <section className="panel import-panel" aria-label="Verified VCF export">
    <h2>Download working contacts</h2>
    <p>The download contains saved working values. The session is independently reimported and checked before the file is offered.</p>
    {active.review.pending + active.review.skipped > 0 && <p className="notice warning">
      {active.review.pending + active.review.skipped} unresolved cleanup findings will stay pending.</p>}
    {blocked && <p className="notice warning">Import integrity issues block export. Download the original backup from the dashboard.</p>}
    <label className="field">Export scope<select aria-label="Export scope" value={scope}
      onChange={event => {setScope(event.target.value); setError("");}}>
      <option value="all">All active contacts</option><option value="selected">Selected contacts</option>
    </select></label>
    {scope === "selected" && <ExportSelection key={active.epoch} active={active} selected={selected}
      setSelected={setSelected} busy={busy} onError={setError}/>}
    <label className="field">Export filename<input value={filename} maxLength={255}
      onChange={event => setFilename(event.target.value)}/></label>
    {active.issues.length > 0 && !blocked && <label className="review-choice">
      <input type="checkbox" checked={warnings} onChange={event => setWarnings(event.target.checked)}/>
      I reviewed the import compatibility warnings
    </label>}
    <button className="primary"
      disabled={busy || blocked || scope === "selected" && !selected.size || !filename.trim() || !!active.issues.length && !warnings}
      onClick={download}>{busy ? "Verifying export…" : "Verify and download"}</button>
    {error && <div role="alert" className="notice error">{error} <button className="plain" onClick={async () => {
      await refresh(); setSelected(new Set());
    }}>Refresh session</button></div>}
    {result && <div role="status" className="notice success">
      Verified and downloaded {result.count} {result.count === 1 ? "contact" : "contacts"}. <span>SHA-256 {result.hash}</span>
    </div>}
  </section>;
}
