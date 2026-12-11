import {useEffect, useState} from "react";
import {api, errorMessage, type Active, type Decision, type ReviewPage, type ReviewRow} from "./api";

export function ReviewStats({active, open}: {active: Active; open: (category?: string) => void}) {
  const counts = active.review;
  return <section className="panel dashboard-panel review-summary" aria-label="Cleanup findings">
    <div className="review-summary-heading">
      <div><h2>Cleanup findings</h2><p className="muted">Review the changes suggested for this session.</p></div>
      <button className="primary" onClick={() => open()}>Review findings</button>
    </div>
    <dl className="review-numbers">
      {(["pending", "accepted", "rejected", "skipped"] as const).map(status =>
        <div key={status}><dt>{status}</dt><dd>{counts[status]}</dd></div>)}
    </dl>
    <div className="review-categories">
      {Object.entries(counts.categories).map(([category, count]) =>
        <button className="secondary" key={category} onClick={() => open(category)}>{category} <span>{count}</span></button>)}
    </div>
  </section>;
}

const modeLabels = {"A": "Automatic candidate", "P": "Approval required", "M": "Manual review"};
const actionLabels: Record<Decision, string> = {accepted: "Approve", rejected: "Reject", skipped: "Skip"};

export function Review({active, initialCategory, initialContact, saved, edit, refresh, undo}: {
  active: Active; initialCategory: string; initialContact: string;
  saved: (active: Active, message: string) => void; edit: (item: ReviewRow) => void;
  refresh: () => Promise<void>; undo: () => void;
}) {
  const [data, setData] = useState<ReviewPage | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [category, setCategory] = useState(initialCategory);
  const [rule, setRule] = useState("");
  const [contact, setContact] = useState(initialContact);
  const [status, setStatus] = useState("pending");
  const [page, setPage] = useState(1);
  const [attempt, setAttempt] = useState(0);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [retain, setRetain] = useState<Set<string>>(new Set());

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError("");
    setSelected(new Set());
    api.review({session: active.id, category, rule, contact, status, page: String(page)}, controller.signal)
      .then(result => {setData(result); setLoading(false);}).catch(failure => {
        if (!controller.signal.aborted) {setError(errorMessage(failure)); setLoading(false);}
      });
    return () => controller.abort();
  }, [active.id, active.epoch, category, rule, contact, status, page, attempt]);

  const chosen = data?.rows.filter(row => selected.has(row.id)) ?? [];
  const canApprove = chosen.length > 0 && chosen.every(row => row.eligible && !row.choices.length) &&
    new Set(chosen.map(row => row.contact)).size === chosen.length;
  const contacts = new Map(data?.rows.map(row => [row.contact, row.contactName]) ?? []);
  if (contact && !contacts.has(contact)) contacts.set(contact, "Selected contact");

  async function apply(rows: ReviewRow[], decision: Decision, choice?: string) {
    if (!rows.length || busy || loading) return;
    setBusy(true);
    setError("");
    try {
      const updated = await api.decide(active, rows, decision, choice);
      setPage(1);
      setRetain(new Set());
      saved(updated, decision === "accepted" ? "Changes saved and findings rechecked." : "Review decision saved.");
    } catch (failure) { setError(errorMessage(failure)); }
    finally {setBusy(false);}
  }

  function toggle(set: Set<string>, key: string) {
    const result = new Set(set);
    if (result.has(key)) result.delete(key); else result.add(key);
    return result;
  }

  const unresolved = data ? data.counts.pending + data.counts.skipped : active.review.pending + active.review.skipped;
  return <section className="panel review-panel" aria-label="Cleanup review queue">
    <div className="review-summary-heading">
      <p role="status">{loading ? "Checking current findings…" : `${unresolved} unresolved findings`}</p>
      <button className="secondary" disabled={!active.undoAvailable || busy || loading} onClick={undo}>Undo last action</button>
    </div>
    <div className="review-filters">
      <label className="field">Contact<select aria-label="Contact" value={contact} onChange={e => {setContact(e.target.value); setPage(1);}}>
        <option value="">All contacts</option>{[...contacts].map(([id,name]) => <option key={id} value={id}>{name}</option>)}
      </select></label>
      <label className="field">Category<select aria-label="Category" value={category} onChange={e => {setCategory(e.target.value); setPage(1);}}>
        <option value="">All categories</option>{[...new Set([...(data?.categories ?? []), ...(category ? [category] : [])])].map(name =>
          <option key={name}>{name}</option>)}
      </select></label>
      <label className="field">Rule<select aria-label="Rule" value={rule} onChange={e => {setRule(e.target.value); setPage(1);}}>
        <option value="">All rules</option>{[...new Set([...(data?.rules ?? []), ...(rule ? [rule] : [])])].map(id =>
          <option key={id}>{id}</option>)}
      </select></label>
      <label className="field">Status<select aria-label="Status" value={status} onChange={e => {setStatus(e.target.value); setPage(1);}}>
        <option value="pending">Pending</option><option value="accepted">Accepted</option><option value="rejected">Rejected</option>
        <option value="skipped">Skipped</option><option value="all">All statuses</option>
      </select></label>
    </div>
    {error && <div className="notice error" role="alert">{error} <button className="plain" onClick={() => { void refresh().then(() => setAttempt(value => value + 1)); }}>Refresh session</button></div>}
    {chosen.length > 0 && <div className="actions review-bulk">
      <span>{chosen.length} selected</span>
      <button className="primary" disabled={busy || loading || !canApprove} onClick={() => apply(chosen, "accepted")}>Approve selected</button>
      <button className="secondary" disabled={busy || loading} onClick={() => apply(chosen, "rejected")}>Reject selected</button>
      <button className="secondary" disabled={busy || loading} onClick={() => apply(chosen, "skipped")}>Skip selected</button>
      {!canApprove && <p className="muted small">Bulk approval requires one eligible finding per contact without a separate choice.</p>}
    </div>}
    {data?.rows.map(row => <article className="review-item" key={row.id}>
      <div className="review-item-head">
        <div><h2>{row.contactName}</h2><p className="muted small">{row.rule} · {row.category}</p></div>
        <span className="badge">{row.status === "pending" ? modeLabels[row.mode] : row.status}</span>
        {row.status !== "accepted" && <label className="review-select">
          <input type="checkbox" aria-label={`Select ${row.rule} for ${row.contactName}`} disabled={busy || loading}
            checked={selected.has(row.id)} onChange={() => setSelected(toggle(selected, row.id))}/>
          Select
        </label>}
      </div>
      <p>{row.reason} <span className="badge">{row.confidence} confidence</span></p>
      {!!row.blockedBy.length && <p className="notice warning">Overlaps {row.blockedBy.join(", ")}. Review the fields in the editor.</p>}
      {row.changes.length > 0 ? <div className="review-values">
        {row.changes.map((change, i) => <div className="review-value" key={i}>
          <strong>{change.field.name}</strong>
          <dl><div><dt>Original</dt><dd>{change.before ?? "No value"}</dd></div>
            <div><dt>Proposed</dt><dd>{change.after ?? "Remove property"}
              {change.parameters && <small>{change.parameters.map(([key, value]) => `${key}=${value}`).join(" · ")}</small>}</dd></div></dl>
        </div>)}
      </div> : !!row.fields.length && <dl className="review-context">
        {row.fields.map(field => <div key={field.index}><dt>{field.name}</dt><dd>{field.value || "Empty value"}</dd></div>)}
      </dl>}
      {row.status !== "accepted" && row.choices.includes("keep-note") && <label className="review-choice">
        <input type="checkbox" checked={retain.has(row.id)} onChange={() => setRetain(toggle(retain, row.id))}/>
        Keep the original note</label>}
      {row.choices.length > 0 && !row.choices.includes("keep-note") && row.status !== "accepted" &&
        <p className="muted small">Review in the editor. Choices: {row.choices.map(choice => choice.replaceAll("-", " ")).join(", ")}.</p>}
      <div className="actions">
        {row.status !== "accepted" && (Object.keys(actionLabels) as Decision[]).map(decision =>
          <button key={decision} className={decision === "accepted" ? "primary" : "secondary"}
            disabled={busy || loading || (decision === "accepted" && (!row.eligible || !!row.choices.length && !retain.has(row.id)))}
            onClick={() => apply([row], decision, retain.has(row.id) ? "keep-note" : undefined)}>{actionLabels[decision]}</button>)}
        <button className="plain" onClick={() => edit(row)}>Open contact editor</button>
        {!contact && <button className="plain" onClick={() => {setContact(row.contact); setPage(1);}}>Only this contact</button>}
      </div>
    </article>)}
    {!loading && !error && !data?.rows.length && <div className="empty"><h2>No findings in this view</h2>
      <p>Change a filter to review other findings.</p></div>}
    {!!data && data.total > data.pageSize && <div className="pagination">
      <button className="secondary" disabled={page === 1 || loading} onClick={() => setPage(page - 1)}>Previous</button>
      <span>Page {page} of {Math.ceil(data.total / data.pageSize)}</span>
      <button className="secondary" disabled={loading || page * data.pageSize >= data.total} onClick={() => setPage(page + 1)}>Next</button>
    </div>}
  </section>;
}
