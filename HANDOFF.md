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

## 2026-12-14 — Claude (Fable 5.2), orchestrator — #177 merged, written by GPT-6.3 Astra and reviewed by Opus 5.5; #234, #235 filed; both lanes free
- **Done:**
  - PR #233 (closes #177) merged as `ad349f6` at head `b7349f2`, on the owner's word. The worker's entry is below. The seats were a one-off, the owner's experiment: GPT-6.3 Astra (Codex, high effort) implemented, and Claude Opus 5.5 ran the briefed round because the roster's reviewer is from the author's family. The roster in `.agents/orchestration.md` is unchanged.
  - Briefed round 1 (Opus 5.5): **GO at `b7349f2`, three P3s**, none blocking, answered by the author on the PR with no push. The reviewer's measurements: the negative control on `5bd6651` (11 red, 4 green, each red on the named defect), 761 passed in the three test files, the race tests 5 runs of 5, all 11 `ending177-` mutants RED, the harness at 1422, and two mutants of its own that survived (`skip_locked=True` in the resolver; `request=None` in `_record_unread_ending`).
  - Orchestrator's checks at `b7349f2`: 358 passed in `tests/test_mcp_oauth_tenancy.py` and `tests/test_mcp_oauth_unreadable.py`; one mutant of its own survived 513 tests (`_purge_mcp_grants` passing every grant id to `_attributions`); the diff and commit scanned for names, paths and domains. CI green (ten checks), the Codex connector's one pass found nothing (the author's family, so not the outside read), Greptile silent (quota). Not repeated by anyone but the worker: its full backend run, the frontend runs, the 12 re-anchored older mutants.
  - Filed on the owner's word: **#234** (three properties of the tenant hold no test holds: a tenant delete already under way when the resolver locks, which tenants are locked, the client address on the proxy's unreadable ending) and **#235** (`rebind-oidc`'s catch is too wide: an unreachable database or a bug prints "Check the stored sign-in state"; `briefed-review`).
  - `.agents/testing-and-review.md`'s counts row now says 1422 and names the `ending177-` cases: PR #233 left it at 1411 and no review caught it.
- **Decisions:** (the owner's, at merge) an unreadable record whose stored tenant no longer exists ends with neither field from the stored pair, as on `main` before: the pair is used whole or not at all.
- **State:** `main` is `ad349f6` plus this entry; its CI run was in progress when this was written. Both lanes are free: worktrees, branches (local and remote) and `serialbox_test_177` removed, nothing left running, no `mutation-backup-*` in the temp directory. The dev database is unchanged (`audit_log`'s file last modified 2026-12-10 06:46 UTC). No migration.
- **Waiting on the owner:** nothing in flight. Whether GPT-6.3 Astra takes a seat in the roster is the owner's call; one issue is the whole record so far (a clean first PR, no round 2; it ended its first run without the brief's final report and had to be woken by its own PR watch). Still proposed and not filed, from the entry before: `ingress.normalize_origin` trimming a request's `Origin`; a drive of a signal to the mutation harness's whole group; the dirty-tree refusal naming a leftover `mutation-backup-*`; moving `_child_env` to `tests/child_database.py`.
- **Next:** #234 (tests only; the `ending177-` cases' files) and #235 (`briefed-review`; `recovery.py`), neither beside #146, #198 or #202, which share the grant-ending files. #217 (`briefed-review`; may touch `config.py`), then #216. The settings-grammar group, one at a time since they share `config.py`: #228, #128–#133, #163–#166. #230 (four test files). #202 (`briefed-review`; `test_sign_in_changes.py`).

## 2026-12-14 — GPT-6.3 Astra (OpenAI) — #177 grant-ending attribution
- **Done:** PR #233 at `b7349f2` implements the shared resolver, tenant hold through insert, unreadable proxy ending and recovery refusal. Updated rule 17 and the schema specification. Added 15 regression cases and 11 mutation cases. Answered the briefed review and updated its coverage record.
  - **Merged:** `ad349f6` at head `b7349f2`, on the owner's word. The Codex connector's one pass found nothing; Greptile silent (quota); briefed round 1 (Claude Opus 5.5) GO at `b7349f2` with three P3s. Follow-ups filed: #234 (findings 1 and 2 and the orchestrator's lock-scope gap), #235 (finding 3).
- **Decisions:** A readable record naming a missing tenant keeps its client and records `tenant=unknown`. As on `main`, an unreadable record whose stored tenant is missing supplies neither field from the stored pair.
- **State:** All 10 CI checks green. All 23 selected mutants killed. Codex clean at `b7349f2`, Greptile silent, Claude Opus 5.5 GO at `b7349f2`. Three P3s reproduced. Eight temporary probes passed at head and caught both review mutants. No migration. Branch clean and unchanged.
- **Waiting on the owner:** Merge decision, confirmation of the stored-pair behavior and filing the three proposed follow-ups.
- **Next:** Orchestrator verification and owner decision. No further push requested.

## 2026-12-14 — Claude (Fable 5.2), orchestrator — #227 and #229 merged; #216, #217 and #177 decided; both lanes free
- **Done:**
  - PR #231 (closes #227) merged as `258d0a2` at head `c32bdc0`, on the owner's word. `backend/app/config.py`: `AUTH_MODE`, `OIDC_ISSUER` and `MCP_OAUTH_SIGNING_KEY` trim `_ASCII_SPACE`; `split_csv` trims it from each entry for every caller; `_space_at_an_edge` lets `OIDC_ISSUER` and each `ALLOWED_ORIGINS` and `MCP_OAUTH_ALLOWED_REDIRECT_URIS` entry refuse any other space at an edge, in its existing sentence and by position. Rule 20 ("A startup refusal") gains a sentence. 516 tests in `backend/tests/test_settings_errors.py`; one floor in `test_ingress.py` moved from `> 10` to `>= 10`. 7 `ascii227-` cases, four older cases re-anchored.
  - PR #232 (closes #229) merged as `d052284` at head `9f94dbf`. Tooling only. `backend/mutation_test.py`: `stoppable(main)` is the entry point (SIGINT, SIGTERM and SIGHUP raise `Stopped`, each `finally` runs, the harness ends by the signal); each run starts under `RUN_KEEPER`, which kills the run's group and reaps pytest when its pipe closes; `MUTANT_GUARD` writes the backup back when its pipe closes, so a SIGKILL is held too. 19 `term229-` cases, five `mut87-` cases and `mut78-each-options-unused` re-anchored; `test_hangs` ends after a minute. `.agents/testing-and-review.md` gains "Stopping the harness". The harness holds 1411.
  - Orchestrator's checks. #231 at `c32bdc0`: a direct probe (a leading U+00A0 refused for `AUTH_MODE`, `ALLOWED_ORIGINS` and `MCP_OAUTH_ALLOWED_REDIRECT_URIS`, nothing quoted; ASCII padding read), 6152 passed in the settings and ingress files, 7 mutants killed. #232 at `4e72c7f`: 50 passed and 4 skipped in `tests/test_mutation_verdict.py`, 19 `term229-` mutants killed, and the real harness signalled while a mutant was applied (SIGTERM: file restored at exit, nothing left, the stop line; SIGKILL: the same without the line). `9f94dbf` is `main` merged in: the two code files' diffs against `main` identical to the checked ones, the doc differing only in the two lines the merge forced (the worker's 1411 and 58 passed at that head not repeated). Not repeated by the orchestrator: the re-anchored `mut87-` and `mut78-` cases, SIGINT and SIGHUP against the real harness, the `OIDC_ISSUER` and signing-key probes. Both: CI green, the Codex connector's one pass found nothing, Greptile silent (quota).
  - Decisions recorded on the issues, on the owner's word: **#217** refuses an unsupported `UVICORN_*` setting at start (where the refusal lives is the PR's call); **#216** refuses more than one worker at start, and now depends on #217. The `owner` label is off both. **#177** got its readiness comment: it still describes `main`, and its Scope grows by #169's `stored_attribution_of` path in `backend/app/auth/mcp_oauth.py` and `tests/test_mcp_oauth_unreadable.py`.
- **Decisions:** (approved by the owner at merge) `split_csv` changes for every caller, the ingress's reads of `ALLOWED_HOSTS` and `TRUSTED_PROXIES` included, so the validator and every reader stay on one function; an existing `.env` with a Unicode space beside an issuer, a signing key or a list entry is now refused at start. For #229: a handler plus a lifeline for each half rather than mutating a copy; a later start still refuses a dirty tree rather than restoring, and the doc says what to do when the guard died with the harness.
- **State:** `main` is `d052284` plus this entry; its CI run was in progress when this was written. Both lanes are free: worktrees, branches and databases removed, nothing left running, no `mutation-backup-*` in the temp directory. The dev database is unchanged (`audit_log`'s file last modified 2026-12-10 06:46 UTC). No migration. #133's scope is narrower: `split_csv` now equals its two helpers on every input, so only the by-name call sites and their test remain.
- **Waiting on the owner:** nothing in flight. Proposed by the workers, not filed: `ingress.normalize_origin` trims a request's `Origin` of any whitespace where FastMCP's guard compares it raw (P3 at most); a drive of a signal to the mutation harness's whole group (needs an exception to the #93 rule); the dirty-tree refusal naming a leftover `mutation-backup-*`; moving `_child_env` to `tests/child_database.py`.
- **Next:** #177 (ready; `briefed-review`; never beside #146, #198 or #202). #217 (`briefed-review`; may touch `config.py`), then #216. The settings-grammar group, one at a time since they share `config.py`: #228, #128–#133, #163–#166. #230 (four test files; it can take `RUN_KEEPER`'s pattern or `_supervised`'s, and whether they share a module is its call). #202 (`briefed-review`; `test_sign_in_changes.py`).

## 2026-12-13 — Claude (Fable 5.2), orchestrator — #221 and #222 merged; #227–#230 filed; both lanes free
- **Done:**
  - PR #225 (closes #221) merged as `78e1899` at head `714a2fa`, on the owner's word. `_validate_web_port` and `_validate_postgres_port` in `backend/app/config.py` trim `_ASCII_SPACE` (the constant `days_written` uses) and send everything else to `is_port`'s existing sentence; rule 22 gains a sentence. 98 tests in `backend/tests/test_settings_errors.py` (42 spellings × both settings, absent defaults, six `.env` lines quoted and unquoted). 3 `ascii221-` cases; `port127-postgres-port-unchecked` re-anchored.
  - PR #226 (closes #222) merged as `9e400f8` at head `837f7f5`. Tests and harness only. `backend/tests/test_outside_logging.py`: each uvicorn supervisor runs under a keeper (`KEEPER`, `_supervised`) that leads its group and holds the read end of a pipe only the runner writes; when the runner goes, however it goes, the keeper kills its own group. `_at_once` (daemon threads) replaces the thread pool; three drives end a real runner by SIGTERM, by SIGINT and at the harness's limit. 5 `orphan222-` cases. `.agents/testing-and-review.md`: the #93 rule (a test never starts a process in a session of its own) names `_supervised` as its one exception. The harness holds 1385.
  - Orchestrator's checks: #225 at `714a2fa`, a direct probe (U+00A0 and U+3000 beside a port refused for both settings, ASCII space and tab read, U+00A0 alone refused), 987 passed in the settings file, 3 mutants killed. #226 at `7861a9c`, 93 passed on macOS with nothing skipped, 5 mutants killed, no uvicorn left; every signalling line in the diff targets a group the test started. `837f7f5` is `main` merged in: the two code files' diffs against `main` identical to the checked ones, the counts row the only other change (the worker's 1385 and 5 mutants at that head not repeated). Both: CI green, the Codex connector's one pass found nothing, Greptile silent (quota).
  - Filed on the owner's word, all M0, none re-measured by the orchestrator: **#227** (`AUTH_MODE`, `OIDC_ISSUER`, `MCP_OAUTH_SIGNING_KEY`, `ALLOWED_ORIGINS` and `MCP_OAUTH_ALLOWED_REDIRECT_URIS` still trim Unicode space; the last two store the character), **#228** (a blank `POSTGRES_PORT` and an ASCII-padded port mean different things to Compose and the API), **#229** (the mutation harness ended by SIGTERM leaves its mutant applied; by reading), **#230** (other tests that start a real server stop it only in a `finally`; by reading).
- **Decisions:** (approved by the owner at merge) a `WEB_PORT` of only Unicode space is refused, not blank, since Compose refuses it wherever it reaches the validator; ASCII padding around a port is still read. For #222: the pipe lifeline over a SIGTERM handler and registry, because the harness's SIGKILL runs no handler.
- **State:** `main` is `9e400f8` plus this entry. Both lanes are free: worktrees, branches and databases removed. The dev database is unchanged (`audit_log`'s file last modified 2026-12-10 06:46 UTC). No migration. Backend part 3 gained about 21 s from #222's drives (6m54s of its 15-minute cap).
- **Waiting on the owner:** nothing in flight. #216, #217 and #177 each need a decision before they can start. Not filed: moving `_child_env` to `tests/child_database.py`.
- **Next:** the settings-grammar group, one at a time since they share `config.py`: #227, #228, #128–#133, #163–#166. Beside it, on other files: #229 (`mutation_test.py`), #230 (four test files; after or with #229, not beside it if both move the keeper), #202 (briefed-review; `test_sign_in_changes.py`).

## 2026-12-13 — Claude (Fable 5.2), orchestrator — #215 and #214 merged; both lanes free
- **Done:**
  - PR #220 (closes #215) merged as `76bf955` at head `d442591`, on the owner's word. No executable line of `backend/app/log_hygiene.py` changed: rule 20, the module docstring and a comment now state a text `SystemExit` as a known limit (the interpreter in the one process, and `BaseProcess._bootstrap` in a child, write the code's text before any hook; no server path raises one). `backend/tests/test_outside_logging.py` pins it in the one process, a bare child and under `--workers 2` and `--reload`, with each initial worker shown to reach the exit by its own marker; `_text_exits` scans every module the API imports and refuses anything but no argument or one permitted literal, keywords included. 11 `exit215-` cases; the harness holds 1377.
  - PR #224 (closes #214) merged as `4d2fb3a` at head `32fb880`. Docs only: `.agents/testing-and-review.md` → CI gains "A cancelled run satisfies nothing" and "A cancelled release gate is never promoted". Measured on run 49088561017: a cancelled run leaves `Backend` and `Integration` cancelled, not skipped, and the PR `BLOCKED`, so `ci.yml` is unchanged.
  - #220's reviews (Codex, GPT-6.1 Sol): round 1 GO at `e589b6e` with four P3s (1–3 fixed at `945664f`, 4 is #222); round 2 GO at `945664f` with one P3 (the integer sentence was false past Python's digit limit, `10**5000`), fixed at `d442591` by naming `2**100` as the one large integer pinned. No third round, on the owner's word: the orchestrator checked `d442591` itself (the module's syntax tree identical to `main`'s and to `945664f`'s, 89 passed, both scan mutants killed, 1377 cases; the other `exit215-` and `spawn175-` mutants at that head are the worker's measurement).
- **Decisions:** (the owner's) the text exit is stated, not held; the reviewer's seven-line launcher, which would hold it in the one process, is an option on #217. `10**5000` is measured by the reviewer and deliberately not pinned or claimed.
- **State:** `main` is `4d2fb3a` plus this entry. Both lanes are free: worktrees, branches and databases removed. The dev database is unchanged (`audit_log`'s file last modified 2026-12-10 06:46 UTC). No migration. The #214 worker pushed two scratch branches and dispatched CI on them to show a failed and a timed-out leg; both are deleted, and their runs (49088883844, 49088886385) stay in the Actions history. A brief for work of that kind should forbid extra branches in so many words.
- **Waiting on the owner:** nothing in flight. #216, #217 and #177 each need a decision before they can start. Not filed: moving `_child_env` to `tests/child_database.py`.
- **Next:** #222 (now unblocked by #215; `test_outside_logging.py`, `mutation_test.py`); #221 with the settings-grammar group (#128–#133, #163–#166, which share `config.py`, one at a time); #202 (briefed-review; `test_sign_in_changes.py`).
