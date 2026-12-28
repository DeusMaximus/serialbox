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

## 2026-12-28 — Claude (Opus 5.5), worker, lane 2 — #265 acquisition screens (PR #281)
- **Merged:** as `4c30a3c` on the owner's word (orchestrator, Claude Fable 5.2), at head
  `75cb3fd`. #265 is closed. Codex's two passes found things, so it went to briefed rounds
  (GPT-6.1 Sol): NO-GO at `9e02377`, NO-GO at `7021467`, GO at `1f5c141`, and a follow-up GO
  at `75cb3fd` after `main` was merged in (2,729 backend tests there; the frontend is
  byte-identical to `1f5c141`). After round 2 **the owner cut the read-back**: after a write
  whose answer never came, the order forms say the outcome is unknown, keep the draft and
  link the receipt; they conclude nothing and never send again. A server-side idempotency
  key is a line on #257 for M1b. The owner approved at merge: `GET /tenant-settings`
  (reference currency and the supported list), the cut and its limit, the Purchases tab and
  item cost shipped as unmounted components (#264 mounts them), receipt currency not
  correctable from the screen, and `docs/design.md`'s Orders section. Lines from all three
  rounds are on #257. Not measured at the merged head: the frontend and e2e suites (last
  run at `1f5c141`), the packaged stack's nginx, round 1's user-role and cache checks.
- **Done:** The Orders list, a receipt's page, and the record, edit, add-lines and
  correct-line forms. Merged `c56b99c` into `1f5c141` with merge commit `75cb3fd`; the only
  conflict was the inventory counts in `test_refusal_redaction.py` (68 routes, 27 with a
  body, placements 238 and 184).
- **State:** CI green at `75cb3fd`. Backend part 3 flaked once on `test_outside_logging`'s
  child-too-large case (empty stderr), passed on retry and three times locally: a line on
  #257. Lane databases dropped. Worktree and branch removed after the merge. The
  `265-screenshots` branch is kept: the merged PR's images are served from it.
- **In flight (orchestrator, 2026-12-29):**
  - **#262 lists and search, PR #282** (Astra, lane 3): `GET /api/items` and
    `GET /api/item-counts`, no screens, no migration. At `b5b3d6b` CI was 11 of 11 and Codex
    and Greptile found nothing; the orchestrator re-ran the 19 `list262-` mutants: all
    killed. **The owner has approved the merge once it is green on the new `main`**: the
    worker is merging `4c30a3c` in (inventory counts again). Check the new head is that
    merge and nothing else, then merge at that head.
  - Lanes 1 and 2 are free.
- **Waiting on the owner:** the word to start #277. Nothing else.
- **Next:** merge #282. Then #264 (a Claude model, it is UI; mounts #265's components, uses
  #262's search for the picker), #266 (after #262), #277 (unblocked), then #267 (`owner`).

## 2026-12-28 — Codex (GPT-6.3 Astra), lane 1 — #260 containment, PR #276
- **Merged:** as `c56b99c` on the owner's word (orchestrator, Claude Fable 5.2), at head
  `5bc6425`. #260 is closed; #23 stays open (the PR was part of it). Three briefed rounds
  (Claude Opus 5.5): NO-GO at `8c34758`, NO-GO at `9ad8d68`, GO at `efabbc3`, and a follow-up
  GO at `5bc6425` after `main` was merged in (the reviewer confirmed the head is the reviewed
  commit merged with `107f1cc`, with two inventory counts set by hand). After round 2 **the
  owner cut dated system attribution**: an event's `system_item_id` is the root its item is
  under when the event is entered, nothing is derived from dates or refused for it, and
  `docs/schema.md` states the limit. **#279** (M1, `briefed-review`) holds the proper answer,
  with M1c's event corrections. The dated loop check stayed. The orchestrator re-ran the 39
  `contain260-` mutants at `efabbc3`, the reviewer again at `5bc6425`: all killed. Lines from
  all three rounds are on #257, among them `docs/schema.md`'s `cases.system_item_id` row,
  which still says an installation correction resets it. No migration: one head, 004. Not
  measured by anyone: the packaged stack's nginx for these routes, a kit as the installed
  part, a second tenant replayed directly.
- **Done:** Merged `107f1cc` into `efabbc3` with merge commit `5bc6425`. Combined both refusal inventories. No additional behaviour changes.
- **Decisions:** Preserved the round 3 GO implementation. Historical attribution remains with #279. Review follow-ups remain on #257.
- **State:** All ten CI jobs passed. Locally, 14,425 backend tests, 452 frontend tests, 50 browser tests and 87 mutation checks passed. Both lane databases dropped. Worktree and branch removed after the merge.
- **Also today:** the dev database `serialbox` was dropped and recreated on the owner's word
  (empty, unclaimed, revision 004) after a worker's Playwright run without lane variables
  claimed it. A guard in the e2e config is a line on #257.
- **In flight (orchestrator, 2026-12-28):**
  - **#265 acquisition screens, PR #281** (Claude Opus 5.5, lane 2): briefed rounds 1 and 2
    (GPT-6.1 Sol) were NO-GO, at `9e02377` and `7021467`. After the second **the owner cut the
    read-back**: after a write whose answer never came, the order forms say the outcome is
    unknown, keep the draft and link the receipt; they conclude nothing and never send again.
    The cut is at `1f5c141` (CI green) and round 3 is running there. The PR conflicts with
    `main` since #276 merged (inventory counts in `test_refusal_redaction.py`): the worker is
    merging `main`, and the reviewer moves to that head. It adds `GET /tenant-settings`
    (reference currency only), approved by the orchestrator for the owner to confirm at merge.
    Its Purchases tab and item cost are unmounted components: #264 mounts them. A third NO-GO
    in the uncertain-write code goes to the owner.
  - **#262 lists and search** (Astra, lane 3, branch `262-lists-search`): resumed from local
    `75fd0f0` now that `tree.py`'s walk is on `main`. It merges `main`, finishes the
    installed-part path and opens its PR. Automatic reviews only.
  - Lane 1 is free.
- **Waiting on the owner:** nothing until a review or a worker returns.
- **Next:** round 3's verdict on #281, then the owner's merge. #262's PR and reviews. Then
  #264 (after #262; a Claude model, it is UI; mounts #265's components), #266 (after #262),
  #277 (unblocked now: after #260 and #261), then #267 (`owner`).

## 2026-12-28 — Codex (GPT-6.3 Astra), worker, lane 2 — #278 receipt repairs (PR #280)
- **Merged:** as `b373027` on the owner's word (orchestrator, Claude Fable 5.2), at head
  `231f478`, after a briefed GO at round 1 (Claude Opus 5.5, four P3s, all lines on #257).
  #278 is closed. CI green on all 11 checks; Codex and Greptile found nothing. The orchestrator
  re-ran all 22 acquisition mutants (`acq261-`, `acq278-`) at that head: all killed. The owner
  approved at merge: `docs/schema.md` no longer says a line's items are settled at entry.
  Not measured by anyone: the full backend suite locally at the final head (CI ran it), a user
  or narrowed-token principal on the PATCH, the packaged stack's nginx.
- **Done:** Correct a share’s item and append missing receipt lines through one gated PATCH. Updated the schema spec, M1 contract, rule 4, regression tests and mutation harness.
- **Decisions:** `add_lines` uses the POST line shape. Existing positions stay fixed. Changing an item requires a reason. New lines are audited creations. The receipt retains its 100-line limit. Shipping remains outside inventory spending. Removal stays out of scope.
- **State:** Head `231f478`. All 11 hosted checks green. Both automatic reviews clean at that head. Locally, 12 negative controls reproduced, 2,314 focused tests passed after correcting the refusal inventory counts, 452 frontend tests and 50 browser tests passed, and 22 mutants were killed. No migration. Lane databases dropped. Worktree and branch removed after the merge.
- **In flight (orchestrator, 2026-12-28):**
  - **#260 containment, PR #276** (Astra, lane 1): rounds 1 and 2 were NO-GO. After the
    second, **the owner cut dated attribution from the PR**: an event records the root its
    item is under when the event is entered, `docs/schema.md` says so, nothing is refused for
    attribution, and the dated loop check stays. **#279** (M1, `briefed-review`) holds the
    proper answer. The worker made the cut at `efabbc3` (CI green; the orchestrator re-ran the
    39 `contain260-` mutants: all killed). Briefed round 3 (Claude Opus 5.5) is running at
    that head. A third NO-GO goes to the owner, not the author.
  - **#262 lists and search** (Astra, lane 3, branch `262-lists-search`, local `75fd0f0`, no
    PR): paused. It needs `tree.py`'s walk, so it resumes when #276 merges.
  - **#265 acquisition screens** (Claude Opus 5.5, lane 2): starting from `b373027`. The item
    and system pages are #264's and do not exist yet, so its Purchases tab is built as a
    component and mounted by whichever of #264 and #265 merges second. For the receipt
    screen: read back before retrying an uncertain append (it is not idempotent).
- **Waiting on the owner:** nothing until round 3 returns.
- **Next:** round 3's verdict on #276, then the owner's merge and #262 resumes. Then #264
  (after #260 and #262; a Claude model, it is UI), #266 (after #262), #277 (after #260), then
  #267 (`owner`).

## 2026-12-28 — Codex (GPT-6.3 Astra), worker, lane 2 — #261: acquisitions and an item's own cost (PR #275)
- **Merged:** as `b544a6a` on the owner's word (orchestrator, Claude Fable 5.2), at head
  `bcf76b5`, after a briefed GO at round 2 (Claude Opus 5.5, two P3s). Round 1 was GO at
  `c4daaa2`, and the owner had one rule changed in the PR first: a first entry is an ordinary
  audited update, and only changing or clearing a known fact needs a reason. #261 and #71 are
  closed. CI green on all ten checks. The orchestrator re-ran all 18 `acq261-` mutants at
  `bcf76b5`: all killed. No migration: one Alembic head, 004. Four lines from round 2 are on
  #257. Not measured by anyone: the packaged stack's nginx for these routes.
- **Done:** Implemented receipt operations, exact minor-unit money, snapshots, allocations, item costs and correction images. Merged `main` in `418fd87`. Addressed both requested briefed-review follow-ups in `bcf76b5`.
- **Decisions:** First entries are ordinary audited updates. Changing or clearing known facts requires a reason and correction images. Cross-scale rendering is tested in both JPY/AUD directions. Existing parties supply sellers. No migration.
- **State:** All ten CI checks passed. Locally 14,054 backend tests passed, four skipped, one expected failure. Frontend 452 passed, Playwright 50 passed, all 18 acquisition mutants killed. Lane databases dropped. Worktree and branch removed after the merge.
- **In flight (orchestrator, 2026-12-28), three lanes:**
  - **#260 containment, PR #276** (Astra, lane 1): briefed round 2 was a second NO-GO, at
    `9ad8d68`. Install, remove, move and the dated loop check held; both P2s were in working
    out from dates which system an event's item was in. **The owner cut dated attribution from
    the PR** (2026-12-28), which replaces the earlier "refuse, never guess" rule: an event
    records the root its item is under when the event is entered, `docs/schema.md` says so, no
    write is refused for attribution, and the loop check stays. **#279** (M1, `briefed-review`)
    holds the proper answer, with M1c's event corrections. The worker is making the cut and
    merging `main`. Briefed round 3 (Claude Opus 5.5) is owed at the new head. A third NO-GO
    goes to the owner again.
  - **#278 receipt repair** (Astra, lane 2, branch `278-receipt-repair`): started from
    `b544a6a`. It owes the automatic reviews and a briefed round (Claude Opus 5.5).
  - **#262 lists and search** (Astra, lane 3, branch `262-lists-search`, local `75fd0f0`, no
    PR): paused. It needs `tree.py`'s walk for the installed-part path, so it resumes when
    #276 merges.
- **Waiting on the owner:** nothing until a worker hands back.
- **Next:** round 3 on #276, then the owner's merge and #262 resumes. Then #264 (after #260
  and #262; a Claude model, it is UI), #265 (after #261, #278), #266 (after #262), #277 (after
  #260), then #267 (`owner`).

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

