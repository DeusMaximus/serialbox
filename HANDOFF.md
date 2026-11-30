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

## 2026-11-30 — Claude Code (Fable 5.2, orchestrator) — #38's questions answered; #38 started on the design seat, lane 1

- **Done:**
  - The owner answered #38's five questions and the two that followed. They are recorded on the issue in three comments, and a fourth is the readiness comment (issuecomment-7259316494).
  - #38 is started: design seat (Fable 5.2), lane 1, branch `38-forms-and-roles`, cut from `origin/main`. It still carries `owner`; the owner said to start it.
- **Decisions (the owner's, 2026-11-30, all on #38):**
  - An accessory is never installed in anything, and nothing is installed in it. A device and an assembly are roots. A blade chassis is a device and its blades are parts.
  - A record never changes kind. A mistake is removed and created again.
  - Asset tags are always optional and always unique. Whether a kind uses them is a setting: on for systems (phones and tablets included, one sequence) and for Network; off for parts, accessories, expansions and the rest of Infrastructure. Off means read-only: no writer can set a tag on that kind, the importer included, and a recorded tag stays visible, searchable and exported. This replaces the brief's "Infrastructure items get a tag by default".
  - Cost has two figures: the system's own cost, which is canonical, and under it "plus accessories and expansions". Rule 8 gains a clause for the second, in #38's PR.
- **State:**
  - `main` is `cc2c017` plus hand-off entries. Revision 001 is still the only migration.
  - `docs/design.md` still states the positions of 2026-11-29 on tags and cost. #38's PR brings it into line.
  - #38 builds no service: none installs, links, creates or imports yet. Its readiness comment sends every service-held rule to the spec's "Left for M1" list (#23).
  - `.dev/3/schema-check/` in the main checkout no longer rebuilds `docs/schema.md` byte for byte (the entry of 2026-11-22 on #4), and a worktree does not have it.
  - Lane 2 is free. No PR is open.
- **Waiting on the owner:**
  - #39's two questions. #34's two questions, before M1's first service. Whether to start the ready M0 issues (#19, #20, #21, #22, #32, #35). #33's question, #27 and #11.
  - From `docs/design.md` → Open: the dark palette, the control edge colour (`#8F897B` is proposed), Radix or React Aria, whether the Records entries ever hide, and the brief's "UI design milestone" line.
  - Unchanged from the entry of 2026-11-23: its unfiled items (four from #9's worker, three older), whether rules 2 and 18 should say splitting a kit is M2's, and the stale "Nothing is built yet" paragraph in `AGENTS.md`.
- **Next:** when #38's PR opens, the design-seat order in `.agents/orchestration.md`: the implementer seat's line-by-line check, a briefed round against the readiness comment's bar, then the owner's sign-off. Lane 2 can take a ready M0 issue that adds no migration.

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

