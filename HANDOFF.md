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

## 2026-12-14 — Claude (Fable 5.2), orchestrator — #235 merged, written by GPT-6.3 Astra and reviewed by Opus 5.5 over four rounds; #237 filed; both lanes free
- **Done:**
  - PR #236 (closes #235) merged as `0d42de1` at head `7c495eb`, on the owner's word. The worker's entry is below. The seats were the owner's experiment again, as for #177: GPT-6.3 Astra (Codex, high effort) implemented, Claude Opus 5.5 ran the briefed rounds. The owner then seated both (2026-12-14): `.agents/orchestration.md` → Roster has GPT-6.3 Astra as second implementer with Opus 5.5 as its briefed reviewer, GPT-6.1 Sol stays the reviewer of a Claude model's PR, and no GPT-6.2 model has a seat.
  - Four briefed rounds, each GO at its head: `1c5f72a` (four P3s: a connection the server refuses read as "unexpected"; the provider step's catch held by no test; a provider failure after the commit lost the counts and next step; the sibling unfiled), `94cd40c` (those fixed; finding 5, the lost-connection sentence said nothing of what to do next, and two nits), `9c09676` (5–7 fixed; finding 8, a second ^C inside the renderer printed the original failure's message as context) and `7c495eb` (8 fixed; nits 10 and 11). The orchestrator sent 1–3 and 8 back itself; the owner decided the rest.
  - What `rebind-oidc` now says (rule 20's paragraph "The OIDC rebind"): a failed connection or a client configuration error points at the database and its settings; a later lost connection tells the operator to check the administrator with `list-principals`, retry only if the binding remains, and otherwise follow the mode's next step; only a data or constraint error advises checking stored state; an unexpected failure prints its sentence, then frames and type without the message; a provider failure after the commit prints the counts and next step, warns and exits 1. The whole `rebind-oidc` branch of `main` re-raises any stop with no chain.
  - Filed on the owner's word: **#237** (`list-principals`, `reset-password`, `revoke-sessions` and `prune-audit` print the driver's traceback, a stored row's text included, when the database fails them; `briefed-review`).
- **Decisions:** (the owner's) an unexpected failure keeps its frames and type and never its message, where the PR first printed the sentence alone. Findings 5–7 fixed in the PR, not followed up. The sibling filed before the merge.
- **State:** `main` is `0d42de1` plus this entry; its CI run was in progress when this was written. Round 4's measurements at `7c495eb`: 450 passed in `test_sign_in_changes.py`, the harness at 1447 (25 `rebind235-`), 26 selected mutants killed, the eight new process rows 7 red and 1 green at `9c09676`; the full suite was the worker's and CI's (ten checks green), not the reviewer's. The orchestrator measured only round 1's finding 1 itself (a missing database and a wrong password, at `1c5f72a`). Never measured by anyone: a real network loss at `COMMIT`, a live provider outage, a Python other than 3.12.12. Both lanes are free: worktrees, the branch (local and remote) and every lane database removed, nothing left running. The dev database is unchanged (`audit_log`'s file last modified 2026-12-10 06:46 UTC). No migration.
- **Waiting on the owner:** nothing in flight. Round 4's nit 10 (no test row for a ^C while the session closes after a failure, so a narrower guard than `except BaseException` would bring that leak back with every test green) is a comment on #237, posted on the owner's word. Not proposed for action: nit 9 (a data error during connection setup gets stored-state advice; no real failure produces one), nit 11 (a ^C at the write gate no longer shows where the command waited), a malformed `sslmode` in `DATABASE_URL` reading as unexpected (settings validation, named in #237), and a real provider outage exiting 0 with "0 revoked" (as before the PR). Still proposed and not filed, from earlier entries: `ingress.normalize_origin` trimming a request's `Origin`; a drive of a signal to the mutation harness's whole group; the dirty-tree refusal naming a leftover `mutation-backup-*`; moving `_child_env` to `tests/child_database.py`.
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
