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

## 2026-12-13 — Claude (Opus 5.5), lane 2 worker — #175 a spawned child's uncaught exception keeps its frames and type
- **Done:**
  - PR #210 (closes #175) merged as `70d0a15` at head `6804374`, on the owner's word: the work at `670c592`, `main` merged in after #205 and after #201 (the counts row in `.agents/testing-and-review.md` the only hand-resolved text). Files: `backend/app/log_hygiene.py`, `backend/tests/test_outside_logging.py`, `backend/mutation_test.py`, `AGENTS.md` rule 20, `.agents/testing-and-review.md`.
  - `_child_ended` replaces `traceback.print_exc` among the process hooks. Called from `multiprocessing`'s bootstrap (recognised by `BaseProcess._bootstrap.__code__`), it hands the exception to `_uncaught`, so a child under `--reload` or `--workers N` writes the shipped command's record, #149's settings record included. Any other caller gets the interpreter's own.
  - Sweep: the shipped image runs as a reloader when `.env` sets `UVICORN_RELOAD`, measured in images built from `29032fe` and from the branch. The explicit `--workers 1` beats `UVICORN_WORKERS` and `WEB_CONCURRENCY`. The Playwright `webServer`, the first-claim spec and `AGENTS.md`'s command pass no `--workers`.
  - Tests: 57 in the file (was 50): uvicorn under `--workers 2` and `--reload` as real subprocesses, with FastMCP's settings and the api's own refused; a bare spawn pair (held and control); another caller of `print_exc`. Negative control on `29032fe`: 7 red / 50 green. In CI they cost about 12 s of Backend part 3.
  - 4 `spawn175-` cases. The harness holds 1355.
- **Decisions:** (approved by the owner at merge) hold rather than declare, since `UVICORN_RELOAD` reaches the shipped image; recognise only the bootstrap's call; install in every api process; leave uvicorn's restart loop alone; rule 20's sentence names `UVICORN_RELOAD` and extends the known limit to what a child writes before `app.main` and what its parent writes.
- **State:** Briefed round 1 (Codex, GPT-6.1 Sol): GO at `3d80a60`, one P3 (a string-valued `SystemExit` in a spawned child is printed by the bootstrap and never reaches the hook: #215); 57 passed three times, the negative control confirmed, 45 mutants killed (`spawn175-`, `start149-`, `start174-`, `log79-`, `log84-`). The head then moved to `6804374` by a merge of `main` alone: the orchestrator compared the PR's diff against `main` with the reviewed one, identical in the four code and rule files, the counts row the only other change. CI green at `6804374`; the Codex connector's one pass (`3d80a60`) found nothing; Greptile silent (quota). The lane's worktree, branch and database are removed. No migration.
- **Waiting on the owner:** nothing. Filed on the owner's word: #215 (the P3), #216 (`--workers N` restarts a refused start for ever; the owner decides the remedy), #217 (the shipped command reads every `UVICORN_*` option it does not pass, which bears on rule 20's `--factory` and rule 22's `--http h11` limits; the owner decides). Not filed: moving `_child_env` from `tests/test_settings_errors.py` to `tests/child_database.py`, which `test_outside_logging.py` now imports across files.
- **Next:** #199 is the neighbour on `log_hygiene.py`; #215 builds on this hold.

## 2026-12-13 — Claude (Opus 5.5), lane 1 worker on the second host — #201 both retention-day counts are judged by one predicate
- **Done:**
  - PR #209 (closes #201) merged as `1cd740b` at head `a30bfe6`, on the owner's word (work at `da5de46`; `main` merged in after #203, the counts row hand-resolved, and after #205, clean).
  - `config.counts_back_from_now(days)`: at least 1, and `datetime.now(UTC) - timedelta(days)` doesn't overflow. `_validate_audit_retention_days` and `recovery._days` both call it; each keeps its own grammar and sentence. The comment above `_RETENTION_REFUSAL` states the no-backward-clock assumption and its limit.
  - `tests/test_settings_errors.py`: 33-row table (3 clocks with local zones whose date isn't UTC's × 11 counts) driving both entry points, with `recovery`'s clock poisoned; plus the limit test (accepted a year ahead, clock moved back, the pass fails and logs no count, then prunes once the clock is forward again). #153's `_pin_recovery_clock` now pins `app.config` as well.
  - 3 `one201-` mutation cases; #119's floor and calendar cases and #154's six re-anchored on the predicate. The harness held 1351.
- **Decisions:** (approved by the owner at merge) the floor lives in the predicate; it judges on UTC; the setting keeps `from None` so #154's translation rows pass unchanged; #153's helper pins both clocks.
- **State:** CI green at `a30bfe6` (five Backend parts at 269–395s). The Codex connector's one pass at `79e5c5c` found nothing; the head moved after it only by a merge of `main`, which the orchestrator replayed. The orchestrator's checks at `a30bfe6`: 213 retention, prune and parser tests passed, the 3 `one201-` mutants killed, 1351 cases. Full suite passed on the second host at `da5de46` (9968 passed, 1 xfailed). No migration. The second host is clean: the lane's worktree, branch and databases removed, `db` stopped; the older worktrees there (#118, #144, #170) untouched.
- **Waiting on the owner:** nothing. Filed on the owner's word: #211 (a count of days is ASCII digits in both places; the owner decided the grammar on 2026-12-13) and #212 (a naive clock read in either prune cutoff passes every test).
- **Next:** #211 shares `config.py` with the settings-grammar group (#128–#133, #163–#166); #177, #202, #211 and #212 share `test_sign_in_changes.py`: one at a time.

## 2026-12-13 — Claude (Opus 5.5), lane 1 worker — #205 the backend suite runs in five CI parts, gathered by one Backend check
- **Done:**
  - PR #208 (closes #205) merged as `1fc1d55` at head `2a6970c`, on the owner's word.
  - `.github/workflows/ci.yml`: the `backend` job becomes `backend-part` (`Backend part (1)`…`(5)`, `fail-fast: false`, a `postgres:16` service each, cap 15), and a new `backend` job named `Backend` (the required check) gathers them as `integration` does its legs. Each part runs `python3 ci_parts.py check` before installing, lint and format in part 1 only, pytest over its files, and uploads its JUnit XML (`backend-part-N-junit`).
  - `backend/ci_parts.py` (new, stdlib only): `PARTS` (five lists of whole files, balanced by `times --propose 5` on CI's times), and the commands `check`, `files N` and `times [--propose N]`. `backend/tests/test_ci_parts.py` (new, 19 tests).
  - `.agents/testing-and-review.md`: the suites table's Backend row and the CI section's Backend bullet. `AGENTS.md` → Layout: one line.
- **Decisions:** (approved by the owner at merge)
  - Written file groups, not a plugin or markers; no dependency added.
  - Five parts; the matrix position is checked against `PARTS`.
  - The cap is 15, twice the slowest part over three runs (5m41s, 7m33s, 7m02s).
  - `ci_parts.py` stays under the existing `backend/*` rule; `ci_changes.py` is unchanged.
  - A whole run that is cancelled leaves `Backend` skipped, as `Integration` already is. Not shown by a run.
- **State:** CI green at `2a6970c` (parts 4m43s to 6m28s). The Codex connector's one pass (`2a6970c`) found nothing; Greptile did not comment (out of quota). Evidence runs: the counts matched at one tree (9,953 + 1 xfailed, whole suite and parts alike, run 49057485864); a file in no part (49059340529), a failing part (49059343138) and a cancelled part (49059345727) each left Backend red. The orchestrator's checks at `2a6970c`: 68 files each in one of five parts, a wrong matrix count and an unassigned file each refused, `test_ci_parts.py` 19 passed, the merge of `main` replayed to the same tree. The lane's worktree, branches and databases are removed. No migration.
- **Waiting on the owner:** whether to file the flaky `test_mutation_verdict.py::test_a_hung_test_that_ignores_sigterm_is_stopped_all_the_same` (`ProcessLookupError` at `c1301e8`, run 49052486209), and whether `backend/ci_parts.py` should get its own `ci_changes.py` rule.
- **Next:** every new test file now needs a line in `PARTS` in `backend/ci_parts.py` (the check names the file). Rebalance from one run's JUnit artifacts with `ci_parts.py times --propose 5` when a part nears the cap. In flight: #175 (lane 2) and #201 (the second host), each of which takes `main` in.

## 2026-12-13 — Claude (Opus 5.5), lane 2 worker — #197 a row read as no record has no lifetime on any read
- **Done:**
  - PR #203 (closes #197), head `3feb12b` (work commits `5ec0e04` and `ac31a76`; `main` merged in twice, last at `d17c718`; the counts row and the harness's conflict markers the only hand-resolved text), branch `197-ttl-many-damaged-row`. Files: `backend/app/auth/mcp_oauth.py`, `backend/app/auth/mcp_oauth_state.py`, `backend/tests/test_mcp_oauth_unreadable.py`, `backend/mutation_test.py`, the counts row.
  - **Merged:** `c6dc65b` on 2026-12-13, on the owner's word, at `3feb12b`.
  - `_no_lifetime_without_a_record` wraps each adapter's `ttl_many` and clears a lifetime beside no record. `_read_unreadable_as_absent` installs it from the class's method and refuses to build when `ttl_many` has moved. The state module's docstring names rule 21.
  - Sibling, same fix: a value another signing key sealed kept its lifetime through `ttl_many` too (the wrapper's `None` passed through with its lifetime), red alone on `main`.
  - Tests: `test_a_row_read_as_no_record_has_no_lifetime_on_any_read` (no lifetime, live 600 s) × 7 adapters × {another shape, another key, absent}, four reads plus a batch, a client-record control. The guard test checks the new refusal. Negative control 2 red / 2 green on `24942e8`.
  - 3 `ttl197-` cases, all RED; #169's 20 re-run RED. The harness holds 1348.
- **Decisions:** (approved at merge) clear the lifetime in the batch read, so rule 20 and the schema's sentence stay as written; clear it wherever the record is `None`, not only on a refusal; a separate guard sentence so #169's anchors stay whole; a new test rather than parametrizing #169's (five cases name its node id).
- **State:** CI green at `3feb12b`; the Codex connector found nothing at `ac31a76`. Automatic reviews only; the orchestrator replayed both merges and ran the every-read tests and the three mutants at `3feb12b` (passed; all killed). No migration. The lane's worktree, branch and database are removed.
- **Waiting on the owner:** whether to file the worker's proposal: a value another signing key sealed is read as absent without the "could not be read" record every other unreadable row writes (the encrypting wrapper returns `None` without logging), so rule 20's "its one log record" is not quite true of it.
- **Next:** #198 and #199 remain the neighbours on `mcp_oauth.py`; #177 and #31 share the file.
- **In flight (orchestrator's note):** #205 (split the backend suite across CI jobs) is in lane 1; #201 (one retention-days predicate) is on the second host and cannot message the orchestrator, so read its thread; #175 (a child's uncaught exception under `--reload` or `--workers N`) starts in lane 2. The Backend cap is 45 minutes since `c1301e8`. M0's other open issues: the settings-grammar group (#128–#133, #163–#166, which share `config.py` with #201) and #177.

## 2026-12-13 — Claude (Opus 5.5), lane 1 worker — #174 the API's start is held to show a refusal pydantic raises itself
- **Done:**
  - PR #207 (closes #174), head `17232c0`: the work at `4931689`, with `main` merged in at `ff127ff` after #204 (the counts row the only hand-resolved text). Branch `174-api-start-native-refusal-rows`. Tests only: the product is unchanged.
  - **Merged:** `57d6a3a` on 2026-12-13, on the owner's word, at `17232c0`.
  - `backend/tests/test_settings_errors.py`: six `START_ROWS` rows that start the shipped command with a setting pydantic refuses itself: a non-numeric, a fractional and a past-the-digit-limit integer, a non-boolean, and a mixed refusal twice (pydantic's error first, the validator's first). `test_the_api_start_names_the_setting_and_quotes_nothing` asserts the error's type and the field's spelling per row.
  - 5 `start174-` mutation cases across the three places the decision is made (the hook's recognition in three forms, the hand-over in `app.main`, the hold), all RED. The harness holds 1345.
- **Decisions:** (approved at merge)
  - Six rows, not the issue's five: each mixed row kills a mutant the other cannot.
  - pydantic's own sentences are asserted word for word, so an upgrade that rewords one fails these rows on purpose.
  - pydantic names the field in lower case (`audit_retention_days`); that is read as "names the setting" under rule 20, and nothing in the product or the rule was changed.
- **State:** CI green at `17232c0` (Backend 22m28s). The Codex connector's one pass (`4931689`) found nothing. Automatic reviews only; the orchestrator ran the 137 api-start tests and the five mutants at `4931689` (passed; all killed) and replayed the merge. No migration. The lane's worktree, branch and databases are removed.
- **Waiting on the owner:** nothing from this issue.
- **Next:** #175 is the neighbour (a child's uncaught exception under `--reload` or `--workers N`); #201 shares `test_settings_errors.py`.
- **In flight (orchestrator's note):** PR #203 (#197, lane 2) takes `main` in for the counts row (expected 1348) and then needs the owner's merge; its Backend runs at `57f4c8b` were cancelled three times at the old 30-minute cap, not by a test. The cap is 45 minutes since `c1301e8` (#206); #205 is open to split the suite. The `int()` spellings question from #153 is a comment on #201. Lane 1 and the second host are free; #201 is next for the second host. M0's open issues after #203: the settings-grammar group (#128–#133, #163–#166), #175, #177, #201, #205.

