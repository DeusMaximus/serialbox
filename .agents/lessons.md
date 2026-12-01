# Lessons — the case histories behind the rules

Each entry records what a defect cost, what a test missed and why, or what a review
round found that a green suite didn't. Keep each one short, with its issue and PR
numbers. The full account lives in the hand-off entry it points at
(`.agents/handoff/YYYY-MM.md`, found with `grep -n '^## YYYY-MM-DD'`). `AGENTS.md`
states the rules these lessons produced and `testing-and-review.md` states the
procedure. This file says why.

**Append-only.** Add each entry under the heading it belongs to. Keep headings stable,
so links from `AGENTS.md` and from PR threads keep resolving. Don't rewrite an entry
when a later one supersedes it: add the later one and say so.

The process here came from two sibling projects, but their case histories stay
there. This file holds only what happened in this repository, and it's empty until
the first lesson.

---

## Reviews and rounds

### A design chased through the automatic review (#3, PR #6, 2026-11-21)

**What it cost.** The schema design took eleven Codex connector passes, one
implementer's check and five briefed sessions (three verdict rounds, a design review
and a short round) over about six and a half hours, and stopped once on a usage limit.
The starter template, 47,000 lines of code, took a little over four hours the same day.

**What happened.** Seven of the eleven automatic passes found something, ten findings
in all, and each landed in the place the last fix had touched: the cost of a split
warranty-replacement kit, then the currency label on the fix for that, then the query
written to fix that. No pass named a cause. The first briefed round did say the
recurrence was the signal. The answer to it was a structural patch, and the next pass
found two more.

**Why it looped.**
- **The automatic review set the pace.** The worker brief said to ask the connector
  again after every fix, and the orchestrator waited for each pass to be answered
  before starting a briefed step. Five passes ran before anyone read the whole
  document.
- **A pass names a defect and never a cause.** On the two code PRs that day, which had
  suites, the connector converged in three and four passes. A design has no suite, so
  every pass finds the next local defect.
- **A verdict brief asks for defects and gets them.** The loop ended with a brief that
  asked for the root cause, alternatives tried on rows, and what could leave scope.
- **The orchestrator's loop-stops offered bigger patches.** It stopped three times.
  Twice its recommendation was a larger fix at the same level, and the last of those,
  a generated check, the design review judged not enough.
- **Scope questions reached the owner with the finished document.** The first PR held
  3,700 lines and ten questions together. One answer described the simpler design the
  work ended on, after the complex one was written.
- **The bar was the whole contract.** Two rounds said NO-GO partly over rules only a
  service can hold, which the migration never touches. A review can't prove a design
  complete.
- **The author's harness proved less than it looked.** It generated the document and
  tested it from one source. Its 64 probes, and the orchestrator's re-run of them,
  passed a CHECK that accepts a missing date on eleven dated facts. Later its own
  invariants were empty on a state where a USD 100.00 device totalled AUD 180.00.

**What was actually wrong.** The allocation of a purchase was stored twice: as a tree
of money on the receipt rows, each share carved from its parent's, and again as
physical lineage. Every write had to keep the two in agreement, in two denominations,
and a correction moved a subtree. The design review found it at `bd4c867`. A generated
check written before the decision failed 275 of 400 random sequences on that design.

**What ended it.**
- The owner asked whether the PR was relying on the automatic review. It was.
- The owner took redistribution (kit splitting, and a known amount on a harvested
  factory part) out of M1, as #16. The mechanism went with it, and the next round's
  findings were no longer about cost.
- The owner set the bar at what revision 001 creates. The next round was GO.
- The last two P3s were carried to #4 as a note, not folded, so the head stopped
  moving.

**The rules it produced.**
- The Codex connector gets two passes on a PR. Two knockbacks in a row turn the PR
  over to a briefed round (`testing-and-review.md` → "Which reviewer"; `AGENTS.md` →
  Workflow).
- A briefed step never waits for a clean pass. A recurrence gets a diagnosis brief,
  and a loop-stop's options always include a scope cut and a diagnosis
  (`orchestration.md` → "Briefed rounds", steps 1, 6 and 7; `review-brief.md` → "The
  diagnosis brief").
- A design-seat issue names its bar at triage and delivers its questions before its
  document (`orchestration.md` → "A ready issue", "A design-seat issue").
- A harness that generates an artefact and tests it from one source is evidence of
  consistency only (`orchestration.md` → "Verifying a result").

The full account is in the hand-off entries of 2026-11-21 for #3 and for the
orchestrator's session, and on PR #6's thread: the design review is
https://github.com/DeusMaximus/serialbox/pull/6#issuecomment-7062078655 .

## Tests and what they are driven with

### A runtime check that sent one kind of request (#35, PR #52, 2026-12-01)

**What was missed.** The route walk's check for a body read that no inventory entry
declares sent each bodiless route a JSON body and watched `Request.stream`. A handler
that reads `request.form()` passed it: Starlette reads the stream for a form only on a
form's content type, and the same handler does read a credential sent form-encoded. The
check's docstring listed `form()` as covered. The author's probe (a handler calling
`request.json()`), 22 mutants, CI and the Codex connector's opening pass were all green.

**Why.** The probe was written from the check's mechanism (every read goes through the
stream) and not from the list of ways a handler can read a body. One reader was driven,
and the others were asserted in a sentence.

**What found it.** The orchestrator's verification wrote one probe for each reader on its
own: a dependency calling `body()`, a handler iterating `stream()`, `form()`, the ASGI
`receive`, and a read behind an early return. Two were not refused, and the last is a
limit the PR already stated.

**What it changed.** No rule. `AGENTS.md` → "Writing the test" already says to list what
the field can hold before writing assertions: here the field is the reader, and the list
is the framework's. The fix (`f5ef367`) sends a JSON, a form and a multipart body and also
watches `Request.receive`. The account is in the hand-off entry of 2026-12-01 for #35.
