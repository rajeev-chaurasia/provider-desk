import { BellOff, Phone, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type Family, type FamilyRow } from "./api";
import { Avatar, Card, day, dollars, Empty, friendly } from "./ui";

const SCHEDULES: Record<string, string> = { full_time: "Full time", mwf: "Mon, Wed, Fri", tth: "Tue, Thu" };
const KINDS: Record<string, string> = {
  tuition: "Tuition",
  late_fee: "Late pickup fee",
  payment: "Payment",
  credit: "Credit",
  refund: "Refund",
};
const REDUCES = new Set(["payment", "credit"]);

function memo(r: Family["ledger"][number]): string {
  if (r.kind === "tuition") return "Monthly tuition";
  return r.memo === "ACH" || r.memo === "ach" ? "Bank transfer" : friendly(r.memo);
}

function Detail({ f }: { f: Family }) {
  return (
    <div className="space-y-4">
      <Card className="flex items-center justify-between p-6">
        <div>
          <h2 className="text-xl font-bold">{f.name}</h2>
          <p className="text-stone-500">{f.children.map((c) => c.name).join(", ")}</p>
        </div>
        <div className="text-right">
          <div className="text-sm text-stone-500">Balance</div>
          <div className="text-2xl font-bold">{f.balance}</div>
        </div>
      </Card>
      <div className="grid grid-cols-2 gap-4">
        <Card className="p-5">
          <h3 className="mb-3 font-semibold">Guardians</h3>
          <ul className="space-y-3">
            {f.guardians.map((g) => (
              <li key={g.id} className="flex items-center gap-3">
                <Avatar name={g.name} />
                <div className="text-sm">
                  <div className="font-medium">{g.name}</div>
                  <div className="flex items-center gap-1 text-stone-500">
                    <Phone className="h-3 w-3" /> {g.phone}
                    {!g.contact_ok && (
                      <span className="ml-2 inline-flex items-center gap-1 text-rose-700">
                        <BellOff className="h-3 w-3" /> No messages
                      </span>
                    )}
                  </div>
                </div>
              </li>
            ))}
          </ul>
        </Card>
        <Card className="p-5">
          <h3 className="mb-3 font-semibold">Children and pickup lists</h3>
          <ul className="space-y-3 text-sm">
            {f.children.map((c) => (
              <li key={c.child_id}>
                <div className="font-medium">
                  {c.name} <span className="font-normal text-stone-500">{c.classroom}, {SCHEDULES[c.schedule]}</span>
                </div>
                <div className="text-stone-500">
                  {c.pickups.length
                    ? c.pickups.map((p) => `${p.name} (${p.relation})`).join(", ")
                    : "Guardians only"}
                </div>
              </li>
            ))}
          </ul>
        </Card>
      </div>
      <Card className="p-5">
        <h3 className="mb-3 font-semibold">Account</h3>
        <table className="w-full text-sm">
          <tbody className="divide-y divide-stone-100">
            {f.ledger.map((r, i) => (
              <tr key={i}>
                <td className="py-2.5 text-stone-500">{day(r.date)}</td>
                <td className="font-medium">{KINDS[r.kind]}</td>
                <td className="text-stone-500">{memo(r)}</td>
                <td className={`text-right font-medium ${REDUCES.has(r.kind) ? "text-emerald-700" : ""}`}>
                  {REDUCES.has(r.kind) ? "-" : ""}{dollars(r.amount_cents)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      <Card className="p-5">
        <h3 className="mb-3 font-semibold">Messages sent</h3>
        {f.messages.length === 0 && <p className="text-sm text-stone-500">No messages yet.</p>}
        <ul className="space-y-3 text-sm">
          {f.messages.map((m, i) => (
            <li key={i}>
              <div className="text-stone-500">To {m.to}, {day(m.at)} at {friendly(m.at.slice(11))}</div>
              <div className="mt-1 rounded-xl bg-stone-100 px-4 py-2.5">{friendly(m.body)}</div>
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}

export function Families() {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<FamilyRow[]>([]);
  const [openId, setOpenId] = useState(new URLSearchParams(window.location.search).get("family") ?? "");
  const [family, setFamily] = useState<Family | null>(null);
  useEffect(() => void api.families(q).then(setRows), [q]);
  useEffect(() => {
    if (openId) api.family(openId).then(setFamily);
  }, [openId]);
  return (
    <div className="mx-auto grid max-w-6xl grid-cols-[300px_1fr] gap-6 py-8">
      <div>
        <h1 className="mb-4 text-2xl font-bold tracking-tight">Families</h1>
        <label className="mb-3 flex items-center gap-2 rounded-xl bg-white px-3 py-2 ring-1 ring-stone-200 focus-within:ring-indigo-500">
          <Search className="h-4 w-4 text-stone-400" />
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search by name"
            aria-label="Search families"
            className="w-full bg-transparent text-sm outline-none"
          />
        </label>
        <ul className="max-h-[calc(100vh-220px)] space-y-1 overflow-y-auto">
          {rows.map((r) => (
            <li key={r.id}>
              <button
                type="button"
                onClick={() => setOpenId(r.id)}
                className={`w-full rounded-xl px-3 py-2 text-left ${openId === r.id ? "bg-indigo-50 ring-1 ring-indigo-200" : "hover:bg-stone-100"}`}
              >
                <div className="text-sm font-medium">{r.name}</div>
                <div className="text-xs text-stone-500">{r.children}</div>
              </button>
            </li>
          ))}
        </ul>
      </div>
      {family ? <Detail f={family} /> : <div className="pt-14"><Empty>Choose a family to see their account.</Empty></div>}
    </div>
  );
}
