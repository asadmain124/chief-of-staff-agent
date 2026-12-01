import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { get, setCsrf, type Session } from "./api";
import { BrandMark, Button, Empty, Icon, RoleDot, setRoleOrder, ToastProvider, type IconName } from "./ui";
import TodayPage from "./pages/Today";
import ApprovalsPage from "./pages/Approvals";
import RolePage from "./pages/Role";
import SettingsPage from "./pages/Settings";
import WelcomePage from "./pages/Welcome";

// ------------------------------------------------------------------ session
interface SessionCtx {
  session: Session;
  refresh: () => Promise<void>;
}
const Ctx = createContext<SessionCtx>(null as unknown as SessionCtx);
export const useSession = () => useContext(Ctx);

// ------------------------------------------------------------------ routing (hash based: the engine serves one page)
export function useRoute(): string[] {
  const read = () => (window.location.hash.replace(/^#\/?/, "") || "today").split("/").map(decodeURIComponent);
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const on = () => setRoute(read());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return route;
}
export const go = (path: string) => {
  window.location.hash = `#/${path}`;
};

// ------------------------------------------------------------------ theme
export type Theme = "system" | "light" | "dark";
export function getTheme(): Theme {
  try {
    return (localStorage.getItem("cos-theme") as Theme) || "system";
  } catch {
    return "system";
  }
}
export function applyTheme(t: Theme) {
  if (t === "system") document.documentElement.removeAttribute("data-theme");
  else document.documentElement.setAttribute("data-theme", t);
  try {
    localStorage.setItem("cos-theme", t);
  } catch {
    /* private mode: the choice lasts for this window only */
  }
}

// ------------------------------------------------------------------ app
export default function App() {
  const [session, setSession] = useState<Session | null>(null);
  const [error, setError] = useState("");

  const refresh = useCallback(async () => {
    try {
      const s = await get<Session>("session");
      setCsrf(s.csrf);
      setRoleOrder(s.roles.map((r) => r.id));
      setSession(s);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  useEffect(() => {
    applyTheme(getTheme());
    const ua = navigator.userAgent;
    if (ua.includes("Electron") && ua.includes("Mac")) document.documentElement.classList.add("is-electron-mac");
    refresh();
    const timer = setInterval(refresh, 30000);
    window.addEventListener("focus", refresh);
    return () => {
      clearInterval(timer);
      window.removeEventListener("focus", refresh);
    };
  }, [refresh]);

  if (!session) {
    return (
      <div className="welcome">
        {error ? (
          <Empty icon="lock" title="Can't reach Chief of Staff">
            <p>{error}</p>
            <p style={{ marginTop: 12 }}><Button onClick={refresh} icon="refresh">Try again</Button></p>
          </Empty>
        ) : (
          <div className="row muted"><Icon name="refresh" className="spin" /> Loading…</div>
        )}
      </div>
    );
  }

  return (
    <ToastProvider>
      <Ctx.Provider value={{ session, refresh }}>
        <Routed />
      </Ctx.Provider>
    </ToastProvider>
  );
}

function Routed() {
  const { session } = useSession();
  const route = useRoute();
  const page = route[0];

  if ((session.roles.length === 0 && session.canSetup) || page === "welcome") {
    return <WelcomePage />;
  }
  let content;
  if (page === "approvals") content = <ApprovalsPage tab={route[1] === "filing" ? "filing" : "drafts"} />;
  else if (page === "roles" && route[1]) content = <RolePage key={route[1]} id={route[1]} />;
  else if (page === "settings") content = <SettingsPage section={route[1]} />;
  else content = <TodayPage />;

  return (
    <div className="shell">
      <Sidebar page={page} roleId={page === "roles" ? route[1] : ""} />
      <main className="main" id="main">{content}</main>
    </div>
  );
}

function NavItem({ icon, label, active, onClick, count, hot }: {
  icon: IconName; label: string; active: boolean; onClick: () => void; count?: number; hot?: boolean;
}) {
  return (
    <button className={`nav-item ${active ? "active" : ""}`} onClick={onClick} aria-current={active ? "page" : undefined}>
      <Icon name={icon} />
      <span className="grow">{label}</span>
      {!!count && <span className={`count ${hot ? "hot" : ""}`}>{count}</span>}
    </button>
  );
}

function Sidebar({ page, roleId }: { page: string; roleId: string }) {
  const { session } = useSession();
  const deliveryLabel = { local: "Local outbox only", drafts: "Saves to Drafts", send: "Sends on approval" }[session.delivery];
  return (
    <aside className="sidebar">
      <div className="brand"><BrandMark /> Chief of Staff</div>
      <nav className="nav" aria-label="Main">
        <NavItem icon="today" label="Today" active={page === "today" || page === ""} onClick={() => go("today")} />
        <NavItem icon="inbox" label="Approvals" active={page === "approvals"} onClick={() => go("approvals")}
          count={session.pending + session.review} hot={session.pending > 0} />
        <div className="nav-label">
          <span>Roles</span>
          <button className="btn ghost sm icon-only" style={{ height: 20, width: 20 }} aria-label="Add a role" title="Add an account"
            onClick={() => go("settings/accounts")}><Icon name="plus" size="sm" /></button>
        </div>
        {session.roles.map((r) => (
          <button key={r.id} className={`nav-item ${roleId === r.id ? "active" : ""}`} onClick={() => go(`roles/${r.id}`)}>
            <span style={{ width: 16, display: "grid", placeItems: "center" }}><RoleDot id={r.id} /></span>
            <span className="grow">{r.name}</span>
            {(r.accounts ?? []).some((a) => a.status !== "connected") && <span className="dot needs-connect" title="Not connected yet" />}
            {r.kind === "board_confidential" && <Icon name="lock" size="sm" className="faint" />}
            {!!r.pending && <span className="count">{r.pending}</span>}
          </button>
        ))}
      </nav>
      <div className="sidebar-foot">
        <NavItem icon="settings" label="Settings" active={page === "settings"} onClick={() => go("settings")} />
        <div className="status-line" title="What happens when you approve something. Change it in Settings.">
          <span className="dot" style={{ background: session.delivery === "send" ? "var(--warn)" : "var(--ok)" }} />
          {deliveryLabel}
        </div>
        <div className="status-line">
          <Icon name="cpu" size="sm" />
          {session.llmProvider === "none" ? "Template replies" : `Model: ${session.llmProvider}`}
        </div>
      </div>
    </aside>
  );
}
