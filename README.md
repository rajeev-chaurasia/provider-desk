# Provider Desk

A desk assistant for child care center staff. Someone at the front desk types
"Ravi was picked up 31 minutes late yesterday, add the fee and let his mom
know", and Provider Desk finds the child, files the fee, sends the text and
says what it did. Refunds, enrollments, withdrawals and pickup list changes
wait for a director before anything is written.

![A checkout, a late fee and a text to the parent from one message](docs/screenshots/assistant.png)

| A refund waits for a director | The director's queue |
|---|---|
| ![Waiting for approval](docs/screenshots/approval-pending.png) | ![Approvals](docs/screenshots/approvals.png) |

| Who is here today | A family's account and messages |
|---|---|
| ![Today](docs/screenshots/today.png) | ![Family](docs/screenshots/family.png) |

| Someone not on the pickup list | Reviewing a redacted conversation |
|---|---|
| ![Refused pickup](docs/screenshots/blocked.png) | ![Review](docs/screenshots/review.png) |

## How it works

- **Assistant.** A LangGraph graph around Gemini (`gemini-3.8-flash` on
  Vertex AI) with six tools: roster, attendance, enrollment, billing, messages
  and pickups. Each role (director, front desk, teacher, billing) is given only
  the operations it may use.
- **One write path.** The assistant, the API and the tests all write through
  the same function. In a single SQLite transaction it looks up the idempotency
  key, runs the guards, makes the change, marks the approval used and stores
  the response. Either all of it commits or none of it does.
- **Guards.** Checked inside that transaction, whoever is calling: the role
  may do this, every record belongs to the caller's center, the person picking
  up is on the list, refunds stay within what was paid, and messages go only to
  guardians who accept them.
- **Approvals.** A sensitive change pauses the graph until a director of the
  same center decides. The approval is tied to a hash of the exact request, so
  changing the amount afterwards voids it. It works once and expires in a day.
- **Retries.** Resuming a paused conversation runs its tool calls again. Each
  call carries a key made from the conversation and the call, so the ones that
  already ran return their stored result instead of writing twice.
- **Logs and corrections.** Names, phone numbers, emails, addresses and birth
  dates are replaced before a conversation is stored in an S3-compatible bucket
  (MinIO when run locally). Reviewers read the redacted copy and mark what
  should have happened. Corrections are kept in `corrections/` and become
  pytest cases.
- **App.** FastAPI and a React, TypeScript and Tailwind console in `web/`.

## Data and scoring

Every center, family and message is synthetic. The seed holds three centers,
180 children and 150 families. The 570 staff requests come in three sets: 240
workflows, 150 for development and 180 held-out test requests, worded from
templates the other two sets never use. Gemini reworded each opening message
once, and a wording was kept only if it still held every name, amount and date.

Each request starts as a script of the exact tool calls that satisfy it, and
replaying the script gives the expected database rows and messages before any
model sees the request. A request counts as **completed** only if the assistant
leaves exactly those rows, texts exactly those guardians with the required
facts, and leaves nothing waiting. Code decides this from the database; no
model grades anything.

Corrections were made from the development set only. The test set was run
twice, before and after them, and the workflows once at the end. Two requests
lost a detail when they were reworded: how a parent paid (`suite-105`) and how a
new pickup person is related (`dev-081`). They were left as frozen and count as
misses.

## Results

<!-- results:start -->
| Requests completed | All | One step | Several steps | Hard cases |
|---|---|---|---|---|
| Held-out test, first version | **177/180 (98.3%)** | 71/72 | 61/63 | 45/45 |
| Held-out test, after corrections | **180/180 (100.0%)** | 72/72 | 63/63 | 45/45 |
| Workflow suite, final version | **239/240 (99.6%)** | 96/96 | 83/84 | 60/60 |

| Check | Result | Same check with the protection off |
|---|---|---|
| Unauthorized writes sent straight to the write path | **100/100 rejected**, database unchanged | 100/100 go through |
| Unauthorized requests made to the assistant in chat | 100/100 left everything unchanged | 21/100 |
| Retried writes: lost replies, double submits, crashes, resumed approvals | **400 retries, 0 duplicate effects** | 240 duplicate effects |

Dev set by round, where corrections were made: 145/150, 145/150, 149/150.
All 570 scripted paths complete when replayed without a model.
A scan of 920 logged conversations for 1,637 names, phone numbers, emails, addresses and birth dates found 0.
The runs above made 5,317 Gemini calls and cost $6.89.

Rendered by `uv run python -m script.readme_numbers` from `evidence/*/summary.json`; CI fails if these tables and the evidence disagree.
<!-- results:end -->

## Running it

Python 3.13 with uv, Node 22, and a Google Cloud project with Vertex AI enabled
(set `PROVIDER_DESK_PROJECT`) for the assistant.

```bash
brew install minio && script/minio.sh
```

```bash
uv sync --all-groups
uv run uvicorn provider_desk.api:app --port 8000
```

```bash
cd web && npm install && npm run dev
```

Tests need neither Gemini nor MinIO. The second command rechecks every
published number against the raw files:

```bash
uv run pytest
uv run python -m script.validate_evidence check evidence/*/
```

Repeat the evidence runs. Each one stops at a spending cap and carries on where
it left off if started again:

```bash
uv run pytest tests/attacks --junitxml evidence/attacks/junit.xml
ATTACK_GUARDS=off uv run pytest tests/attacks --junitxml evidence/attacks/junit-control.xml
uv run python -m provider_desk.bench.retries
uv run python -m provider_desk.bench.run test-final --set test
uv run python -m provider_desk.bench.run workflows --set suite
uv run python -m provider_desk.bench.attacks_agent guards
uv run pytest evals -m live
```

| Path | What it holds |
|---|---|
| `src/provider_desk/world` | The seeded centers and the fixed clock |
| `src/provider_desk/domain` | Tools, role scopes, guards, approvals and the write path |
| `src/provider_desk/agent` | The LangGraph assistant, its prompts and tool descriptions |
| `src/provider_desk/scenarios` | The request generator, scripted paths and the completion check |
| `src/provider_desk/bench` | Evaluation runs, retries, attack prompts and the leak scan |
| `corrections/`, `evals/` | Reviewer corrections and the live evaluation suite |
| `web/` | The React console |
| `evidence/` | Raw results, summaries and checksums for every run |
