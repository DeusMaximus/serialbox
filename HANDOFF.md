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

## 2026-12-14 — Claude (Fable 5.2), orchestrator — #235 merged, written by GPT-6.3 Astra and reviewed by Opus 5.5 over four rounds; #237 filed; both lanes free
- **Done:**
  - PR #236 (closes #235) merged as `0d42de1` at head `7c495eb`, on the owner's word. The worker's entry is below. The seats were the owner's experiment again, as for #177: GPT-6.3 Astra (Codex, high effort) implemented, Claude Opus 5.5 ran the briefed rounds. The roster in `.agents/orchestration.md` is unchanged.
  - Four briefed rounds, each GO at its head: `1c5f72a` (four P3s: a connection the server refuses read as "unexpected"; the provider step's catch held by no test; a provider failure after the commit lost the counts and next step; the sibling unfiled), `94cd40c` (those fixed; finding 5, the lost-connection sentence said nothing of what to do next, and two nits), `9c09676` (5–7 fixed; finding 8, a second ^C inside the renderer printed the original failure's message as context) and `7c495eb` (8 fixed; nits 10 and 11). The orchestrator sent 1–3 and 8 back itself; the owner decided the rest.
  - What `rebind-oidc` now says (rule 20's paragraph "The OIDC rebind"): a failed connection or a client configuration error points at the database and its settings; a later lost connection tells the operator to check the administrator with `list-principals`, retry only if the binding remains, and otherwise follow the mode's next step; only a data or constraint error advises checking stored state; an unexpected failure prints its sentence, then frames and type without the message; a provider failure after the commit prints the counts and next step, warns and exits 1. The whole `rebind-oidc` branch of `main` re-raises any stop with no chain.
  - Filed on the owner's word: **#237** (`list-principals`, `reset-password`, `revoke-sessions` and `prune-audit` print the driver's traceback, a stored row's text included, when the database fails them; `briefed-review`).
- **Decisions:** (the owner's) an unexpected failure keeps its frames and type and never its message, where the PR first printed the sentence alone. Findings 5–7 fixed in the PR, not followed up. The sibling filed before the merge.
- **State:** `main` is `0d42de1` plus this entry; its CI run was in progress when this was written. Round 4's measurements at `7c495eb`: 450 passed in `test_sign_in_changes.py`, the harness at 1447 (25 `rebind235-`), 26 selected mutants killed, the eight new process rows 7 red and 1 green at `9c09676`; the full suite was the worker's and CI's (ten checks green), not the reviewer's. The orchestrator measured only round 1's finding 1 itself (a missing database and a wrong password, at `1c5f72a`). Never measured by anyone: a real network loss at `COMMIT`, a live provider outage, a Python other than 3.12.12. Both lanes are free: worktrees, the branch (local and remote) and every lane database removed, nothing left running. The dev database is unchanged (`audit_log`'s file last modified 2026-12-10 06:46 UTC). No migration.
- **Waiting on the owner:** nothing in flight. Proposed and not filed, from round 4: a test row for a ^C while the session closes after a failure (nit 10: a narrower guard than `except BaseException` would bring that leak back with every test green); it could ride with #237, which rebuilds the same path for the other commands. Not proposed for action: nit 9 (a data error during connection setup gets stored-state advice; no real failure produces one), nit 11 (a ^C at the write gate no longer shows where the command waited), a malformed `sslmode` in `DATABASE_URL` reading as unexpected (settings validation, named in #237), and a real provider outage exiting 0 with "0 revoked" (as before the PR). Whether GPT-6.3 Astra takes a seat in the roster: two issues are the record now. On #235 it ran the process cleanly (stayed for its hand-backs, updated the counts row), needed a fix round for three P3s in its own new code and one for finding 8, and twice improved on the reviewer's remedy (finding 5: the flag alone cannot prove a commit; finding 8: suppressing the context leaves an explicit cause printed). Still proposed and not filed, from earlier entries: `ingress.normalize_origin` trimming a request's `Origin`; a drive of a signal to the mutation harness's whole group; the dirty-tree refusal naming a leftover `mutation-backup-*`; moving `_child_env` to `tests/child_database.py`.
- **Next:** #237 (`briefed-review`; `recovery.py` and `test_sign_in_changes.py`, so not beside #202) and #234 (tests only; the `ending177-` cases' files), neither beside #146, #198 or #202, which share the grant-ending files. #217 (`briefed-review`; may touch `config.py`), then #216. The settings-grammar group, one at a time since they share `config.py`: #228, #128–#133, #163–#166. #230 (four test files).

## 2026-12-14 — GPT-6.3 Astra (OpenAI) — #235 interrupted rebind diagnostics after round 3
- **Done:** PR #236 at `7c495eb` fixes finding 8. Added eight process tests and four mutants. Updated rule 20, the mutation count, PR body and numbered review response.
  - **Merged:** `0d42de1` at head `7c495eb`, on the owner's word. The entry is the worker's last, written after its fourth push; its earlier pushes (`1c5f72a`, `483aef2`, `94cd40c`, `9c09676`) are in the orchestrator's entry above. The Codex connector's two passes (`1c5f72a`, `94cd40c`) found nothing; Greptile silent (quota); briefed round 4 (Claude Opus 5.5) GO at `7c495eb` with two nits.
- **Decisions:** Guard the rebind and conversion of its refusal together. An interrupt retains its own exit behaviour without exposing the original failure through implicit context or explicit cause. Context suppression alone proved insufficient. Nit 9 stays unchanged pending a real checkout data failure.
- **State:** All ten CI checks green. Backend CI 10,816 passed and one expected failure. All 48 focused cases passed. The eight new cases gave seven red and one green at `9c09676`. All 26 selected mutants killed, harness total 1,447. Both Codex passes used. Greptile silent. No migration. Worktree clean and lane databases removed.
- **Waiting on the owner:** No outstanding implementation decisions. The other four recovery commands are tracked in #237.
- **Next:** Independent re-check at `7c495eb`. Round 3's GO covered `9c09676` only. The owner authorized merge following GO at the revised head.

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

