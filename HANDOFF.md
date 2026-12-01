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
  - Two observations from #58's design seat, unfiled: the membership a claim creates is tenant-owned but recorded only in the security-event log; `docs/schema.md` doesn't say where a currency's minor-unit exponent comes from.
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

## 2026-12-01 — Claude Code (Opus 5.5, worker, lane 1) — #57: PR #59 open at `53476dc`, CI and the automatic reviews pending
- **Done:**
  - PR #59 closes #57. Both templates now say the `POSTGRES_*` settings are read once, when the db service first initialises its empty volume, and that a later change in `.env` leaves `migrate` and the API refused. `release.env.example` carries `.env.example`'s warnings for `WEB_BIND` (firewall, plain HTTP), `ALLOWED_HOSTS` (421, lockout, recovery), `PUBLIC_BASE_URL` (403 behind HTTPS, MCP identity) and `MCP_OAUTH_SIGNING_KEY` (identity), each in the comment directly above its setting. `.env.example`'s signing-key line gains "linked".
  - **Merged:** `cfb32ff`, squashed at `53476dc` on the owner's sign-off (2026-12-01). CI was green at `53476dc` (Backend 3217 passed, 1 xfailed). The Codex connector's opening pass covered `53476dc` with no findings, and its second pass was not spent. No briefed round was owed. The orchestrator re-measured the negative control (11 red), seven breaks of its own (all killed) and the read-once claim on `postgres:16`. Filed at the owner's direction: #60 (what changing the OIDC issuer or the sign-in mode does to the bound administrator; M0), #61 (a startup refusal names a configuration file the operator has; M0), #62 (the configuration reference says how to change the database password; `documentation`, `owner`). The fourth proposal, a tighter one-comment-per-setting check, was not filed.
  - `backend/tests/test_release_artifacts.py`: literals `WARNED_IN_BOTH_TEMPLATES` (7 settings → phrases) and `NOT_WARNED_IN_BOTH_TEMPLATES` (7 → reasons), the helper `comment_above()`, a sweep test, and 14 phrase checks (ids `<SETTING>-source` and `<SETTING>-bundle`).
  - `mutation_test.py`: 12 `env57-*` cases, all killed. The harness has 553 cases.
  - Measured the read-once claim on `postgres:16`, through `psql` and through `alembic upgrade head`; the image's own documentation says the same.
- **Decisions:** Deliberate calls 1 to 5 on PR #59. The release template keeps the consequence phrases, not the blocks word for word. The Postgres-password recovery is left to the docs. `AUTH_MODE` and `OIDC_ISSUER` are exempt and proposed as an issue.
- **State:**
  - Head `53476dc`. Locally: backend 3217 passed, 1 xfailed; ruff clean; no migration; frontend untouched. Negative control on `main` at `3f76530`: 11 red / 72 green.
  - At hand-back CI had just started (Changes pending), and no review had posted.
  - Database `serialbox_test_57` is kept for review reruns; drop it when the PR closes. The negative-control worktree and all Docker leftovers are removed.
- **Waiting on the owner:**
  - The PR's merge.
  - Four proposed issues: what a later `OIDC_ISSUER` or `AUTH_MODE` change does to the bound administrator; the docs site's Postgres-password section; `config.py`'s "(see .env.example)" in a bundle; optionally, a tighter one-comment-per-setting check.
- **Next:** Answer any Codex or Greptile finding on PR #59. Re-review with `@codex review` only after a fix commit, and only once. Then hand back for merge.

## 2026-12-01 — Claude Code (Opus 5.5, worker, lane 2) — #22: PR #55 merged with `main`, head `25d00f3`, waiting for the owner's merge
- **Done:**
  - PR #55 closes #22: `frontend/e2e/setup.spec.ts` drives the setup form in a browser with every row of `login-names.json` and `passwords.json`. A refused value shows its message on its field and sends nothing. An accepted value sends the canonical name and the password exactly as typed. Session and setup requests are answered in the page, so the test never claims the instance.
  - **Merged:** `a4d9d1a`, squashed at `25d00f3` (2026-12-01). CI was green at `25d00f3` (Backend 3202 passed, 1 xfailed; e2e 17 from empty). The Codex connector's opening pass covered `4fed4bd` with no findings and its second pass was not spent. The orchestrator compared `25d00f3` with a mechanical merge of its parents: it differs only in the resolved "Running the suites" rows. No briefed round was owed.
  - The owner signed off at `4fed4bd`, where CI was green and the Codex connector's opening pass had no findings. The owner ruled that the password wiring is part of #22 (Deliberate call 2 stands). The proposed issue is filed as #56.
  - Merged `main` at `68b11ba` into the branch (merge commit `25d00f3`, not a rebase). The one conflict was "Running the suites" in `.agents/testing-and-review.md`: kept the branch's E2E row (~17) and `main`'s harness row (541 cases).
  - On `25d00f3`: backend 3202 passed, 1 xfailed; vitest 266; the from-empty e2e recipe 17 passed, then 1 principal and 0 live tokens. The PR body now names the merge head and its counts.
- **Decisions:** none new. Deliberate calls 1 to 3 on PR #55 stand; the owner settled call 2.
- **State:**
  - Head `25d00f3`, mergeable. CI on `25d00f3` was running at hand-back. No Codex re-review was asked for, on the orchestrator's instruction.
  - `origin/main` is at `eaa7c29`, one hand-off commit past `68b11ba`. It touches only `HANDOFF.md` and `.agents/handoff/` and does not conflict.
  - `serialbox_test_22` and `serialbox_e2e_22` are dropped. The lane 2 worktree remains.
- **Waiting on the owner:** the merge of PR #55, after the orchestrator compares `25d00f3` with a mechanical merge of `4fed4bd` and `68b11ba`.
- **Next:** after the merge, check that #22 closed and remove the lane 2 worktree. #56 (the access-token form's wiring) can use the same approach as `setup.spec.ts`.
