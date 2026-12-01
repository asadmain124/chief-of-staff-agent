import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { act, get, type Approvals, type Proposal, type ReviewEntry } from "../api";
import { go, useSession } from "../App";
import {
  ACTION_LABELS, Badge, Button, Empty, Icon, Notice, RoleChip, RoleDot, Segmented, Skeleton, flagLabel, relative, time, useToast,
} from "../ui";

const DELIVERY_NOTE: Record<string, string> = {
  local: "Approving puts it in this computer's local outbox. Nothing is sent.",
  drafts: "Approving saves it to the account's Drafts folder. You send it yourself.",
  send: "Approving sends it now.",
};

export default function ApprovalsPage({ tab }: { tab: "drafts" | "filing" }) {
  const { session, refresh } = useSession();
  const toast = useToast();
  const [data, setData] = useState<Approvals | null>(null);
  const [roleFilter, setRoleFilter] = useState("all");
  const [selected, setSelected] = useState<string>("");

  const load = useCallback(async () => {
    try {
      const d = await get<Approvals>("approvals");
      setData(d);
      return d;
    } catch (e) {
      toast("error", (e as Error).message);
      return null;
    }
  }, [toast]);
  useEffect(() => {
    load();
  }, [load]);

  const items = useMemo(() => (data?.items ?? []).filter((i) => roleFilter === "all" || i.roleId === roleFilter), [data, roleFilter]);
  const review = useMemo(() => (data?.review ?? []).filter((i) => roleFilter === "all" || i.roleId === roleFilter), [data, roleFilter]);
  const current = items.find((i) => i.id === selected) ?? items[0];

  // After a decision, stay at the same position in the list.
  const afterDecision = async (index: number) => {
    const d = await load();
    await refresh();
    const left = (d?.items ?? []).filter((i) => roleFilter === "all" || i.roleId === roleFilter);
    setSelected(left[Math.min(index, left.length - 1)]?.id ?? "");
  };

  const move = useCallback((delta: number) => {
    if (!items.length) return;
    const at = Math.max(0, items.findIndex((i) => i.id === current?.id));
    const next = items[Math.min(items.length - 1, Math.max(0, at + delta))];
    setSelected(next.id);
    document.getElementById(`q-${next.id}`)?.scrollIntoView({ block: "nearest" });
  }, [items, current]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const typing = (e.target as HTMLElement)?.matches?.("input, textarea, select");
      if (typing || e.metaKey || e.ctrlKey || e.altKey || tab !== "drafts") return;
      if (e.key === "j" || e.key === "ArrowDown") { e.preventDefault(); move(1); }
      if (e.key === "k" || e.key === "ArrowUp") { e.preventDefault(); move(-1); }
      if (e.key === "e") { e.preventDefault(); document.getElementById("draft-editor")?.focus(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [move, tab]);

  const roles = session.roles;
  return (
    <>
      <header className="topbar">
        <h1>Approvals</h1>
        <span className="sub">Nothing leaves any account until you approve it here.</span>
        <div className="spacer" />
        <Button icon="refresh" variant="ghost" onClick={() => { load(); refresh(); }}>Refresh</Button>
      </header>
      <div className="page full">
        <div className="split">
          <section className="split-list" aria-label="Queue">
            <div className="toolbar">
              <Segmented label="Queue" value={tab} onChange={(v) => go(v === "filing" ? "approvals/filing" : "approvals")} options={[
                { value: "drafts", label: `To approve · ${data?.items.length ?? 0}` },
                { value: "filing", label: `To file · ${data?.review.length ?? 0}` },
              ]} />
              {roles.length > 1 && (
                <select className="select" aria-label="Filter by role" value={roleFilter} onChange={(e) => setRoleFilter(e.target.value)}>
                  <option value="all">All roles</option>
                  {roles.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
                </select>
              )}
            </div>
            <div className="scroll" role="listbox" aria-label={tab === "drafts" ? "Drafts waiting for approval" : "Messages to file"}>
              {!data ? (
                <div className="card-body stack"><Skeleton /><Skeleton w="80%" /><Skeleton w="60%" /></div>
              ) : tab === "drafts" ? (
                items.length ? items.map((p) => (
                  <div key={p.id} id={`q-${p.id}`} role="option" aria-selected={current?.id === p.id}
                    className={`qrow ${current?.id === p.id ? "sel" : ""}`} onClick={() => setSelected(p.id)}>
                    <div style={{ paddingTop: 6 }}><RoleDot id={p.roleId} /></div>
                    <div className="grow">
                      <div className="row">
                        <span className="subject grow ellipsis">{subjectOf(p)}</span>
                        {(p.flags.length > 0) && <Icon name="alert" size="sm" className="warn-icon" />}
                      </div>
                      <div className="line2 ellipsis">{ACTION_LABELS[p.action] ?? p.action} · {recipients(p) || p.roleName}</div>
                    </div>
                  </div>
                )) : <Empty icon="check" title="All clear">No drafts are waiting for approval.</Empty>
              ) : (
                review.length ? review.map((r) => <FilingRow key={`${r.roleId}-${r.item.id}`} entry={r} onDone={async () => { await load(); await refresh(); }} />)
                  : <Empty icon="folder" title="Nothing to file">Every message has been sorted into a role.</Empty>
              )}
            </div>
          </section>

          <section className="detail" aria-label="Detail">
            {tab === "filing" ? (
              <div className="detail-inner">
                <Empty icon="folder" title="Messages the assistant wasn't sure about">
                  <p>Each one matched more than one role, or none clearly. Keep it in the role it belongs to;</p>
                  <p>key people, domains and keywords on the role's page make this rarer.</p>
                </Empty>
              </div>
            ) : current ? (
              <ProposalDetail key={current.id} p={current} delivery={session.delivery}
                onDecided={() => afterDecision(items.findIndex((i) => i.id === current.id))} />
            ) : data ? (
              <div className="detail-inner"><Empty icon="inbox" title="Nothing selected">Drafts you need to approve show up here.</Empty></div>
            ) : null}
          </section>
        </div>
      </div>
    </>
  );
}

function subjectOf(p: Proposal): string {
  const pl = p.payload;
  return pl.subject || pl.title || (pl.text ? String(pl.text).slice(0, 80) : "") || ACTION_LABELS[p.action] || p.action;
}
function recipients(p: Proposal): string {
  const to = p.payload.to;
  return Array.isArray(to) ? to.join(", ") : p.payload.channel || "";
}

function FilingRow({ entry, onDone }: { entry: ReviewEntry; onDone: () => Promise<void> }) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const keep = async () => {
    setBusy(true);
    try {
      const r = await act("/review", { role: entry.roleId, item: entry.item.id });
      toast(r.ok ? "ok" : "error", r.ok ? `Kept in ${entry.roleName}.` : r.message);
      await onDone();
    } catch (e) {
      toast("error", (e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="qrow" style={{ cursor: "default" }}>
      <div className="grow">
        <div className="subject ellipsis">{entry.item.subject || "(no subject)"}</div>
        <div className="line2 ellipsis">{entry.item.sender} · {relative(entry.item.receivedAt)}</div>
        <div className="line2">{entry.reason} · {Math.round(entry.confidence * 100)}% sure</div>
        <div className="row" style={{ marginTop: 8 }}>
          <Button size="sm" variant="primary" busy={busy} onClick={keep}>Keep in {entry.roleName}</Button>
        </div>
      </div>
    </div>
  );
}

function ProposalDetail({ p, delivery, onDecided }: { p: Proposal; delivery: string; onDecided: () => void }) {
  const toast = useToast();
  const original = p.editKey ? String(p.payload[p.editKey] ?? "") : "";
  const [text, setText] = useState(original);
  const [busy, setBusy] = useState<"" | "approve" | "reject">("");
  const edited = text.trim() !== original.trim();
  const editorRef = useRef<HTMLTextAreaElement>(null);

  const decide = useCallback(async (decision: "approve" | "reject") => {
    setBusy(decision);
    try {
      const fields: Record<string, string> = { role: p.roleId, id: p.id, decision };
      if (decision === "approve" && p.editKey) fields.body = text;
      const r = await act("/decide", fields);
      const blocked = !r.ok && r.message.startsWith("blocked:");
      toast(r.ok ? "ok" : "error", blocked
        ? "Not approved: the draft still mentions another role. Remove that name from the text, then approve again."
        : r.message);
      if (r.ok) onDecided();
    } catch (e) {
      toast("error", (e as Error).message);
    } finally {
      setBusy("");
    }
  }, [p, text, toast, onDecided]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter" && !busy) {
        e.preventDefault();
        decide("approve");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [decide, busy]);

  useEffect(() => {   // grow the editor to fit the draft
    const el = editorRef.current;
    if (el) { el.style.height = "auto"; el.style.height = `${Math.min(560, el.scrollHeight + 4)}px`; }
  }, [text]);

  const pl = p.payload;
  const isMac = navigator.platform.toLowerCase().includes("mac");
  return (
    <>
      <div className="detail-inner">
        <div className="row wrap" style={{ marginBottom: 10 }}>
          <RoleChip id={p.roleId} name={p.roleName} />
          <Badge>{ACTION_LABELS[p.action] ?? p.action}</Badge>
          {p.kind === "board_confidential" && <Badge tone="accent"><Icon name="lock" size="sm" />Confidential</Badge>}
          {edited && <Badge tone="accent">Edited</Badge>}
        </div>
        <h2>{subjectOf(p)}</h2>
        <dl className="kv">
          {pl.from || pl.account ? <><dt>From</dt><dd>{pl.from || pl.account}</dd></> : null}
          {recipients(p) ? <><dt>To</dt><dd>{recipients(p)}</dd></> : null}
          {pl.start ? <><dt>When</dt><dd>{time(pl.start)} – {time(pl.end)} · {String(pl.start).slice(0, 10)}{pl.conflict ? <Badge tone="danger">Clashes with another commitment</Badge> : null}</dd></> : null}
          <dt>ID</dt><dd className="mono faint">{p.id}</dd>
        </dl>

        {(p.flags.length > 0 || p.leaks.length > 0) && (
          <div className="stack" style={{ marginBottom: 18 }}>
            {p.leaks.length > 0 && (
              <Notice tone="danger">
                <strong>This draft mentions another role.</strong>{" "}
                {p.leaks.map((l) => `“${l.marker}”`).join(", ")} {p.leaks.length === 1 ? "belongs" : "belong"} to a different role.
                Remove it before approving; the approval will be refused otherwise.
              </Notice>
            )}
            {p.flags.filter((f) => f !== "cross_role_leak").length > 0 && (
              <Notice tone="warn">
                <strong>Flagged:</strong> {p.flags.filter((f) => f !== "cross_role_leak").map(flagLabel).join(", ")}. Read it carefully before approving.
              </Notice>
            )}
          </div>
        )}

        {p.source && (
          <details className="source">
            <summary><Icon name="down" size="sm" /> Replying to <strong>{p.source.subject || "(no subject)"}</strong> from {p.source.sender}
              <span className="grow" /><span className="meta">{relative(p.source.receivedAt)}</span></summary>
            <div className="body">{p.source.body || p.source.snippet}</div>
          </details>
        )}

        {p.editKey === "response" ? (
          <div className="field">
            <span className="label">Your answer</span>
            <Segmented label="Your answer" value={text as "accepted" | "tentative" | "declined"} onChange={setText} options={[
              { value: "accepted", label: "Accept" }, { value: "tentative", label: "Maybe" }, { value: "declined", label: "Decline" },
            ]} />
          </div>
        ) : p.editKey ? (
          <div className="field">
            <div className="row">
              <label className="label grow" htmlFor="draft-editor">{p.editLabel} <span className="faint">· edit before approving if needed</span></label>
              {edited && <Button size="sm" variant="ghost" onClick={() => setText(original)}>Undo changes</Button>}
            </div>
            <textarea id="draft-editor" ref={editorRef} className="textarea editor" value={text} onChange={(e) => setText(e.target.value)} />
          </div>
        ) : null}

        {p.action === "email.organize" && Array.isArray(pl.changes) && (
          <div className="field">
            <span className="label">{pl.changes.length} messages will be filed</span>
            <div className="changes">
              {pl.changes.slice(0, 50).map((c: { id: string; label: string; archive: boolean }) => (
                <div key={c.id}><span className="mono grow ellipsis">{c.id}</span><Badge>{c.label}</Badge>{c.archive && <Badge tone="warn">archive</Badge>}</div>
              ))}
            </div>
          </div>
        )}
        {p.action === "app.write" && (
          <div className="field">
            <span className="label">{pl.app ? `${pl.app} · ` : ""}{pl.tool ?? "Change"}</span>
            <pre className="code">{JSON.stringify(pl.arguments ?? {}, null, 2)}</pre>
          </div>
        )}
        {p.action === "tasks.create" && pl.title && <p className="muted">Creates the task “{pl.title}”.</p>}
      </div>

      <div className="actionbar">
        <span className="meta grow">{DELIVERY_NOTE[delivery] ?? ""}</span>
        <Button variant="danger" busy={busy === "reject"} disabled={!!busy} onClick={() => decide("reject")} icon="x">Reject</Button>
        <Button variant="success" busy={busy === "approve"} disabled={!!busy} onClick={() => decide("approve")} icon="check">
          {edited ? "Approve edited" : "Approve"} <span className="kbd">{isMac ? "⌘" : "Ctrl"}↵</span>
        </Button>
      </div>
    </>
  );
}
