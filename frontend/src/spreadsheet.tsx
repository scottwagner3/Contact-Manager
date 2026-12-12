import {useState} from "react";
import {api, errorMessage, type Active, type SpreadsheetPreview} from "./api";
import {ExportSelection, Pager} from "./session_tools";
import {OperationFeedback, useOperation} from "./operation";

export function Spreadsheets({active, hasDrafts, saved, started, refresh, setWorking}: {
  active: Active | null; hasDrafts: boolean; saved: (active: Active, message: string) => void;
  started: (active: Active) => Promise<void>; refresh: () => Promise<void>; setWorking: (busy: boolean) => void;
}) {
  const [scope, setScope] = useState("all");
  const [selected, setSelected] = useState(new Set<string>());
  const [raw, setRaw] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<SpreadsheetPreview | null>(null);
  const [previewEpoch, setPreviewEpoch] = useState<number | undefined>();
  const [confirmed, setConfirmed] = useState(false);
  const [page, setPage] = useState(1);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const blocked = active?.issues.some(issue => issue.blocking) ?? false;
  const canEdit = !hasDrafts && !blocked && !active?.migrationOnly;
  const current = previewEpoch === active?.epoch ? preview : null;
  const progress = useOperation();

  async function run(label: string, operation: (id?: string) => Promise<void>, tracked = false) {
    setBusy(label);
    setWorking(true);
    setError("");
    setStatus("");
    try {await operation(tracked ? progress.start() : undefined);}
    catch (failure) {setError(errorMessage(failure));}
    finally {if (tracked) progress.finish(); setWorking(false); setBusy("");}
  }

  function choose(next: File | null) {
    setConfirmed(false);
    setPreview(null);
    setStatus("");
    if (next && (!/\.xlsx$/i.test(next.name) || next.size > 16 * 1024 * 1024 || !next.size)) {
      setFile(null);
      setError("Choose a nonempty .xlsx workbook up to 16 MiB.");
    } else {
      setFile(next);
      setError("");
    }
  }

  return <>
    <section className="panel import-panel" aria-label="Spreadsheet downloads">
      <h2>Download</h2>
      <p>Spreadsheets are plaintext. Save them in a private location.</p>
      {active && <>
        <label className="field">Workbook scope<select value={scope} disabled={!!busy}
          onChange={event => setScope(event.target.value)}>
          <option value="all">All working contacts</option><option value="selected">Selected contacts</option>
        </select></label>
        {scope === "selected" && <ExportSelection key={active.epoch} active={active} selected={selected}
          setSelected={setSelected} busy={!!busy} onError={setError}/>}
        <div className="actions">
          <button className="primary" disabled={!!busy || blocked || scope === "selected" && !selected.size}
            onClick={() => run("Verifying workbook…", async id => {
              await api.spreadsheetDownload(active, "xlsx", scope === "all" ? null : [...selected], false, id);
              setStatus("Verified working workbook downloaded.");
            }, true)}>Download working XLSX</button>
          <button className="secondary" disabled={!!busy} onClick={() => run("Preparing template…", async () => {
            await api.spreadsheetTemplate(); setStatus("Blank template downloaded.");
          })}>Download blank template</button>
        </div>
        <details className="spreadsheet-raw">
          <summary>Raw original CSV</summary>
          <p>This is the original property data, including literal formula-like values. Import it as text in every column or view it in a text editor. Opening it directly in a spreadsheet can run formulas.</p>
          <label className="review-choice"><input type="checkbox" checked={raw} onChange={event => setRaw(event.target.checked)}/>
            I will open the CSV as text</label>
          <button className="secondary" disabled={!!busy || !raw} onClick={() => run("Preparing original CSV…", async id => {
            await api.spreadsheetDownload(active, "csv", null, raw, id); setStatus("Raw original CSV downloaded.");
          }, true)}>Download raw original CSV</button>
        </details>
      </>}
      {!active && <button className="secondary" disabled={!!busy} onClick={() => run("Preparing template…", async () => {
        await api.spreadsheetTemplate(); setStatus("Blank template downloaded.");
      })}>Download blank template</button>}
    </section>
    <section className="panel import-panel" aria-label="Spreadsheet import">
      <h2>{active ? "Reconcile an edited workbook" : "Start from a blank template"}</h2>
      <p>{active ? "Choose a working workbook from this session or a filled blank template. Review all changes before saving."
        : "Fill the blank template and preview its contacts. Saving creates a new session with a verified vCard backup generated from the approved rows."}</p>
      {!canEdit && <p className="notice warning">{hasDrafts ? "Save or discard contact drafts before importing a workbook."
        : active?.migrationOnly ? "Migration-only sessions keep their original contacts unchanged."
        : "Import integrity issues must be resolved before changing contacts."}</p>}
      <label className="field">XLSX workbook<input type="file" accept=".xlsx" disabled={!canEdit || !!busy}
        onChange={event => choose(event.target.files?.[0] ?? null)}/></label>
      <button className="primary" disabled={!canEdit || !file || !!busy} onClick={() => {
        if (!file) return;
        setPreview(null); setConfirmed(false); setPage(1);
        void run("Checking workbook…", async () => {
          setPreview(await api.spreadsheetPreview(active, file)); setPreviewEpoch(active?.epoch);
        });
      }}>Preview workbook changes</button>
      {preview && !current && <p className="notice warning">The session changed. Preview the current file again before applying it.</p>}
      {current && <div className="spreadsheet-preview">
        <h3>Review workbook changes</h3>
        <p>{current.edited} edited · {current.added} added · {current.deleted} deleted · {current.cleared} cleared cells</p>
        {current.missing.length > 0 && <p className="notice warning">Missing columns keep their existing values. {current.missing.join(", ")}</p>}
        {current.recovered > 0 && <p className="notice warning">Recovered {current.recovered} blank contact IDs from the original row proofs.</p>}
        {current.cached > 0 && <p className="notice warning">Review {current.cached} cached formula results. Contact Manager never recalculates them.</p>}
        {current.deleted > 0 && <p className="notice warning">Deleted rows will be removed from the working contacts. Change history can undo the entire import.</p>}
        {current.rows.length === 0 && <p role="status">No contact changes found.</p>}
        <ul className="sessions spreadsheet-changes">{current.rows.slice((page - 1) * 20, page * 20).map(row =>
          <li key={row.row ?? row.id}><div>
            <strong>{row.action === "delete" ? "Delete" : row.action === "edit" ? "Edit" : "Add"} {row.contact}</strong>
            {row.row !== null && <p>Worksheet row {row.row}</p>}
            {row.cells.length > 0 && <details open={current.rows.length === 1}>
              <summary>{row.cells.length} changed {row.cells.length === 1 ? "cell" : "cells"}</summary>
              <dl className="property-list">{row.cells.map(cell => <div key={cell.column}>
                <dt>{cell.column}</dt><dd>Before {cell.before || "(empty)"}</dd><dd>After {cell.after || "(empty)"}</dd>
              </div>)}</dl>
            </details>}
          </div></li>)}</ul>
        <Pager page={page} total={current.rows.length} size={20} update={setPage} busy={!!busy}/>
        {current.token && <>
          <label className="review-choice"><input type="checkbox" checked={confirmed} disabled={!!busy}
            onChange={event => setConfirmed(event.target.checked)}/>I approve all listed changes, including any cleared cells and deleted rows</label>
          <button className="primary" disabled={!canEdit || !confirmed || !!busy} onClick={() => {
            const token = current.token;
            if (!file || !token) return;
            void run("Applying approved changes…", async () => {
              const result = await api.spreadsheetApply(active, file, token);
              setPreview(null); setConfirmed(false);
              if (active) saved(result, "Spreadsheet changes saved and all contacts rescanned.");
              else await started(result);
            });
          }}>Apply approved workbook changes</button>
        </>}
      </div>}
    </section>
    {busy ? <OperationFeedback operation={progress} fallback={busy}/> : status && <p className="notice" role="status">{status}</p>}
    {error && <p className="notice error" role="alert">{error} {active && <button className="plain"
      onClick={() => void refresh()}>Refresh session</button>}</p>}
  </>;
}
