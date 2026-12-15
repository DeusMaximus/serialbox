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

## 2026-12-15 — Claude (Opus 5.5) — #217: round 2 GO; PR #239 waits on the owner's merge
- **Done:** PR #239 (#217): briefed round 2 (Codex GPT-6.1 Sol) is GO with no finding at
  `8e00911`, all 10 CI checks green. No push after it. PR body updated: the opening line
  names round 2; the Coverage record gains Sol's real-`uv` runs of the launch
  configuration's starter, the old-starter negative control, both supervisor shapes
  through `-m app.launch`, the classifier's edit and deletion fixtures and the recount
  (1474 vs `main`'s 1454). Short reply posted:
  https://github.com/DeusMaximus/serialbox/pull/239#issuecomment-7730105702
  - **Merged:** `cd0d364` at head `8e00911`, on the owner's word. The API image's command is
    now `python -m app.launch` (`backend/app/launch.py`), which refuses every `UVICORN_*`
    variable before uvicorn reads one; the development, Playwright, first-claim and
    `.claude/launch.json` starters run it too. The Codex connector's one pass (`866af9d`)
    found nothing; Greptile silent; briefed round 1 (GPT-6.1 Sol) GO at `866af9d` with one
    P3 (`.claude/launch.json` bypassed the launcher), fixed in the PR on the owner's word;
    round 2 GO at `8e00911`. No follow-up filed. #216 is unblocked.
- **Decisions:** none new. Round 1's stand: the launch config routes to Backend in
  `ci_changes.py` (Deliberate call 9); Sol's two probes are permanent tests; rule 20
  claims only uvicorn's options, with `_UVICORN_COMPLETE` and `PYTHONWARNINGS` as limits.
- **State:** head `8e00911` (merge of `main` at `cd7c487` is `4e84633`). Backend suite
  11,116 passed locally; mutation `env217-` 18/18 and `ci-claude-launch` 2/2 RED (Sol
  replayed both). Two coverage limits are recorded in the PR, not fixed: no permanent
  test runs `uv`'s own resolution of the starter's prefix, or the launcher under a
  supervisor (`test_outside_logging`'s `--reload`/`--workers 2` rows start `-m uvicorn`).
  No lane database, container or image left.
- **Waiting on the owner:** the merge of #239.
- **Next:** proposals, not filed: hold #215's text-exit limit in the launcher
  (Deliberate call 6); optionally run the supervisor rows through `-m app.launch`.
  #216 owns the dev worker count; #240 and #241 own `app/auth/recovery.py`.

## 2026-12-15 — GPT-6.3 Astra (OpenAI) — #237 recovery command failures

- **Done:** PR #238 at `2f8ea19` shares database failure handling and interrupt protection across all five recovery commands. Added 50 regression cases and seven mutants, updated five existing mutants and rule 20. Updated the recovery expectation in `test_outside_logging.py`, shared with #217.
  - **Merged:** `3e76824` at head `2f8ea19`, on the owner's word. The Codex connector's one pass found nothing (the author's family); Greptile silent; briefed round 1 (Claude Opus 5.5) GO at `2f8ea19` with two P3s and four nits, answered on the PR with no push. Follow-ups filed: **#240** (P3-2, N2, N3: input the command cannot decode and output it cannot encode still end in a traceback, and a committed rebind goes unreported; two of #237's acceptance lines are met only with it) and **#241** (P3-1: nothing says how to read `security_event`). The author would have fixed P3-2 in the PR; the owner chose the follow-up. The rest of this entry is the worker's as written, before the review.
- **Decisions:** Disconnects never establish whether a write committed. Other failures after a confirmed commit report that fact. Unexpected failures retain frames and types without exception messages.
- **State:** All ten CI checks green. Local backend 10,862 passed, four skipped, one expected failure. Frontend 325 unit and 25 browser tests passed. All 33 selected mutants killed. Harness total 1,454. Codex clean, Greptile silent. No migration. Lane databases removed.
- **Waiting on the owner:** Merge after the required independent GO. Consider investigating the intermittent harness timeout assertion.
- **Next:** Orchestrator starts the briefed round at `2f8ea19`. Coordinate the shared files and harness recount with #217.
