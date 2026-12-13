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

## 2026-12-13 — Claude (Opus 5.5), lane 1 worker on the second host — #153 an accepted prune-audit --older-than-days is held as the count written
- **Done:**
  - PR #204 (closes #153), head `f3e4a7c`, branch `153-prune-audit-accepted-days`, cut from `181d0a2`. Tests only: `_days`, `_prune_audit` and `audit.prune_events` unchanged.
  - **Merged:** `36a3117` on 2026-12-13, on the owner's word, at `f3e4a7c`.
  - Confirmed first: on `main`, `_days`'s `return days` → `return 180` passes all 1140 tests of `test_sign_in_changes.py`, `test_recovery_stdin.py`, `test_audit.py` and `test_settings_errors.py`.
  - `tests/test_sign_in_changes.py`: a #153 block, 45 tests. `recovery.datetime` pinned in #154's three clock states. Accepted values (omitted → 180, 1, 180, 3650, joined, `0030`, ` 30\t`) parsed, and carried through `main` → `_prune_audit` to `security_event`: only the row strictly before the cutoff goes, the prune row records `deleted=1 before=<cutoff>`, and the report names the count. The calendar's bound per clock prunes back to day one; one day more is refused with nothing written. Two refused rows join #119's `PARSER_ROWS` (empty, whitespace).
  - 4 `prune153-` mutation cases (constant, default, cutoff not carried, report names the default), all RED. The harness holds 1340.
- **Decisions:** (approved at merge)
  - Two more mutation cases than the issue's letter asks for.
  - In-process `_command` runs, because the clock can be pinned only in-process.
  - The naive-clock mutant is equivalent under the pin; it stays #201's.
  - asyncpg writes `datetime(1,1,1,UTC)` as `-infinity` and reads it back as naive `datetime.min`: measured, recorded, not changed.
- **State:** CI green at `f3e4a7c`. The Codex connector's one pass (`f3e4a7c`) found nothing. Automatic reviews only; the orchestrator ran the 66 prune-related tests and the four mutants on the main machine at `f3e4a7c` (passed; all killed). No migration. The second host was asked to remove the lane's worktree and branch; confirm from its thread before the next lane there.
- **Waiting on the owner:** whether to file the `int()` spellings question (`--older-than-days` reads `+30`, `3_0` and non-ASCII digits as 30; `AUDIT_RETENTION_DAYS` has its own grammar), perhaps as a comment on #201.
- **Next:** #177, #201 and #202 share `test_sign_in_changes.py`: one at a time.
- **In flight (orchestrator's note):** PR #207 (#174, lane 1): CI green and no Codex finding at `4931689`, the orchestrator's checks passed, taking `main` in for the counts row, then the owner's merge. PR #203 (#197, lane 2): no Codex finding; its Backend job was cancelled at CI's 30-minute cap, not by a test, and it also takes `main` in. PR #206 raises that cap to 45 minutes on the owner's word (merge when green); #205 is filed to split the backend suite across jobs. M0's open issues after these: the settings-grammar group (#128–#133, #163–#166), #175, #177, #201, #205.

## 2026-12-13 — Claude (Opus 5.5), lane 1 worker — #190 rebind-oidc's refusal beside another unbound administrator names no step that refuses
- **Done:**
  - PR #200 (closes #190), head `de0ef71`: the work at `4c37b99`, with `main` merged in at `e552ee3` after #196 (the counts row and the harness's conflict markers the only hand-resolved text). Branch `190-rebind-two-unbound-sentence`.
  - **Merged:** `354c864` on 2026-12-13, on the owner's word, at `de0ef71`.
  - `ANOTHER_ADMINISTRATOR_UNBOUND` (`backend/app/services/oidc.py`) names no step. It says a claim binds an administrator only while exactly one holds no binding, and that rebind-oidc cannot choose between two that hold none. The `raise` and the check order are unchanged.
  - `complete_login`'s comment no longer calls "a rebind of all but one" the way through.
  - `tests/test_sign_in_changes.py`: `test_a_rebind_beside_an_unbound_administrator_names_no_step_that_refuses`, 6 states, named and with no target, with the claim driven after each refusal.
  - One mutation case, `step190-121s-sentence-back`. The harness holds 1336.
- **Decisions:**
  - One sentence for all three states the refusal is raised in. It states the claim's rule, not an instruction. Approved at merge.
  - The PR records, for the issue that first adds a second administrator, that two unbound administrators in OIDC mode have no recovery path yet. #162 is unchanged and owns the way out.
  - Briefed round 1 (GPT-6.1 Sol): GO at `4c37b99`, one pre-existing P3, filed on the owner's word as #202: the setup-token banner and `oidcBindIntro` promise a binding that is refused with several unbound administrators, and `_claim_as` issues a fresh token where its docstring says the printed one.
- **State:** CI green at `de0ef71`. The Codex connector's one pass (`4c37b99`) found nothing. No migration. The lane's worktree, branch and database are removed.
- **Waiting on the owner:** nothing from this issue.
- **Next:** #153, #177, #201 and #202 share `test_sign_in_changes.py` (and #177 `oidc.py`): one at a time.
- **In flight (orchestrator's note):** #197 (`ttl_many` keeps a damaged row's TTL) is in lane 2, automatic reviews only. The owner decided #198 on 2026-12-13: an unencrypted `mcp_oauth_state` value is always refused (recorded on the issue; it shares `mcp_oauth_state.py` with #177). The second host is clean and free. M0's open issues: the settings-grammar group (#128–#133, #163–#166), #153, #174, #175, #177, #197, #201.

## 2026-12-13 — Claude (Opus 5.5), lane 1 worker on the second host — #154 AUDIT_RETENTION_DAYS refuses a count the clock cannot count back
- **Done:**
  - PR #196 (closes #154), head `00306cb` (work commits `7aea3aa` and `a60a0c1`; `main` at `83dd1bd` merged in, the counts row hand-resolved), branch `154-audit-retention-days-bound`. Files: `backend/app/config.py`, `backend/tests/test_settings_errors.py`, `backend/mutation_test.py`, the counts row.
  - **Merged:** `e552ee3` on 2026-12-13, on the owner's word, at `00306cb`.
  - `_validate_audit_retention_days` keeps the floor and refuses on `OverflowError` from `datetime.now(UTC) - timedelta(days=value)`, translated `from None`. One sentence (`_RETENTION_REFUSAL`) covers the floor and the bound and quotes nothing.
  - Tests: two `STARTUP_REFUSALS` rows (800000, 1500000000), so #149's api-start matrix drives them; two `WHOLE_PROCESS` rows (migrate, recovery, api); two `TRANSLATIONS` rows; a pinned-clock bound test in 3 states; a today's-clock test that runs a real pass at the bound; controls at 180 and 3650. 28 new tests; the file has 771.
  - 6 `ret154-` mutation cases, all RED. The harness holds 1335.
- **Decisions:**
  - The bound is the calendar's on the day of the start, as #119 chose for `prune-audit --older-than-days`, not a fixed number. Approved at merge.
  - Briefed round 1 (GPT-6.1 Sol): GO at `00306cb`, one P3: the comment's "the clock only moves on" is false for a clock corrected backward (a count accepted at the edge with the clock a year ahead fails the pass once the clock is put back). Filed on the owner's word as #201, with the shared predicate both the author and the reviewer proposed (the calendar check is written in `app/config.py` and in `recovery._days`).
  - One mutant survives and is in #201: `datetime.now(UTC)` written as a naive `datetime.now()` passes the pinned tests.
- **State:** CI green at `00306cb`; the Codex connector found nothing at `a60a0c1`. Negative control on `b947cfe`: 23 red / 748 green, reproduced by the reviewer. No migration. The second host was asked to remove the lane's worktree and branch; confirm from its thread before the next lane there.
- **Waiting on the owner:** nothing from this issue. #198 still needs its decision (refuse an unencrypted `mcp_oauth_state` value, or declare it).
- **Next:** #201 shares `recovery.py` and `test_sign_in_changes.py` with #153, #177 and #190, and `config.py` with the settings-grammar issues: one at a time.
- **In flight (orchestrator's note):** PR #200 (#190, lane 1) is GO at `4c37b99` (GPT-6.1 Sol, one pre-existing P3 filed as #202: the setup-token banner and `oidcBindIntro` promise a binding that is refused with several unbound administrators) and the owner has said to merge it; it is taking `main` in for the counts row (1336) first. Lane 2 and the second host are free. M0's open issues after #200: the settings-grammar group (#128–#133, #163–#166), #153, #174, #175, #177, #197, #201.

