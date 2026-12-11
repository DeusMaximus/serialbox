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

## 2026-12-11 — Claude (Opus 5.5), lane 2 worker — #149 the API's start shows a settings refusal
- **Done:**
  - PR #172 (closes #149), head `8f01f66`, branch `149-startup-refusal-shown`.
  - **Merged:** `3e4d5e3` on 2026-12-11, on the owner's word, at `8f01f66`, rule 20's two sentences approved with it. Briefed round 1 (GPT-6.1 Sol) was GO with one P3, filed as #174 (pydantic's own type errors in the start matrix). #175 filed from the author's follow-up measurement (`--reload` and `--workers N`: a child's uncaught exception bypasses the hook). The orchestrator ran one recognition mutant and one refused start at the head. Worktree and branches removed.
  - `app.main` builds `Settings` before the app and passes that `ValidationError` to the log hygiene. The uncaught-exception hook recognises that exact object and writes one record: the server's sentence plus the refusal's text.
  - Rule 20's text updated.
  - 58 start rows run through the shipped command, plus controls and 12 `start149-` mutation cases; the harness holds 1216.
  - CI green. Codex connector clean at `8f01f66`.
- **Decisions:** the seven Deliberate calls in the PR body. Finding 1 is accepted as a follow-up, not fixed in this PR.
- **State:**
  - Suite 5495 passed, 1 xfailed, at `8f01f66`.
  - Lane database dropped; Compose project and images removed.
  - No migration.
- **Waiting on the owner:** whether pydantic's documentation link, which the refusal's text now puts in the api's log (and which PR #172's body quotes as recorded output), gets an allowance sentence in rule 23. It appears in no tracked file.
- **Next:**
  - #174 and #175.
  - Never edit a lane's `.env` while its mutation harness runs: the harness's subprocesses read it.

## 2026-12-10 — Claude (Opus 5.5), lane 1 worker — #142 a stored value Python cannot parse never stops a purge
- **Done:**
  - PR #167 (closes #142), head `29a7e02`, branch `142-unparsable-attribution`.
  - **Merged:** `45e4de7` on 2026-12-11, on the owner's word, at `29a7e02`, the rule 17 clause approved with it. Briefed round 1 (GPT-6 Sol) was GO at `7a72533` with one P3, filed as #169; round 2 (GPT-6 Sol) was GO at `29a7e02` with no findings. Round 1's first run, on GPT-6.1 Sol, was refused and rerun on the fallback. The orchestrator replayed the merge commit `b774606`: it differs from the mechanical merge only in the counts row. Worktree and branches removed.
  - `parse_stored` (`app/auth/mcp_oauth_state.py`) is the one catch for `ValueError` and `RecursionError`. Three readers in a purge's transaction parse through it: `state_value_opener` (the whole value), `oidc._attributions` (the attribution) and `oidc._code_issuer` (a pending code's id_token payload; Scope widened by the owner after round 1).
  - Rule 17's clause updated in `AGENTS.md`.
  - 32 new test runs in `tests/test_mcp_oauth_tenancy.py`. The code's payload is driven through the fake provider's callback.
  - 5 `unparse142-*` mutation cases, all RED; the harness holds 1204.
  - `main` at `55ce12c` merged in as `b774606`; only the counts row needed a hand edit.
- **Decisions:**
  - A row Python can't parse is unreadable as a whole, even under its own key.
  - A start with nothing changed ends a damaged grant (`tenant=unknown`).
  - An unparsable code payload reads as no issuer, which ends the code under the existing contract.
  - The catch names two exceptions.
  - Mutants spell `__import__("json").loads`, since `oidc.py` no longer imports `json`.
- **State:**
  - Codex connector: no findings at `7a72533`; no re-review asked.
  - CI required checks green at `29a7e02`; local suite 5366 passed, 1 xfailed. No migration.
  - Lane databases dropped.
  - **The dev database was rebuilt during round 2** (orchestrator's note). A reviewer's scratch test outside `backend/tests/` imported app modules before the suite's fixture set the lane URL, so its migrations fixture took the dev database down to base and back to head on 2026-12-10. It holds the seed rows only and reads as unclaimed. What it held before is not known and is not recoverable. The owner has been told; a guard is proposed, not yet decided.
- **Waiting on the owner:** whether to add a line to the review brief template about scratch tests and the database URL, and whether to file an issue for a fixture guard that refuses to migrate a database that is not a test database.
- **Next:** #143 and #146 touch `_attributions` and `stored_attribution` next. #169 (the proxy's store read) builds its own read boundary in the library adapter; `parse_stored` doesn't reach that reader.

## 2026-12-10 — Claude (Opus 5.5), lane 2 worker — #159 refusal snapshot compares whole rows
- **Done:**
  - PR #168 (closes #159), head `e061b54`, one commit on `main` at `276dee9`. Tests only.
  - **Merged:** `55ce12c` on 2026-12-10, on the owner's word, at `e061b54`. CI green and the Codex connector clean at that head; no briefed round was owed. The orchestrator re-measured the reviewer's mutant at the head: 16 of 38 refusal rows fail. Worktree and branches removed.
  - `_what_any_recovery_writes` in `backend/tests/test_sign_in_changes.py` compares every row of ten tables whole (`to_jsonb`), listed in `RECOVERY_TABLES`. The shared `_what_recovery_writes` (#102) is unchanged.
  - `_their_tenant` seeds the second tenant: a settings row and its currency audit row, and an administrator with a password, a session and a token. The refusal test adds a default-tenant user with a password.
  - The 38 refusal rows assert every table non-empty, and the eight tenant-bearing tables hold rows of both tenants.
  - The over-claiming docstrings now name what is compared.
  - 5 `snap159-` mutation cases; the counts row reads 1199.
  - CI green at `e061b54`. Codex connector: no findings at `e061b54`. Greptile: no comment (quota).
- **Decisions:** the four deliberate calls listed in PR #168's body (tables no command writes, ten tables only, both tenants asserted, the extra default-tenant user).
- **State:** suite at `e061b54`: 5334 passed, 1 xfailed. `snap159-` 5/5 RED and `way121-` 23/23 RED, both run locally. Lane database `serialbox_test_159` dropped. No migration.
- **Waiting on the owner:** nothing.
- **Next:** #142 (lane 1, PR #167) also appends to `backend/mutation_test.py` and the counts row: it takes `main` in with a merge commit, and the counts should then be 1199 plus #142's cases. #126, #153 and #158 share `test_sign_in_changes.py`: their refusal tests can use `RECOVERY_TABLES` and `_what_any_recovery_writes`.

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
