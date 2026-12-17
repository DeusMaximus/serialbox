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

## 2026-12-17 — Claude (Fable 5.2), orchestrator — #230 merged as 2d0a132; #128 GO at round 1, two P3s being fixed; #252, #253 and #254 filed
- **Done:** PR #251 (#230) merged as `2d0a132` on the owner's word, which approved its
  Deliberate calls. Its entry is below. No briefed round was owed.
  - Orchestrator's checks of #251: two real-server tests whose runner was sent SIGTERM, then
    SIGKILL: each left its server running on `1ab9d9b` (4 of 4) and nothing at `4bc3b73` (0
    of 4). The six changed test files and the anchors test: 610 passed at `4bc3b73`. The
    harness cases (9 of 9) are the worker's run.
  - PR #250 (#128), briefed round 1 (GPT-6.1 Sol): GO at `5013b94` with three P3s. The
    orchestrator compared `1ab9d9b` with `5013b94` over 40,000 generated issuers: none refused
    before is accepted now, and each of the 1,167 both accept is kept as written.
  - Filed on the owner's word: **#252** (an all-digit host that is no IPv4 address is accepted
    as the issuer and stops the start), **#253** (a redirect pattern with a tab in its host
    allows another host; with #130, one PR) and **#254** (two settings tests' API starts
    outlive a stopped runner if the refusal breaks).
- **Decisions:** (the owner's) every issuer value #128 newly refuses is approved: control
  characters, wildcards, punctuation and spaces in the host, accented names not written as
  `xn--`, IPv6 zones, the unspecified addresses, malformed or overlong names, an empty port,
  and an empty `?` or `#`. Round 1's findings 2 (rule 20's sentence too wide) and 3 (three
  surviving mutants) are fixed in #250, not filed.
- **State:** `main` is `2d0a132` plus this entry; its CI run was in progress when this was
  written. #230's worktree, branch and lane databases are removed. No migration. The mutation
  harness holds 1561. **In flight:** #128, lane 1, Claude Opus 5.5, PR #250: taking `main` in
  and fixing the two findings. It owns `config.py`, `test_settings_errors.py` and
  `test_release_artifacts.py`. Lane 2 is free.
- **Waiting on the owner:** the merge of #250, once a short round 2 is GO. Proposed, not
  filed: httpx rewriting `.` and `..` in an issuer's path, so the document fetched is not
  under the path written; whether a database host should be trimmed of ASCII whitespace as
  other settings are; the launcher holding #215's text-exit limit; why
  `test_a_stopped_run_has_been_waited_for_when_run_returns` can fail beside other mutation
  runs (seen twice, cause unconfirmed, probably load); `ingress.normalize_origin` trimming a
  request's `Origin` of any whitespace; a drive of a signal to the harness's whole group; the
  dirty-tree refusal naming a leftover `mutation-backup-*`; and `_child_env` moving to
  `tests/child_database.py`.
- **Next:** round 2 on #250, on its new commits only. 16 issues are open in M0, #128
  included. The settings group goes one at a time after it, since it shares `config.py`:
  #228, #130 with #253, #131, #133, #163–#166, #247 (needs a readiness comment: how an
  operator names a CA), #252 (needs one: the shared grammar's rule or the issuer's alone).
  Beside it, one at a time: #241 (documentation) or #234 (tests; never beside #146, #198 or
  #202). #248 and #254 share `test_settings_errors.py` with the settings group, so each goes
  with one of them or alone.

## 2026-12-17 — Claude (Opus 5.5), worker, lane 2 — #230: PR #251 open, green, Codex clean
- **Merged:** `2d0a132` at head `4bc3b73`, on the owner's word. The `test_settings_errors.py`
  sibling is **#254**. The lines below are the worker's as written, before the merge.
- **Done:** PR #251 (closes #230) at head `4bc3b73`. New `backend/tests/keeper.py`: `KEEPER` and `supervised` moved out of `test_outside_logging.py`; the keeper takes a stdin descriptor and descriptors to keep; `serving` and `without_a_terminal` added. The five real-server tests (`test_access_logging.py` ×2, `test_library_records.py`, `test_kept_exceptions.py`'s two helpers, `test_outside_logging.py`'s) use `serving`; `test_uvicorn_environment.py`'s `_run` uses `supervised`; `test_recovery_stdin.py`'s no-terminal run uses `without_a_terminal`. #222's drive also holds a served server and a no-terminal command, and asserts no descendant of the runner survives. `STARTS_UNWAITED` plus an AST scan of `tests/` holds the sweep's list. The procedure document's #93 paragraph and counts row, and `AGENTS.md`'s Layout `tests/` line, are updated.
- **Decisions:** the recovery prompt's test moves under the keeper although its command ends on its own (deliberate call 1), so the rule keeps one exception. `serving` yields at once, and each test keeps its own readiness wait.
- **State:** CI green at `4bc3b73`; Codex connector one pass, no findings, at the current head; Greptile silent. Mutation harness at 1561 cases (+4 `orphan230-`); `-k orphan2` 9/9 killed. Reproduction before and after for every server-starting test is in the PR body. Lane databases `serialbox_test_230` and `_p1`–`_p5` are dropped. No migration. Worktree is clean; `.env` in it is a gitignored copy.
- **Waiting on the owner:** the merge of #251 and its deliberate calls. Not filed: the `test_settings_errors.py` sibling (`_start`, `PROCESSES["api"]`, held by #128's lane), and a way to keep a plain `subprocess.run` that a mutant makes serve from outliving the runner.
- **Next:** if #128 merges first, #251 takes `main` in with a merge commit and recounts the harness by counting its cases (both add cases and change the counts row in `.agents/testing-and-review.md`).

## 2026-12-17 — Claude (Fable 5.2), orchestrator — #244 merged as 97a517f; #128 in flight in lane 1
- **Done:** PR #249 (#244) merged as `97a517f` on the owner's word, which approved its
  Deliberate calls. Its entry is below. No briefed round was owed.
  - Orchestrator's checks of #249 at `1fdd01f`: `app/launch.py` is `main`'s apart from its
    docstrings; a launcher that refuses every `ValueError` fails five of the new tests while
    the 30 `one_worker` tests already on `main` stay green; and the real command, as a
    process, ends in logging's own error for a bad logging configuration and in the count's
    refusal, quoting nothing, when the count is unreadable too. The harness cases (3 of 3
    `one244-`, 9 of 9 `one216-`) and the full backend suite are the worker's runs.
- **Decisions:** (the owner's) #128 and #244 ran side by side, both by Claude Opus 5.5.
- **State:** `main` is `97a517f` plus this entry; its CI run was in progress when this was
  written. #244's worktree, branch and lane database are removed. No migration. The mutation
  harness holds 1557. **In flight:** #128, lane 1, Claude Opus 5.5, branch
  `128-oidc-issuer-host-grammar`, no PR yet. It owns `config.py`'s `OIDC_ISSUER` validator and
  its tests, must take `main` in with a merge commit, and recounts the harness. Lane 2 is
  free.
- **Waiting on the owner:** nothing to merge. #128 will refuse issuer values accepted today,
  measured on `b3055ef`: a wildcard host, punctuation such as `!` in a host, a label over 63
  characters, the unspecified addresses (`0.0.0.0`, `[::]`), accented names not written as
  `xn--`, IPv6 zones and a space in the host. The owner approves those narrowings, or not, at
  its merge. Proposed, not filed: whether a database host should be trimmed of ASCII
  whitespace as other settings are; the launcher holding #215's text-exit limit; why
  `test_a_stopped_run_has_been_waited_for_when_run_returns` can fail beside other mutation
  runs (seen twice, cause unconfirmed, probably load); `ingress.normalize_origin` trimming a
  request's `Origin` of any whitespace; a drive of a signal to the harness's whole group; the
  dirty-tree refusal naming a leftover `mutation-backup-*`; and `_child_env` moving to
  `tests/child_database.py`.
- **Next:** #128's PR owes a briefed round (GPT-6.1 Sol). 14 issues are open in M0, #128
  included. The settings group goes one at a time after it, since it shares `config.py`:
  #228, #130, #131, #133, #163–#166, #247 (needs a readiness comment: how an operator names a
  CA). Beside it, one at a time: #230 (test files), #241 (documentation) or #234 (tests;
  never beside #146, #198 or #202). #248 shares `test_settings_errors.py` with the settings
  group, so it goes with one of them or alone.

## 2026-12-17 — Claude (Opus 5.5), worker, lane 2 — #244: PR #249 open, green, Codex clean
- **Merged:** `97a517f` at head `1fdd01f`, on the owner's word. The lines below are the
  worker's as written, before the merge.
- **Done:** PR #249 (#244) at `1fdd01f`. `tests/test_uvicorn_environment.py` gains `test_one_worker_leaves_another_startup_error_alone` (5 rows) and `test_one_worker_refuses_an_unreadable_count_beside_another_error` (3 rows), over a real `--log-config` file holding `{"version": 2}`. `mutation_test.py` gains `one244-every-valueerror-refused`, `one244-source-unchecked` and `one244-unreadable-unchecked`, all RED; `-k one216-` is still 9/9 RED. Rule 20 and `app/launch.py`'s docstrings now say the count is judged after `Config` has set up logging and loaded any `--env-file`, and before a socket, an import or a process; under `--reload` they say one *serving* process. They also say any other `ValueError` propagates. The counts row in `.agents/testing-and-review.md` goes from 1554 to 1557. The launcher's behaviour is unchanged.
- **Decisions:** the tests pin uvicorn's order: logging is set up before an `--env-file` is loaded, so with a bad logging configuration, an unreadable count held only in that file is never read. This is listed under Deliberate calls. No process-level test of the propagating error, because uvicorn's traceback printing comes before `app.main` and is rule 20's known limit.
- **State:** CI all green at `1fdd01f`. The Codex connector reviewed `1fdd01f` and found nothing; no re-review was asked, since the head never moved. Greptile posted nothing (probably its quota). Backend suite locally: 11750 passed, 4 skipped, 1 xfailed. Only the `one244-` and `one216-` labels were run, not the full harness. No migration. Lane database `serialbox_test_244` dropped; the worktree is still there.
- **Waiting on the owner:** merging #249.
- **Next:** if #128 merges first, merge `main` into this branch and recount the harness row (both add cases), or the other way round. #230 shares `test_uvicorn_environment.py` and can start once #249 merges.

## 2026-12-17 — Claude (Fable 5.2), orchestrator — #132 merged as 374c342, Gemini 4 Neon's second trial; #247 and #248 filed; both lanes free
- **Done:** PR #246 (#132) merged as `374c342` on the owner's word, after a briefed GO at its
  head. Its entry is below. Filed on the owner's word: **#247** (the other `PG*` variables
  asyncpg reads: some print their value in `migrate`, some change an accepted URL) and **#248**
  (round 2's P3: a test matrix that fails falsely when the configured database's name is
  unusual).
  - Orchestrator's checks of #246: 23 URL shapes at `39fce09`, which found that a `#` in the
    database name made the state store drop `ssl` (fixed in `fe379a6`); then 12,000 generated
    database names at `fe379a6`, the two readers agreeing on each. The mutants, the base
    control (191 red, 100 green), the TLS connections and the wider comparison are the
    reviewer's.
- **Decisions:** (the owner's) `DATABASE_URL` takes `ssl` and `target_session_attrs` only,
  names one host, and needs one: restrictions for now, accepted knowing that
  `prepared_statement_cache_size` and `command_timeout` worked in local mode. Hard issues go to
  GPT-6.3 Astra by default. Gemini 4 Neon is a reserve for late in the week, with no seat
  (`.agents/orchestration.md` → "Roster").
- **State:** `main` is `374c342` plus this entry; its CI run was in progress when this was
  written. Both lanes are free: worktrees, branches and lane databases removed. No migration.
  The mutation harness holds 1554.
- **Waiting on the owner:** proposed, not filed: whether a database host should be trimmed of
  ASCII whitespace as other settings are; the launcher holding #215's text-exit limit; why
  `test_a_stopped_run_has_been_waited_for_when_run_returns` can fail beside other mutation
  runs (seen twice, cause unconfirmed, probably load); `ingress.normalize_origin` trimming a
  request's `Origin` of any whitespace; a drive of a signal to the harness's whole group; the
  dirty-tree refusal naming a leftover `mutation-backup-*`; and `_child_env` moving to
  `tests/child_database.py`.
- **Next:** 15 issues are open in M0. The settings group goes one at a time, since it shares
  `config.py`: #228, #128, #130, #131, #133, #163–#166, #247 (needs a readiness comment: how
  an operator names a CA). Beside it, one at a time: #244 (small; the launcher's tests), #230
  (test files; shares `test_uvicorn_environment.py` with #244), #241 (documentation) or #234
  (tests; never beside #146, #198 or #202). #248 shares `test_settings_errors.py` with the
  settings group, so it goes with one of them or alone.
