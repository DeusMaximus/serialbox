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

## 2026-12-03 — Claude Code (Opus 5.5, orchestrator) — #74, #69 and #78 merged; #79 sent back; #82 to #84 filed; #58 resumes after the Fable reset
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
  - Filed at the owner's direction, all M0:
    - #82: name the expected test on the remaining wide-`-k` mutation groups (#80's proposal).
    - #83: `_frames` drops an exception group's members, and labels a `__context__` as a cause. #81's two proposals, one fix in one function.
    - #84: decide whether log hygiene installs before `app.main` imports the app's own modules (#81's Deliberate call 7; low priority, after #81).
- **Decisions (the owner's, 2026-12-03):**
  - #77's call 5 as written, no opt-in setting.
  - #78 and #79 filed.
  - #76 merged; #77 sent back, then merged.
  - #80 merged; #81 sent back.
  - #82 to #84 filed.
- **State:**
  - `main` is `055bb28` plus this entry: two migrations, one head (`002`); #58's unpushed branch adds `003`. Backend 3486 passed, 1 xfailed (PR #80's count). The harness has 661 cases. A RED line names the test that killed it, and a case may name the test it expects (`WRONG` otherwise).
  - Rule 20's "other loggers" paragraph is now true as written: the false `httpx` sentence is gone, and the known limit is narrowed to text written outside the logging module (#79).
  - Lane 1: free; #58 takes it at 14:00. Lane 2: #79's worker, fixing PR #81. The orchestrator's `v81` worktree and `serialbox_test_v81` are kept for the re-check.
  - **#58 is paused** until the Fable allowance resets, 2026-12-03 14:00 local. Lane 1 is free for it. Its branch state is as in the entry of 2026-12-02 (two local commits, `fe6be69` and `6558fa3`; `serialbox_test_58` at revision 003). It takes `main` in with a merge commit; #77 added one bullet to `docs/schema.md` → Text and timestamps, which #58 owns.
  - Greptile posted on none of PRs #51 to #77. Whether it is still enabled is unchecked.
  - Merged remote branches not deleted: eighteen, with `74-harness-names-red-test` and `69-kept-logger-text`. `78-mutation-expected-test` was deleted at close-out.
- **Waiting on the owner:**
  - #62 (the docs site). #47's question. #39's two questions. #33's question, #27 and #11.
  - `docs/design.md` → Open, and the items carried from the entry of 2026-11-23 (in `.agents/handoff/2026-12.md`).
- **Next:**
  - After 14:00: resume #58 in its thread on lane 1 (the design seat, Fable).
  - #70 and #75 go after #58, as do #60 and #61. #67 waits for its diagnosis brief. Re-check PR #81 when it comes back. In M1, #49, #50, #53 and #56 are ready; #53 before #56.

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

## 2026-12-02 — Claude Code (Opus 5.5, orchestrator) — #64, #68 and #65 merged; #67 to #71, #74 and #75 filed; #69 and #74 in flight; #58 still paused
- **Done:**
  - PR #66 (#64) merged as `b1e00b4` on the owner's word, at the head its briefed round passed (`f42031a`: GO with five P3s). The worker's entry is below.
  - The round's run was stopped by a safety filter before it posted. Its review file was complete except one placeholder line (mutation results), so the orchestrator posted it with that gap disclosed (issuecomment-7326606235), after re-running the `redact-*` mutants itself (24/24 killed). The stopped run left a mutated `app/refusals.py` in the reviewer's worktree; the worktree, its lane database and stack were removed. The orchestrator reproduced finding 1 (head: `Input should be 'placeholder-credential-value'`; `c46272b`: `Input should be …`).
  - Filed at the owner's direction, all M0: #67 (findings 1 and 5: trust only declarations fixed before the first request, and a work budget for the backstop; `briefed-review`), #68 (finding 2: the transport wrapper's leading BOM, stale `content-length` and compressed bodies), #69 (findings 3 and 4: the HTTP clients' caller-chosen URLs, an exception's message in a traceback, and an `expires_at` UTC can't hold refused with a 422). The worker's item F (an overlong method loses the ingress refusal's row) is a comment on #65 (issuecomment-7330811633).
  - Lane 2 closed out: worktree, local branch and `serialbox_test_64` removed; the orchestrator's `v66` scratch worktree and `serialbox_test_v66` too.
  - Filed at the owner's direction, #58's two observations: #70 (a membership's write has no `audit_log` row, though rule 17 and the audited-table list say it should; M0, after #58) and #71 (the schema says where a currency's minor-unit exponent comes from; M1, design seat).
  - Started on the owner's word: #65 on lane 2 (implementer, branch `65-request-method-kept`, `N=65`) and #68 on lane 1 (implementer, branch `68-transport-framings`, `N=68`), both from `82c1e48`, both owing the automatic reviews only. Lane 1 was lent while #58 is paused.
  - PR #72 (#68) merged as `99c7869` on the owner's word, at `f2d4f40` (CI green, Codex clean, the orchestrator's two mutants: one killed, one equivalent on the safe side). The worker's entry is below. Lane 1 closed out: worktree, branch and `serialbox_test_68` removed. Filed from its hand-back, both M0: #74 (the mutation harness names the test that killed each mutant) and #75 (the setup token's log line names the port the stack is published on; `bug`).
  - PR #73 (#65) at `f4600a7` (CI green, Codex clean) sent back on the owner's word for one test gap: no test sends a short undeclared verb, and a `kept_method` mutant keeping any upper-case word of up to seven letters as sent left the full suite green (3360 passed). The worker adds `PUT` and a short invented token to both method lists, a `method65-*` case for that mutant, merges `main` in (merge commit), and asks Codex's second pass. Its acceptance of the overlong-method note measured differently from the comment on #65: an overlong method cut `detail` short; a NUL byte lost the row. Both are fixed.
  - PR #73 (#65) merged as `a975a47` on the owner's word, at `e5d4494` (`main` merged in by merge commit `67746d0`; CI green; the Codex connector's second and last pass clean; the orchestrator's mutant now kills 8 tests). The worker's entry is below. Lane 2 closed out: worktree, branch, `serialbox_test_65`, and the orchestrator's `v73` and `serialbox_test_v73` removed.
  - Started on the owner's word, both from `a975a47`, both owing the automatic reviews only: #69 on lane 2 (implementer, branch `69-kept-logger-text`, `N=69`) and #74 on lane 1 (implementer, branch `74-harness-names-red-test`, `N=74`; lent while #58 is paused, needs no server). #69 appends harness cases and #74 owns the harness runner: the second to merge takes `main` in. #69's PR carries the owner's operator trade-off under Deliberate calls.
- **Decisions (the owner's, 2026-12-02):**
  - #66 merged with its P3s filed, not fixed on the branch, and rule 20's edits approved.
  - #67's mechanism has had four patches (#7, #30, #34, #64). Before a worker builds #67, the orchestrator sends a diagnosis brief (`.agents/review-brief.md` → "The diagnosis brief"), and the owner chooses from its recommendation. #67's Scope is the round's remedy, to be confirmed or replaced by that choice.
- **State:**
  - `main` is `a975a47` plus this entry: two migrations, one head (`002`); #58's unpushed branch adds `003`. Backend 3390 passed, 1 xfailed; the harness has 627 cases.
  - The regression #34 brought (the name `1` losing `min_length`) is fixed on `main`. #67's finding 1 is a new regression of the same family, reachable by no shipped tool.
  - Rule 20 on `main` still carries one sentence round 1 on #66 showed false: `httpx`/`httpx2` URLs "from configuration" (#69 corrects it). #68 replaced the other ("whatever content type or event framing") with a list.
  - **#58 is paused** (the owner's word: the Fable allowance is nearly spent; Fable work waits until it resets, 2026-12-03, 14:00 local). The design seat stopped mid-build with two local commits on `58-reference-currency-at-claim`, nothing pushed: `fe6be69` (the document) and `6558fa3` (work in progress). Its thread's last message says what is done, written but never run, and left; resume in that thread. `serialbox_test_58` is at revision 003 and is kept. #58 merges second now, so it takes `main` in with a merge commit; the counts row in `.agents/testing-and-review.md` and `backend/tests/test_refusal_redaction.py` are the likely conflicts.
  - #58's PR owes, in order: the automatic reviews, the implementer seat's line-by-line check posted on the PR, a briefed round against the bar on the issue, and the owner's sign-off.
  - The orchestrator seat runs on Opus 5.5 until the Fable allowance resets.
  - A combined background wait must brace its second condition: `until A || { B; C; }`.
  - Greptile posted on none of PRs #51 to #73. Whether it is still enabled is unchecked.
  - Merged remote branches not deleted: sixteen, now with `64-refusal-declared-bounds`, `68-transport-framings` and `65-request-method-kept`.
  - Known limits, each with its issue: #47 and #48.
- **Waiting on the owner:**
  - #69's operator trade-off (an unexpected 500 keeps frames and type, not its message) is decided at its PR.
  - #62 (the docs site). #47's question. #39's two questions. #33's question, #27 and #11.
  - `docs/design.md` → Open, and the items carried from the entry of 2026-11-23, as the orchestrator's entry of 2026-12-01 lists them (now in `.agents/handoff/2026-12.md`).
- **Next:**
  - Verify #69's and #74's PRs as they open.
  - After the Fable reset: resume #58 in its thread on lane 1, once #74's worker has stopped using it.
  - #70 goes after #58. #75 touches `config.py`, which #58 also edits, so it goes after #58. #67 waits for its diagnosis brief. #60 and #61 go after #58 (the env templates and `config.py`). In M1, #49, #50, #53 and #56 are ready; #53 before #56.
