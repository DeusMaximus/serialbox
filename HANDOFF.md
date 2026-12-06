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

## 2026-12-05 — Claude Code (Opus 5.5, worker, lane 2) — #106: a mutation case naming several tests owes a kill by each
- **Merged:** PR #114 as `f3b2912` on 2026-12-05, at head `8694c73`, on the owner's word. #106 closed. The Codex connector's one pass (`8694c73`) found nothing; no briefed round. The orchestrator judged `url75-caller-hard-codes-the-port` three ways at that head: RED as written, BLIND with a named test added that cannot see the mutant, RED again as an `AnyOf`. Proposed to the owner and not filed: when a case's `-k` does not select one of several named tests, BLIND says that test "passes against the mutant" though it never ran (read from the code, not run). Lane 2's worktree, local branch and databases are gone. In flight when this was committed: #111 (lane 1), PR #113 at `43ba17c`, back with its worker for a failed Backend job and the Codex connector's P1; it needs `main` merged in again and then its briefed round. #110 depends on #111.
- **Done:**
  - PR #114 at `8694c73`, closing #106. `main` (`18e88ad`, with #84) is merged in as `c73e322`. CI is green, and the Codex connector found nothing at `8694c73`. Greptile posted nothing.
  - `judge()` and `_verdict()` now run the named tests of a case naming several alone after any kill, without `-x`. A named entry that nothing failed under reads BLIND, fails the run and is named.
  - `AnyOf(tests, why)` means "any one of these". The anchors test refuses an `AnyOf` of fewer than two tests, one with no reason, and a case that expects a hang while naming several tests in a plain tuple.
  - 17 new `mut78-` cases. `mut87-rerun-hang-unread` names a second test. The harness now has 875 cases, and the counts row and the named-tests paragraph in `.agents/testing-and-review.md` are updated.
  - The 90 cases (plus two new ones) gave 90 RED and 2 BLIND, both on `url75-` cases through `test_the_api_sees_the_address_web_publishes`, which Compose keeps from ever seeing a blank port or the default. It is dropped from both cases' names with the reason in a comment, and both are RED at `8694c73`.
  - The harness's other 43 cases are RED. `redact-context-custom-words` reads BLIND with the pre-#105 test file and RED with today's.
- **Decisions (the owner's at merge, listed under Deliberate calls in PR #114):**
  - The new verdict is named BLIND.
  - `AnyOf`'s reason is a field, not only a comment.
  - A case that expects a hang may not name several tests in a plain tuple.
  - When every named test passes alone, the verdict stays WRONG.
- **State:**
  - The backend suite passes on the merged tree (4130 passed, 1 xfailed), and ruff is clean.
  - The 90-case run was made at `08f44e2`, before the merge; the affected cases were rerun at `8694c73`. Nobody has run all 875 cases end to end.
- **Waiting on the owner:** nothing from #106.
- **Next:** none from #106. The `ci-*`, `login-*`, `pw-*` and `tokname-*` cases still name no test, a proposal not yet put to the owner.

## 2026-12-05 — Claude Code (Opus 5.5, worker, lane 1) — #84: log hygiene goes in before `app.main` imports anything else
- **Merged:** PR #112 as `fac7667` on 2026-12-05, at head `60edf54`, on the owner's word, with rule 20's narrowed known limit and the E402 exemption approved at merge. #84 closed. The Codex connector's two passes (`41aa889`, `60edf54`) found nothing; no briefed round. No follow-up issue filed. Lane 1's `serialbox_test_84`, worktree and local branch are gone. In flight when this was committed: #106 (lane 2) and #111 (lane 1, `N=111`), no PR from either; readiness comments posted on #84, #106, #110 and #111, and #110 depends on #111. The orchestrator's entry of 2026-12-04 below holds the rest of the live state.
- **Done:**
  - PR #112 at `60edf54`, closes #84. `app/main.py` installs the log hygiene as its first statement; `pyproject.toml` lifts E402 for that file alone. `app/log_hygiene.py` imports no other `app.*` module at its top: `kept_method` keeps its name as a wrapper that imports `app.auth.registry` when first needed, and `_tool_name` and `_findings` import their `app.refusals` names inside. Rule 20's paragraph on what the process writes outside the logging module, and its known limit, are narrowed.
  - Measurement, in the PR body: on `main`, `FASTMCP_LOG_LEVEL=<value> uvicorn app.main:app` printed pydantic's error with the value; at the head it writes the server's sentence, frames and `ValidationError: <omitted>`. FastMCP's `Settings` is the only library settings object built while `app.main` imports.
  - Tests: 6 new in `tests/test_outside_logging.py` (43 in the file). Against `main`'s code, 4 red for the intended reason and 2 green (the controls).
  - Mutation: 4 `log84-` cases, each red on the one test it names. The 56 older cases on the log hygiene file are all red. Counts row 858.
  - Round 2, the orchestrator's finding: nothing held the install as `app.main`'s first statement when one of the app's own modules was imported above it. Fixed at `60edf54` with `test_the_install_is_app_main_s_first_statement` and `log84-app-module-above-install`.
  - Codex connector: no findings at `41aa889` (PR opened), none at `60edf54` (`@codex review`, its last pass). Greptile posted nothing. CI green at `60edf54`.
- **Decisions:** the install moves. It is a statement at the top of `app.main`, not a side-effect import. The other `app.*` modules are imported when first needed rather than moved. All are in the PR's Deliberate calls. No briefed round, with the orchestrator's agreement.
- **State:** backend 4,120 passed, 1 xfailed at `41aa889`. At `60edf54` the outside-logging and anchors tests pass (48) and `-k log84-` kills 4 of 4; that round touched no app code, so the full suite was not re-run there. ruff clean; no migration; no frontend change.
- **Waiting on the owner:** nothing.
- **Next:** if #106 or #111 merges after this, it takes `main` in: `mutation_test.py`'s appended cases, the counts row and the "Mutation testing" history paragraph may conflict.
