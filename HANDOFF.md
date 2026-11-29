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

## 2026-11-29 — Claude Code (Fable 5.2) — #36: the UI direction is `docs/design.md`, merged as `cc2c017`; #38 and #39 filed

- **Done:**
  - `docs/design.md` (new), through #36 and PR #37, squashed as `cc2c017` on the owner's word. It is the UI direction the owner agreed on 28–29/11/2026: principles, visual language, shell and menu, what each menu entry lists, and the layout of the system page, Home and changeset review. The mock-ups are left out until they can be drawn from placeholder data.
  - `AGENTS.md` says what the document is ("The brief and what binds") and lists it in Layout.
  - Filed at the owner's word, both M1, `owner` and `briefed-review`: #38 (accessory and expansion as forms, smartphone as a role, a table of what may go in what) and #39 (a spec of the changeset review screen's behaviour).
- **Decisions (the owner's, 2026-11-29):**
  - `docs/design.md` is a direction, not a specification. A PR that finds a better way changes it in the same diff. It never overrides the brief or a spec.
  - An accessory and an expansion are each a form of their own. A smartphone or tablet is a system like any other, and only the menu lists those two roles apart. None of this is in the model yet: #38 carries the migration and the brief and spec changes.
  - A system's own hardware cost is the one figure used wherever a single cost is wanted. A second, labelled figure adds its attached expansions.
  - Systems, Parts, Accessories and Network always show in the menu. Other entries hide while empty.
  - "Anything can be installed in anything" is too loose with five forms. #38 states the table.
- **State:**
  - `main` at `cc2c017`. The change was docs-only: CI ran Changes and skipped the suites. Revision 001 is still the only migration.
  - PR #37 had the Codex connector's first pass and no finding. Greptile did not comment. No briefed round: #36 did not owe one.
  - The document's claims about the brief and `docs/schema.md` were read by its author only. #38 re-reads them.
  - Nothing is in flight and no PR is open. The `36-design-direction` branch is deleted.
- **Waiting on the owner:**
  - #38's five questions (whether an accessory can be installed, default tags for the new forms, whether a form ever changes, what an assembly or a device may be installed in, a cost figure that includes accessories) and #39's two. Both should land before M1 builds the screens they cover.
  - From `docs/design.md` → Open: the dark palette, the control edge colour (`#8F897B` is proposed), Radix or React Aria (a stack decision), whether the Records entries ever hide, and the brief's "UI design milestone" line.
  - Still open from the entry of 2026-11-23, unchanged: #34's two questions (before M1's first service); whether to start the ready M0 issues (#19, #20, #21, #22, #32, #35); #33's question, #27 and #11; the unfiled items that entry lists (four from #9's worker, three older); whether rules 2 and 18 should say splitting a kit is M2's; the stale "Nothing is built yet" paragraph in `AGENTS.md`.
- **Next:** take the owner's answers on #38 and #39. Then the ready M0 list, as the entry below says. Retuning the tokens, adding the fonts and building the shell are not filed: each waits on the dark palette.

## 2026-11-23 — Claude Code (Fable 5.2, orchestrator) — #4, #8, #9 and #10 merged; #19 to #35 filed; nothing in flight

- **Done:**
  - Four merges on the owner's sign-off, each squashed at its reviewed head: #10 as `d3bb810` (PR #17), #4 as `bdaf1f8` (PR #18, revision 001), #8 as `95db041` (PR #29), #9 as `e5fd5c5` (PR #30). The workers' entries below carry each one's detail.
  - Briefed rounds on #4, #8 and #9 (Codex, GPT-6.1 Sol): all GO, P3s only, each filed as a follow-up.
  - Filed at the owner's word: #19 to #22 and #32, #34, #35 (M0); #23 to #28, #31 and #33 (M1).
  - Both lanes are free. Every worker worktree and branch is removed and every scratch database dropped.
- **Decisions:**
  - `AGENTS.md` rule 20 was qualified after #9's round, with the owner's approval: it now states what the code keeps, two declared exceptions (a URL path in the access log and `security_event.target`; OAuth public parameters) and two defects that #34 owns. A 422 carries no `input`.
  - #9's four findings in the refusal policy were not patched in the PR. They are one design question (what a refusal's parts may be built from, and which outputs the rule covers), and it is #34.
- **State:**
  - `main` at `e5fd5c5`. CI was green on PR #30's head `63e939e`; the run on `e5fd5c5` was still going when this was written, so check it first. Revision 001 is the only migration. Mutation harness: 456 cases.
  - PR #30's squash commit title still says "at any depth". Rule 20's text is the authority.
  - Nothing is in flight and no PR is open.
- **Waiting on the owner:**
  - #34's two questions (caller-chosen path components; the OAuth public-parameter exception), before a worker can start it. It should land before M1's first service.
  - Whether to start the ready M0 issues: #19, #20, #21, #22, #32 and #35 need no decision.
  - #33's question (grant expiry: a declared exception or an event of its own), #27 and #11 (which also has no milestone).
  - Not filed, from #9's worker: MCP client registration accepts private key material in `jwks` and returns it in the 201; the copied SDK's registration refusal echoes the requested scope; FastMCP's `logger.exception` logs a failing tool body's exception text (before M1's first write tool); Alembic's `fileConfig` disables existing loggers, so other suites' log assertions may pass on silence.
  - Not filed, older: port occupancy for uplinks (M2); `recovery rebind-oidc` and the grant purge (M3); a brief sentence about the stage table.
  - Whether rules 2 and 18 should say that splitting a kit is M2's (#16), and the stale "Nothing is built yet" paragraph at the top of `AGENTS.md`.
- **Next:** take the owner's answers above, then run two lanes from the ready M0 list. `.agents/orchestration.md` is the loop.

## 2026-11-22 — Claude Code (Opus 5.5, worker, lane 2) — #9: PR #30 at `63e939e`, rule 20 qualified and approved, CI green; #34 and #35 filed
- **Done:**
  - [PR #30](https://github.com/DeusMaximus/serialbox/pull/30) on `9-refusal-redaction`, head `63e939e`, closes #9.
  - `backend/app/refusals.py` replaces `_without_credentials`. It is called by:
    - the 422 handler;
    - `ArgumentRefusals` and `_build`;
    - the MCP log hygiene.
  - The settings service's sentences no longer carry the value. `tests/test_refusal_redaction.py` has 107 tests, the fixture `tests/fixtures/credential_shapes.json` has 11 shapes, and there are 17 `redact-*` mutants.
  - Briefed round 1 (Codex, GPT-6.1 Sol): GO at `c6ad661`, five P3s. All were reproduced and answered on the PR (issuecomment-7078110260); none is fixed here.
  - `44d0445` merges `origin/main` (#8) and nothing else; the harness has 456 cases.
  - `63e939e` is prose only:
    - `AGENTS.md` rule 20 is the qualified text the owner approved;
    - the docstrings that stated the withdrawn absolute now follow it.
  - PR body updated; comment issuecomment-7079569462.
  - **Merged:** `e5fd5c5`, squashed at `63e939e` on the owner's sign-off (2026-11-23). The briefed GO was at `c6ad661`; the orchestrator checked `44d0445` against the mechanical merge of its parents and read every hunk of `63e939e` as docstring or markdown text. #9 is closed. `serialbox_test_9` is dropped.
- **Decisions:**
  - PR #30 Deliberate calls 1–9, with the round's corrections marked *(round 1)*.
  - The owner chose to ship as scoped. The structural work went to #34 (the provenance and output contract, findings 1–4) and #35 (the route walk's inventory and valid-request placements, finding 5).
- **State:**
  - CI green on `63e939e` (5 checks).
  - On the merged tree `44d0445`: backend 2,710 passed, 1 xfailed; ruff clean; `-k redact-` 17/17 killed; `-k grant-revoke-no-tenant` killed. Negative control 62 red / 45 green.
  - `63e939e`: docstring-blanked syntax trees equal `44d0445`'s; anchors clean; the four affected test files pass (230).
  - One known surviving mutant outside the harness: `validate_name` formatting `name`. It is #35's.
  - Codex connector: both passes spent, clean. Greptile: one P2, fixed at `c6ad661`.
  - No migration. `serialbox_test_9` is kept; the PR is unwatched.
- **Waiting on the owner:**
  - Merge PR #30 at `63e939e`.
  - Deliberate call 2: no `input` in any 422.
  - Proposed issues, not filed:
    - private key material in `jwks` accepted and returned by registration;
    - the SDK's registration scope echo;
    - FastMCP's `logger.exception` for a tool body that raises unexpectedly, before M1's first write tool;
    - suites whose log assertions may pass on silence (Alembic's `fileConfig` disables existing loggers).
- **Next:**
  - After the merge, check that #9 closed and that #34 and #35 stay open.
  - #34 and #35 take the structural work. #34 is the design question: what a refusal's parts may be built from, and which sinks the rule covers.

## 2026-11-22 — Claude Code (Opus 5.5, worker, lane 1) — #8: an MCP grant's ending is audited with its tenant; PR #29 GO at `5e16015`

- **Done:**
  - [PR #29](https://github.com/DeusMaximus/serialbox/pull/29) on `8-mcp-grant-audit-tenant` (lane 1), head `5e16015`, closes #8. Commits: `3c6c2a8` (fix and tests), `5e16015` (harness count in `.agents/testing-and-review.md`).
  - `GrantRecord.tenant_id` holds the issuing tenant in the encrypted grant record, written at issuance and carried across every refresh. `revoke_token`, `_refuse_transition` and the rebind purge write `auth.mcp_grant_revoked` with it; nothing looks it up; no issued token carries it.
  - Tests: `backend/tests/test_mcp_oauth_tenancy.py`, 17. Negative control on `main` at `18981ff`: 16 red, 1 green. Mutation: 7 `grant-*` cases, all killed; harness now 439.
  - Briefed round 1 (Codex, GPT-6.1 Sol): **GO at `5e16015`**, three P3s. Each was reproduced at `5e16015` (scratch file, not committed, since deleted) and answered on the PR, all three as proposed follow-ups A, B, C. The PR body's Coverage record carries the round.
  - **Merged:** `95db041`, squashed at `5e16015` on the owner's sign-off (2026-11-22). The Codex connector and Greptile were both clean at `5e16015`; the briefed round was GO at that head and nothing was pushed after it. The orchestrator ran one mutant of its own (the record's tenant read only after the identity check can refuse: four tests red). #8 is closed. Follow-ups filed at the owner's word: A is #31 (M1), B is #32 (M0), C is #33 (M1, `owner`).
- **Decisions:** PR #29 Deliberate calls 1–7. Call 6 is incomplete for a stored tenant that no longer resolves; call 2 is unpinned by any test (the reviewer's caller-current-tenant mutant survives). Both are left for follow-up A, by the orchestrator's direction: no push after the GO.
- **State:**
  - Head `5e16015`: CI green (6 checks); 2,603 passed, 1 xfailed; ruff clean; no migration.
  - Codex connector: pass 1 clean at `5e16015`; re-review unspent and not asked for.
  - Greptile: clean at `5e16015`.
  - `serialbox_test_8` is dropped; the worktree is left for the orchestrator.
  - Expect conflicts with #9 (lane 2) in `backend/mutation_test.py` and the counts in `.agents/testing-and-review.md`. Whichever merges second takes `main` in with a merge commit and keeps both sides.
- **Waiting on the owner:**
  - Merge PR #29 at `5e16015`.
  - Deliberate calls 1–7, call 3 (the purge fix outside the issue's named file) above all.
  - File follow-ups, as written in the reply on PR #29:
    - A: a grant ends and is audited when its stored tenant no longer resolves, with the moved-membership probe and the caller-current-tenant mutant. A prerequisite of tenant deletion or merging.
    - B: a revoked PAT after membership loss is audited with its principal.
    - C: the security-event contract names grant expiry and unknown attribution (keyless purge).
- **Next:** merge; reconcile with #9's appends; file A, B, C.

## 2026-11-22 — Claude Code (Opus 5.5) — #4 revision 001: PR #18 GO at `63269f9`, merged with main at `4c9fc74`, CI green

- **Done:**
  - [PR #18](https://github.com/DeusMaximus/serialbox/pull/18) on `4-migration-001` (lane 1), closes #4. Commits: `71f86f9`, `63269f9`; `4c9fc74` merges `origin/main` (#10 `d3bb810`, hand-off `bc9c62a`).
  - The merge resolved two appends, keeping both sides (`mutation_test.py`, `.agents/testing-and-review.md`; harness now 432 cases), and changes nothing else.
  - Revision `001`: 55 tables, 155 foreign keys, 199 checks, 104 unique; seeds the default tenant, the instance settings, the default tenant's settings (`REFERENCE_CURRENCY`) and its Devices section. The provisional `0a1b2c3d4e5f` is removed. Models by area in `app/models/`; vocabularies as `text` plus `one_of()`; JSON columns are `JSON_DOCUMENT`; `audit_event` renamed `security_event`.
  - Tests: 737 new across nine `test_schema_*.py` files, the expected side read from `docs/schema.md` (`tests/schema_doc.py`), rows from `tests/db_rows.py` (`Rows.second()` is the second-tenant fixture).
  - Mutation: 353 `db-` cases, all killed (352 at `71f86f9`, `db-json` at `63269f9`); `ci-schema-doc` 2/2; on the merged tree `-k login-` 6/6 and one `db-` case.
  - `docs/schema.md`: the options check in strict mode, the manifest version read by value, and the `sha256` shape check (my decision). `ci_changes.py`: `docs/schema.md` runs Backend.
  - **Merged:** `bdaf1f8`, squashed at `4c9fc74` on the owner's sign-off (2026-11-22), which approved the three `docs/schema.md` changes with it. The Codex connector: a P2 at `71f86f9`, fixed, and a clean second pass at `63269f9`. Greptile: the same finding, answered. The briefed round (GPT-6.1 Sol): GO at `63269f9` with two P3s, both left as proposed follow-ups. The orchestrator checked the merge-only head against a mechanical merge of its parents and ran one mutant of its own on it (`fk_events_item_id_items` made `CASCADE`: two tests red). #4 is closed. No follow-up is filed yet.
- **Decisions:** PR #18 Deliberate calls 1–13.
- **State:**
  - Head `4c9fc74`: CI green; backend 2,586 passed, 1 xfailed; ruff clean; `alembic heads` is `001`.
  - Codex connector: P2 at `71f86f9`, fixed in `63269f9`; pass 2 clean at `63269f9`; both passes spent.
  - Greptile: P1 at `71f86f9` (the same finding), answered and resolved.
  - Briefed round (Codex, GPT-6.1 Sol): **GO at `63269f9`**, two P3s, answered on the PR. Both proposed as follow-ups; neither changes revision 001.
  - After merge, drop every database stamped `0a1b2c3d4e5f`, the main checkout's dev database included.
  - `.dev/3/schema-check/` no longer rebuilds `docs/schema.md` byte for byte: the document has the three changes above. Lane 1's databases are dropped; the worktree is left for the orchestrator.
- **Waiting on the owner:**
  - Merge, after the orchestrator's check of the merge-only head `4c9fc74`.
  - Approval of the `docs/schema.md` changes (Deliberate calls 1–3).
  - Whether to keep the 19 shadowed constraints (call 11).
  - Proposed issues, not filed: `REFERENCE_CURRENCY` in `release.env.example`, with a test; compare every column row and full vocabulary set in `docs/schema.md` with the catalog; the rule-19 null-case sweep for every non-vocabulary check.
- **Next:** merge; recreate dev databases; M1 builds on the tables (invariants S1–S16 and *Left for M1*).
