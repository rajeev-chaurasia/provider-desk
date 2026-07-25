import { CalendarCheck2, ClipboardCheck, LogOut, MessagesSquare, NotebookPen, Users } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api, signIn, type Approval, type Staff } from "./api";
import { Approvals } from "./Approvals";
import { Assistant } from "./Assistant";
import { Families } from "./Families";
import { Review } from "./Review";
import { Today } from "./Today";
import { Avatar, ROLES } from "./ui";

type View = "assistant" | "today" | "approvals" | "families" | "review";

const NAV = [
  { view: "assistant", label: "Assistant", Icon: MessagesSquare },
  { view: "today", label: "Today", Icon: CalendarCheck2 },
  { view: "approvals", label: "Approvals", Icon: ClipboardCheck },
  { view: "families", label: "Families", Icon: Users },
  { view: "review", label: "Review", Icon: NotebookPen },
] as const;

function allowed(view: View, me: Staff): boolean {
  if (view === "approvals" || view === "review") return me.role === "director";
  return view !== "today" || me.role !== "billing";
}

function Mark() {
  return (
    <span className="grid h-9 w-9 place-items-center rounded-xl bg-indigo-700 text-white">
      <ClipboardCheck className="h-5 w-5" />
    </span>
  );
}

function SignIn({ staff, choose }: { staff: Staff[]; choose: (s: Staff) => void }) {
  const centers = [...new Set(staff.map((s) => s.center))];
  return (
    <div className="min-h-screen bg-gradient-to-b from-indigo-50 to-stone-50 px-6 py-16">
      <div className="mx-auto max-w-6xl">
        <div className="flex items-center gap-3 text-xl font-bold"><Mark /> Provider Desk</div>
        <h1 className="mt-8 text-4xl font-bold tracking-tight">Run your center's day from one desk</h1>
        <p className="mt-3 text-lg text-stone-500">Choose who you are to get started.</p>
        <div className="mt-10 grid grid-cols-3 gap-6">
          {centers.map((c) => (
            <section key={c}>
              <h2 className="mb-3 font-semibold text-stone-500">{c}</h2>
              <div className="space-y-2">
                {staff.filter((s) => s.center === c).map((s) => (
                  <button
                    key={s.id}
                    type="button"
                    onClick={() => choose(s)}
                    className="flex w-full items-center gap-3 rounded-2xl bg-white px-4 py-3 text-left shadow-sm ring-1 ring-stone-200 transition hover:ring-indigo-400"
                  >
                    <Avatar name={s.name} />
                    <span>
                      <span className="block font-medium">{s.name}</span>
                      <span className="block text-sm text-stone-500">
                        {ROLES[s.role]}{s.classroom ? `, ${s.classroom} room` : ""}
                      </span>
                    </span>
                  </button>
                ))}
              </div>
            </section>
          ))}
        </div>
      </div>
    </div>
  );
}

export default function App() {
  const [staff, setStaff] = useState<Staff[]>([]);
  const [me, setMe] = useState<Staff | null>(null);
  const [view, setView] = useState<View>(
    (new URLSearchParams(window.location.search).get("view") as View) ?? "assistant",
  );
  const [pending, setPending] = useState<Approval[]>([]);

  const choose = (s: Staff) => {
    signIn(s.id);
    localStorage.setItem("staff", s.id);
    setMe(s);
    if (!allowed(view, s)) setView("assistant");
  };

  useEffect(() => {
    api.staff().then((rows) => {
      setStaff(rows);
      const saved = rows.find((s) => s.id === localStorage.getItem("staff"));
      if (saved) choose(saved);
    });
    // Only on first load.
  }, []);

  const refresh = useCallback(() => {
    if (me?.role === "director") api.approvals().then(setPending);
  }, [me]);

  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, 5000);
    return () => clearInterval(timer);
  }, [refresh]);

  if (!staff.length) return null;
  if (!me) return <SignIn staff={staff} choose={choose} />;

  const leave = () => {
    localStorage.removeItem("staff");
    setMe(null);
    setPending([]);
  };

  return (
    <div className="flex h-screen">
      <aside className="flex w-60 shrink-0 flex-col border-r border-stone-200 bg-white p-4">
        <div className="flex items-center gap-2.5 px-1 pb-1 text-lg font-bold tracking-tight"><Mark /> Provider Desk</div>
        <p className="mb-6 px-1 text-sm text-stone-500">{me.center}</p>
        <nav className="space-y-1">
          {NAV.filter((n) => allowed(n.view, me)).map(({ view: v, label, Icon }) => (
            <button
              key={v}
              type="button"
              onClick={() => setView(v)}
              className={`flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium ${view === v ? "bg-indigo-50 text-indigo-800" : "text-stone-600 hover:bg-stone-100"}`}
            >
              <Icon className="h-[18px] w-[18px]" />
              {label}
              {v === "approvals" && pending.length > 0 && (
                <span className="ml-auto rounded-full bg-amber-500 px-2 py-0.5 text-xs font-bold text-white">{pending.length}</span>
              )}
            </button>
          ))}
        </nav>
        <div className="mt-auto flex items-center gap-3 rounded-2xl bg-stone-50 p-3">
          <Avatar name={me.name} />
          <div className="min-w-0 flex-1 text-sm leading-tight">
            <div className="truncate font-medium">{me.name}</div>
            <div className="text-stone-500">{ROLES[me.role]}</div>
          </div>
          <button type="button" onClick={leave} aria-label="Switch person" title="Switch person" className="text-stone-400 hover:text-stone-700">
            <LogOut className="h-4 w-4" />
          </button>
        </div>
      </aside>
      <main key={me.id} className="flex-1 overflow-y-auto px-8">
        {view === "assistant" && <Assistant me={me} />}
        {view === "today" && <Today />}
        {view === "approvals" && <Approvals items={pending} refresh={refresh} />}
        {view === "families" && <Families />}
        {view === "review" && <Review />}
      </main>
    </div>
  );
}
