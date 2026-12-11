import {useEffect, useRef, useState} from "react";
import {createRoot} from "react-dom/client";
import {api, errorMessage, providers, readPref, writePref,
  type Active, type Contact, type Draft, type Home, type List, type ReviewRow, type Setup} from "./api";
import {Editor, emptyDraft} from "./editor";
import {Review, ReviewStats} from "./review";
import {Duplicates, ExportContacts, History} from "./session_tools";
import {Spreadsheets} from "./spreadsheet";
import "./styles.css";

type Page = "dashboard" | "contacts" | "import" | "review" | "duplicates" | "history" | "export" | "spreadsheet";
const titles: Record<Page, string> = {dashboard: "Dashboard", contacts: "Contacts", import: "Import vCard",
  review: "Cleanup review", duplicates: "Duplicates", history: "Change history", export: "Export vCard",
  spreadsheet: "Excel and CSV"};
const descriptions = {dashboard: "Manage your verified imports and saved sessions.",
  contacts: "Browse your working contacts and stage edits.",
  import: "Choose a source and keep a verified copy of the original.",
  review: "Review suggestions for the current working contacts.",
  duplicates: "Review and resolve directly supported pairs.",
  history: "Inspect the session’s saved changes and reversals.",
  export: "Export all active contacts or an explicit selection.",
  spreadsheet: "Download contact data or review changes from a workbook."};
const themeOptions = ["system", "light", "dark"];

function App() {
  const [home, setHome] = useState<Home | null>(null);
  const [page, setPage] = useState<Page>("dashboard");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [retry, setRetry] = useState(0);
  const [theme, setTheme] = useState(() => readPref("theme", "system"));
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [selected, setSelected] = useState<Contact | null>(null);
  const [reviewContact, setReviewContact] = useState("");
  const [reviewCategory, setReviewCategory] = useState("");
  const [historyContact, setHistoryContact] = useState("");
  const [highlighted, setHighlighted] = useState<number[]>([]);
  const [notice, setNotice] = useState("");
  const [importing, setImporting] = useState(false);
  const title = useRef<HTMLHeadingElement>(null);
  const currentSession = useRef<string | undefined>(undefined);
  const active = home?.active ?? null;
  const draftCount = Object.values(drafts).filter(draft => draft.edits.length).length;
  const stagedCount = Object.values(drafts).filter(draft => draft.staged).length;

  useEffect(() => {
    let cancelled = false;
    setError("");
    api.connect().then(value => {if (!cancelled) setHome(value);}).catch(failure => {
      if (!cancelled) setError(errorMessage(failure));
    });
    return () => {cancelled = true;};
  }, [retry]);

  useEffect(() => {
    const selectedTheme = themeOptions.includes(theme) ? theme : "system";
    document.documentElement.dataset.theme = selectedTheme;
    writePref("theme", selectedTheme);
  }, [theme]);

  useEffect(() => {
    currentSession.current = active?.id;
  }, [active?.id]);

  useEffect(() => {
    title.current?.focus({preventScroll: true});
  }, [page]);

  useEffect(() => {
    if (!draftCount && !importing) return;
    const beforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", beforeUnload);
    return () => window.removeEventListener("beforeunload", beforeUnload);
  }, [draftCount, importing]);

  function navigate(next: Page) {
    if (importing) return;
    setNotice("");
    setError("");
    setPage(next);
  }

  async function refreshAfterImport(imported: Active) {
    setHome(previous => ({
      active: imported,
      sessions: [imported, ...(previous?.sessions ?? []).filter(saved => saved.id !== imported.id)],
    }));
    setNotice("Import finished. The original backup was verified.");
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
    setHome(previous => previous ? {...previous, active: updated} : previous);
    setNotice(message);
  }

  function openReview(category = "", contact = "") {
    setReviewCategory(category);
    setReviewContact(contact);
    navigate("review");
  }

  function editFinding(row: ReviewRow) {
    setSelected({id: row.contact, name: row.contactName, organization: "", email: "", phone: "", kind: ""});
    setHighlighted([...row.fields.map(field => field.index),
      ...row.changes.flatMap(change => change.field.index === null ? [] : [change.field.index])]);
    navigate("contacts");
  }

  function undo() {
    if (!active || !window.confirm("Undo the latest saved action in this session?")) return;
    void run(async () => saved(await api.undo(active), "The last action was undone and findings were rechecked."));
  }

  function refresh() {
    return run(async () => {setHome(await api.home());});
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

  return <div className="app-shell">
    <a className="skip" href="#main">Skip to workspace</a>
    <aside className="sidebar">
      <div className="brand"><span className="brand-icon" aria-hidden="true">C</span><span>Contact Manager</span></div>
      <nav aria-label="Workspace">
        <button aria-current={page === "dashboard" ? "page" : undefined} disabled={importing} onClick={() => navigate("dashboard")}>
          <span aria-hidden="true" className="nav-symbol">⌂</span>Dashboard</button>
        <button aria-current={page === "contacts" ? "page" : undefined} disabled={!active || importing} onClick={() => navigate("contacts")}>
          <span aria-hidden="true" className="nav-symbol">▤</span>Contacts</button>
        <button aria-current={page === "review" ? "page" : undefined}
          disabled={!active || active.migrationOnly || active.issues.some(issue => issue.blocking) || importing}
          onClick={() => openReview()}>
          <span aria-hidden="true" className="nav-symbol">✓</span>Cleanup review</button>
        <button aria-current={page === "duplicates" ? "page" : undefined}
          disabled={!active || active.migrationOnly || active.issues.some(issue => issue.blocking) || importing}
          onClick={() => navigate("duplicates")}>
          <span aria-hidden="true" className="nav-symbol">≈</span>Duplicates</button>
        <button aria-current={page === "history" ? "page" : undefined} disabled={!active || importing}
          onClick={() => openHistory()}>
          <span aria-hidden="true" className="nav-symbol">◷</span>Change history</button>
        <button aria-current={page === "export" ? "page" : undefined} disabled={!active || importing}
          onClick={() => navigate("export")}>
          <span aria-hidden="true" className="nav-symbol">↓</span>Export vCard</button>
        <button aria-current={page === "spreadsheet" ? "page" : undefined} disabled={importing}
          onClick={() => navigate("spreadsheet")}>
          <span aria-hidden="true" className="nav-symbol">▦</span>Excel and CSV</button>
        <button aria-current={page === "import" ? "page" : undefined} disabled={!!active || importing} onClick={() => navigate("import")}>
          <span aria-hidden="true" className="nav-symbol">＋</span>Import vCard</button>
      </nav>
      <div className="sidebar-bottom">
        <label className="field theme">Appearance
          <select aria-label="Appearance" value={theme} onChange={event => setTheme(event.target.value)}>
            <option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option>
          </select>
        </label>
      </div>
    </aside>
    <main id="main" className="workspace">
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
        {page === "dashboard" && <Dashboard home={home} busy={busy} draftCount={draftCount} onImport={() => navigate("import")}
          browse={() => navigate("contacts")} review={openReview} undo={undo} close={closeSession} download={() => active && run(async () => {
            await api.backup(active);
            setNotice("Verified original backup downloaded.");
          })} open={identifier => run(async () => {
            const opened = await api.open(identifier);
            setHome(previous => previous ? {...previous, active: opened} : previous);
            setNotice("Saved session reopened from its verified backup.");
          })} />}
        {page === "review" && active && !active.migrationOnly && <Review key={active.id} active={active}
          initialCategory={reviewCategory} initialContact={reviewContact} saved={saved} edit={editFinding}
          refresh={refresh} undo={undo}/>}
        {page === "duplicates" && active && !active.migrationOnly && <Duplicates key={active.id} active={active}
          hasDrafts={ids => ids.some(id => !!drafts[id]?.edits.length)} refresh={refresh}
          saved={(updated, ids) => {
            removeDrafts(ids);
            setSelected(null);
            saved(updated, "Contacts merged. Duplicate candidates were recomputed.");
          }}/>}
        {page === "history" && active && <History key={active.id + ":" + historyContact} active={active}
          contact={historyContact} busy={busy} undo={undo} restore={() => restore()}/>}
        {page === "export" && active && <ExportContacts key={active.id} active={active} refresh={refresh}/>}
        {page === "spreadsheet" && <Spreadsheets key={active?.id ?? "template"} active={active} hasDrafts={!!draftCount}
          saved={(updated, message) => {setSelected(null); saved(updated, message);}} started={refreshAfterImport}
          refresh={refresh} setWorking={setImporting}/>}
        {page === "contacts" && active && <Contacts key={active.id} active={active} selected={selected}
          select={contact => {setSelected(contact); setHighlighted([]);}}
          highlighted={highlighted} reviewContact={id => openReview("", id)} historyContact={openHistory} restoreContact={restore}
          onSaved={updated => saved(updated, "Contact saved and findings rechecked.")}
          draft={selected ? drafts[selected.id] ?? emptyDraft : emptyDraft}
          flags={drafts} update={selected ? (draft) => {
            if (currentSession.current === active.id) setDrafts(previous => ({...previous, [selected.id]: draft}));
          } : () => {}} />}
        {page === "import" && !active && <Importer onImported={refreshAfterImport} setImporting={setImporting} />}
      </div>
    </main>
  </div>;
}

function prettyDate(value: string) {
  return new Intl.DateTimeFormat(undefined, {dateStyle: "medium", timeStyle: "short"}).format(new Date(value));
}

function Dashboard({home, busy, draftCount, onImport, browse, review, undo, close, download, open}: {
  home: Home; busy: boolean; draftCount: number; onImport: () => void; browse: () => void;
  close: () => void; download: () => void; open: (id: string) => void;
  review: (category?: string) => void; undo: () => void;
}) {
  const {active, sessions} = home;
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
            {active.setup && <p>{providers[active.setup.source]} → {providers[active.setup.destination]} · {active.migrationOnly ? "Migration only" : active.setup.intent === "combined" ? "Cleanup and migration" : "Cleanup only"}</p>}
          </div>
          {active.modified && <p className="notice warning" role="status">Working contacts have saved changes. Export vCard verifies the current records. The original backup is still available.</p>}
          {active.migrationOnly && <p className="notice" role="status">Migration only bypasses optional cleanup. The verified original is available.</p>}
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
          <button className="secondary" onClick={onImport}>Import a vCard</button>
        </div>}
      </section>
      <section className="panel dashboard-panel">
        <h2>Saved sessions</h2>
        {sessions.length ? <ul className="sessions">{sessions.map(session => <li key={session.id}>
          <div><strong>{session.setup?.name || session.filename}</strong>
            <p>{session.contacts.toLocaleString()} contacts · {prettyDate(session.imported_at)}</p></div>
          {session.id === active?.id ? <span className="badge success">Open</span> :
            <button className="secondary" disabled={busy || !!active} onClick={() => open(session.id)}>Open</button>}
        </li>)}</ul> : <p className="muted">Verified imports will appear here.</p>}
        {!!active && sessions.length > 1 && <p className="muted small">Close the current session to open another.</p>}
      </section>
    </div>
    {active && !active.migrationOnly && !blocking && <ReviewStats active={active} open={review}/>}
  </>;
}

function Importer({onImported, setImporting}: {onImported: (active: Active) => Promise<void>; setImporting: (value: boolean) => void}) {
  const [step, setStep] = useState(1);
  const [setup, setSetup] = useState<Setup>({name: "", source: "generic", destination: "generic", intent: "cleanup"});
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<number | null>(0);
  const status = progress === null ? "Verifying the encrypted original and inspecting contacts…" : `Uploading file · ${progress}%`;

  async function submit() {
    if (!file || !setup.name.trim()) {setError("Choose a vCard file and enter a session name."); return;}
    setBusy(true);
    setImporting(true);
    setError("");
    try {await onImported(await api.upload(file, {...setup, name: setup.name.trim()}, setProgress));}
    catch (failure) {setError(errorMessage(failure));}
    finally {setBusy(false); setImporting(false);}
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
          {Object.entries(providers).map(([key, value]) => <option key={key} value={key}>{value}</option>)}</select></label>
        <label className="field">Intended destination<select aria-label="Intended destination" value={setup.destination} onChange={event => setSetup({...setup, destination: event.target.value})}>
          {Object.entries(providers).map(([key, value]) => <option key={key} value={key}>{value}</option>)}</select></label>
      </div>
      <label className="field">Workflow<select aria-label="Workflow" value={setup.intent} onChange={event => setSetup({...setup, intent: event.target.value as Setup["intent"]})}>
        <option value="cleanup">Cleanup only</option><option value="migration">Migration only</option>
        <option value="combined">Cleanup and migration</option>
      </select></label>
      <p className="muted small">Use a vCard exported from the source. Check how your destination handles repeated imports before migrating contacts.</p>
      <button className="primary" onClick={() => setStep(2)}>Continue to file</button>
    </> : <>
      <h2>{step === 2 ? "Choose a vCard" : "Import and verify"}</h2>
      {step === 2 ? <>
        <label className="field">vCard file
          <input type="file" accept=".vcf,.vcard,text/vcard,text/x-vcard" onChange={event => {
            const selected = event.target.files?.[0] ?? null;
            if (!selected || !/\.(vcf|vcard)$/i.test(selected.name) || !selected.size || selected.size > 64 * 1024 * 1024) {
              setFile(null); setError("Choose a nonempty .vcf or .vcard file up to 64 MiB."); return;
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
          <div><dt>Source</dt><dd>{providers[setup.source]}</dd></div>
        </dl>
        <p className="muted">The vault verifies an encrypted copy before opening the contact list.</p>
      </>}
      {error && <p className="notice error" role="alert">{error}</p>}
      {busy && <div className="import-progress" role="status"><p>{status}</p>
        <progress aria-label="Import progress" max={100} value={progress ?? undefined}/></div>}
      <div className="actions">
        <button className="secondary" disabled={busy} onClick={() => {setError(""); setStep(step - 1);}}>Back</button>
        {step === 2 ? <button className="primary" disabled={!file || !setup.name.trim()} onClick={() => setStep(3)}>Review import</button> :
          <button className="primary" disabled={busy} onClick={submit}>{busy ? "Importing…" : "Import and verify"}</button>}
      </div>
    </>}
  </section>;
}

function Contacts({active, selected, select, draft, flags, update, onSaved, highlighted, reviewContact, historyContact, restoreContact}: {
  active: Active; selected: Contact | null; select: (value: Contact | null) => void;
  draft: Draft; flags: Record<string, Draft>; update: (draft: Draft) => void;
  onSaved: (session: Active) => void; highlighted: number[]; reviewContact: (id: string) => void;
  historyContact: (id: string) => void; restoreContact: (id: string) => void;
}) {
  const cachedSort = readPref("sort", "name:asc");
  const [sort, setSort] = useState(/^(name|organization|email):(asc|desc)$/.test(cachedSort) ? cachedSort : "name:asc");
  const [filter, setFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [columns, setColumns] = useState(() => readPref("columns", "email,phone").split(","));
  const [page, setPage] = useState(1);
  const [list, setList] = useState<List | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError("");
    const timer = window.setTimeout(() => {
      const [field, direction] = sort.split(":");
      api.contacts({session: active.id, search, sort: field, direction, filter, page: String(page)}, controller.signal)
        .then(value => {setList(value); setLoading(false);})
        .catch(failure => {
          if (!controller.signal.aborted) {setError(errorMessage(failure)); setLoading(false);}
        });
    }, search ? 160 : 0);
    return () => {window.clearTimeout(timer); controller.abort();};
  }, [active.id, active.epoch, sort, filter, search, page, attempt]);

  function toggleColumn(name: string) {
    const next = columns.includes(name) ? columns.filter(col => col !== name) : [...columns, name];
    setColumns(next);
    writePref("columns", next.join(","));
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
        <label className="field">Sort<select aria-label="Sort" value={sort} onChange={event => {
          setSort(event.target.value); writePref("sort", event.target.value); setPage(1);
        }}>
          <option value="name:asc">Name A–Z</option><option value="name:desc">Name Z–A</option>
          <option value="organization:asc">Organization</option><option value="email:asc">Email</option>
        </select></label>
      </div>
      <div className="list-status">
        <p role="status">{loading ? "Loading contacts…" : error ? "Contacts unavailable" : `${list?.total ?? 0} contacts`}</p>
        <details className="columns"><summary>Columns</summary>
          {["email", "phone", "organization"].map(name => <label key={name}>
            <input type="checkbox" checked={columns.includes(name)} onChange={() => toggleColumn(name)}/> {name}
          </label>)}
        </details>
      </div>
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
          {!!active.contacts && <button className="secondary" onClick={() => {setSearch(""); setFilter("all"); setPage(1);}}>Clear filters</button>}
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
        draft={draft} update={update} close={() => select(null)} onSaved={onSaved} highlighted={highlighted}/>
    </div>}
  </div>;
}

const root = document.getElementById("root");
if (root) createRoot(root).render(<App />);
