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

## 2026-12-04 — Claude Code (Opus 5.5, worker, second machine, lane 1) — #60: both templates say what changing the OIDC issuer or the sign-in mode does to the bound administrator
- **Merged:** PR #100 as `165f5cc` on 2026-12-04, at head `3be62b0` (the orchestrator's merge of `main` for the counts row, on `9f9973d`). The proposals were filed as #101 (1 and 2), #102 and #103.
- **Done:**
  - PR #100 (closes #60), head `9f9973d`, two commits on `7a3cd72`. CI green at `9f9973d`; the Codex connector's opening pass clean at `9f9973d`; Greptile did not post. No product code.
  - Measured against the fake provider through the suite's fixtures (probe output and source in the PR body): a new `OIDC_ISSUER` refuses the next sign-in (`unbound_identity`), prints no setup token, and ends no session or MCP grant; `rebind-oidc` then a start prints the token and binds the same principal to the new pair. oidc → local: no token, no password, no sign-in name; the recovery that works is `reset-password --principal <id> --login-name <name>`. local → oidc: the token is printed and binds the same principal; its password survives a switch back. Every switch revokes the other mode's sessions; personal access tokens work throughout; MCP grants are refused in local mode and work again after a switch back.
  - `.env.example` and `release.env.example` say all of that above the sign-in settings. `AUTH_MODE` and `OIDC_ISSUER` moved to `WARNED_IN_BOTH_TEMPLATES` (12 phrases). New `tests/test_sign_in_changes.py` (8 tests) holds each sentence. Harness: 8 `env60-` cases, all killed; counts row 755 → 763.
- **Decisions:** the measurement is kept as tests (call 1); two questionable behaviours are pinned as they are today, with the templates saying so (call 2); the template says to run `rebind-oidc` before changing the issuer, so the old provider is asked to revoke the grants' tokens (call 3). No brief or spec change.
- **State:** backend 3796 passed, 1 xfailed at `9f9973d` (`main` + 12). Negative control on `7a3cd72`: 4 red / 98 green. `-k env57-` still 12 of 12. No migration. Second machine: `serialbox_test_60` dropped, the `db` container stopped, nothing unpushed; the worktree is left for the orchestrator to remove.
- **Waiting on the owner:** PR #100's merge (automatic reviews only, both in); whether to file the four proposals in this session's final message (three with `briefed-review`).
- **Next:** the proposals. Issues 1 and 2 share a root (the start-up sweep keys only on the mode and only on sessions), and fixing either changes a sentence in both templates and a test in `test_sign_in_changes.py`.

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
