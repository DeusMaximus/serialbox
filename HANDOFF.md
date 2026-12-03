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

## 2026-12-03 — Claude Code (Fable 5.2, orchestrator) — #83 merged; PR #86 (#58) through the rule-by-rule check, its answers in flight; #87 to #90 filed
- **Done:**
  - PR #85 (#83) came back at `d938886`: CI green, the Codex connector's first pass clean, Greptile silent.
    - Orchestrator's check: re-ran `-k log83-` (9/9 RED). Own mutants 6 of 7 killed.
    - The survivor is a nit: `_KeptTraceback.link` reads a group's members with `BaseExceptionGroup.exceptions.__get__(exc)`, and `exc.exceptions` in its place leaves all 20 tests green. It leaks nothing; filed in #88.
    - Merged as `07cb6f1` on the owner's word, at `d938886`. The worker's entry is below. Lane 2 closed out: worktree, local and remote branch, `serialbox_test_83`, and the orchestrator's `v85` and `serialbox_test_v85` removed.
  - PR #86 (#58) opened at `fe77581`: CI green (all five checks, the packaged-stack job included), the Codex connector's first pass clean, Greptile silent.
    - Orchestrator's check: the migration claims re-measured on scratch databases. A database `main`'s 001 built keeps `AUD` and loses the `NOT NULL`. A from-empty one holds no currency with `REFERENCE_CURRENCY=USD` set. One head; down and up both run.
    - Own mutants 4 of 4 killed: the setup field defaulting to `AUD`, the audit row's before-image being its after-image, its credential being the principal, the OIDC claim's row naming the principal as its session.
    - One finding: the branch carried a stale `HANDOFF.md` (the PR's diff removed the lines recording #83's start). Sent back.
  - The implementer seat's rule-by-rule check of PR #86 (Opus 5.5, lane 3) posted at `fe77581`: issuecomment-7369487320, copy in `.dev/58/rules-check-1.md`. Six P3s, none inside the bar's five items. Its worktree is removed and its databases were dropped by the reviewer.
  - Both sets of findings went to #58's thread. It answers each, restores `HANDOFF.md`, takes `main` in (with #85), fixes `deployment_gate.py`'s OIDC phase, and asks for the Codex connector's last pass.
  - Filed at the owner's direction:
    - #87 (M0): the mutation harness stops a run that hangs, so the three cycle guards in `_KeptTraceback` can have cases.
    - #88 (M0, low priority): anyio's task groups and the subclass guard in the kept-exception tests.
    - #89 (M1): a settings screen that shows and changes the reference currency. It has one question for the owner (who sees the currency).
    - #90 (M0, low priority): one real first claim through the setup form in the Playwright suite, with no product change that exposes the token.
  - Two of #86's four proposals were already filed, as #70 (a membership's audit row) and #71 (the minor-unit exponent), so they were not filed again.
  - A second machine is linked in T3 Code for small jobs. It is disposable: nothing may live only there. Its details are in the orchestrator's memory, not in this repository.
- **Decisions (the owner's, 2026-12-03):** #85 merged; #87 to #90 filed; #83 started on lane 2 earlier the same afternoon; then #87 started on lane 2, and a lane opened on the second machine for something small, which is #88.
- **State:**
  - `main` is `07cb6f1` plus this entry: two migrations, one head (`002`); PR #86 adds `003`. Backend 3543 passed, 1 xfailed (PR #85's count). The harness has 690 cases.
  - Lane 1: #58's worker (the design seat, Fable) has handed back; its worktree, branch and `serialbox_test_58` are kept. Lane 3: free.
  - Lane 2: #87's worker has handed back. **PR #92** (closes #87), head `a2e428d`, CI green, the Codex connector's two passes spent (one P2 at `792289f`, fixed; clean at `a2e428d`). The orchestrator's check at `a2e428d`: the harness's own tests 28 passed; `-k log87-` 3 of 3 RED, `-k mut87-` 12 of 12 RED (10 minutes), `-k mut78-rerun` 3 of 3 RED, the tree clean and no process left afterwards; 705 cases. Deliberate call 1 re-measured and it holds: with the check at the top of `_KeptTraceback.exception` removed, the kept-exception suite ends in 5 seconds (1 failed, 19 passed), so that check ends no cycle. Of seven mutants of the orchestrator's own on the harness, three were killed and four survived, all small: the session killed only after a stopped run and not after one that ended; no wait after the kill; the rerun of the named tests given the default limit, not the case's; SIGTERM for SIGKILL. Its worktree, branch and `serialbox_test_87` are kept.
  - The second machine's lane: #88's worker has handed back. **PR #91** (closes #88), head `6270fef`, CI green, the Codex connector's opening pass clean (its second pass unspent). Test-only: 3 tests and `log83-own-members`; 691 cases. The untouched suite gave `main`'s count on that machine, 3543 passed, 1 xfailed, in 17 minutes 20 seconds. The orchestrator's check here at `6270fef`: 27 passed, `-k log83-own-members` RED, and four mutants of its own on the guarded read all killed (each base class's subclass is held separately). The worker dropped its database and stopped the Postgres container it started; its worktree and branch are still on that machine.
  - What differed on the second machine: no git identity is set (the worker passed the repository's usual one per command), its `gh` token cannot read the checks API (so CI was read from the Actions runs), and `gh issue view --comments` fails there (`--json` works).
  - **PR #86** (#58) is at `8d9398c`: round 1's seven findings answered in `91a2b15`, `main` merged in, CI green, the Codex connector's two passes spent and clean, no `HANDOFF.md` in its diff. The orchestrator re-ran the claim, fixture, gate-payload and anchor tests there (172 passed). **Its briefed round is GO at `8d9398c`, with no findings** (GPT-6.1 Sol, from `.dev/58/review-brief-1.md`): issuecomment-7377592972, copy in `.dev/58/review-1.md`. It re-measured the negative control (11 red, 92 green, and three controls of its own on the old API), ran the 50 tracked cases at the merged head (all RED), built eight migration shapes up and down, claimed through the packaged stack's nginx, and overruled none of the 19 Deliberate calls. Not run by anyone: the deployment gate, and an OIDC claim against a real provider. The reviewer's worktree is removed and it dropped its databases. #58's worker has been sent the review to answer on the PR and to bring the coverage record up to date, with no push.
  - #86, #91 and #92 conflict pairwise in one place, the counts row of `.agents/testing-and-review.md`; `mutation_test.py` merges cleanly each way. Whichever merges after another takes `main` in.
  - The orchestrator keeps `v86`, `v91` and `v92` worktrees and `serialbox_test_v86`, `_v91` and `_v92`.
  - PR #86 still owes the owner's sign-off, and nothing else. The owner approves at merge: the brief's fifth write source (`host`), rule 17, the spec, revision 001 edited in place, and four calls beyond the owner's answers (PR #86 → Deliberate calls 5 to 8).
  - Greptile posted on none of PRs #51 to #92. Whether it is still enabled is unchecked.
  - Stale local branches from earlier review rounds (`t3/review-brief…`, `t3/follow-review-brief…`) are still in the main checkout; nobody has removed them.
- **Waiting on the owner:**
  - PR #91's merge and PR #92's merge (and #92's Deliberate calls 1 to 10). PR #86's sign-off and merge: the briefed round is GO at its head.
  - Whether to file the follow-ups: #92's four surviving mutants and its worker's two proposals as one issue; #91's worker's proposal (an anyio failure through Starlette's own task groups under a real server).
  - #89's question. #62 (the docs site). #47's question. #39's two questions. #33's question, #27 and #11.
  - `docs/design.md` → Open, and the items carried from the entry of 2026-11-23 (in `.agents/handoff/2026-12.md`).
- **Next:**
  - #58's worker answers the GO on the PR; check it pushed nothing (the head stays `8d9398c`).
  - On each merge: the next PR takes `main` in; close out the lane (the second machine's worktree and branch too); commit the worker's entry with its Merged line.
  - Next for a free implementer lane: #82, #84, #70 or #75. #70 and #75 wait for #58 to merge; #82 edits `mutation_test.py`, as PR #86 and #87 do.
  - #60 and #61 go after #58. #67 waits for its diagnosis brief. In M1, #49, #50, #53 and #56 are ready; #53 before #56.

## 2026-12-03 — Claude Code (Opus 5.5, worker, lane 2) — #83: kept exceptions name a group's members and say cause or context
- **Done:**
  - PR #85 (closes #83), head `d938886`, CI green.
  - `_frames` (`backend/app/log_hygiene.py`) now writes through `_KeptTraceback`: Python's own layout (`traceback.TracebackException.format`) with the server's type lines (`<module>.<qualname>: <omitted>`).
    - A group's members are written with their own chains at any depth, up to Python's bounds (`GROUP_WIDTH = 15`, `GROUP_DEPTH = 10`).
    - Each link comes after Python's cause or context sentence (`CAUSE_SENTENCE`, `CONTEXT_SENTENCE`).
    - No message is written: not a group's, not a member's, no notes.
  - Rule 20 (`AGENTS.md`), the module docstring and the harness section are updated.
  - New `backend/tests/test_kept_exceptions.py` (20 tests): 12 shapes compared with `traceback.format_exception`, the acceptance rows by name, asyncio's `TaskGroup`, and a real uvicorn route.
  - 9 `log83-*` cases, each naming its test.
- **Decisions:** the PR's Deliberate calls. Chiefly:
  - the layout is written out, not taken from `TracebackException` with its messages swapped (that route would read `_str`, notes and `SyntaxError.text`);
  - a member already written is written again as frames and type only (Python writes each copy whole: 15**10 blocks possible);
  - Python's width and depth bounds are kept; `builtins.` stays on the type line;
  - no brief or spec change.
- **State:**
  - Backend 3543 passed, 1 xfailed; harness 690 cases (`-k log83-`: 9/9 RED).
  - Negative control on `main` `cea0ba2`: 18 red, 2 green (the suppressed-context rows, which `main` already got right).
  - The Codex connector's first pass was clean at `d938886`; no re-review used. Greptile did not post. No migration.
  - The cycle guards have no harness case: their mutants hang and the harness has no timeout, as the PR and `.agents/testing-and-review.md` say.
- **Waiting on the owner:** the merge of PR #85.
- **Next:** the two proposed issues, filed as #87 (a per-case timeout in the harness) and #88 (anyio's task groups, with the orchestrator's untested guard).
- **Merged** as `07cb6f1` on the owner's word, at `d938886` (2026-12-03). Lane 2 closed out by the orchestrator.

## 2026-12-03 — Claude Code (Opus 5.5, orchestrator) — #74, #69, #78 and #79 merged; #82 to #84 filed; #58 resumed on lane 1; #83 started on lane 2
- **Superseded for live state** by the orchestrator entry above it, from the afternoon of the same day. What it records as done still stands.
- **Done:**
  - Both workers handed back on 2026-12-02: PR #76 (#74) at `2ace753` and PR #77 (#69) at `522a5c1`, each with CI green and the Codex connector's first pass clean. Greptile posted on neither.
  - Filed at the owner's direction, from #69's worker: #79 (M0), text the api process writes outside the logging module (`sys.excepthook`, `threading.excepthook`, `sys.unraisablehook`, warnings) is held like a log record or named as a limit, before M1's first background job.
  - Filed at the owner's direction: #78 (M0), a mutation case names the test it expects to go red and the harness reports `WRONG` otherwise (PR #76's Deliberate call 1). It depends on #74 and leaves the `-x` meaning to its PR.
  - The owner decided #77's Deliberate call 5: **accepted as written** (an exception keeps frames and type, never its message, an unexpected 500 and a lifespan failure included), with no opt-in setting to keep messages. Recorded on the PR (issuecomment-7356110296). The point that settled it: a first start that can't reach the database fails in `migrate`, whose `alembic` run installs no log policy, so its whole error is still in `docker compose logs migrate`.
  - Orchestrator's check of #76: re-ran `-k method65-` (10/10 RED, each naming its test); own mutants 4/5 killed. The survivor, an unnamed kill counted as RED, sits in `main()`, which no test drives; it only fires if pytest's summary changes shape, so it was reported as a nit. PR #76 merged as `7e0372f` on the owner's word, at `2ace753`. The worker's entry is below. Lane 1 closed out: worktree, branch, `serialbox_test_74`, and the orchestrator's `v76` and `serialbox_test_v76` removed.
  - Orchestrator's check of #77: deleting `_keep_frames` from the HTTP-client branch of `PrivateLogRecords` left the **whole** suite green (3447), and from the transport branch it survived the three test files; `test_an_exception_keeps_its_frames_and_types_only` covers five loggers, not `httpx`/`httpx2`/`httpcore`/`httpcore2`. None of those libraries logs with `exc_info` today, so the gap is latent. Rule 20's new sentence that "the engine leaves a statement's parameters out of its errors" overstates `hide_parameters`: the driver's own message still quotes the value it couldn't encode. Sent back on the owner's word for four test rows and two `log69-*` cases, the sentence reworded, and `main` merged in (merge commit). No `@codex review` is owed: the first pass was clean.
  - PR #77 came back at `889fae9` (four test rows, `log69-frames-http-client` and `-http-transport`, the sentence reworded, `main` merged in by merge commit `84b18c4`; CI green). The orchestrator's two mutants now each fail 2 tests. PR #77 (#69) merged as `8cd2ce9` on the owner's word, at `889fae9`. The worker's entry is below. Lane 2 closed out: worktree, branch, `serialbox_test_69`, `serialbox_test_69nc`, the worker's negative-control worktree, and the orchestrator's `v77` and `serialbox_test_v77` removed.
  - Started on the owner's word, both from `26f71fa`, both owing the automatic reviews only: #78 on lane 1 (implementer, branch `78-mutation-expected-test`, `N=78`; lent until 14:00, when #58 takes lane 1 back; needs no server) and #79 on lane 2 (implementer, branch `79-outside-logging`, `N=79`). Both may append harness cases and change the counts row: the second to merge takes `main` in. Both briefs tell the worker to wait with `watch_pull_request`, since `gh event listen` returns 403 on this account.
  - Both workers handed back at about 09:30 to 09:45. PR #80 (#78) at `f5bc439` and PR #81 (#79) at `f5ce389`: each had CI green and the Codex connector's first pass clean. Greptile posted on neither.
  - Orchestrator's check of #80:
    - Re-ran `-k token-refused`: 7/7 RED, and each `killed by` and `first to fail` line matches the PR's table.
    - Own mutants 5/5 killed: a rerun's kill read as RED whatever it names; the rerun's RED naming the first failure; the existence check's `\b` dropped; an empty name tuple accepted; the rerun gate without `first_failed`.
    - PR #80 merged as `055bb28` on the owner's word, at `f5bc439`. The worker's entry is below.
    - Lane 1 closed out: worktree, local and remote branch, `serialbox_test_78`, and the orchestrator's `v80` and `serialbox_test_v80` removed.
  - Orchestrator's check of #81:
    - Re-ran `-k log79-warning`: 4/4 RED.
    - Own mutants 2/4 killed. The two survivors:
      - `_warning_record` with its `record.msg == WARNING_RECORD` check deleted keeps any `py.warnings` record whose args are (str, int, str). This is the rule 20 guard on that branch, and it is untested.
      - `_install_process_hooks` re-installing on every call. This is Deliberate call 2, untested.
    - Sent back on the owner's word, for a test and a `log79-*` case for each. It also takes `main` (`055bb28`) in by merge commit; the counts row becomes 679 plus the new cases. Its cases get #78's sixth element where clear. It owes `@codex review` after the fix.
    - Back at `2120d91`: `main` in by merge commit `459ac39`; counts row 681; every `log79-*` case names its test. CI green, and the Codex re-review at `2120d91` was clean (both passes used).
    - Re-check: both survivors now fail a test, and `log79-warning-template` and `log79-hooks-once` each read RED, killed by their named test.
    - PR #81 merged as `c8e0e67` on the owner's word, at `2120d91`. The worker's entry is below.
    - Lane 2 closed out: worktree, local and remote branch, `serialbox_test_79`, and the orchestrator's `v81` and `serialbox_test_v81` removed.
  - Filed at the owner's direction, all M0:
    - #82: name the expected test on the remaining wide-`-k` mutation groups (#80's proposal).
    - #83: `_frames` drops an exception group's members, and labels a `__context__` as a cause. #81's two proposals, one fix in one function.
    - #84: decide whether log hygiene installs before `app.main` imports the app's own modules (#81's Deliberate call 7; low priority, after #81).
- **Decisions (the owner's, 2026-12-03):**
  - #77's call 5 as written, no opt-in setting.
  - #78 and #79 filed.
  - #76 merged; #77 sent back, then merged.
  - #80 merged; #81 sent back, then merged.
  - #82 to #84 filed.
- **State:**
  - `main` is `c8e0e67` plus this entry: two migrations, one head (`002`); #58's unpushed branch adds `003`. Backend 3523 passed, 1 xfailed (PR #81's count). The harness has 681 cases. A RED line names the test that killed it, and a case may name the test it expects (`WRONG` otherwise).
  - Rule 20's "other loggers" paragraph is now true as written: the false `httpx` sentence is gone, and the known limit is narrowed to text written outside the logging module (#79).
  - Lane 1: #58's worker (the design seat, Fable), resumed in its thread at 14:36 on 2026-12-03. Lane 2: #83's worker (implementer, branch `83-kept-exception-groups`, `N=83`, from `cea0ba2`), started on the owner's word; it owes the automatic reviews only.
  - #58 and #83 both append harness cases and change the counts row: the second to merge takes `main` in.
  - The orchestrator runs on Fable 5.2 again from the same time. The only test databases left are `serialbox_test` and `serialbox_test_58`.
  - Rule 20's known limit now names only what is written before the app is built and what native code writes itself (#79). #83 and #84 are its follow-ups.
  - **#58 is running again.** Its resume message told it to:
    - fold the `tenant_settings` sentence correction into its unpushed document commit;
    - take `main` in by merge commit (a dry run from `fe80e75`-based `6558fa3` is textually clean);
    - meet what landed since: #64's registered validators, #77's `docs/schema.md` bullet in the section it owns, #78's named tests, #81's `conftest.py` change;
    - finish its own list, open the PR, wait with `watch_pull_request`, and hand back.
  - #58 carries `briefed-review`. After it hands back, its PR owes, in order: the implementer seat's line-by-line check, a briefed round, and the owner's sign-off.
  - Greptile posted on none of PRs #51 to #77. Whether it is still enabled is unchecked.
  - Merged remote branches not deleted: eighteen, with `74-harness-names-red-test` and `69-kept-logger-text`. `78-mutation-expected-test` and `79-outside-logging` were deleted at close-out.
- **Waiting on the owner:**
  - #62 (the docs site). #47's question. #39's two questions. #33's question, #27 and #11.
  - `docs/design.md` → Open, and the items carried from the entry of 2026-11-23 (in `.agents/handoff/2026-12.md`).
- **Next:**
  - Verify #58's PR when its worker hands back, then arrange the line-by-line check and the briefed round.
  - #70 and #75 go after #58, as do #60 and #61. #67 waits for its diagnosis brief. #82 and #84 are open and unstarted; #84 is low priority. Verify #83's PR when it opens. In M1, #49, #50, #53 and #56 are ready; #53 before #56.

## 2026-12-03 — Claude Code (Opus 5.5, worker, lane 2) — #79: what the api process writes outside logging is held; PR #81 back for the owner after the orchestrator's round
- **Done:**
  - PR #81 (closes #79), head `2120d91`, CI green (5 checks; Frontend skipped).
  - `app/log_hygiene.py`: `install_log_hygiene()` also installs, once per process, `sys.excepthook`, `threading.excepthook`, `sys.unraisablehook`, `warnings.showwarning` and `logging.Handler.handleError`.
    - Exceptions become records on `serialbox.process`: frames and type; an ignored exception's object by type and code name; CPython's sentence only when registered.
    - Warnings become a `py.warnings` record with place and category only, and the factory withholds any other `py.warnings` record.
    - A failing handler writes the record's code location plus frames and type.
    - Hooks never raise (`_failed`).
  - Rule 20: a new paragraph, and the known limit now names only output before the app is built and native code's own output. Library survey: no `print` or stderr write in a server path.
  - Orchestrator's round: two surviving mutants put under test. `log79-warning-template` is killed by a new other-template row; `log79-hooks-once` by `test_a_hook_installed_later_stays_in_charge`. Every `log79-*` case names its tests (#78's sixth element). `main` (`055bb28`, #80) merged in by merge commit `459ac39`; the counts row is 681.
  - `tests/test_outside_logging.py`: 37 tests. Negative control on `055bb28`: 22 red, 15 green. Suite: 3523 passed, 1 xfailed. Harness `-k log79-`: 20/20 RED, all by named tests.
- **Decisions:** PR #81's Deliberate calls 1–8. Chiefly:
  - channels written through logging;
  - installed once, with a later hook left in charge;
  - a thread keeps its name;
  - warnings lose their words, per #77's call 5;
  - `handleError` patched on the base class;
  - no brief or spec change.
- **State:** the Codex connector made two passes, `f5ce389` and `2120d91`, both clean; that is all it gets. Greptile did not post.
- **Waiting on the owner:** the merge; the three proposed issues (filed as #83, which holds the two `_frames` proposals, and #84).
- **Next:** after merge, close out lane 2 (worktree, branch, `serialbox_test_79`).
- **Merged** as `c8e0e67` on the owner's word, at `2120d91` (2026-12-03). Lane 2 closed out by the orchestrator.

## 2026-12-03 — Claude Code (Opus 5.5, worker, lane 1) — #78: a mutation case names its test; WRONG verdict
- **Done:**
  - PR #80 (closes #78) at `f5bc439`. CI green, the Codex connector's first pass clean at `f5bc439`, Greptile silent.
  - `backend/mutation_test.py`:
    - a case's optional sixth element names the tests it expects to go red;
    - `judge()` and `_verdict()` hold the verdict that used to sit in `main()`, with an injectable runner;
    - `WRONG` is the verdict when the named tests pass against the mutant; a named test the `-k` doesn't select is an ERROR;
    - `expectation_problems()` is the static existence check;
    - `mutation_test.py` joins `EXTRA_TARGETS`;
    - 12 `mut78-*` cases;
    - names added on `token-refused-*` and `grant-*`.
  - New `tests/test_mutation_verdict.py` (16 tests, real pytest over a probe tree). Two tests added to `tests/test_mutation_anchors.py`.
  - `.agents/testing-and-review.md` → Mutation testing: the new verdict and when to name a test. The counts row goes from 649 to 661.
- **Decisions:** listed in PR #80 → Deliberate calls, eight of them. Chiefly:
  - `-x` kept, with a rerun of the named tests only on a mismatch;
  - a named test is a node id pytest accepts, matched at a `::` or `[` boundary, not a plain prefix;
  - two groups backfilled, not all cases.
- **State:** backend 3486 passed, 1 xfailed; harness 661 cases; `-k mut78-`, `-k token-refused` and `-k grant-` all RED. No migration.
- **Waiting on the owner:** merging PR #80.
- **Next:** the proposed follow-up, naming the expected test on the other wide-`-k` groups (filed as #82). After 14:00, #58 resumes on lane 1.
- **Merged** as `055bb28` on the owner's word, at `f5bc439` (2026-12-03). Lane 1 closed out by the orchestrator.
