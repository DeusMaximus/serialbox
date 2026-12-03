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

## 2026-12-03 — Claude Code (Opus 5.5, orchestrator) — #74, #69, #78 and #79 merged; #82 to #84 filed; #58 resumed on lane 1; #83 started on lane 2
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

## 2026-12-03 — Claude Code (Opus 5.5, worker, lane 2) — #69: the kept loggers keep no caller text; PR #77 ready for the owner
- **Merged:** as `8cd2ce9` on 2026-12-03, on the owner's word, at `889fae9` (`main` merged in by merge commit `84b18c4`; CI green; the Codex connector's one pass, at `522a5c1`, clean; Greptile did not post; the orchestrator's two surviving mutants from the first round now each fail 2 tests). Lane 2 closed out: worktree, branch, `serialbox_test_69`, `serialbox_test_69nc`, the negative-control worktree, and the orchestrator's `v77` and `serialbox_test_v77` removed.
- **Done:**
  - PR #77 (closes #69), head `889fae9`, CI green (5 checks). `app/log_hygiene.py`: the HTTP clients' request record keeps only a declared verb, a URL the server named, the standard phrase and a known version; their other records and the transports keep only their code location; asyncio and concurrent.futures keep only registered sentences; an exception on `uvicorn.error`, `serialbox.*`, asyncio, concurrent.futures and the HTTP clients and transports keeps its frames and type, never its message. `OidcProvider` names its discovery document and endpoints (`name_outgoing_url`). `hide_parameters=True` on the engine. `validate_expiry` refuses an expiry past year 9999 UTC with a 422 (`settings.value_invalid`, field `expires_at`).
  - Rule 20's "process's other loggers" paragraph rewritten; `docs/schema.md` gained one bullet ("A request field is no wider than its column").
  - Follow-up round: the HTTP clients' and transports' exceptions are now tested (4 rows, 2 harness cases); the `hide_parameters` sentence says the driver's message can still quote a value; `main` (`7e0372f`) merged in with a merge commit.
  - Mutation harness: 649 cases; `-k log69-` 22/22 killed, `-k prov34-log` 5/5 killed. Suite: 3468 passed, 1 xfailed.
- **Decisions:** the owner accepted Deliberate call 5 (an exception keeps frames and type, never its message) as written, with no opt-in setting (issuecomment-7356110296). A URL is kept only when it is exactly one the server named, not for its origin, departing from the issue's Scope: a CIMD client ID can sit on the issuer's host (`log69-http-url-origin`).
- **State:** the Codex connector made one pass at `522a5c1`, no findings; no second pass requested. Greptile has not posted.
- **Waiting on the owner:** the merge; the sweep of text written outside the logging module (since filed as #79).
- **Next:** #58 (paused) owns `docs/schema.md` and merges in this PR's one new bullet.

## 2026-12-02 — Claude Code (Opus 5.5, worker, lane 1) — #74: PR #76 at `2ace753`, CI and Codex pending
- **Merged:** as `7e0372f` on 2026-12-03, on the owner's word, at `2ace753` (CI green; the Codex connector's first pass had no findings; Greptile did not post; the orchestrator re-ran `-k method65-`, 10/10 RED each naming its test, and its own mutants killed 4 of 5; the survivor, an unnamed kill counted RED, is in `main()`, which no test drives). Lane 1 closed out: worktree, branch and `serialbox_test_74` removed. The `WRONG` verdict is filed as #78.
- **Done:**
  - PR #76 closes #74 at `2ace753` (one commit on `a975a47`; `main` is one hand-off commit ahead, no conflict). `backend/mutation_test.py`: pytest runs with `-rf --color=no` (`PYTEST_OPTIONS`); `run()` returns `Outcome(code, summary, first_failed)`; a RED line adds `-> killed by <node id>` (the first `FAILED` line below the short-summary separator; a parametrized id ends at its first `] - `); a kill with no `FAILED` line is an ERROR. SKIP, NONE, SICK and GREEN are unchanged.
  - `backend/tests/test_mutation_report.py` (17 tests): line rows, the separator gate, and a real child pytest under five environments. Seven hand mutants of the harness, all killed.
  - `.agents/testing-and-review.md` → "Mutation testing" describes the line. The counts row is unchanged (627).
  - Acceptance: `-k tokname-`, `method65-` and `env57-`, 28/28 named. SKIP, NONE, SICK and GREEN identical to `main`'s harness on the same probe cases.
- **Decisions:** no `WRONG` verdict (Deliberate call 1 on the PR); an unnamed kill is an ERROR; `-rf` is explicit so that `PYTEST_ADDOPTS` can't turn the summary off.
- **State:** backend 3407 passed, 1 xfailed locally; ruff clean. CI at handback: Changes passed, Backend running, the rest skipped. The Codex first pass was running at `2ace753`; Greptile had not posted; no findings answered yet. `gh event listen` returns 403 (subscriptions not enabled), and T3 doesn't let a child poll, so the worker handed back before the reviews. Lane 1: nothing running; `serialbox_test_74` kept for the review round.
- **Waiting on the owner:** whether to file a `WRONG` verdict follow-up.
- **Next:** when CI and Codex post, resume the worker to answer every finding (Greptile's too), push the fix, and ask `@codex review` once. If the second pass also finds something, it goes to a briefed round. #69 (lane 2) also edits `backend/mutation_test.py` (cases only) and the counts row; whichever merges second takes `main` in with a merge commit. After #76 merges: drop `serialbox_test_74`, remove this worktree and the branch.
