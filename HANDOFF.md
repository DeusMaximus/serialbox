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

## 2026-12-03 — Claude Code (Fable 5.2, orchestrator) — #83, #58 and #88 merged; PR #92 (#87) verified, taking `main` in before its merge; #87 to #90, #93 and #94 filed
- **Done:**
  - PR #85 (#83) merged as `07cb6f1` on the owner's word, at `d938886`. Own mutants 6 of 7 killed; the survivor (a group's members read through `exc.exceptions`) became #88.
  - **PR #86 (#58) merged as `5021d33` on the owner's word, at `8d9398c`.** The worker's entry is below.
    - Round 1 at `fe77581`: the orchestrator's check (migration claims re-measured, 4 of 4 own mutants killed, one finding: a stale `HANDOFF.md`) and the implementer seat's rule-by-rule check (six P3s, issuecomment-7369487320). All seven answered in `91a2b15`.
    - The briefed round (GPT-6.1 Sol, `.dev/58/review-brief-1.md`) at `8d9398c`: GO, no findings (issuecomment-7377592972, copy in `.dev/58/review-1.md`). It re-measured the negative control, ran the PR's 50 tracked cases at the merged head, built eight migration shapes up and down, and claimed through the packaged stack's nginx.
    - The owner's sign-off is on the PR (issuecomment-7377762578): Deliberate calls 1 to 19, with the brief's fifth write source (`host`), rule 17, the spec and revision 001 edited in place.
    - Lane 1 closed out: worktree, local and remote branch, `serialbox_test_58`, the reviewer's worktree, and the orchestrator's `v86` and `serialbox_test_v86` removed.
  - **PR #91 (#88, the second machine's lane) merged as `6524aba` on the owner's word, at `da792cc`.** Checked at `6270fef`: 27 passed here, `-k log83-own-members` RED, four own mutants on the guarded read all killed. Its merge of `main` (`da792cc`) differed from a mechanical one only in the counts row, CI passed there and the Codex connector's last pass was clean. The worker's entry is below.
  - PR #92 (#87, lane 2) checked at `a2e428d`: the harness's own tests 28 passed; `-k log87-` 3 of 3, `-k mut87-` 12 of 12 and `-k mut78-rerun` 3 of 3 RED, tree clean, no process left. Deliberate call 1 holds (the check at the top of `_KeptTraceback.exception` ends no cycle: with it removed the suite ends in 5 seconds). Of seven own mutants on the harness four survived, all small; they are #93. The owner has said to merge it as it is.
  - Filed at the owner's direction: #87, #88, #89 (M1; one question for the owner), #90, then #93 (the harness's limit: four surviving mutants and two unheld branches; low) and #94 (a kept exception through a task group the framework runs, under a real server; low).
- **Decisions (the owner's, 2026-12-03):** #85, #86 and #91 merged; #92 to merge after it takes `main` in and the orchestrator checks that merge; #92 merges with its survivors filed, not fixed; a lane on the second machine for something small.
- **State:**
  - `main` is `6524aba` plus this entry: three migrations, one head (`003`); revision 001 was edited in place, once. Backend 3709 collected (3706 passed, 1 xfailed at `5021d33`, and #88's three tests). The harness has 726 cases. `REFERENCE_CURRENCY` is gone: a claim chooses the currency.
  - The second machine's lane: #88's worker has been asked to remove its worktree and branch there; its database is dropped and its Postgres container stopped. Nothing of the project's exists only on that machine.
  - Lane 2: #87's worker is merging `main` (`6524aba`) into PR #92 (the counts row becomes 741). Its worktree, branch and `serialbox_test_87` are kept. Its Codex passes are spent, so the orchestrator checks the merge commit itself.
  - Lanes 1 and 3 are free.
  - The second machine: the backend suite gives `main`'s count there. It has no git identity, its `gh` token cannot read the checks API, and `gh issue view --comments` fails there (`--json` works). A brief for it says so.
  - The orchestrator keeps a `v92` worktree and `serialbox_test_v92`.
  - Greptile posted on none of PRs #51 to #92. Whether it is still enabled is unchecked.
  - Stale local branches from earlier review rounds (`t3/review-brief…`, `t3/follow-review-brief…`) are still in the main checkout.
- **Waiting on the owner:**
  - From #58: the document records both request claims as `ui`, and #70's body says "`ui` or `api`, by how the request came". What makes any other write `api` is undecided.
  - #89's question. #62 (the docs site). #47's question. #39's two questions. #33's question, #27 and #11.
  - `docs/design.md` → Open, and the items carried from the entry of 2026-11-23 (in `.agents/handoff/2026-12.md`).
- **Next:**
  - When #87's worker hands back: check its merge commit against a mechanical merge, CI green, then merge #92 on the owner's word already given. Close out lane 2 and commit the worker's entry with its Merged line. Confirm the second machine's lane is closed out.
  - For a free implementer lane: #70 and #75 (both waited for #58), #82, #84, #93, #94, #60, #61. #82 and #93 edit `mutation_test.py`: after #92.
  - #26's body calls its person row "the first write to `audit_log`"; #86 wrote the first. #67 waits for its diagnosis brief. In M1, #49, #50, #53 and #56 are ready; #53 before #56.

## 2026-12-03 — Claude Code (Opus 5.5, worker, second machine) — #88: kept-exception tests for anyio's task groups and a subclass that replaces its members
- **Done:**
  - PR #91 (closes #88), opened at `6270fef`, CI green (Changes, Backend; the rest skipped by the classifier).
  - `backend/tests/test_kept_exceptions.py`: 3 tests (20 → 23).
    - `test_an_anyio_task_group_s_failures_are_each_named`: a real anyio task group; each member's type and frames, no placeholder, anyio's group message withheld; equal to Python's own traceback with the server's type lines.
    - `test_a_group_that_replaces_its_members_is_written_from_its_own`, for an `ExceptionGroup` and a `BaseExceptionGroup` subclass whose `exceptions` returns a decoy exception and a string. The record is written from the real members, without raising.
  - `log83-own-members` (`exc.exceptions` for the guarded read), naming the subclass test. The `log83-` group 9 → 10.
  - `main` (`5021d33`) merged in as `da792cc` (parents `6270fef`, `5021d33`); the counts row is 726. Re-run there: 726 cases; the two test files 27 passed; `-k log83-own-members` RED. The full suite was not re-run at `da792cc`.
- **Decisions:** the PR's Deliberate calls. Chiefly: the case stays in `log83-`; the subclass test's expected text is Python's traceback of a plain group (Python's own formatter reads `exc.exceptions`); asyncio backend only; no real server for anyio. No product, brief, spec or `AGENTS.md` change.
- **State:**
  - Backend 3546 passed, 1 xfailed at `6270fef` (`main`'s 3543 on this machine, 17 min 20 s). `-k log83-`: 10/10 RED. Negative control on `cea0ba2`: 3 red, 0 green.
  - The Codex connector's first pass clean at `6270fef`, its second and last clean at `da792cc`. Greptile silent.
  - `serialbox_test_88` dropped; this machine's `serialbox-db-1` stopped.
- **On the second machine:**
  - No git identity: commits use `-c user.name/user.email` with the repository's usual noreply address.
  - The `gh` token gets 403 on the checks API, so T3's PR watch failed; CI read from the Actions runs instead.
  - `gh issue view --comments` and `gh pr edit` fail on Projects (classic); use `--json`, and `gh api -X PATCH repos/…/pulls/N -F body=@file`.
- **Next:** proposed and since filed as #94: an anyio failure through Starlette's own task groups under a real server.
- **Merged** as `6524aba` on the owner's word, at `da792cc` (2026-12-03). The lane on the second machine closed out at the orchestrator's request.

## 2026-12-03 — Claude Code (Fable 5.2, design seat, lane 1) — #58: PR #86 at `8d9398c`, GO from the briefed round, waiting on the owner's sign-off
- **Done:**
  - PR #86 closes #58. The reference currency is chosen at the first claim, and no setting, template line, seed or default names one. Commits: the document (`1234a19`), `main` merged in, the code (`fe77581`), the answers to the first round (`91a2b15`), `main` (`730a5e2`) merged in again (`8d9398c`).
  - The document: `docs/schema.md` → `tenant_settings` (nullable, and what writes it), `oidc_login` (one column), the audit log (`audit_source`, five values; one operation has one actor; a request claim is `ui`), *What revision 003 changes*, invariant S17, rule map rows 6, 7 and 17, questions 25 to 29. `AGENTS.md` rule 17 and the brief's sentence on write sources name `host`.
  - The schema: revision 001 edited in place (nullable column, no seeded currency); revision 003 drops the `NOT NULL` on a database an earlier 001 built, adds `oidc_login.reference_currency`, widens `ck_audit_log_source`, adds `ck_audit_log_host_has_no_principal`.
  - The code: `app/services/tenant_settings.py` (the predicate and the write), `app/services/audit_log.py` (the first `audit_log` writer), S17 in `tenancy.create_principal`, the three claim paths (`POST /auth/setup`, the OIDC start and callback, `recovery reset-password --reference-currency`), `first_claim` on the session read, the field on both setup screens, `REFERENCE_CURRENCY` removed. `ingress_matrix.py`, `deployment_gate.py` and the e2e `setup` project name a currency when they claim.
  - Round 1, at `fe77581`: the orchestrator's check (one finding, `HANDOFF.md`) and the implementer seat's rule-by-rule check (six P3s, none inside the bar). All seven fixed in `91a2b15` and answered (issuecomment-7370462907).
  - Round 2, the briefed round (Codex), at `8d9398c`: GO, no findings (issuecomment-7377592972). Answered (issuecomment-7377713640), and the PR body's coverage record brought up to date. Nothing was pushed.
- **Decisions:** Deliberate calls 1 to 19 on PR #86; the briefed round would overrule none. Four go beyond the owner's answers: `ck_audit_log_host_has_no_principal`; `create_principal` refusing an administrator while the tenant has no currency; the predicate matching A to Z before upper-casing; `first_claim` on the anonymous session read. From round 1: the request schemas hold no presence rule for the currency, so the service alone refuses a claim that names none.
- **State:**
  - CI at `8d9398c`: all five checks passed. Backend 3706 passed, 1 xfailed; vitest 325; e2e 23 from empty. The Codex connector's two passes covered `fe77581` and `8d9398c` with no findings. Greptile did not post.
  - Three migrations, one head (`003`). The harness has 725 cases; this PR's 50 (`env58-*` 8, `cur58-*` 28, `env19-*` 9, five `db-*`) are all RED at `8d9398c`, re-run by the briefed round.
  - Not verified by anyone: the deployment gate on a host (its OIDC phase, TLS, backup and restore); the OIDC first claim against a real provider; the screen tests against `main`; the harness's other 675 cases.
  - Two notes from the briefed round, for M1:
    - `audit_log.image` writes the whole row, so the first audited row that holds a secret needs the exclusions `docs/schema.md` names.
    - `tests/conftest.py` deletes `audit_log` rows between tests, so a history test must observe repeated operations inside one test, before teardown.
  - `give_reference_currency` in `tests/conftest.py` is what a test calls before it creates an administrator directly.
  - Left on the machine: the worktree, the branch and `serialbox_test_58`.
- **Waiting on the owner:**
  - The sign-off on PR #86, with Deliberate calls 1 to 4 (the brief, rule 17, the spec, revision 001 edited in place).
  - From round 1's finding 3: the document now makes both request claims `ui`, which #70's "`ui` or `api`, by how the request came" does not yet say. What makes any other write `api` is undecided.
- **Next:** the owner's sign-off and merge of PR #86 at `8d9398c`. Then #70 and #26 build on the `audit_log` writer; #26's body still calls its person row "the first write to `audit_log`", and #86 writes the first.
- **Merged** as `5021d33` on the owner's word, at `8d9398c` (2026-12-03), with the owner's sign-off on the PR (issuecomment-7377762578). Lane 1 closed out by the orchestrator.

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
