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

## 2026-12-17 — Gemini 4 Neon (Google) — #129 judge POSTGRES_HOST and DATABASE_URL's host by the host grammar
- **Done:** PR #245 (closes #129), head `e3d2a40` (`50242a2`, `2893fcb`, `e3d2a40`).
  - Added `database_host_error` and `_ipv6_error` in `backend/app/hostnames.py` without changing `validate_host_pattern`, ingress, or the web image's startup script.
  - Wired `database_host_error` into `_database_host` and `_validate_database_url` in `backend/app/config.py`, capturing `(?P<host>...)` in `_DATABASE_URL_PORT` so bracketed non-IPv6 hosts and trailing text after `]` are refused, while preserving port-before-host precedence, queries directly after the authority, and the existing `POSTGRES_HOST` bracket and colon sentences and order. Every refusal names the specific rule broken, quotes nothing, and points at `.env`.
  - Documented the host rule on `POSTGRES_HOST` and `DATABASE_URL` in `.env.example` (`release.env.example` unchanged per `LEFT_OUT_OF_THE_RELEASE_TEMPLATE`).
  - Added 207 `#129` tests (including round 1's P3-1 targeted rule assertions and P3-2 regressions for a query directly after the authority and port-before-host precedence), plus `STARTUP_REFUSALS`, `MISPLACED`, `WHOLE_PROCESS`, and `ASSEMBLING` rows in `backend/tests/test_settings_errors.py`, tightened `test_postgres_host_brackets_hold_an_ipv6_address_alone` to assert the exact bracket sentence, and removed `/var/run/postgresql` from `test_postgres_host_keeps_what_it_accepted`.
  - Added 26 `dbhost129-` cases and re-anchored `host110-api-postgres-brackets-unchecked` and `port127-database-url-brackets-misread` in `backend/mutation_test.py`; updated the harness count to 1521 in `.agents/testing-and-review.md`.
  - Briefed round 1 (GPT-6.1 Sol) was GO at `50242a2` with two P3s; both fixed in `2893fcb`, unused `is_database_host` removed in `e3d2a40`.
  - **Merged:** `d09abd0` at head `e3d2a40`, on the owner's word. The Codex connector's one pass (`50242a2`) found nothing; Greptile silent. Briefed round 2 (GPT-6.1 Sol) GO at `e3d2a40` with no finding. No follow-up filed. The lines below are the worker's as written, before round 2.
- **Decisions:** Unix socket paths starting with `/` are refused (confirmed `URL.create(..., host="/var/run/postgresql")` renders `@/var/run/postgresql:5432/x`, which `make_url` parses as `host=None, port=None, database="var/run/postgresql:5432/x"`; `%2F` is not decoded by SQLAlchemy; packaged Compose runs over TCP). Unspecified addresses (`0.0.0.0`, `::`, `::%eth0`, `::ffff:0.0.0.0`) are refused as a deliberate portability policy confirmed by the owner. IPv4 with a trailing dot (`127.0.0.1.`) and blank `POSTGRES_HOST` (`""`) are refused. IPv6 zones stay accepted, bounded to ASCII `[A-Za-z0-9._-]+` up to 63 chars. `DATABASE_URL` with no authority host (`///x`, `?host=...`) stays accepted for #132.
- **State:** All 10 CI checks green at `e3d2a40`. Mutation harness at `e3d2a40`: 29/29 RED (`26 dbhost129-`, `host110-api-postgres-brackets-unchecked`, `host110-api-postgres-stray-bracket`, `port127-database-url-brackets-misread`), and `test_mutation_anchors.py` green across all 1,521 cases. Affected five-file suite at `2893fcb`: `6564 passed`; full backend suite at `50242a2`: `11445 passed, 4 skipped, 1 xfailed`; negative control on `6f8fa6f`: `137 red / 70 green`. No migration. Lane 1 DB `serialbox_test_129` still present in case round 2 needs a fix.
- **Waiting on the owner:** Briefed round 2 on `e3d2a40` and merge of PR #245.
- **Next:** Briefed round 2 on PR #245 at `e3d2a40`, then merge and lane cleanup (`serialbox_test_129` and worktree removal).

## 2026-12-15 — Claude (Fable 5.2), orchestrator — #237, #217, #240 and #216 merged; #240, #241 and #244 filed; both lanes free
- **Done:** four PRs merged on the owner's word, each after a briefed GO at its head: #238
  (#237, `3e76824`), #239 (#217, `cd0d364`), #242 (#240, `2db02c3`) and #243 (#216,
  `4780577`). Their entries are below or archived.
  - **#243's briefed round 1** (GPT-6.1 Sol): GO at `f1635d9` with two P3s, filed together as
    **#244** (no test holds that another `ValueError` from `Config` propagates; rule 20 and
    the launcher's docstring overstate where the count is judged). Two places added by
    comment to #230's sweep.
  - Orchestrator's checks of #243, as processes, `89a1a98` against `f1635d9`: `--workers 2`
    with a refused setting (base: still up at 35 seconds with 14 records; head: one refusal,
    exit 1), `--workers 2` and `WEB_CONCURRENCY=2` alone, an unreadable `WEB_CONCURRENCY`
    (base quotes it, head does not), and the image's arguments and `--reload --workers 2`,
    both unchanged. The mutants and the base control (30 red, 3 green) are the reviewer's.
- **Decisions:** (the owner's) P3s on #242 were fixed in the PR, those on #243 filed. A piped
  recovery password is UTF-8 whatever the locale.
- **State:** `main` is `4780577` plus this entry; its CI run was in progress when this was
  written. Both lanes are free: worktrees, branches and lane databases removed, no test
  process or `mutation-backup-*` left. The dev database is unchanged (`audit_log`'s file last
  modified 2026-12-10 06:46 UTC). No migration. The mutation harness holds 1495.
- **Waiting on the owner:** nothing in flight. Proposed, not filed: the launcher holding
  #215's text-exit limit; why
  `test_a_stopped_run_has_been_waited_for_when_run_returns` can fail beside other mutation
  runs (seen twice, cause unconfirmed, probably load); and from earlier sessions,
  `ingress.normalize_origin` trimming a request's `Origin` of any whitespace, a drive of a
  signal to the harness's whole group, the dirty-tree refusal naming a leftover
  `mutation-backup-*`, and `_child_env` moving to `tests/child_database.py`.
- **Next:** 15 issues are open in M0. The settings group goes one at a time, since it shares
  `config.py`: #228, #128–#133, #163–#166. Beside it, one at a time: #244 (small; the
  launcher's tests), #230 (test files; shares `test_uvicorn_environment.py` with #244),
  #241 (documentation) or #234 (tests; never beside #146, #198 or #202).

## 2026-12-15 — Claude (Opus 5.5) — #216 the API's command runs one worker
- **Done:** PR #243 (closes #216). `backend/app/launch.py` swaps uvicorn's `Config` for a
  wrapper while uvicorn's command line runs. It refuses, before any bind, import or process,
  more than one worker (from `--workers` or `WEB_CONCURRENCY`, the environment's or an
  `--env-file`'s) and a `WEB_CONCURRENCY` that `int()` cannot read. The refusal is the
  server's sentence, never quotes the count and exits 1. 33 new tests, 9 `one216-` mutants.
  - CI's part 4 failed at `499c361`: `test_deployment_hygiene.py`'s worker-count test left
    uvicorn's handlers on a closed `capsys` stream. Fixed in both directions in `3f14900`.
  - **Merged:** `4780577` at head `f1635d9`, on the owner's word. The Codex connector's one
    pass (`499c361`) found nothing; Greptile silent; the briefed round is in the entry above.
- **Decisions:** the refusal lives in `Config`, not in a click callback or `app.main`. A
  direct `uvicorn app.main:app` is declared a known limit, pinned by a test. `--reload` with
  a count is not refused. A count is judged by uvicorn's `int()`. The `SPAWNED` `[workers]`
  rows still start `-m uvicorn`, and `KEEPER` exits with its command's status.
- **State:** all ten CI checks green at `f1635d9`. Full backend suite 11,149 passed at
  `ee504e5`, before `main` was taken in; e2e 25 passed; packaged stack checked and removed.
- **Waiting on the owner:** nothing for #216.
- **Next:** #244.

## 2026-12-15 — Claude (Opus 5.5) — #240 recovery input and output encoding
- **Done:** PR #242 (closes #240).
  - `--password-stdin` reads its first line as bytes and takes it as UTF-8; a line that is
    not is refused in a fixed sentence, exit 1, nothing written. The prompt refuses text it
    cannot read, at either prompt. Standard output escapes a character its encoding cannot
    hold. The OIDC next step is ASCII, so a committed rebind is reported on an ASCII stdout.
  - A stored-state failure after a commit says the commit once, first. A test holds that a
    released savepoint is no commit. Rule 20 gains "What the recovery command reads and
    prints". 73 new process cases, 12 `recovery240-` mutants; the harness holds 1486.
  - **Merged:** `2db02c3` at head `70a15d0`, on the owner's word. The Codex connector's one
    pass (`fae39fa`) found nothing; Greptile silent. Briefed round 1 (GPT-6.1 Sol) GO at
    `fae39fa` with two P3s, both fixed in the PR on the owner's word; round 2 GO at `70a15d0`
    with one P3, two wrong examples in rule 20's delivery limit, deleted on `main` in this
    entry's commit, on the owner's word. No follow-up filed.
  - Orchestrator's checks, base `b229a45` against `fae39fa`: an undecodable piped password,
    `list-principals` and an OIDC `rebind-oidc` on an ASCII stdout (base: exit 1, empty
    stdout, the binding cleared and three events written; head: the report, exit 0). At the
    head, the prompt through a pseudo-terminal. The 12 mutants and the base control (51 red,
    22 green) are the reviewer's measurements, not repeated.
- **Decisions:** (the owner's) a piped password is UTF-8 whatever the locale, so a Latin-1
  file a Latin-1 host accepted before is refused.
- **State:** all ten CI checks green at `70a15d0`. No migration. Lane 1 is free.
- **Waiting on the owner:** nothing for #240.
- **Next:** PR #243 (#216) takes `main` in, recounts the harness, then its briefed round.
