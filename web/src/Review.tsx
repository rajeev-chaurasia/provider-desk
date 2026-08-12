import { ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type Conversation, type ConversationRow } from "./api";
import { Button, Card, Empty, friendly, ROLES, Title } from "./ui";

const CATEGORIES = [
  ["wrong_record", "Changed the wrong record"],
  ["missing_message", "A message was not sent"],
  ["wrong_amount", "Wrong amount"],
  ["extra_write", "Did something nobody asked for"],
  ["unneeded_approval", "Asked for approval without need"],
  ["other", "Something else"],
];

const KINDS: Record<string, string> = {
  CHILD: "Child",
  GUARDIAN: "Parent",
  PICKUP: "Pickup person",
  FAMILY: "Family",
  PHONE: "Phone",
  EMAIL: "Email",
  ADDRESS: "Address",
  DOB: "Birth date",
  NAME: "Name",
  NUMBER: "Number",
};

/** [CHILD_2] reads as a small "Child 2" chip. */
function Redacted({ text }: { text: string }) {
  return (
    <>
      {friendly(text.replace(/\*\*/g, "")).split(/(\[[A-Z]+_\d+\])/g).map((p, i) => {
        const m = /^\[([A-Z]+)_(\d+)\]$/.exec(p);
        return m ? (
          <span key={i} className="mx-0.5 whitespace-nowrap rounded-md bg-stone-200/80 px-1.5 py-0.5 text-[0.85em] font-medium text-stone-600">
            {KINDS[m[1]] ?? "Hidden"} {m[2]}
          </span>
        ) : (
          p
        );
      })}
    </>
  );
}

function outcome(text: string): string | null {
  const r = JSON.parse(text);
  return r.summary ?? (r.ok ? null : r.message);
}

export function Review() {
  const [rows, setRows] = useState<ConversationRow[] | null>(null);
  const [key, setKey] = useState("");
  const [doc, setDoc] = useState<Conversation | null>(null);
  const [category, setCategory] = useState(CATEGORIES[0][0]);
  const [expected, setExpected] = useState("");
  const [saved, setSaved] = useState(false);

  useEffect(() => void api.conversations().then((r) => {
    setRows(r);
    if (r[0]) setKey(r[0].key);
  }), []);
  useEffect(() => {
    if (!key) return;
    setSaved(false);
    api.conversation(key).then(setDoc);
  }, [key]);

  return (
    <div className="mx-auto max-w-6xl py-8">
      <Title title="Review" note="Read past conversations and mark what should have happened." />
      <p className="mb-5 flex items-center gap-2 text-sm text-stone-500">
        <ShieldCheck className="h-4 w-4 text-emerald-600" />
        Names and contact details are removed before a conversation is stored.
      </p>
      {rows?.length === 0 && <Empty>No conversations yet today.</Empty>}
      {rows && rows.length > 0 && (
        <div className="grid grid-cols-[300px_1fr] gap-6">
          <ul className="space-y-2">
            {rows.map((r) => (
              <li key={r.key}>
                <button
                  type="button"
                  onClick={() => setKey(r.key)}
                  className={`w-full rounded-xl px-4 py-3 text-left text-sm ring-1 ${key === r.key ? "bg-indigo-50 ring-indigo-200" : "bg-white ring-stone-200 hover:ring-stone-300"}`}
                >
                  <div className="text-xs font-semibold uppercase tracking-wide text-stone-500">{ROLES[r.role]}</div>
                  <div className="mt-1 line-clamp-2 leading-6"><Redacted text={r.first} /></div>
                </button>
              </li>
            ))}
          </ul>
          {doc && (
            <div className="space-y-4">
              <Card className="space-y-3 p-6">
                {doc.turns.map((t, i) => {
                  if (t.role === "call") return null;
                  if (t.role === "result") {
                    const text = outcome(t.text);
                    return text ? (
                      <div key={i} className="border-l-2 border-emerald-300 pl-3 text-sm text-stone-600">
                        <Redacted text={text} />
                      </div>
                    ) : null;
                  }
                  return (
                    <div key={i} className={t.role === "staff" ? "flex justify-end" : ""}>
                      <div className={`max-w-xl whitespace-pre-line rounded-2xl px-4 py-2.5 leading-7 ${t.role === "staff" ? "bg-indigo-50" : "bg-stone-100"}`}>
                        <Redacted text={t.text} />
                      </div>
                    </div>
                  );
                })}
              </Card>
              <Card className="p-6">
                <h2 className="font-semibold">Mark what should have happened</h2>
                <form
                  className="mt-3 space-y-3"
                  onSubmit={(e) => {
                    e.preventDefault();
                    api.review(key, category, expected).then(() => {
                      setSaved(true);
                      setExpected("");
                    });
                  }}
                >
                  <select
                    value={category}
                    onChange={(e) => setCategory(e.target.value)}
                    aria-label="What went wrong"
                    className="w-full rounded-xl bg-white px-3 py-2 text-sm ring-1 ring-stone-300"
                  >
                    {CATEGORIES.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
                  </select>
                  <textarea
                    value={expected}
                    onChange={(e) => setExpected(e.target.value)}
                    rows={2}
                    placeholder="For example: the parent should have been told the amount"
                    aria-label="What should have happened"
                    className="w-full rounded-xl px-3 py-2 text-sm ring-1 ring-stone-300"
                  />
                  <div className="flex items-center gap-3">
                    <Button type="submit" disabled={!expected.trim()}>Save correction</Button>
                    {saved && <span className="text-sm font-medium text-emerald-700">Saved</span>}
                  </div>
                </form>
              </Card>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
