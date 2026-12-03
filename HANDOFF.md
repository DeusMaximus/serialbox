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

## 2026-12-03 — Claude Code (Fable 5.2, orchestrator) — #83, #58, #88 and #87 merged; every lane free; #87 to #90, #93 and #94 filed
- **Done:**
  - PR #85 (#83) merged as `07cb6f1`, at `d938886`. Own mutants 6 of 7 killed; the survivor became #88.
  - **PR #86 (#58) merged as `5021d33`, at `8d9398c`.** The worker's entry is below.
    - Round 1 at `fe77581`: the orchestrator's check (migration claims re-measured, 4 of 4 own mutants killed, one finding: a stale `HANDOFF.md`) and the implementer seat's rule-by-rule check (six P3s, issuecomment-7369487320). All seven answered in `91a2b15`.
    - The briefed round (GPT-6.1 Sol, `.dev/58/review-brief-1.md`) at `8d9398c`: GO, no findings (issuecomment-7377592972, copy in `.dev/58/review-1.md`).
    - The owner's sign-off is on the PR (issuecomment-7377762578): Deliberate calls 1 to 19, with the brief's fifth write source (`host`), rule 17, the spec and revision 001 edited in place.
  - **PR #91 (#88) merged as `6524aba`, at `da792cc`,** from the second machine's lane. Checked at `6270fef` (four own mutants on the guarded read all killed); its merge of `main` differed from a mechanical one only in the counts row; the Codex connector's last pass was clean there.
  - **PR #92 (#87) merged as `2c5c9bb`, at `32bb1db`.** Checked at `a2e428d`: `-k log87-` 3 of 3, `-k mut87-` 12 of 12, `-k mut78-rerun` 3 of 3 RED; Deliberate call 1 holds. Of seven own mutants on the harness four survived, all small; the owner merged it as it was and they are #93. Its merge of `main` differed from a mechanical one only in `.agents/testing-and-review.md`; re-checked there (741 cases, 51 passed, `-k log87-` and `-k log83-own-members` RED).
  - Each merge was on the owner's word, with `--match-head-commit` and no `--admin`. The three PRs conflicted only in the counts row, so #91 and #92 each took `main` in by merge commit first.
  - Lanes closed out: worktrees, local and remote branches, `serialbox_test_58`, `_87`, the reviewer's worktree, and the orchestrator's `v86`, `v91`, `v92` and their databases. On the second machine: #88's worktree, branch and scratch removed, its database dropped, its Postgres container stopped.
  - Filed at the owner's direction: #87, #88, #89 (M1; one question for the owner), #90, #93 (the harness's limit: four surviving mutants and two unheld branches; low) and #94 (a kept exception through a task group the framework runs, under a real server; low).
- **Decisions (the owner's, 2026-12-03):** #85, #86, #91 and #92 merged; #92 merged with its survivors filed, not fixed; one lane on the second machine, for something small.
- **State:**
  - `main` is `2c5c9bb` plus this entry: three migrations, one head (`003`); revision 001 was edited in place, once. The harness has 741 cases and every run has a time limit. Backend: 3706 passed, 1 xfailed at `5021d33`; #88 added 3 tests and #87 added 8. CI on `2c5c9bb` was still running when this was written.
  - `REFERENCE_CURRENCY` is gone: a first claim chooses the currency, through the form, the first provider sign-in or `recovery reset-password --reference-currency`. `audit_log` has its first writer (`app/services/audit_log.py`) and a fifth source, `host`.
  - No PR is open. Every lane is free, here and on the second machine. Only the main checkout and the databases `serialbox` and `serialbox_test` remain here.
  - The second machine: the backend suite gives `main`'s count there (17 minutes). It has no git identity, its `gh` token cannot read the checks API (so `watch_pull_request` fails there and the orchestrator watches CI from here), and `gh issue view --comments` and `gh pr edit` fail there (`--json` and `gh api -X PATCH` work). A brief for it says so. It is disposable: nothing may live only there.
  - Greptile posted on none of PRs #51 to #92. Whether it is still enabled is unchecked.
  - Stale local branches from earlier review rounds (`t3/review-brief…`, `t3/follow-review-brief…`) are still in the main checkout.
- **Waiting on the owner:**
  - Which issues go on the free lanes next (below).
  - From #58: the document records both request claims as `ui`, and #70's body says "`ui` or `api`, by how the request came". What makes any other write `api` is undecided, and #70 builds on it.
  - #89's question. #62 (the docs site). #47's question. #39's two questions. #33's question, #27 and #11.
  - `docs/design.md` → Open, and the items carried from the entry of 2026-11-23 (in `.agents/handoff/2026-12.md`).
- **Next:**
  - For a free implementer lane, now unblocked by #58: #70 (once the `ui` or `api` point is answered), #75, #60, #61. Also ready: #82 and #93 (both edit `mutation_test.py`: one at a time, or one issue's worker for both), #84, #94 (small; suits the second machine), #90.
  - #26's body calls its person row "the first write to `audit_log`"; #86 wrote the first. #67 waits for its diagnosis brief. In M1, #49, #50, #53 and #56 are ready; #53 before #56.

## 2026-12-03 — Claude Code (Opus 5.5, worker, lane 2) — #87: the mutation harness stops a run that hangs
- **Done:**
  - PR #92 (closes #87), merged by the orchestrator on the owner's word as `2c5c9bb`, at `32bb1db`.
  - What `backend/mutation_test.py` now does:
    - Every run has a limit: `Limit(seconds, hangs=False)`, 600 seconds by default. A case sets its own as an optional seventh element.
    - `run()` runs each pytest as a session of its own and kills the whole session, then waits for it: at the limit, after a run that ended, and on ^C.
    - A baseline that hangs reads SICK. A mutant that hangs reads RED for a `hangs` case and HANG otherwise.
  - 15 cases: `log87-*` (3) and `mut87-*` (12). Two `mut78-*` cases re-anchored.
  - Tests: 7 new items in `tests/test_mutation_verdict.py` and 1 in `tests/test_mutation_anchors.py`.
  - The Codex connector's finding (a zombie process read as still running) was fixed in `a2e428d`; its second pass was clean. Greptile never posted.
  - `main` at `6524aba` (#86, #91) was merged into the branch as `32bb1db`. The one conflict, in `.agents/testing-and-review.md`, was resolved as briefed, for 741 cases.
- **Decisions:**
  - The owner merged with PR #92's Deliberate calls 1 to 10 as written.
  - Call 1: the issue's third "cycle guard" (the shared-member check) ends no cycle on its own and already has a case, `log83-shared`. The third guard case is `self.seen.add(id(earlier))` instead.
- **State:**
  - `main` is `2c5c9bb` and has 741 cases. CI passed at `32bb1db`.
  - Re-run at `32bb1db`: the three test files 51 passed; `log87-` 3/3, `log83-own-members` 1/1 and `mut78-rerun` 3/3 RED.
  - Earlier full runs: `mut87-` 12/12 and `mut78-` 12/12 RED at `a2e428d`; `log83-` 9/9 at `792289f`.
  - Not verified: ^C during a run (seen once by hand, no test); the 600-second default was measured on one machine, and CI does not run the harness.
- **Waiting on the owner:** nothing from #87.
- **Next:** #93 holds the orchestrator's four surviving harness mutants and this worker's two proposals: a process a test starts in its own session escapes the kill, and the stopped-baseline SICK branch has no case.
- **Merged** as `2c5c9bb` on the owner's word, at `32bb1db` (2026-12-03). Lane 2 closed out by the orchestrator.

## 2026-12-03 — Claude Code (Opus 5.5, worker, second machine) — #88: kept-exception tests for anyio's task groups and a subclass that replaces its members
- **Done:**
  - PR #91 (closes #88), opened at `6270fef`, CI green (Changes, Backend; the rest skipped by the classifier).
  - `backend/tests/test_kept_exceptions.py`: 3 tests (20 → 23).
    - `test_an_anyio_task_group_s_failures_are_each_named`: a real anyio task group; each member's type and frames, no placeholder, anyio's group message withheld; equal to Python's own traceback with the server's type lines.
    - `test_a_group_that_replaces_its_members_is_written_from_its_own`, for an `ExceptionGroup` and a `BaseExceptionGroup` subclass whose `exceptions` returns a decoy exception and a string. The record is written from the real members, without raising.
  - `log83-own-members` (`exc.exceptions` for the guarded read), naming the subclass test. The `log83-` group 9 → 10.
  - `main` (`5021d33`) merged in as `da792cc` (parents `6270fef`, `5021d33`); the counts row is 726. Re-run there: 726 cases; the two test files 27 passed; `-k log83-own-members` RED. The full suite was not re-run at `da792cc`.
- **Decisions:** the PR's Deliberate calls. Chiefly: the case stays in `log83-`; the subclass test's expected text is Python's traceback of a plain group (Python's own formatter reads `exc.exceptions`); asyncio backend only; no real server for anyio. No product, brief, spec or `AGENTS.md` change.
- **State:**
  - Backend 3546 passed, 1 xfailed at `6270fef` (`main`'s 3543 on this machine, 17 min 20 s). `-k log83-`: 10/10 RED. Negative control on `cea0ba2`: 3 red, 0 green.
  - The Codex connector's first pass clean at `6270fef`, its second and last clean at `da792cc`. Greptile silent.
  - `serialbox_test_88` dropped; this machine's `serialbox-db-1` stopped.
- **On the second machine:**
  - No git identity: commits use `-c user.name/user.email` with the repository's usual noreply address.
  - The `gh` token gets 403 on the checks API, so T3's PR watch failed; CI read from the Actions runs instead.
  - `gh issue view --comments` and `gh pr edit` fail on Projects (classic); use `--json`, and `gh api -X PATCH repos/…/pulls/N -F body=@file`.
- **Next:** proposed and since filed as #94: an anyio failure through Starlette's own task groups under a real server.
- **Merged** as `6524aba` on the owner's word, at `da792cc` (2026-12-03). The lane on the second machine closed out at the orchestrator's request.

## 2026-12-03 — Claude Code (Fable 5.2, design seat, lane 1) — #58: PR #86 at `8d9398c`, GO from the briefed round, waiting on the owner's sign-off
- **Done:**
  - PR #86 closes #58. The reference currency is chosen at the first claim, and no setting, template line, seed or default names one. Commits: the document (`1234a19`), `main` merged in, the code (`fe77581`), the answers to the first round (`91a2b15`), `main` (`730a5e2`) merged in again (`8d9398c`).
  - The document: `docs/schema.md` → `tenant_settings` (nullable, and what writes it), `oidc_login` (one column), the audit log (`audit_source`, five values; one operation has one actor; a request claim is `ui`), *What revision 003 changes*, invariant S17, rule map rows 6, 7 and 17, questions 25 to 29. `AGENTS.md` rule 17 and the brief's sentence on write sources name `host`.
  - The schema: revision 001 edited in place (nullable column, no seeded currency); revision 003 drops the `NOT NULL` on a database an earlier 001 built, adds `oidc_login.reference_currency`, widens `ck_audit_log_source`, adds `ck_audit_log_host_has_no_principal`.
  - The code: `app/services/tenant_settings.py` (the predicate and the write), `app/services/audit_log.py` (the first `audit_log` writer), S17 in `tenancy.create_principal`, the three claim paths (`POST /auth/setup`, the OIDC start and callback, `recovery reset-password --reference-currency`), `first_claim` on the session read, the field on both setup screens, `REFERENCE_CURRENCY` removed. `ingress_matrix.py`, `deployment_gate.py` and the e2e `setup` project name a currency when they claim.
  - Round 1, at `fe77581`: the orchestrator's check (one finding, `HANDOFF.md`) and the implementer seat's rule-by-rule check (six P3s, none inside the bar). All seven fixed in `91a2b15` and answered (issuecomment-7370462907).
  - Round 2, the briefed round (Codex), at `8d9398c`: GO, no findings (issuecomment-7377592972). Answered (issuecomment-7377713640), and the PR body's coverage record brought up to date. Nothing was pushed.
- **Decisions:** Deliberate calls 1 to 19 on PR #86; the briefed round would overrule none. Four go beyond the owner's answers: `ck_audit_log_host_has_no_principal`; `create_principal` refusing an administrator while the tenant has no currency; the predicate matching A to Z before upper-casing; `first_claim` on the anonymous session read. From round 1: the request schemas hold no presence rule for the currency, so the service alone refuses a claim that names none.
- **State:**
  - CI at `8d9398c`: all five checks passed. Backend 3706 passed, 1 xfailed; vitest 325; e2e 23 from empty. The Codex connector's two passes covered `fe77581` and `8d9398c` with no findings. Greptile did not post.
  - Three migrations, one head (`003`). The harness has 725 cases; this PR's 50 (`env58-*` 8, `cur58-*` 28, `env19-*` 9, five `db-*`) are all RED at `8d9398c`, re-run by the briefed round.
  - Not verified by anyone: the deployment gate on a host (its OIDC phase, TLS, backup and restore); the OIDC first claim against a real provider; the screen tests against `main`; the harness's other 675 cases.
  - Two notes from the briefed round, for M1:
    - `audit_log.image` writes the whole row, so the first audited row that holds a secret needs the exclusions `docs/schema.md` names.
    - `tests/conftest.py` deletes `audit_log` rows between tests, so a history test must observe repeated operations inside one test, before teardown.
  - `give_reference_currency` in `tests/conftest.py` is what a test calls before it creates an administrator directly.
  - Left on the machine: the worktree, the branch and `serialbox_test_58`.
- **Waiting on the owner:**
  - The sign-off on PR #86, with Deliberate calls 1 to 4 (the brief, rule 17, the spec, revision 001 edited in place).
  - From round 1's finding 3: the document now makes both request claims `ui`, which #70's "`ui` or `api`, by how the request came" does not yet say. What makes any other write `api` is undecided.
- **Next:** the owner's sign-off and merge of PR #86 at `8d9398c`. Then #70 and #26 build on the `audit_log` writer; #26's body still calls its person row "the first write to `audit_log`", and #86 writes the first.
- **Merged** as `5021d33` on the owner's word, at `8d9398c` (2026-12-03), with the owner's sign-off on the PR (issuecomment-7377762578). Lane 1 closed out by the orchestrator.

## 2026-12-03 — Claude Code (Opus 5.5, worker, lane 2) — #83: kept exceptions name a group's members and say cause or context
- **Done:**
  - PR #85 (closes #83), head `d938886`, CI green.
  - `_frames` (`backend/app/log_hygiene.py`) now writes through `_KeptTraceback`: Python's own layout (`traceback.TracebackException.format`) with the server's type lines (`<module>.<qualname>: <omitted>`).
    - A group's members are written with their own chains at any depth, up to Python's bounds (`GROUP_WIDTH = 15`, `GROUP_DEPTH = 10`).
    - Each link comes after Python's cause or context sentence (`CAUSE_SENTENCE`, `CONTEXT_SENTENCE`).
    - No message is written: not a group's, not a member's, no notes.
  - Rule 20 (`AGENTS.md`), the module docstring and the harness section are updated.
  - New `backend/tests/test_kept_exceptions.py` (20 tests): 12 shapes compared with `traceback.format_exception`, the acceptance rows by name, asyncio's `TaskGroup`, and a real uvicorn route.
  - 9 `log83-*` cases, each naming its test.
- **Decisions:** the PR's Deliberate calls. Chiefly:
  - the layout is written out, not taken from `TracebackException` with its messages swapped (that route would read `_str`, notes and `SyntaxError.text`);
  - a member already written is written again as frames and type only (Python writes each copy whole: 15**10 blocks possible);
  - Python's width and depth bounds are kept; `builtins.` stays on the type line;
  - no brief or spec change.
- **State:**
  - Backend 3543 passed, 1 xfailed; harness 690 cases (`-k log83-`: 9/9 RED).
  - Negative control on `main` `cea0ba2`: 18 red, 2 green (the suppressed-context rows, which `main` already got right).
  - The Codex connector's first pass was clean at `d938886`; no re-review used. Greptile did not post. No migration.
  - The cycle guards have no harness case: their mutants hang and the harness has no timeout, as the PR and `.agents/testing-and-review.md` say.
- **Waiting on the owner:** the merge of PR #85.
- **Next:** the two proposed issues, filed as #87 (a per-case timeout in the harness) and #88 (anyio's task groups, with the orchestrator's untested guard).
- **Merged** as `07cb6f1` on the owner's word, at `d938886` (2026-12-03). Lane 2 closed out by the orchestrator.
