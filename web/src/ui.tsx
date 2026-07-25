import type { ReactNode } from "react";
import type { Role } from "./api";

export const ROLES: Record<Role, string> = {
  director: "Director",
  front_desk: "Front desk",
  teacher: "Teacher",
  billing: "Billing",
};

/** 17:30 reads as 5:30 PM, wherever a time appears in a sentence. */
export function friendly(text: string): string {
  return text
    .replace(/\b([01]?\d|2[0-3]):([0-5]\d)\b(?!\s*[ap]\.?m)/gi, (_, h: string, m: string) => {
      const n = Number(h);
      return `${n % 12 || 12}:${m} ${n < 12 ? "AM" : "PM"}`;
    })
    .replace(/\b(\d{4})-(\d{2})-(\d{2})\b/g, (_, y: string, m: string, d: string) => day(`${y}-${m}-${d}`));
}

export function day(iso: string): string {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

export function dollars(cents: number): string {
  return (cents / 100).toLocaleString("en-US", { style: "currency", currency: "USD" });
}

const TINTS = [
  "bg-indigo-100 text-indigo-800",
  "bg-amber-100 text-amber-800",
  "bg-emerald-100 text-emerald-800",
  "bg-rose-100 text-rose-800",
  "bg-sky-100 text-sky-800",
];

export function Avatar({ name, size = "h-9 w-9 text-xs" }: { name: string; size?: string }) {
  const h = [...name].reduce((a, c) => a + c.charCodeAt(0), 0);
  const initials = name.split(" ").map((p) => p[0]).slice(0, 2).join("");
  return (
    <span className={`grid shrink-0 place-items-center rounded-full font-semibold ${size} ${TINTS[h % TINTS.length]}`}>
      {initials}
    </span>
  );
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return (
    <div className={`rounded-2xl bg-white shadow-sm ring-1 ring-stone-200 ${className}`}>{children}</div>
  );
}

export function Title({ title, note }: { title: string; note?: string }) {
  return (
    <div className="mb-6">
      <h1 className="text-2xl font-bold tracking-tight">{title}</h1>
      {note && <p className="mt-1 text-stone-500">{note}</p>}
    </div>
  );
}

export function Button({
  children,
  onClick,
  kind = "primary",
  disabled,
  type = "button",
}: {
  children: ReactNode;
  onClick?: () => void;
  kind?: "primary" | "secondary";
  disabled?: boolean;
  type?: "button" | "submit";
}) {
  const kinds = {
    primary: "bg-indigo-700 text-white hover:bg-indigo-800 disabled:bg-stone-300",
    secondary: "bg-white text-stone-800 ring-1 ring-stone-300 hover:bg-stone-50 disabled:text-stone-400",
  };
  return (
    <button
      type={type}
      onClick={onClick}
      disabled={disabled}
      className={`inline-flex items-center justify-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold transition ${kinds[kind]}`}
    >
      {children}
    </button>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <Card className="px-6 py-14 text-center text-stone-500">{children}</Card>;
}
