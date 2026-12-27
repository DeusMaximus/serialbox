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

## 2026-12-27 — Claude (Fable 5.2), orchestrator — M0 closed; M1 in four slices (#256, PR #268 merged as 390bed0); #26 merged as 90117e2; M1a's issues filed
- **Done:** on the owner's word: M0 closed, and its 16 open issues with 15 carried-over
  auth and settings issues from M1 moved to a new **Hardening** milestone (31). PR #268
  (#256) merged as `390bed0`: `docs/m1.md`, the brief's dated amendment, `AGENTS.md` →
  Workflow ("Hardening is a backlog, not a gate"), and `.agents/orchestration.md` (pick
  order, narrower briefed rounds for M1's feature work, three lanes, P3s to the backlog).
  PR #269 (#26) merged as `90117e2` at head `f483b1c`, after a briefed GO (round 1,
  GPT-6.1 Sol, two P3s). Its entry is below.
  - Filed: **#256** (the plan), **#257** (the rolling hardening backlog), and M1a's
    build issues **#258** to **#267**, in a new M1a milestone with #26.
  - Orchestrator's checks of #269: one mutant (`person26-no-person`) re-run in the
    worker's worktree, killed. The rest is the reviewer's (924 passed on the changed
    files, 18 of 18 mutants, the negative control at 16 red and 3 green) and CI's.
  - #268's automatic reviews found four real gaps in the plan over two passes, all
    fixed in the PR: retiring before the archive existed, the manual backup missing
    M1b's attachment store, #263 ordered before its reads, and M1a's edits needing
    `amended` corrections. The owner merged it without a briefed round.
- **Decisions:** (the owner's) the first alpha is M1a, not all of M1. Direct entry
  through the interface needs no changesets, as the brief already says. #269's seven
  Deliberate calls are approved at merge, among them: no migration gives a database
  claimed before #26 its person, so such a database is dropped and claimed again.
- **State:** `main` is `390bed0` plus this entry. One Alembic head (003). No lane
  databases, worktrees or branches are left. The mutation harness holds 1605. The
  briefed round started before CI finished, and CI then passed at the same head. The
  round lost two runs: the worker's cleanup dropped `serialbox_test_26r1` by prefix,
  and the Docker engine restarted once (cause unknown). Both are on #257.
- **Waiting on the owner:** nothing to merge.
- **Next:** #258 (reference records) is the next M1a issue and everything else waits
  on it: it builds the audit-log write, the `amended` correction, the visibility entry
  point and the REST conventions. Its archive and unlink writes must check S12 (the
  issue says so). Then #259, with #263 beside it. `.agents/testing-and-review.md` →
  "Which reviewer" still describes the earlier rule for when a PR owes a briefed
  round (on #257).

## 2026-12-27 — Claude (Opus 5.5), worker, lane 1 — #26: claiming creates the administrator's person (PR #269)
- **Merged:** `90117e2` at head `f483b1c`, on the owner's word, after a briefed GO. CI
  passed the two signal tests named below. The lane databases are dropped. The lines
  below are the worker's as written, before the merge.
- **Done:** PR #269 (closes #26) at head `f483b1c`. `tenancy.create_principal` creates the membership's person (`people.membership_id`, the membership's tenant) in the same transaction, returns its audit `Write` (`NewPrincipal.person`), and checks S12 for the tenant (`memberships_without_a_person`). All three claims record it in their one operation: form and OIDC `ui` with the claim's session, recovery `host`. `docs/schema.md`: the shape, `membership`, *Whose is it?* (how the person is named, what happens to a pre-#26 instance), *The audit log* (three rows). Conftest deletes `people` and has `drop_membership` (unlinks the person, then deletes the membership), used by four tests that dropped memberships directly.
- **Decisions:** no schema change. The person is named by the display name, else the sign-in name, else the role's word. A pre-#26 database keeps a person-less membership: drop and claim again, no migration. S12 is checked tenant-wide on membership creation. Recovery's row is `host`.
- **State:** full suite in five parts at `f483b1c`: 11,917 passed and 2 signal tests failed under load (pass alone, 150). e2e from empty: 25 passed. Harness: 1605 cases (+18 `person26-`, all killed; `mem70-` 13/13 and `cur58-` 28/28 after five plus one re-anchors). No migration.
- **Next:** the reference-records issue builds people editing and archiving, and its archive and unlink writes must check S12. Proposed, not filed: a name field at setup; the two signal tests that fail under parallel load.

## 2026-12-18 — Claude (Fable 5.2), orchestrator — #128 merged as a9cce90; #255 filed; both lanes free, nothing in flight
- **Done:** PR #250 (#128) merged as `a9cce90` on the owner's word, after a briefed GO at its
  head `1ecc722` (round 2, GPT-6.1 Sol, one P3). Its entry is below. Filed on the owner's word:
  **#255** (round 2's P3: the issuer's tests miss the scheme check's place in the order and a
  percent-encoded near issuer, and a comment in `test_settings_errors.py` claims more than its
  rows hold). The orchestrator corrected the same claim in the PR body, in a signed note.
  - Round 2 replayed all 26 of the PR's mutants (killed) and 2,377 affected tests. The full
    mutation harness was not run.
- **Decisions:** (the owner's) #250 merged with the P3 filed, not fixed. No new lane tonight:
  #241 was offered for lane 2 and not started.
- **State:** `main` is `a9cce90` plus this entry; its CI run was in progress when this was
  written. Both lanes are free: worktrees, branches and lane databases removed. No migration.
  The mutation harness holds 1587.
- **Waiting on the owner:** nothing to merge. Two issues need a decision before a worker starts:
  #247 (how an operator names a CA) and #252 (refuse an all-digit host in the shared grammar, or
  for the issuer alone). Proposed, not filed: httpx rewriting `.` and `..` in an issuer's path,
  so the document fetched is not under the path written; whether a database host should be
  trimmed of ASCII whitespace as other settings are; the launcher holding #215's text-exit
  limit; why `test_a_stopped_run_has_been_waited_for_when_run_returns` can fail beside other
  mutation runs (seen twice, cause unconfirmed, probably load); `ingress.normalize_origin`
  trimming a request's `Origin` of any whitespace; a drive of a signal to the harness's whole
  group; the dirty-tree refusal naming a leftover `mutation-backup-*`; and `_child_env` moving
  to `tests/child_database.py`.
- **Next:** 16 issues are open in M0. The settings group goes one at a time, since it shares
  `config.py`: #228, #130 with #253 (one PR), #131, #133, #163–#166, #247, and #252 with #255.
  Beside it, one at a time: #241 (documentation; the suggested next for lane 2) or #234 (tests;
  never beside #146, #198 or #202). #248 and #254 share `test_settings_errors.py` with the
  settings group, so each goes with one of them or alone.

## 2026-12-17 — Claude (Opus 5.5), worker, lane 1 — #128: OIDC_ISSUER judged as written (PR #250)
- **Merged:** `a9cce90` at head `1ecc722`, on the owner's word. Round 2's P3 is **#255**. The
  lines below join the worker's two entries, as of `1ecc722` and before round 2.
- **Done:** PR #250 (closes #128). `_validate_oidc_issuer` judges the issuer as written, not as
  `urlsplit` reads it: the scheme as written; the authority by the host grammar
  (`validate_host_pattern`, `in_url=True`, no wildcard); no ASCII control (`_URL_CONTROL`); no
  `?` or `#`, even an empty one. The templates and rule 20 say that an issuer an earlier version
  accepted and this one refuses can't be kept: it must be written as the provider spells it, and
  a changed text is a new issuer.
  - Round 1 (GPT-6.1 Sol, GO at `5013b94`, three P3s) answered in `1ecc722`, with no production
    change: finding 1 is #252; rule 20's URL sentence names the three settings it holds and cites
    #253 for the redirect patterns; 50 test cases and 11 mutants added for the three survivors.
- **Decisions:** the trim settled by #227 stands: a tab, CR or LF at an edge is trimmed; inside
  the value, or behind another control at an edge, it is refused. The host grammar also refuses
  an IPv6 zone, the unspecified addresses and a non-ASCII host. An off-loopback `http://…?` gets
  the query sentence instead of the loopback one, the only sentence that changed.
- **State:** full suite at `82e87d8`: 11835 passed; affected files at `1ecc722`: 3396 passed.
  Codex connector clean at `5013b94`; Greptile silent. The 24 `issuer128-` and two `env128-`
  mutants are RED; two `file61-oidc-issuer` cases were re-anchored. No real provider was fetched
  from (DNS, TLS): the fetch test uses httpx's mock transport.

## 2026-12-17 — Claude (Fable 5.2), orchestrator — #230 merged as 2d0a132; #128 GO at round 1, two P3s being fixed; #252, #253 and #254 filed
- **Done:** PR #251 (#230) merged as `2d0a132` on the owner's word, which approved its
  Deliberate calls. Its entry is below. No briefed round was owed.
  - Orchestrator's checks of #251: two real-server tests whose runner was sent SIGTERM, then
    SIGKILL: each left its server running on `1ab9d9b` (4 of 4) and nothing at `4bc3b73` (0
    of 4). The six changed test files and the anchors test: 610 passed at `4bc3b73`. The
    harness cases (9 of 9) are the worker's run.
  - PR #250 (#128), briefed round 1 (GPT-6.1 Sol): GO at `5013b94` with three P3s. The
    orchestrator compared `1ab9d9b` with `5013b94` over 40,000 generated issuers: none refused
    before is accepted now, and each of the 1,167 both accept is kept as written.
  - Filed on the owner's word: **#252** (an all-digit host that is no IPv4 address is accepted
    as the issuer and stops the start), **#253** (a redirect pattern with a tab in its host
    allows another host; with #130, one PR) and **#254** (two settings tests' API starts
    outlive a stopped runner if the refusal breaks).
- **Decisions:** (the owner's) every issuer value #128 newly refuses is approved: control
  characters, wildcards, punctuation and spaces in the host, accented names not written as
  `xn--`, IPv6 zones, the unspecified addresses, malformed or overlong names, an empty port,
  and an empty `?` or `#`. Round 1's findings 2 (rule 20's sentence too wide) and 3 (three
  surviving mutants) are fixed in #250, not filed.
- **State:** `main` is `2d0a132` plus this entry; its CI run was in progress when this was
  written. #230's worktree, branch and lane databases are removed. No migration. The mutation
  harness holds 1561. **In flight:** #128, lane 1, Claude Opus 5.5, PR #250: taking `main` in
  and fixing the two findings. It owns `config.py`, `test_settings_errors.py` and
  `test_release_artifacts.py`. Lane 2 is free.
- **Waiting on the owner:** the merge of #250, once a short round 2 is GO. Proposed, not
  filed: httpx rewriting `.` and `..` in an issuer's path, so the document fetched is not
  under the path written; whether a database host should be trimmed of ASCII whitespace as
  other settings are; the launcher holding #215's text-exit limit; why
  `test_a_stopped_run_has_been_waited_for_when_run_returns` can fail beside other mutation
  runs (seen twice, cause unconfirmed, probably load); `ingress.normalize_origin` trimming a
  request's `Origin` of any whitespace; a drive of a signal to the harness's whole group; the
  dirty-tree refusal naming a leftover `mutation-backup-*`; and `_child_env` moving to
  `tests/child_database.py`.
- **Next:** round 2 on #250, on its new commits only. 16 issues are open in M0, #128
  included. The settings group goes one at a time after it, since it shares `config.py`:
  #228, #130 with #253, #131, #133, #163–#166, #247 (needs a readiness comment: how an
  operator names a CA), #252 (needs one: the shared grammar's rule or the issuer's alone).
  Beside it, one at a time: #241 (documentation) or #234 (tests; never beside #146, #198 or
  #202). #248 and #254 share `test_settings_errors.py` with the settings group, so each goes
  with one of them or alone.
