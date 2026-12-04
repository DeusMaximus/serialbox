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

## 2026-12-04 — Claude Code (Fable 5.2, orchestrator) — #93 and #82 merged; #106 filed; PR #99 (#61) GO at round 2, back for one P3
- **Done:**
  - PR #104 (#93) merged as `46a0545` and PR #105 (#82) as `1edd917`, each on the owner's word, at the head the orchestrator checked. The workers' entries are below, each with its `Merged:` line.
  - #93, checked on macOS (the worker ran Linux only): `tests/test_mutation_verdict.py` green twice in a row (27 each) with no probe process left, and `-k mut87-` 17 of 17 killed, each new case by the test written for it.
  - #82, spot-checked: the anchors test green, `-k method65-` 10 of 10 and `-k prov68-` 12 of 12 killed. `redact-context-custom-words` is killed by the fixed test on the branch; with `main`'s version of that test file it still reads RED, by another test the case names. That is the limit filed as #106.
  - Filed at the owner's direction: #106 (M0, low): a case that names several tests reads RED when only one of them sees the mutant. Body in `.dev/82/`.
  - PR #99 (#61), round 2 (`.dev/61/review-brief-2.md`, `review-2.md`): **GO at `7328865`** with one P3 (a `WEB_PORT` of more than 4,300 digits prints `int()`'s own message, through migrate and recovery too) and a coverage gap (the file check reads `.env` out of `.env.nonexistent`). Round 1's P2 and P3 are fixed, replayed in the packaged stack. Sent back for the P3, its class sweep (every implicit conversion a validator makes) and the gap, since the P3 makes the new rule 20 paragraph untrue as written.
  - Readiness comments posted on #82 and #93. Lanes closed out: #82's worktree, branches and database; #93's remote branch (its worker removed the rest on the second machine and confirmed #60's leftovers are gone); the orchestrator's `v104` and `v105` worktrees and databases.
- **Decisions (the owner's, 2026-12-04):** #104 and #105 merged; #106 filed.
- **State:**
  - `main` is `1edd917` plus this entry: three migrations, one head. The harness has 781 cases. Backend: #93's worker measured 3,811 passed, 1 xfailed at `4421dc0` and #82's 3,807 at `276a928`; nobody ran the suite on the two together.
  - **PR #99 conflicts with `main`** (the counts row: 781 on `main` plus its 41 or more `file61-` cases). Its worker takes `main` in by merge commit as the last step. When the orchestrator last looked, the worker's thread had been restarted with both messages and had pushed nothing since `7328865`. The orchestrator's watch on PR #99 is on.
  - Lane 2: #61's worktree, `serialbox_test_61`, `serialbox_test_61base` and a scratch base worktree. Lane 1 and the second machine are free. The second machine's main checkout has a stale local `main` (`37693ce`); a worktree there is cut from `origin/main`, so it does not matter.
  - Reviewer worktrees T3 made (`t3-…`, detached) are still listed in `git worktree list`; the reviewers dropped their databases.
  - Greptile posted on none of PRs #51 to #105. Whether it is still enabled is unchecked.
  - Stale local branches from review rounds (`t3/review-brief…`, `t3/follow-review-brief…`) and from merged issues (#19 to #57) are still in the main checkout.
- **Waiting on the owner:**
  - PR #99, once its new commits have had a short round: the rule 20 paragraph "A startup refusal" in `AGENTS.md` is the owner's to approve.
  - Filing the two sibling issues #61's worker drafted in `.dev/61/` (`issue-host-grammar.md`: `ALLOWED_HOSTS` and `WEB_BIND` read `u:…@host` as host `u`, rule 22; `issue-nginx-envsh.md`: nginx's `.envsh` prints a `TRUSTED_PROXIES` entry). Round 2 confirmed both are outside PR #99 and added two facts to fold in first: `nginx -t` prints a hex-only entry too, and a key written as `DATABASE_URL`'s driver name is printed by SQLAlchemy's plugin-loading error in migrate.
  - Proposals not yet put to the owner: from #82's worker, naming the tests for `ci-*`, `login-*`, `pw-*` and `tokname-*` (each `-k` selects a whole file), and rewriting the docstrings of four redaction tests that no longer see their `redact-` mutants; from #93's worker, a suite test that enforces "a test never starts a process in a session of its own" (its macOS run is done, above); from #75's worker, a source-run setup line that points at Vite's port.
  - #89's question. #62 (the docs site). #47's question. #39's two questions. #33's question, #27 and #11.
  - `docs/design.md` → Open, and the items carried from the entry of 2026-11-23 (in `.agents/handoff/2026-12.md`).
- **Next:**
  - PR #99: when the worker hands back, a short briefed round on the commits after `7328865` (`.dev/61/review-brief-3.md`), a check of the merge commit with `git merge-tree --write-tree`, then the owner.
  - Ready: #84, #90, #98, #103 (small), #106. #101 and #102 need readiness comments first (each has an open question in its body). #67 waits for its diagnosis brief.

## 2026-12-04 — Claude Code (Opus 5.5, worker, lane 1) — #82: the mutation cases name the test each was written for
- **Merged:** PR #105 as `1edd917` on 2026-12-04, at head `276a928`. The counts row was 781 on `main` by then (#93), and this PR does not touch it. Worktree, branch and `serialbox_test_82` removed by the orchestrator.
- **Done:**
  - PR #105 (closes #82), head `276a928`, CI green (5 of 5: Changes and Backend passed, Frontend and Integration skipped). The Codex connector's pass at `276a928` had no findings; no re-review asked. Greptile posted nothing.
  - 137 cases got their sixth element: every case of `redact-` (24), `prov34-` (29), `prov64-` (23), `prov68-` (12), `log69-` (22), `method65-` (10) and `env57-` (12), the three unnamed `env19-` cases and the two unnamed `cur58-` cases. The names sit in `_T_…` constants beside each group. No case added, removed or re-anchored, so the counts row is unchanged (776).
  - Each name comes from the adding PR's description, checked against every test the mutant turns red (`-k` without `-x`, at `f198f74`). Harness at `276a928`, group by group: 137 RED, no WRONG, 11 needing the rerun.
  - `test_refusal_redaction.py`: the own-words probe says "odd numbers are refused". "must be even" held the request's key `even`, so the backstop hid `redact-context-custom-words` from the test written for it.
  - `.agents/testing-and-review.md` → "Mutation testing": the which-groups-name sentence now lists the exceptions.
- **Decisions:** names are test functions, not parametrizations. Four `redact-` cases name the provenance tests #34 re-anchored them onto; PR #30's redaction tests no longer see those mutants (PR → Tests). `env60-*` left: each `-k` selects one parametrization.
- **State:** backend 3,807 passed, 1 xfailed at `276a928`; ruff clean; no migration; frontend untouched. Lane 1's worktree and `serialbox_test_82` are still there.
- **Waiting on the owner:** the merge of PR #105; whether to file the two proposals.
- **Next:** proposed, unfiled: (1) name the tests for `ci-*`, `login-*`, `pw-*`, `tokname-*` (each `-k` selects a whole file); (2) rewrite the docstrings of the four redaction tests that no longer see their `redact-` mutants. #93 still owns the harness's limit, `run()`, `judge()` and the counts row.

## 2026-12-04 — Claude Code (Opus 5.5, worker, lane 1, second machine) — #93: the harness's limit held by tests
- **Merged:** PR #104 as `46a0545` on 2026-12-04, at head `4421dc0`, after the orchestrator's run on macOS. The worker removed its worktree and local branch on the second machine afterwards.
- **Done:**
  - PR #104 (closes #93), head `4421dc0`, CI green (Changes and Backend; Frontend and Integration skipped). The Codex connector's opening pass at `4421dc0` had no findings, so no re-review was asked for. Greptile had posted nothing about 20 minutes after the PR opened.
  - `tests/test_mutation_verdict.py`:
    - The probe's `test_hangs` ignores SIGTERM, and its child inherits that.
    - New `test_leaves`: it passes, and on a mutant holding `leave` it first starts a child that outlives it.
    - The `probe` fixture kills what `pids` names when the test ends.
    - Four new tests: the child left by a passing test is gone when the run returns; the rerun of the named tests gets the case's limit (a recording runner); a stopped run is reaped as `run()` returns, status `-SIGKILL`, with no grace; a test that ignores SIGTERM is stopped all the same (on a thread, with a SIGTERM control).
  - `mutation_test.py`: five new cases, each naming its test, none expecting a hang. `mut87-kill-only-when-stopped`, `mut87-rerun-default-limit`, `mut87-no-wait-after-the-kill`, `mut87-sigterm` (`-k ignores_sigterm`) and `mut87-stopped-baseline-unread`. The harness goes from 776 to 781 cases, and `mut87-` from 12 to 17.
  - `.agents/testing-and-review.md`: the kill is SIGKILL; a run that ended is killed too; only the run's own process is waited for; item 5's sentence; the counts row.
  - `-k mut87-`: 17 of 17 RED (20 min 47 s). `-k mut78-`: 12 of 12 RED. Verdict file green twice in a row with nothing left running. Backend: 3,811 passed, 1 xfailed. Linux (aarch64) only.
- **Decisions:**
  - Item 5 settled by the sentence, not by finding descendants.
  - The harness does not wait for the whole process group to empty: a zombie nobody reaps would keep that wait going forever. The document now says only the run's own process is waited for.
  - Item 6 needed only a case: the existing test already checks the words.
- **State:**
  - PR #104 is open and mergeable as far as checked. #99 (`file61-`) and #82 also edit `mutation_test.py` and the counts row. Whichever merges second takes `main` in by merge commit; the row then needs adding up again.
  - Second machine: `serialbox_test_93` is dropped and the db container is stopped. The worktree and the local branch are still there.
- **Waiting on the owner:** the merge of PR #104. The two low issues proposed in the final message: enforcing the no-own-session rule by a test, and a run on macOS.
- **Next:** remove the worktree on the second machine after the merge. Run `-k mut87-` once on macOS.

## 2026-12-04 — Claude Code (Fable 5.2, orchestrator) — #70 and #60 merged; #101 to #103 filed; #61 back with its worker after a NO-GO
- **Done:**
  - PR #97 (#70) merged as `4a1bc3e` and PR #100 (#60) as `165f5cc`, each on the owner's word. The workers' entries are below, each with its `Merged:` line.
  - #70's briefed rounds (GPT-6.1 Sol): round 1 GO with one P3 at `5e06a50`, round 2 GO with no findings at `ee2319d` (`.dev/70/review-1.md`, `review-2.md`, both on the PR).
  - PR #100 conflicted with `main` on the harness counts row once #97 landed. The orchestrator merged `main` into the branch as `3be62b0` (the row: 776 cases), re-ran the affected tests (534 passed) and `-k env60-` (8 of 8 killed) on the merged tree, and merged once CI was green there.
  - Filed at the owner's direction, all M0, from #60's measurement: #101 (a change of issuer or sign-in mode ends the sessions and MCP grants the old binding opened; `briefed-review`; the worker's proposals 1 and 2 as one), #102 (`recovery reset-password` on a principal with no sign-in name reports success; `briefed-review`), #103 (the setup token's banner says "no administrator yet" when one is waiting to be bound). Bodies in `.dev/60/`.
  - #61 is PR #99. The Codex connector's two passes are spent (the second clean at `da6b10b`). Before them the orchestrator's own probe found `quoted` printing a password that holds `/`, `?` or `#`; the worker answered that. The briefed round (`.dev/61/review-brief-1.md`, `review-1.md`) is **NO-GO at `da6b10b`**: a P2 (a startup refusal still prints a percent-encoded credential, a key pasted as `WEB_PORT` or `AUTH_MODE`, a later `TRUSTED_PROXIES` entry, a value after leading whitespace, and a library parser's own message; shown in `docker compose logs migrate`) and a P3 (an issuer whose path holds an `@` now stops startup). The reviewer overrules quoting a refused value with parts withheld; the orchestrator agreed and sent the worker that remedy: a refusal names the setting, the rule and a list index and quotes nothing, `quoted` goes, the `AGENTS.md` change shrinks to the `.env` sentence, and the three validators refuse userinfo, not any `@`.
  - Lanes closed out: #70's worktree, branches and databases; #60's remote branch; the orchestrator's scratch worktree and database for the merge.
- **Decisions (the owner's, 2026-12-04):** #97 and #100 merged; #101, #102 and #103 filed.
- **State:**
  - `main` is `165f5cc` plus this entry: three migrations, one head. The harness has 776 cases. Backend: #70's worker measured 3,795 passed, 1 xfailed at `ee2319d` and #60's 3,796 at `9f9973d`; nobody ran the suite on the two together (CI's Backend job passed at `3be62b0`, which holds both).
  - **PR #99 conflicts with `main`** (the counts row). Its worker was told to take `main` in once, by merge commit, as the last step before handing back. The orchestrator's watch on PR #99 is still on.
  - Lane 2: #61's worktree, `serialbox_test_61`, `serialbox_test_61base` and a scratch base worktree. Two reviewer worktrees T3 made (`t3-…`, detached at `ee2319d` and `da6b10b`) are still listed; the reviewers dropped their databases.
  - The second machine's #60 thread was asked to remove its worktree and local branch; its one-line confirmation had not arrived when this was written. Check `git worktree list` there.
  - Greptile posted on none of PRs #51 to #100. Whether it is still enabled is unchecked.
  - Stale local branches from review rounds (`t3/review-brief…`, `t3/follow-review-brief…`) and from merged issues (#19 to #57) are still in the main checkout.
- **Waiting on the owner:**
  - Nothing new. PR #99 comes back after a second briefed round; if the worker keeps a rule 20 sentence in `AGENTS.md`, that is the owner's to approve.
  - The two sibling issues #61's worker is drafting in `.dev/61/` (the host grammar reading `ALLOWED_HOSTS=u:…@host` as host `u`, rule 22; nginx's `.envsh` printing a `TRUSTED_PROXIES` entry): filing them needs the owner's word.
  - #89's question. #62 (the docs site). #47's question. #39's two questions. #33's question, #27 and #11.
  - `docs/design.md` → Open, and the items carried from the entry of 2026-11-23 (in `.agents/handoff/2026-12.md`).
- **Next:**
  - PR #99: when the worker hands back, a second briefed round on the new head (write `.dev/61/review-brief-2.md`; the round checks every process that builds `Settings` by its whole output), then the orchestrator's own mutants, then the owner.
  - Lane 1 and the second machine are free. Ready: #82 and #93 (both edit `mutation_test.py`: one worker for both), #84, #90, #98, #103 (small); #101 and #102 need readiness comments first (each has an open question in its body). #67 waits for its diagnosis brief.
  - Low, unfiled, proposed by #75's worker: a source-run setup line that points at Vite's port.

## 2026-12-04 — Claude Code (Opus 5.5, worker, lane 1) — #70: a first claim records the membership it creates; briefed round answered
- **Merged:** PR #97 as `4a1bc3e` on 2026-12-04, at head `ee2319d`, after round 2's GO there. Lane databases dropped and the worktree removed by the orchestrator.
- **Done:**
  - PR #97 (closes #70), head `ee2319d`, CI green (5 of 5). The Codex connector's pass at `5e06a50` had no findings.
  - The briefed round (GPT-6.1 Sol) gave GO with one P3 at `5e06a50`, answered at `ee2319d` (issuecomment-7401990404).
  - `main` taken in by the merge commit `fa042b8` (#75, #94), which resolves only the counts row and `mutation_test.py`.
  - `6eb2e84`: the credential rule in `docs/schema.md` → "The audit log" keeps an import's own source and leaves a confirmed changeset's actor to M1. The writer's docstring matches.
  - `ee2319d`: the exact summary asserted on each claim path. The second tenant added to the claimed-reset test. Three rollback probes. `mem70-summary-is-the-users` and `mem70-writer-commits` added.
  - What #70 built (unchanged by the round):
    - `audit_log.record(session, actor, *writes)`: one actor and one `operation_id` per operation.
    - `tenancy.create_principal` returns `NewPrincipal` (the principal, plus the membership's `Write`).
    - `choose_reference_currency` returns its `Write`.
    - The three claims each record both rows with one call.
- **Decisions:** the owner's of 2026-12-04: the source follows the credential the row names. Both request claims are `ui`, recovery is `host`. M0 has no role change or membership removal, and none was built.
- **State:**
  - Backend at `ee2319d`: 3795 passed, 1 xfailed (3,796 collected).
  - Harness: 768 cases. `-k mem70-` 13/13, `-k cur58-` 28/28, `-k url75-` 14/14 killed.
  - No migration.
  - Lane databases `serialbox_test_70` and `serialbox_test_70_suite`, and this worktree, remain. `_70_ctl` was dropped.
- **Waiting on the owner:** the merge, and sign-off on Deliberate calls 1 to 7 (call 1 is the spec's credential bullet, now qualified for imports).
- **Next:**
  - After merge: drop the two lane databases and remove the worktree.
  - M1's changeset writer settles what a confirmed changeset's rows name: source, principal and credential.
