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

## 2026-12-28 — Claude (Opus 5.5), worker, lane 3 — #273: last verified, future bound and null no-op (PR #274)
- **Merged:** as `f895078` on the owner's word (orchestrator, Claude Fable 5.2), at the head the
  automatic reviews covered, `b159f86`. The orchestrator re-ran `mutation_test.py -k item273-`
  at that head: 8 of 8 killed. Not measured: the real process clock, the packaged nginx.
- **Done:** PR #274 at head `b159f86`, one commit. `items._details` refuses a `last_verified_on` past the server's UTC date + 1 day on POST and PATCH (`ITEM_RULES["last_verified_on_future"]`), through a patchable `items._now`. Null on a never-verified item is a no-op. Null on a verified item and an earlier day are still refused. Repeating the stored day is a no-op whatever the clock. `docs/m1.md` and AGENTS.md rule 4 updated. The redaction inventory's item PATCH body is back to null.
- **Decisions:** process clock in UTC, not the database's. One day's allowance for everyone. A sentence of its own. Two `item259-verification-*` mutants re-anchored (same property, still killed). All listed under Deliberate calls.
- **State:** CI green on all 11 checks. Codex (on open, `b159f86`) and Greptile (5/5) found nothing, so no re-review. Locally 13,710 passed, 4 skipped, 1 xfailed; 8/8 `item273-` and 2/2 re-anchored mutants killed. Negative control: 8 red on `main`. No migration. Lane database dropped; worktree and branch removed after the merge.
- **In flight (orchestrator, 2026-12-28), three lanes:**
  - **#260 containment, PR #276** (Astra, lane 1): briefed round 1 was NO-GO at `8c34758` (two
    P2s). The worker is fixing both. The owner's rule for the second: when an event's dates
    exclude the current system and leave more than one possible, **refuse the write**, never
    guess; a date correction that makes an existing event undecidable is refused unless its
    recorded system is still possible. Round 2 (Claude Opus 5.5) is owed on the new commits.
    A second NO-GO, or a finding in the functions the fix touched, stops the PR and goes to the
    owner with a scope cut.
  - **#261 acquisitions, PR #275** (Astra, lane 2): briefed round 1 was GO at `c4daaa2`. On the
    owner's word the worker is changing one rule in the PR (filling an unknown share or note is
    an ordinary audited update; only changing or clearing needs a reason) and adding the
    cross-scale rendering test. That moves the head, so a short round 2 (Claude Opus 5.5) is owed.
  - **#262 lists and search** (Astra, lane 3, branch `262-lists-search`): started from `f895078`.
    It waits for #276 to merge before it writes the installed-part path, to use `tree.py`'s walk.
- **Filed on the owner's word:** **#277** (refuse a future date on every item event, in
  `operations.Dates`; after #260 and #261 merge) and **#278** (correct a share's item and add a
  line on a recorded receipt; `briefed-review`; before #265). Both are M1a. The other
  non-blocking findings from both rounds are lines on #257.
- **Waiting on the owner:** nothing until a worker hands back.
- **Next:** round 2 on #276 and on #275 when each hands back, then the owner's merge. After
  that: #264 (after #260 and #262; a Claude model, it is UI), #265 (after #261, #278), #266
  (after #262), #277, then #267 (`owner`).

## 2026-12-27 — Codex (GPT-6.3 Astra), worker, lane 1 — #259: items, with tags, owner, assignee and place (PR #272)
- **Merged:** `c583e69` at head `7030514`, on the owner's word, after a briefed GO at
  round 2 (Claude Opus 5.5, six P3s). Round 1 was GO at `687dd68` with six P3s, and the
  owner had three fixed in the PR first (last verified cleared or back-dated, the
  unknown-condition event at creation, a case-only tag change refused) and chose
  ASCII-only tags over a Unicode-normalising migration. CI green on all ten checks. The
  orchestrator re-ran all 26 `item259-` mutants at `7030514`: all killed. No migration:
  one Alembic head, 004. Round 2's findings 1 and 2 are **#273** (a future "last
  verified" day is accepted and can then never be moved back; null on a never-verified
  item is refused), an M1a `bug` owing the automatic reviews, to land before the alpha.
  Eleven lines are on #257, among them the notes for #260 and M1b. The owner approved at
  merge: tag allocation at direct creation, what a tag may be (printable ASCII, one URL
  segment, up to 200 characters), "last verified" only moving forward, the owner and
  assignee defaults, and several items created in one operation. The item routes were
  not measured through the packaged stack's nginx by anyone.
  **In flight:** #260 (containment) and #261 (acquisitions) start side by side, and #273
  takes the third lane. **Next:** #262 when a lane frees; #264 after #260 and #262. The
  lines below are the worker's as written, before round 2 and the merge.
- **Done:** Merged main in `972a4d6`. Fixed verification history, initial unknown-condition events, case-only tag edits and printable ASCII enforcement in `7030514`. Added the retired-tag audit regression. Answered all six findings.
- **Decisions:** Verification dates only advance. Unknown initial condition creates no observation. Case-only tag edits preserve spelling. Labels and prefixes accept printable ASCII, retain interior spaces and trim outer spaces. Names and notes retain Unicode.
- **State:** All ten hosted checks green. Locally 13,704 backend passes, four skips and one expected failure, 452 frontend tests, 50 Playwright tests and 26 killed mutants. No migration. Lane databases and temporary worktree removed.
- **Waiting on the owner:** Merge after a briefed GO at the current head.
- **Next:** Orchestrator starts round two on `687dd68..7030514` and records the remaining backlog lines on #257.

## 2026-12-27 — Claude (Opus 5.5), worker, lane 2 — #263: the shell, the menu and the Records lists (PR #271)
- **Merged:** `44261d0` at head `89c04b5`, on the owner's word, after a briefed GO at
  round 3 (GPT-6.1 Sol, one P3). Rounds 1 and 2 were NO-GO on one class: an edit form
  sending a field nobody changed, and writing a correction for it. After the second, the
  owner chose to change the mechanism in the PR (a field is sent only on real input), not
  patch the comparison a third time. Codex's second pass had a finding, which is why an
  issue owing only the automatic reviews got briefed rounds. CI green on all ten checks.
  The orchestrator re-ran one mutant (`planEdit` ignoring the record of input): 6 unit
  tests failed. Ten lines are on #257. No issue filed. The owner approved at merge:
  `docs/design.md`'s changes (Products and Suppliers under Records, unbuilt entries left
  out, the phone menu as a disclosure, list rows as links, the input rule for edit
  forms), the visual language not applied yet, and the rename-or-correction choice.
  The `263-screenshots` branch is kept: the merged PR's images are served from it.
  **In flight:** #259 (PR #272, Astra, lane 1) is GO at `687dd68` with six P3s, and by the
  owner's decision fixes three before merging (last verified cleared or back-dated, the
  unknown-condition event at creation, a case-only tag change refused), takes `main` in,
  and gets a short second round. Its tag question (a retired tag's other Unicode form
  issued again: a migration, or ASCII-only tags) waits on the owner. **Next:** #260 and
  #261 after #272 merges, then #262; #264 after #260 and #262. The lines below are the
  worker's as written, before the merge.
- **Done:** Round 2 of the briefed review (GPT-6.1 Sol) was NO-GO at `ecde8da`, the same class as round 1. Focusing and leaving a field could send stored line breaks rewritten, and could write a correction nobody meant. The cause: react-hook-form reads a control's value back when it loses focus. As the owner decided, I replaced the mechanism instead of patching the comparison again: `useFormInput`'s `track` records a field only on the browser's `input` event, and keeps the text each control rendered when the form opened. All five forms share this one path. `planEdit` looks only at recorded fields. A field put back to what is stored, judged against the raw value or the rendered text, is not sent. The raw record the form opened with decides corrections. Six mutants are killed only by browser tests. vitest 452 and Playwright 50 from an empty database; build and lint clean.
- **Decisions:** Neither `touchedFields` nor `dirtyFields` is used. Rendered text is kept only for text controls, not for selects, radios or dates. `docs/design.md` → *Reference records* states the rule, and the PR body records it as Deliberate call 13.
- **State:** PR #271 head is `89c04b5`, with required CI green. Lane 2's databases are dropped.
- **Waiting on the owner:** briefed round 3, on the mechanism change, then the merge.
- **Next:** Round 3.

## 2026-12-27 — Codex (GPT-6.3 Astra), worker, lane 1 — #258: reference records (PR #270)
- **Merged:** `b89aa88` at head `6452ca2`, on the owner's word, after a briefed GO (round
  2, Claude Opus 5.5, no findings; round 1 was NO-GO at `54d450e` on one P2: a first entry
  of an identity fact was written as a correction). Codex clean on both passes, Greptile's
  one finding fixed at `54d450e`, CI green on all ten checks. The orchestrator re-ran one
  mutant (`ref258-round1-first-entry-corrected`): killed. Ten non-blocking lines from both
  rounds are on #257, two of them notes for #261 and M1b. No issue filed. The owner
  approved at merge: revision 004, the schema's sentence that a first entry where null
  means nothing recorded is an ordinary update, and `name` against `rename` left to the
  caller. `main` is `b89aa88` plus this entry, one Alembic head (004), the harness holds
  1623, and no lane database, worktree or branch is left. **Next:** #259 (items) and #263
  (the shell and the Records lists) start side by side. The lines below are the worker's
  as written, before the merge.
- **Done:** Implemented reference-record services and REST routes, shared visibility, audit and amendment helpers, revision 004, tests and documentation. Answered automatic reviews and the first outside review. Fixed unknown identity completion, route coverage and item amendment identity.
- **Decisions:** Filling an unknown identity fact is an ordinary audited update. Changing or clearing a recorded fact requires an amendment. Revision 004 supports slot archives and category and slot corrections.
- **State:** PR #270 open at `6452ca26b4b1b383cdbc7f912fad30c274d91506`. All 10 hosted checks green. Both Codex passes complete. Lane cleaned.
- **Waiting on the owner:** Merge after outside GO at the current head.
- **Next:** Orchestrator to obtain round two covering `54d450e..6452ca2` only.

## 2026-12-27 — Claude (Fable 5.2), orchestrator — M0 closed; M1 in four slices (#256, PR #268 merged as 390bed0); #26 merged as 90117e2; M1a's issues filed
- **Done:** on the owner's word: M0 closed, and its 16 open issues with 15 carried-over
  auth and settings issues from M1 moved to a new **Hardening** milestone (31). PR #268
  (#256) merged as `390bed0`: `docs/m1.md`, the brief's dated amendment, `AGENTS.md` →
  Workflow ("Hardening is a backlog, not a gate"), and `.agents/orchestration.md` (pick
  order, narrower briefed rounds for M1's feature work, three lanes, P3s to the backlog).
  PR #269 (#26) merged as `90117e2` at head `f483b1c`, after a briefed GO (round 1,
  GPT-6.1 Sol, two P3s). Its entry is below.
  - Filed: **#256** (the plan), **#257** (the rolling hardening backlog), and M1a's
    build issues **#258** to **#267**, in a new M1a milestone with #26.
  - Orchestrator's checks of #269: one mutant (`person26-no-person`) re-run in the
    worker's worktree, killed. The rest is the reviewer's (924 passed on the changed
    files, 18 of 18 mutants, the negative control at 16 red and 3 green) and CI's.
  - #268's automatic reviews found four real gaps in the plan over two passes, all
    fixed in the PR: retiring before the archive existed, the manual backup missing
    M1b's attachment store, #263 ordered before its reads, and M1a's edits needing
    `amended` corrections. The owner merged it without a briefed round.
- **Decisions:** (the owner's) the first alpha is M1a, not all of M1. Direct entry
  through the interface needs no changesets, as the brief already says. #269's seven
  Deliberate calls are approved at merge, among them: no migration gives a database
  claimed before #26 its person, so such a database is dropped and claimed again.
- **State:** `main` is `390bed0` plus this entry. One Alembic head (003). No lane
  databases, worktrees or branches are left. The mutation harness holds 1605. The
  briefed round started before CI finished, and CI then passed at the same head. The
  round lost two runs: the worker's cleanup dropped `serialbox_test_26r1` by prefix,
  and the Docker engine restarted once (cause unknown). Both are on #257.
- **Waiting on the owner:** nothing to merge.
- **Next:** #258 (reference records) is the next M1a issue and everything else waits
  on it: it builds the audit-log write, the `amended` correction, the visibility entry
  point and the REST conventions. Its archive and unlink writes must check S12 (the
  issue says so). Then #259, with #263 beside it. `.agents/testing-and-review.md` →
  "Which reviewer" still describes the earlier rule for when a PR owes a briefed
  round (on #257).
