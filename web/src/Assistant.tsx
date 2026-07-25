import { ArrowUp, Ban, CheckCircle2, Clock3, MessageSquarePlus, XCircle } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, type Action, type Message, type Role, type Staff } from "./api";
import { Avatar, Button, Card, friendly } from "./ui";

const PROMPTS: Record<Role, string[]> = {
  front_desk: [
    "Who has not arrived yet today?",
    "Add a 20 minute late pickup fee and text the parent the amount",
    "Remove someone from a pickup list",
  ],
  teacher: ["Who is in my classroom right now?", "Mark a child absent today", "Send a parent a note"],
  billing: ["What does a family owe?", "Record a check payment and send a receipt", "Refund a double charge"],
  director: ["Who has not arrived yet today?", "Look up a family", "Withdraw a child at the end of the month"],
};

const CARDS = {
  done: { Icon: CheckCircle2, tone: "bg-emerald-50 text-emerald-900 ring-emerald-200", icon: "text-emerald-600" },
  blocked: { Icon: Ban, tone: "bg-rose-50 text-rose-900 ring-rose-200", icon: "text-rose-500" },
  declined: { Icon: XCircle, tone: "bg-stone-100 text-stone-700 ring-stone-200", icon: "text-stone-500" },
};

function ActionCard({ action }: { action: Action }) {
  const { Icon, tone, icon } = CARDS[action.status];
  return (
    <div className={`flex items-start gap-3 rounded-xl px-4 py-3 text-sm font-medium ring-1 ${tone}`}>
      <Icon className={`mt-0.5 h-4 w-4 shrink-0 ${icon}`} />
      <span className="first-letter:uppercase">{friendly(action.text)}</span>
    </div>
  );
}

/** The assistant writes light markdown; only bold and list lines are used. */
function Rich({ text }: { text: string }) {
  return (
    <div className="space-y-1.5">
      {friendly(text).split(/\n+/).map((line, i) => {
        const bullet = /^\s*[-*]\s+/.test(line);
        const parts = line.replace(/^\s*[-*]\s+/, "").split(/\*\*(.+?)\*\*/g);
        return (
          <p key={i} className={bullet ? "flex gap-2 pl-1" : ""}>
            {bullet && <span className="text-indigo-400">•</span>}
            <span>{parts.map((p, j) => (j % 2 ? <strong key={j}>{p}</strong> : p))}</span>
          </p>
        );
      })}
    </div>
  );
}

function Bubble({ message, me }: { message: Message; me: Staff }) {
  if (message.role === "staff")
    return (
      <div className="flex justify-end gap-3">
        <div className="max-w-xl rounded-2xl rounded-br-md bg-indigo-700 px-4 py-3 text-white">{message.text}</div>
        <Avatar name={me.name} />
      </div>
    );
  return (
    <div className="max-w-2xl space-y-2">
      {message.actions?.map((a, i) => <ActionCard key={i} action={a} />)}
      {message.pending?.map((p) => (
        <div key={p.approval_id} className="rounded-xl bg-amber-50 px-4 py-3 text-sm ring-1 ring-amber-200">
          <div className="flex items-center gap-2 font-semibold text-amber-900">
            <Clock3 className="h-4 w-4 text-amber-600" />
            Waiting for director approval
          </div>
          <p className="mt-1 text-amber-900">{friendly(p.text)}</p>
          <p className="mt-1 text-amber-700">Nothing changes until a director approves it.</p>
        </div>
      ))}
      {message.text && (
        <Card className="rounded-bl-md px-4 py-3">
          <Rich text={message.text} />
        </Card>
      )}
    </div>
  );
}

export function Assistant({ me }: { me: Staff }) {
  const slot = `thread:${me.id}`;
  const [threadId, setThreadId] = useState<string | null>(localStorage.getItem(slot));
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const end = useRef<HTMLDivElement>(null);
  const waiting = messages.at(-1)?.pending?.length;

  useEffect(() => {
    if (threadId) api.thread(threadId).then((t) => setMessages(t.messages));
  }, [threadId]);

  useEffect(() => {
    if (!waiting || !threadId) return;
    const timer = setInterval(() => api.thread(threadId).then((t) => setMessages(t.messages)), 4000);
    return () => clearInterval(timer);
  }, [waiting, threadId]);

  useEffect(() => {
    // Newer browsers return a promise here, which an effect must not return.
    void end.current?.scrollIntoView({ block: "end" });
  }, [messages, busy]);

  const send = async (text: string) => {
    if (!text.trim() || busy) return;
    setDraft("");
    setError("");
    setMessages((m) => [...m, { role: "staff", text }]);
    setBusy(true);
    try {
      const t = await api.chat(text, threadId);
      localStorage.setItem(slot, t.thread_id);
      setThreadId(t.thread_id);
      setMessages(t.messages);
    } catch {
      setError("That message did not go through. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  const restart = () => {
    localStorage.removeItem(slot);
    setThreadId(null);
    setMessages([]);
  };

  return (
    <div className="mx-auto flex h-full max-w-3xl flex-col">
      <div className="flex-1 space-y-5 overflow-y-auto px-2 py-8">
        {messages.length === 0 && (
          <div className="pt-20">
            <h1 className="text-3xl font-bold tracking-tight">Hi {me.name.split(" ")[0]}, what do you need done?</h1>
            <p className="mt-2 text-lg text-stone-500">
              Attendance, enrollment, billing and parent messages, in your own words.
            </p>
            <div className="mt-8 grid gap-3">
              {PROMPTS[me.role].map((p) => (
                <button
                  key={p}
                  type="button"
                  onClick={() => setDraft(p)}
                  className="rounded-2xl bg-white px-5 py-4 text-left font-medium text-stone-700 shadow-sm ring-1 ring-stone-200 transition hover:ring-indigo-300"
                >
                  {p}
                </button>
              ))}
            </div>
          </div>
        )}
        {messages.map((m, i) => <Bubble key={i} message={m} me={me} />)}
        {busy && (
          <div className="flex animate-pulse gap-1.5 px-2" aria-label="Working on it">
            {[0, 1, 2].map((i) => <span key={i} className="h-2 w-2 rounded-full bg-indigo-300" />)}
          </div>
        )}
        {error && <p className="text-sm text-rose-700">{error}</p>}
        <div ref={end} />
      </div>
      <form
        className="pb-6"
        onSubmit={(e) => {
          e.preventDefault();
          send(draft);
        }}
      >
        <div className="flex items-center gap-2 rounded-2xl bg-white p-2 pl-5 shadow-md ring-1 ring-stone-200 focus-within:ring-2 focus-within:ring-indigo-500">
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="Check in a child, record a payment, message a parent"
            aria-label="Message"
            className="flex-1 bg-transparent py-2 outline-none placeholder:text-stone-400"
          />
          <button
            type="submit"
            aria-label="Send"
            disabled={!draft.trim() || busy}
            className="grid h-10 w-10 place-items-center rounded-xl bg-indigo-700 text-white hover:bg-indigo-800 disabled:bg-stone-200"
          >
            <ArrowUp className="h-5 w-5" />
          </button>
        </div>
        {messages.length > 0 && (
          <div className="mt-3 flex justify-center">
            <Button kind="secondary" onClick={restart}>
              <MessageSquarePlus className="h-4 w-4" /> New conversation
            </Button>
          </div>
        )}
      </form>
    </div>
  );
}
