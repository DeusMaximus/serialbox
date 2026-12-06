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

## 2026-12-06 — Claude Code (Opus 5.5, worker, lane 2) — #101: a change of issuer or sign-in mode ends the sessions and MCP grants the old binding opened
- **Merged:** PR #122 as `1c07bc9` on 2026-12-06, on the owner's word, at head `81dfc50`, after briefed round 2's GO there (Codex, GPT-6.1 Sol). #101 closed. The owner approved the fourteen Deliberate calls at merge. The orchestrator closed the lane: the worktree, the local branch and `serialbox_test_101`, `_101b` and `_101c` are gone.
- **Done:**
  - PR #122 (closes #101) is at `81dfc50`, one commit on `5b1d1ae`. The round-1 reply is posted: https://github.com/DeusMaximus/serialbox/pull/122#issuecomment-7440475565. The PR body is updated: What, the matrix, deliberate call 5 rewritten, calls 13 and 14, Tests, and the Coverage record.
  - **Finding 1 (P2), fixed.** `_purge_mcp_grants` in OIDC mode now ends every live grant record, token-id mapping and code it cannot read (another signing key's), alongside what names another issuer.
    - Only live rows are listed (`_keys`), so an expired row is never taken for an unreadable one.
    - An unreadable grant counts in `grants_purged` and gets its `auth.mcp_grant_revoked` row with no tenant and no client. An unreadable code counts in `codes_purged`. An unreadable mapping is counted nowhere.
    - A change of signing key alone now purges the old key's rows at the start that sees it.
    - The class is swept in call 5: `rebind-oidc` and the local-mode start delete whole collections, so they are not instances.
  - **Templates:** both say `OIDC_ISSUER` is written exactly as the provider's discovery document spells it.
  - **New tests:**
    - K1/A → K2/B → K1/A × {access, refresh, code};
    - a code alone takes the transactions;
    - an expired row is left to the cull;
    - an OIDC session of a principal whose issuer is NULL is revoked;
    - a code with no id_token goes;
    - assertions on the refresh token's own entry and on the presented token's mapping.
  - **Mutation cases:** 14 new `bind101-*` and 2 new `env101-*`; 5 sweep cases re-anchored. The harness has 976 cases.
- **Decisions:**
  - Unreadable rows are ended, and audited as above (call 5, which the reviewer overruled).
  - A code naming no issuer goes (call 13).
  - The spelling sentence is in both templates (call 14).
  - Finding 2 is not fixed here, per the orchestrator.
- **State:**
  - Full suite at `81dfc50`: 4268 passed, 1 xfailed. Ruff and the ingress check are clean.
  - Negative control on `main` (`b4a5d35`): 28 red / 161 green. The three restored-key tests go red as `200 == 401`.
  - Mutation: `bind101-`, `env101-` and `env60-`, 56/56 RED. The 14 older cases on `services/oidc.py` are 14/14 RED.
  - CI at `81dfc50`: all 5 checks passed.
  - Lane databases `serialbox_test_101`, `_101b` and `_101c` are left for the orchestrator. The scratch worktrees are removed.
  - Codex had no findings on its opening pass and was not asked again. Greptile has posted nothing.
- **Round 2 (after this entry was written):** GO at `81dfc50` with one new P3, a row that expires between the sweep's listing and its read is purged as unreadable. Filed as #125. Round 1's P3 is filed as #124.
- **Waiting on the owner:** the remedy for #124 (attribution kept outside the encrypted record, or an exception declared in rule 17), and whether `reset-password` ends a principal's MCP grants (#126). Both carry `owner`.
- **Next:** #124, #125 and #126 are filed and unstarted. Out of scope and untouched: #117 to #121. The remote branch `101-binding-change-ends-credentials` still exists on `origin`.

## 2026-12-05 — Claude Code (Opus 5.5, worker, lane 1) — #111: nginx's startup script judges each TRUSTED_PROXIES entry as the API does
- **Done:**
  - PR #113, closing #111. Merged by the owner as `8d9385b` at head `684d821`.
  - The script (`frontend/nginx/15-serialbox-server-names.envsh`):
    - Checks each `TRUSTED_PROXIES` entry against one grammar in POSIX `sh` before rendering it. The grammar is an IPv4 or IPv6 address, then optionally `/` and a decimal prefix in its family's range.
    - Refuses by position only, in the API's sentence: `TRUSTED_PROXIES entry N is not an IP address or a CIDR range`.
    - Has no stand-in word for an absent prefix (the round-1 `/none` P1).
  - `Settings._validate_trusted_proxies` holds the same grammar. `trusted_proxy_entries` in `app/config.py` trims ASCII's six whitespace bytes and skips empty entries without counting them.
  - Rule 20 has a paragraph on the startup script, and `.env.example` says a CIDR range takes a prefix length.
  - Tests in `tests/test_ingress.py`:
    - one 60-row corpus with literal verdicts, run through the whole script and through `Settings`;
    - the position-only refusal;
    - a refused entry never rendered, read in an `EXIT` trap because `dash` and busybox `ash` end the shell on the refusal;
    - a seeded 3,000-entry agreement test that calls `serialbox_is_trusted_proxy` directly.
  - `test_settings_errors.py` rows.
  - 41 `proxy111-*` mutation cases; two `file61` cases re-anchored. The harness has 928 cases.
  - Reviews:
    - Codex connector: one P1 (`/none`) at `43ba17c`, fixed at `25fb01b`. Its re-review was at `f5374bb`.
    - Briefed round 1 at `f5374bb` was **NO-GO**. Its P2 was IPv4-mapped hops, declined and filed as #117. Its P3 was the negative-control claim: 57 behavioural reds plus 1 red for a function `main` lacks. Six corrections followed: two comments at `f219dcd`, the rest in the PR body.
    - Briefed round 2 at `f219dcd` was **GO**, with two P3 wording follow-ups. The zone comments were fixed at `684d821`, in `config.py` and in the script. The T2 input wording was fixed in the body: three non-empty entries and an empty field.
  - Greptile posted nothing.
- **Decisions** (the owner approved Deliberate calls 1–4 and the rule 20 paragraph at merge):
  - `TRUSTED_PROXIES` now refuses, on both sides:
    - a netmask or host mask after the slash;
    - a zone, whatever the interface;
    - a leading-zero prefix (`/08`, which both parsers read);
    - `255.255.255.255` in its dotted spelling (the hex `::ffff:ffff:ffff` is accepted);
    - whitespace other than ASCII's six.
  - An existing `.env` holding a netmask, host mask or link-local zone now stops `api` and `web` at start, naming the entry by position.
- **State:**
  - At `684d821`: backend suite 4239 passed, 1 xfailed; mutation `proxy111-` 41 RED and `reset102-` 12 RED; ruff and `render_ingress.py --check` clean. CI was green at `f219dcd`.
  - T2 ran at `a9a9afd` (189 `ok`) and in the reviewer's run at `f5374bb` (186 `ok`), 0 failing in both. `ingress_matrix.py` reads no `TRUSTED_PROXIES`; the cause of the difference is unconfirmed.
  - No packaged stack or lane images are left. The orchestrator removes the worktree, the branch and `serialbox_test_111`.
- **Waiting on the owner:** what an IPv4-mapped address means for trust (#117).
- **Next:**
  - **#117:**
    - nginx tests a mapped hop such as `::ffff:192.0.2.1` against IPv4 networks. `app/ingress.py`'s chain walk keeps it as IPv6. The same configuration therefore resolves different clients: four reproduced rows, among them `192.0.2.0/24` and `::/0`.
    - This was on `main` before #111. It needs a decision on mapped peers and mapped networks, held through nginx and `IngressPolicy`.
  - **#110, `server_name`:**
    - The script's `serialbox: server_name …` line prints host entries whole, so `ALLOWED_HOSTS=pw-secret@app.example` and `WEB_BIND=pw-secret@x` land in `docker compose logs web`.
    - `ALLOWED_HOSTS=app.example;pw` reaches the `server_name` directive with its `;`.
    - #111 left `serialbox_add_name` and that echo alone. Follow this PR's pattern there: judge by the API's grammar first, refuse by position, and quote nothing.
  - **Proposal (not filed):** `app/ingress.py` splits `TRUSTED_PROXIES` with `split_csv`. It should use `trusted_proxy_entries`, so the API's ingress reads the list exactly as `Settings` and the script judge it. For every accepted value the two give the same list today (round 1 checked this), so this is consistency, not a live defect.
- **Merged:** PR #113 as `8d9385b` on 2026-12-05, at head `684d821`, on the owner's word, with Deliberate calls 1–4 and the rule 20 paragraph approved. The round-2 GO was at `f219dcd`; the orchestrator checked that `684d821` adds only the merge of `main` and comment changes in `app/config.py` and the script. Lane 1's worktree, branch and `serialbox_test_111` removed. In flight when this was committed: #110 (lane 1, `N=110`) and #101 (lane 2, `N=101`), no PR from either; each owes a briefed round. Open without a readiness comment: #115, #117, #118, #119, #120, #121.

## 2026-12-05 — Claude Code (Opus 5.5, worker, lane 2) — #102: reset-password refuses a principal with no sign-in name
- **Done:**
  - PR #116 at `83113b2`, closing #102. The code is at `743f02c`; `83113b2` adds only the testing doc's counts row and history paragraph. Merged by the owner as `69c0d53`.
  - `recovery_reset_password` refuses a principal with no sign-in name unless `--login-name` gives it one beside `--principal`. The refusal comes after the write gate and before any write.
  - `_name_for_its_password` gives the name. It refuses a name another principal holds (`LOGIN_NAME_HELD`, the server's sentence, not the unique key's error) and a name that differs from the principal's own (`LOGIN_NAME_DIFFERS`).
  - `recovery_principal`'s two refusals, and `rebind-oidc`'s unknown-id refusal, quote nothing typed (rule 20). `--principal`'s argparse type is `_principal_id`, a fixed sentence.
  - Tests in `tests/test_sign_in_changes.py`:
    - the headline refusal: 4 rows, no flag or `--principal` alone × local/oidc;
    - the both-flags success, by mode;
    - a 29-row literal matrix;
    - an unknown id, for reset and rebind;
    - a CLI echo test.
  - Against `067cad9`: 18 red, 31 green, each red for its intended reason.
  - 12 `reset102-` mutation cases, all RED on their one named test. The harness has 887 cases. The older `-k recovery` cases: 10 of 10 RED.
  - Reviews:
    - The Codex connector found nothing at `83113b2`. That was its one pass; there was no fix commit.
    - Greptile posted nothing.
    - The briefed round (GPT-6.1 Sol) gave **GO** at `83113b2`, with one P3 and three pre-existing notes. The author's reply is on the PR thread.
- **Decisions (Deliberate calls in PR #116; the reviewer overruled none, and the owner merged):**
  - A `--login-name` that differs from the principal's own is refused, not ignored.
  - `rebind-oidc`'s unknown-id sentence was changed in this PR.
  - argparse's `--principal` refusal is replaced.
  - `--login-name` alone on a name a user holds acts on that user, as before.
- **State:**
  - Backend: 4166 passed, 1 xfailed at `743f02c`; CI green at `83113b2`; ruff clean. No migration, no frontend change.
  - The packaged-stack leg (`docker compose exec api python -m app.auth.recovery …` and the provider network) is run by nobody: the tests drive the command in-process.
  - Lane 2's worktree and `serialbox_test_102` are left for the orchestrator to remove.
- **Waiting on the owner:** nothing from #102.
- **Next:**
  - #118 (P3, filed on the owner's word): pin `_name_for_its_password`'s canonicalisation. A mutant `name = login_name` survives the matrix (49 passed), because the matrix's names are already canonical. Add non-canonical variants (case, surrounding whitespace, a held name in another spelling) and a mutation case at the helper.
  - #119: argparse still echoes what was typed: `--older-than-days`, `--password-stdin=<value>`, unknown options, extra positionals, an unknown subcommand.
  - #120: a CRLF line on `--password-stdin` keeps its carriage return.
  - #121: `rebind-oidc` on a non-administrator; a rebind leaving two administrators unbound; a principal with no membership. None is reachable in M0.
  - #101 follows #102. It should decide whether a reset ends MCP grants: today the reset ends only that principal's browser sessions.
- **Merged:** `69c0d53` on 2026-12-05, at the owner's word, with the briefed round's GO at `83113b2`. #118, #119, #120 and #121 filed. Lane 2's worktree, branch and `serialbox_test_102` removed. #111 (PR #113) has a round-2 GO at `f219dcd` and is taking `main` in; #110 follows it, and #101 is free to start.
