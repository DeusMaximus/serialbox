# Session hand-off log

Every agent session that changes this repo adds an entry **at the top** (newest first)
before it finishes. The next session may be a different agent or model with no shared
context, and possibly a small context window, so this file stays short:

- **It holds the five most recent entries.** After adding yours, if there are more
  than five, move the oldest to the top of `.agents/handoff/YYYY-MM.md` (the month in
  the entry's date), verbatim, in the same commit. Never edit or summarise an entry on
  the way out.
- **Entries are about 60 lines at most, and they carry state:** what was done, what
  was decided, what is half-finished or broken, what comes next. A *lesson* (the trap
  a test fell into, what a review round found and why it was missed) goes under its
  own heading in `.agents/lessons.md`, and the entry links to it in one line.
  *Procedure* that changed (how to run a check, which reviewer for what) is edited into
  `.agents/testing-and-review.md`, not narrated here.
- **The newest entry is self-sufficient about live state.** If something from an older
  entry is still true and still matters (an in-flight decision, known breakage, a
  sequencing constraint), restate it or link to it. Older entries in this file are
  history, and rotation will drop them, so nothing live may depend on one.

Older entries live in `.agents/handoff/YYYY-MM.md`, verbatim, newest first. Don't read
an archive file whole. To find something:

```bash
grep -n '^## ' .agents/handoff/*.md      # every archived title, with its date
grep -rn '#123' .agents/handoff/         # every mention of an issue or PR number
```

then read the entry that matched.

Template:

```markdown
## YYYY-MM-DD — <agent (model)> — <short title>
- **Done:**
- **Decisions:**
- **State:** (tests? migrations? anything half-finished?)
- **Waiting on the owner:**
- **Next:**
```

---

## 2026-11-21 — Claude Code (Opus 5.5) — PR #1 merged; M0 filed as #2–#5, with labels and milestones

- **Done:**
  - PR #1 (the bootstrap) merged into `main` as `b6a4569`, a merge commit, by the owner. The branch is deleted.
  - Created, at the owner's word:
    - labels `briefed-review` and `owner`;
    - milestones M0 to M4 (numbers 1–5), each described from the brief's Scope;
    - four M0 issues, filed verbatim from the drafts, each in readiness shape.
  - The M0 issues:
    - [#2](https://github.com/DeusMaximus/serialbox/issues/2) Starter template (`briefed-review`)
    - [#3](https://github.com/DeusMaximus/serialbox/issues/3) Schema design (`briefed-review`, `owner`; design seat)
    - [#4](https://github.com/DeusMaximus/serialbox/issues/4) Migration 001 (`briefed-review`; depends on #2, and on #3 closed and signed off)
    - [#5](https://github.com/DeusMaximus/serialbox/issues/5) CI (no label; depends on #2)
  - `.agents/testing-and-review.md` now cites #2–#5 by number instead of by title.
- **Decisions:** none new. The previous entry's decisions stand.
- **State:**
  - `main` holds documents only: no code and no CI.
  - The Codex connector is on: it reviewed PR #1 at `1f56263` and found nothing. A re-review was requested at `830ccde`; whether it posted before the merge wasn't checked.
  - Greptile is on but out of free usage until 2026-11-22, so no Greptile pass is expected before then.
  - No ruleset on `main`, and none until the repository is public (the owner's call, 2026-11-21: a private repository on this plan can't have one). Until then nothing enforces required checks, so a merge waits on green CI by hand.
- **Waiting on the owner:**
  - Before #3 starts: it carries `owner`, so an orchestrator asks before starting it.
- **Next:** an orchestrator session (Fable 5.2) from `.agents/orchestration.md` step 1.
  - #2 is ready: it has no dependencies and no `owner` label, so it goes first, on the implementer seat in lane 1.
  - #3 follows on the design seat, once the owner says go. It could run beside #2 only if the owner raises the lane count to two.
  - #4 and #5 wait on #2. #4 also waits on #3's sign-off.

## 2026-11-21 — Claude Code (Opus 5.5) — bootstrap: process documents, agent rules and four brief fixes on `0-bootstrap` (PR #1); M0 drafted, not filed

- **Done:**
  - [PR #1](https://github.com/DeusMaximus/serialbox/pull/1) on `0-bootstrap`, cut from `main` at `6560779`, is open for the owner to merge. It holds:
    - `AGENTS.md`, with `CLAUDE.md` symlinked to it;
    - this file, `LICENSE` (MIT, holder line as plamotrack's, 2026) and `.gitignore`;
    - `.agents/README.md`, `orchestration.md`, `review-brief.md`, `testing-and-review.md`, and `lessons.md` (header only);
    - four edits to `docs/brief.md`, listed in the PR's Deliberate calls.
  - No application code was written.
  - The process is adapted from plamotrack's `main` at `e256f8e`, with parts from TLG-IPAM's `main` at `0291ce4`. Everything specific to either sibling was left out. The stack in `AGENTS.md` was confirmed against plamotrack at `e256f8e`.
  - `AGENTS.md` → Rules: 1–15 are the brief's invariants, numbered as the brief numbers them, and 16–23 are the architecture carried over. Rule 23 allows `serialbox.dev`, the project's own domain, wherever the public site is meant.
  - M0 is drafted in `.dev/bootstrap/m0-issues.md` (gitignored, in the main checkout): the labels, the milestone descriptions for M0–M4, and four issues in readiness shape: *Starter template*, *Schema design*, *Migration 001* and *CI*.
- **Decisions (the owner's, 2026-11-21, relayed on PR #1):**
  - The template copies **plamotrack's** MCP OAuth. TLG-IPAM's built-in OAuth server is specified in its v0.2 but not built, so there was nothing to copy. The first draft's comparison-and-stop step is gone. Per-user MCP grants are M3's work, and TLG-IPAM's design is worth reading then.
  - The brief now says "Docker images run with Compose" in both places, and the Action1 row gives a reason that isn't about the author's own setup. The sibling mentions in the brief stay for now.
  - The template's tables go in a provisional revision. Their design (tenants, principals, memberships, tokens) belongs to *Schema design*, and *Migration 001* folds them into revision 001.
  - *Schema design* states that a draft touching a live record is checked against that record's live state at confirm, under the write gate, and that the preview shows the change.
  - Whether the write gate is per tenant stays a question in the template issue: one global gate is fine, provided callers reach it through a function that could take a tenant.
  - The roster is the owner's, dated 2026-11-21, with one lane.
- **State:** documents only, so there are no tests and no CI. `.agents/testing-and-review.md` cites M0 issues by title; replace each title with its number once the issues are filed.
- **Waiting on the owner:**
  - Merge PR #1.
  - Create the labels `briefed-review` and `owner`, and the milestones M0–M4.
  - File the four M0 issues.
  - Enable the Codex connector and Greptile on this repository.
  - Decide whether `main` gets a ruleset. On a private repository that needs a paid plan, so check the account's plan.
- **Next:** once the issues are filed, an orchestrator session (Fable 5.2) from `.agents/orchestration.md` step 1. *Starter template* goes first, on the implementer seat. *Schema design* follows it on the design seat. It is docs-only, so it could run beside the template, but only if the owner raises the lane count to two.
