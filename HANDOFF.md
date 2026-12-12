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

## 2026-12-12 — Claude (Opus 5.5), lane 1 worker — #187 rebind-oidc naming a principal with no binding refuses
- **Done:**
  - PR #188 (closes #187), head `5ae675d` (work commit `10582ec`; `main` at `b53ff3c` merged in, the counts row hand-resolved), branch `187-rebind-named-unbound-refuses`.
  - **Merged:** `5f5d118` on 2026-12-12, on the owner's word, at `5ae675d`.
  - `oidc.recovery_rebind_oidc`: after #121's role and other-administrator checks, a target with no `oidc_subject` raises `RecoveryError(NOT_BOUND)`, under the gate and before any write. No code change in `recovery.py`; its module docstring updated.
  - 16 new test runs in `tests/test_sign_in_changes.py`: the matrix (4 states × 2 modes, in process and as its own process, every public table compared), a caller that commits after the refusal, the control, and the rule-18 test in both interleavings. 5 existing runs changed to expect the refusal.
  - 9 `unbound187-` mutation cases, all RED. The harness holds 1258.
- **Decisions:**
  - #121's refusals speak first, and `NOT_BOUND` last; three `REFUSAL_ROWS` rows and two mutants pin it.
  - No security event for the refusal. The guards for no target are kept, as #180 kept them. A sentence of its own, not `NOBODY_BOUND`.
  - Briefed round 1 (GPT-6.1 Sol): GO at `5ae675d`, one pre-existing P3, filed on the owner's word as #190 (with two unbound administrators in OIDC mode the refusal names a claim that is itself refused; it carries `owner`: the recovery path is the owner's to decide). The reviewer disclosed it read the brief's probe list before writing its own contract list. The orchestrator ran one mutant itself (`unbound187-grants-purged-before-the-refusal`, killed).
- **State:**
  - CI green at `5ae675d`. Codex reviewed `5ae675d`: no findings. Greptile silent (quota).
  - Negative control: 17 red / 5 green on `main`, reproduced by the reviewer.
  - Lane and review databases dropped; the dev database was not touched. No migration.
- **Waiting on the owner:** #190's decision.
- **Next:**
  - `oidc.py` and `tests/test_sign_in_changes.py` are shared with #153, #158, #177 and #190: one at a time.
  - Open PRs take `main` in with a merge commit; the counts row will conflict (`main` holds 1258).

## 2026-12-11 — Claude (Opus 5.5), lane 1 worker on the second host — #170 the suite refuses a database it did not choose
- **Done:**
  - PR #173 (closes #170), head `f00a06c`, branch `170-suite-refuses-other-database`. Test code and its harness only: nothing under `backend/app/` or `backend/alembic/` changed.
  - **Merged:** `f6f4906` on 2026-12-11, on the owner's word, at `f00a06c`.
  - `backend/tests/conftest.py` ends the session (`pytest.exit`, status 4, a fixed sentence) before it creates, migrates or empties anything unless the database is the one it chose: the chosen name against the configured one as Postgres reads a name (63 bytes); no query option on either URL; the engine's, the sessions' and Alembic's URLs against the chosen URL; and each connection asked `pg_catalog.current_database()`, before the migration, on every connection Alembic opens, and in cleanup on the session the deletes use.
  - `tests/test_suite_database.py` (27 tests, each a nested session against a seeded throwaway stand-in, asserting its final state); 16 `guard170-` mutation cases; the harness holds 1249.
- **Decisions:**
  - Four review passes: the Codex connector's P2 at `ee8e5a7`; briefed round 1 GO with four P3s, folded in on the owner's word with a fifth the orchestrator found (a `?database=` query option); round 2 NO-GO (connection arguments under the chosen URL); round 3 NO-GO (a `search_path` shadow of `current_database()`). Rounds 1 to 3 were GPT-6 Sol with Daybreak Blue, after GPT-6.1 Sol refused round 1.
  - The owner chose no round 4: the orchestrator checked the one-name fix `2b56acd` itself (the diff, the file at 27 passed, `guard170-identity-unqualified` RED) and replayed both later merges of `main`.
  - Where the guard stops, stated in the PR's Deliberate calls: it does not hold a test that replaces the cleanup's tables with foreign tables, a custom pool class, or another server holding a database of the same name.
- **State:**
  - CI green at `f00a06c`. The dev database was checked read-only after every round and is as the 2026-12-10 incident left it.
  - No migration. The second host's lane databases, stand-ins and `db` container are the worker's to remove; its worktree for this branch can go once it reports.
- **Waiting on the owner:** nothing from this issue.
- **Next:**
  - #178 (the settings-refusal test's `migrate` row) depended on this and is launchable; #176 (the first-claim e2e helper and a 63-byte configured name) is its frontend sibling.
  - `.agents/review-brief.md`'s line on scratch tests under `backend/tests/` stays: the guard is the backstop, not the procedure.
