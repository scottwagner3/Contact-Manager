import {useEffect, useState} from "react";
import {api, errorMessage, formatDate, type Active, type Settings, type StorageInfo} from "./api";

export function StoragePanel({active, settings, retention, refresh}: {
  active: Active | null; settings: Settings; retention: (days: number) => Promise<void>; refresh: () => Promise<void>;
}) {
  const [inventory, setInventory] = useState<StorageInfo | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [dueOnly, setDueOnly] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    api.storage(controller.signal).then(setInventory).catch(failure => {
      if (!controller.signal.aborted) setError(errorMessage(failure));
    });
    return () => controller.abort();
  }, [settings.retentionDays]);

  async function run(operation: () => Promise<void>, success: string) {
    setBusy(true); setError(""); setMessage("");
    try {await operation(); setMessage(success);}
    catch (failure) {setError(errorMessage(failure));}
    finally {setBusy(false);}
  }

  function download(id: string) {
    void run(() => api.storedBackup(id), "Verified original backup downloaded.");
  }

  function remove(id: string, action: "session" | "backup") {
    const session = action === "session";
    const prompt = session ? "Delete this closed session, including working edits, decisions and history? Its original backup will stay in the vault."
      : "Permanently remove this detached original backup from the vault? Recovery will require another copy.";
    if (!window.confirm(prompt)) return;
    void run(async () => {setInventory(await api.storageDelete(id, action)); await refresh();}, session
      ? "Working session deleted. The original backup was retained." : "Detached original backup deleted.");
  }

  return <>
    {error && <p role="alert" className="notice error">{error}</p>}
    {message && <p role="status" className="notice success">{message}</p>}
    <section className="panel import-panel" aria-label="Saved session storage"><h2>Saved sessions</h2>
      <p>Changes approved in a session are saved immediately in the encrypted vault. Close a session before deleting its working copy.</p>
      {!inventory && !error && <p role="status">Loading storage…</p>}
      {inventory?.sessions.length === 0 && <p>No saved sessions.</p>}
      <ul className="sessions storage-list">{inventory?.sessions.map(item => <li key={item.id}>
        <div><strong>{item.setup?.name ?? item.filename}</strong>
          <p>{item.contacts} contacts · {formatDate(item.imported_at, settings.display.dateFormat)} · {item.id === active?.id ? "Open" : "Closed"}</p>
          <p>{item.backup_available ? "Original available for verification and download" : "Original backup missing"}</p></div>
        <div className="actions">
          <button className="secondary" disabled={busy || !item.backup_available} onClick={() => download(item.id)}>Download original backup</button>
          <button className="secondary" disabled={busy || item.id === active?.id || !item.backup_available}
            onClick={() => remove(item.id, "session")}>Delete working session</button>
        </div>
      </li>)}</ul>
    </section>
    <section className="panel import-panel" aria-label="Original backup retention"><h2>Original backups</h2>
      <label className="field">Review detached originals after<select disabled={busy} value={settings.retentionDays}
        onChange={event => {
          const days = Number(event.target.value);
          void run(() => retention(days), "Backup retention preference saved.");
        }}><option value={0}>Keep until manually deleted</option><option value={30}>30 days</option>
        <option value={90}>90 days</option><option value={365}>365 days</option></select></label>
      <p>Detached backups have no saved working session. The review period flags older copies. Deletion always requires confirmation.</p>
      {settings.retentionDays > 0 && <label className="review-choice"><input type="checkbox" checked={dueOnly}
        onChange={event => setDueOnly(event.target.checked)}/>Show only backups due for review</label>}
      {inventory?.backups.length === 0 && <p>No detached original backups.</p>}
      {dueOnly && settings.retentionDays > 0 && !!inventory?.backups.length && !inventory.backups.some(item => item.due) &&
        <p>No detached backups are due for review.</p>}
      <ul className="sessions storage-list">{inventory?.backups.filter(item => !dueOnly || !settings.retentionDays || item.due).map(item => <li key={item.id}>
        <div><strong>{item.filename ?? "Original backup needs recovery"}</strong>
          <p>{item.imported_at ? formatDate(item.imported_at, settings.display.dateFormat) : item.id}
            {item.due && <> · Due for review</>}</p></div>
        <div className="actions">
          <button className="secondary" disabled={busy || !item.available} onClick={() => download(item.id)}>Download detached original</button>
          <button className="secondary" disabled={busy || !item.available} onClick={() => remove(item.id, "backup")}>Delete detached backup</button>
        </div>
      </li>)}</ul>
    </section>
    <section className="panel import-panel" aria-label="Recovery instructions"><h2>Recovery</h2>
      <p>After interruption, resume the last saved session from the dashboard. Unapproved drafts are kept only in the tab that created them.</p>
      <p>If the OS credential store is unavailable, restart from a private terminal with <code>--recovery</code> and enter your saved recovery code there.
        On Windows and macOS, use the <code>recover-key</code> CLI command to re-enroll a verified code.</p>
      <p>If the catalog is unreadable, use <code>list-backups</code> and <code>backup</code> with your recovery code to recover exact originals.
        Reimporting an original starts a fresh working session. To protect edits and history against disk loss, copy the complete encrypted vault while the app is closed and keep the code separately.</p>
      <p className="small muted">Deletion removes the app's working records or the selected archive. Filesystem recovery, system backups and downloaded copies may still retain data.</p>
    </section>
  </>;
}
