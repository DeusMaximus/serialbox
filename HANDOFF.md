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

## 2026-12-11 — Claude (Opus 5.5), lane 2 worker — #150 a dotted 255.255.255.255 is a hop neither nginx nor the API reads
- **Done:**
  - PR #179 (closes #150), head `df3fa77`, branch `150-dotted-broadcast-hop`.
  - **Merged:** `9a56aa2` on 2026-12-11, on the owner's word, at `df3fa77`, with rule 22's new sentence approved with it. Briefed round 1 (GPT-6.1 Sol) was GO with one P3; the reviewer built the web image from the head and compared nginx with the API on 1,814 chains. The orchestrator ran `map150-dotted-broadcast-read` at the head (RED). Worktree and branches removed.
  - `app/ingress.py`:
    - `_parse_hop` reads an `X-Forwarded-For` hop by nginx's grammar: no hop with a dot whose last 32 bits are all set.
    - The walk tests the parsed address (`IngressPolicy.trusts`, new) and never re-parses its own spelling.
    - The raw peer and the bundled header are read whole.
  - 86 new tests in `tests/test_ingress.py`; 46 red / 40 green on `main` at `7a845d0`.
  - 8 `map150-` cases; two `map117-` cases re-anchored. The harness holds 1227.
- **Decisions:** the seven Deliberate calls in the PR body. Only the broadcast is fixed; the other classes the sweep found are issues.
- **State:**
  - CI green at `df3fa77`; suite 5602 passed, 1 xfailed, locally and in CI.
  - Lane database dropped; Docker image, containers and scratch worktrees removed. No migration.
- **Waiting on the owner:** #184's decision (nginx reads hops the API refuses: which side changes, or a declared limit in rule 22). It carries the `owner` label and is not ready until then.
- **Next:**
  - Filed from this PR, all M0, rule 22, `briefed-review` with a Docker leg, and all sharing `app/ingress.py` and `tests/test_ingress.py` (so no two share a wave, nor with #131 or #133): #181 (non-space whitespace at a hop's edge), #182 (port `0`; reuses `hostnames.is_port`), #183 (seven groups and a trailing `::`), #184 (the other direction), #185 (how a chain is split: the reviewer's finding).
  - PR #173 (#170) and PR #180 (#160) each add to `mutation_test.py` and the counts row: each takes `main` in with a merge commit before it merges.

## 2026-12-11 — Claude (Opus 5.5), lane 1 worker — #143 a grant's attribution is believed only as written
- **Done:**
  - PR #171 (closes #143), head `46a0828`, branch `143-attribution-claim-narrowed`.
  - **Merged:** `7a5cf9f` on 2026-12-11, on the owner's word, at `46a0828`, with rule 17's rewritten clause and the `docs/schema.md` → `mcp_oauth_state` line approved with it. Worktree and branches removed.
  - `oidc._attributions` drops any attribution naming no tenant that exists, read in the purge's transaction, so that ending says `tenant=unknown` and the purge completes (on `main` the foreign key failed and the purge rolled back).
  - Briefed round 1 (GPT-6.1 Sol) GO at `b5aa6bb` with three P3s. Finding 3's wording was folded in on the owner's word (`8300c4e`, after `main` at `3e4d5e3` was merged in as `bd71acb`, replayed by the orchestrator).
  - Briefed round 2 (GPT-6.1 Sol) GO at `8300c4e` with one P3: the client's fallback was stated as broadly as the tenant's. Fixed as `46a0828`, prose only; the orchestrator checked that diff against `oidc.py` itself, with no third round.
  - 21 new test runs in `tests/test_mcp_oauth_tenancy.py`; 3 `claim143-*` mutation cases; the harness holds 1219.
- **Decisions:**
  - Remedy 2 as settled: nothing binds an attribution to its grant.
  - The tenant check sits in `_attributions`; the whole attribution is dropped, client included.
  - Round 1's findings 1 and 2 are #177 (one rule resolves an ending's tenant and client and holds it through the insert). The owner's decision is on that issue: a readable record naming a tenant that does not exist ends `tenant=unknown`, with no fallback.
- **State:**
  - CI green at `46a0828`. Local suite at `8300c4e`: 5516 passed, 1 xfailed.
  - No migration. Lane database dropped; the dev database was not touched.
  - Rule 17 says "a readable record's own tenant is not yet checked for existence": #177 closes that and rewrites the sentence.
- **Waiting on the owner:** nothing from this issue.
- **Next:**
  - #160 (depended on this) is launchable; #177 needs its readiness lines checked against `main` first.
  - PR #173 (#170) and #150's PR each add to `mutation_test.py` and the counts row: each takes `main` in with a merge commit before it merges.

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
