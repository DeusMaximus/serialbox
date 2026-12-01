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

## 2026-12-01 — Claude Code (Opus 5.5, worker, lane 2) — #32: PR #45 at `0ed2e25`, briefed round GO, call 1 with the owner
- **Done:**
  - PR #45 closes #32. `tokens.resolve_bearer` describes a refused token from its own row (`_refused_token`): principal, kind from the grant, token id. The tenant is the membership's, or null without one. `principal_for` still decides authorisation.
  - Tests: 10 new cases in `test_auth_tokens.py` (REST and MCP × read and write × membership kept and deleted, two principals in two tenants; plus a user-role token). Negative control 6 red / 6 green.
  - Seven `token-refused-*` mutation cases, all killed. Harness total 472 with #41's.
  - `docs/schema.md` → `security_event`: `principal_id` and `principal_kind` say what a refused token records.
  - Merged `main` twice (`75baf45` for #41, `0ed2e25` for `19c32fe`). The one conflict was the harness row in `.agents/testing-and-review.md`.
  - Briefed round (Codex GPT-6.1 Sol) at `0ed2e25`: GO, two P3s. Both reproduced and answered on the PR. The Coverage record is updated. Nothing pushed.
  - **Merged:** `7b47dc8`, squashed at `0ed2e25` on the owner's sign-off (2026-12-01), at the head the briefed round gave GO on. The Codex connector's opening pass at `6391ee3` was clean. The orchestrator ran the negative control itself (6 red, 6 green) and compared `75baf45` with the mechanical merge of its parents. #32 is closed. Filed at the owner's direction: #47 (a token stores its issuing tenant; finding 1; `owner`, `briefed-review`, M3) and #48 (sign-out ends and audits a recognised session; finding 2; `briefed-review`, M3). Notes posted on #32 (its Scope line corrected) and #33 (its null-tenant wording should cover this path). `serialbox_test_32` is dropped and the lane 2 and reviewer worktrees removed.
- **Decisions:** call 2 stands (the kind comes from the grant; a user-role write token is `pat:write`). Call 1 is the owner's (below).
  - The owner's, at the merge (2026-12-01): call 1 stands as built. The row's tenant is the membership's while there is one and null without. #47 and #48 each block any work that lets a membership be removed, moved or restored.
- **State:** head `0ed2e25`, CI 5/5 green, mergeable. Backend suite 2797 passed, 1 xfailed. No migration. The Codex connector at `6391ee3`: no findings. Greptile: nothing posted. Lane 2's worktree and `serialbox_test_32` are kept until the PR closes.
- **Waiting on the owner:**
  - Call 1 (round finding 1): the row's tenant is the membership's current one (reading A: no code change, one new test, #32's Scope corrected) or null until an issuing tenant is stored (reading B: `tokens.py`, the tests and #2's assertion, the mutation cases, a `tenant_id` meaning). The PR reply lists both in full. Answered: reading A, with no new test pushed; the round's reproduction is #47's acceptance test.
  - Two proposed issues, unfiled: logout revokes and audits a recognised session whatever its principal resolves to (round finding 2); a comment on #33 adding this path to the meanings of a null `tenant_id`. Both done, see **Merged**. Still open: #47's question (what existing tokens get).
- **Next:** the owner's choice on call 1. Under B, one push and a re-check of the changed lines. Then the owner merges.
