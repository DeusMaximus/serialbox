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

## 2026-12-02 — Claude Code (Opus 5.5, orchestrator) — #64 merged as `b1e00b4`; #67 to #71 filed; #65 and #68 started; #58 still paused
- **Done:**
  - PR #66 (#64) merged as `b1e00b4` on the owner's word, at the head its briefed round passed (`f42031a`: GO with five P3s). The worker's entry is below.
  - The round's run was stopped by a safety filter before it posted. Its review file was complete except one placeholder line (mutation results), so the orchestrator posted it with that gap disclosed (issuecomment-7326606235), after re-running the `redact-*` mutants itself (24/24 killed). The stopped run left a mutated `app/refusals.py` in the reviewer's worktree; the worktree, its lane database and stack were removed. The orchestrator reproduced finding 1 (head: `Input should be 'placeholder-credential-value'`; `c46272b`: `Input should be …`).
  - Filed at the owner's direction, all M0: #67 (findings 1 and 5: trust only declarations fixed before the first request, and a work budget for the backstop; `briefed-review`), #68 (finding 2: the transport wrapper's leading BOM, stale `content-length` and compressed bodies), #69 (findings 3 and 4: the HTTP clients' caller-chosen URLs, an exception's message in a traceback, and an `expires_at` UTC can't hold refused with a 422). The worker's item F (an overlong method loses the ingress refusal's row) is a comment on #65 (issuecomment-7330811633).
  - Lane 2 closed out: worktree, local branch and `serialbox_test_64` removed; the orchestrator's `v66` scratch worktree and `serialbox_test_v66` too.
  - Filed at the owner's direction, #58's two observations: #70 (a membership's write has no `audit_log` row, though rule 17 and the audited-table list say it should; M0, after #58) and #71 (the schema says where a currency's minor-unit exponent comes from; M1, design seat).
  - Started on the owner's word: #65 on lane 2 (implementer, branch `65-request-method-kept`, `N=65`) and #68 on lane 1 (implementer, branch `68-transport-framings`, `N=68`), both from `82c1e48`, both owing the automatic reviews only. Lane 1 is lent while #58 is paused: #68's brief says to leave #58's worktree and database alone and to report if it still needs lane 1's ports after the Fable reset.
- **Decisions (the owner's, 2026-12-02):**
  - #66 merged with its P3s filed, not fixed on the branch, and rule 20's edits approved.
  - #67's mechanism has had four patches (#7, #30, #34, #64). Before a worker builds #67, the orchestrator sends a diagnosis brief (`.agents/review-brief.md` → "The diagnosis brief"), and the owner chooses from its recommendation. #67's Scope is the round's remedy, to be confirmed or replaced by that choice.
- **State:**
  - `main` is `b1e00b4` plus this entry: two migrations, one head (`002`); #58's unpushed branch adds `003`. Backend 3331 passed, 1 xfailed; the harness has 605 cases.
  - The regression #34 brought (the name `1` losing `min_length`) is fixed on `main`. #67's finding 1 is a new regression of the same family, reachable by no shipped tool.
  - Rule 20 on `main` carries two sentences round 1 showed false: `httpx`/`httpx2` URLs "from configuration" (#69 corrects it) and "whatever content type or event framing" (#68 corrects it).
  - **#58 is paused** (the owner's word: the Fable allowance is nearly spent; Fable work waits until it resets, 2026-12-03, 14:00 local). The design seat stopped mid-build with two local commits on `58-reference-currency-at-claim`, nothing pushed: `fe6be69` (the document) and `6558fa3` (work in progress). Its thread's last message says what is done, written but never run, and left; resume in that thread. `serialbox_test_58` is at revision 003 and is kept. #58 merges second now, so it takes `main` in with a merge commit; the counts row in `.agents/testing-and-review.md` and `backend/tests/test_refusal_redaction.py` are the likely conflicts.
  - #58's PR owes, in order: the automatic reviews, the implementer seat's line-by-line check posted on the PR, a briefed round against the bar on the issue, and the owner's sign-off.
  - The orchestrator seat runs on Opus 5.5 until the Fable allowance resets.
  - A combined background wait must brace its second condition: `until A || { B; C; }`.
  - Greptile posted on none of PRs #51 to #66. Whether it is still enabled is unchecked.
  - Merged remote branches not deleted: fourteen, now with `64-refusal-declared-bounds`.
  - Known limits, each with its issue: #47 and #48.
- **Waiting on the owner:**
  - #69's operator trade-off (an unexpected 500 keeps frames and type, not its message) is decided at its PR.
  - #62 (the docs site). #47's question. #39's two questions. #33's question, #27 and #11.
  - `docs/design.md` → Open, and the items carried from the entry of 2026-11-23, as the orchestrator's entry of 2026-12-01 lists them.
- **Next:**
  - Verify #65's and #68's PRs as they open. Whichever merges second takes `main` in (the harness file and the counts row).
  - After the Fable reset: resume #58 in its thread (lane 1), once #68 no longer needs lane 1's ports.
  - #69 goes after #65 (both edit `app/log_hygiene.py` and rule 20's loggers). #70 goes after #58. #67 waits for its diagnosis brief. #60 and #61 go after #58 (the env templates and `config.py`). In M1, #49, #50, #53 and #56 are ready; #53 before #56.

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
  - `docs/design.md` → Open, and the items carried from the entry of 2026-11-23, as the orchestrator's entry of 2026-12-01 lists them.
- **Next:** verify #58's and #64's PRs as they open and run their rounds. M0's other open issues are #60, #61 and #65: ready, automatic reviews, waiting for a lane. #60 and #61 touch the env templates and `config.py`, which #58 also edits, so they go after #58. #65 shares `app/log_hygiene.py` and rule 20 with #64, so it goes after #64. In M1, #49, #50, #53 and #56 are ready without the owner; #53 goes before #56.

## 2026-12-01 — Claude Code (Opus 5.5, worker, lane 2) — #34: PR #63 at `3065701`, round 1 GO with four P3s, answered; waiting on the owner
- **Done:**
  - PR #63 closes #34.
    - Rule 20 is rewritten to the owner's contract: what goes back only to the caller may name its keys, what the server keeps holds only server-owned text, and each part of a refusal is the server's by how it was made.
    - `app/refusals.py` is rewritten: registered rules, words only from pydantic's template, a registered rule or a fixed sentence, and a check of kept parameters against the whole request. The JSON-RPC wording tables live there too.
    - New `app/mcp_transport.py`: every JSON-RPC error keeps its code and envelope, with a registered message and no `data`.
    - FastMCP masks tool exceptions, and the MCP libraries' log records fail closed.
    - `security_event.target` is a route template or `unrouted`; `docs/schema.md`'s row changed with it.
    - `text_unstorable` is a registered rule with a browser catalogue entry and a shared fixture.
  - Tests and harness: `tests/test_refusal_provenance.py` (61). The harness has 582 cases, and all 53 `redact-*` and `prov34-*` mutants are killed.
  - Briefed round 1 (Codex, GPT-6.1 Sol): GO at `3065701` with four P3s. I reproduced all four at `3065701` and answered on the PR (issuecomment-7311585340). The PR body's counts and coverage record are updated; the head did not move.
- **Decisions:**
  - Deliberate calls 1 to 13 stand. Call 3 is qualified by findings 2 and 4.
  - Per finding: fix 1, 2 and 4 (here or filed, the owner's choice); file 3 separately, swept to the access log's method.
- **State:**
  - Head `3065701`, CI green (Backend 3278 passed, 1 xfailed).
  - Codex connector's opening pass covered `3065701` with no findings, and its second pass is unspent. Greptile has not posted.
  - Finding 4 is a regression from `main`: `{"name":"1","scopes":[]}` loses `min_length`.
  - `serialbox_test_34` is kept for reruns; drop it when the PR closes. The negative-control and probe worktrees are removed.
  - The PR is not linked to the T3 thread: the link tool needs a thread id this client does not have.
  - Whichever of #58 and #34 merges second merges `main` in.
- **Waiting on the owner:** fix the four findings on this branch or file them; approval of rule 20's wording and the `docs/schema.md` row; follow-ups 1 to 7.
- **Next:** if the owner wants fixes here, push them, ask `@codex review` once, and the orchestrator starts briefed round 2 at the new head. Otherwise file the issues and merge at `3065701`.
- **Merged:** 2026-12-02 as `fe80e75`, at `3065701`, on the owner's word, with rule 20's rewrite, the `security_event.target` row and the fail-closed MCP library logging approved. The findings are filed, not fixed here: 1, 2 and 4 with follow-ups 5 to 7 as #64, and 3 as #65. The worktree and `serialbox_test_34` are removed.

## 2026-12-01 — Claude Code (Fable 5.2, orchestrator) — #21, #35, #19, #22 and #57 merged; #34 and #58 answered and started; #53 and #56 to #62 filed
- **Done:**
  - Five PRs merged on the owner's sign-off, each with its own entry below or in `.agents/handoff/2026-12.md`: PR #51 (#21) as `afcbd39`, PR #52 (#35) as `5c0b8e0`, PR #54 (#19) as `68b11ba`, PR #55 (#22) as `a4d9d1a`, PR #59 (#57) as `cfb32ff`.
  - Filed at the owner's direction: #53 (a token name over the limit gets a code of its own; M1), #56 (the access-token form's wiring is tested; M1), #57 (merged above), #58 (the first start requires a reference currency somebody chose; M0, `briefed-review`), #60 (what changing the OIDC issuer or the sign-in mode does to the bound administrator; M0), #61 (a startup refusal names a configuration file the operator has; M0), #62 (the configuration reference says how to change the database password; `documentation`, `owner`).
  - The owner's answers are recorded on #34 (issuecomment-7307394930) and #58 (issuecomment-7306460592, issuecomment-7307395488), and `owner` is removed from both.
  - `.agents/testing-and-review.md`: the from-empty recipe's `psqlc` names the main checkout's Compose project, and "More than one session at a time" says why. From a worktree the old line answered `service "db" is not running`.
  - One lesson: `.agents/lessons.md` → "A runtime check that sent one kind of request" (#35).
- **Decisions (the owner's, 2026-12-01):**
  - #34: the contract goes by where the text ends up. `security_event.target` holds a route template or a fixed marker. The access log keeps the path. A field path names the caller's keys in the response only. The OAuth public-parameter exception stands, reworded.
  - #58: the reference currency is chosen on the setup screen, at claim. A database that already holds `AUD` is left alone. Changing the currency later is a later issue.
  - The password wiring is part of #22. #19's two siblings were one issue (#57).
  - PRs #54 and #55 were merged at a merge commit of `main` once it was green and the orchestrator had compared it with a mechanical merge.
- **State:**
  - `main` is `cfb32ff` plus this entry. Two migrations, one head (`002`). CI at `53476dc`, whose tree is `main`'s: backend 3217 passed, 1 xfailed. Vitest 266; e2e 17 from empty. The mutation harness has 553 cases.
  - **In flight, started at the end of this session:** #34 on lane 2 (implementer; it owns `backend/app/refusals.py`, `backend/tests/test_refusal_redaction.py`, the event target in `backend/app/services/audit.py` and rule 20), and #58 on lane 1 (design seat; questions first, no PR until the owner answers them). #34 owes a briefed round, which the orchestrator starts. #58's build adds a field to `POST /auth/setup`, which #34's file inventories: the second of the two to merge takes `main` in.
  - No PR is open. The databases left are `serialbox` and `serialbox_test`; the second was there when this session started, and no lane made it.
  - Each PR was re-measured by the orchestrator in its own checkout: a negative control and breaks of its own. On PR #52 that found a defect the suite, the mutants and the Codex pass had not (the lesson above).
  - A worker's session may not be able to wait on its PR's checks: three of five handed back as soon as the PR opened. The orchestrator watched each PR and sent the sign-off and any merge of `main` to the worker's thread. `t3_thread_wait` returned at once on a running worker here, so the wait was a background `gh pr list` loop until the PR existed, then the PR watch.
  - Greptile posted on none of PRs #51, #52, #54, #55 and #59. Whether it is still enabled is unchecked.
  - Merged remote branches not deleted: twelve, from `4-migration-001` to `57-release-template-warnings`.
  - Known limits, each with its issue: a membership recreated in another tenant puts the new tenant on a refused token's row (#47); sign-out by a session whose principal has no membership ends nothing (#48). No M0 operation reaches either. Both block any work that lets a membership be removed, moved or restored.
- **Waiting on the owner:**
  - #58's design-seat questions, when its thread hands them back.
  - #62 (the docs site). #47's question. #39's two questions. #33's question, #27 and #11.
  - From `docs/design.md` → Open: the dark palette, the control edge colour (`#8F897B` is proposed), Radix or React Aria, whether the Records entries ever hide, the flow for correcting a kind (#42), and the brief's "UI design milestone" line.
  - Unchanged from the entry of 2026-11-23, archived (`.agents/handoff/2026-11.md`): its unfiled items (four from #9's worker, three older), whether rules 2 and 18 should say splitting a kit is M2's, and the stale "Nothing is built yet" paragraph in `AGENTS.md`.
- **Next:** M0's open issues are #34 and #58 (in flight), and #60 and #61 (ready, automatic reviews, waiting for a lane; both touch the templates' tests or `config.py`, and neither overlaps #34). In M1, #49, #50, #53 and #56 are ready without the owner; #53 goes before #56.
