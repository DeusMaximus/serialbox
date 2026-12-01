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

## 2026-12-01 — Claude Code (Fable 5.2, orchestrator) — #21, #35, #19 and #22 merged; #53 and #56 to #58 filed; both lanes free
- **Done:**
  - Four PRs merged on the owner's sign-off, each with its own entry below or in `.agents/handoff/2026-12.md`: PR #51 (#21) as `afcbd39`, PR #52 (#35) as `5c0b8e0`, PR #54 (#19) as `68b11ba`, PR #55 (#22) as `a4d9d1a`. Every ready M0 issue the last entry named is closed.
  - Filed at the owner's direction: #53 (a token name over the limit gets a code of its own; M1), #56 (the access-token form's wiring is tested; M1), #57 (the release template says which settings are read once, and carries the source template's warnings; M0), #58 (the first start requires a reference currency somebody chose; M0, `owner`, `briefed-review`).
  - `.agents/testing-and-review.md`: the from-empty recipe's `psqlc` names the main checkout's Compose project, and "More than one session at a time" says why. From a worktree the old line answered `service "db" is not running` (found by #22's worker, reproduced here).
  - One lesson: `.agents/lessons.md` → "A runtime check that sent one kind of request" (#35).
- **Decisions (the owner's, 2026-12-01):**
  - The password wiring is part of #22.
  - The first start requires an explicit reference currency, never a default (#58). How the choice is made is not decided.
  - #19's two siblings are one issue (#57).
  - PRs #54 and #55 were merged at a merge commit of `main` once it was green and the orchestrator had compared it with a mechanical merge.
- **State:**
  - `main` is `a4d9d1a` plus this entry. Two migrations, one head (`002`). At PR #55's `25d00f3`, whose tree is `main`'s: backend 3202 passed, 1 xfailed; vitest 266; e2e 17 from empty. The mutation harness has 541 cases.
  - Lanes 1 and 2 are free. No PR is open. Every lane and verification worktree is removed. The databases left are `serialbox` and `serialbox_test`; the second was there when this session started, and no lane made it.
  - Each PR was re-measured by the orchestrator in its own checkout: a negative control and mutants of its own, listed in its reports to the owner. On PR #52 that found a defect the suite, the 22 mutants and the Codex pass had not (the lesson above), fixed in `f5ef367`.
  - A worker's session may not be able to wait on its PR's checks. #19's and #22's handed back as soon as the PR opened, and the orchestrator watched the PR and sent the sign-off and the merge of `main` to the worker's thread. `t3_thread_wait` returned at once on a running worker here, so the wait was a background `gh pr list` loop until the PR existed, then the PR watch.
  - Greptile posted on none of PRs #51, #52, #54 and #55. Whether it is still enabled is unchecked.
  - Merged remote branches not deleted: eleven, from `4-migration-001` to `35-refusal-walk-inventory`.
  - Known limits, each with its issue: a membership recreated in another tenant puts the new tenant on a refused token's row (#47); sign-out by a session whose principal has no membership ends nothing (#48). No M0 operation reaches either. Both block any work that lets a membership be removed, moved or restored.
- **Waiting on the owner:**
  - #58's questions: where the currency is chosen (configuration, or the setup screen at claim), what a database already holding `AUD` gets, and whether it can be changed later. The setup-screen answer changes the schema, the seed row and rule 17.
  - #34's two questions, before M1's first service. #47's question. #39's two questions. #33's question, #27 and #11.
  - From `docs/design.md` → Open: the dark palette, the control edge colour (`#8F897B` is proposed), Radix or React Aria, whether the Records entries ever hide, the flow for correcting a kind (#42), and the brief's "UI design milestone" line.
  - Unchanged from the entry of 2026-11-23, archived (`.agents/handoff/2026-11.md`): its unfiled items (four from #9's worker, three older), whether rules 2 and 18 should say splitting a kit is M2's, and the stale "Nothing is built yet" paragraph in `AGENTS.md`.
- **Next:** M0 has three issues left. #57 is ready (automatic reviews; it builds on #19's tests). #34 and #58 are the owner's. In M1, #49, #50, #53 and #56 are ready without the owner; #53 and #56 touch the same form, so #53 goes first and #56 follows it.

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

## 2026-12-01 — Claude Code (Opus 5.5, worker, lane 1) — #21: PR #51 at `22734c2`, CI green, Codex clean, waiting for the owner's merge
- **Done:**
  - PR #51 closes #21.
  - **Merged:** `afcbd39`, squashed at `22734c2` on the owner's sign-off (2026-12-01). The Codex connector's opening pass covered `22734c2` with no findings, and its second pass was not spent. No briefed round was owed. Filed at the owner's direction: #53 (a token name over the limit is refused with a code of its own; M1).
  - `frontend/src/lib/serviceText.ts` makes the browser trim with Python's whitespace set and count characters (code points), as the service does.
  - New `lib/password.ts` and `lib/tokenName.ts`; `loginName.ts` gains `submittedLoginName`.
  - `AuthGate.tsx` and `AccessTokensSection.tsx`:
    - drop `minLength: 12` and both `maxLength` attributes;
    - check through the new functions;
    - submit the value as the service stores it.
  - New fixtures `passwords.json` (15 rows) and `token-names.json` (20 rows), each read by a backend test and a frontend test.
  - Two e2e tests for a pasted value being cut, both red on `main`.
  - 12 tracked mutation cases (`pw-*`, `tokname-*`) and 15 browser-side mutants run by hand under vitest, all killed. The orchestrator re-measured the negative control and ten mutants of its own at `22734c2`, all killed.
- **Decisions:**
  - Deliberate calls 1 to 5 on PR #51:
    1. The checks are tested as functions, not through the forms; #22 owns a component harness.
    2. The setup token's `trim()` stays.
    3. A too-long token name gets a new message, `validation.nameTooLong`.
    4. The sign-in screen submits the name the way the setup screen does.
    5. The fixtures are literal, long rows included.
  - The Codex re-review was not spent: the opening pass is the outside read at the current head (the orchestrator agreed).
- **State:**
  - CI green at `22734c2` (5 checks). Backend 3038 passed, 1 xfailed. Vitest 266. E2E 15 from an empty database. The mutation harness has 521 cases.
  - PR #51 and #35's PR both change `backend/mutation_test.py` and the harness row in `.agents/testing-and-review.md`. Whichever merges second takes `main` in with a merge commit and fixes up the count.
  - `serialbox_test_21` and the lane 1 worktree remain; the orchestrator drops them at close-out.
- **Waiting on the owner:**
  - The merge of PR #51.
  - Whether to file the token-name `value.out_of_range` code issue (proposed on PR #51).
- **Next:** after the merge, check that #21 closed, then drop `serialbox_test_21` and remove the lane 1 worktree.
