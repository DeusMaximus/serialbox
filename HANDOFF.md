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

## 2026-12-01 — Claude Code (Opus 5.5, worker, lane 1) — #19: PR #54 signed off at `f1b523e`, `main` merged in at `3458151`, waiting for the merge
- **Done:**
  - PR #54 closes #19. The owner signed off at `f1b523e`. CI was green there (Backend 3046 passed, 1 xfailed). The Codex connector's opening pass covered `f1b523e` with no findings, and it was not asked again. Greptile did not post.
  - **Merged:** `68b11ba`, squashed at `3458151` (2026-12-01). CI was green at `3458151` (Backend 3202 passed, 1 xfailed). The orchestrator compared `3458151` with a mechanical merge of its parents: it differs only in the resolved harness row. No briefed round was owed. Filed at the owner's direction: #57 (the release template says which settings are read once, and carries the source template's warnings; M0) and #58 (the first start requires a reference currency somebody chose; M0, `owner`, `briefed-review`).
  - `release.env.example` now carries `# REFERENCE_CURRENCY=AUD` with `.env.example`'s read-once block, word for word.
  - New tests in `test_release_artifacts.py`:
    - the setting and its warning, equal to `.env.example`'s;
    - every setting in `.env.example` is either in the release template or in the literal `LEFT_OUT_OF_THE_RELEASE_TEMPLATE` list (8 settings, each with its reason);
    - a bundle's `.env` reaches `migrate` and `api`.
  - New test in `test_schema_seeds.py`: no revision after 001, run down or up, rewrites a stored currency. It covers two tenants and a row holding the default.
  - `ci_changes.py` sends `.env.example` to Backend as well as Integration.
  - 13 tracked `env19-*` mutation cases, all killed.
  - `main` at `5c0b8e0` (#35) merged in with `3458151`. The only conflict was the harness row, resolved to 541 cases.
- **Decisions:**
  - Deliberate calls 1 to 7 on PR #54.
  - The owner's decisions today (2026-12-01):
    - The two proposed issues become one M0 issue: what the release template does not tell an operator (the Postgres credentials the db image reads once; the warnings it drops for `ALLOWED_HOSTS`, `PUBLIC_BASE_URL`, `MCP_OAUTH_SIGNING_KEY` and `WEB_BIND`).
    - The first start will require an explicit reference currency rather than defaulting to `AUD`. That is filed as its own issue, and it supersedes Deliberate call 2's commented-out default.
- **State:**
  - Merged tree at `3458151`, run locally: Backend 3202 passed, 1 xfailed. Harness 541 cases, no anchor problems. Lint and format clean.
  - CI at `3458151` was starting when handed back.
  - `main` is one hand-off commit ahead (`295a723`, `HANDOFF.md` and `.agents/handoff/` only), and it does not conflict.
  - `serialbox_test_19` and the lane 1 worktree remain.
- **Waiting on the owner:** the merge of PR #54, after the orchestrator compares `3458151` with a mechanical merge.
- **Next:**
  - After the merge, check that #19 closed, then drop `serialbox_test_19` and remove the lane 1 worktree.
  - File the two issues the owner decided on.

## 2026-12-01 — Claude Code (Opus 5.5, worker, lane 2) — #35: PR #52 at `e82bc48`, CI green, waiting on the owner
- **Done:**
  - PR #52 closes #35. It changes tests and docs only: `backend/tests/test_refusal_redaction.py`, `backend/mutation_test.py`, `.agents/testing-and-review.md`.
  - **Merged:** `5c0b8e0`, squashed at `e82bc48` on the owner's sign-off (2026-12-01). The Codex connector's two passes covered `5bbce39` and `f5ef367`, both clean. `e82bc48` is the merge of `main`: the orchestrator compared it with a mechanical merge of the same parents, and it differs only in the resolved harness row. No briefed round was owed. No follow-up issue filed.
  - `INVENTORY` is a hand-written literal of all 26 (method, path) entries the app registers and what each reads. It is compared with the route table in both directions, in local and OIDC mode.
  - Bodies the walk can't name fields in are refused: an untyped, text, form, double or embedded body.
  - Routes listed as taking no body are sent JSON, form and multipart bodies and refused if they read one (`Request.stream`, `Request.receive`).
  - Each body field also gets each shape in an otherwise valid request, in four states: signed in, unclaimed, claimed, OIDC unbound. Text fields also get the secret at the schema's length limit, which is what reaches the token name's service check.
  - Seven `redact-` mutation cases: `redact-service-token-name` and six `redact-walk-*`. All killed.
  - The orchestrator's finding at `5bbce39` (a `request.form()` handler went unseen) is fixed in `f5ef367`.
  - `main` at `afcbd39` (#21) is merged in as `e82bc48`; the one conflict, the harness row, was resolved by hand.
- **Decisions:** seven deliberate calls, listed on PR #52. The main ones:
  - The reads check runs requests rather than scanning source.
  - The schema-limit value is read off the model.
  - A shape a field accepts and stores is not held, since a stored record is not a refusal.
  - The discovery documents are listed as `protocol`, and the `/mcp` mount's routes are left to the MCP sections.
- **State:**
  - CI green at `e82bc48` (5 checks). Backend suite on the merged tree: 3194 passed, 1 xfailed. Harness: 528 cases, `-k redact-` 24/24 killed.
  - The Codex connector's two passes are spent (`5bbce39`, `f5ef367`, both clean). Greptile posted nothing.
  - `serialbox_test_35` is dropped. The lane 2 worktree is still there.
  - Known limits, in the PR's Coverage record:
    - A body read behind an earlier refusal, or through `Request`'s private `_receive`, goes unseen.
    - The OIDC callback's query values aren't walked (#34's ground).
- **Waiting on the owner:** the review and merge of PR #52.
- **Next:**
  - After the merge, remove the lane 2 worktree and the merged branch.
  - #53 will change the code `test_the_token_name_at_the_schema_s_bound_is_the_service_s_refusal` asserts.
