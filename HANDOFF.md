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

## 2026-12-01 — Claude Code (Fable 5.2, orchestrator) — #41, #32 and #20 merged; #47 to #50 filed; both lanes free
- **Done:**
  - Three PRs merged on the owner's sign-off, each with its own entry below: PR #44 (#41) as `8ddc540`, PR #45 (#32) as `7b47dc8`, PR #46 (#20) as `6003b45`.
  - Filed at the owner's direction: #47 (a personal access token stores the tenant it was issued in; `owner`, `briefed-review`, M3), #48 (sign-out ends and audits a recognised session whatever its principal resolves to; `briefed-review`, M3), #49 (keys and indexes compared with the document by definition; M1), #50 (the dated-fact shape check gets an SQL expression in the document; M1).
  - Notes posted: #23 (its second list is ten rows now), #32 (its Scope line corrected), #33 (its null-tenant wording should cover the refused-token path).
- **Decisions (the owner's, 2026-12-01):**
  - #41, finding 3: revision 002's downgrade stops on any category. Rule 17 is unchanged.
  - #32: a refused token's audit row takes its tenant from the principal's membership while there is one, and null without. Accepted as an interim until #47. The briefed round preferred null throughout; the owner had both readings.
  - Both lanes may run. The orchestrator chose #32 and then #20 for them from the ready M0 issues.
- **State:**
  - `main` is `6003b45` plus this entry. Two migrations, one head (`002`). Backend suite at the merged head's tree: 2964 passed, 1 xfailed. The mutation harness has 509 cases.
  - Lanes 1 and 2 are free. No PR is open. Every lane and reviewer worktree is removed and only the `serialbox` database is left.
  - Known limits, each with its issue: a membership recreated in another tenant puts the new tenant on a refused token's row (#47); sign-out by a session whose principal has no membership ends nothing (#48). No M0 operation reaches either. Both block any work that lets a membership be removed, moved or restored.
  - Greptile has posted on none of PRs #37, #40, #44, #45 and #46. Whether it is still enabled is unchecked.
  - Merged remote branches not deleted: `38-forms-and-roles`, `41-spec-fixes-from-review`, `32-revoked-token-audit-principal`, `20-schema-tests-whole-document`, and three older ones.
- **Waiting on the owner:**
  - #47's question (what tokens that already exist get). #39's two questions. #34's two questions, before M1's first service. #33's question, #27 and #11.
  - From `docs/design.md` → Open: the dark palette, the control edge colour (`#8F897B` is proposed), Radix or React Aria, whether the Records entries ever hide, the flow for correcting a kind (#42), and the brief's "UI design milestone" line.
  - Unchanged from the entry of 2026-11-23, now archived (`.agents/handoff/2026-11.md`): its unfiled items (four from #9's worker, three older), whether rules 2 and 18 should say splitting a kit is M2's, and the stale "Nothing is built yet" paragraph in `AGENTS.md`.
- **Next:** the ready M0 issues are #19, #21, #22 and #35 (automatic reviews each; #22 may ask before adding a component harness). M0 also holds #34, which is the owner's. #49 and #50 are ready in M1 and touch only the schema tests and one Conventions passage.

## 2026-12-01 — Claude Code (Opus 5.5, worker, lane 1) — #20: PR #46 merged with `main` at `c588c1c`, CI green, owner signed off
- **Done:**
  - PR #46 closes #20. It is tests only.
  - It compares every column row (575), each Appendix A list's whole accepted set (68 lists, plus `token_scope`, the form columns and the open vocabularies), and the null case of all 89 checks a table section gives an expression for that compare a nullable column. The null cases use the document's own SQL as the oracle.
  - 37 mutation cases (`doc20-*`, `read20-*`, `db20-*`), all killed.
  - The owner signed off at `de8b6e3`. After PR #45 merged as `7b47dc8`, `origin/main` was merged in as `c588c1c`. The one hand resolution is the harness row in `.agents/testing-and-review.md`, now 509 cases.
  - **Merged:** `6003b45`, squashed at `c588c1c` on the owner's sign-off (2026-12-01). The Codex connector's clean opening pass at `de8b6e3` was the outside read; no briefed round was owed. The orchestrator compared `c588c1c` with the mechanical merge of its parents (only the harness row differs) and made four breaks of its own at `de8b6e3`, each caught. #20 is closed. Filed at the owner's direction: #49 (keys and indexes compared by definition, M1) and #50 (the dated-fact shape check gets an SQL expression in the document, M1). `serialbox_test_20` is dropped and the lane 1 worktree removed.
- **Decisions:**
  - `docs/schema.md` gains a standard-column type table and Type and Null columns on the dated-fact convention table.
  - `personal_access_token.scopes`'s type cell now names `token_scope`.
  - `varchar` is allowed only on the starter template's tables.
  - The details are under Deliberate calls 1 to 7 on PR #46.
- **State:**
  - CI green at `c588c1c` (5 checks). Backend suite: 2964 passed, 1 xfailed.
  - The 17 `doc20-*` cases are still killed on the merge.
  - The Codex connector's pass at `de8b6e3` was clean. Greptile posted nothing.
  - Lane 1 still holds `serialbox_test_20` and the worktree.
- **Waiting on the owner:** the merge of PR #46. The orchestrator compares `c588c1c` with the mechanical merge of its parents first. Done, see **Merged**.
- **Next:**
  - After the merge, drop `serialbox_test_20`, remove the lane 1 worktree, and check that #20 closed.
  - Two follow-ups are proposed, not filed: comparing keys and indexes by definition, and giving the dated-fact shape checks an SQL expression in the document.
