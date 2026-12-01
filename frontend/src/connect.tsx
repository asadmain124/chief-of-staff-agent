// One-click account connection: a button, the provider's sign-in in a browser popup, and live progress here.
import { useCallback, useEffect, useRef, useState } from "react";
import { act, ApiError, type AccountStatus } from "./api";
import { Badge, BrandMark, Button, Field, Icon, Modal, Notice, useToast } from "./ui";

const PROVIDER = { google: "Google", microsoft: "Microsoft 365" } as Record<string, string>;
export const providerName = (p: string) => PROVIDER[p] ?? p;

async function post<T>(path: string, body: unknown): Promise<T> {
  const session = await (await fetch("/api/session", { credentials: "same-origin" })).json();
  const res = await fetch(path, {
    method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-COS-CSRF": session.csrf },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(res.status, data.error || data.message || `Request failed (${res.status})`);
  return data as T;
}

interface ConnectReply { ok: boolean; message: string; url?: string; waiting?: boolean; needsSetup?: string }

/** Opens the provider's sign-in as a small window. In the desktop app it opens in the default browser,
 *  which is what Google requires and keeps the user's password manager and passkeys available. */
export function openSignIn(url: string) {
  const w = 520, h = 680;
  const left = Math.max(0, window.screenX + (window.outerWidth - w) / 2);
  const top = Math.max(0, window.screenY + (window.outerHeight - h) / 2);
  window.open(url, "cos-sign-in", `popup,width=${w},height=${h},left=${left},top=${top}`);
}

export function StatusPill({ status }: { status: AccountStatus["status"] }) {
  if (status === "connected") return <Badge tone="ok"><Icon name="check" size="sm" />Connected</Badge>;
  if (status === "working") return <Badge tone="accent"><Icon name="refresh" size="sm" className="spin" />Connecting</Badge>;
  if (status === "needs_more_access") return <Badge tone="warn"><Icon name="alert" size="sm" />Needs more access</Badge>;
  return <Badge>Not connected</Badge>;
}

/** A row per account: who it is, whether it is connected, and the one button that fixes it. */
export function AccountRow({ roleId, account, onChanged }: { roleId: string; account: AccountStatus; onChanged: () => void }) {
  const [open, setOpen] = useState(false);
  const connected = account.status === "connected";
  return (
    <div className="account-row">
      <ProviderMark provider={account.provider} />
      <div className="grow">
        <div className="title ellipsis">{account.address}</div>
        <div className="meta">{providerName(account.provider)}{account.detail && !connected ? ` · ${account.detail}` : ""}</div>
      </div>
      <StatusPill status={account.status} />
      {connected
        ? <Button size="sm" variant="ghost" onClick={() => setOpen(true)}>Reconnect</Button>
        : <Button size="sm" variant="primary" onClick={() => setOpen(true)}>Connect</Button>}
      {open && <ConnectDialog roleId={roleId} account={account} onClose={() => setOpen(false)} onDone={onChanged} />}
    </div>
  );
}

export function ProviderMark({ provider }: { provider: string }) {
  return (
    <span className={`provider-mark ${provider}`} aria-hidden="true">
      {provider === "microsoft" ? (
        <svg viewBox="0 0 20 20" width="18" height="18">
          <rect x="1" y="1" width="8.5" height="8.5" fill="#f25022" /><rect x="10.5" y="1" width="8.5" height="8.5" fill="#7fba00" />
          <rect x="1" y="10.5" width="8.5" height="8.5" fill="#00a4ef" /><rect x="10.5" y="10.5" width="8.5" height="8.5" fill="#ffb900" />
        </svg>
      ) : <span className="g">G</span>}
    </span>
  );
}

type Phase = "starting" | "waiting" | "done" | "error" | "setup";

export function ConnectDialog({ roleId, account, onClose, onDone }: {
  roleId: string; account: Pick<AccountStatus, "address" | "provider">; onClose: () => void; onDone: () => void;
}) {
  const toast = useToast();
  const [phase, setPhase] = useState<Phase>("starting");
  const [message, setMessage] = useState("");
  const [url, setUrl] = useState("");
  const startedAt = useRef(Date.now());
  const name = providerName(account.provider);

  const start = useCallback(async () => {
    setPhase("starting");
    setMessage("");
    startedAt.current = Date.now();
    try {
      const r = await post<ConnectReply>("/api/connect", { role: roleId, address: account.address });
      if (r.needsSetup) return setPhase("setup");
      if (!r.ok) {
        setMessage(r.message);
        return setPhase("error");
      }
      if (r.url) {
        setUrl(r.url);
        openSignIn(r.url);
      }
      setPhase("waiting");
    } catch (e) {
      setMessage((e as Error).message);
      setPhase("error");
    }
  }, [roleId, account.address]);

  useEffect(() => {
    start();
  }, [start]);

  // Watch for the sign-in to land. The browser tab tells the user they can close it; this window updates itself.
  useEffect(() => {
    if (phase !== "waiting") return;
    let stop = false;
    const tick = async () => {
      try {
        const res = await fetch(`/api/connections?id=${encodeURIComponent(roleId)}`, { credentials: "same-origin" });
        const data = await res.json();
        const me = (data.accounts as AccountStatus[]).find((a) => a.address === account.address.toLowerCase());
        if (stop || !me) return;
        if (me.status === "connected" && (me.connectedAt ?? 0) * 1000 >= startedAt.current - 2000) {
          setPhase("done");
          toast("ok", `${account.address} is connected.`);
          onDone();
          setTimeout(onClose, 1400);
          window.focus();
        } else if (account.provider === "microsoft" && me.status !== "working" && me.detail) {
          setMessage(me.detail);
          setPhase("error");
        } else if (Date.now() - startedAt.current > 10 * 60_000) {
          setMessage("The sign-in took too long. Please try again.");
          setPhase("error");
        }
      } catch {
        /* engine busy for a moment: keep waiting */
      }
    };
    const t = setInterval(tick, 1500);
    return () => {
      stop = true;
      clearInterval(t);
    };
  }, [phase, roleId, account, toast, onDone, onClose]);

  if (phase === "setup") return <GoogleSetupDialog onClose={onClose} onSaved={start} />;

  return (
    <Modal title={`Connect ${name}`} onClose={onClose}>
      <div className="connect">
        <div className="connect-visual">
          <ProviderMark provider={account.provider} />
          <span className="connect-line" data-state={phase} />
          <BrandMark size={44} />
        </div>
        {phase === "starting" && <><h3>Preparing a secure sign-in…</h3><p className="muted">{account.address}</p></>}
        {phase === "waiting" && (
          <>
            <h3>Finish signing in with {name}</h3>
            <p className="muted">
              A {name} sign-in window opened in your browser. Choose <strong>{account.address}</strong> and allow access.
              This window updates by itself when you're done.
            </p>
            <div className="connect-wait"><Icon name="refresh" className="spin" size="sm" /> Waiting for {name}…</div>
            {url && <Button variant="ghost" size="sm" icon="external" onClick={() => openSignIn(url)}>Open the sign-in window again</Button>}
          </>
        )}
        {phase === "done" && (
          <>
            <div className="connect-done"><Icon name="check" size="lg" /></div>
            <h3>Connected</h3>
            <p className="muted">{account.address} is ready.</p>
          </>
        )}
        {phase === "error" && (
          <>
            <Notice tone="danger">{message || "The sign-in did not finish."}</Notice>
            <div className="row end" style={{ marginTop: 14 }}>
              <Button onClick={onClose}>Close</Button>
              <Button variant="primary" onClick={start}>Try again</Button>
            </div>
          </>
        )}
        {(phase === "starting" || phase === "waiting") && (
          <p className="meta connect-fine">Chief of Staff never sees your password. The access you grant is saved on this computer, for this role only.</p>
        )}
      </div>
    </Modal>
  );
}

const CONSOLE = "https://console.cloud.google.com";
const STEPS: { title: string; text: string; link: string; cta: string }[] = [
  { title: "Create a project", text: "Any name works, for example “Chief of Staff”.", link: `${CONSOLE}/projectcreate`, cta: "Create project" },
  { title: "Turn on Gmail and Calendar", text: "Press Enable on each page.", link: `${CONSOLE}/apis/library/gmail.googleapis.com`, cta: "Gmail API" },
  { title: "Set up the consent screen", text: "Choose External, fill in the app name and your email, then add yourself as a test user.", link: `${CONSOLE}/auth/overview`, cta: "Consent screen" },
  { title: "Create a Desktop client", text: "Application type: Desktop app. Copy the Client ID and Client secret it shows.", link: `${CONSOLE}/auth/clients/create`, cta: "Create client" },
];

/** Only shown when this copy of the app has no built-in Google client. Once per computer. */
export function GoogleSetupDialog({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const toast = useToast();
  const [id, setId] = useState("");
  const [secret, setSecret] = useState("");
  const [busy, setBusy] = useState(false);
  const valid = /\.apps\.googleusercontent\.com$/.test(id.trim()) && secret.trim().length > 8;
  const save = async () => {
    setBusy(true);
    try {
      for (const [name, value] of [["google-oauth-client-id", id.trim()], ["google-oauth-client-secret", secret.trim()]]) {
        const r = await act("/setup/secret", { name, value });
        if (!r.ok) throw new Error(r.message);
      }
      toast("ok", "Saved. Opening Google sign-in…");
      onSaved();
    } catch (e) {
      toast("error", (e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title="Set up Google sign-in (one time)" onClose={onClose} footer={<>
      <Button onClick={onClose}>Later</Button>
      <Button variant="primary" disabled={!valid} busy={busy} onClick={save}>Save and connect</Button>
    </>}>
      <p className="muted" style={{ marginBottom: 14 }}>
        Google asks every app to have its own sign-in client. This copy of the app doesn't include one, so create a free one in your
        Google account. It takes about three minutes and serves all your Google accounts.
      </p>
      <ol className="setup-steps">
        {STEPS.map((s, i) => (
          <li key={s.title}>
            <span className="num">{i + 1}</span>
            <div className="grow"><strong>{s.title}</strong><div className="meta">{s.text}</div>
              {i === 1 && <div className="meta"><a href={`${CONSOLE}/apis/library/calendar-json.googleapis.com`} target="_blank" rel="noreferrer">Also: Google Calendar API</a></div>}
            </div>
            <a className="btn sm" href={s.link} target="_blank" rel="noreferrer"><Icon name="external" size="sm" />{s.cta}</a>
          </li>
        ))}
      </ol>
      <div className="grid-2" style={{ marginTop: 16 }}>
        <Field label="Client ID" htmlFor="g-id"><input id="g-id" className="input mono" value={id} onChange={(e) => setId(e.target.value)} placeholder="….apps.googleusercontent.com" /></Field>
        <Field label="Client secret" htmlFor="g-secret"><input id="g-secret" className="input" type="password" autoComplete="off" value={secret} onChange={(e) => setSecret(e.target.value)} /></Field>
      </div>
      <p className="meta" style={{ marginTop: 10 }}>Both are saved in your system keychain.</p>
    </Modal>
  );
}
