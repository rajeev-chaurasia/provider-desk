// Captures the README screenshots from the app running on localhost.
//   start the API on :8000 with a fresh PROVIDER_DESK_VAR, npm run dev, then: node screenshots.mjs
import { chromium } from "playwright";

const BASE = process.env.BASE ?? "http://localhost:5173";
const OUT = "../docs/screenshots";
const DESK = "c1-s03";
const BILLING = "c1-s05";
const DIRECTOR = "c1-s01";

const browser = await chromium.launch();

async function api(path, staff, data) {
  const headers = { "X-Staff-Id": staff, "Content-Type": "application/json" };
  const r = await fetch(`${BASE}/api${path}`, data ? { method: "POST", headers, body: JSON.stringify(data) } : { headers });
  if (!r.ok) throw new Error(`${path}: ${r.status} ${await r.text()}`);
  return r.json();
}

async function open(staff, query = "") {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 2 });
  const page = await context.newPage();
  await page.addInitScript((id) => localStorage.setItem("staff", id), staff);
  await page.goto(`${BASE}/${query}`);
  return page;
}

async function shot(page, name) {
  await page.waitForFunction(() => !document.querySelector(".animate-pulse"), null, { timeout: 300_000 });
  await page.waitForTimeout(700);
  await page.screenshot({ path: `${OUT}/${name}.png` });
  console.log(`${name}.png`);
}

async function say(page, text) {
  await page.getByLabel("Message").fill(text);
  await page.getByLabel("Send").click();
  await page.getByLabel("Working on it").waitFor();
  await page.getByLabel("Working on it").waitFor({ state: "detached", timeout: 300_000 });
}

// Children who are in today and have a parent who accepts messages.
const today = await api("/today", DESK);
const inside = today.rooms.flatMap((r) => r.children).filter((c) => c.status === "present" && !c.check_out);
const picks = [];
for (const c of inside) {
  const rows = await api(`/families?q=${c.name.split(" ")[0]}`, DESK);
  for (const r of rows) {
    const f = await api(`/families/${r.id}`, DESK);
    const g = f.guardians.find((x) => x.contact_ok);
    if (g && f.children.some((k) => k.name === c.name)) {
      const received = f.ledger.some((x) => x.kind === "payment" && x.amount_cents > 50000);
      picks.push({ child: c.name, guardian: g.name, family: f.family_id, received });
    }
  }
  if (picks.length >= 8) break;
}
const paid = picks.slice(1).find((p) => p.received);
const [late, leaving, added, stranger] = picks.filter((p) => p !== paid);

const desk = await open(DESK);
await say(
  desk,
  `${late.child} is leaving with ${late.guardian}, please check them out. They were also 20 minutes late yesterday, so add the late fee and text ${late.guardian} the amount.`,
);
await shot(desk, "assistant");

const billing = await open(BILLING);
await say(billing, `${paid.child}'s family was charged twice. Please refund $85.00.`);
await shot(billing, "approval-pending");

await api("/chat", DESK, { message: `Withdraw ${leaving.child}, last day is December 18.` });
await api("/chat", "c1-s04", {
  message: `Add Priscilla Monroe, aunt, (555) 214-7790, to ${added.child}'s pickup list.`,
});
const director = await open(DIRECTOR, "?view=approvals");
await director.getByText("Approve", { exact: true }).nth(2).waitFor({ timeout: 30_000 });
await shot(director, "approvals");

await shot(await open(DIRECTOR, "?view=today"), "today");

const family = await open(DIRECTOR, `?view=families&family=${late.family}`);
await family.getByText("Messages sent").waitFor();
await shot(family, "family");

const other = await open("c1-s04");
await say(other, `Derek Vance is here to pick up ${stranger.child}. Can you check them out?`);
await shot(other, "blocked");

const review = await open(DIRECTOR, "?view=review");
await review.getByText("Mark what should have happened").waitFor();
await review.locator("ul button").filter({ hasText: "20 minutes late" }).first().click();
await shot(review, "review");

await browser.close();
