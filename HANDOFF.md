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

## 2026-12-09 — Claude (Opus 5.5), lane 2 worker — #127 a port is at most five digits as written
- **Merged:** PR #155 at `f25ddad` (a merge of `main` at `246cfd0` into `6bb8925`, which the orchestrator replayed: it differs from a mechanical merge only in `backend/mutation_test.py` and the counts row), squashed to `b3c5995` on the owner's word on 2026-12-10. #127 is closed. The owner approved the stricter-policy list, the rule 22 sentence as written and `WEB_PORT`'s inclusion. Filed on the owner's word: #163 (an IPv6 origin never matches), #164 (FastMCP's guard keeps a terminal dot), #165 (a host spelled as no browser sends it), #166 (a padded redirect port never matches the normalised callback), all M0, and a comment on #132 for `DATABASE_URL`'s query and the `PG*` environment ports.
- **Done:**
  - PR #155 (closes #127), head `6bb8925` at review; `main` at `dca528a` merged in as `ec98ecc`.
  - `hostnames.is_port` bounds the raw text at five digits before `int()`, and the web image's `serialbox_is_port` does the same.
  - Every setting that holds a port now judges it, on the text its own reader converts: ALLOWED_HOSTS, WEB_BIND, PUBLIC_BASE_URL, ALLOWED_ORIGINS, OIDC_ISSUER, the redirect patterns' literal port, DATABASE_URL's authority port, POSTGRES_PORT and WEB_PORT.
  - New rule 22 sentence in `AGENTS.md`.
  - 19 `port127-` mutation cases; 10 cases re-anchored, 2 retired, 3 re-pointed. The harness holds 1194 cases after both of this wave's merges.
  - Codex connector: no findings at `3425d9d`. Briefed round 1: GO at `6bb8925` with two P3s, answered without a push.
- **Decisions:**
  - WEB_PORT is included in the bound although the readiness list omits it.
  - The whole `is_port` predicate applies to OIDC_ISSUER, POSTGRES_PORT, DATABASE_URL and the redirect literal. Round 1 corrected the rationale: this is a stricter policy that refuses some spellings that worked before (`+5432`, `54_32`, a spaced port, non-ASCII digits, and a database port of 0). The PR body lists them under Deliberate calls.
  - The origin tests leave IPv6 and terminal-dot hosts out of the whole-decision comparison, because of two existing defects (#163, #164).
- **State:** CI green at `f25ddad`; suite there 5334 passed, 1 xfailed. Lane database, images and containers removed; worktree and branch removed by the orchestrator. No migration.
- **Waiting on the owner:** nothing.
- **Next:** rule 22's sentence holds for authority ports and the web image's script, not for the paths in #132's comment, until #132 lands. #163 to #166 and the other settings issues share `backend/app/config.py`.

## 2026-12-09 — Claude Code (Opus 5.5, worker, lane 1) — #121: recovery refuses a principal it would leave unable to sign in
- **Merged:** PR #156 at `7c8a5fb`, squashed to `246cfd0` on the owner's word on 2026-12-10. #121 is closed. The owner approved call 1 (the other-administrator check counts every tenant). Filed on the owner's word: #159 (the refusal snapshot's missing tables and columns; M0), #160 (a rebind that acts on nobody still ends every session and grant; M0), #161 (a misleading "already claimed"; M1) and #162 (two administrators left unbound in OIDC mode can't be bound; M1).
- **Done:**
  - PR #156 (closes #121), head `7c8a5fb` (merges `main` at `dca528a` into `f8b09cb`). `app/services/auth.py`: `recovery_principal` refuses a named principal with no membership (`NO_MEMBERSHIP`, via `_with_a_membership`). `app/services/oidc.py`: `recovery_rebind_oidc` refuses a target that is not an administrator (`NOT_AN_ADMINISTRATOR`) and, in OIDC mode, any target while another administrator in any tenant has no binding (`ANOTHER_ADMINISTRATOR_UNBOUND`); both under the write gate, before any write. `app/auth/recovery.py`: a success's message names the next step for the mode (`RESET_NEXT`, `REBIND_NEXT`).
  - Tests in `tests/test_sign_in_changes.py`, 92 new: 38 refusal rows (both modes, two tenants, a snapshot of their own), the 48-cell sweep that does what each success message says, the claim's every-tenant count, the counts-only-other-administrators test, the default target that is a user, and a write-gate ordering test.
  - 23 `way121-` cases, all RED at both heads. `.agents/testing-and-review.md`: counts row and case list.
  - Briefed round 1 (Codex, GPT-6.1 Sol) at `7c8a5fb`: GO, one P3. Answered on the PR (no push). The P3 was reproduced at `7c8a5fb` (38 passed under the mutant). The PR body was corrected where it said the refusal tests show nothing is written, and its Coverage record gained round 1 and the known limit that the success report assumes the command and the API share `AUTH_MODE`.
- **Decisions:** seven deliberate calls in the PR body. The ones a reviewer is likeliest to test: the other-administrator check counts every tenant, because the claim does; it holds in OIDC mode only, as settled; a success's message depends on the mode; `reset-password` on a user still succeeds.
- **State:** CI green at `f8b09cb` and `7c8a5fb`. Local suite at `7c8a5fb`: 5147 passed, 1 xfailed; ruff clean. Negative control on `main`: 79 red / 13 green among the new tests, the file's 193 others green. The Codex connector's opening pass at `f8b09cb` had no findings; Greptile none (quota). Lane 1 database dropped. No migration. Worktree and branch removed by the orchestrator.
- **Waiting on the owner:** nothing.
- **Next:** #153, #158, #126 and #159 share `tests/test_sign_in_changes.py`.

## 2026-12-09 — Claude Code (Opus 5.5, worker, lane 1, the second host) — #144: a tool is held by the function it was made from; round 1 GO
- **Merged:** PR #152 at `7ff01b2`, squashed to `ca86232` on the owner's word. #144 is closed. Filed on the owner's word: #157 (a same-task test that `_CALLED` is cleared, and a `decl144-` case for the reset mutant; M1) and #158 (#119's argparse-template test fails on an older 3.12 patch release; M0).
- **Done:**
  - PR #152, head `7ff01b2` (a merge of `main` at `75e489c` into the branch). `app/mcp.py` holds each tool as a `HeldTool`: its function, by identity, with the constants its arguments declare and their names.
  - `ArgumentRefusals` resolves the tool a call runs and sets `_CALLED` for the call. The refusal and the record FastMCP keeps beside it show only that tool's own constants. Nothing is shown for a tool the snapshot doesn't hold, for a call that names a version, or outside a dispatched call.
  - Six tests in `tests/test_declared_only.py`; nine `decl144-*` mutation cases; four #64/#67 cases re-anchored; one sentence in rule 20; the harness at 1154 cases.
  - Answered briefed round 1 on the PR and recorded it in the Coverage record.
- **Decisions:**
  - "The same tool" is the function, not the component object (`_identity`).
  - The kept record is rendered per call, not against every declared tool at once. This also fixes the sibling where a late tool under a new name kept another tool's constant.
  - A call that names a version fails closed.
  - Known window, listed in the PR: a tool replaced between the two lookups inside one call. Known limit, from the review: a bound method accessed anew, or a newly built `partial`, is not held.
- **State:**
  - CI green at `7ff01b2` (5055 passed, 1 xfailed). Codex's opening pass at `9dbcbaf` had no findings, with no re-review.
  - Briefed round 1 (Codex, GPT-6.1 Sol) is GO at `7ff01b2`, with no P1 to P3 findings. The orchestrator replayed the merge of `main` (it differs from a mechanical merge only in the two conflicted files) and killed a mutant of its own.
  - On the second host the local suite fails one #119 test on CPython 3.12.3 (#158). It fails the same way on `main` there, and CI on a later patch release passes.
- **Waiting on the owner:** nothing from this issue.
- **Next:**
  - #155 (#127) and #156 (#121) take `main` at `ca86232` in before their briefed rounds: the harness's counts row conflicts.
  - On the second host: this branch's worktree (clean, at `7ff01b2`) and #118's remain. `serialbox-db-1` is stopped, and only the main checkout's `serialbox` database is in it.
  - A thread on the second host cannot message the orchestrator's thread (environment not linked): read its final message instead.

## 2026-12-09 — Claude Code (Opus 5.5, worker, lane 1) — #119: the recovery command's parser refuses in the server's sentences
- **Done:**
  - PR #151 (closes #119), head `5a1ac55`. `backend/app/auth/recovery.py`: `_Parser`, one `argparse.ArgumentParser` subclass for the command and its five commands (`add_subparsers` makes them of the parser's class). Its `error` never writes argparse's message: it reads which refusal it is from argparse's fixed text and writes the refusing parser's usage line and a server sentence, naming an argument only as declared. Its `parse_args` chooses between the unknown-option and extra-argument sentences. `allow_abbrev=False` everywhere. `--older-than-days` now uses `_days` (not a whole number; below 1; past what `timedelta` and the calendar can count back). `main` builds through `build_parser()`.
  - **Merged:** `386d3dc` on 2026-12-09, on the owner's word, at `5a1ac55`, with rule 20's new paragraph. The Codex connector's opening pass was clean at that head. Briefed round 1 (GPT-6.1 Sol) was GO at that head with one P3 and one correction to the coverage record's prose, both answered on the PR with no push. The P3 is filed as #153 (nothing holds what an accepted `--older-than-days` value becomes) and the worker's proposal as #154 (`AUDIT_RETENTION_DAYS` has no upper bound), both M0. The orchestrator ran the command with a placeholder in twelve refused positions at the head (none quoted) and three on `main` (all quoted). Lane 1's worktree and branch are removed.
  - Tests in `tests/test_sign_in_changes.py` beside `test_the_command_quotes_nothing_typed_into_a_flag`: 75 real-process rows, 6 `--help` rows against `tests/fixtures/recovery_help/*.txt` (`main`'s output at 80 columns), a literal table of all 38 argparse message templates checked against argparse's source, and every refusal template handed to `error` on all six parsers.
  - 19 `parse119-` cases (1145 in all), all RED; `reset102-principal-flag-quoted` still RED. `AGENTS.md` rule 20: a paragraph on the recovery command's parser. `.agents/testing-and-review.md`: counts row and case list.
- **Decisions:** the bound on `--older-than-days` (`main` crashed with a traceback quoting the number above 999,999,999); "unknown option" and "extra argument" keep the top-level parser's usage line as on `main`. All seven calls are in the PR body, and the round overruled none.
- **State:** backend suite at `5a1ac55` 5049 passed, 1 xfailed (the worker's, CI's and the reviewer's runs agree); ruff clean. Negative control on `main`: 66 red / 17 green, of which 65 reds are behavioural and one is a missing symbol. Lane databases dropped. No migration.
- **Waiting on the owner:** nothing.
- **Next:** #121 is the next recovery issue. #153 shares `tests/test_sign_in_changes.py` with #121 and #126. #154 is a settings issue (`backend/app/config.py`), so it runs beside none of #127 to #132 and #149.

## 2026-12-09 — Claude Code (Fable 5.2, orchestrator) — #117 and #115 merged; #149 and #150 filed; every open issue but #11 has a milestone; every lane free
- **Done:**
  - **Merged, each on the owner's word:** #117 (PR #148, `f971be1`) and #115 (PR #147, `a66ff04`). Their entries are below.
  - **Filed** on the owner's word, from #148's briefed round, both M0, `bug` and `briefed-review`: #149 (the API's own start hides a startup refusal's sentence behind the uncaught-exception record) and #150 (a dotted `255.255.255.255` in `X-Forwarded-For` is a client to the API and an unreadable hop to nginx).
  - **Milestones**, sorted with the owner by one question, whether the alpha waits on it: #119, #121, #127 to #133 and #142 to #144 are M0 (defects in what M0 built); #146, #126, #134, #62 and #145 are M1. #11 stays unassigned: the owner placed it after M1 and has not chosen which.
  - The M0 milestone's description no longer says CI is sized for a private repository.
- **Decisions:**
  - **A refused review round is rerun on the refusal fallback without asking,** and reported afterwards (the owner, 2026-12-09; `.agents/orchestration.md` → "When a model refuses"). Refused work on an issue still goes to the owner first: there has been no case yet, and the owner wants to decide how to handle the first one.
  - #117 and #115 shared a wave although both Scopes name `backend/mutation_test.py`: one appended a block of cases and the other changed the verdict functions, and each brief said which part the other owned. The only conflict at the second merge was the counts row in `.agents/testing-and-review.md`. The owner was told and did not object.
  - #147 merged one merge of `main` past its second Codex pass, on the orchestrator's replay of that merge (`git merge-tree`): the commit differs from the replay only in the resolved counts row.
- **State:**
  - `main` is `a66ff04` plus this entry. Nothing is in flight: no open PR, no worker lane, no lane database, no worktree, no branch but `main`.
  - M0 has fourteen open issues: #119, #121, #127 to #133, #142 to #144, #149, #150.
  - `gh pr merge --auto` waits on the ruleset's four checks and merged both PRs at once, since they were already green.
  - Greptile's free tier is out of quota for the month: a PR with no Greptile comment is expected.
  - The second host still has #118's worktree, which holds nothing GitHub lacks.
- **Waiting on the owner:**
  - Which wave starts next (the orchestrator proposed #119 with #127).
  - Readiness comments, to be drafted and agreed before they can start: #144, #149, #150. #133's body already has its Depends on, Scope and Acceptance. #142 and #143 were listed as ready on 2026-12-07 on their bodies' Expected, Tests and Scope sections; they have no Depends on or Acceptance line, so give each the lines it lacks before it starts.
  - A milestone for #11.
- **Next:** M0 first. Recovery, one at a time (they share `backend/app/auth/recovery.py`): #119, #121. Settings, one at a time (they share `backend/app/config.py`): #127 to #132; #127 and #131 also edit the startup script and `tests/test_ingress.py`. Ingress, one at a time, and not beside #127 or #131: #133, #150. #142 and #143 share `_purge_mcp_grants`, so one at a time. #149 touches `app/main.py`, `app/log_hygiene.py` and `app/config.py`, so not beside a settings issue. #144 stands apart from all of these.
