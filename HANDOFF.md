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

## 2026-12-12 — Claude (Opus 5.5), lane 1 worker — #187 rebind-oidc naming a principal with no binding refuses
- **Done:**
  - PR #188 (closes #187), head `5ae675d` (work commit `10582ec`; `main` at `b53ff3c` merged in, the counts row hand-resolved), branch `187-rebind-named-unbound-refuses`.
  - **Merged:** `5f5d118` on 2026-12-12, on the owner's word, at `5ae675d`.
  - `oidc.recovery_rebind_oidc`: after #121's role and other-administrator checks, a target with no `oidc_subject` raises `RecoveryError(NOT_BOUND)`, under the gate and before any write. No code change in `recovery.py`; its module docstring updated.
  - 16 new test runs in `tests/test_sign_in_changes.py`: the matrix (4 states × 2 modes, in process and as its own process, every public table compared), a caller that commits after the refusal, the control, and the rule-18 test in both interleavings. 5 existing runs changed to expect the refusal.
  - 9 `unbound187-` mutation cases, all RED. The harness holds 1258.
- **Decisions:**
  - #121's refusals speak first, and `NOT_BOUND` last; three `REFUSAL_ROWS` rows and two mutants pin it.
  - No security event for the refusal. The guards for no target are kept, as #180 kept them. A sentence of its own, not `NOBODY_BOUND`.
  - Briefed round 1 (GPT-6.1 Sol): GO at `5ae675d`, one pre-existing P3, filed on the owner's word as #190 (with two unbound administrators in OIDC mode the refusal names a claim that is itself refused; it carries `owner`: the recovery path is the owner's to decide). The reviewer disclosed it read the brief's probe list before writing its own contract list. The orchestrator ran one mutant itself (`unbound187-grants-purged-before-the-refusal`, killed).
- **State:**
  - CI green at `5ae675d`. Codex reviewed `5ae675d`: no findings. Greptile silent (quota).
  - Negative control: 17 red / 5 green on `main`, reproduced by the reviewer.
  - Lane and review databases dropped; the dev database was not touched. No migration.
- **Waiting on the owner:** #190's decision.
- **Next:**
  - `oidc.py` and `tests/test_sign_in_changes.py` are shared with #153, #158, #177 and #190: one at a time.
  - Open PRs take `main` in with a merge commit; the counts row will conflict (`main` holds 1258).

## 2026-12-11 — Claude (Opus 5.5), lane 1 worker on the second host — #170 the suite refuses a database it did not choose
- **Done:**
  - PR #173 (closes #170), head `f00a06c`, branch `170-suite-refuses-other-database`. Test code and its harness only: nothing under `backend/app/` or `backend/alembic/` changed.
  - **Merged:** `f6f4906` on 2026-12-11, on the owner's word, at `f00a06c`.
  - `backend/tests/conftest.py` ends the session (`pytest.exit`, status 4, a fixed sentence) before it creates, migrates or empties anything unless the database is the one it chose: the chosen name against the configured one as Postgres reads a name (63 bytes); no query option on either URL; the engine's, the sessions' and Alembic's URLs against the chosen URL; and each connection asked `pg_catalog.current_database()`, before the migration, on every connection Alembic opens, and in cleanup on the session the deletes use.
  - `tests/test_suite_database.py` (27 tests, each a nested session against a seeded throwaway stand-in, asserting its final state); 16 `guard170-` mutation cases; the harness holds 1249.
- **Decisions:**
  - Four review passes: the Codex connector's P2 at `ee8e5a7`; briefed round 1 GO with four P3s, folded in on the owner's word with a fifth the orchestrator found (a `?database=` query option); round 2 NO-GO (connection arguments under the chosen URL); round 3 NO-GO (a `search_path` shadow of `current_database()`). Rounds 1 to 3 were GPT-6 Sol with Daybreak Blue, after GPT-6.1 Sol refused round 1.
  - The owner chose no round 4: the orchestrator checked the one-name fix `2b56acd` itself (the diff, the file at 27 passed, `guard170-identity-unqualified` RED) and replayed both later merges of `main`.
  - Where the guard stops, stated in the PR's Deliberate calls: it does not hold a test that replaces the cleanup's tables with foreign tables, a custom pool class, or another server holding a database of the same name.
- **State:**
  - CI green at `f00a06c`. The dev database was checked read-only after every round and is as the 2026-12-10 incident left it.
  - No migration. The second host's lane databases, stand-ins and `db` container are the worker's to remove; its worktree for this branch can go once it reports.
- **Waiting on the owner:** nothing from this issue.
- **Next:**
  - #178 (the settings-refusal test's `migrate` row) depended on this and is launchable; #176 (the first-claim e2e helper and a 63-byte configured name) is its frontend sibling.
  - `.agents/review-brief.md`'s line on scratch tests under `backend/tests/` stays: the guard is the backstop, not the procedure.

## 2026-12-11 — Claude (Opus 5.5), lane 1 worker — #160 rebind-oidc naming no principal refuses where nobody is bound
- **Done:**
  - PR #180 (closes #160), head `b801567`, branch `160-rebind-nobody-bound-refuses`.
  - **Merged:** `283178e` on 2026-12-11, on the owner's word, at `b801567`. Briefed round 1 (GPT-6.1 Sol) was GO at `dc1c83e` with one P3; the head after it is a merge of `main` at `fb0b28c`, replayed by the orchestrator (the counts row was the one hand edit). The orchestrator ran `nobody160-grants-purged-before-the-refusal` at the head (RED). Worktree and branches removed.
  - `oidc.recovery_rebind_oidc`: when no principal is named, the bound principals are read under the write gate. If none is bound, it raises `RecoveryError(NOBODY_BOUND)` before any write. No code change in `recovery.py`; no rule text changed.
  - 17 new test runs in `tests/test_sign_in_changes.py`; 6 `nobody160-*` mutation cases; the harness holds 1233.
- **Decisions:**
  - The refusal writes no security event, following #121.
  - `NOBODY_BOUND` is decided before #121's role and other-administrator checks.
  - The checks that allowed for no target stay in place, since #121's and #159's mutation cases match that code by exact text.
- **State:**
  - CI green at `b801567`; suite 5619 passed, 1 xfailed.
  - No migration. Lane database dropped; the dev database was not touched.
  - #180's harness block sits before #149's block, not at the end of the file.
- **Waiting on the owner:** nothing from this issue.
- **Next:**
  - #187, filed from round 1's P3 with the owner's decision in it: `rebind-oidc --principal` naming an administrator with no binding refuses and writes nothing. It shares `oidc.py` and `tests/test_sign_in_changes.py` with #153, #158 and #177.
  - PR #173 (#170) and PR #186 (#185, which on the owner's word now also closes #181, #182 and #183) each take `main` in with a merge commit before they merge.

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
