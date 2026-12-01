import { useEffect, useState } from "react";
import { get, type SettingsData } from "../api";
import { go, useSession } from "../App";
import { BrandMark, Button, Icon, Skeleton, type IconName } from "../ui";
import { AddAccount, ModelForm } from "./Settings";
import { AccountRow } from "../connect";

const POINTS: { icon: IconName; title: string; text: string }[] = [
  { icon: "lock", title: "Every role is sealed", text: "Each account gets its own memory, drafts, approvals and audit log. Nothing crosses between roles unless you allow it." },
  { icon: "check", title: "Nothing is sent without you", text: "The assistant drafts. You approve. It starts in a local outbox, so you can try it safely." },
  { icon: "key", title: "Your keys stay on this computer", text: "Passwords and API keys go into your system keychain, never into a file." },
];

export default function WelcomePage() {
  const { session, refresh } = useSession();
  const [step, setStep] = useState(session.roles.length ? 3 : 0);
  const [settings, setSettings] = useState<SettingsData | null>(null);

  useEffect(() => {   // keep this page open while the first account is added
    if (!window.location.hash.startsWith("#/welcome")) window.location.replace("#/welcome");
  }, []);
  useEffect(() => {
    if (step === 3) get<SettingsData>("settings").then(setSettings).catch(() => {});
  }, [step]);

  return (
    <div className="welcome">
      <div className="welcome-card">
        <div className="welcome-brand"><BrandMark size={44} /><strong>Chief of Staff</strong></div>
        <div className="card">
          <div className="steps" aria-hidden="true">{[0, 1, 2, 3].map((i) => <span key={i} className={i <= step ? "on" : ""} />)}</div>
          {step === 0 && (
            <>
              <h1>One assistant for all your roles</h1>
              <p className="lead">Set up takes about two minutes. You can change everything later in Settings.</p>
              <div className="points">
                {POINTS.map((p) => (
                  <div key={p.title}>
                    <span className="ring"><Icon name={p.icon} size="sm" /></span>
                    <div><strong>{p.title}</strong><div className="muted">{p.text}</div></div>
                  </div>
                ))}
              </div>
              <div className="row end"><Button variant="primary" size="lg" onClick={() => setStep(1)}>Get started <Icon name="arrowRight" size="sm" /></Button></div>
            </>
          )}
          {step === 1 && (
            <>
              <h1>Add your first account</h1>
              <p className="lead">Work, a board seat or personal. Each account becomes its own role. You'll connect it after setup.</p>
              <AddAccount compact onDone={async () => { await refresh(); setStep(2); }} />
              {session.roles.length > 0 && <div className="row end" style={{ marginTop: 10 }}><Button variant="ghost" onClick={() => setStep(2)}>Next</Button></div>}
            </>
          )}
          {step === 2 && (
            <>
              <h1>Connect your account</h1>
              <p className="lead">Sign in once so new mail and your calendar can come in. Your provider's sign-in opens in your browser; this app never sees your password.</p>
              <div className="card accounts-card">
                {session.roles.flatMap((r) => (r.accounts ?? []).map((a) => (
                  <AccountRow key={`${r.id}-${a.address}`} roleId={r.id} account={a} onChanged={refresh} />
                )))}
              </div>
              <div className="row" style={{ marginTop: 16 }}>
                <Button variant="ghost" onClick={() => setStep(1)}>Add another account</Button>
                <span className="grow" />
                <Button variant="primary" onClick={() => setStep(3)}>
                  {session.roles.some((r) => (r.accounts ?? []).some((a) => a.status !== "connected")) ? "Skip for now" : "Continue"}
                </Button>
              </div>
            </>
          )}
          {step === 3 && (
            <>
              <h1>Choose your AI model</h1>
              <p className="lead">Optional. Without one, replies use fixed templates. Bring your own key from Anthropic, OpenAI, Gemini, or run a local model.</p>
              {settings ? <ModelForm data={settings} onDone={async () => { setSettings(await get<SettingsData>("settings")); await refresh(); }} /> : <Skeleton h={120} />}
              <div className="row end" style={{ marginTop: 16 }}>
                <Button variant="primary" size="lg" onClick={() => go("today")}>Open Chief of Staff <Icon name="arrowRight" size="sm" /></Button>
              </div>
            </>
          )}
        </div>
        <p className="meta" style={{ textAlign: "center", marginTop: 14 }}>Runs only on this computer.</p>
      </div>
    </div>
  );
}
