import {useEffect, useState} from "react";
import {api, errorMessage, type Active, type Display, type Mode, type Overrides, type Profile,
  type RuleSpec, type Settings, type SettingsChange, type SettingsInfo} from "./api";

const defaults: Profile = {name_order: null, phone_format: "international", phone_region: null,
  alternate_regions: [], region_style: "abbreviated", street_style: "abbreviated", modes: {}};
const displayDefaults: Display = {theme: "system", textSize: "standard", contrast: "standard", sidebar: "expanded",
  columns: ["email", "phone"], sort: "name:asc", dateFormat: "system"};
const modeLabel: Record<Mode, string> = {A: "Automatic candidate", P: "Approval", M: "Manual review", I: "Ignore"};
const formatFields = [
  {key: "name_order", label: "Display name order", options: [["", "Use contact context"], ["given-family", "Given name first"], ["family-given", "Family name first"]]},
  {key: "phone_format", label: "Phone display format", options: [["international", "International with spacing"], ["e164", "Compact international (E.164)"]]},
  {key: "region_style", label: "US and Canadian state or province", options: [["abbreviated", "Abbreviate"], ["full", "Spell out"]]},
  {key: "street_style", label: "US and Canadian street suffix", options: [["abbreviated", "Abbreviate"], ["full", "Spell out"]]},
] as const;
const displayFields = [
  {key: "theme", label: "Color scheme", options: [["system", "System"], ["light", "Light"], ["dark", "Dark"]]},
  {key: "textSize", label: "Interface text size", options: [["standard", "Standard"], ["large", "Large"]]},
  {key: "contrast", label: "Interface contrast", options: [["standard", "Standard"], ["high", "High"]]},
  {key: "sidebar", label: "Sidebar", options: [["expanded", "Expanded"], ["compact", "Compact"]]},
  {key: "dateFormat", label: "Session and history dates", options: [["system", "System"], ["ymd", "YYYY-MM-DD"],
    ["mdy", "MM/DD/YYYY"], ["dmy", "DD/MM/YYYY"]]},
] as const;

const regionNames = new Intl.DisplayNames(["en"], {type: "region"});
function regionLabel(code: string) { return `${regionNames.of(code) ?? code} (${code})`; }

function stable(value: unknown) {
  return JSON.stringify(value, (_, item: unknown) => item && typeof item === "object" && !Array.isArray(item)
    ? Object.fromEntries(Object.entries(item).sort(([left], [right]) => left.localeCompare(right))) : item);
}

function OptionalFormats({value, setValue, session, standard, regions}: {
  value: Overrides; setValue: (value: Overrides) => void; session: boolean; standard: Profile; regions: string[];
}) {
  const [alternates, setAlternates] = useState(() => value.alternate_regions?.join(", ") ?? "");
  function setField(key: keyof Overrides, selection: string | string[] | null | undefined) {
    const next = {...value};
    if (selection === undefined) delete next[key];
    else Object.assign(next, {[key]: selection});
    setValue(next);
  }
  return <>
    <div className="field-grid">
      {formatFields.map(field => <label className="field" key={field.key}>{field.label}
        <select value={value[field.key] === undefined ? "inherit" : value[field.key] ?? ""} onChange={event =>
          setField(field.key, event.target.value === "inherit" ? undefined : event.target.value || null)}>
          {session && <option value="inherit">Inherit {field.options.find(([key]) => key === (standard[field.key] ?? ""))?.[1]}</option>}
          {field.options.map(([key, label]) => <option value={key} key={key}>{label}</option>)}
        </select></label>)}
      <label className="field">Default phone region
        <select value={value.phone_region === undefined ? "inherit" : value.phone_region ?? ""} onChange={event =>
          setField("phone_region", event.target.value === "inherit" ? undefined : event.target.value || null)}>
          {session && <option value="inherit">Inherit {standard.phone_region ? regionLabel(standard.phone_region) : "no default"}</option>}
          <option value="">No default region</option>
          {regions.map(code => <option key={code} value={code}>{regionLabel(code)}</option>)}
        </select></label>
      <label className="field">Fallback phone regions
        <input placeholder="GB, CA, US" value={alternates} disabled={session && value.alternate_regions === undefined}
          maxLength={32} onChange={event => {
            const text = event.target.value.toUpperCase();
            setAlternates(text);
            setField("alternate_regions", text.split(/[\s,]+/).filter(Boolean));
          }}/>
      </label>
    </div>
    {session && <label className="review-choice"><input type="checkbox" checked={value.alternate_regions === undefined}
      onChange={event => {
        setAlternates(event.target.checked ? "" : standard.alternate_regions.join(", "));
        setField("alternate_regions", event.target.checked ? undefined : standard.alternate_regions);
      }}/>Inherit fallback regions {standard.alternate_regions.length ? `(${standard.alternate_regions.join(", ")})` : "(none)"}</label>}
    <p className="small muted">Both phone formats keep the calling code and extension. Enter up to eight comma-separated fallback region codes.
      Contact evidence and dialing checks still apply. An evidenced fallback suggestion requires approval.</p>
  </>;
}

function RuleModes({rules, value, setValue, standard, session}: {
  rules: RuleSpec[]; value: Overrides; setValue: (value: Overrides) => void; standard: Profile; session: boolean;
}) {
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const categories = [...new Set(rules.map(rule => rule.category))];
  const matches = rules.filter(rule => (!category || rule.category === category) &&
    `${rule.id} ${rule.category}`.toLowerCase().includes(search.trim().toLowerCase()));
  function changeMode(id: string, mode: string) {
    const modes = {...value.modes};
    if (mode === "inherit") delete modes[id];
    else modes[id] = mode === "default" ? null : mode as Mode;
    setValue({...value, modes});
  }
  function changeCategory(ignore: boolean) {
    const modes = {...value.modes};
    for (const rule of rules.filter(item => item.category === category)) {
      if (!ignore) delete modes[rule.id];
      else if (rule.allowed.includes("I")) modes[rule.id] = "I";
    }
    setValue({...value, modes});
  }
  return <details className="settings-rules">
    <summary>Advanced cleanup rules</summary>
    <p className="small muted">An automatic candidate can qualify for bulk approval. Saved contacts change only after approval.
      Unavailable modes protect required review and preservation checks.</p>
    <div className="field-grid">
      <label className="field">Find rules<input type="search" value={search} onChange={event => setSearch(event.target.value)}
        placeholder="Rule ID or category"/></label>
      <label className="field">Rule category<select value={category} onChange={event => setCategory(event.target.value)}>
        <option value="">All categories</option>{categories.map(name => <option key={name}>{name}</option>)}
      </select></label>
    </div>
    {category && <div className="actions">
      <button className="secondary" onClick={() => changeCategory(true)}>Ignore optional rules in category</button>
      <button className="secondary" onClick={() => changeCategory(false)}>Reset category</button>
    </div>}
    <ul className="settings-rule-list">{matches.map(rule => {
      const mode = value.modes?.[rule.id];
      return <li key={rule.id}><label className="field">
        <span>{rule.id} <span className="muted">{rule.category}</span></span>
        <select aria-label={`${rule.id} mode`} value={mode === undefined ? "inherit" : mode ?? "default"}
          onChange={event => changeMode(rule.id, event.target.value)}>
          <option value="inherit">{session ? `Inherit ${modeLabel[standard.modes[rule.id] ?? rule.default]}`
            : `Default (${modeLabel[rule.default]})`}</option>
          {session && <option value="default">Built-in default ({modeLabel[rule.default]})</option>}
          {rule.allowed.map(option => <option key={option} value={option}>{modeLabel[option]}</option>)}
        </select>
      </label></li>;
    })}</ul>
    {!matches.length && <p>No rules match this search.</p>}
  </details>;
}

export function SettingsPanel({settings, active, save, saveSession, dirty, refresh}: {
  settings: Settings; active: Active | null; save: (changes: SettingsChange, apply?: Active) => Promise<void>;
  saveSession: (overrides: Overrides, adopt: boolean) => Promise<void>; dirty: (value: boolean) => void;
  refresh: () => Promise<void>;
}) {
  const [info, setInfo] = useState<SettingsInfo | null>(null);
  const [standard, setStandard] = useState<Profile>(settings.standard);
  const [overrides, setOverrides] = useState<Overrides>(active?.preferences.overrides ?? {});
  const [scope, setScope] = useState("standard");
  const [apply, setApply] = useState(false);
  const [adopt, setAdopt] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [formVersion, setFormVersion] = useState(0);
  const canAnalyze = !!active && !active.migrationOnly && !active.issues.some(issue => issue.blocking);
  const changed = stable(standard) !== stable(settings.standard) ||
    stable(overrides) !== stable(active?.preferences.overrides ?? {}) || adopt || apply;
  useEffect(() => {dirty(changed); return () => dirty(false);}, [dirty, changed]);
  useEffect(() => {
    const controller = new AbortController();
    api.settings(controller.signal).then(setInfo).catch(failure => {
      if (!controller.signal.aborted) setError(errorMessage(failure));
    });
    return () => controller.abort();
  }, []);

  async function run(operation: () => Promise<void>, success: string) {
    setError(""); setBusy(true); setMessage("");
    try {await operation(); setMessage(success);}
    catch (failure) {setError(errorMessage(failure));}
    finally {setBusy(false);}
  }

  function exportSettings() {
    const {standard, display, retentionDays, regionConfirmed} = settings;
    const data = {format: "contact-manager-preferences-v1", preferences: {standard, display, retentionDays, regionConfirmed}};
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], {type: "application/json"}));
    const link = document.createElement("a");
    link.href = url; link.download = "contact-manager-preferences.json"; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  const current = scope === "session" && canAnalyze;
  const inherited = current && !adopt ? active.preferences.standard : settings.standard;
  const local = new Intl.Locale(navigator.language).region;
  const regionalSuggestion = local && info?.regions.includes(local) ? local : undefined;
  return <>
    {error && <div className="notice error" role="alert">{error} <button className="plain" onClick={() => void refresh()}>Refresh settings</button></div>}
    {message && <p role="status" className="notice success">{message}</p>}
    <section className="panel import-panel" aria-label="Appearance and display"><h2>Appearance and display</h2>
      <div className="field-grid">{displayFields.map(field => <label className="field" key={field.key}>{field.label}
        <select value={settings.display[field.key]} disabled={busy} onChange={event => {
          const value = event.target.value;
          void run(() => save({display: {[field.key]: value}}), "Display preference saved.");
        }}>{field.options.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select>
      </label>)}</div>
      <button className="secondary" disabled={busy} onClick={() => void run(() => save({display: displayDefaults}),
        "Display defaults restored.")}>Restore display defaults</button>
    </section>
    <section className="panel import-panel" aria-label="Cleanup settings"><h2>Cleanup settings</h2>
      {!settings.regionConfirmed && regionalSuggestion && <div className="notice">
        <p>This device suggests {regionLabel(regionalSuggestion)} for local phone numbers.</p>
        <div className="actions">
          <button className="secondary" disabled={busy} onClick={() => {
            const next = {...settings.standard, phone_region: regionalSuggestion};
            void run(async () => {await save({standard: next, regionConfirmed: true});
              setStandard(previous => ({...previous, phone_region: regionalSuggestion}));}, "Default phone region saved.");
          }}>Use suggested region</button>
          <button className="plain" disabled={busy} onClick={() => void run(() => save({regionConfirmed: true}),
            "Current phone-region preference kept.")}>Keep current region</button>
        </div>
      </div>}
      <label className="field">Settings scope<select value={scope} onChange={event => setScope(event.target.value)} disabled={busy}>
        <option value="standard">Standard profile</option><option value="session" disabled={!canAnalyze}>Current session overrides</option>
      </select></label>
      <p className="small muted">{current ? "Session overrides use the Standard snapshot saved with this session."
        : "Standard settings apply to new sessions. Existing sessions keep their saved snapshot until you update it."}</p>
      {!info && !error && <p role="status">Loading supported cleanup settings…</p>}
      {info && <fieldset disabled={busy}>
        <OptionalFormats key={`${formVersion}:${scope}`} value={current ? overrides : standard}
          session={current} standard={inherited} regions={info.regions}
          setValue={current ? setOverrides : value => setStandard(value as Profile)}/>
        <RuleModes key={scope} rules={info.rules} value={current ? overrides : standard}
          session={current} standard={inherited} setValue={current ? setOverrides : value => setStandard(value as Profile)}/>
        {current ? <label className="review-choice"><input type="checkbox" checked={adopt}
          onChange={event => setAdopt(event.target.checked)}/>Use the latest Standard snapshot and retain these overrides</label>
          : canAnalyze && <label className="review-choice"><input type="checkbox" checked={apply}
            onChange={event => setApply(event.target.checked)}/>Apply Standard to the active session and rescan findings</label>}
        <div className="actions">
          <button className="primary" onClick={() => {
            if (current) void run(async () => {await saveSession(overrides, adopt); setAdopt(false);}, "Session settings saved and findings rescanned.");
            else void run(async () => {await save({standard, regionConfirmed: true}, apply ? active ?? undefined : undefined);
              setApply(false);}, apply ? "Standard profile saved and session findings rescanned." : "Standard profile saved.");
          }}>{current ? "Save session overrides" : "Save Standard profile"}</button>
          <button className="secondary" onClick={() => {
            if (current) setOverrides({}); else setStandard(defaults);
            setFormVersion(version => version + 1);
          }}>{current ? "Reset session overrides" : "Restore Standard defaults"}</button>
        </div>
      </fieldset>}
    </section>
    <section className="panel import-panel" aria-label="Portable preferences"><h2>Portable preferences</h2>
      <p>Transfer Standard settings, appearance and retention preferences between vaults. Session settings and contact data stay in their vault.</p>
      <button className="secondary" onClick={exportSettings}>Download preferences</button>
      <label className="field">Preferences file<input type="file" accept=".json,application/json" onChange={event => setFile(event.target.files?.[0] ?? null)}/></label>
      <button className="secondary" disabled={!file || busy || changed} onClick={() => {
        if (!file || !window.confirm("Replace application preferences with this file? Existing sessions keep their saved settings.")) return;
        void run(async () => {
          if (file.size > 65536) throw new Error("Choose a preferences JSON file up to 64 KiB.");
          const data = JSON.parse(await file.text());
          if (data?.format !== "contact-manager-preferences-v1" || !data.preferences ||
              typeof data.preferences !== "object" || Array.isArray(data.preferences)) throw new Error("Choose an exported Contact Manager preferences file.");
          await save(data.preferences);
          if (data.preferences.standard) setStandard({...defaults, ...data.preferences.standard});
          setFormVersion(version => version + 1);
          setFile(null);
        }, "Application preferences imported.");
      }}>Import preferences</button>
    </section>
  </>;
}
