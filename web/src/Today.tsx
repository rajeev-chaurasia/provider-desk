import { useEffect, useState } from "react";
import { api, type SheetChild, type Today as Sheet } from "./api";
import { Avatar, Card, friendly, Title } from "./ui";

function state(c: SheetChild): { label: string; tone: string } {
  if (c.status === "absent") return { label: "Absent", tone: "text-rose-700" };
  if (c.status === "not in") return { label: "Not in yet", tone: "text-stone-400" };
  if (c.check_out) return { label: `Left ${friendly(c.check_out)}`, tone: "text-sky-700" };
  return { label: `In since ${friendly(c.check_in ?? "")}`, tone: "text-emerald-700" };
}

export function Today() {
  const [sheet, setSheet] = useState<Sheet | null>(null);
  useEffect(() => void api.today().then(setSheet), []);
  if (!sheet) return null;
  const all = sheet.rooms.flatMap((r) => r.children);
  const counts = [
    ["Here now", all.filter((c) => c.status === "present" && !c.check_out).length, "text-emerald-700"],
    ["Gone home", all.filter((c) => c.check_out).length, "text-sky-700"],
    ["Not in yet", all.filter((c) => c.status === "not in").length, "text-stone-500"],
    ["Absent", all.filter((c) => c.status === "absent").length, "text-rose-700"],
  ] as const;
  return (
    <div className="mx-auto max-w-6xl py-8">
      <Title title="Today" note="Thursday, December 3" />
      <div className="mb-6 grid grid-cols-4 gap-4">
        {counts.map(([label, n, tone]) => (
          <Card key={label} className="px-5 py-4">
            <div className={`text-3xl font-bold ${tone}`}>{n}</div>
            <div className="text-sm text-stone-500">{label}</div>
          </Card>
        ))}
      </div>
      <div className="grid grid-cols-4 gap-4">
        {sheet.rooms.map((r) => (
          <Card key={r.id} className="p-4">
            <h2 className="font-semibold">{r.name}</h2>
            <p className="mb-3 text-sm capitalize text-stone-500">{r.ages}</p>
            <ul className="space-y-2.5">
              {r.children.map((c) => {
                const s = state(c);
                return (
                  <li key={c.child_id} className="flex items-center gap-2.5">
                    <Avatar name={c.name} size="h-8 w-8 text-[11px]" />
                    <div className="min-w-0 leading-tight">
                      <div className="truncate text-sm font-medium">{c.name}</div>
                      <div className={`text-xs ${s.tone}`}>{s.label}</div>
                    </div>
                  </li>
                );
              })}
            </ul>
          </Card>
        ))}
      </div>
    </div>
  );
}
