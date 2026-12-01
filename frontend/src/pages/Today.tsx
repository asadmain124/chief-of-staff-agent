import { useCallback, useEffect, useMemo, useState } from "react";
import { act, get, type InboxItem, type Today } from "../api";
import { AccountRow } from "../connect";
import { go, useSession } from "../App";
import {
  Badge, Button, Empty, Field, Icon, Modal, Notice, RoleChip, RoleDot, Skeleton, flagLabel, greeting, longDate, relative, time, useToast,
} from "../ui";

type Tagged = InboxItem & { roleId: string; roleName: string };

export default function TodayPage() {
  const { session, refresh } = useSession();
  const toast = useToast();
  const [data, setData] = useState<Today | null>(null);
  const [filter, setFilter] = useState<string>("all");
  const [syncing, setSyncing] = useState(false);
  const [notesOpen, setNotesOpen] = useState(false);
  const [showFyi, setShowFyi] = useState(false);

  const load = useCallback(() => get<Today>("today").then(setData).catch((e) => toast("error", e.message)), [toast]);
  useEffect(() => {
    load();
  }, [load]);

  const sync = async () => {
    setSyncing(true);
    try {
      const r = await act("/sync");
      toast(r.ok ? "ok" : "error", r.message);
      await Promise.all([load(), refresh()]);
    } catch (e) {
      toast("error", (e as Error).message);
    } finally {
      setSyncing(false);
    }
  };

  const roles = useMemo(() => (data?.roles ?? []).filter((r) => filter === "all" || r.id === filter), [data, filter]);
  const tag = (pick: (r: Today["roles"][number]) => InboxItem[]) =>
    roles.flatMap((r) => pick(r).map((i) => ({ ...i, roleId: r.id, roleName: r.name }))).sort((a, b) => b.priority - a.priority);
  const needsReply = tag((r) => r.needsReplyItems);
  const invites = tag((r) => r.invites);
  const fyi = tag((r) => r.fyi);
  const tasks = roles.flatMap((r) => r.taskItems.map((t) => ({ t, roleId: r.id })));
  const waiting = roles.flatMap((r) => r.waiting.map((w) => ({ ...w, roleId: r.id })));
  const meetings = roles.flatMap((r) => r.meetings.map((m) => ({ ...m, roleId: r.id, roleName: r.name })));
  const events = roles.flatMap((r) => r.events.map((e) => ({ ...e, roleId: r.id }))).sort((a, b) => a.start.localeCompare(b.start));
  const quiet = roles.reduce((n, r) => n + r.quiet.newsletter + r.quiet.notification, 0);
  const pending = roles.reduce((n, r) => n + r.pending, 0);
  const review = roles.reduce((n, r) => n + r.review, 0);
  const syncErrors = Object.entries(data?.lastSync ?? {}).filter(([, s]) => s.errors.length);
  const unconnected = session.roles.flatMap((r) => (r.accounts ?? []).filter((a) => a.status !== "connected").map((a) => ({ ...a, roleId: r.id })));

  return (
    <>
      <header className="topbar">
        <h1>Today</h1>
        <span className="sub">{data ? longDate(data.date) : ""}</span>
        <div className="spacer" />
        <Button variant="ghost" icon="notes" onClick={() => setNotesOpen(true)}>Meeting notes</Button>
        <Button variant="ghost" icon="refresh" busy={syncing} onClick={sync}>{syncing ? "Checking…" : "Check for new"}</Button>
        {pending > 0 && <Button variant="primary" icon="inbox" onClick={() => go("approvals")}>Review {pending} {pending === 1 ? "draft" : "drafts"}</Button>}
      </header>
      <div className="page">
        <div className="hello">
          <p className="eyebrow">{greeting()}</p>
          <h2>{headline(pending, needsReply.length, data?.conflicts.length ?? 0)}</h2>
        </div>

        {unconnected.length > 0 && (
          <div className="card accounts-card" style={{ marginTop: 16 }}>
            <div className="card-head"><Icon name="plug" size="sm" /><h3>Connect to start receiving mail</h3></div>
            {unconnected.map((a) => <AccountRow key={`${a.roleId}-${a.address}`} roleId={a.roleId} account={a} onChanged={() => { refresh(); load(); }} />)}
          </div>
        )}

        {session.problem && <div style={{ marginTop: 16 }}><Notice tone="warn">{session.problem}</Notice></div>}
        {syncErrors.length > 0 && (
          <div style={{ marginTop: 16 }}>
            <Notice tone="warn">
              Last check had problems: {syncErrors.map(([rid, s]) => `${rid}: ${s.errors.join("; ")}`).join(" · ")}
            </Notice>
          </div>
        )}

        <div className="stats">
          <Stat n={needsReply.length} label="Need a reply" icon="mail" onClick={() => document.getElementById("needs-reply")?.scrollIntoView({ behavior: "smooth" })} />
          <Stat n={pending} label="Awaiting approval" icon="inbox" hot={pending > 0} onClick={() => go("approvals")} />
          <Stat n={review} label="Need filing" icon="folder" onClick={() => go("approvals/filing")} />
          <Stat n={tasks.length} label="Open tasks" icon="task" onClick={() => document.getElementById("tasks")?.scrollIntoView({ behavior: "smooth" })} />
        </div>

        {(data?.roles.length ?? 0) > 1 && (
          <div className="filters" role="toolbar" aria-label="Filter by role">
            <button className={`chip-btn ${filter === "all" ? "on" : ""}`} onClick={() => setFilter("all")}>All roles</button>
            {data!.roles.map((r) => (
              <button key={r.id} className={`chip-btn ${filter === r.id ? "on" : ""}`} onClick={() => setFilter(r.id)}>
                <RoleDot id={r.id} /> {r.name}
              </button>
            ))}
          </div>
        )}

        {!data ? (
          <div className="card card-body stack"><Skeleton /><Skeleton w="70%" /><Skeleton w="85%" /></div>
        ) : (
          <div className="today-grid">
            <div>
              <div className="card" id="needs-reply">
                <div className="card-head"><Icon name="mail" size="sm" /><h3>Needs a reply</h3><span className="meta">{needsReply.length}</span></div>
                {needsReply.length ? <ItemList items={needsReply} /> : <Empty icon="check" title="You're caught up">No messages need a reply.</Empty>}
              </div>
              {invites.length > 0 && (
                <div className="card">
                  <div className="card-head"><Icon name="calendar" size="sm" /><h3>Invitations</h3><span className="meta">{invites.length}</span></div>
                  <ItemList items={invites} />
                </div>
              )}
              <div className="card">
                <div className="card-head">
                  <Icon name="info" size="sm" /><h3>For information</h3>
                  <span className="meta">{fyi.length}{quiet ? ` · ${quiet} newsletters and notifications hidden` : ""}</span>
                  {fyi.length > 0 && (
                    <Button size="sm" variant="ghost" onClick={() => setShowFyi(!showFyi)}>{showFyi ? "Hide" : "Show"}</Button>
                  )}
                </div>
                {showFyi && fyi.length > 0 && <ItemList items={fyi} />}
              </div>
            </div>

            <div>
              <div className="card">
                <div className="card-head"><Icon name="clock" size="sm" /><h3>Schedule</h3></div>
                <div className="card-body">
                  {data.conflicts.length > 0 && (
                    <div className="timeline" style={{ marginBottom: 10 }}>
                      {data.conflicts.map((c, i) => (
                        <div className="slot conflict" key={i}>
                          <span className="time">{time(c.start)}–{time(c.end)}</span>
                          <span><strong>Clash:</strong> {c.labels.join(" and ")}</span>
                        </div>
                      ))}
                    </div>
                  )}
                  {events.length ? (
                    <div className="timeline">
                      {events.map((e, i) => (
                        <div className="slot" key={i}>
                          <span className="time">{time(e.start)}–{time(e.end)}</span>
                          <RoleDot id={e.roleId} /><span className="ellipsis">{e.title}</span>
                        </div>
                      ))}
                    </div>
                  ) : data.busy.length ? (
                    <div className="timeline">
                      {data.busy.map((b, i) => (
                        <div className="slot" key={i}><span className="time">{time(b.start)}–{time(b.end)}</span><span className="muted">Busy</span></div>
                      ))}
                    </div>
                  ) : (
                    <p className="muted">Nothing booked today.</p>
                  )}
                </div>
              </div>

              <div className="card" id="tasks">
                <div className="card-head"><Icon name="task" size="sm" /><h3>Open tasks</h3><span className="meta">{tasks.length}</span></div>
                <div className="card-body">
                  {tasks.length ? (
                    <ul className="mini-list">
                      {tasks.slice(0, 12).map((t, i) => <li key={i}><RoleDot id={t.roleId} /><span>{t.t}</span></li>)}
                      {tasks.length > 12 && <li className="muted">and {tasks.length - 12} more</li>}
                    </ul>
                  ) : <p className="muted">No open tasks.</p>}
                </div>
              </div>

              {waiting.length > 0 && (
                <div className="card">
                  <div className="card-head"><Icon name="send" size="sm" /><h3>Waiting on others</h3></div>
                  <div className="card-body">
                    <ul className="mini-list">
                      {waiting.map((w, i) => (
                        <li key={i}><RoleDot id={w.roleId} /><span><strong>{w.subject}</strong> <span className="meta">to {w.to.join(", ")} since {w.since}</span></span></li>
                      ))}
                    </ul>
                  </div>
                </div>
              )}

              {meetings.length > 0 && (
                <div className="card">
                  <div className="card-head"><Icon name="notes" size="sm" /><h3>Recent meetings</h3></div>
                  <div className="card-body stack">
                    {meetings.slice(0, 4).map((m, i) => (
                      <div key={i}>
                        <div className="row"><RoleDot id={m.roleId} /><strong className="grow ellipsis">{m.title}</strong><span className="meta">{m.date}</span></div>
                        <div className="meta">{m.actions.length} actions · {m.decisions.length} decisions{m.flags.length ? " · flagged" : ""}</div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
      {notesOpen && data && <NotesModal roles={data.roles} onClose={() => setNotesOpen(false)} onDone={() => { load(); refresh(); }} />}
    </>
  );
}

function headline(pending: number, replies: number, clashes: number): string {
  const parts: string[] = [];
  if (pending) parts.push(`${pending} ${pending === 1 ? "draft needs" : "drafts need"} your approval`);
  if (replies) parts.push(`${replies} ${replies === 1 ? "message needs" : "messages need"} a reply`);
  if (clashes) parts.push(`${clashes} calendar ${clashes === 1 ? "clash" : "clashes"}`);
  if (!parts.length) return "You're all caught up.";
  return parts.length === 1 ? `${parts[0]}.` : `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}.`;
}

function Stat({ n, label, icon, hot, onClick }: { n: number; label: string; icon: "mail" | "inbox" | "folder" | "task"; hot?: boolean; onClick: () => void }) {
  return (
    <button className={`stat ${hot ? "hot" : ""}`} onClick={onClick}>
      <div className="n">{n}</div>
      <div className="l"><Icon name={icon} size="sm" />{label}</div>
    </button>
  );
}

function ItemList({ items }: { items: Tagged[] }) {
  return (
    <div className="list">
      {items.map((i) => (
        <div className="list-item" key={`${i.roleId}-${i.id}`}>
          <span className={`prio ${i.priority >= 70 ? "high" : i.priority >= 40 ? "mid" : ""}`} title={`Priority ${i.priority}`} />
          <div className="grow">
            <div className="row">
              <span className="title grow ellipsis">{i.subject || "(no subject)"}</span>
              <span className="meta">{relative(i.receivedAt)}</span>
            </div>
            <div className="row" style={{ marginTop: 2 }}>
              <span className="meta ellipsis">{i.sender}</span>
              <span className="faint">·</span>
              <RoleChip id={i.roleId} name={i.roleName} />
            </div>
            {i.snippet && <div className="snippet">{i.snippet}</div>}
            {(i.reasons.length > 0 || i.flags.length > 0) && (
              <div className="row wrap" style={{ marginTop: 6 }}>
                {i.flags.map((f) => <Badge key={f} tone="warn"><Icon name="alert" size="sm" />{flagLabel(f)}</Badge>)}
                {i.reasons.map((r) => <Badge key={r}>{r}</Badge>)}
              </div>
            )}
          </div>
        </div>
      ))}
    </div>
  );
}

function NotesModal({ roles, onClose, onDone }: { roles: Today["roles"]; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const [role, setRole] = useState(roles[0]?.id ?? "");
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    setBusy(true);
    try {
      const r = await act("/notes", { role, title, text });
      toast(r.ok ? "ok" : "error", r.message);
      if (r.ok) {
        onDone();
        onClose();
      }
    } catch (e) {
      toast("error", (e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title="Add meeting notes" onClose={onClose} footer={<>
      <Button onClick={onClose}>Cancel</Button>
      <Button variant="primary" busy={busy} disabled={!title.trim() || !text.trim()} onClick={submit}>Turn into tasks</Button>
    </>}>
      <p className="muted" style={{ marginBottom: 14 }}>Paste notes or a transcript. Action items become tasks in the role you choose; decisions are recorded.</p>
      <div className="grid-2">
        <Field label="Role" htmlFor="n-role">
          <select id="n-role" className="select" value={role} onChange={(e) => setRole(e.target.value)}>
            {roles.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
          </select>
        </Field>
        <Field label="Meeting title" htmlFor="n-title">
          <input id="n-title" className="input" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Weekly ops sync" />
        </Field>
      </div>
      <div style={{ marginTop: 14 }}>
        <Field label="Notes or transcript" htmlFor="n-text" hint="Lines starting with “Action:” or “Decision:” are picked up most reliably.">
          <textarea id="n-text" className="textarea" style={{ minHeight: 180 }} value={text} onChange={(e) => setText(e.target.value)} />
        </Field>
      </div>
    </Modal>
  );
}
