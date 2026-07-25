export type Role = "director" | "front_desk" | "teacher" | "billing";

export interface Staff {
  id: string;
  name: string;
  role: Role;
  center: string;
  center_id: string;
  classroom: string | null;
}

export interface Action {
  status: "done" | "blocked" | "declined";
  text: string;
}

export interface Message {
  role: "staff" | "assistant";
  text: string;
  actions?: Action[];
  pending?: { approval_id: string; text: string }[];
}

export interface Thread {
  thread_id: string;
  messages: Message[];
}

export interface Approval {
  id: string;
  summary: string;
  requested_by_name: string;
  requested_at: string;
  tool: string;
  op: string;
  args_json: string;
}

export interface SheetChild {
  child_id: string;
  name: string;
  status: "present" | "absent" | "not in";
  check_in: string | null;
  check_out: string | null;
}

export interface Today {
  date: string;
  rooms: { id: string; name: string; ages: string; children: SheetChild[] }[];
}

export interface FamilyRow {
  id: string;
  name: string;
  children: string;
}

export interface Family {
  family_id: string;
  name: string;
  balance: string;
  guardians: { id: string; name: string; relation: string; phone: string; contact_ok: number }[];
  children: {
    child_id: string;
    name: string;
    classroom: string;
    schedule: string;
    status: string;
    pickups: { id: string; name: string; relation: string }[];
  }[];
  ledger: { kind: string; amount_cents: number; date: string; memo: string }[];
  messages: { at: string; to: string; body: string }[];
}

export interface ConversationRow {
  key: string;
  role: Role;
  first: string;
  turns: number;
}

export interface Conversation {
  turns: { role: "staff" | "assistant" | "call" | "result"; text: string }[];
}

let staffId = "";

export function signIn(id: string) {
  staffId = id;
}

async function call<T>(path: string, body?: unknown): Promise<T> {
  const r = await fetch(`/api${path}`, {
    method: body === undefined ? "GET" : "POST",
    headers: { "X-Staff-Id": staffId, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await r.json();
  if (!r.ok) throw new Error(data.message ?? data.detail ?? "Something went wrong. Please try again.");
  return data as T;
}

export const api = {
  staff: () => call<Staff[]>("/staff"),
  chat: (message: string, thread_id: string | null) => call<Thread>("/chat", { message, thread_id }),
  thread: (id: string) => call<Thread>(`/threads/${id}`),
  approvals: () => call<Approval[]>("/approvals"),
  decide: (id: string, approve: boolean) => call<Approval>(`/approvals/${id}`, { approve }),
  today: () => call<Today>("/today"),
  families: (q: string) => call<FamilyRow[]>(`/families?q=${encodeURIComponent(q)}`),
  family: (id: string) => call<Family>(`/families/${id}`),
  conversations: () => call<ConversationRow[]>("/conversations"),
  conversation: (key: string) => call<Conversation>(`/conversations/${key}`),
  review: (conversation: string, category: string, expected: string) =>
    call<{ id: string }>("/reviews", { conversation, category, expected }),
};
