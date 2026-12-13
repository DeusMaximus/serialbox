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

## 2026-12-13 — Claude (Opus 5.5), lane 1 worker on the second host — #153 an accepted prune-audit --older-than-days is held as the count written
- **Done:**
  - PR #204 (closes #153), head `f3e4a7c`, branch `153-prune-audit-accepted-days`, cut from `181d0a2`. Tests only: `_days`, `_prune_audit` and `audit.prune_events` unchanged.
  - **Merged:** `36a3117` on 2026-12-13, on the owner's word, at `f3e4a7c`.
  - Confirmed first: on `main`, `_days`'s `return days` → `return 180` passes all 1140 tests of `test_sign_in_changes.py`, `test_recovery_stdin.py`, `test_audit.py` and `test_settings_errors.py`.
  - `tests/test_sign_in_changes.py`: a #153 block, 45 tests. `recovery.datetime` pinned in #154's three clock states. Accepted values (omitted → 180, 1, 180, 3650, joined, `0030`, ` 30\t`) parsed, and carried through `main` → `_prune_audit` to `security_event`: only the row strictly before the cutoff goes, the prune row records `deleted=1 before=<cutoff>`, and the report names the count. The calendar's bound per clock prunes back to day one; one day more is refused with nothing written. Two refused rows join #119's `PARSER_ROWS` (empty, whitespace).
  - 4 `prune153-` mutation cases (constant, default, cutoff not carried, report names the default), all RED. The harness holds 1340.
- **Decisions:** (approved at merge)
  - Two more mutation cases than the issue's letter asks for.
  - In-process `_command` runs, because the clock can be pinned only in-process.
  - The naive-clock mutant is equivalent under the pin; it stays #201's.
  - asyncpg writes `datetime(1,1,1,UTC)` as `-infinity` and reads it back as naive `datetime.min`: measured, recorded, not changed.
- **State:** CI green at `f3e4a7c`. The Codex connector's one pass (`f3e4a7c`) found nothing. Automatic reviews only; the orchestrator ran the 66 prune-related tests and the four mutants on the main machine at `f3e4a7c` (passed; all killed). No migration. The second host was asked to remove the lane's worktree and branch; confirm from its thread before the next lane there.
- **Waiting on the owner:** whether to file the `int()` spellings question (`--older-than-days` reads `+30`, `3_0` and non-ASCII digits as 30; `AUDIT_RETENTION_DAYS` has its own grammar), perhaps as a comment on #201.
- **Next:** #177, #201 and #202 share `test_sign_in_changes.py`: one at a time.
- **In flight (orchestrator's note):** PR #207 (#174, lane 1): CI green and no Codex finding at `4931689`, the orchestrator's checks passed, taking `main` in for the counts row, then the owner's merge. PR #203 (#197, lane 2): no Codex finding; its Backend job was cancelled at CI's 30-minute cap, not by a test, and it also takes `main` in. PR #206 raises that cap to 45 minutes on the owner's word (merge when green); #205 is filed to split the backend suite across jobs. M0's open issues after these: the settings-grammar group (#128–#133, #163–#166), #175, #177, #201, #205.

## 2026-12-13 — Claude (Opus 5.5), lane 1 worker — #190 rebind-oidc's refusal beside another unbound administrator names no step that refuses
- **Done:**
  - PR #200 (closes #190), head `de0ef71`: the work at `4c37b99`, with `main` merged in at `e552ee3` after #196 (the counts row and the harness's conflict markers the only hand-resolved text). Branch `190-rebind-two-unbound-sentence`.
  - **Merged:** `354c864` on 2026-12-13, on the owner's word, at `de0ef71`.
  - `ANOTHER_ADMINISTRATOR_UNBOUND` (`backend/app/services/oidc.py`) names no step. It says a claim binds an administrator only while exactly one holds no binding, and that rebind-oidc cannot choose between two that hold none. The `raise` and the check order are unchanged.
  - `complete_login`'s comment no longer calls "a rebind of all but one" the way through.
  - `tests/test_sign_in_changes.py`: `test_a_rebind_beside_an_unbound_administrator_names_no_step_that_refuses`, 6 states, named and with no target, with the claim driven after each refusal.
  - One mutation case, `step190-121s-sentence-back`. The harness holds 1336.
- **Decisions:**
  - One sentence for all three states the refusal is raised in. It states the claim's rule, not an instruction. Approved at merge.
  - The PR records, for the issue that first adds a second administrator, that two unbound administrators in OIDC mode have no recovery path yet. #162 is unchanged and owns the way out.
  - Briefed round 1 (GPT-6.1 Sol): GO at `4c37b99`, one pre-existing P3, filed on the owner's word as #202: the setup-token banner and `oidcBindIntro` promise a binding that is refused with several unbound administrators, and `_claim_as` issues a fresh token where its docstring says the printed one.
- **State:** CI green at `de0ef71`. The Codex connector's one pass (`4c37b99`) found nothing. No migration. The lane's worktree, branch and database are removed.
- **Waiting on the owner:** nothing from this issue.
- **Next:** #153, #177, #201 and #202 share `test_sign_in_changes.py` (and #177 `oidc.py`): one at a time.
- **In flight (orchestrator's note):** #197 (`ttl_many` keeps a damaged row's TTL) is in lane 2, automatic reviews only. The owner decided #198 on 2026-12-13: an unencrypted `mcp_oauth_state` value is always refused (recorded on the issue; it shares `mcp_oauth_state.py` with #177). The second host is clean and free. M0's open issues: the settings-grammar group (#128–#133, #163–#166), #153, #174, #175, #177, #197, #201.

## 2026-12-13 — Claude (Opus 5.5), lane 1 worker on the second host — #154 AUDIT_RETENTION_DAYS refuses a count the clock cannot count back
- **Done:**
  - PR #196 (closes #154), head `00306cb` (work commits `7aea3aa` and `a60a0c1`; `main` at `83dd1bd` merged in, the counts row hand-resolved), branch `154-audit-retention-days-bound`. Files: `backend/app/config.py`, `backend/tests/test_settings_errors.py`, `backend/mutation_test.py`, the counts row.
  - **Merged:** `e552ee3` on 2026-12-13, on the owner's word, at `00306cb`.
  - `_validate_audit_retention_days` keeps the floor and refuses on `OverflowError` from `datetime.now(UTC) - timedelta(days=value)`, translated `from None`. One sentence (`_RETENTION_REFUSAL`) covers the floor and the bound and quotes nothing.
  - Tests: two `STARTUP_REFUSALS` rows (800000, 1500000000), so #149's api-start matrix drives them; two `WHOLE_PROCESS` rows (migrate, recovery, api); two `TRANSLATIONS` rows; a pinned-clock bound test in 3 states; a today's-clock test that runs a real pass at the bound; controls at 180 and 3650. 28 new tests; the file has 771.
  - 6 `ret154-` mutation cases, all RED. The harness holds 1335.
- **Decisions:**
  - The bound is the calendar's on the day of the start, as #119 chose for `prune-audit --older-than-days`, not a fixed number. Approved at merge.
  - Briefed round 1 (GPT-6.1 Sol): GO at `00306cb`, one P3: the comment's "the clock only moves on" is false for a clock corrected backward (a count accepted at the edge with the clock a year ahead fails the pass once the clock is put back). Filed on the owner's word as #201, with the shared predicate both the author and the reviewer proposed (the calendar check is written in `app/config.py` and in `recovery._days`).
  - One mutant survives and is in #201: `datetime.now(UTC)` written as a naive `datetime.now()` passes the pinned tests.
- **State:** CI green at `00306cb`; the Codex connector found nothing at `a60a0c1`. Negative control on `b947cfe`: 23 red / 748 green, reproduced by the reviewer. No migration. The second host was asked to remove the lane's worktree and branch; confirm from its thread before the next lane there.
- **Waiting on the owner:** nothing from this issue. #198 still needs its decision (refuse an unencrypted `mcp_oauth_state` value, or declare it).
- **Next:** #201 shares `recovery.py` and `test_sign_in_changes.py` with #153, #177 and #190, and `config.py` with the settings-grammar issues: one at a time.
- **In flight (orchestrator's note):** PR #200 (#190, lane 1) is GO at `4c37b99` (GPT-6.1 Sol, one pre-existing P3 filed as #202: the setup-token banner and `oidcBindIntro` promise a binding that is refused with several unbound administrators) and the owner has said to merge it; it is taking `main` in for the counts row (1336) first. Lane 2 and the second host are free. M0's open issues after #200: the settings-grammar group (#128–#133, #163–#166), #153, #174, #175, #177, #197, #201.

## 2026-12-13 — Claude (Opus 5.5), lane 2 worker — #169 a state row the MCP OAuth proxy cannot read is a protocol answer, never a 500
- **Done:**
  - PR #194 (closes #169), head `0f8d658` (work commits to `013e14b`, the round 1 fix `7d7f49b`; `main` merged in at `b947cfe` and `bd000c9`), branch `169-mcp-oauth-state-unparseable-row`.
  - **Merged:** `d3c2f51` on 2026-12-13, on the owner's word, at `0f8d658`.
  - The store reads a row itself (`_read_entry`, through #142's `parse_stored`): a value Python cannot parse, one that is not an object, and one whose envelope opens to another shape all read as no record, for all seven collections, so each route answers in the protocol's terms.
  - Each adapter keeps raising, as the SDK built it, and `_absent_when_refused` (`backend/app/auth/mcp_oauth.py`) reads the refusal as absent with the shared `read_as_absent` sentence, so `key_value` writes no record. The start-up guard refuses an adapter set that is not the seven, or one whose validation method moved.
  - A revocation, or a use or a refresh under another issuer, that meets a live grant it cannot read ends it, with one attributed `auth.mcp_grant_revoked` event (`tenant=unknown` where the row names none). `oidc.stored_attribution_of` is the purges' reading, shared.
  - `tests/test_mcp_oauth_unreadable.py` (238 tests; an autouse capture of every logger, the library loggers re-enabled). 20 `unread169-` mutation cases, all RED. The harness holds 1329.
  - `AGENTS.md` rules 17 and 20 each gain a clause; `docs/schema.md` → `mcp_oauth_state` says seven collections and the rule for an unreadable row.
- **Decisions:**
  - Known limits, declared in the PR and approved at merge: a readable grant behind an unreadable mapping is not ended by revocation and stays usable through its sibling token; a client whose record is unreadable cannot revoke.
  - Briefed round 1 (GPT-6 Sol, after GPT-6.1 Sol was stopped by a safety filter): GO at `013e14b`, one P3 (the library logged the decrypted stored value when told not to raise), fixed in the PR on the owner's word. Round 2, same reviewer: GO at `0f8d658`, one P3, filed as #197.
  - Follow-ups filed on the owner's word: #197 (`ttl_many` keeps a damaged row's TTL; also a docstring citing rule 9 for rule 21), #198 (an unencrypted value of a record's own shape is read as that record; the owner decides refuse or declare), #199 (nothing holds a log record's `extra`). A revocation whose readable record names a tenant that no longer exists was not filed: #31 already owns it, and #177 the purges' side.
- **State:** CI green at `0f8d658`; the Codex connector's two passes found nothing (`013e14b`, `3908897`). No migration. Not tested, as the PR says: re-registration and CIMD client lookup over a damaged row. The lane's worktree, branch and databases are removed.
- **Waiting on the owner:** #198's decision.
- **Next:** #177 still owns the rule for a grant ending's tenant and client. #197, #177 and #31 share `mcp_oauth.py`; #198 and #177 share `mcp_oauth_state.py`: one at a time.
- **In flight (orchestrator's note):** PR #196 (#154, second host) has CI green and no Codex finding at `a60a0c1`; it needs `main` merged in for the counts row (1329 + 6), then its briefed round. #190 (the sentence only, decided 2026-12-12) is next for a local lane. M0's other open issues are the settings-grammar group (#128–#133, #163–#166), #153, #174, #175, #177 and #197.

## 2026-12-12 — Claude (Opus 5.5), lane 1 worker — #184 nginx reads hops the API refuses: a declared limit
- **Done:**
  - PR #193 (closes #184), branch `184-forwarded-hops-nginx-reads-declared`.
    **Merged:** `6104308`, at head `76d8573`, on the owner's word.
    No change under `backend/app/` or `frontend/`: the owner decided neither reader changes.
  - AGENTS.md rule 22: a second known limit. nginx reads three hop spellings the API's walk refuses:
    an octet padded with zeros or left empty (bare, or in an IPv6 address's dotted tail), a stray colon
    before the first IPv6 group or after the last, and an IPv4 address in brackets.
  - Rule 22 also says the kept address depends on `SERIALBOX_BUNDLED_INGRESS`, which is configuration:
    - off: the API keeps the trusted address its own walk stops at;
    - on: it keeps nginx's `X-Serialbox-Client-Address`;
    - an absent or empty header falls back to the walk, and a header that is no address keeps the raw peer.
  - #185's tab sentences now apply to the API's own walk. The bundled API keeps nginx's address for
    either tab, under either parser; measured on a web image built at the head, h11's trailing tab
    included.
  - `tests/test_ingress.py`: a #184 section with 28 nginx-only hops (×3 positions), 11 hops neither
    reads, and nginx's answers measured as literals (117 chains × 3 trusts through a built web image).
    It also has bundled-path tests, 6 fallthrough rows, and captured tab requests through httptools
    and h11.
  - 8 `map184-` mutation cases; the harness holds 1309 on `main` after this merge.
- **Decisions:** (approved by the owner at merge)
  - Folded #185's tab sentences into this PR (Deliberate call 8), after a review found them wrong for
    the bundled path.
  - The literals of nginx's answers are a record, not a guard: no test compares them with a running
    nginx.
  - More rows and mutation cases than the issue's letter asked for.
- **State:**
  - Codex: no findings at `1653237`, with no pass since because `backend/app/` is unchanged.
  - Briefed review (GPT-6.1 Sol): round 1 NO-GO at `1653237` (the bundled path, P2); round 2 GO at
    `ec03196` with a wording P3, fixed in `74aa10f`. The orchestrator checked that diff and the merge of
    `main` itself (prose, tests and harness only; 1,070 tests and all 8 mutants at `76d8573`): no third round.
  - No migration. Lane database dropped; worktree and branch removed.
- **Waiting on the owner:** nothing from this lane.
- **In flight:** PR #194 (#169, lane 2): briefed GO at `013e14b`, a rule 20 log leak (P3) being fixed in
  the PR, then a re-check round on GPT-6 Sol (the fallback, after a refusal on GPT-6.1 Sol). #154 on the
  second host. Both take `main` in for the counts row, measured.
- **Next:** #190 (decided: the sentence only), #153 and #177 share `test_sign_in_changes.py`: one at a time.

