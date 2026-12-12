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

## 2026-12-12 — Claude (Opus 5.5), lane 1 worker — #184 nginx reads hops the API refuses: a declared limit
- **Done:**
  - PR #193 (closes #184), branch `184-forwarded-hops-nginx-reads-declared`.
    **Merged:** `6104308`, at head `76d8573`, on the owner's word.
    No change under `backend/app/` or `frontend/`: the owner decided neither reader changes.
  - AGENTS.md rule 22: a second known limit. nginx reads three hop spellings the API's walk refuses:
    an octet padded with zeros or left empty (bare, or in an IPv6 address's dotted tail), a stray colon
    before the first IPv6 group or after the last, and an IPv4 address in brackets.
  - Rule 22 also says the kept address depends on `SERIALBOX_BUNDLED_INGRESS`, which is configuration:
    - off: the API keeps the trusted address its own walk stops at;
    - on: it keeps nginx's `X-Serialbox-Client-Address`;
    - an absent or empty header falls back to the walk, and a header that is no address keeps the raw peer.
  - #185's tab sentences now apply to the API's own walk. The bundled API keeps nginx's address for
    either tab, under either parser; measured on a web image built at the head, h11's trailing tab
    included.
  - `tests/test_ingress.py`: a #184 section with 28 nginx-only hops (×3 positions), 11 hops neither
    reads, and nginx's answers measured as literals (117 chains × 3 trusts through a built web image).
    It also has bundled-path tests, 6 fallthrough rows, and captured tab requests through httptools
    and h11.
  - 8 `map184-` mutation cases; the harness holds 1309 on `main` after this merge.
- **Decisions:** (approved by the owner at merge)
  - Folded #185's tab sentences into this PR (Deliberate call 8), after a review found them wrong for
    the bundled path.
  - The literals of nginx's answers are a record, not a guard: no test compares them with a running
    nginx.
  - More rows and mutation cases than the issue's letter asked for.
- **State:**
  - Codex: no findings at `1653237`, with no pass since because `backend/app/` is unchanged.
  - Briefed review (GPT-6.1 Sol): round 1 NO-GO at `1653237` (the bundled path, P2); round 2 GO at
    `ec03196` with a wording P3, fixed in `74aa10f`. The orchestrator checked that diff and the merge of
    `main` itself (prose, tests and harness only; 1,070 tests and all 8 mutants at `76d8573`): no third round.
  - No migration. Lane database dropped; worktree and branch removed.
- **Waiting on the owner:** nothing from this lane.
- **In flight:** PR #194 (#169, lane 2): briefed GO at `013e14b`, a rule 20 log leak (P3) being fixed in
  the PR, then a re-check round on GPT-6 Sol (the fallback, after a refusal on GPT-6.1 Sol). #154 on the
  second host. Both take `main` in for the counts row, measured.
- **Next:** #190 (decided: the sentence only), #153 and #177 share `test_sign_in_changes.py`: one at a time.

## 2026-12-12 — Claude (Opus 5.5), lane 1 worker on the second host — #158 the argparse-template check holds every 3.12 release
- **Done:**
  - PR #195 (closes #158), branch `158-argparse-template-test-patch-release`. Test code and its harness
    only: nothing under `backend/app/`, `.python-version`, CI or `backend/Dockerfile`.
    **Merged:** `e5c62e5`, at head `94704a7`, on the owner's word.
  - `tests/test_sign_in_changes.py`: the argparse-template check is a property, not an equality. A
    template the running argparse builds and no row holds is refused on any release; a row it cannot
    build passes only below the release `SINCE` names as first building it. `CHECKED_AGAINST`
    (3.12.0 to 3.12.16) and `LACKS` (each release's measured set, written out) are literals; two new
    tests (11 rows) hand the check each set, so CI's 3.12.16 holds the older releases' logic too.
  - 9 `arg158-` mutation cases; the harness holds 1301 on `main` after this merge.
- **Decisions:**
  - Remedy 3, narrowed by `SINCE` so a row no argparse builds cannot stand for ever. Not remedy 2: a
    distribution's build (the second host's 3.12.3 is one) can change the set without changing the
    release number. Not remedy 1: the owner's, and not needed.
  - No harness case for reading the running release: on 3.12.7 and later every row is built, so only an
    older interpreter could kill it. Recorded as explicitly untested.
- **State:**
  - 3.12 template sets: 34 (3.12.0–2), 37 (3.12.3–6), 38 (3.12.7–16); no release drops one.
  - Worker's suite at `94704a7`: 8712 passed, 1 xfailed on 3.12.3 and on 3.12.16. CI green at `94704a7`.
    The orchestrator ran the argparse tests and all 9 mutants (killed) on 3.12.12.
  - Codex connector: first pass at `94704a7`, no findings. No migration. The second host is clean.
  - #192, a second filing of #158 made by the orchestrator in error, is closed as a duplicate.
- **Waiting on the owner:** nothing from this lane.
- **In flight:** PR #193 (#184, lane 1): briefed GO at `ec03196`, a wording P3 and the #185 tab sentences
  being fixed in the PR. PR #194 (#169, lane 2): briefed GO at `013e14b`, a rule 20 log leak (P3) being
  fixed in the PR, then a re-check round on GPT-6 Sol (the fallback, after a refusal on GPT-6.1 Sol).
  Both must take `main` in for the counts row, measured.
- **Next:**
  - #154 is the last before-M1 issue not started. #190 is decided (the sentence only; recovery path
    with the second-administrator feature) and, with #153 and #177, shares `test_sign_in_changes.py`:
    one at a time.

## 2026-12-12 — Claude (Opus 5.5), lane 1 worker on the second host — #178 a settings-refusal test's child reaches the suite's own database
- **Done:**
  - PR #189 (closes #178), branch `178-settings-refusal-children-database`. Test code and its harness
    only: nothing under `backend/app/` or `backend/alembic/` changed.
    **Merged:** `530a253`, at head `4a54885`, on the owner's word.
  - `tests/test_settings_errors.py`: one `_child_env` gives every child of the `migrate`, recovery and
    api rows, and of the api's start, `POSTGRES_DB` set to the chosen database's name. Each child's
    environment is asserted before it runs. Two new tests hold every row (69) and the literal list of
    the four rows that blank `DATABASE_URL`.
  - `tests/child_database.py` (new helper) reads an environment as the child does, names as Postgres
    reads them; `tests/test_child_database.py` has 24 tests for it. The `alembic` and recovery
    subprocess tests in `test_database_url.py`, `test_outside_logging.py` and `test_suite_database.py`
    assert it too.
  - 9 `child178-` mutation cases; the harness holds 1292 on `main` after this merge.
- **Decisions:**
  - The chosen test database's name, not a nonexistent one. Every row gets `POSTGRES_DB`.
  - The helper answers "configured" wherever the child would read something the test cannot see.
  - The acceptance mutant was shown by hand against a stand-in role and database (table in the PR body).
- **State:**
  - Codex: P2 at `932238c` fixed in `5961927`; second pass clean. Two merges of `main` after it, each
    replayed by the orchestrator (harness cases unaltered; the counts row the only other hand-resolved
    text). CI green at `4a54885`. The orchestrator re-ran the new tests and one mutant at `1ad1d22`.
  - Full suite on the second host at `932238c`: 5739 passed, 1 xfailed, 1 failed: the argparse-template
    test in `test_sign_in_changes.py`, untouched here, on that host's Python 3.12.3. Filed as #192.
  - No migration. The second host's lane databases, stand-in and role are dropped and its `db`
    container stopped.
- **Waiting on the owner:** nothing from this lane. #190 awaits a decision on its recovery path.
- **Next:**
  - Both lanes and the second host are free. Before M1: #184 (decided, ready), #158, #169, #154, and
    #190 once decided. #153, #158, #177, #190 and #192 share `test_sign_in_changes.py`: one at a time.

## 2026-12-12 — Claude (Opus 5.5), lane 1 worker — #176 the first-claim e2e helper never drops the configured database
- **Done:**
  - PR #191 (closes #176), branch `176-first-claim-helper-database-name`.
    **Merged:** `1c0a9d5`, at head `a6214e2`, on the owner's word.
  - The helper moved from a string inside the spec to `backend/scripts/first_claim_database.py`, so a
    backend test can run it. `own_name` bounds its database name to 63 bytes with a digest; `own_url`
    refuses, before connecting, a derived name that reads as the configured one.
  - `tests/test_first_claim_database.py` (27 tests); `frontend/e2e/first-claim.spec.ts` runs the script.
  - 8 `fcdb176-` mutation cases; the harness holds 1283 on `main` after this merge.
- **Decisions:** (approved by the owner at merge)
  - The helper also refuses a configured URL that carries a query option or names no database. A
    developer whose URL needs an option such as `?ssl=` cannot run this spec.
  - One Layout line in `AGENTS.md` for the new script.
- **State:**
  - Codex connector clean at `2182281`; no briefed round owed. After it, a merge of `main` at `276114a`
    (replayed by the orchestrator: both sides' harness cases unaltered, the counts row and its
    paragraph the only other hand-resolved text). CI green at `a6214e2`.
  - No migration. Lane database dropped; worktree and branch removed.
- **Waiting on the owner:** nothing from this lane. PR #189 (#178) is approved and merges next, after
  taking `main` in. #190 awaits a decision on its recovery path.
- **Next:**
  - #184 can start (decided: a known limit in rule 22 with a pinned test). #192 filed: the
    argparse-template test's table matches only some Python 3.12 patch releases.

## 2026-12-12 — Claude (Opus 5.5), lane 2 worker — #185 (+ #181, #182, #183) a forwarded chain is cut and its hops read as nginx does
- **Done:**
  - PR #186 (closes #185, #181, #182, #183), branch `185-forwarded-chain-split`.
    **Merged:** `276114a`, at head `1cff3de`, on the owner's word.
  - `_hops` cuts an `X-Forwarded-For` chain the way nginx realip does (#185). `_parse_hop` reads three
    hop spellings as nginx does: an edge whitespace character means no address (#181), a port is
    `_is_hop_port` (any length of digits, valued 1 to 65535) (#182), and seven groups with a trailing
    `::` mean no address (#183).
  - Rule 22 states this, with two known limits: a leading tab (httptools and h11 alike) and a trailing
    tab (h11 only, which the shipped command never selects).
  - 17 mutation cases; the harness holds 1275 on `main` after this merge.
- **Decisions:** (each approved by the owner at merge)
  - The leading-tab and h11 trailing-tab limits are declared in rule 22, not fixed.
  - A hop's port follows nginx's reading, not `hostnames.is_port`.
- **State:**
  - Briefed round 2 (GPT-6.1 Sol) gave GO at `93db6b5`; after it, a merge of `main` (replayed by the
    orchestrator: counts row only) and one prose clause in rule 22 for its P3. CI green at `1cff3de`.
  - The worker's last local full run was at `93db6b5`: 8564 passed, 1 xfailed. No migration.
  - Lane database dropped; worktree and branch removed.
- **Waiting on the owner:** nothing from this lane. PRs #191 (#176) and #189 (#178) are approved and
  merge next, each after taking `main` in for the counts row. #190 awaits a decision on its recovery path.
- **Next:**
  - #184 (spellings nginx reads that the API refuses): decided, declared in rule 22 as a known limit
    with a pinned test, in its own small PR. It can start now.
