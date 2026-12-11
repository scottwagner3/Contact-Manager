import {useState} from "react";
import {api, errorMessage, type Active, type CompatibilityPreview, type ExportApproval, type Provider, type ProviderCatalog,
  type SourceInspection} from "./api";
import {ExportSelection} from "./session_tools";
import {OperationFeedback, useOperation} from "./operation";

export function Guide({provider, direction}: {provider: Provider; direction: "source" | "destination"}) {
  return <details className="provider-guide">
    <summary>{direction === "source" ? "How to export from this source" : "How to import at the destination"}</summary>
    <p>{provider[direction]}</p>
    {direction === "destination" && <p>Keep the verified backup. Try a small synthetic import and check for duplicates and field loss before importing the full file.</p>}
    {provider.help && <p><a href={provider.help} target="_blank" rel="noreferrer">Provider help</a></p>}
  </details>;
}

export function SourceDetails({result, catalog}: {result: SourceInspection; catalog: ProviderCatalog}) {
  return <div className="source-inspection">
    <h3>Inspected source</h3>
    <p>{result.format}{Object.entries(result.versions).map(([version, count]) => ` · ${version} (${count})`).join("")}
      {result.provider && <> · Suggested producer {catalog.providers[result.provider].name}</>}</p>
    <p>{result.message}</p>
    {result.mismatch && <p className="notice warning">The suggested producer differs from the selected source. Check the import origin.</p>}
    {(result.legacyTextCards > 0 || result.linkedCards > 0 || result.photoCards > 0) &&
      <p className="small muted">{result.legacyTextCards} with legacy text encoding · {result.linkedCards} with linked fields · {result.photoCards} with photos</p>}
  </div>;
}

const approvals: ExportApproval = {acknowledgeWarnings: false, approveTransforms: false, approveExclusions: false};
const levelNames = {block: "Blocked", warning: "Warning", transform: "Transformation", exclude: "Exclusion"} as const;

export function ExportContacts({active, catalog, refresh, manageStorage, setWorking}: {
  active: Active; catalog: ProviderCatalog; refresh: () => Promise<void>; manageStorage: () => void;
  setWorking: (value: boolean) => void;
}) {
  const firstDestination = active.setup?.destination ?? "generic";
  const firstFormat = catalog.providers[firstDestination].formats[0] ?? "";
  const [scope, setScope] = useState("all");
  const [destination, setDestination] = useState(firstDestination);
  const [format, setFormat] = useState(firstFormat);
  const [filename, setFilename] = useState(() => active.filename.replace(/\.(vcf|vcard)$/i, "").slice(0, 225) +
    "-contacts" + (firstFormat === "csv-outlook" ? ".csv" : ".vcf"));
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [exclude, setExclude] = useState(false);
  const [approval, setApproval] = useState<ExportApproval>(approvals);
  const [busy, setBusy] = useState("");
  const operation = useOperation();
  const [error, setError] = useState("");
  const [preview, setPreview] = useState<{key: string; value: CompatibilityPreview} | null>(null);
  const [result, setResult] = useState<{count: number; hash: string | null} | null>(null);
  const target = catalog.providers[destination];
  const options = {destination, format, exclude};
  const selection = scope === "all" ? null : [...selected].sort();
  const requestKey = JSON.stringify([active.epoch, options, selection]);
  const current = preview?.key === requestKey ? preview.value : null;
  const blocked = !active.contacts || active.issues.some(issue => issue.blocking);
  const canPreview = !!format && !blocked && (scope === "all" || selected.size > 0);

  function updateFormat(next: string) {
    setFormat(next);
    setExclude(false);
    setFilename(previous => previous.replace(/\.(vcf|vcard|csv)$/i, "") + (next === "csv-outlook" ? ".csv" : ".vcf"));
  }

  async function run(label: string, execute: (id: string) => Promise<void>) {
    setBusy(label);
    setWorking(true);
    setError("");
    try {await execute(operation.start());}
    catch (failure) {setError(errorMessage(failure));}
    finally {operation.finish(); setBusy(""); setWorking(false);}
  }

  async function reviewPlan() {
    setResult(null);
    setApproval(approvals);
    setPreview(null);
    await run("Checking compatibility…", async id => {
      setPreview({key: requestKey, value: await api.compatibility(active, options, selection, id)});
    });
  }

  async function download() {
    if (!current?.token) return;
    const token = current.token;
    setResult(null);
    await run("Validating destination export…", async id => {
      setResult(await api.export(active, options, selection, filename, token, approval, id));
    });
  }

  return <section className="panel import-panel" aria-label="Verified destination export">
    <h2>Download working contacts</h2>
    <p>Destination adjustments apply only to the downloaded file. Your working contacts and verified backup stay in the vault.</p>
    {active.review.pending + active.review.skipped > 0 && <p className="notice warning">
      {active.review.pending + active.review.skipped} unresolved cleanup findings will stay pending.</p>}
    {blocked && <p className="notice warning">Import integrity issues block export. Download the original backup from the dashboard.</p>}
    <div className="field-grid">
      <label className="field">Export destination<select value={destination} disabled={!!busy} onChange={event => {
        const next = event.target.value;
        setDestination(next); updateFormat(catalog.providers[next].formats[0] ?? "");
      }}>{Object.entries(catalog.providers).map(([key, value]) => <option key={key} value={key}>{value.name}</option>)}</select></label>
      <label className="field">Destination format<select value={format} disabled={!!busy || !target.formats.length}
        onChange={event => updateFormat(event.target.value)}>
        {!target.formats.length && <option value="">No supported profile</option>}
        {target.formats.map(key => <option key={key} value={key}>{catalog.formats[key]}</option>)}</select></label>
      <label className="field">Export scope<select value={scope} disabled={!!busy} onChange={event => setScope(event.target.value)}>
        <option value="all">All active contacts</option><option value="selected">Selected contacts</option>
      </select></label>
      <label className="field">Export filename<input value={filename} disabled={!!busy} maxLength={255}
        onChange={event => setFilename(event.target.value)}/></label>
    </div>
    {!target.formats.length && <p className="notice warning">{target.destination}</p>}
    {scope === "selected" && <ExportSelection key={active.epoch} active={active} selected={selected}
      setSelected={setSelected} busy={!!busy} onError={setError}/>}
    <Guide provider={target} direction="destination"/>
    {format && format !== "vcf-original" && <details className="provider-guide">
      <summary>Advanced compatibility settings</summary>
      <label className="review-choice"><input type="checkbox" checked={exclude} disabled={!!busy}
        onChange={event => setExclude(event.target.checked)}/>Propose exclusions for unsupported fields or metadata</label>
      <p className="small muted">The report identifies all proposed exclusions. Approval is required before the file can be downloaded.</p>
    </details>}
    <div className="actions">
      <button className="primary" disabled={!canPreview || !!busy} onClick={reviewPlan}>Preview compatibility</button>
      <button className="secondary" disabled={!current || !!busy} onClick={() => run("Preparing report…", id =>
        api.compatibilityReport(active, options, selection, id))}>Download compatibility report</button>
    </div>
    {current && <div className="compatibility-preview">
      <h3>Compatibility review</h3>
      <p>{current.count} contacts · {current.rule} · {catalog.formats[current.format]}</p>
      <p>{current.counts.block ?? 0} blocking · {current.counts.warning ?? 0} warnings · {current.counts.transform ?? 0} transformations · {current.counts.exclude ?? 0} exclusions</p>
      <p className="muted small">{current.validation}</p>
      {current.findings.length >= 150 && <p className="small muted">Download the compatibility report to review the complete list.</p>}
      <ul className="sessions compatibility-findings">{current.findings.map((finding, index) => <li key={index}>
        <div><strong>{levelNames[finding.level]}{finding.field ? ` · ${finding.field}` : ""} · {finding.count}</strong><p>{finding.message}</p></div>
      </li>)}</ul>
      {!!current.counts.block && <p className="notice warning">Resolve the blocking findings or choose a different scope, format or exclusion policy.</p>}
      {current.token && <>
        {([ ["warning", "acknowledgeWarnings", "I reviewed the destination compatibility warnings"],
            ["transform", "approveTransforms", "I approve the listed destination transformations"],
            ["exclude", "approveExclusions", "I approve the listed exclusions from this file"] ] as const).map(([level, key, label]) =>
          !!current.counts[level] && <label className="review-choice" key={key}>
            <input type="checkbox" checked={approval[key]} disabled={!!busy}
              onChange={event => setApproval({...approval, [key]: event.target.checked})}/>{label}
          </label>)}
        <button className="primary" disabled={!!busy || !filename.trim() || !!current.counts.warning && !approval.acknowledgeWarnings ||
          !!current.counts.transform && !approval.approveTransforms || !!current.counts.exclude && !approval.approveExclusions}
          onClick={download}>Verify and download</button>
      </>}
    </div>}
    {busy && <OperationFeedback operation={operation} fallback={busy}/>}
    {error && <div role="alert" className="notice error">{error} <button className="plain" onClick={async () => {
      await refresh(); setSelected(new Set()); setPreview(null);
    }}>Refresh session</button></div>}
    {result && current && <div role="status" className="notice success">
      Verified and downloaded {result.count} {result.count === 1 ? "contact" : "contacts"}. <span>SHA-256 {result.hash}</span>
      <div className="actions"><button className="plain" onClick={manageStorage}>Manage saved session and backup</button></div>
    </div>}
  </section>;
}
