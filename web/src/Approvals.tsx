import { Check, CreditCard, Megaphone, UserMinus, UserPlus, X } from "lucide-react";
import { useState } from "react";
import { api, type Approval } from "./api";
import { Button, Card, Empty, friendly, Title } from "./ui";

const KINDS: Record<string, { label: string; Icon: typeof Check }> = {
  refund: { label: "Refund", Icon: CreditCard },
  credit: { label: "Account credit", Icon: CreditCard },
  enroll: { label: "New enrollment", Icon: UserPlus },
  withdraw: { label: "Withdrawal", Icon: UserMinus },
  add: { label: "New pickup person", Icon: UserPlus },
  remove: { label: "Pickup person removed", Icon: UserMinus },
  send: { label: "Message to several families", Icon: Megaphone },
};

export function Approvals({ items, refresh }: { items: Approval[]; refresh: () => void }) {
  const [busy, setBusy] = useState("");
  const [note, setNote] = useState("");

  const decide = async (a: Approval, approve: boolean) => {
    setBusy(a.id);
    try {
      await api.decide(a.id, approve);
      setNote(approve ? "Approved. The change has been made." : "Declined. Nothing was changed.");
    } catch (e) {
      const why = (e as Error).message;
      setNote(
        why.includes("person who made it")
          ? "Another director needs to decide on your own requests."
          : "That did not go through. Please try again.",
      );
    } finally {
      setBusy("");
      refresh();
    }
  };

  return (
    <div className="mx-auto max-w-3xl py-8">
      <Title title="Approvals" note="Changes that wait for a director before they take effect." />
      {note && <p className="mb-4 rounded-xl bg-indigo-50 px-4 py-3 text-sm font-medium text-indigo-900">{note}</p>}
      {items.length === 0 && <Empty>Nothing is waiting for you.</Empty>}
      <div className="space-y-4">
        {items.map((a) => {
          const { label, Icon } = KINDS[a.op] ?? KINDS.send;
          return (
            <Card key={a.id} className="flex items-center gap-5 p-5">
              <span className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-amber-100 text-amber-800">
                <Icon className="h-5 w-5" />
              </span>
              <div className="flex-1">
                <div className="text-xs font-semibold uppercase tracking-wide text-stone-500">{label}</div>
                <div className="mt-0.5 font-semibold">{friendly(a.summary)}</div>
                <div className="mt-0.5 text-sm text-stone-500">
                  Asked by {a.requested_by_name} at {friendly(a.requested_at.slice(11))}
                </div>
              </div>
              <Button kind="secondary" disabled={busy === a.id} onClick={() => decide(a, false)}>
                <X className="h-4 w-4" /> Deny
              </Button>
              <Button disabled={busy === a.id} onClick={() => decide(a, true)}>
                <Check className="h-4 w-4" /> Approve
              </Button>
            </Card>
          );
        })}
      </div>
    </div>
  );
}
