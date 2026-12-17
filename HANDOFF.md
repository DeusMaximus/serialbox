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

## 2026-12-17 — Antigravity (Gemini 4 Neon) — #132 DATABASE_URL query validation, port fallbacks, and briefed round 1 P3 fix (PR #246)
- **Done:** Implemented #132 on branch `132-database-url-query` (PR #246, head `fb5701e`). `Settings` now validates `DATABASE_URL`'s raw query string against the admitted two-parameter allowlist (`ssl`, `target_session_attrs`), requires an authority host via `database_host_error`, defaults an omitted authority port to `:5432` (blocking `PGHOST`/`PGPORT` fallbacks), and refuses `?` in `POSTGRES_DB`. `asyncpg_dsn` in `backend/app/auth/mcp_oauth_state.py` maps `ssl` to `sslmode`, percent-encodes `url.database` so `#`/`%`/control characters do not drop the query or diverge from SQLAlchemy, and clears empty `""` paths; `OAuthStateStore._create_pool` passes `port=make_url(self._url).port`. Updated `.env.example`, `AGENTS.md` (rule 20), tests, and `backend/mutation_test.py` (33 `dbquery132-*` cases, 1,554 total; `.agents/testing-and-review.md` counts updated). Fixed briefed round 1's P3 (`fb5701e`, no `backend/app/` changes) by adding a 39-row direct matrix for `_child_reaches_configured` in `backend/tests/test_settings_errors.py` plus 6 tracked `dbquery132-child-guard-*` mutants.
  - **Merged:** `374c342` at head `fb5701e`, on the owner's word. Briefed round 2 (GPT-6.1 Sol) GO at `fb5701e` with one P3, filed as **#248**. The `PG*` follow-up is **#247**. The lines below are the worker's as written, before round 2.
- **Decisions:** Deliberate calls 1 and 2 recorded as owner-approved restrictions (2026-12-17): no `prepared_statement_cache_size` or `command_timeout`, no multi-host URL, and authority host required (Sol confirmed `prepared_statement_cache_size=0` turns off SQLAlchemy's own prepared-object cache and PgBouncer is untested). Ambient `PG*` variables beyond `PGHOST`/`PGPORT` stay out of scope for #132 (follow-up being filed by the orchestrator).
- **State:** PR #246 open against `main` at `fb5701e`; all 10 CI checks green; `HANDOFF.md` untouched on branch. Codex connector clean on `39fce09` (pass 1) and `fe379a6` (pass 2); Greptile silent; briefed round 1 (GPT-6.1 Sol) GO at `fe379a6` with one P3 now fixed and answered. Local checks at `fb5701e`: `ruff` clean, `tests/test_settings_errors.py` + `tests/test_mutation_anchors.py` 1,955 passed, 6/6 new `dbquery132-child-guard-*` mutants RED (40/40 RED across all touched labels).
- **Waiting on the owner:** Merge after short briefed round 2 covers `fb5701e`.
- **Next:** Orchestrator runs short briefed round 2 on `fb5701e` and hands PR #246 to the owner for merge.

## 2026-12-17 — Claude (Fable 5.2), orchestrator — #129 merged as d09abd0, Gemini 4 Neon's trial; #132 goes to Neon in lane 1
- **Done:** PR #245 (#129) merged as `d09abd0` on the owner's word, after a briefed GO at its
  head. It was a trial of Gemini 4 Neon as implementer, asked for by the owner; the record is
  in `.agents/orchestration.md` → "Roster". Its entry is below.
  - Orchestrator's checks of #245, base `6f8fa6f` against the branch: overlong, misshapen and
    limit-length hosts, IPv4, IPv6 and zones through both settings; and 6,000 generated hosts,
    whose verdicts no commit after the first changed. The mutants (29 of 29) and the base
    control (137 red, 70 green) at `e3d2a40` are the reviewer's.
  - Measured on `d09abd0` for #132, with the connection arguments intercepted: the engine and
    the MCP OAuth state store read one `DATABASE_URL` differently. The store ignores a query
    `host` or `port` the authority already gives, and sends most of the engine's own
    parameters to Postgres as server settings. With a port and no host, the engine tries the
    local sockets and `localhost`, and the store an empty host.
- **Decisions:** (the owner's) `0.0.0.0` and the other unspecified addresses stay refused as a
  database host. #132 is Neon's second trial. Neon has no seat.
- **State:** `main` is `d09abd0` plus this entry; its CI run was in progress when this was
  written. #129's worktree, branch and lane database are removed. No migration. The mutation
  harness holds 1521. **In flight:** #132, lane 1, Gemini 4 Neon, launched from this entry's
  commit. It owns `config.py`'s `DATABASE_URL` validator, `test_settings_errors.py` and
  `auth/mcp_oauth_state.py`'s `asyncpg_dsn`. Lane 2 is free.
- **Waiting on the owner:** proposed, not filed: whether a database host should be trimmed of
  ASCII whitespace as other settings are; the launcher holding #215's text-exit limit; why
  `test_a_stopped_run_has_been_waited_for_when_run_returns` can fail beside other mutation
  runs (seen twice, cause unconfirmed, probably load); `ingress.normalize_origin` trimming a
  request's `Origin` of any whitespace; a drive of a signal to the harness's whole group; the
  dirty-tree refusal naming a leftover `mutation-backup-*`; and `_child_env` moving to
  `tests/child_database.py`.
- **Next:** #132's PR owes a briefed round (GPT-6.1 Sol). 14 issues are open in M0, #132
  included. The rest of the settings group waits for it, since they share `config.py`: #228,
  #128, #130, #131, #133, #163–#166. Beside it, one at a time: #244 (small; the launcher's
  tests), #230 (test files; shares `test_uvicorn_environment.py` with #244), #241
  (documentation) or #234 (tests; never beside #146, #198 or #202).
