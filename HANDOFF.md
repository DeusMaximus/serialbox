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

## 2026-12-02 — Claude Code (Opus 5.5, orchestrator) — #64, #68 and #65 merged; #67 to #71, #74 and #75 filed; #69 and #74 in flight; #58 still paused
- **Done:**
  - PR #66 (#64) merged as `b1e00b4` on the owner's word, at the head its briefed round passed (`f42031a`: GO with five P3s). The worker's entry is below.
  - The round's run was stopped by a safety filter before it posted. Its review file was complete except one placeholder line (mutation results), so the orchestrator posted it with that gap disclosed (issuecomment-7326606235), after re-running the `redact-*` mutants itself (24/24 killed). The stopped run left a mutated `app/refusals.py` in the reviewer's worktree; the worktree, its lane database and stack were removed. The orchestrator reproduced finding 1 (head: `Input should be 'placeholder-credential-value'`; `c46272b`: `Input should be …`).
  - Filed at the owner's direction, all M0: #67 (findings 1 and 5: trust only declarations fixed before the first request, and a work budget for the backstop; `briefed-review`), #68 (finding 2: the transport wrapper's leading BOM, stale `content-length` and compressed bodies), #69 (findings 3 and 4: the HTTP clients' caller-chosen URLs, an exception's message in a traceback, and an `expires_at` UTC can't hold refused with a 422). The worker's item F (an overlong method loses the ingress refusal's row) is a comment on #65 (issuecomment-7330811633).
  - Lane 2 closed out: worktree, local branch and `serialbox_test_64` removed; the orchestrator's `v66` scratch worktree and `serialbox_test_v66` too.
  - Filed at the owner's direction, #58's two observations: #70 (a membership's write has no `audit_log` row, though rule 17 and the audited-table list say it should; M0, after #58) and #71 (the schema says where a currency's minor-unit exponent comes from; M1, design seat).
  - Started on the owner's word: #65 on lane 2 (implementer, branch `65-request-method-kept`, `N=65`) and #68 on lane 1 (implementer, branch `68-transport-framings`, `N=68`), both from `82c1e48`, both owing the automatic reviews only. Lane 1 was lent while #58 is paused.
  - PR #72 (#68) merged as `99c7869` on the owner's word, at `f2d4f40` (CI green, Codex clean, the orchestrator's two mutants: one killed, one equivalent on the safe side). The worker's entry is below. Lane 1 closed out: worktree, branch and `serialbox_test_68` removed. Filed from its hand-back, both M0: #74 (the mutation harness names the test that killed each mutant) and #75 (the setup token's log line names the port the stack is published on; `bug`).
  - PR #73 (#65) at `f4600a7` (CI green, Codex clean) sent back on the owner's word for one test gap: no test sends a short undeclared verb, and a `kept_method` mutant keeping any upper-case word of up to seven letters as sent left the full suite green (3360 passed). The worker adds `PUT` and a short invented token to both method lists, a `method65-*` case for that mutant, merges `main` in (merge commit), and asks Codex's second pass. Its acceptance of the overlong-method note measured differently from the comment on #65: an overlong method cut `detail` short; a NUL byte lost the row. Both are fixed.
  - PR #73 (#65) merged as `a975a47` on the owner's word, at `e5d4494` (`main` merged in by merge commit `67746d0`; CI green; the Codex connector's second and last pass clean; the orchestrator's mutant now kills 8 tests). The worker's entry is below. Lane 2 closed out: worktree, branch, `serialbox_test_65`, and the orchestrator's `v73` and `serialbox_test_v73` removed.
  - Started on the owner's word, both from `a975a47`, both owing the automatic reviews only: #69 on lane 2 (implementer, branch `69-kept-logger-text`, `N=69`) and #74 on lane 1 (implementer, branch `74-harness-names-red-test`, `N=74`; lent while #58 is paused, needs no server). #69 appends harness cases and #74 owns the harness runner: the second to merge takes `main` in. #69's PR carries the owner's operator trade-off under Deliberate calls.
- **Decisions (the owner's, 2026-12-02):**
  - #66 merged with its P3s filed, not fixed on the branch, and rule 20's edits approved.
  - #67's mechanism has had four patches (#7, #30, #34, #64). Before a worker builds #67, the orchestrator sends a diagnosis brief (`.agents/review-brief.md` → "The diagnosis brief"), and the owner chooses from its recommendation. #67's Scope is the round's remedy, to be confirmed or replaced by that choice.
- **State:**
  - `main` is `a975a47` plus this entry: two migrations, one head (`002`); #58's unpushed branch adds `003`. Backend 3390 passed, 1 xfailed; the harness has 627 cases.
  - The regression #34 brought (the name `1` losing `min_length`) is fixed on `main`. #67's finding 1 is a new regression of the same family, reachable by no shipped tool.
  - Rule 20 on `main` still carries one sentence round 1 on #66 showed false: `httpx`/`httpx2` URLs "from configuration" (#69 corrects it). #68 replaced the other ("whatever content type or event framing") with a list.
  - **#58 is paused** (the owner's word: the Fable allowance is nearly spent; Fable work waits until it resets, 2026-12-03, 14:00 local). The design seat stopped mid-build with two local commits on `58-reference-currency-at-claim`, nothing pushed: `fe6be69` (the document) and `6558fa3` (work in progress). Its thread's last message says what is done, written but never run, and left; resume in that thread. `serialbox_test_58` is at revision 003 and is kept. #58 merges second now, so it takes `main` in with a merge commit; the counts row in `.agents/testing-and-review.md` and `backend/tests/test_refusal_redaction.py` are the likely conflicts.
  - #58's PR owes, in order: the automatic reviews, the implementer seat's line-by-line check posted on the PR, a briefed round against the bar on the issue, and the owner's sign-off.
  - The orchestrator seat runs on Opus 5.5 until the Fable allowance resets.
  - A combined background wait must brace its second condition: `until A || { B; C; }`.
  - Greptile posted on none of PRs #51 to #73. Whether it is still enabled is unchecked.
  - Merged remote branches not deleted: sixteen, now with `64-refusal-declared-bounds`, `68-transport-framings` and `65-request-method-kept`.
  - Known limits, each with its issue: #47 and #48.
- **Waiting on the owner:**
  - #69's operator trade-off (an unexpected 500 keeps frames and type, not its message) is decided at its PR.
  - #62 (the docs site). #47's question. #39's two questions. #33's question, #27 and #11.
  - `docs/design.md` → Open, and the items carried from the entry of 2026-11-23, as the orchestrator's entry of 2026-12-01 lists them (now in `.agents/handoff/2026-12.md`).
- **Next:**
  - Verify #69's and #74's PRs as they open.
  - After the Fable reset: resume #58 in its thread on lane 1, once #74's worker has stopped using it.
  - #70 goes after #58. #75 touches `config.py`, which #58 also edits, so it goes after #58. #67 waits for its diagnosis brief. #60 and #61 go after #58 (the env templates and `config.py`). In M1, #49, #50, #53 and #56 are ready; #53 before #56.

## 2026-12-02 — Claude Code (Opus 5.5, worker, lane 2) — #65: PR #73 at `e5d4494`, CI green, Codex's two passes clean; waiting on the owner
- **Done:**
  - PR #73 closes #65. `DECLARED_METHODS` (`app/auth/registry.py`, held equal to the live route table both ways) and `kept_method`: the ingress refusal's `security_event.detail`, uvicorn's access record (`app/log_hygiene.py`) and nginx's access line name a declared verb in the server's spelling, else `undeclared`. nginx's line goes through a generated `map`, the template's third region, rendered by `scripts/render_ingress.py`.
  - Rule 20 gains a bullet; the access-log exception covers the path alone. `docs/schema.md`'s `security_event.detail` row says so.
  - `ingress_matrix.py --log-secrets-out` adds an undeclared-method probe, so CI's Integration log scan covers nginx's line.
  - The orchestrator's check at `f4600a7` found that no test sent a short undeclared verb. `PUT` and `BREW` were added at every surface, and `method65-kept-short-token` holds that mutant.
  - `main` (#72, `99c7869`) came in by merge commit `67746d0`. The counts row is 627 (12 `prov68-`, 10 `method65-`).
  - Tests: `tests/test_request_methods.py` (31), 2 real-server cases in `test_access_logging.py`, 2 in `test_ingress_generation.py`. Negative control 29 red / 21 green at `99c7869`. 10 `method65-*` mutants, all killed.
  - Packaged stack measured by hand at `f4600a7` and at `main` (lines in the PR body).
  - CI 5/5 at `e5d4494`. The Codex connector: opening pass at `f4600a7` clean, second and last pass at `e5d4494` clean. Greptile did not post.
- **Decisions:** Deliberate calls 1–8 in the PR body. The ones a reviewer is likeliest to question:
  - nginx maps an undeclared method rather than refusing it, with regex entries (its plain-string keys ignore case);
  - `PUT` and the WebDAV verbs log as `undeclared`;
  - the probe expects the API parser's 400.
- **State:**
  - Backend 3390 passed, 1 xfailed. No migration. Frontend app untouched.
  - The comment on #65 measured differently: on `main` an overlong method truncates `detail` but writes the row; a NUL byte in the method loses the row. Neither is reachable through a shipped parser. Both are fixed and tested.
  - `serialbox_test_65` is kept for review reruns. Stacks, images and scratch worktrees are removed. The PR is unwatched.
- **Waiting on the owner:** the merge, and approval of rule 20's new bullet and the `docs/schema.md` row.
- **Next:**
  - After the merge: drop `serialbox_test_65`, remove the lane-2 worktree and the branch.
  - #69 can start (it shares `app/log_hygiene.py` and rule 20).
  - The release gate's `deployment_gate.py` scan reads the log-secrets file with its new `method` key, unrun here.
- **Merged:** 2026-12-02 as `a975a47`, at `e5d4494`, on the owner's word, with rule 20's method bullet, the narrowed access-log exception and the `security_event.detail` row approved. The orchestrator re-ran its mutant at `e5d4494`: 8 red, exactly the new rows. It also read `deployment_gate.py`'s `scan_logs`, which reads every key of the log-secrets file, so the `method` key is covered there without a change. The worktree, branch and `serialbox_test_65` are removed.

## 2026-12-02 — Claude Code (Opus 5.5, worker, lane 1) — #68: PR #72 at `f2d4f40`, CI green, Codex clean
- **Done:**
  - PR #72 closes #68 at `f2d4f40` (one commit on `82c1e48`; `main` is one hand-off commit ahead, no conflict).
    - **Fix (`app/mcp_transport.py`):** an event stream's one leading byte-order mark is read past, across chunks too, and from nowhere else; a line whose field the format does not define is not sent on (item 4 and its class); an event stream's start leaves without `content-length` or digest headers, and a rebuilt body without digests; a response under any `content-encoding` but identity is refused at its start as a 502 JSON-RPC error (`-32603`, "Internal error") with the request's id (a string or an integer) or null.
    - **Rule 20** (`AGENTS.md`): the transport bullet lists the framings it reads in place of "whatever content type or event framing".
    - **Tests:** the #68 section of `tests/test_refusal_provenance.py`, each stream whole and split at every byte, plus one real-uvicorn-socket test; the stand-in now reads its request. Negative control at `82c1e48`: 21 red / 36 green.
    - **Harness:** 12 `prov68-*` cases, all killed; `prov64-transport-*` 3/3 and `prov34-transport-*` 9/9 re-run, killed. Counts row: 617.
    - **Packaged stack** (project `serialbox68`, port 8081, hold probe armed): keepalives through nginx at 14.94/29.94/44.94 s, chunked, no session id; ingress matrix 0 failing; no held backend after the abort. Stack, volume and images removed.
  - CI 5/5 and the Codex connector's opening pass (no findings) at `f2d4f40`; its re-review is unused. Greptile did not post.
- **Decisions:** the PR's Deliberate calls 1–5 (mark not sent on; undefined fields dropped rather than the mark read past mid-stream; one refusal shape, 502, at the start message; the digest headers swept with the length; the stand-in reads its request). The owner approves the rule 20 edit at merge.
- **State:**
  - Backend 3355 passed, 1 xfailed. No migration; frontend untouched. The PR is no longer watched by this thread.
  - #65 (lane 2) also appends to `backend/mutation_test.py` and the counts row in `.agents/testing-and-review.md`. Whichever merges second takes `main` in with a merge commit.
  - `serialbox_test_68` is kept for review reruns. Lane 1's ports are free again; nothing of #58's was touched.
- **Waiting on the owner:** the merge, with rule 20's edit; two proposed issues (the harness naming its red test; the setup message's port).
- **Next:** after the merge, drop `serialbox_test_68` and remove this worktree.
- **Merged:** 2026-12-02 as `99c7869`, at `f2d4f40`, on the owner's word, with rule 20's transport list approved. The orchestrator's own two mutants: one killed (the refused response's body swallowed: 14 red); one survived as equivalent on the safe side (`content-encoding` compared case-sensitively refuses an upper-case `IDENTITY` and nothing leaks). The two proposed issues are filed as #74 and #75. The worktree, branch and `serialbox_test_68` are removed.

## 2026-12-02 — Claude Code (Opus 5.5, worker, lane 2) — #64: PR #66 at `f42031a`, round 1 GO with five open P3s, answered
- **Done:**
  - PR #66 closes #64 at `f42031a`; nothing pushed since the round.
    - **Fix:** declared-schema trust for a refusal's parameters across REST, MCP arguments, `_build` and the envelope; kept records declared-only; the `unregistered` type label; a once-per-refusal backstop; transport rebuilds under any content type and across multi-line events; the validator walk on the effective adapters; rule 20's loggers paragraph.
    - **Checks:** CI green (5/5); the Codex connector's opening pass was clean and its second pass is unused. Greptile did not post.
  - **Briefed round 1** (Codex, GPT-6.1 Sol; posted by the orchestrator after a safety filter stopped the reviewer): GO with five P3s, https://github.com/DeusMaximus/serialbox/pull/66#issuecomment-7326606235.
    - **Reproduced and answered:** all five, in a detached checkout with an uncommitted probe, https://github.com/DeusMaximus/serialbox/pull/66#issuecomment-7326788676. Each answer names the other paths in its class.
    - **PR body:** Coverage record updated with the round. Deliberate calls 1, 5, 6 and 8 and the What bullets corrected or qualified.
- **Decisions:** none new. Whether each P3 is fixed on this branch or filed is the owner's call.
- **State:**
  - Head `f42031a` (backend 3331 passed, 1 xfailed; harness 605 cases, all `prov64-`/`prov34-`/`redact-` killed). No migration; frontend untouched.
  - Rule 20 as committed carries two sentences round 1 showed false (`httpx`/`httpx2` URLs; "whatever … event framing"). The PR body flags both.
  - `main` is two hand-off commits ahead with no conflict.
  - `serialbox_test_64` is kept for review reruns. The probe and negative-control checkouts and their databases are removed.
  - The PR is no longer watched by this thread.
- **Waiting on the owner:**
  - Fix here or file, for each of round 1's findings 1–5.
  - Six proposed issues (A–F in the hand-back), including the exception-message policy (C2), which now has a current-route reproduction.
  - The merge.
- **Next:**
  - If fixing here: findings 1, 2, 3 and 5 on this branch, then a new round.
  - Coordinate with #58: if #58 merges first, merge `main` in with a merge commit; the counts row in `.agents/testing-and-review.md` is the likely conflict.
  - After the merge: drop `serialbox_test_64` and remove the lane 2 worktree.
- **Merged:** 2026-12-02 as `b1e00b4`, at `f42031a`, on the owner's word, with rule 20's edits approved; the two sentences round 1 showed false are corrected by #68 and #69. The findings are filed, not fixed here: 1 and 5 as #67 (`briefed-review`), 2 as #68, 3 and 4 with the exception-message proposal and the `expires_at` refusal as #69; item F is a comment on #65. The worktree, branch and `serialbox_test_64` are removed.

## 2026-12-02 — Claude Code (Fable 5.2, orchestrator) — #34 merged as `fe80e75`; #64 and #65 filed; #58's five questions answered; #58 and #64 in flight
- **Done:**
  - PR #63 (#34) merged as `fe80e75` on the owner's word, at the head its briefed round passed (`3065701`: GO with four P3s). The worker's entry is below.
  - Filed at the owner's direction, both M0: #64 (`briefed-review`; the round's findings 1, 2 and 4, the backstop's cost, the transport wrapper's unhandled shapes, and the loggers rule 20 doesn't name) and #65 (finding 3: a request's method in `security_event.detail` and both access logs).
  - The owner's answers to #58's five questions are on the issue (issuecomment-7322509273), with the seat and the bar. A note on #26 (issuecomment-7322509922) says #58 builds the first `audit_log` writer and adds the `host` source.
  - Lane 2 closed out after #34: worktree and `serialbox_test_34` removed.
- **Decisions (the owner's, 2026-12-02):**
  - #63 merged with its P3s filed, not fixed on the branch.
  - #58, each as the design seat recommended: the column is nullable; revision 001 is edited and a revision 003 drops the not-null on older databases; the claim's currency write goes in `audit_log`; `recovery reset-password` takes `--reference-currency` when it claims and writes with a fifth source, `host` (the PR changes `docs/brief.md` and rule 17, for approval at merge); the form picks from the browser's currency list and the service holds the shape.
  - The design seat builds #58 alone, the document and the code in one PR.
- **State:**
  - `main` is `fe80e75` plus this entry. Two migrations, one head (`002`). At `3065701`, whose tree is `main`'s: backend 3278 passed, 1 xfailed; the mutation harness has 582 cases.
  - **In flight, started at the end of this session:** #58 on lane 1 (design seat; branch `58-reference-currency-at-claim`, no PR yet) and #64 on lane 2 (implementer; branch `64-refusal-declared-bounds`, no PR yet). #58 owns rule 17, `docs/schema.md`, the migrations, the claim's schemas and services, and its two fields in `backend/tests/test_refusal_redaction.py`. #64 owns `backend/app/refusals.py`, `app/log_hygiene.py`, `app/mcp_transport.py`, `backend/tests/test_refusal_provenance.py` and rule 20. The second to merge takes `main` in.
  - **#58 is paused** (2026-12-02, the owner's word: the Fable allowance is nearly spent; Fable work waits until it resets on the Thursday after this entry, 14:00 local). The design seat stopped mid-build with two local commits, nothing pushed: `fe6be69` (the document) and `6558fa3` (work in progress). Its thread's last message says what is done, written but never run, and left; resume in that thread. Its lane database `serialbox_test_58` is at revision 003 and is kept. The orchestrator seat ran on Opus 5.5 from the pause on.
  - #58's PR owes, in order: the automatic reviews, the implementer seat's line-by-line check posted on the PR, a briefed round against the bar on the issue, and the owner's sign-off. #64's owes the automatic reviews and a briefed round. The orchestrator starts and briefs each round.
  - On `main` until #64 lands: a short valid value hides a declared bound (`POST /auth/tokens` with the name `1` and no scopes loses `min_length`), a regression from #34. Unreleased.
  - The orchestrator reproduced two of the round's four findings itself (3 and 4) before the merge; 1 and 2 were reproduced by the reviewer and the author only.
  - A combined background wait written as `until A || B=$(…) && [ -n "$B" ]` never exits once A holds: the shell reads it as `(A || B) && C`. It cost two hours on 2026-12-01. Brace the second condition.
  - Greptile posted on none of PRs #51 to #63. Whether it is still enabled is unchecked.
  - Merged remote branches not deleted: thirteen, from `4-migration-001` to `57-release-template-warnings`, with `34-refusal-provenance-contract`.
  - Known limits, each with its issue: #47 and #48, unchanged from the entry below.
- **Waiting on the owner:**
  - #62 (the docs site). #47's question. #39's two questions. #33's question, #27 and #11.
  - `docs/design.md` → Open, and the items carried from the entry of 2026-11-23, as the orchestrator's entry of 2026-12-01 lists them (now in `.agents/handoff/2026-12.md`).
- **Next:** verify #58's and #64's PRs as they open and run their rounds. M0's other open issues are #60, #61 and #65: ready, automatic reviews, waiting for a lane. #60 and #61 touch the env templates and `config.py`, which #58 also edits, so they go after #58. #65 shares `app/log_hygiene.py` and rule 20 with #64, so it goes after #64. In M1, #49, #50, #53 and #56 are ready without the owner; #53 goes before #56.
