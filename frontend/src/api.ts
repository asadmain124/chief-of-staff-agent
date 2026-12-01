// Typed client for the engine's JSON API (src/chief_of_staff/api.py).

export type Kind = "internal" | "board_confidential" | "personal";

export interface RoleSummary {
  id: string;
  accounts?: AccountStatus[];
  name: string;
  kind: Kind;
  kindLabel: string;
  emails: string[];
  pending: number;
  review: number;
  needsReply: number;
  tasks: number;
}

export interface AccountStatus {
  address: string;
  provider: "google" | "microsoft";
  status: "connected" | "not_connected" | "needs_more_access" | "working";
  detail: string;
  connectedAt?: number;
}

export interface Session {
  csrf: string;
  version: string;
  home: string;
  problem: string;
  canSetup: boolean;
  roles: RoleSummary[];
  pending: number;
  review: number;
  llmProvider: string;
  delivery: "local" | "drafts" | "send";
}

export interface InboxItem {
  id: string;
  subject: string;
  sender: string;
  channel: string;
  receivedAt: string;
  snippet: string;
  category: string;
  priority: number;
  reasons: string[];
  flags: string[];
  body?: string;
}

export interface Meeting {
  title: string;
  date: string;
  actions: string[];
  decisions: string[];
  flags: string[];
}

export interface TodayRole extends RoleSummary {
  events: { start: string; end: string; title: string }[];
  needsReplyItems: InboxItem[];
  invites: InboxItem[];
  fyi: InboxItem[];
  quiet: { newsletter: number; notification: number };
  waiting: { to: string[]; subject: string; since: string }[];
  taskItems: string[];
  meetings: Meeting[];
}

export interface Today {
  date: string;
  roles: TodayRole[];
  conflicts: { start: string; end: string; labels: string[] }[];
  busy: { start: string; end: string }[];
  lastSync: Record<string, { new: number; errors: string[] }>;
}

export interface Proposal {
  roleId: string;
  roleName: string;
  kind: Kind;
  id: string;
  action: string;
  payload: Record<string, any>;
  flags: string[];
  leaks: { marker: string; role_id: string }[];
  editKey: "" | "body" | "text" | "response";
  editLabel: string;
  source: InboxItem | null;
}

export interface ReviewEntry {
  roleId: string;
  roleName: string;
  item: InboxItem;
  reason: string;
  confidence: number;
}

export interface Approvals {
  items: Proposal[];
  review: ReviewEntry[];
}

export interface Provider {
  id: string;
  label: string;
  needsKey: boolean;
  defaultModel: string;
  defaultBaseUrl: string;
  keySaved: boolean;
}

export interface SettingsData {
  settings: {
    llm_provider: string;
    llm_model: string;
    llm_base_url: string;
    llm_board_confidential: boolean;
    delivery: string;
    sync_minutes: number;
  };
  providers: Provider[];
  delivery: { id: string; label: string }[];
  requirements: { tool: string; found: boolean; needed_for: string }[];
  connectorSecrets: { name: string; label: string; saved: boolean }[];
  problem: string;
  home: string;
  version: string;
  googleClient: "" | "settings" | "environment" | "built-in";
}

export interface RoleApp {
  name: string;
  hosted: boolean;
  where: string;
  signedIn: boolean;
  readTools: string[];
  writeTools: string[];
  signInUrl: string;
  signInHost: string;
  tools: { name: string; choice: "blocked" | "read" | "write" }[] | null;
}

export interface RoleDetail {
  id: string;
  displayName: string;
  emails: string[];
  accounts: { address: string; provider: string }[];
  confidentiality: Kind;
  confidentialityChoices: Record<string, string>;
  title: string;
  voice: string;
  signature: string;
  domains: string[];
  contacts: string[];
  keywords: string[];
  priorities: string[];
  leakMarkers: string[];
  permissions: { key: string; label: string; value: string }[];
  permissionChoices: Record<string, string>;
  share: { calendar: boolean; tasks: boolean; combined: boolean };
  triage: { newsletter: boolean; notification: boolean; followupDays: number };
  slack: { workspace: string; channels: string[]; userId: string; tokenSaved: boolean };
  hasMicrosoft: boolean;
  teams: boolean;
  clickup: { listId: string; tokenSaved: boolean };
  apps: RoleApp[];
  toolChoices: Record<string, string>;
  msJob: { lines: string[]; done: boolean } | null;
  audit: { csv: string; json: string };
  connections: AccountStatus[];
}

export interface Catalog {
  hosted: { name: string; summary: string; address: string; docs: string }[];
  local: { name: string; summary: string; license: string; repo: string; transport: string }[];
}

export interface ActionResult {
  ok: boolean;
  message: string;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

let csrfToken = "";
export function setCsrf(token: string) {
  csrfToken = token;
}

export async function get<T>(path: string): Promise<T> {
  const res = await fetch(`/api/${path}`, { credentials: "same-origin", headers: { Accept: "application/json" } });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(res.status, body.error || `Request failed (${res.status})`);
  return body as T;
}

export type Fields = Record<string, string | number | boolean | string[] | undefined | null>;

/** Runs one action through the engine's approval and setup rules (the same ones the classic pages use). */
export async function act(action: string, fields: Fields = {}): Promise<ActionResult> {
  const res = await fetch("/api/action", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-COS-CSRF": csrfToken },
    body: JSON.stringify({ action, fields }),
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(res.status, body.error || body.message || `Request failed (${res.status})`);
  return body as ActionResult;
}
