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

## 2026-12-30 — Claude (Fable 5.2) — v0.1.0-alpha published (#267); #288 the order form's currency (PR #289)
- **Done:** PR #289 merged as `22f01ec` on the owner's word, at head `008c3a9`; #288 is
  closed. The new-order form's Currency field starts as the reference currency when one is
  chosen and supported, and is empty otherwise (`startingCurrency` in
  `frontend/src/lib/acquisitions.ts`, taken once as `ReceiptForm` mounts). The receipt keeps
  what the form sends (rule 7). It is the first entry in `.agents/next-release.md`, which now
  says its entries merged after the alpha's pages and before its candidate.
- **Reviews:** Codex at `5bf0ab5` (one P1: the missing `next-release.md` entry) and clean at
  `008c3a9`; Greptile one P1 (the e2e assertion assumed the instance's currency), fixed and
  confirmed. #288 carries no `briefed-review`, so no briefed round. Not run: a mutation pass.
  The "no reference currency" case is unit-tested only.
- **State:** the owner's own instance exists and is in use (#267's first acceptance line is
  under way): a source checkout of `main` behind the reference Caddy front end with a DNS
  challenge, updated to `22f01ec` and healthy. The owner found #288 there. It has **no
  backups scheduled yet** (since done, below). Nothing about that host belongs in the repository. The lane's
  worktree, branch and database are removed. Still open on #257 from #286 and #287: restore
  step 1 follows the backup's `COMPOSE_FILE`; the gate's driver seeds no inventory. The
  README's download links 404 until the owner publishes.
- **The candidate (`releases.md` steps 1 to 5):** dispatched on the owner's word for
  `v0.1.0-alpha` at `9a0ab7d`, run `52708689320`, attempt 1, every job green, both
  Integration legs included (so the anonymous pull by digest worked). Step 3 needed no PR:
  #288 is the only entry and owes the pages nothing. The bundle artifact lasts 30 days. The
  tag, when it comes, goes at `9a0ab7d`, not at `main`'s tip. The owner's instance now has a
  nightly dump with a seven-day prune, ahead of the host's own backup.
- **The deployment gate (step 6) passed** on the owner's word, 2026-12-30, on the owner's
  test host against the candidate's release files: every phase, the tunnel included, 0
  failing rows (179 local, 181 OIDC, 86 through the tunnel), three T13 restores. The restore
  of an instance holding a system, an installed part and a receipt was run by hand on the
  same files with `docs/backups.md` as written: 56 of 56 tables and every read identical,
  what was entered afterwards gone. The results block for the notes, with placeholders for
  every name and address, is `.dev/267/gate/results-for-notes.md` in the main checkout; the
  raw results and logs beside it name the host and stay out of the repository. The gate
  host shares a machine with a sibling project's gate: that project's stack and Keycloak
  were stopped, not removed, and Serialbox's Keycloak ran under its own Compose project
  name (`COMPOSE_PROJECT_NAME`), since both fixtures sit in a folder called `keycloak`.
  Owed to `releases.md` once the run is over: what each step observed, written in place.
- **Tagged and promoted (steps 7 to 9), each on the owner's word:** the annotated tag
  `v0.1.0-alpha` is at `9a0ab7d`. Promotion run `52744855396` passed on its first attempt:
  the version's image tags equal the candidate's digests, and the **draft** prerelease
  holds the four files. Its notes are written (source in `.dev/267/gate/release-notes.md`).
- **Published (step 10) on the owner's word, 2026-12-30: v0.1.0-alpha is out,** as a
  prerelease. The README's download command fetches the four files and `SHA256SUMS`
  passes. `next-release.md` is empty again, `releases.md` has what the run observed ("The
  first run"), `AGENTS.md`'s status paragraph says the release exists, and #267 is closed.
  **From here `main` is what a `git clone` gets:** a milestone whose PRs leave it in an
  intermediate state lands through an integration branch (`AGENTS.md` → Git conventions),
  and no revision is edited in place.
- **Left on the gate host:** the candidate's stack and its Keycloak, running, test data
  only; the sibling project's stack stopped. Tear-down is the owner's.
- **Waiting on the owner:** nothing for the release. The owner's own instance runs a
  source checkout of `main`, not the release's files.
  Unanswered: whether "Date not recorded" on an item's first history lines reads as wrong.
- **Next:** M1b (`docs/m1.md`). Its issues, and M1c's and M1d's, are still unfiled. Warranty
  and coverage dates are M1c, which the owner asked after. Open on #257 from this release:
  restore step 1 follows the backup's `COMPOSE_FILE`; the gate's driver seeds no inventory,
  so the restore with inventory is still a step by hand.

## 2026-12-30 — Claude (Fable 5.2) — #267 the alpha's pages and release runbook (PRs #286, #287)
- **Merged:** as `30f642f` on the owner's word, at head `93b8565`. **#267 stays open:** the PR
  was the documentation half. `README.md` now describes `v0.1.0-alpha` (what it does and does
  not, install from the release's four files, updating), `docs/backups.md` is new (a backup
  script, cron, a six-step restore), and `.agents/releases.md` (the runbook) and
  `.agents/next-release.md` (what the next release owes its pages) start here.
  `deployment_gate.py` and `ci.yml` restore with `--single-transaction`.
- **Decisions (the owner, 2026-12-30):** the README's user-facing sections and
  `docs/backups.md` describe a release, never `main` between releases; a user-visible change
  adds its entry to `.agents/next-release.md` in its own PR, and the pages change in the PR
  that prepares the release, merged before the candidate (`AGENTS.md` → Workflow,
  `releases.md` step 3). The restore does not rehearse into a second volume. Round 1's three
  P3s were fixed in the PR; round 2's one was not.
- **Reviews:** Codex at `3afd12d` and `35eb1de` (both found something, so #267 got
  `briefed-review`); Greptile at `3afd12d` (one P0, eight P1s). Briefed rounds (GPT-6.1 Sol):
  GO at `3e7a4e8` with three P3s, GO at `93b8565` with one. Both replayed the backup and
  restore on their own packaged stack: 56 of 56 tables identical. Briefs and reviews are in
  `.dev/267/`, with the PR body as merged.
- **State:** the README's download links 404 and its status line names an unpublished
  release until the owner publishes. No step of `releases.md` has run. Open on #257 from
  these PRs: **restore step 1 follows the backup's `COMPOSE_FILE`**, so a backup from a source
  checkout fails the check in a folder holding a release's files (fails safely; a release's
  own backups pass; five passes have landed in step 1, and the reviewer measured a plain
  `docker run` of the Postgres image as the other shape), and the deployment gate's driver
  seeds no inventory before its dumps. **PR #287** (merged as `0453fb2` on the owner's word,
  at head `cfaad87`; Codex and Greptile clean, briefed round GO with that one P3) fixed
  round 2's P3: step 1 now takes its settings from the backup's `env`. Not measured anywhere: install from a
  release's files, an update between two releases, the MCP link after a restore in OIDC
  mode, a native Linux host and real cron. The worktree, branch, lane stack and lane test
  database are removed.
- **Waiting on the owner:** entering real items on their own instance from `main` (#267's
  first acceptance line), then the word for each of the candidate, the gate, the tag, the
  promotion and the publication (`releases.md` steps 4 to 10). Each is asked for separately.
- **Next:** nothing until the owner's word for the candidate; the restore is then run on the
  candidate's files (`releases.md` step 6). Still unfiled: the M1b to M1d issues.

## 2026-12-29 — Claude (Opus 5.5), worker, lane 1 — #264 the Devices screens (PR #285)
- **Merged:** as `2314712` on the owner's word (orchestrator, Claude Fable 5.2), at head
  `723e26a`. #264 is closed. `723e26a` is the merge of `13516e0` with `main` at `7a7752a`.
  The orchestrator compared it with a mechanical merge: only the hand-resolved conflicts
  differ, the imports in `backend/app/routers/items.py` (`Limit` and `Offset` now from
  `app.schemas.records`) and `docs/m1.md`, which keeps both "An item's history (#264)" and
  "MCP reads (#266)". All four required checks were green. The owner approved at merge: the
  new read `GET /items/{record_id}/events`, its contract in `docs/m1.md`, the changes to
  `docs/design.md`, and the three round-2 P3s going to #257 unfixed.
- **Reviews:** Codex at `c81187d` and `16ee05f` (its two passes); Greptile at `c81187d` and
  `f9b7eb2` (two P1s, fixed at `13516e0`). Briefed round 1 (GPT-6.1 Sol) was NO-GO at
  `b993cf6` on one P2 in the tag settings form, fixed at `f9b7eb2`. Round 2 was GO at
  `13516e0` with three P3s; it replayed round 1's findings, re-measured the negative
  controls and killed 12 of 12 mutants. Reviews are in `.dev/264/`. The orchestrator ran
  eight mutants of its own on the history read at `c81187d`: five killed, and the three
  visibility survivors were killed once the worker added
  `test_every_read_of_a_page_goes_through_the_visibility_rule`.
  Not measured by anyone but the worker and CI: the suites on `723e26a`. Not seen by the
  briefed reviewer: the merge with `main`. Not examined at all: the packaged stack, a real
  user-role sign-in in the browser.
- **Done:** `GET /items/{record_id}/events`, the History tab's read, masked per link and
  paged with the shared `Page`; no migration. The Devices lists, the empty-entry rule and
  search. The item and system pages: the Parts tree with install, move and remove, and the
  item forms. The tag settings form's unsaved edits, as `TagDraft` in `lib/items.ts`.
- **Decisions:** A system's history includes its parts' events recorded under it. A create
  always sends `category_id`, and a category the person chose stays theirs when the product
  changes. The tree in M1a shows name, slot and serial only, with no totals.
- **State:** On `723e26a`, the worker's local runs: backend 14,500 passed, 4 skipped,
  1 xfailed; vitest 704; Playwright 78 with one worker; ruff, `ci_parts.py check` and
  `render_ingress.py --check` pass. With several local Playwright workers a sign-in can be
  refused (`auth.spec.ts`'s deliberate wrong password shuts the gate for a second); CI runs
  one worker. Lane databases dropped, servers stopped, worktree and branch removed. The
  `263-`, `264-` and `265-screenshots` branches were deleted on the owner's word, so the
  screenshots in those PR bodies no longer show.
- **On #257:** the two tag-draft P3s and the reviewer's read that they are one gap; an
  archived category's tag override lost in Edit; the parallel-Playwright sign-in race;
  History's filter for secondary assignments unreachable in M1a; the orders `ItemPicker`
  still looking items up by tag or ID under a stale hint; the browser-test gaps.
- **M1a:** #277, #266 and #264 are merged. Nothing is in flight and no lane is open. What
  remains of M1a is #267, the first alpha, which is the owner's to start.
- **Waiting on the owner:** starting #267.
- **Next:** #267. The two tag-draft P3s want one model of the transitions (the read the form
  accepted, the edits, the request in flight and its outcome) with a browser test of the real
  refusal and refetch order; a one-line patch would reopen the same gap. Small open items: file the
  M1b to M1d issues; Opus 5.6 holds the Claude seats from here and has no review record yet.
  `.agents/testing-and-review.md` was brought up to date in `b5260da` (M1's
  `briefed-review` rule, backlog lines for P3s, exact-name lane cleanup), and its two lines
  on #257 are ticked.

## 2026-12-29 — Codex (GPT-6.3 Astra), worker, lane 2 — #266 MCP read tools (PR #284)
- **Merged:** as `ad24fa9` on the owner's word (orchestrator, Claude Fable 5.2), at head
  `fcb723a`. #266 is closed. Automatic reviews only: Codex and Greptile found nothing at
  `68b5840`. The orchestrator read the diff, ran `tests/test_mcp.py` and
  `tests/test_auth_tokens.py` at `68b5840` (133 passed) and five mutants of its own
  (`exclude_unset` dropped in `get_item` and in `search`; `include_archived`, `all_sections`
  and `role` pinned): all killed. `fcb723a` is the merge of `68b5840` with `2586670`, and its
  tree equals the mechanical merge; all four required checks were green on it. The owner
  approved at merge: the acquisition read joins the M1a table in `docs/m1.md`. Not measured
  by the orchestrator: the negative control (29 red of 34), the full suite, the packaged
  stack, the worker's eleven tracked mutants. Two lines went to #257: `get_meta` should
  expose the tag settings and their overrides (M1b), and a Backend part (1) job timeout on
  PR #285 that passed on a rerun.
- **Done:** Added `get_item`, `search`, `get_system` and `get_acquisition` with read scope and frozen argument declarations. All three acceptance criteria verified.
- **Decisions:** Flat arguments, UUID or tag text for item references, shared REST services and pagination bounds, read-only snapshots. Added the acquisition read to the M1a table. No write tools or migration.
- **State:** At `fcb723a`, CI passed 10/10. Local backend rerun 14,491 passed, 4 skipped, 1 expected failure. Killed all 11 `mcp266-` and both `event277-` mutants. Ruff and CI part assignment passed. Lane databases dropped. Worktree and branch removed after the merge.
- **In flight (orchestrator, 2026-12-29):**
  - **#264 Devices screens, PR #285** (Opus 5.5, lane 1): at `13516e0`, green. Briefed round
    1 (GPT-6.1 Sol) was NO-GO at `b993cf6` on one P2 in the tag settings form (a control
    edited and put back was re-sent after another writer moved it) with two P3s; saved as
    `.dev/264/review-1.md`. `f9b7eb2` redefines that form's draft; Greptile then raised two
    P1s on it (a chosen category overwritten by a product change; a failed later page of the
    picker hiding the results), fixed at `13516e0`. Round 2 is running at `13516e0`, brief at
    `.dev/264/review-brief-2.md`. A third round of findings in the tag settings draft or the
    category handler goes to the owner with options, cutting the tag settings screen among
    them. The branch conflicts with `main` since #284: after the verdict the worker merges
    `main` in and imports `Offset` and `Limit` from `app.schemas.records`. Round 1's P3 on
    an archived category's tag override is proposed for #257, not yet added. The PR adds one
    backend read, `GET /items/{id}/events`, for the owner to approve at merge.
- **Waiting on the owner:** nothing until #285's round 2.
- **Next:** answer #285's round; then #267 (`owner`), the alpha. Small open items:
  `.agents/testing-and-review.md` → "Which reviewer" is stale (a line on #257); `AGENTS.md`'s
  status line does not yet name #265; file the M1b to M1d issues.

## 2026-12-29 — Codex (GPT-6.3 Astra), worker, lane 3 — #277 future event dates (PR #283)
- **Merged:** as `2586670` on the owner's word (orchestrator, Claude Fable 5.2), at head
  `d8a1965`. #277 is closed. Automatic reviews only: Codex found nothing at `d8a1965`;
  Greptile raised one P1 (a placement already opened on a future day can no longer be closed
  with a known date) and withdrew it after the author replayed it on the base and the head.
  It is a line on #257 for M1c. The orchestrator read the diff, ran the PR's test file at
  the head (97 passed) and five mutants of its own (wrong field named, twice; the bound on
  `occurred_at` only; `closed_at` skipped; the limit off by one): all killed. The owner
  approved at merge: purchase, manufacture, acquisition and product dates stay unbounded,
  the bound is judged on the submitted dates even when an edit writes no event, and the
  limit is in `docs/m1.md`, `docs/schema.md` and rule 5. Not measured by the orchestrator:
  the negative control (24 red of 25), the full suite, the packaged stack, the worker's ten
  tracked mutants. `main` had gained only the roster docs commit, so no suite ran on the
  merged result.
- **Done:** Shared the UTC date limit between event entry and verification. Covered item creation and edits, containment actions, installation amendments and nested receipt items. Updated the specs and rule 5.
- **Decisions:** Editable purchase, manufacture, receipt and product dates remain independent. Existing future-dated history is untouched. Greptile withdrew its P1 after reproduction against both commits. Proposed the legacy correction path for #257 with M1c.
- **State:** CI 11/11 at `d8a1965`. Locally 14,465 backend tests passed, four skipped, one expected failure. All ten selected mutants killed. Frontend 586 tests and 62 browser tests passed. Packaged integration passed. No migration, Alembic head 004. Lane databases dropped. Worktree and branch removed after the merge.
- **Also today:** the roster seats Claude Opus 5.6 in both Opus seats (`53256b5`, the
  owner's word). The #264 worker started on Opus 5.5 and stays on it.
- **In flight (orchestrator, 2026-12-29):**
  - **#266 MCP read tools, PR #284** (Astra, lane 2): approved by the owner to merge. Green
    at `68b5840`, Codex and Greptile clean, five orchestrator mutants killed. The worker is
    taking `2586670` in with a merge commit and re-running its suites; check the new head is
    that merge and nothing else, then merge at that head. A #257 line is owed: `get_meta`
    should expose the tag settings and their overrides (M1b).
  - **#264 Devices screens, PR #285** (Opus 5.5, lane 1): at `b993cf6`. It adds one backend
    read, `GET /items/{id}/events`, allowed by the orchestrator for the owner to approve at
    merge. The automatic reviews raised P1s and P2s in both passes, all answered, so #264
    now carries `briefed-review`: round 1 (GPT-6.1 Sol, lane 4) is running at `b993cf6`,
    brief at `.dev/264/review-brief-1.md`. Three orchestrator mutants in
    `services/history.py` survived at `c81187d` (the visibility filter removed for
    `AssetTag`, for the interval rows, for `Event`); the worker and the reviewer both know.
    When #284 merges first, #285's `events` route must import `Offset` and `Limit` from
    `app.schemas.records`: the worker knows.
- **Waiting on the owner:** nothing until #284's new head and #285's review.
- **Next:** merge #284; answer #285's round; then #267 (`owner`), the alpha. Small open
  items: `.agents/testing-and-review.md` → "Which reviewer" is stale (a line on #257);
  `AGENTS.md`'s status line does not yet name #265; file the M1b to M1d issues.
