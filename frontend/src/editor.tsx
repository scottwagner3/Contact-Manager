import {useEffect, useRef, useState} from "react";
import {api, errorMessage, type Active, type Contact, type Detail, type Draft, type Edit, type Field, type ReviewCursor} from "./api";

const fieldNames: Record<string, string> = {
  FN: "Display name", N: "Structured name", NICKNAME: "Nickname", ORG: "Organization", TITLE: "Job title",
  ROLE: "Role", TEL: "Phone", EMAIL: "Email", ADR: "Address", URL: "Website", IMPP: "Messaging address",
  BDAY: "Birthday", ANNIVERSARY: "Anniversary", NOTE: "Note", CATEGORIES: "Categories",
  UID: "Provider UID", REV: "Last modified", VERSION: "vCard version", PHOTO: "Photo",
  KIND: "Contact kind", RELATED: "Relationship", "X-ABLABEL": "Custom label",
};

const sections = [
  {title: "Name", names: ["FN", "N", "NICKNAME"]},
  {title: "Phone and email", names: ["TEL", "EMAIL"]},
  {title: "Addresses", names: ["ADR"]},
  {title: "Organization", names: ["ORG", "TITLE", "ROLE"]},
  {title: "Other fields", names: ["URL", "IMPP", "BDAY", "ANNIVERSARY", "NOTE", "CATEGORIES"]},
];

const components: Record<string, string[]> = {
  N: ["Family name", "Given name", "Additional names", "Prefix", "Suffix"],
  ADR: ["PO box", "Unit", "Street", "City", "State or province", "Postal code", "Country"],
};

const repeatable = new Set(["TEL", "EMAIL", "ADR", "URL", "IMPP", "NOTE", "CATEGORIES", "ORG", "TITLE", "ROLE"]);

const emptyDraft: Draft = {edits: [], staged: false, warnings: []};
export {emptyDraft};

function title(name: string) { return fieldNames[name] ?? name; }

export function Editor({session, contact, draft, update, close, onSaved, onMembership, highlighted, returnToReview}: {
  session: Active; contact: Contact; draft: Draft; update: (draft: Draft) => void; close: () => void;
  onSaved: (active: Active) => void; highlighted: number[];
  onMembership: (active: Active, contact: Contact | null, message: string) => void;
  returnToReview: ReviewCursor | null;
}) {
  const [detail, setDetail] = useState<Detail | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {heading.current?.focus();}, [contact.id]);
  const editMap = new Map(draft.edits.map((item) => [item.key, item]));
  const blocked = session.issues.some(issue => issue.blocking);
  const stale = !!detail && draft.edits.length > 0 && draft.revision !== detail.revision;
  const highlightedFields = new Set(highlighted);

  useEffect(() => {
    const controller = new AbortController();
    setDetail(null);
    setError("");
    api.detail(session.id, contact.id, controller.signal).then(setDetail).catch(error => {
      if (!controller.signal.aborted) setError(errorMessage(error));
    });
    return () => controller.abort();
  }, [session.id, session.epoch, contact.id, attempt]);

  function change(edit: Edit) {
    if (!detail || stale) return;
    setError("");
    const field = edit.index === null ? null : detail.fields.find(item => item.index === edit.index);
    const unchanged = field?.parts && edit.parts && field.parts.length === edit.parts.length &&
      field.parts.every((part, i) => part === edit.parts?.[i]);
    const edits = draft.edits.filter(item => item.key !== edit.key);
    if (!unchanged && !(edit.index === null && edit.parts === null)) edits.push(edit);
    update({edits, revision: detail.revision, staged: false, warnings: []});
  }

  function add(name: string) {
    change({key: crypto.randomUUID(), index: null, name, parts: (components[name] ?? [""]).map(() => ""), label: null});
  }

  async function stage() {
    if (!detail || blocked || stale || !draft.edits.length) return;
    setBusy(true);
    setError("");
    try {
      const result = await api.stage(session.id, detail, draft.edits);
      update({...draft, staged: result.state === "staged", token: result.token, warnings: result.warnings});
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function save() {
    if (!detail || stale || blocked || session.migrationOnly || !draft.token) return;
    if (!window.confirm("Save these changes to the encrypted working contact?")) return;
    setBusy(true);
    setError("");
    try {
      const active = await api.save(session.id, detail, draft, returnToReview);
      update(emptyDraft);
      onSaved(active);
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function membership(action: "delete" | "duplicate") {
    if (!detail || draft.edits.length || blocked || busy || session.migrationOnly) return;
    const prompt = action === "delete" ? "Delete this working contact? You can undo the deletion. The original backup stays available." :
      "Copy the saved contact to a new contact? Provider identifiers and source revision metadata will be left out.";
    if (!window.confirm(prompt)) return;
    setBusy(true);
    setError("");
    try {
      const result = await api.membership(session, action, undefined, detail);
      onMembership(result.active, result.contact, action === "delete" ? "Working contact deleted. You can undo this action." :
        "Contact duplicated with a new internal ID.");
    } catch (failure) {setError(errorMessage(failure));}
    finally {setBusy(false);}
  }

  return <aside className="editor panel" aria-label="Contact details">
    <div className="editor-header">
      <div className="avatar">{contact.name.slice(0, 1).toUpperCase()}</div>
      <div className="editor-identity"><h2 ref={heading} tabIndex={-1}>{contact.name}</h2><p>{contact.organization || (contact.kind === "business" ? "Business contact" : "Contact record")}</p></div>
      <button className="icon-button" aria-label="Close contact details" onClick={close}>×</button>
    </div>
    <div className="editor-state">
      <span className={draft.staged ? "badge success" : "badge"}>{draft.staged ? "Staged locally" : draft.edits.length ? "Draft in progress" : detail?.revision ? "Saved working contact" : "Saved original"}</span>
      <p>{draft.staged ? "These changes are staged in this tab. The saved contact is unchanged." :
        "Edit a draft while keeping the saved contact and its metadata intact."}</p>
    </div>
    {stale && <p className="notice warning" role="alert">The contact changed. Discard this draft and start from the current values.</p>}
    {blocked && <p className="notice warning" role="status">This import has an integrity issue. Fields are available for inspection and staging is blocked.</p>}
    {!detail && !error && <p className="loading" role="status">Loading contact…</p>}
    {!detail && error && <div className="notice error" role="alert">{error} <button onClick={() => setAttempt(v => v + 1)}>Retry</button></div>}
    {detail && <>
      {detail.omittedFields > 0 && <p className="notice warning">{detail.omittedFields} additional properties are preserved in the original backup.</p>}
      <fieldset className="editor-form" disabled={blocked || stale || busy}>
        <legend className="sr-only">Structured fields</legend>
        {sections.map((section, i) => {
          const fields = detail.fields.filter(field => field.editable && section.names.includes(field.name));
          const additions = draft.edits.filter(edit => edit.index === null && section.names.includes(edit.name));
          const available = section.names.filter(name => repeatable.has(name) ||
            (!detail.fields.some(field => field.name === name) && !additions.some(item => item.name === name)));
          return <details key={section.title} open={i < 2 || fields.some(field => highlightedFields.has(field.index))}>
            <summary>{section.title} <span>{fields.length + additions.length}</span></summary>
            <div className="editor-section">
              {!fields.length && !additions.length && <p className="muted small">No fields in this section.</p>}
              {fields.map(field => {
                const key = String(field.index);
                const edit = editMap.get(key) ?? {key, index: field.index, name: field.name, parts: field.parts, label: null};
                return <FieldEditor key={key} edit={edit} original={field} change={change} highlighted={highlightedFields.has(field.index)}
                  restore={() => change({...edit, parts: field.parts})}/>;
              })}
              {additions.map(edit => <FieldEditor key={edit.key} edit={edit} change={change}/>)}
              {available.length > 0 && <label className="field add-field">Add field
                <select aria-label="Add field" value="" onChange={event => { if (event.target.value) add(event.target.value); }}>
                  <option value="">Choose a field…</option>
                  {available.map(name => <option key={name} value={name}>{title(name)}</option>)}
                </select>
              </label>}
            </div>
          </details>;
        })}
      </fieldset>
      <details className="metadata">
        <summary>Original metadata <span>{detail.fields.length}</span></summary>
        <p className="muted small">vCard {detail.version}. Property names, linked groups, labels and parameters accompany the verified working record.</p>
        <dl>{detail.fields.map(field => <div key={field.index}>
          <dt>{title(field.name)} <code>{field.group ? field.group + "." : ""}{field.name}</code></dt>
          {field.label && <dd>Label: {field.label}</dd>}
          {field.parameters.length > 0 && <dd>{field.parameters.map(([key, value]) => value ? key + "=" + value : key).join(" · ")}</dd>}
          <dd>{field.binaryBytes !== null ? `Embedded value · ${field.binaryBytes} bytes` : field.original || "Empty value"}
            {field.truncated && " (preview shortened)"}
          </dd>
          {!field.editable && <dd className="muted">Protected original property</dd>}
        </div>)}</dl>
      </details>
      {error && <p className="notice error" role="alert">{error}</p>}
      {draft.warnings.length > 0 && <div className="notice warning" role="status"><strong>Review these draft values</strong>
        <ul>{draft.warnings.map((warning, i) => <li key={i}>
          {title(draft.edits[warning.edit]?.name ?? "Field")} · {warning.message}
        </li>)}</ul></div>}
      <div className="editor-actions">
        <button className="primary" disabled={blocked || stale || busy || !draft.edits.length || draft.staged} onClick={stage}>
          {busy ? "Validating…" : "Stage changes"}
        </button>
        {!session.migrationOnly && draft.staged && <button className="primary" disabled={blocked || stale || busy || !draft.token} onClick={save}>Save changes</button>}
        <button className="secondary" disabled={busy || !draft.edits.length} onClick={() => {
          if (window.confirm("Discard this contact's draft?")) {update(emptyDraft); setError("");}
        }}>Discard draft</button>
        {!session.migrationOnly && !blocked && <>
          <button className="secondary" disabled={busy || !!draft.edits.length} onClick={() => void membership("duplicate")}>Duplicate contact</button>
          <button className="secondary" disabled={busy || !!draft.edits.length} onClick={() => void membership("delete")}>Delete contact</button>
        </>}
      </div>
    </>}
  </aside>;
}

function FieldEditor({edit, original, change, restore, highlighted}: {
  edit: Edit; original?: Field; change: (edit: Edit) => void; restore?: () => void; highlighted?: boolean;
}) {
  const name = title(edit.name);
  const values = edit.parts ?? [];
  const required = original && ["N", "FN"].includes(edit.name);
  const dynamic = ["ORG", "NICKNAME", "CATEGORIES"].includes(edit.name);
  if (edit.parts === null) return <div className="field-card removed">
    <span>{name} marked for removal</span><button className="plain" onClick={restore}>Restore field</button>
  </div>;
  return <div className={`field-card${highlighted ? " affected-field" : ""}`}>
    {(values.length > 1 || original?.label) && <div className="field-heading">
      <strong>{name}</strong>{original?.label && <span className="badge">{original.label}</span>}
    </div>}
    <div className={edit.name === "ADR" || edit.name === "N" ? "field-grid" : undefined}>
      {values.map((value, i) => {
        const label = components[edit.name]?.[i] ??
          (edit.name === "ORG" && i > 0 ? `Organization unit ${i}` :
          values.length > 1 ? `${name} ${i + 1}` : name);
        const set = (text: string) => change({...edit, parts: values.map((part, j) => i === j ? text : part)});
        return <label className="field" key={i}>{label}
          {edit.name === "NOTE" ? <textarea rows={3} maxLength={4096} value={value} onChange={e => set(e.target.value)}/> :
            <input type={edit.name === "TEL" ? "tel" : "text"} maxLength={4096} value={value}
              onChange={event => set(event.target.value)} />}
          {dynamic && i > 0 && <button className="plain small" onClick={() =>
            change({...edit, parts: values.filter((_, j) => i !== j)})}>Remove {label.toLowerCase()}</button>}
        </label>;
      })}
    </div>
    {dynamic && values.length < 20 && <button className="plain small"
      onClick={() => change({...edit, parts: [...values, ""]})}>{edit.name === "ORG" ? "Add organization unit" : "Add another value"}</button>}
    {edit.index === null && ["TEL", "EMAIL", "ADR"].includes(edit.name) && <label className="field">Label tag
      <input value={edit.label ?? ""} maxLength={40} placeholder="For example, WORK" onChange={event =>
        change({...edit, label: event.target.value || null})}/>
    </label>}
    {!required && !original?.group && <button className="plain small" onClick={() => change({...edit, parts: null})}>Remove {name.toLowerCase()}</button>}
  </div>;
}
