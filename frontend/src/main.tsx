import {useEffect, useRef, useState} from "react";
import {createRoot} from "react-dom/client";
import {api, errorMessage, formatDate, readPref, type Active, type Contact, type Display, type Draft,
  type Home, type List, type Overrides, type ProviderCatalog, type ReviewCursor, type ReviewFilters,
  type ReviewRow, type SettingsChange, type Setup} from "./api";
import {Editor, emptyDraft} from "./editor";
import {Review, ReviewStats} from "./review";
import {OperationFeedback, useOperation} from "./operation";
import {Duplicates, History} from "./session_tools";
import {ExportContacts, Guide, SourceDetails} from "./migration";
import {Spreadsheets} from "./spreadsheet";
import {SettingsPanel} from "./settings";
import {StoragePanel} from "./storage";
import "./styles.css";

type Page = "dashboard" | "contacts" | "import" | "review" | "duplicates" | "history" | "export" | "spreadsheet" | "settings" | "storage";
const titles: Record<Page, string> = {dashboard: "Dashboard", contacts: "Contacts", import: "Import vCard",
  review: "Cleanup review", duplicates: "Duplicates", history: "Change history", export: "Export contacts",
  spreadsheet: "Excel and CSV", settings: "Settings", storage: "Storage and recovery"};
const descriptions = {dashboard: "Manage your verified imports and saved sessions.",
  contacts: "Browse your working contacts and stage edits.",
  import: "Choose a source and keep a verified copy of the original.",
  review: "Review suggestions for the current working contacts.",
  duplicates: "Review and resolve directly supported pairs.",
  history: "Inspect the session’s saved changes and reversals.",
  export: "Review the destination format for all active contacts or an explicit selection.",
  spreadsheet: "Download contact data or review changes from a workbook.",
  settings: "Manage the Standard profile, session overrides and display preferences.",
  storage: "Manage saved sessions and recover verified original backups."};

async function connect() {
  const home = await api.connect();
  if (home.settings.revision) return home;
  const theme = readPref("theme", "");
  const sort = readPref("sort", "");
  const columns = readPref("columns", "missing");
  const display: Partial<Display> = {};
  if (theme === "system" || theme === "dark" || theme === "light") display.theme = theme;
  if (/^(name|organization|email):(asc|desc)$/.test(sort)) display.sort = sort;
  if (columns !== "missing") display.columns = [...new Set(columns.split(",").filter(value =>
    ["email", "phone", "organization"].includes(value)))];
  if (!Object.keys(display).length) return home;
  try {return {...home, ...await api.saveSettings(home.settings, {display})};}
  catch {return api.home();}
}

function App() {
  const [home, setHome] = useState<Home | null>(null);
  const [page, setPage] = useState<Page>("dashboard");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [retry, setRetry] = useState(0);
  const [settingsDirty, setSettingsDirty] = useState(false);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [selected, setSelected] = useState<Contact | null>(null);
  const [reviewContact, setReviewContact] = useState("");
  const [reviewCategory, setReviewCategory] = useState("");
  const [returnToReview, setReturnToReview] = useState<ReviewCursor | null>(null);
  const [reviewResume, setReviewResume] = useState<{filters: ReviewFilters; next: Active["nextFinding"]} | null>(null);
  const [historyContact, setHistoryContact] = useState("");
  const [highlighted, setHighlighted] = useState<number[]>([]);
  const [notice, setNotice] = useState("");
  const [importing, setImporting] = useState(false);
  const opening = useOperation();
  const [openingSession, setOpeningSession] = useState(false);
  const title = useRef<HTMLHeadingElement>(null);
  const currentSession = useRef<string | undefined>(undefined);
  const active = home?.active ?? null;
  const draftCount = Object.values(drafts).filter(draft => draft.edits.length).length;
  const stagedCount = Object.values(drafts).filter(draft => draft.staged).length;

  useEffect(() => {
    let cancelled = false;
    setError("");
    connect().then(value => {if (!cancelled) setHome(value);}).catch(failure => {
      if (!cancelled) setError(errorMessage(failure));
    });
    return () => {cancelled = true;};
  }, [retry]);

  useEffect(() => {
    const display = home?.settings.display;
    document.documentElement.dataset.theme = display?.theme ?? "system";
    document.documentElement.dataset.text = display?.textSize ?? "standard";
    document.documentElement.dataset.contrast = display?.contrast ?? "standard";
  }, [home?.settings.display]);

  useEffect(() => {
    currentSession.current = active?.id;
  }, [active?.id]);

  useEffect(() => {
    title.current?.focus({preventScroll: true});
  }, [page]);

  useEffect(() => {
    if (!draftCount && !importing && !settingsDirty) return;
    const beforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", beforeUnload);
    return () => window.removeEventListener("beforeunload", beforeUnload);
  }, [draftCount, importing, settingsDirty]);

  function navigate(next: Page) {
    if (importing) return;
    if (page === "settings" && next !== page && settingsDirty && !window.confirm("Leave settings and discard unsaved profile changes?")) return;
    setNotice("");
    setError("");
    if (next !== "contacts") setReturnToReview(null);
    setPage(next);
  }

  async function refreshAfterImport(imported: Active) {
    setHome(previous => previous ? ({...previous,
      active: imported,
      recentSession: imported.id,
      sessions: [imported, ...previous.sessions.filter(saved => saved.id !== imported.id)],
    }) : previous);
    const automatic = imported.review.automatic;
    setNotice(automatic ? `Import finished. The original backup was verified. ${automatic} safe corrections saved. You can undo the batch.` :
      "Import finished. The original backup was verified.");
    if (imported.automaticError) setError(imported.automaticError);
    setPage("dashboard");
  }

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {await action();}
    catch (failure) {setError(errorMessage(failure));}
    finally {setBusy(false);}
  }

  function saved(updated: Active, message: string) {
    if (currentSession.current !== updated.id) return;
    setHome(previous => previous ? {...previous, active: updated,
      sessions: previous.sessions.map(item => item.id === updated.id ? {...item, contacts: updated.contacts} : item)} : previous);
    setNotice(message);
  }

  function openReview(category = "", contact = "") {
    setReviewCategory(category);
    setReviewContact(contact);
    setReviewResume(null);
    navigate("review");
  }

  function editFinding(row: ReviewRow, filters: ReviewFilters) {
    setSelected({id: row.contact, name: row.contactName, organization: "", email: "", phone: "", kind: ""});
    setHighlighted([...row.fields.map(field => field.index),
      ...row.changes.flatMap(change => change.field.index === null ? [] : [change.field.index])]);
    setReturnToReview({finding: row.id.split(":")[0], filters});
    navigate("contacts");
  }

  function undo() {
    if (!active || !window.confirm("Undo the latest saved action in this session?")) return;
    void run(async () => saved(await api.undo(active), "The last action was undone and findings were rechecked."));
  }

  function refresh() {
    return run(async () => {setHome(await api.home());});
  }

  async function persistSettings(changes: SettingsChange, apply?: Active) {
    if (!home) return;
    const result = await api.saveSettings(home.settings, changes, apply);
    setHome(previous => previous ? {...previous, ...result} : previous);
  }

  async function persistOverrides(overrides: Overrides, adopt: boolean) {
    if (!active || !home) return;
    const updated = await api.sessionSettings(active, home.settings.revision, overrides, adopt);
    setHome(previous => previous?.active?.id === updated.id ? {...previous, active: updated} : previous);
  }

  function openHistory(contact = "") {
    setHistoryContact(contact);
    navigate("history");
  }

  function removeDrafts(contacts: string[]) {
    setDrafts(previous => {
      const next = {...previous};
      for (const contact of contacts) delete next[contact];
      return next;
    });
  }

  function restore(contact?: string) {
    if (!active) return;
    const prompt = contact ? "Restore this contact from the verified original and discard its draft?" :
      "Restore the entire session from the verified original, including merged source contacts? This resets saved edits, decisions and drafts in this session.";
    if (!window.confirm(prompt)) return;
    void run(async () => {
      const updated = await api.restore(active, contact);
      if (contact) removeDrafts([contact]); else {setDrafts({}); setSelected(null);}
      saved(updated, contact ? "The original contact was restored." : "The original session was restored.");
    });
  }

  async function closeSession() {
    if (!active || draftCount && !window.confirm("Close this session and discard the drafts in this tab?")) return;
    await run(async () => {
      await api.close(active.id);
      currentSession.current = undefined;
      setHome(previous => previous ? {...previous, active: null} : previous);
      setDrafts({});
      setSelected(null);
      setHighlighted([]);
      setPage("dashboard");
      setNotice("Session closed. It is available under Saved sessions.");
    });
  }

  if (!home) return <main className="connection">
    <div className="panel connection-card">
      <span className="brand-icon" aria-hidden="true">C</span>
      <h1>Contact Manager</h1>
      {error ? <><p role="alert">{error}</p><button className="secondary" onClick={() => setRetry(x => x + 1)}>Retry connection</button></> :
        <p role="status">Connecting to the encrypted workspace…</p>}
    </div>
  </main>;

  return <div className="app-shell" data-sidebar={home.settings.display.sidebar}>
    <a className="skip" href="#main">Skip to workspace</a>
    <aside className="sidebar">
      <div className="brand"><span className="brand-icon" aria-hidden="true">C</span><span>Contact Manager</span></div>
      <nav aria-label="Workspace">
        <button aria-current={page === "dashboard" ? "page" : undefined} disabled={importing} onClick={() => navigate("dashboard")}>
          <span aria-hidden="true" className="nav-symbol">⌂</span><span className="nav-text">Dashboard</span></button>
        <button aria-current={page === "contacts" ? "page" : undefined} disabled={!active || importing} onClick={() => navigate("contacts")}>
          <span aria-hidden="true" className="nav-symbol">▤</span><span className="nav-text">Contacts</span></button>
        <button aria-current={page === "review" ? "page" : undefined}
          disabled={!active || active.migrationOnly || active.issues.some(issue => issue.blocking) || importing}
          onClick={() => openReview()}>
          <span aria-hidden="true" className="nav-symbol">✓</span><span className="nav-text">Cleanup review</span></button>
        <button aria-current={page === "duplicates" ? "page" : undefined}
          disabled={!active || active.migrationOnly || active.issues.some(issue => issue.blocking) || importing}
          onClick={() => navigate("duplicates")}>
          <span aria-hidden="true" className="nav-symbol">≈</span><span className="nav-text">Duplicates</span></button>
        <button aria-current={page === "history" ? "page" : undefined} disabled={!active || importing}
          onClick={() => openHistory()}>
          <span aria-hidden="true" className="nav-symbol">◷</span><span className="nav-text">Change history</span></button>
        <button aria-current={page === "export" ? "page" : undefined} disabled={!active || importing}
          onClick={() => navigate("export")}>
          <span aria-hidden="true" className="nav-symbol">↓</span><span className="nav-text">Export contacts</span></button>
        <button aria-current={page === "spreadsheet" ? "page" : undefined} disabled={importing}
          onClick={() => navigate("spreadsheet")}>
          <span aria-hidden="true" className="nav-symbol">▦</span><span className="nav-text">Excel and CSV</span></button>
        <button aria-current={page === "import" ? "page" : undefined} disabled={!!active || importing} onClick={() => navigate("import")}>
          <span aria-hidden="true" className="nav-symbol">＋</span><span className="nav-text">Import vCard</span></button>
        <button aria-current={page === "settings" ? "page" : undefined} disabled={importing} onClick={() => navigate("settings")}>
          <span aria-hidden="true" className="nav-symbol">⚙</span><span className="nav-text">Settings</span></button>
        <button aria-current={page === "storage" ? "page" : undefined} disabled={importing} onClick={() => navigate("storage")}>
          <span aria-hidden="true" className="nav-symbol">□</span><span className="nav-text">Storage and recovery</span></button>
      </nav>
      <div className="sidebar-bottom">
        <label className="field theme">Appearance
          <select aria-label="Appearance" value={home.settings.display.theme} disabled={busy} onChange={event => {
            const theme = event.target.value as Display["theme"];
            void run(() => persistSettings({display: {theme}}));
          }}>
            <option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option>
          </select>
        </label>
      </div>
    </aside>
    <main id="main" className="workspace" tabIndex={-1}>
      <header className="topbar">
        <span className="status-dot"><i aria-hidden="true"/>Encrypted vault</span>
        {active && <span className="top-session">{active.name}</span>}
        {!!draftCount && <span className="badge">{stagedCount ? `${stagedCount} staged` : `${draftCount} draft${draftCount === 1 ? "" : "s"}`}</span>}
      </header>
      <div className="workspace-content">
        <div className="page-heading">
          <div><h1 tabIndex={-1} ref={title}>{titles[page]}</h1>
            <p>{descriptions[page]}</p></div>
          {page === "dashboard" && !active && <button className="primary" onClick={() => navigate("import")}>New import</button>}
        </div>
        {error && <p className="notice error" role="alert">{error}</p>}
        {notice && <p className="notice success" role="status">{notice}</p>}
        {openingSession && <OperationFeedback operation={opening} fallback="Opening verified session…"/>}
        {page === "dashboard" && <Dashboard home={home} busy={busy} draftCount={draftCount} onImport={() => navigate("import")}
          browse={() => navigate("contacts")} review={openReview} undo={undo} close={closeSession} download={() => active && run(async () => {
            await api.backup(active);
            setNotice("Verified original backup downloaded.");
          })} open={identifier => run(async () => {
            setOpeningSession(true);
            setImporting(true);
            try {
              const opened = await api.open(identifier, opening.start());
              setHome(previous => previous ? {...previous, active: opened, recentSession: opened.id} : previous);
              setNotice("Saved session reopened from its verified backup.");
            } finally {opening.finish(); setOpeningSession(false); setImporting(false);}
          })} />}
        {page === "review" && active && !active.migrationOnly && <Review key={active.id} active={active}
          filters={reviewResume?.filters ?? {category: reviewCategory, contact: reviewContact, rule: ""}}
          initialNext={reviewResume?.next} saved={saved} edit={editFinding}
          refresh={refresh} undo={undo} hasDrafts={!!draftCount} setWorking={setImporting}/>}
        {page === "duplicates" && active && !active.migrationOnly && <Duplicates key={active.id} active={active}
          hasDrafts={ids => ids.some(id => !!drafts[id]?.edits.length)} refresh={refresh}
          saved={(updated, ids) => {
            removeDrafts(ids);
            setSelected(null);
            saved(updated, "Contacts merged. Duplicate candidates were recomputed.");
          }} decided={(updated, message) => saved(updated, message)}/>}
        {page === "history" && active && <History key={active.id + ":" + historyContact} active={active}
          contact={historyContact} busy={busy} undo={undo} restore={() => restore()} dateFormat={home.settings.display.dateFormat}/>}
        {page === "export" && active && <ExportContacts key={active.id} active={active} catalog={home.providerCatalog}
          refresh={refresh} manageStorage={() => navigate("storage")} setWorking={setImporting}/>}
        {page === "spreadsheet" && <Spreadsheets key={active?.id ?? "template"} active={active} hasDrafts={!!draftCount}
          saved={(updated, message) => {setSelected(null); saved(updated, message);}} started={refreshAfterImport}
          refresh={refresh} setWorking={setImporting}/>}
        {page === "settings" && <SettingsPanel key={active?.id ?? "standard"} settings={home.settings} active={active}
          save={persistSettings} saveSession={persistOverrides} dirty={setSettingsDirty} refresh={refresh}/>}
        {page === "storage" && <StoragePanel settings={home.settings} active={active} refresh={refresh}
          retention={days => persistSettings({retentionDays: days})}/>}
        {page === "contacts" && active && <Contacts key={active.id} active={active} selected={selected}
          display={home.settings.display} saveDisplay={display => run(() => persistSettings({display}))} settingsBusy={busy}
          select={contact => {setSelected(contact); setHighlighted([]); setReturnToReview(null);}} returnToReview={returnToReview}
          highlighted={highlighted} reviewContact={id => openReview("", id)} historyContact={openHistory} restoreContact={restore}
          onSaved={updated => {
            saved(updated, "Contact saved and findings rechecked.");
            if (returnToReview) {
              setReviewResume({filters: returnToReview.filters, next: updated.nextFinding});
              setReturnToReview(null);
              setPage("review");
            }
          }}
          onMembership={(updated, result, message) => {
            setSelected(result);
            setHighlighted([]);
            setReturnToReview(null);
            saved(updated, message);
          }}
          draft={selected ? drafts[selected.id] ?? emptyDraft : emptyDraft}
          flags={drafts} update={selected ? (draft) => {
            if (currentSession.current === active.id) setDrafts(previous => ({...previous, [selected.id]: draft}));
          } : () => {}} />}
        {page === "import" && !active && <Importer catalog={home.providerCatalog} onImported={refreshAfterImport} setImporting={setImporting} refresh={refresh} />}
      </div>
    </main>
  </div>;
}

function Dashboard({home, busy, draftCount, onImport, browse, review, undo, close, download, open}: {
  home: Home; busy: boolean; draftCount: number; onImport: () => void; browse: () => void;
  close: () => void; download: () => void; open: (id: string) => void;
  review: (category?: string) => void; undo: () => void;
}) {
  const {active, sessions, providerCatalog} = home;
  const recent = !active ? sessions.find(item => item.id === home.recentSession && item.backup_available !== false) : undefined;
  const blocking = active?.issues.some(issue => issue.blocking) ?? false;
  return <>
    <dl className="stats">
      <div className="panel stat"><dt>Contacts in session</dt><dd>{active ? active.contacts.toLocaleString() : "—"}</dd></div>
      <div className="panel stat"><dt>Saved sessions</dt><dd>{sessions.length.toLocaleString()}</dd></div>
      <div className="panel stat"><dt>Original backup</dt><dd className="stat-word">{active ? "Verified" : "No active import"}</dd></div>
    </dl>
    <div className="dashboard-grid">
      <section className="panel dashboard-panel">
        <h2>Active session</h2>
        {active ? <>
          <div className="active-card">
            <span className="badge success">Verified original</span>
            <h3>{active.name}</h3>
            <p>{active.filename}</p>
            {active.setup && <p>{providerCatalog.providers[active.setup.source].name} → {providerCatalog.providers[active.setup.destination].name} · {active.migrationOnly ? "Migration only" : active.setup.intent === "combined" ? "Cleanup and migration" : "Cleanup only"}</p>}
          </div>
          {active.modified && <p className="notice warning" role="status">Working contacts have saved changes. Export vCard verifies the current records. The original backup is still available.</p>}
          {active.migrationOnly && <p className="notice" role="status">Migration only bypasses optional cleanup. The verified original is available.</p>}
          <SourceDetails result={active.sourceInspection} catalog={providerCatalog}/>
          {blocking && <p className="notice warning" role="status">The backup is safe. This file has integrity issues, so recovered contacts are available for inspection only.</p>}
          {active.issues.length > 0 && <details className="import-issues">
            <summary>{active.issues.length} import {active.issues.length === 1 ? "issue" : "issues"}</summary>
            <ul>{active.issues.map((issue, i) => <li key={i}>
              Line {issue.line} · {issue.code.replaceAll("-", " ")}{issue.blocking ? " · Blocks editing" : ""}
            </li>)}</ul>
            {blocking && <p>Download the verified original or export a fresh vCard from the source before importing again.</p>}
          </details>}
          <div className="actions">
            <button className="primary" disabled={!active.contacts} onClick={browse}>Browse contacts</button>
            <button className="secondary" disabled={busy} onClick={download}>Download original</button>
            {active.undoAvailable && <button className="secondary" disabled={busy} onClick={undo}>Undo last action</button>}
            <button className="plain" disabled={busy} onClick={close}>Close session{draftCount > 0 ? "…" : ""}</button>
          </div>
        </> : <div className="empty">
          <div className="empty-icon" aria-hidden="true">＋</div>
          <h3>No session is open</h3>
          <p>Import a vCard to start browsing, or open a saved session.</p>
          {recent && <button className="primary" disabled={busy} onClick={() => open(recent.id)}>Resume last session</button>}
          <button className="secondary" onClick={onImport}>Import a vCard</button>
        </div>}
      </section>
      <section className="panel dashboard-panel">
        <h2>Saved sessions</h2>
        {sessions.length ? <ul className="sessions">{sessions.map(session => <li key={session.id}>
          <div><strong>{session.setup?.name || session.filename}</strong>
            <p>{session.contacts.toLocaleString()} contacts · {formatDate(session.imported_at, home.settings.display.dateFormat, true)}
              {session.backup_available === false && <> · Original backup missing</>}</p></div>
          {session.id === active?.id ? <span className="badge success">Open</span> :
            <button className="secondary" disabled={busy || !!active || session.backup_available === false} onClick={() => open(session.id)}>Open</button>}
        </li>)}</ul> : <p className="muted">Verified imports will appear here.</p>}
        {!!active && sessions.length > 1 && <p className="muted small">Close the current session to open another.</p>}
      </section>
    </div>
    {active && !active.migrationOnly && !blocking && <ReviewStats active={active} open={review}/>}
  </>;
}

function Importer({catalog, onImported, setImporting, refresh}: {
  catalog: ProviderCatalog; onImported: (active: Active) => Promise<void>; setImporting: (value: boolean) => void;
  refresh: () => Promise<void>;
}) {
  const [step, setStep] = useState(1);
  const [setup, setSetup] = useState<Setup>({name: "", source: "generic", destination: "generic", intent: "cleanup"});
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<number | null>(0);
  const operation = useOperation();
  const status = progress === null ? "Verifying the encrypted original and inspecting contacts…" : `Uploading file · ${progress}%`;

  async function submit() {
    if (!file || !setup.name.trim()) {setError("Choose a vCard file and enter a session name."); return;}
    setBusy(true);
    setImporting(true);
    setError("");
    try {await onImported(await api.upload(file, {...setup, name: setup.name.trim()}, setProgress, operation.start()));}
    catch (failure) {setError(errorMessage(failure)); await refresh();}
    finally {operation.finish(); setBusy(false); setImporting(false);}
  }

  return <section className="panel import-panel">
    <ol className="steps" aria-label="Import steps">
      {["Setup", "File", "Verify"].map((name, i) => <li key={name} aria-current={step === i + 1 ? "step" : undefined}>
        <span aria-hidden="true">{i + 1}</span>{name}</li>)}
    </ol>
    {step === 1 ? <>
      <h2>Set up your import</h2>
      <div className="field-grid">
        <label className="field">Source<select aria-label="Source" value={setup.source} onChange={event => setSetup({...setup, source: event.target.value})}>
          {Object.entries(catalog.providers).map(([key, provider]) => <option key={key} value={key}>{provider.name}</option>)}</select></label>
        <label className="field">Intended destination<select aria-label="Intended destination" value={setup.destination} onChange={event => setSetup({...setup, destination: event.target.value})}>
          {Object.entries(catalog.providers).map(([key, provider]) => <option key={key} value={key}>{provider.name}</option>)}</select></label>
      </div>
      <label className="field">Workflow<select aria-label="Workflow" value={setup.intent} onChange={event => setSetup({...setup, intent: event.target.value as Setup["intent"]})}>
        <option value="cleanup">Cleanup only</option><option value="migration">Migration only</option>
        <option value="combined">Cleanup and migration</option>
      </select></label>
      <Guide provider={catalog.providers[setup.source]} direction="source"/>
      <p className="muted small">Use a vCard exported from the source. Check how your destination handles repeated imports before migrating contacts.</p>
      <button className="primary" onClick={() => setStep(2)}>Continue to file</button>
    </> : <>
      <h2>{step === 2 ? "Choose a vCard" : "Import and verify"}</h2>
      {step === 2 ? <>
        <label className="field">vCard file
          <input type="file" accept=".vcf,.vcard,text/vcard,text/x-vcard" onChange={event => {
            const selected = event.target.files?.[0] ?? null;
            if (!selected || !/\.(vcf|vcard)$/i.test(selected.name) || !selected.size || selected.size > 64 * 1024 * 1024) {
              setFile(null);
              setError(selected?.name.toLowerCase().endsWith(".csv") ? "CSV files are not accepted as migration sources. Choose an original .vcf file or use the supported blank workbook template."
                : "Choose a nonempty .vcf or .vcard file up to 64 MiB.");
              return;
            }
            setFile(selected); setError("");
            setSetup(previous => ({...previous, name: previous.name || selected.name.replace(/\.(vcf|vcard)$/i, "").slice(0, 120)}));
          }}/></label>
        {file && <p className="muted small">Selected: {file.name}</p>}
        <label className="field">Session name
          <input maxLength={120} value={setup.name} onChange={event => setSetup({...setup, name: event.target.value})}/>
        </label>
      </> : <>
        <dl className="import-summary">
          <div><dt>File</dt><dd>{file?.name}</dd></div><div><dt>Session</dt><dd>{setup.name}</dd></div>
          <div><dt>Selected source</dt><dd>{catalog.providers[setup.source].name}</dd></div>
          <div><dt>Intended destination</dt><dd>{catalog.providers[setup.destination].name}</dd></div>
        </dl>
        <p className="muted">The vault verifies an encrypted copy before opening the contact list.</p>
        {setup.intent !== "migration" && <p className="muted">Eligible safe corrections run after verification. Undo reverses them as one batch.</p>}
      </>}
      {error && <p className="notice error" role="alert">{error}</p>}
      {busy && <div className="import-progress"><OperationFeedback operation={operation} fallback={status}/>
        <progress aria-label="Import progress" max={100} value={progress ?? undefined}/></div>}
      <div className="actions">
        <button className="secondary" disabled={busy} onClick={() => {setError(""); setStep(step - 1);}}>Back</button>
        {step === 2 ? <button className="primary" disabled={!file || !setup.name.trim()} onClick={() => setStep(3)}>Review import</button> :
          <button className="primary" disabled={busy} onClick={submit}>{busy ? "Importing…" : "Import and verify"}</button>}
      </div>
    </>}
  </section>;
}

function Contacts({active, selected, select, draft, flags, update, onSaved, onMembership, highlighted, reviewContact, historyContact, restoreContact,
  display, saveDisplay, settingsBusy, returnToReview}: {
  active: Active; selected: Contact | null; select: (value: Contact | null) => void;
  draft: Draft; flags: Record<string, Draft>; update: (draft: Draft) => void;
  onSaved: (session: Active) => void; highlighted: number[]; reviewContact: (id: string) => void;
  onMembership: (session: Active, result: Contact | null, message: string) => void;
  returnToReview: ReviewCursor | null;
  historyContact: (id: string) => void; restoreContact: (id: string) => void;
  display: Display; saveDisplay: (changes: Partial<Display>) => Promise<void>; settingsBusy: boolean;
}) {
  const {sort, columns} = display;
  const [filter, setFilter] = useState("all");
  const [issueCategory, setIssueCategory] = useState("");
  const [issueStatus, setIssueStatus] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [list, setList] = useState<List | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [creating, setCreating] = useState(false);
  const [newName, setNewName] = useState("");
  const [membershipBusy, setMembershipBusy] = useState(false);
  const [membershipError, setMembershipError] = useState("");
  const canEdit = !active.migrationOnly && !active.issues.some(issue => issue.blocking);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError("");
    const timer = window.setTimeout(() => {
      const [field, direction] = sort.split(":");
      api.contacts({session: active.id, search, sort: field, direction, filter, issueCategory, issueStatus,
        page: String(page)}, controller.signal)
        .then(value => {setList(value); setLoading(false);})
        .catch(failure => {
          if (!controller.signal.aborted) {setError(errorMessage(failure)); setLoading(false);}
        });
    }, search ? 160 : 0);
    return () => {window.clearTimeout(timer); controller.abort();};
  }, [active.id, active.epoch, sort, filter, issueCategory, issueStatus, search, page, attempt]);

  function toggleColumn(name: string) {
    const next = columns.includes(name) ? columns.filter(col => col !== name) : [...columns, name];
    void saveDisplay({columns: next});
  }

  async function create() {
    setMembershipBusy(true);
    setMembershipError("");
    try {
      const result = await api.membership(active, "create", newName.trim());
      setCreating(false);
      setNewName("");
      onMembership(result.active, result.contact, "Contact created. Add other fields in the contact editor.");
    } catch (failure) {setMembershipError(errorMessage(failure));}
    finally {setMembershipBusy(false);}
  }

  return <div className={selected ? "contacts-layout with-editor" : "contacts-layout"}>
    <section className="panel contacts-panel" aria-label="Contact list">
      <div className="contact-tools">
        <label className="field search">Search contacts<input type="search" placeholder="Search names, numbers, notes…" maxLength={200}
          value={search} onChange={event => {setSearch(event.target.value); setPage(1);}}/></label>
        <label className="field">Filter<select aria-label="Filter" value={filter} onChange={event => {setFilter(event.target.value); setPage(1);}}>
          <option value="all">All contacts</option><option value="person">People</option><option value="business">Businesses</option>
          <option value="other">Other contact types</option><option value="missing-email">Missing email</option><option value="missing-phone">Missing phone</option>
        </select></label>
        <label className="field">Sort<select aria-label="Sort" value={sort} disabled={settingsBusy} onChange={event => {
          void saveDisplay({sort: event.target.value}); setPage(1);
        }}>
          <option value="name:asc">Name A–Z</option><option value="name:desc">Name Z–A</option>
          <option value="organization:asc">Organization</option><option value="email:asc">Email</option>
          <option value="organization:desc">Organization descending</option><option value="email:desc">Email descending</option>
        </select></label>
      </div>
      {canEdit && <div className="actions">
        <label className="field">Issue category<select value={issueCategory}
          onChange={event => {setIssueCategory(event.target.value); setPage(1);}}>
          <option value="">Any issue category</option>
          {[...new Set([...active.issueCategories, ...(issueCategory ? [issueCategory] : [])])].map(category =>
            <option key={category}>{category}</option>)}
        </select></label>
        <label className="field">Review status<select value={issueStatus}
          onChange={event => {setIssueStatus(event.target.value); setPage(1);}}>
          <option value="">Any review status</option><option value="pending">Pending</option>
          <option value="skipped">Skipped</option><option value="accepted">Accepted</option><option value="rejected">Rejected</option>
        </select></label>
      </div>}
      <div className="list-status">
        <p role="status">{loading ? "Loading contacts…" : error ? "Contacts unavailable" : `${list?.total ?? 0} contacts`}</p>
        {canEdit && !creating && <button className="primary" onClick={() => setCreating(true)}>Add contact</button>}
        <details className="columns"><summary>Columns</summary>
          {["email", "phone", "organization"].map(name => <label key={name}>
            <input type="checkbox" checked={columns.includes(name)} disabled={settingsBusy} onChange={() => toggleColumn(name)}/> {name}
          </label>)}
        </details>
      </div>
      {creating && <form className="actions" onSubmit={event => {event.preventDefault(); if (!membershipBusy) void create();}}>
        <label className="field">New contact display name<input value={newName} maxLength={200}
          onChange={event => setNewName(event.target.value)} disabled={membershipBusy} required/></label>
        <button className="primary" disabled={!newName.trim() || membershipBusy}>Create contact</button>
        <button type="button" className="plain" disabled={membershipBusy} onClick={() => {setCreating(false); setMembershipError("");}}>Cancel</button>
      </form>}
      {membershipError && <p className="notice error" role="alert">{membershipError}</p>}
      {error ? <p className="notice error" role="alert">{error} <button className="plain" onClick={() => setAttempt(value => value + 1)}>Retry</button></p> :
        list && list.contacts.length ? <>
          <div className="table-scroll" role="region" aria-label="Contacts table" tabIndex={0}>
            <table aria-busy={loading}>
              <thead><tr><th scope="col">Name</th>{columns.includes("email") && <th scope="col">Email</th>}
                {columns.includes("phone") && <th scope="col">Phone</th>}{columns.includes("organization") && <th scope="col">Organization</th>}</tr></thead>
              <tbody>{list.contacts.map(contact => <tr key={contact.id} className={selected?.id === contact.id ? "selected" : ""}>
                <th scope="row"><button className="contact-button" aria-pressed={selected?.id === contact.id}
                  onClick={() => select(contact)}><span className="avatar mini" aria-hidden="true">{contact.name.slice(0, 1).toUpperCase()}</span>
                  <span>{contact.name}{flags[contact.id]?.edits.length > 0 && <small>{flags[contact.id].staged ? "Staged changes" : "Draft"}</small>}</span></button></th>
                {columns.includes("email") && <td>{contact.email || "—"}</td>}
                {columns.includes("phone") && <td>{contact.phone || "—"}</td>}
                {columns.includes("organization") && <td>{contact.organization || "—"}</td>}
              </tr>)}</tbody>
            </table>
          </div>
          {list.total > list.pageSize && <div className="pagination">
            <button className="secondary" disabled={page === 1 || loading} onClick={() => setPage(page - 1)}>Previous</button>
            <span>Page {page} of {Math.ceil(list.total / list.pageSize)}</span>
            <button className="secondary" disabled={loading || page * list.pageSize >= list.total} onClick={() => setPage(page + 1)}>Next</button>
          </div>}
        </> : !loading && <div className="empty"><h2>{active.contacts ? "No contacts match" : "No contacts available"}</h2>
          <p>{active.contacts ? "Try another search or filter." : "The verified original is available on the dashboard."}</p>
          {!!active.contacts && <button className="secondary" onClick={() => {
            setSearch(""); setFilter("all"); setIssueCategory(""); setIssueStatus(""); setPage(1);
          }}>Clear filters</button>}
        </div>}
    </section>
    {selected && <div className="contact-drawer">
      <div className="actions session-tools-actions">
        {!active.migrationOnly && !active.issues.some(issue => issue.blocking) && <>
          <button className="secondary" onClick={() => reviewContact(selected.id)}>Review this contact</button>
          <button className="secondary" onClick={() => restoreContact(selected.id)}>Restore original contact</button>
        </>}
        <button className="secondary" onClick={() => historyContact(selected.id)}>Contact history</button>
      </div>
      <Editor key={selected.id} session={active} contact={list?.contacts.find(row => row.id === selected.id) ?? selected}
        draft={draft} update={update} close={() => select(null)} onSaved={onSaved} highlighted={highlighted}
        returnToReview={returnToReview}
        onMembership={(updated, result, message) => {setPage(1); onMembership(updated, result, message);}}/>
    </div>}
  </div>;
}

const root = document.getElementById("root");
if (root) createRoot(root).render(<App />);
