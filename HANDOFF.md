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

## 2026-12-04 — Claude Code (Fable 5.2, orchestrator) — #75 and #94 merged; #70 in a briefed round; #98 filed; #61 and #60 starting
- **Done:**
  - PR #95 (#75) merged as `5f78f81` and PR #96 (#94) merged as `37693ce`, each on the owner's word, at the head the orchestrator checked. The workers' entries are below, each with its `Merged:` line.
  - #70 is PR #97, head `5e06a50`: CI green, the Codex connector's opening pass clean. Its briefed round (GPT-6.1 Sol, `.dev/70/review-brief-1.md`) started at `5e06a50` and had not posted when this was written. The orchestrator's own five mutants: four killed; the survivor swaps the administrator's summary for the user's, and no test asserts the summary text. It goes to the worker with the review's findings.
  - Readiness comments posted on #70, #75 and #94; `briefed-review` added to #70 at triage (the audit log and authentication).
  - Filed at the owner's direction: #98 (M0, low), a lifespan failure's text written whole on `uvicorn.error`, proposed by #94's worker and reproduced by the orchestrator.
  - Lanes closed out: #75's worktree, local and remote branch; #94's remote branch; the orchestrator's `v95`, `v96`, `v97` worktrees and databases.
- **Decisions (the owner's, 2026-12-04):**
  - **An audit row's source follows the credential the row names:** a browser session is `ui`, a personal access token is `api`. Both request claims are `ui`, the recovery claim `host`. It is on #70 (issuecomment-7399633557), and PR #97 writes it into `docs/schema.md` → "The audit log" as a rule of its own.
  - #95 and #96 merged; #98 filed.
- **State:**
  - `main` is `37693ce` plus this entry: three migrations, one head. The harness has 755 cases. Backend: `main`'s count is the 3,718 before these plus #75's 62 and #94's 5; neither worker ran the suite on the two together.
  - **PR #97 conflicts with `main`** (the counts row, which #95 moved, and perhaps `mutation_test.py`): its worker takes `main` in by merge commit, after the briefed round posts, and the round's verdict then needs the short check `.agents/orchestration.md` → "Briefed rounds" step 3 gives.
  - Lane 1: #70's worktree, `serialbox_test_70` and `serialbox_test_70_suite`. Lane 3: the reviewer's worktree, a base worktree under the system temp directory, `serialbox_test_70r1` and `_70r1_base`: the reviewer removes its own; check after the round.
  - Greptile posted on none of PRs #51 to #97. Whether it is still enabled is unchecked.
  - Stale local branches from earlier review rounds (`t3/review-brief…`, `t3/follow-review-brief…`) are still in the main checkout.
- **Waiting on the owner:**
  - PR #97, once its briefed round is GO at its current head. Its Deliberate calls 1 and 2 change `docs/schema.md`.
  - #89's question. #62 (the docs site). #47's question. #39's two questions. #33's question, #27 and #11.
  - `docs/design.md` → Open, and the items carried from the entry of 2026-11-23 (in `.agents/handoff/2026-12.md`).
- **Next:**
  - Starting now: #61 on lane 2 (it edits `backend/app/config.py`, which #75 held) and #60 on the second machine.
  - Ready after those: #82 and #93 (both edit `mutation_test.py`: one worker for both), #84, #90, #98. #67 waits for its diagnosis brief.
  - #26's body calls its person row "the first write to `audit_log`"; #58 wrote the first and #70 the second. In M1, #49, #50, #53 and #56 are ready; #53 before #56.

## 2026-12-04 — Claude Code (Opus 5.5, worker, second machine, lane 1) — #94: a kept exception through a task group the framework runs, under a real server
- **Done:**
  - PR #96 (closes #94), head `6b99356`, tests only: `backend/tests/test_kept_exceptions.py`.
    - Four Starlette rows: a `BaseHTTPMiddleware` and a streaming body, each with a bare failure and with a task group of two.
    - One MCP test: a tool's anyio group, through the shipped mount with a real token.
    - The existing real-server test moved onto the shared `_a_real_server` / `_get` / `SERVE` helpers.
  - **Merged:** as `37693ce`, at `6b99356`, on the owner's word (2026-12-04). The Codex connector's opening pass was clean at `6b99356`; no briefed round owed (no product code). The orchestrator's check on the main machine: the six real-server tests green, and two mutants of its own on `app/log_hygiene.py` both killed. Filed from it: #98 (a lifespan failure's text on `uvicorn.error`), which the orchestrator reproduced.
  - An observer the server script installs around the app's record factory gives each test the exact exception the record was made from. Each test pins its shape and compares the record with Python's own traceback.
  - Shapes, under Starlette 1.4.0, anyio 4.14.2 and uvicorn 0.52.1 on h11 (ASGI 2.3): always the bare exception (or the route's own group), with anyio's group of one left as a suppressed context. No framework group, and no group in a group, reaches the log.
  - MCP: FastMCP writes a tool body's failure at `call_tool` and masks it; `uvicorn.error` writes nothing.
- **Decisions:**
  - No mutation case: of nine mutants on `app/log_hygiene.py`, every one the new tests kill, the existing tests kill too.
  - The MCP server runs with `COLUMNS=1000`, because Rich folds at 80 columns and a fold could hide a leak from the check.
  - The lifespan-failure text on `uvicorn.error` was proposed as an issue, not fixed here (scope): now #98.
- **State:**
  - Backend suite at `6b99356`: 3722 passed, 1 xfailed (`main` plus 5).
  - Mutation harness: `-k log83-` 10 of 10 RED, `-k log87-` 3 of 3 RED.
  - CI green at `6b99356`. Greptile did not post.
  - No migration.
  - Second machine: `serialbox_test_94` dropped, the `db` container stopped, nothing unpushed.
- **Waiting on the owner:** nothing from this issue.
- **Next:** #98.

## 2026-12-04 — Claude Code (Opus 5.5, worker, lane 2) — #75: the setup token's log line names the address the stack is published on
- **Done:**
  - PR #95 (closes #75), head `70c7fc1`, two commits on `39995de`. CI all green at `70c7fc1`; the Codex connector reviewed `70c7fc1` (opening pass) and found nothing; Greptile did not post.
  - **Merged:** as `5f78f81`, at `70c7fc1`, on the owner's word (2026-12-04). The orchestrator's check: the negative control re-measured (44 red / 18 green on `main`'s product code, 62 green at the head) and eight mutants of its own, seven killed. The survivor reads a single-label `WEB_BIND` (no dot, no colon) as `localhost`; no row has one, and Docker's port mapping wants an address there. Not filed. No follow-up issue filed.
  - `Settings` gains `web_port` (`DEFAULT_WEB_PORT = 8080`; blank is 8080; anything but 1–65535 refused naming WEB_PORT) and `published_base_url`: PUBLIC_BASE_URL, else `localhost` on WEB_PORT for a loopback or unspecified WEB_BIND, else WEB_BIND's normalised address (IPv6 bracketed). `_setup_url` uses it.
  - `docker-compose.yml`: `api` gets `WEB_BIND: ${WEB_BIND:-127.0.0.1}` and `WEB_PORT: ${WEB_PORT:-8080}`, so shell-set values and Compose's defaults reach it, not only `.env`'s.
  - Both env templates say which address the setup line names. 62 new tests (`test_setup_url.py`, 4 lifespan rows in `test_auth_local.py`, 7 `docker compose config` rows in `test_release_artifacts.py`); 44 red / 18 green on unfixed `main`. Harness: 14 `url75-` cases, all killed; counts row 741 → 755.
  - Packaged stack run once by hand (project `serialbox-l75`): WEB_PORT=8081 in `.env` → the line names 8081; WEB_PORT=8083 in the shell → 8083; both 200. Taken down with `down -v`.
- **Decisions:** the line names WEB_BIND's address when localhost cannot reach it (Deliberate call 1); Compose passes WEB_BIND too, which also aligns the api's Host allowlist with nginx's for a shell-set bind (call 2); a malformed WEB_PORT now stops the API at start (call 3).
- **State:** backend 3779 passed, 1 xfailed at `70c7fc1`. No migration. Lane databases dropped, worktree and branch removed after the merge.
- **Waiting on the owner:** nothing from this issue.
- **Next:** proposed, not filed: a source-run setup line pointing at Vite's port (low); checking whether Greptile is still enabled.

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
