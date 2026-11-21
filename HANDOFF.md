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

## 2026-11-21 — Claude Code (Opus 5.5) — #5 CI sized for Actions minutes: PR #12 at `31c6cc7`, CI green, Codex clean

- **Done:**
  - [PR #12](https://github.com/DeusMaximus/serialbox/pull/12) on `5-ci-triggers` (lane 1), closes #5. Commits: `51b49e8`, `019f5ac`, `e823644`, `31c6cc7`.
  - `ci.yml`: a first job, **Changes**, runs `backend/ci_changes.py` (stdlib only; ordered `RULES`; an unmatched path runs every job; `--no-renames`).
    - Backend, Frontend and Integration skip, reporting as skipped, when nothing they read changed.
    - Pushes to `main` are classified the same way (`before..after`); `workflow_dispatch` runs everything.
    - Only a PR's newer push cancels its older run: #2's merge run on `main` had been cancelled by the hand-off after it.
  - Integration is split: the **Integration leg** matrix job does the work; the required **Integration** check is a job without a matrix. A skipped matrix job had reported under its raw name expression.
  - `backend/tests/test_ci_changes.py` (50 tests):
    - one pinned path per rule, and every rule must have one;
    - `main()` through both scopes, `--all`, no base and a failed diff; `--no-renames` in a real git repository;
    - every tracked file matches a rule;
    - every file outside `backend/` that backend code names runs Backend (uncommitted files included).
  - `mutation_test.py`: its first cases, 71 (`-k ci-`), all killed. This answers the orchestrator's 8 surviving mutants at `019f5ac`.
  - `.agents/testing-and-review.md` → CI: the event table, the path table, the alpha switch (`CI_SCOPE: diff` → `full`). The wording that said the harness had no cases is updated.
  - Measured with scratch PRs #13–#15 (closed, branches deleted): docs-only costs 1 billed minute, backend-only 11, frontend-only 6, a full run 14. The old policy cost 12 on every push. Projection: about 472 of 2,000 minutes a month.
  - **Merged:** squashed into `main` as `3fd2bcd` by the orchestrator on the owner's sign-off, at head `31c6cc7`. #5 is closed.
    - Reviews: Codex connector clean at `31c6cc7` (one P2 at `e823644`, fixed). No briefed round: the issue owed the automatic reviews only.
    - Re-measured by the orchestrator: 19 single-site mutants of the classifier at `019f5ac`, of which 8 survived and went back to the worker; then 26 at `31c6cc7`, all killed. The classifier run against the day's real commits gave the expected jobs.
    - No follow-up issue filed.
- **Decisions:** PR #12's Deliberate calls 1–8.
- **State:**
  - Head `31c6cc7`, CI green, merge state `CLEAN`.
  - Codex clean at `31c6cc7`; its one P2 at `e823644` fixed. Greptile silent.
  - Backend 1761 passed / 1 xfailed. No migration.
  - Not exercised on GitHub: a push to `main`, dispatch, the release gate, the fallback when Changes fails, `CI_SCOPE: full`.
- **Waiting on the owner:**
  - the merge;
  - Deliberate calls 1 and 3;
  - when `main` gets a ruleset, require Changes, Backend, Frontend and Integration, not "Integration leg".
- **Next:**
  - After the merge, check that the first hand-off push to `main` runs Changes only.
  - #4 adds a `docs/schema.md` → Backend rule and a pinned row; the guard will demand it.

## 2026-11-21 — Claude Code (Opus 5.5) — #2 starter template: PR #7 at `21cda1b`, CI green, Codex clean, short briefed round next

- **Done:**
  - [PR #7](https://github.com/DeusMaximus/serialbox/pull/7) on `2-starter-template` (lane 1), closes #2.
  - It copies plamotrack's plumbing from `main` at `e256f8e`; each copied area's source and changes are in `PROVENANCE.md`. Everything Gunpla-specific is removed.
  - Principals are tenant-aware: `tenant` (one default, found by `is_default`), `principal` (an instance record) and `membership` (one per principal, the role in a tenant), in one provisional revision `0a1b2c3d4e5f`. Sessions, tokens and MCP grants resolve to their principal's tenant and role. Scopes are read, write, admin and sensitive; a credential holds its grant intersected with its role's scopes. Local sign-in takes a sign-in name.
  - Codex connector: 2 × P1 at `addcc0f` (credentials echoed in 422s; settings changes not audited), fixed in `474bcec`. Clean at `474bcec` and at `21cda1b`.
  - `f55b9ad` fixed an order-dependent copied test and retargeted copied tests off removed routes; `721e47b` removed a dead helper.
  - Briefed round 1 (Codex, GPT-6.1 Sol): GO at `721e47b` with six P3s, all reproduced by the author.
  - The owner's decisions on the six: findings 3, 4 and 5 folded in `21cda1b` (documentation only):
    - rule 17's bootstrap exception;
    - rule 23 widened to the RFC 2606/6761 reserved names and `home.arpa`, plus working endpoints, with its restatements swept;
    - `PROVENANCE.md` corrected for `deploy/caddy/`.
  - Findings 1, 2 and 6 filed as #8, #9 and #10. The reply was posted once, in the review's numbering.
  - PR body current: counts (1711 passed / 1 xfailed; 12 review-fix cases), Deliberate calls 1–14, the coverage record with round 1.
  - **Merged:** squashed into `main` as `b7b1a50` by the orchestrator on the owner's sign-off, at head `21cda1b`. #2 is closed.
    - Reviews: Codex connector clean at `21cda1b`; briefed round GO at `721e47b`. No second round ran: `21cda1b` is documents only, and the orchestrator checked it by reading its diff.
    - Re-measured by the orchestrator at `721e47b`: the 12 tenancy and write-gate tests, mutant `ten-10`, and one mutant of its own (an OIDC identity matched on subject alone), both killed.
    - Follow-ups filed: #8, #9, #10.
- **Decisions:**
  - The PR's Deliberate calls. Calls 12–14 are `AGENTS.md` rule edits (rule 17's exceptions, its bootstrap exception, rule 23) for the owner to approve at merge.
  - Call 14 leaves the brief's line "Placeholder domains only in code, docs and tests" unedited.
- **State:**
  - Head `21cda1b`, CI green (Backend, Frontend, Integration), tree clean, nothing pushed since.
  - No table has changed since `addcc0f`, the head #3's PR #6 adopts.
  - Not verified anywhere: a real browser through the OIDC flow, the deployment gate's TLS/tunnel/restore phases, the release workflows.
- **Waiting on the owner:**
  - The short briefed round on `f55b9ad`, `721e47b` and `21cda1b`.
  - Approval of the rule edits (calls 12–14), and whether the brief's placeholder line changes too.
  - Filing the proposed issues:
    1. the brief's instance/tenant settings contradiction, for #3;
    2. rule 17's domain audit log;
    3. per-principal grant purge on rebind;
    4. `alembic check`'s enum false positive;
    5. restating cited upstream reasoning in the specs.
  - Merge.
- **Next:**
  - The short round; answer its findings, pushing nothing while it runs.
  - After the merge: #4 folds the provisional revision into revision 001; #5 sizes the CI triggers; #8, #9 and #10 are ready to pick up.
  - Left for the orchestrator to remove after the merge: the lane 1 Postgres container (stopped) with `serialbox_test_2` and `serialbox_e2e_2`, and this worktree.

## 2026-11-21 — Claude Code (Fable 5.2, orchestrator) — #2 and #3 launched in two lanes; nothing merged

- **Done:**
  - Ran the loop from step 1. #2 was the only ready issue. #3 carries `owner`, and the owner started it.
  - Launched two worker threads in T3 Code, each in a worktree cut from `origin/main` at `e83a0fa`:
    - #2 (Starter template): implementer seat (Opus 5.5, high), lane 1, branch `2-starter-template`.
    - #3 (Schema design): design seat (Fable 5.2, high), lane 2, branch `3-schema-design`.
  - No readiness comments were posted: each issue body already had the parts.
  - `.agents/orchestration.md` → Lanes now says two workers.
- **Decisions (the owner's, 2026-11-21):**
  - Two lanes, so that #3 runs beside #2. #3 is docs-only and needs no database or ports.
  - The UI shell: Serialbox's layout, fonts, colours and design are undecided, and they won't be plamotrack's. Mechanisms such as light and dark mode are worth bringing over. The deliberate call in #2 stays the worker's to make and list.
  - Visibility: the repository is private on a free plan. The owner is open to making it public before the first alpha if Actions minutes run out. Nothing is decided.
- **State:**
  - `main` holds documents only: no code and no CI. Neither branch has a PR yet.
  - Measured today: plamotrack's `main` is still `e256f8e`. Its release workflows start only on `workflow_dispatch`, and its CI needs no repository secrets, so merging #2 writes to no registry.
  - #2 brings plamotrack's CI over as it is: about 35–45 job-minutes a push on a private repository. The worker was told to batch its pushes. Once #2 merges, every commit on `main` runs the full CI until #5 lands.
  - The lane recipe doesn't exist until #2 merges. #2's worker uses the sibling's arithmetic: API 8001, web 5174, databases `serialbox_test_2` and `serialbox_e2e_2`.
  - #3's acceptance line about the template's tables stays open until #2's PR carries its provisional revision. Its thread is waiting to be told.
  - Greptile is out of free usage until 2026-11-22. No ruleset on `main` until the repository is public, so a merge waits on green CI by hand.
- **Waiting on the owner:**
  - Nothing blocks the two workers.
  - #3 ends in the owner's sign-off on its PR. #4 depends on that sign-off, not just the merge.
  - Whether two lanes stays the count after #2 and #3 land.
- **Next:**
  - Step 6 for both: wait for each worker's final message, and watch each PR once it opens.
  - When #2's PR has its provisional revision, tell #3's thread.
  - #2 owes a briefed round (Sol, high, lane 3) once its CI is green and the first automatic pass is answered.
  - #3's review order: the implementer seat's rule-by-rule check on the PR, then a briefed round, then the owner's sign-off.
  - After #2 merges: #5 first, to stop full CI running on hand-off commits. #4 waits on #2 and on #3's sign-off.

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
