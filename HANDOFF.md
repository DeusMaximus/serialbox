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

## 2026-11-21 — Claude Code (Fable 5.2, orchestrator) — #2, #3 and #5 merged; the automatic review gets two passes; nothing in flight

- **Done:**
  - Merged on the owner's sign-off, each squashed at its reviewed head: #2 (PR #7, `b7b1a50`), #5 (PR #12, `3fd2bcd`), #3 (PR #6, `236b132`). Each has its own entry below or in the archive.
  - Filed at the owner's word: #8, #9, #10 (the starter template's review follow-ups, M0), #11 (historical spending, no milestone, `owner`), #16 (redistribution, M2).
  - Posted on #4: what it now has to carry (its comment of 2026-11-21).
  - Process, agreed with the owner after a walk-through of #3 and committed as `d7c8764`: the Codex connector gets two passes on a PR; two knockbacks in a row turn it over to a briefed round; a recurrence gets a diagnosis brief; a design-seat issue names its bar and asks its questions first. The case is `.agents/lessons.md`, the first entry there.
  - Each reviewer's measured record is started in `.agents/testing-and-review.md` → "Which reviewer".
- **Decisions (the owner's, 2026-11-21):**
  - Two lanes. Whether two stays the count was never answered: ask before running two again.
  - Redistribution left M1 (#16), and a schema document is judged on what revision 001 creates.
  - `AGENTS.md` rules 17 and 23 were edited through PRs #7 and #6.
  - Visibility stays private for now. #5 projects about 470 of 2,000 Actions minutes a month, so nothing forces the question.
- **State:**
  - `main` is green. It holds the starter template, the schema spec and the CI policy. A docs-only push runs the Changes job alone.
  - Nothing is in flight. No PR is open, both lanes are free, and no worktree or lane database is left.
  - The main checkout owns the shared Postgres container (`serialbox-db-1`), stopped at session end with its volume kept. Its `.env` is in the main checkout. Start it with the command in `AGENTS.md` → Commands before launching a worker.
  - Scratch kept in `.dev/`: the schema harness (`.dev/3/schema-check/`, which rebuilds `docs/schema.md`), every review and its brief (`.dev/2/`, `.dev/3/`).
  - `AGENTS.md` still opens with "Nothing is built yet", which stopped being true at `b7b1a50`. Not edited: it is the owner's wording.
  - Greptile's free usage returns on 2026-11-22. It posted on nothing today.
- **Waiting on the owner:**
  - A milestone for #11.
  - Follow-ups proposed by workers and not filed, none blocking:
    - M1's predicate list as a tracking issue (the ten rules `docs/schema.md` leaves for M1);
    - the rule 17 declarations owed by M1's three scheduled writers;
    - claiming creates the administrator's person once `people` exists;
    - a second database role, so the audit log is append-only by privilege;
    - how the CSV format recognises a row with no external reference on re-import;
    - M1 fixtures from the six worked examples;
    - port occupancy for uplinks (M2);
    - `recovery rebind-oidc` purges every principal's MCP grants (M3);
    - a sentence under the brief's stage table saying a stage is set by a person, never by a move.
  - Two defects copied from plamotrack that it still has: a credential echoed by an over-long value in a 422, and the order-dependent refusal-budget test.
  - Whether `AGENTS.md` rules 2 and 18 should say splitting a kit is M2's.
- **Next:** the loop from step 1, under the new rules.
  - Ready: #4 (`briefed-review`, implementer seat, both dependencies met), #8 and #9 (`briefed-review`), #10.
  - A first wave I would propose: #4 in lane 1. It adds the migration, so nothing else that adds one runs beside it. #8, #9 and #10 each touch different files from #4 and from each other.
  - #4's brief needs these facts: the note on the issue; the classifier rule it owes for `docs/schema.md`; that the harness in `.dev/3/` is the author's artefact and the document is the contract.

## 2026-11-21 — Claude (Fable 5.2) — #3: the schema spec, GO at 943b87d, final head fac6c26
- **Done:** PR #6 at `fac6c26`: `docs/schema.md`, the M0 schema spec. 55 tables, every
  rule mapped to a constraint, an invariant query or a named M1 obligation, six worked
  examples, 16 invariants each printed as SQL with a read set. Three briefed rounds
  (NO-GO, NO-GO, GO under the owner's revision-001 bar at `943b87d`) and a design
  review of cost. `main` merged at `00abf95` as `581eda0`; round 3's four P3s fixed at
  `fac6c26`. Thirteen brief lines and `AGENTS.md` rule 17 edited, each listed in the PR
  body with before and after.
  - **Merged:** squashed into `main` as `236b132` by the orchestrator on the owner's
    sign-off, at head `fac6c26`. #3 is closed. The sign-off is recorded on PR #6 as a
    comment, because #4 depends on it.
    - Reviews at the final head: Codex connector clean at `fac6c26`; a short briefed
      round on the two commits since the GO returned GO, with two P3s.
    - Re-measured by the orchestrator at `fac6c26`, from a copy of the harness in a
      database of its own: the rebuilt document equals the committed one; 150 of 150
      probes; 16 invariants empty on the examples; pve02 AUD 1,767.00 before and after;
      ATLAS AUD 4,499.00.
    - Carried to #4 as a comment on that issue: the two P3s (a nested array still
      passes as a select option; the manifest version check refuses `1.0`), a proposed
      digest-shape check, the `alembic check` false positive, and the CI rule #4 owes
      for `docs/schema.md`.
    - Filed during the work: #11 (historical spending) and #16 (redistribution, M2).
- **Decisions:** the owner's, all 2026-11-21: Q1 to Q14 (Q8 and Q14 revised);
  redistribution (kit splitting, allocating a factory part's cost) is M2's, #16;
  historical spending is #11; the invariant list is what is known at sign-off and M1
  adds what building finds; the rule 17 edit. Mine, in the PR body under Deliberate
  calls 30, 32 and 33: shares are flat and hold no snapshot; four second copies of a
  fact removed; about thirty single-row checks; three predicates and three S10 branches;
  a device leaving a system is proposed its old root's assignee.
- **State:** docs only, CI green (since #12 a docs-only change runs no suite).
  Scratch check at `fac6c26`: 155 foreign keys, 197 checks, 104 unique indexes; 150 of
  150 probes; 16 invariants, 89 read-set columns matching; 51 replays; pve02 AUD
  1,767.00 before and after, ATLAS AUD 4,499.00. The harness is in
  `.dev/3/schema-check/` and rebuilds the committed document byte for byte. Nothing
  enforces an invariant yet: that is M1's service layer.
- **Waiting on the owner:** sign-off and merge of PR #6, with the brief lines, the
  rule 17 edit (one sentence reworded after approval, by round 3's finding 4) and the
  Deliberate calls above. Whether `AGENTS.md` rules 2 and 18 should say splitting is
  M2's. Q1a is M4's.
- **Next:** the short round on `581eda0` and `fac6c26`. Then #4 builds revision 001
  from this document: the appendices are its literal lists, and "Left for M1" in the
  invariants section is M1's list of predicates still to write.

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
