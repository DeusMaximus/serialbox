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

## 2026-12-01 — Claude Code (Opus 5.5, worker, lane 1) — #41: PR #44 at `0c72c64`, CI green, Codex clean, ready for the owner
- **Done:**
  - PR #44 closes #41. Revision 002's downgrade stops on any category (the owner's choice for finding 3), so the re-added `tags_by_default` default lands on no row; rule 17 is unchanged.
  - `docs/schema.md`: a form corrected to `accessory` is refused while the item has a present slot, and no writer gives an accessory a slot (a new row in "Left for M1 by #38"); an archive row whose id is present is skipped before its fields are read, so an older archive leaves a corrected form alone; the visibility sentence beside S11 and in Q24 keeps ownership and read-all access; the stale "foreign key that had to go" line is gone.
  - `backend/tests/test_schema_revision_stops.py`: 17 tests over every stop of revision 002, both directions, in a rolled-back transaction. Mutation harness: 4 `db-stop-*` cases, all killed; it now has 465 cases (362 `db-`).
  - Reviews: the Codex connector at `0c72c64` found nothing, so no re-review. Greptile posted nothing, as on #40 and #37.
  - **Merged:** `8ddc540`, squashed at `0c72c64` on the owner's sign-off (2026-12-01, issuecomment on the PR), which approved its Deliberate calls. The Codex connector's clean opening pass at that head was the outside read; no briefed round was owed. The orchestrator ran the negative control itself (the new tests on `0f1d0d6`'s revision 002: 7 red, 10 green, three `DID NOT RAISE` on a null-tag category). #41 is closed. `serialbox_test_41` is dropped and the lane 1 worktree removed. No issue filed.
- **Decisions:** the downgrade's combined section-or-category stop is split into two stops with their own messages. The other choices are listed under Deliberate calls on PR #44.
- **State:** CI green at `0c72c64` (5 checks). Backend suite: 2787 passed, 1 xfailed. "Left for M1 by #38" has ten rows: one new, two changed; #23's copy of the nine is out of date. Lane 1's database is dropped; the worktree is clean and still to be removed by the orchestrator.
  - Added by the orchestrator at the merge: lane 1 is free. Lane 2 holds #32 (PR #45, open at `6391ee3`, `briefed-review`); its worker has been asked to merge `main` at `8ddc540` in before the briefed round. #20 waits for no one now that #41 is merged.
- **Waiting on the owner:** the merge of PR #44, which approves its Deliberate calls (the migration change and the spec changes). Done, see **Merged**. Still open: whether a note on #23 may say its nine rows are now ten.
- **Next:** after the merge, tell #23 about the changed table, and check that #41 closed.

## 2026-11-30 — Claude Code (Fable 5.2, design seat, lane 1; orchestrator) — #38 merged as `3921b49`: five forms, revision 002; #41 to #43 filed

- **Done:**
  - PR #40 closed #38. **Merged:** `3921b49`, squashed at `fce782b` on the owner's sign-off (2026-11-30), which approved every Deliberate call, call 7 and the changes to the brief and to rules 1, 8 and 17 included (issuecomment-7265738083 on the PR).
  - `docs/schema.md`: five forms, *What may go in what*, *A form never changes*, *Which kinds use tags*, two cost figures in place of "as connected", Q15 to Q24, and a "Left for M1 by #38" table of nine service rules with the writers each binds.
  - Revision 002: `item_form` gains `accessory` and `expansion`, `system_role` gains `smartphone`; `installations`, `links` and `role_periods` repeat the form of the item they name as a third key column, with four checks; those five keys are `ON UPDATE CASCADE`; four `asset_tags_…` settings on `tenant_settings`; `sections.asset_tags_in_use`; `categories.asset_tags_in_use` replaces `tags_by_default`. It stops on rows it would have to guess about, going up and going down.
  - Reviews: the Codex connector's two passes (clean), the implementer seat's check at `77181ee` (14 findings, all answered: issuecomment-7264421718), and the briefed round at `fce782b` (Codex: GO, five P3s, answered: issuecomment-7264757660).
  - Filed at the owner's direction: #41 (the round's five P3s), #42 (the form-correction operation and its screen flow, `briefed-review`), #43 (M2: the Infrastructure section's tag seeds). A comment on #23 adds the nine rules of "Left for M1 by #38" to what it tracks.
- **Decisions (the owner's, 2026-11-30, on #38 and PR #40):**
  - An accessory is an end of a *used with* link and of no other. What it is plugged into is not recorded.
  - A form recorded wrongly is corrected in place. This withdrew the earlier "removed and created again". A row the new form can have does not block the correction, and a closed row blocks as an open one does.
  - The Infrastructure tag default is held per section. "A role belongs to a system" is held by a key. An accessory or an expansion needs no primary assignee.
  - An import row with a tag for a kind whose tags are off is refused in the preview.
- **State:**
  - `main` is `3921b49` plus this entry. Two migrations: 001 and 002. Backend suite at the merged head: 2770 passed, 1 xfailed. The mutation harness has 461 cases (358 `db-`); of those, 47 were run at `dfab657` and the 12 of revision 002 again by the round.
  - Known wrong on `main`, all in #41: the spec's *Revisions* paragraph says a foreign key "had to go"; "visible to no household user" overstates the owner's decision (beside S11 and in Q24); the downgrade gives a surviving category a `tags_by_default` outside rule 17's named exception; a form correction says nothing about slots; an older archive after a correction is both a no-op and refused.
  - Nothing under "Left for M1 by #38" is built or tested: no service exists. Under `alembic upgrade --sql` revision 002's script carries no stop.
  - Lanes 1 and 2 are free. No PR is open. The lane and reviewer worktrees for #38 are removed and their databases dropped.
  - `.dev/3/schema-check/` no longer rebuilds `docs/schema.md`: #38 edited the document by hand.
- **Waiting on the owner:**
  - #41, finding 3: stop the downgrade on any category (the author's preference) or declare its default in rule 17.
  - #39's two questions. #34's two questions, before M1's first service. Whether to start the ready M0 issues (#19, #20, #21, #22, #32, #35). #33's question, #27 and #11.
  - From `docs/design.md` → Open: the dark palette, the control edge colour (`#8F897B` is proposed), Radix or React Aria, whether the Records entries ever hide, the flow for correcting a kind (#42), and the brief's "UI design milestone" line.
  - Unchanged from the entry of 2026-11-23: its unfiled items (four from #9's worker, three older), whether rules 2 and 18 should say splitting a kit is M2's, and the stale "Nothing is built yet" paragraph in `AGENTS.md`.
- **Next:** #41 is ready and small (spec text, and one migration guard or one rule line). Lanes are free for a ready M0 issue once the owner says which.
