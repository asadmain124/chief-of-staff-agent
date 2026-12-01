import { useCallback, useEffect, useState, type ReactNode } from "react";
import { act, get, type SettingsData } from "../api";
import { applyTheme, getTheme, go, useSession, type Theme } from "../App";
import { Badge, Button, Field, Icon, Notice, RoleDot, Segmented, Skeleton, Switch, useToast } from "../ui";
import { GoogleSetupDialog, StatusPill } from "../connect";

export default function SettingsPage({ section }: { section?: string }) {
  const { session, refresh } = useSession();
  const toast = useToast();
  const [data, setData] = useState<SettingsData | null>(null);
  const load = useCallback(() => get<SettingsData>("settings").then(setData).catch((e) => toast("error", e.message)), [toast]);
  useEffect(() => {
    load();
  }, [load]);
  useEffect(() => {
    if (section && data) document.getElementById(`s-${section}`)?.scrollIntoView({ behavior: "smooth" });
  }, [section, data]);

  const after = async () => {
    await load();
    await refresh();
  };

  return (
    <>
      <header className="topbar"><h1>Settings</h1><span className="sub">Everything stays on this computer. Keys go into your system keychain, never into a file.</span></header>
      <div className="page narrow">
        {!data ? <div className="stack"><Skeleton h={30} w={240} /><Skeleton /><Skeleton w="60%" /></div> : (
          <>
            {data.problem && <div style={{ marginBottom: 16 }}><Notice tone="warn">{data.problem}</Notice></div>}
            <Section id="accounts" title="Accounts and roles" text="Each account becomes a sealed role with its own memory, drafts, approvals and audit log.">
              <div className="card">
                {session.roles.map((r) => (
                  <div className="list-item" key={r.id} style={{ alignItems: "center", cursor: "pointer" }} onClick={() => go(`roles/${r.id}`)}>
                    <RoleDot id={r.id} />
                    <div className="grow"><div className="title">{r.name}</div><div className="meta">{r.emails.join(", ") || "No email account"} · {r.kindLabel}</div></div>
                    {(r.accounts ?? []).length > 0 && <StatusPill status={(r.accounts ?? []).every((a) => a.status === "connected") ? "connected" : "not_connected"} />}
                    <Icon name="chevron" size="sm" className="faint" />
                  </div>
                ))}
              </div>
              <AddAccount onDone={after} />
            </Section>
            <Section id="model" title="AI model" text="Bring your own provider. Your messages go to the provider you choose, under your own account with them. A local model keeps everything on this computer.">
              <ModelForm data={data} onDone={after} />
            </Section>
            <Section id="delivery" title="When you approve" text="Start with the local outbox while you try things out.">
              <DeliveryForm data={data} onDone={after} />
            </Section>
            <Section id="connections" title="Connections" text="Helper programs the connectors use, and the Google sign-in client shared by all your Google accounts.">
              <Connections data={data} onDone={after} />
            </Section>
            <Section id="appearance" title="Appearance" text="Follows your system unless you choose otherwise.">
              <ThemePicker />
            </Section>
            <Section id="about" title="About" text="">
              <div className="card card-body stack" style={{ gap: 6 }}>
                <div className="row"><span className="muted" style={{ width: 120 }}>Version</span><span>{data.version}</span></div>
                <div className="row"><span className="muted" style={{ width: 120 }}>Your files</span><span className="mono ellipsis grow">{data.home}</span></div>
                <div className="row"><span className="muted" style={{ width: 120 }}>Classic pages</span><a href="/">Open the previous interface</a></div>
              </div>
            </Section>
          </>
        )}
      </div>
    </>
  );
}

function Section({ id, title, text, children }: { id: string; title: string; text: string; children: ReactNode }) {
  return (
    <section className="settings-section" id={`s-${id}`}>
      <div><h3>{title}</h3>{text && <p>{text}</p>}</div>
      <div className="stack">{children}</div>
    </section>
  );
}

function useAction(onDone: () => Promise<void>) {
  const toast = useToast();
  const [busy, setBusy] = useState("");
  const run = async (key: string, action: string, fields: Record<string, string | boolean>) => {
    setBusy(key);
    try {
      const r = await act(action, fields);
      toast(r.ok ? "ok" : "error", r.message);
      if (r.ok) await onDone();
      return r.ok;
    } catch (e) {
      toast("error", (e as Error).message);
      return false;
    } finally {
      setBusy("");
    }
  };
  return { busy, run };
}

export function AddAccount({ onDone, compact }: { onDone: () => Promise<void>; compact?: boolean }) {
  const [f, setF] = useState({ address: "", provider: "google", kind: "work", name: "" });
  const { busy, run } = useAction(onDone);
  const valid = /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(f.address);
  return (
    <div className={compact ? "" : "card card-body"}>
      {!compact && <div className="label" style={{ marginBottom: 10 }}>Add an account</div>}
      <div className="grid-2">
        <Field label="Email address" htmlFor="acc-addr">
          <input id="acc-addr" className="input" type="email" value={f.address} onChange={(e) => setF({ ...f, address: e.target.value })} placeholder="you@company.com" />
        </Field>
        <Field label="Your name" hint="Used for the signature." htmlFor="acc-name">
          <input id="acc-name" className="input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
        </Field>
      </div>
      <div className="field" style={{ marginTop: 14 }}>
        <span className="label">Provider</span>
        <Segmented label="Provider" value={f.provider} onChange={(v) => setF({ ...f, provider: v })} options={[
          { value: "google", label: "Google" }, { value: "microsoft", label: "Microsoft 365" },
        ]} />
      </div>
      <div className="field" style={{ marginTop: 14 }}>
        <span className="label">This account is for</span>
        <Segmented label="Account kind" value={f.kind} onChange={(v) => setF({ ...f, kind: v })} options={[
          { value: "work", label: "Work" }, { value: "board", label: "A board seat (confidential)" }, { value: "personal", label: "Personal" },
        ]} />
      </div>
      <div className="row end" style={{ marginTop: 16 }}>
        <Button variant="primary" icon="plus" disabled={!valid} busy={busy === "add"} onClick={async () => {
          if (await run("add", "/setup/account", f)) setF({ address: "", provider: f.provider, kind: "work", name: f.name });
        }}>Add account</Button>
      </div>
    </div>
  );
}

export function ModelForm({ data, onDone }: { data: SettingsData; onDone: () => Promise<void> }) {
  const s = data.settings;
  const [provider, setProvider] = useState(s.llm_provider);
  const [model, setModel] = useState(s.llm_model);
  const [base, setBase] = useState(s.llm_base_url);
  const [key, setKey] = useState("");
  const [board, setBoard] = useState(!!s.llm_board_confidential);
  const { busy, run } = useAction(async () => { setKey(""); await onDone(); });
  const spec = data.providers.find((p) => p.id === provider) ?? data.providers[0];
  const submit = (mode: "save" | "test") => run(mode, "/setup/model", {
    llm_provider: provider, llm_model: model, llm_base_url: base, api_key: key, llm_board_confidential: board, do: mode,
  });
  return (
    <div className="card card-body">
      <Field label="Provider" htmlFor="m-prov">
        <select id="m-prov" className="select" value={provider} onChange={(e) => { setProvider(e.target.value); setModel(""); setBase(""); }}>
          {data.providers.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
        </select>
      </Field>
      {provider !== "none" && (
        <>
          <div className="grid-2" style={{ marginTop: 14 }}>
            <Field label="Model name" hint="As your provider writes it." htmlFor="m-model">
              <input id="m-model" className="input" value={model} onChange={(e) => setModel(e.target.value)} placeholder={spec.defaultModel || "model ID from your provider"} />
            </Field>
            <Field label="Service address" hint="Leave empty for the default." htmlFor="m-base">
              <input id="m-base" className="input" value={base} onChange={(e) => setBase(e.target.value)} placeholder={spec.defaultBaseUrl || "default"} />
            </Field>
          </div>
          {spec.needsKey && (
            <div style={{ marginTop: 14 }}>
              <Field label={<span className="row">API key {spec.keySaved ? <Badge tone="ok"><Icon name="check" size="sm" />Saved in keychain</Badge> : <Badge tone="warn">Not saved yet</Badge>}</span>}
                hint={spec.keySaved ? "Leave empty to keep the saved key." : "Stored in your system keychain. Never shown again."} htmlFor="m-key">
                <input id="m-key" className="input" type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} />
              </Field>
            </div>
          )}
          <div className="toggle-row" style={{ marginTop: 6 }}>
            <div className="grow">
              <div>Also send board-confidential roles to this provider</div>
              <div className="hint">Off: confidential roles get template replies. A local model is always allowed.</div>
            </div>
            <Switch checked={board} onChange={setBoard} label="Send board-confidential roles" />
          </div>
        </>
      )}
      <div className="row end" style={{ marginTop: 12 }}>
        {provider !== "none" && <Button busy={busy === "test"} disabled={!!busy} onClick={() => submit("test")}>Save and test</Button>}
        <Button variant="primary" busy={busy === "save"} disabled={!!busy} onClick={() => submit("save")}>Save</Button>
      </div>
    </div>
  );
}

function DeliveryForm({ data, onDone }: { data: SettingsData; onDone: () => Promise<void> }) {
  const [delivery, setDelivery] = useState(data.settings.delivery);
  const [minutes, setMinutes] = useState(data.settings.sync_minutes);
  const { busy, run } = useAction(onDone);
  const changed = delivery !== data.settings.delivery || minutes !== data.settings.sync_minutes;
  return (
    <div className="card card-body">
      <div className="radio-cards" role="radiogroup" aria-label="When you approve">
        {data.delivery.map((d) => (
          <label key={d.id} className={`radio-card ${delivery === d.id ? "on" : ""}`}>
            <input type="radio" name="delivery" checked={delivery === d.id} onChange={() => setDelivery(d.id)} />
            <div>
              <div style={{ fontWeight: 500 }}>{d.label}</div>
              {d.id === "send" && <div className="hint">Approved replies leave immediately. Use once you trust the drafts.</div>}
            </div>
          </label>
        ))}
      </div>
      <div className="field" style={{ marginTop: 16 }}>
        <label htmlFor="d-min">Check for new mail every</label>
        <div className="row">
          <input id="d-min" className="input" style={{ width: 90 }} type="number" min={1} max={1440} value={minutes} onChange={(e) => setMinutes(Number(e.target.value) || 1)} />
          <span className="muted">minutes</span>
        </div>
      </div>
      <div className="row end" style={{ marginTop: 12 }}>
        <Button variant="primary" disabled={!changed} busy={busy === "d"} onClick={() => run("d", "/setup/delivery", { delivery, sync_minutes: String(minutes) })}>Save</Button>
      </div>
    </div>
  );
}

function Connections({ data, onDone }: { data: SettingsData; onDone: () => Promise<void> }) {
  const [values, setValues] = useState<Record<string, string>>({});
  const [guide, setGuide] = useState(false);
  const { busy, run } = useAction(onDone);
  return (
    <>
      <div className="card card-body" style={{ paddingTop: 6, paddingBottom: 6 }}>
        {data.requirements.map((r) => (
          <div className="req" key={r.tool}>
            <span className="mono" style={{ width: 50 }}>{r.tool}</span>
            {r.found ? <Badge tone="ok"><Icon name="check" size="sm" />Found</Badge> : <Badge tone="warn">Not installed</Badge>}
            <span className="meta grow">Needed for {r.needed_for}</span>
          </div>
        ))}
      </div>
      <div className="card card-body">
        <div className="row" style={{ marginBottom: 12 }}>
          <div className="grow">
            <strong>Google sign-in</strong>
            <div className="meta">
              {data.googleClient === "built-in" ? "Included with this app. Connect Google accounts from each role with one click."
                : data.googleClient ? "Using your own Google sign-in client." : "Not set up yet. Needed once before connecting a Google account."}
            </div>
          </div>
          {data.googleClient ? <Badge tone="ok"><Icon name="check" size="sm" />Ready</Badge> : <Button variant="primary" onClick={() => setGuide(true)}>Set up</Button>}
        </div>
        {guide && <GoogleSetupDialog onClose={() => setGuide(false)} onSaved={async () => { setGuide(false); await onDone(); }} />}
        <p className="meta" style={{ marginBottom: 12 }}>Advanced: replace the Google sign-in client with your own.</p>
        {data.connectorSecrets.map((s) => (
          <div className="field" key={s.name}>
            <label htmlFor={`sec-${s.name}`} className="row">{s.label} {s.saved ? <Badge tone="ok">Saved</Badge> : <Badge>Missing</Badge>}</label>
            <div className="row">
              <input id={`sec-${s.name}`} className="input grow" type="password" autoComplete="off" placeholder={s.saved ? "••••••••  (saved)" : ""}
                value={values[s.name] ?? ""} onChange={(e) => setValues({ ...values, [s.name]: e.target.value })} />
              <Button disabled={!values[s.name]} busy={busy === s.name} onClick={async () => {
                if (await run(s.name, "/setup/secret", { name: s.name, value: values[s.name] })) setValues({ ...values, [s.name]: "" });
              }}>Save</Button>
            </div>
          </div>
        ))}
      </div>
    </>
  );
}

function ThemePicker() {
  const [theme, setTheme] = useState<Theme>(getTheme());
  return (
    <div className="card card-body row">
      <Icon name="moon" />
      <span className="grow">Theme</span>
      <Segmented label="Theme" value={theme} onChange={(t) => { setTheme(t); applyTheme(t); }} options={[
        { value: "system", label: "System" }, { value: "light", label: "Light" }, { value: "dark", label: "Dark" },
      ]} />
    </div>
  );
}
