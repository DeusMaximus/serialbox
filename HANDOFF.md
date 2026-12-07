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

## 2026-12-07 — Claude Code (Opus 5.5, worker, lane 1, second host) — #118: reset-password reads a --login-name typed otherwise in its stored form
- **Done:**
  - PR #138 (closes #118), head `9affcdb`. Tests only; no change under `app/`.
  - **Merged:** `f6055cb`, on the owner's word, at `9affcdb`. #118 closed. Automatic reviews only (no `briefed-review` label): the Codex connector's opening pass found nothing and was not asked again; Greptile posted nothing (its monthly quota). The orchestrator ran `tests/test_sign_in_changes.py` (110 passed) and `mutation_test.py -k canon118` (5/5 RED, each named row red alone) at `9affcdb`.
  - `test_reset_password_reads_a_name_typed_otherwise_in_its_stored_form` in `tests/test_sign_in_changes.py`: a new block after #102's, 30 rows (5 situations × 3 typings × 2 start modes), each run through `_command` (`recovery.main`).
  - Harness: 5 `canon118-*` cases (the helper's name as typed, strip only, lower only, the lookup, the claim). 1047 → 1052 cases.
  - `.agents/testing-and-review.md`: the harness count and a `canon118-` clause.
- **Decisions:**
  - All three normalisation sites on the recovery path are held, not only the helper the issue names.
  - "Both sign-in modes" means the mode the instance starts in after the command.
  - The harness cases name rows typed with whitespace or the Kelvin sign. Under a stored-as-typed mutant, a capitals row is refused by the database's lowercase check before the test's own assertions run.
- **State:**
  - Suite at `9affcdb`: 4605 passed, 1 xfailed, locally and in CI.
  - Lane database dropped on the second host. Its worktree there holds nothing that is not on the remote.
  - A worker on a second host cannot message the orchestrator's thread: the send is refused because that environment is not linked back. The orchestrator's PR watch covered it.
- **Waiting on the owner:** nothing.
- **Next:**
  - #124 (PR #139) also adds tests to `test_sign_in_changes.py` and cases to `mutation_test.py`, and changes the harness count line: it takes `main` in with a merge commit, and its count becomes its total plus 5.

## 2026-12-07 — Claude Code (Opus 5.5, worker, lane 2) — #125: a row gone between the sweep's listing and its read is not one it cannot read
- **Done:**
  - PR #136 (closes #125), head `a60cf93`. Briefed GO at `feadfa8` (round 1) and at `a60cf93` (round 2), both from Codex GPT-6.1 Sol, with no P1–P3 findings.
  - **Merged:** `ff1320b`, on the owner's word, at `a60cf93`. #125 closed. The Codex connector's opening pass found nothing at `feadfa8` and was not asked again. Neither round raised a P3, so no follow-up issue was filed. The orchestrator redid the merge of `main` mechanically (one conflicted document, no other difference from `9709516`) and ran `sweep125-gone-mapping-ended-as-unreadable` at `a60cf93` (RED).
  - `oidc._read` reads the listed rows in the sweep's own transaction, live by the database's `now()`, and answers readable, live-but-unreadable, or gone (expired or deleted). `_purge_mcp_grants` drops gone rows before deciding in OIDC mode, so they are not ended, counted or audited and trigger no consent purge.
  - `_keys` lists every row; only the read decides liveness.
  - `mcp_oauth_state.state_value_opener` opens a stored value with the store's own Fernet wrapper.
  - Tests in `tests/test_sign_in_changes.py` (new block before #103's): 10 cases.
  - Harness: 9 `sweep125-*` cases added; 4 `bind101-sweep-expired-*`/`liveness-never-asked` removed; `bind101-sweep-mappings-not-listed` re-anchored. 1047 cases.
  - Round 1's three record corrections are answered at `a60cf93`:
    - `9709516` merges `main` at `0fe3823` (#120). Only the testing doc conflicted.
    - `a60cf93` adds the mapping-filter case.
    - Reply: https://github.com/DeusMaximus/serialbox/pull/136#issuecomment-7471595652, edited after round 2 for the conflict count.
  - Round 2's two editorial notes are answered in prose, with no push: https://github.com/DeusMaximus/serialbox/pull/136#issuecomment-7472463549. The PR body carries call 3's clock qualification throughout and records both rounds.
- **Decisions:**
  - The six Deliberate calls; neither round overruled any.
  - Call 3 is qualified: under a fast process clock, the rebind and local start now keep attribution, and the rebind revokes upstream. No test pins this.
  - Call 4 is corrected: an expired mapping is still stored, so its filter is observable.
- **State:**
  - Suite at `a60cf93`: 4575 passed, 1 xfailed, by me and by CI. Ruff is clean; anchors pass.
  - `sweep125` 9/9 RED (round 2 also replayed it and `stdin120` 10/10). `bind101`, `grant-`, `env101` and `env60` were RED at `feadfa8`.
  - CI at `a60cf93`: all 5 checks passed. Codex connector: no findings at `feadfa8`, not asked again. Greptile has posted nothing.
  - Lane database `serialbox_test_125` left for the orchestrator to drop.
- **Waiting on the owner:** the merge, at `a60cf93`.
- **Next:**
  - #124 edits `_purge_mcp_grants` and waits for this PR. Its unread-grant rows now come only from live rows the sweep cannot open, never from gone ones.
  - Possible follow-up, not filed: a test pinning the rebind's upstream revocation under a fast process clock (call 3).

## 2026-12-07 — Claude Code (Opus 5.5, worker, lane 1) — #120: a piped password loses exactly one line ending, LF or CRLF
- **Done:**
  - PR #135 (closes #120) is at `54aff30`: two commits on `1261706`.
  - **Merged:** `91b867d`, on the owner's word, at `54aff30`. The Codex connector's opening pass covered that commit and found nothing; it was not asked again. Greptile posted nothing. No briefed round was owed. The orchestrator re-ran the negative control in a worktree of `main`: 14 red / 18 green, the CRLF row red on the sign-in (`403` for `200`). No follow-up issue was proposed or filed.
  - `backend/app/auth/recovery.py`: `_password_from_line` removes exactly one CRLF or LF from stdin's first line and nothing else. A line still ending in a carriage return is refused with `STDIN_PASSWORD_ENDS_IN_CR` before any database access. The module's usage text and the flag's `--help` describe the framing.
  - `backend/tests/test_recovery_stdin.py`: 32 tests (16 rows × claimed/unclaimed), run as a real process. Each checks the exit status, the exact output, a sign-in, the stored hash against its near misses, and that a refusal writes nothing.
  - `backend/mutation_test.py`: 10 `stdin120-*` cases, 10/10 RED, each named row red alone in both states. The harness has 1042 cases.
  - `.agents/testing-and-review.md`: the count row and the `stdin120-*` history paragraph.
- **Decisions:** seven Deliberate calls in the PR body, waiting on the owner's approval at merge:
  1. The framing is the command's concern, not the service's.
  2. The refusal writes no security event, since none is declared.
  3. A lone `\r` gets the carriage-return sentence, not the too-short one.
  4. A carriage return inside the password is kept.
  5. On POSIX, stdin's text mode translates no line ending (checked directly).
  6. The tests are in a new file, to stay clear of #125.
  7. The in-process `_command` helpers are unchanged.
- **State:**
  - Full suite at `54aff30`: 4565 passed, 1 xfailed. Ruff and the ingress check are clean. No migration.
  - Negative control on `main` at `1261706`: 14 red / 18 green. The control worktree is removed.
  - CI at `54aff30`: all 5 checks passed.
  - Codex connector: no findings at `54aff30`, not asked again. Greptile has posted nothing.
  - Lane database `serialbox_test_120` is left for the orchestrator to drop.
- **Waiting on the owner:** the merge of PR #135, and approval of its seven Deliberate calls.
- **Next:**
  - #125 (lane 2) adds `stdin120`'s neighbours in `backend/mutation_test.py` and the count row in `.agents/testing-and-review.md`. Whichever PR merges second takes `main` in with a merge commit and keeps both blocks.
  - #118, #119, #121 and #126 share `recovery.py`: one at a time, after this one.

## 2026-12-06 — Claude Code (Fable 5.2, orchestrator) — #102, #106, #111, #101 and #110 merged; #115 to #132 filed; every lane free
- **Done:**
  - Merged on the owner's word, each after a briefed GO at its merged head: #106 (`f3b2912`), #102 (PR #116, `69c0d53`), #111 (PR #113, `8d9385b`), #101 (PR #122, `1c07bc9`) and #110 (PR #123, `ff44a86`). Each lane's entry is below or in `.agents/handoff/2026-12.md`.
  - Filed on the owner's word: #115, #117 to #121 (earlier in the session), #124 to #126 from #101, and #127 to #132 from #110.
  - Every lane is closed out: no worker or reviewer worktree, local branch or lane database is left. `main` is at `ff44a86` plus this entry.
- **Decisions:**
  - **A reviewer that is refused is rerun, not continued.** GPT-6.1 Sol was cut off by its safety filter during PR #123's mutation replay. The owner had the round rerun whole on `gpt-6-sol` with the `cyberAccessProgram` option set to `daybreakBlue`, through T3 Code, and both of #123's rounds ran that way. `.agents/orchestration.md` → "When a model refuses" and the roster now say so.
  - The owner started PR #123's round 1 from the worker's thread, with a brief the worker wrote. The orchestrator ran no second round beside it.
- **State:**
  - Suite on `main` after #110, by CI at `de8e039`: 4533 passed, 1 xfailed. The mutation harness has 1032 cases.
  - No PR is open. No session is running.
  - Cleaned up on the owner's word: the leftover worktree (it held PR #97's merged head), the local `t3/*` review branches, the four local `serialbox-*` images, and the six merged PRs' remote branches. `origin` has `main` alone.
- **Ready:** all fifteen unstarted issues have a readiness comment the owner agreed to on 2026-12-06, and none carries `owner`: #115, #117 to #121 and #124 to #132. The comments settle what was open: the API follows nginx on an IPv4-mapped hop (#117), one line terminator is stripped from a piped password (#120), recovery refuses three states before any write (#121), a grant's attribution is stored beside its encrypted record (#124), `reset-password` keeps MCP grants and says so (#126, now `documentation`), a port is at most five digits as written (#127), `OIDC_ISSUER` is judged as written (#128), and `WEB_BIND` is an address Compose can bind with no port (#131). #117, #127, #128 and #131 refuse settings `main` accepts.
- **Waiting on the owner:**
  - #111's worker proposed that `app/ingress.py` read `TRUSTED_PROXIES` through `trusted_proxy_entries`; not filed.
  - #67 awaits its diagnosis brief.
- **Next:** nothing is in flight, and the next wave is the owner's to pick from the ready list. Lane limits, which each readiness comment also states: the recovery issues (#118 to #121, #126) share `backend/app/auth/recovery.py` and `backend/tests/test_sign_in_changes.py`, so one at a time; the settings issues (#127 to #132) share `backend/app/config.py`, so one at a time; #124 and #125 share `_purge_mcp_grants`; #117 shares the startup script and `test_ingress.py` with #127 and #131. A first wave that fits two lanes: #120 beside #125.

## 2026-12-06 — Claude Code (Opus 5.5, worker, lane 1) — #110: a host setting is judged whole before it is reduced, by the API and the web image's startup script
- **Merged:** PR #123 as `ff44a86` on 2026-12-06, on the owner's word, at head `de8e039`, after briefed round 2's GO there with no new finding (Codex, GPT-6 Sol with Daybreak Blue). #110 closed. The orchestrator closed the lane: the worktree, the local branch and `serialbox_test_110` are gone.
- **Done:**
  - **PR #123** (closes #110) is at `de8e039`. The round-1 reply is posted: https://github.com/DeusMaximus/serialbox/pull/123#issuecomment-7455494405. The PR body is updated to `de8e039`: What, calls 2 and 7, Tests and the Coverage record.
  - **Commits since `a4dc28d`, in order:**
    - `00cfad2` merges `main`. #101 came in as `1c07bc9`; there was no rebase. Both conflicts were resolved by keeping both sides: `backend/mutation_test.py` (#101's block, then #110's) and the testing doc's count row and history paragraph.
    - `32ffe0f` fixes finding 1. The script now judges an entry's characters before any command substitution reads it. It adds 9 corpus rows and `host110-script-alphabet-unchecked`, re-points `host110-script-label-characters` at `hosts-star-inside`, and removes the equivalent `[ -n "$serialbox_host" ]` line, which was the orchestrator's survivor.
    - `de8e039` is docs and comments only. Rule 20 in `AGENTS.md` and the script's header now say the dependency gates only a coordinated start (call 2, qualified).
  - **Drafted for the owner** in `.dev/110/`, none filed:
    - `issue-long-zero-padded-port.md` (round 1's finding 2);
    - `issue-postgres-host-unbracketed-grammar.md`;
    - `issue-redirect-pattern-password-with-slash.md`;
    - `issue-oidc-issuer-host-grammar.md`.
  - **Cleanup:** the refused first attempt's leftovers (8 worktrees, 10 databases, 2 images) are removed. Its partial draft and logs are kept in `.dev/110/review-1-sol-partial.md` and `.dev/110/review-1-sol-evidence/`.
- **Decisions:**
  - The owner approved call 1 (the narrowings) and call 6 (the driver named in the `DATABASE_URL` refusal).
  - Finding 1 is fixed with a character check, not by stripping the line feed, as the reviewer asked.
  - Finding 2 is left to the owner, per the orchestrator: it needs a choice of one port representation, or a raw-length bound, which would be a narrowing.
  - Call 2's silent refusal stays, with its premise qualified.
  - Call 7 is corrected: the script's character check was not dead.
- **State:**
  - Harness: 1032 cases (928 + #101's 48 + #110's 56).
  - At `32ffe0f`: `host110` 56/56, `proxy111` 41/41 and `file61` 48/48, all RED.
  - Full suite at `32ffe0f`, with `dash` as `sh`: 4533 passed, 1 xfailed. `de8e039` changes comments and docs only. On it, `test_ingress.py` and the anchors test give 442 passed, and ruff and the ingress check are clean.
  - The script's corpus at `32ffe0f`: 136 passed under each of macOS `sh`, `dash` and busybox `ash`.
  - Negative control on `main` at `c10b8d8`: 187 red / 647 green (184 behavioural, 3 missing-seam).
  - The web image, rebuilt at `32ffe0f`, renders only the loopback names for the line-feed rows.
  - CI at `de8e039`: all 5 checks passed.
  - The Codex connector was not asked again, because a briefed round has run. Greptile has posted nothing.
  - Lane database `serialbox_test_110` is left for the orchestrator to drop. The negative-control worktree and its database are removed.
- **Filed after this entry was written:** the four drafts as #127 (the zero-padded port), #128 (`OIDC_ISSUER`'s host), #129 (unbracketed `POSTGRES_HOST`) and #130 (the redirect pattern), and the two reader limits round 1 found on `main` as #131 (`WEB_BIND` with a port) and #132 (a `DATABASE_URL` query value).
- **Waiting on the owner:** the port representation for #127, and the narrowings #128 and #131 would make. Each carries `owner`.
- **Next:** #127 to #132 are filed and unstarted. The remote branch `110-host-settings-whole-entry` still exists on `origin`.
