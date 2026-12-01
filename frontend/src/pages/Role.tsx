import { useCallback, useEffect, useMemo, useState } from "react";
import { act, get, type Catalog, type RoleApp, type RoleDetail } from "../api";
import { AccountRow, openSignIn } from "../connect";
import { go, useSession } from "../App";
import {
  Badge, Button, Empty, Field, Icon, Modal, Notice, Segmented, Skeleton, TagInput, ToggleRow, roleColor, useToast,
} from "../ui";

type Tab = "profile" | "routing" | "permissions" | "sharing" | "chat" | "apps" | "connection";
const TABS: { id: Tab; label: string }[] = [
  { id: "profile", label: "Profile" }, { id: "routing", label: "What belongs here" }, { id: "permissions", label: "Permissions" },
  { id: "sharing", label: "Sharing & inbox" }, { id: "chat", label: "Chat & tasks" }, { id: "apps", label: "Apps" },
  { id: "connection", label: "Checks & audit" },
];

interface Form {
  display_name: string; title: string; voice: string; signature: string; confidentiality: string;
  domains: string[]; contacts: string[]; keywords: string[]; priorities: string[]; leak_markers: string[];
  perms: Record<string, string>;
  share_calendar: boolean; share_tasks: boolean; in_combined_brief: boolean;
  archive_newsletter: boolean; archive_notification: boolean; followup_days: number;
  slack_workspace: string; slack_channels: string[]; slack_user_id: string; slack_token: string;
  teams: boolean; clickup_list_id: string; clickup_token: string;
}

function toForm(r: RoleDetail): Form {
  return {
    display_name: r.displayName, title: r.title, voice: r.voice, signature: r.signature, confidentiality: r.confidentiality,
    domains: r.domains, contacts: r.contacts, keywords: r.keywords, priorities: r.priorities, leak_markers: r.leakMarkers,
    perms: Object.fromEntries(r.permissions.map((p) => [p.key, p.value])),
    share_calendar: r.share.calendar, share_tasks: r.share.tasks, in_combined_brief: r.share.combined,
    archive_newsletter: r.triage.newsletter, archive_notification: r.triage.notification, followup_days: r.triage.followupDays,
    slack_workspace: r.slack.workspace, slack_channels: r.slack.channels, slack_user_id: r.slack.userId, slack_token: "",
    teams: r.teams, clickup_list_id: r.clickup.listId, clickup_token: "",
  };
}

function toFields(id: string, f: Form) {
  return {
    role: id, display_name: f.display_name, title: f.title, voice: f.voice, signature: f.signature, confidentiality: f.confidentiality,
    domains: f.domains, contacts: f.contacts, keywords: f.keywords, priorities: f.priorities, leak_markers: f.leak_markers,
    ...Object.fromEntries(Object.entries(f.perms).map(([k, v]) => [`perm:${k}`, v])),
    share_calendar: f.share_calendar, share_tasks: f.share_tasks, in_combined_brief: f.in_combined_brief,
    "archive:newsletter": f.archive_newsletter, "archive:notification": f.archive_notification, followup_days: String(f.followup_days),
    slack_workspace: f.slack_workspace, slack_channels: f.slack_channels, slack_user_id: f.slack_user_id, slack_token: f.slack_token,
    teams: f.teams, clickup_list_id: f.clickup_list_id, clickup_token: f.clickup_token,
  };
}

export default function RolePage({ id }: { id: string }) {
  const { refresh } = useSession();
  const toast = useToast();
  const [role, setRole] = useState<RoleDetail | null>(null);
  const [missing, setMissing] = useState(false);
  const [form, setForm] = useState<Form | null>(null);
  const [saved, setSaved] = useState<Form | null>(null);
  const [tab, setTab] = useState<Tab>("profile");
  const [saving, setSaving] = useState(false);
  const [removing, setRemoving] = useState(false);

  const dirty = useMemo(() => !!form && !!saved && JSON.stringify(form) !== JSON.stringify(saved), [form, saved]);

  const load = useCallback(async (resetForm: boolean) => {
    try {
      const r = await get<RoleDetail>(`role?id=${encodeURIComponent(id)}`);
      setRole(r);
      if (resetForm) {
        setForm(toForm(r));
        setSaved(toForm(r));
      }
    } catch {
      setMissing(true);
    }
  }, [id]);
  useEffect(() => {
    load(true);
  }, [load]);
  useEffect(() => {   // coming back from a browser sign-in: show the new status without losing edits
    const on = () => load(false);
    window.addEventListener("focus", on);
    return () => window.removeEventListener("focus", on);
  }, [load]);

  const set = <K extends keyof Form>(k: K, v: Form[K]) => setForm((f) => (f ? { ...f, [k]: v } : f));

  const save = async () => {
    if (!form) return;
    setSaving(true);
    try {
      const r = await act("/setup/role", toFields(id, form));
      toast(r.ok ? "ok" : "error", r.message);
      if (r.ok) {
        await load(true);
        await refresh();
      }
    } catch (e) {
      toast("error", (e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  /** Actions that change the role file outside the main form (apps, sign-ins, checks). */
  const run = async (action: string, fields: Record<string, string | boolean> = {}) => {
    try {
      const r = await act(action, { role: id, ...fields });
      toast(r.ok ? "ok" : "error", r.message);
      await load(!dirty);
      return r;
    } catch (e) {
      toast("error", (e as Error).message);
      return { ok: false, message: "" };
    }
  };

  if (missing) return <div className="page"><Empty icon="user" title="That role no longer exists" /></div>;
  if (!role || !form) {
    return <div className="page narrow stack" style={{ marginTop: 40 }}><Skeleton h={40} w={300} /><Skeleton /><Skeleton w="70%" /></div>;
  }

  return (
    <>
      <header className="topbar">
        <h1>Roles</h1>
        <div className="spacer" />
        <a className="btn ghost" href={role.audit.csv} download><Icon name="download" size="sm" />Audit log</a>
      </header>
      <div className="page narrow">
        <div className="role-head">
          <div className="avatar" style={{ background: roleColor(id) }}>{role.displayName.slice(0, 1).toUpperCase()}</div>
          <div className="grow">
            <h2>{role.displayName}</h2>
            <div className="row wrap" style={{ marginTop: 4 }}>
              <Badge tone={role.confidentiality === "board_confidential" ? "accent" : undefined}>
                {role.confidentiality === "board_confidential" && <Icon name="lock" size="sm" />}
                {role.confidentialityChoices[role.confidentiality]}
              </Badge>
              <span className="meta">{role.emails.join(", ") || "No email account"}</span>
            </div>
          </div>
        </div>

        {role.connections.length > 0 && (
          <div className="card accounts-card">
            {role.connections.map((a) => <AccountRow key={a.address} roleId={id} account={a} onChanged={() => { load(false); refresh(); }} />)}
          </div>
        )}

        <div className="tabs" role="tablist">
          {TABS.map((t) => (
            <button key={t.id} role="tab" aria-selected={tab === t.id} className={tab === t.id ? "on" : ""} onClick={() => setTab(t.id)}>{t.label}</button>
          ))}
        </div>

        {tab === "profile" && (
          <div className="card card-body">
            <div className="grid-2">
              <Field label="Name of this role" htmlFor="f-name"><input id="f-name" className="input" value={form.display_name} onChange={(e) => set("display_name", e.target.value)} /></Field>
              <Field label="Your title" htmlFor="f-title"><input id="f-title" className="input" value={form.title} onChange={(e) => set("title", e.target.value)} /></Field>
            </div>
            <div className="field" style={{ marginTop: 14 }}>
              <label htmlFor="f-voice">How you write</label>
              <input id="f-voice" className="input" value={form.voice} onChange={(e) => set("voice", e.target.value)} placeholder="direct, concise, warm" />
              <div className="hint">Drafts in this role follow this tone.</div>
            </div>
            <Field label="Signature" htmlFor="f-sig"><textarea id="f-sig" className="textarea" value={form.signature} onChange={(e) => set("signature", e.target.value)} /></Field>
            <div className="field" style={{ marginTop: 14 }}>
              <span className="label">Kind of role</span>
              <Segmented label="Kind of role" value={form.confidentiality} onChange={(v) => set("confidentiality", v)}
                options={Object.entries(role.confidentialityChoices).map(([value, label]) => ({ value, label }))} />
              <div className="hint">Board seats are confidential: their content is not sent to an outside AI model unless you allow it in Settings.</div>
            </div>
          </div>
        )}

        {tab === "routing" && (
          <div className="card card-body">
            <Field label="Email domains" hint="Mail from these domains is filed here. Press Enter after each." htmlFor="f-dom">
              <TagInput id="f-dom" value={form.domains} onChange={(v) => set("domains", v)} placeholder="acme.com" />
            </Field>
            <Field label="Key people" hint="Addresses that always belong here and are treated as important." htmlFor="f-con">
              <TagInput id="f-con" value={form.contacts} onChange={(v) => set("contacts", v)} placeholder="name@company.com" />
            </Field>
            <Field label="Keywords" hint="Project or product names that point to this role." htmlFor="f-kw">
              <TagInput id="f-kw" value={form.keywords} onChange={(v) => set("keywords", v)} placeholder="Project Atlas" />
            </Field>
            <Field label="What matters most" hint="For example investors, customers, hiring. Raises matching messages in the brief." htmlFor="f-pri">
              <TagInput id="f-pri" value={form.priorities} onChange={(v) => set("priorities", v)} placeholder="investors" />
            </Field>
            <Field label={<><Icon name="shield" size="sm" /> Names that must never appear in another role's messages</>}
              hint="Organisation names or document codes. A draft from another role containing one is blocked." htmlFor="f-leak">
              <TagInput id="f-leak" value={form.leak_markers} onChange={(v) => set("leak_markers", v)} placeholder="Acme AI" />
            </Field>
          </div>
        )}

        {tab === "permissions" && (
          <div className="card card-body">
            <p className="muted" style={{ marginBottom: 6 }}>What the assistant may do in this role. Anything flagged as suspicious always asks you, whatever is chosen here.</p>
            {role.permissions.map((p) => (
              <div className="perm-row" key={p.key}>
                <div className="grow">{p.label}</div>
                <Segmented label={p.label} value={form.perms[p.key]} onChange={(v) => set("perms", { ...form.perms, [p.key]: v })} options={[
                  { value: "approve", label: "Ask me" }, { value: "auto", label: "Automatic", tone: "auto" }, { value: "deny", label: "Never", tone: "deny" },
                ]} />
              </div>
            ))}
          </div>
        )}

        {tab === "sharing" && (
          <>
            <div className="card">
              <div className="card-head"><h3>What other roles may see</h3></div>
              <div className="card-body" style={{ paddingTop: 0, paddingBottom: 0 }}>
                <ToggleRow title="When I am busy" hint="Times only, never what the meeting is." checked={form.share_calendar} onChange={(v) => set("share_calendar", v)} />
                <ToggleRow title="Task titles" checked={form.share_tasks} onChange={(v) => set("share_tasks", v)} />
                <ToggleRow title="Include in the combined daily brief" checked={form.in_combined_brief} onChange={(v) => set("in_combined_brief", v)} />
              </div>
            </div>
            <div className="card">
              <div className="card-head"><h3>Inbox handling</h3></div>
              <div className="card-body" style={{ paddingTop: 0 }}>
                <ToggleRow title="Move newsletters out of the inbox" hint="After you approve the filing." checked={form.archive_newsletter} onChange={(v) => set("archive_newsletter", v)} />
                <ToggleRow title="Move automatic notifications out of the inbox" checked={form.archive_notification} onChange={(v) => set("archive_notification", v)} />
                <div className="field" style={{ marginTop: 8 }}>
                  <label htmlFor="f-fu">Remind me about unanswered emails after</label>
                  <div className="row">
                    <input id="f-fu" className="input" style={{ width: 90 }} type="number" min={1} max={60} value={form.followup_days}
                      onChange={(e) => set("followup_days", Math.max(1, Number(e.target.value) || 1))} />
                    <span className="muted">days</span>
                  </div>
                </div>
              </div>
            </div>
          </>
        )}

        {tab === "chat" && (
          <>
            <div className="card">
              <div className="card-head"><h3>Slack</h3>{role.slack.tokenSaved ? <Badge tone="ok">Token saved</Badge> : <Badge>No token</Badge>}</div>
              <div className="card-body">
                <div className="grid-2">
                  <Field label="Workspace name" hint="Leave empty if this role has no Slack." htmlFor="f-sw">
                    <input id="f-sw" className="input" value={form.slack_workspace} onChange={(e) => set("slack_workspace", e.target.value)} />
                  </Field>
                  <Field label="Your member ID" hint="Looks like U0123456789." htmlFor="f-su">
                    <input id="f-su" className="input" value={form.slack_user_id} onChange={(e) => set("slack_user_id", e.target.value)} />
                  </Field>
                </div>
                <div style={{ marginTop: 14 }}>
                  <Field label="Channel and DM IDs" hint="IDs look like C0123456789. Only these are read or posted to." htmlFor="f-sc">
                    <TagInput id="f-sc" value={form.slack_channels} onChange={(v) => set("slack_channels", v)} placeholder="C0123456789" />
                  </Field>
                  <Field label="Slack token" hint="Starts with xoxp-. Stored in your keychain. Leave empty to keep the saved one." htmlFor="f-st">
                    <input id="f-st" className="input" type="password" autoComplete="off" value={form.slack_token} onChange={(e) => set("slack_token", e.target.value)} />
                  </Field>
                </div>
              </div>
            </div>
            {role.hasMicrosoft && (
              <div className="card"><div className="card-body" style={{ paddingTop: 0, paddingBottom: 0 }}>
                <ToggleRow title="Read Microsoft Teams chats for this account" checked={form.teams} onChange={(v) => set("teams", v)} />
              </div></div>
            )}
            <div className="card">
              <div className="card-head"><h3>ClickUp tasks</h3>{role.clickup.tokenSaved ? <Badge tone="ok">Token saved</Badge> : <Badge>No token</Badge>}</div>
              <div className="card-body">
                <div className="grid-2">
                  <Field label="List ID" hint="Leave empty to keep tasks only in this app." htmlFor="f-cl">
                    <input id="f-cl" className="input" value={form.clickup_list_id} onChange={(e) => set("clickup_list_id", e.target.value)} />
                  </Field>
                  <Field label="ClickUp token" hint="Leave empty to keep the saved one." htmlFor="f-ct">
                    <input id="f-ct" className="input" type="password" autoComplete="off" value={form.clickup_token} onChange={(e) => set("clickup_token", e.target.value)} />
                  </Field>
                </div>
              </div>
            </div>
          </>
        )}

        {tab === "apps" && <AppsTab role={role} run={run} reload={() => load(false)} />}
        {tab === "connection" && <ConnectionTab role={role} run={run} reload={() => load(false)} onRemove={() => setRemoving(true)} />}

        {dirty && (
          <div className="savebar" role="region" aria-label="Unsaved changes">
            <span className="grow">You have unsaved changes</span>
            <Button variant="ghost" onClick={() => setForm(saved)}>Discard</Button>
            <Button variant="primary" busy={saving} onClick={save}>Save changes</Button>
          </div>
        )}
      </div>
      {removing && <RemoveModal role={role} onClose={() => setRemoving(false)} onDone={async () => { await refresh(); go("today"); }} />}
    </>
  );
}

// ------------------------------------------------------------------ apps
type Run = (action: string, fields?: Record<string, string | boolean>) => Promise<{ ok: boolean; message: string }>;

function AppsTab({ role, run, reload }: { role: RoleDetail; run: Run; reload: () => void }) {
  const [adding, setAdding] = useState(false);
  const toast = useToast();
  const connectApp = async (name: string) => {
    try {
      const session = await get<{ csrf: string }>("session");
      const res = await fetch("/api/connect", { method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-COS-CSRF": session.csrf }, body: JSON.stringify({ role: role.id, app: name }) });
      const r = await res.json();
      toast(r.ok ? "info" : "error", r.url ? "Finish signing in in your browser, then come back here." : r.message);
      reload();
      return r;
    } catch (e) {
      toast("error", (e as Error).message);
      return null;
    }
  };
  return (
    <>
      <div className="row" style={{ marginBottom: 12 }}>
        <p className="muted grow">Connect other apps to this role. New apps start with every tool blocked; you choose what each may do.</p>
        <Button variant="primary" icon="plus" onClick={() => setAdding(true)}>Connect an app</Button>
      </div>
      {role.apps.length === 0 ? (
        <div className="card"><Empty icon="plug" title="No apps yet">GitHub, Notion, Jira, Linear and others can be connected per role.</Empty></div>
      ) : role.apps.map((a) => <AppCard key={a.name} app={a} run={run} choices={role.toolChoices} connectApp={connectApp} />)}
      {adding && <AddAppModal onClose={() => setAdding(false)} run={run} />}
    </>
  );
}

function AppCard({ app, run, choices, connectApp }: { app: RoleApp; run: Run; choices: Record<string, string>; connectApp: (name: string) => Promise<{ url?: string } | null> }) {
  const [busy, setBusy] = useState("");
  const [picks, setPicks] = useState<Record<string, string>>({});
  useEffect(() => {
    setPicks(Object.fromEntries((app.tools ?? []).map((t) => [t.name, t.choice])));
  }, [app.tools]);
  const signIn = async () => {
    setBusy("signin");
    const r = await connectApp(app.name);
    setBusy("");
    if (r?.url) openSignIn(r.url);
  };
  const doRun = async (key: string, action: string, fields: Record<string, string | boolean> = {}) => {
    setBusy(key);
    await run(action, { app: app.name, ...fields });
    setBusy("");
  };
  return (
    <div className="app-card">
      <div className="row">
        <Icon name="plug" />
        <strong>{app.name}</strong>
        {app.hosted ? (app.signedIn ? <Badge tone="ok">Signed in</Badge> : <Badge tone="warn">Not signed in</Badge>) : <Badge>On this computer</Badge>}
        <span className="grow" />
        {app.hosted && <Button size="sm" variant={app.signedIn ? undefined : "primary"} busy={busy === "signin"} onClick={signIn}>{app.signedIn ? "Sign in again" : "Sign in"}</Button>}
        <Button size="sm" busy={busy === "tools"} onClick={() => doRun("tools", "/setup/app/tools")}>Find its tools</Button>
        <Button size="sm" variant="danger" busy={busy === "remove"} onClick={() => doRun("remove", "/setup/app/remove")}>Remove</Button>
      </div>
      <div className="meta mono ellipsis" style={{ marginTop: 6 }}>{app.where}</div>
      <div className="meta" style={{ marginTop: 2 }}>{app.readTools.length} tools may read · {app.writeTools.length} need your approval</div>
      {app.signInUrl && (
        <div style={{ marginTop: 10 }}>
          <Notice tone="info">
            <a href={app.signInUrl} target="_blank" rel="noreferrer noopener"><strong>Continue to sign in at {app.signInHost}</strong> <Icon name="external" size="sm" /></a>
            <div className="meta">You sign in on the provider's own page, in your browser. This app never sees your password. Come back here when done.</div>
          </Notice>
        </div>
      )}
      {app.tools && (
        <div style={{ marginTop: 12 }}>
          <div className="label" style={{ marginBottom: 4 }}>{app.tools.length} tools found. Choose what each may do.</div>
          {app.tools.map((t) => (
            <div className="tool-row" key={t.name}>
              <span className="mono grow ellipsis">{t.name}</span>
              <Segmented label={t.name} value={picks[t.name] ?? "blocked"} onChange={(v) => setPicks({ ...picks, [t.name]: v })}
                options={Object.entries(choices).map(([value, label]) => ({ value, label, tone: value === "blocked" ? "deny" : undefined }))} />
            </div>
          ))}
          <div className="row end" style={{ marginTop: 10 }}>
            <Button variant="primary" busy={busy === "choose"} onClick={() => doRun("choose", "/setup/app/choose",
              Object.fromEntries(Object.entries(picks).map(([k, v]) => [`tool:${k}`, v])))}>Save tool choices</Button>
          </div>
        </div>
      )}
    </div>
  );
}

function AddAppModal({ onClose, run }: { onClose: () => void; run: Run }) {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [kind, setKind] = useState<"hosted" | "local">("hosted");
  const [f, setF] = useState({ app_name: "", app_url: "", app_client_id: "", app_command: "", app_env: "", app_token: "" });
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    get<Catalog>("catalog").then(setCatalog).catch(() => setCatalog({ hosted: [], local: [] }));
  }, []);
  const upd = (k: keyof typeof f, v: string) => setF({ ...f, [k]: v });
  const submit = async () => {
    setBusy(true);
    const fields: Record<string, string> = kind === "hosted"
      ? { app_name: f.app_name, app_url: f.app_url, app_client_id: f.app_client_id }
      : { app_name: f.app_name, app_command: f.app_command, app_env: f.app_env, app_token: f.app_token };
    const r = await run("/setup/app", fields);
    setBusy(false);
    if (r.ok) onClose();
  };
  return (
    <Modal title="Connect an app" onClose={onClose} footer={<>
      <Button onClick={onClose}>Cancel</Button>
      <Button variant="primary" busy={busy} disabled={!f.app_name || (kind === "hosted" ? !f.app_url : !f.app_command)} onClick={submit}>Connect</Button>
    </>}>
      <Segmented label="Kind of app" value={kind} onChange={setKind} options={[
        { value: "hosted", label: "Hosted by the vendor" }, { value: "local", label: "Runs on this computer" },
      ]} />
      <div style={{ marginTop: 14 }}>
        {kind === "hosted" ? (
          <>
            {catalog && catalog.hosted.length > 0 && (
              <div className="field">
                <span className="label">Pick a known app, or fill in the address yourself</span>
                <div className="catalog">
                  {catalog.hosted.map((h) => (
                    <button key={h.name} type="button" className={f.app_name === h.name ? "on" : ""}
                      onClick={() => setF({ ...f, app_name: h.name, app_url: h.address })}>
                      <strong>{h.name}</strong>
                      <div className="meta">{h.summary}</div>
                      {!h.address && h.docs && <div className="meta">Address: see vendor docs</div>}
                    </button>
                  ))}
                </div>
              </div>
            )}
            <div className="grid-2" style={{ marginTop: 14 }}>
              <Field label="Short name" htmlFor="a-name"><input id="a-name" className="input" value={f.app_name} onChange={(e) => upd("app_name", e.target.value.toLowerCase())} placeholder="linear" /></Field>
              <Field label="Client ID (optional)" htmlFor="a-cid"><input id="a-cid" className="input" value={f.app_client_id} onChange={(e) => upd("app_client_id", e.target.value)} /></Field>
            </div>
            <div style={{ marginTop: 14 }}>
              <Field label="Server address" hint="Starts with https://. You'll sign in on the vendor's page next." htmlFor="a-url">
                <input id="a-url" className="input" value={f.app_url} onChange={(e) => upd("app_url", e.target.value)} placeholder="https://mcp.example.com/mcp" />
              </Field>
            </div>
          </>
        ) : (
          <>
            <Notice tone="warn">Only connect servers you trust: the command runs on this computer. Copy it from the app's own instructions and pin a version.</Notice>
            <div style={{ marginTop: 14 }}>
              <Field label="Short name" htmlFor="a-name2"><input id="a-name2" className="input" value={f.app_name} onChange={(e) => upd("app_name", e.target.value.toLowerCase())} placeholder="github" /></Field>
              <Field label="Command that starts its server" htmlFor="a-cmd">
                <input id="a-cmd" className="input mono" value={f.app_command} onChange={(e) => upd("app_command", e.target.value)} placeholder="npx -y @vendor/mcp-server@1.2.3" />
              </Field>
              <div className="grid-2" style={{ marginTop: 14 }}>
                <Field label="Token setting name" hint="For example GITHUB_TOKEN. Optional." htmlFor="a-env"><input id="a-env" className="input mono" value={f.app_env} onChange={(e) => upd("app_env", e.target.value)} /></Field>
                <Field label="Token" hint="Stored in your keychain." htmlFor="a-tok"><input id="a-tok" className="input" type="password" autoComplete="off" value={f.app_token} onChange={(e) => upd("app_token", e.target.value)} /></Field>
              </div>
            </div>
            {catalog && catalog.local.length > 0 && (
              <p className="meta" style={{ marginTop: 14 }}>Vetted options: {catalog.local.map((l) => l.name).join(", ")}. See each project's page for its command.</p>
            )}
          </>
        )}
      </div>
    </Modal>
  );
}

// ------------------------------------------------------------------ connection
function ConnectionTab({ role, run, reload, onRemove }: { role: RoleDetail; run: Run; reload: () => void; onRemove: () => void }) {
  const [busy, setBusy] = useState("");
  const [result, setResult] = useState("");
  useEffect(() => {   // follow a Microsoft sign-in while it runs
    if (!role.msJob || role.msJob.done) return;
    const t = setInterval(reload, 2000);
    return () => clearInterval(t);
  }, [role.msJob, reload]);
  const check = async () => {
    setBusy("check");
    const r = await run("/setup/check");
    setResult(r.message);
    setBusy("");
  };
  return (
    <>
      <div className="card">
        <div className="card-head"><h3>Check connection</h3></div>
        <div className="card-body">
          <p className="muted">Tries each of this role's accounts once. For a Google account, the first check opens a Google sign-in window: sign in with this role's account only.</p>
          <div className="row" style={{ marginTop: 12 }}>
            <Button variant="primary" busy={busy === "check"} onClick={check}>Check connection</Button>
            {role.hasMicrosoft && <Button busy={busy === "ms"} onClick={async () => { setBusy("ms"); await run("/setup/mslogin"); setBusy(""); }}>Sign in to Microsoft 365</Button>}
          </div>
          {result && (
            <div className="stack" style={{ marginTop: 12, gap: 6 }}>
              {result.split(" · ").map((line, i) => (
                <Notice key={i} tone={/connected$/.test(line) ? "ok" : "warn"}>{line}</Notice>
              ))}
            </div>
          )}
          {role.msJob && (
            <>
              <pre className="log">{role.msJob.lines.join("\n") || "Starting…"}</pre>
              {!role.msJob.done && <p className="meta" style={{ marginTop: 6 }}>Waiting for you to finish signing in…</p>}
            </>
          )}
        </div>
      </div>
      <div className="card">
        <div className="card-head"><h3>Audit log</h3></div>
        <div className="card-body row wrap">
          <p className="muted grow">Every proposal, decision and delivery in this role, in a tamper-evident chain.</p>
          <a className="btn" href={role.audit.csv} download><Icon name="download" size="sm" />CSV</a>
          <a className="btn" href={role.audit.json} download><Icon name="download" size="sm" />JSON</a>
        </div>
      </div>
      <div className="card">
        <div className="card-head"><h3>Remove this role</h3></div>
        <div className="card-body row">
          <p className="muted grow">Removes it from the app. Its messages and audit log are kept on disk.</p>
          <Button variant="danger" icon="trash" onClick={onRemove}>Remove role</Button>
        </div>
      </div>
    </>
  );
}

function RemoveModal({ role, onClose, onDone }: { role: RoleDetail; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const remove = async () => {
    setBusy(true);
    try {
      const r = await act("/setup/role/remove", { role: role.id, confirm: true });
      toast(r.ok ? "ok" : "error", r.message);
      if (r.ok) onDone();
    } catch (e) {
      toast("error", (e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title={`Remove ${role.displayName}?`} onClose={onClose} footer={<>
      <Button onClick={onClose}>Cancel</Button>
      <Button variant="solid-danger" busy={busy} onClick={remove}>Remove role</Button>
    </>}>
      <p>The role disappears from the app. Its messages, drafts and audit log stay on this computer, and you can add the account again later.</p>
    </Modal>
  );
}
