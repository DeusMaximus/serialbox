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

## 2026-12-09 — Claude Code (Opus 5.5, worker, lane 2) — #115: a named test the case's `-k` does not select reads ERROR, not BLIND
- **Done:**
  - PR #147 (closes #115). `backend/mutation_test.py`: the run of each adds `EVERY_OPTIONS` (`-rfsxXp --no-fold-skipped`), so its summary lists every test it ran. `ran_tests()` reads that into `Outcome.ran`. `_each_verdict()` takes `expr` and reads ERROR, naming only the unselected entries, before BLIND. `collected_keywords()` and `selection_problems()` judge every case's `-k` with pytest's own matcher over one collection of `tests/`.
  - **Merged:** `a66ff04` on 2026-12-09, on the owner's word, at `80c8181`. The Codex connector's two passes were clean, at `5431e12` and at `324ba50`. `80c8181` merged `main` at `f971be1` (#117): the orchestrator replayed the merge and found it differs only in the resolved counts row. The orchestrator also re-measured the negative control, two simulated pytest renames (both fail the suite), and `mut78-each-unnamed-rerun` (GREEN at `5431e12`, RED at `324ba50`). No follow-up filed. Lane 2's worktree and branch are removed.
  - Tests: two new tests in `tests/test_mutation_anchors.py` (the check over `CASES`, and its probe control). Three new tests in `tests/test_mutation_verdict.py`. The probe gains `test_skips`, `test_xfails` and `test_xpasses`. `test_a_run_of_each_whose_summary_names_no_test_is_an_error` now also checks its sentence.
  - 19 new `mut78-` cases (`mut78-` 48; 1126 in all with #117's 26), all RED. The 46 older `mut78-`/`mut87-` cases were re-run: RED after `324ba50`. `.agents/testing-and-review.md`: the paragraph on named tests and the counts row are updated.
- **Decisions:** the suite's check uses pytest's private `KeywordMatcher` and `Expression` (pinned 9.1.1), in a collection subprocess. It covers `AnyOf` entries, and reports a named parametrization that does not exist. All seven calls are in the PR body.
- **State:** at `80c8181` the backend suite gave 4966 passed, 1 xfailed; `-k mut78-` 48/48 RED; `selection_problems` reports nothing for the `map117-` cases. Lane databases dropped. No migration.
- **Waiting on the owner:** nothing.
- **Next:** a named test skipped at collection would read as unselected (explicitly untested; no case names one, and the owner left it unfiled).

## 2026-12-09 — Claude Code (Opus 5.5, worker, lane 1) — #117: nginx and the API resolve an IPv4-mapped hop to the same client
- **Done:**
  - PR #148 (closes #117), head `4dcb06d`. `app/ingress.py`: `tested_address` reads an IPv4-mapped peer or hop as its IPv4 address (trust test and `is_internal_peer`); `spell_address` ports nginx's `ngx_inet6_ntop`, so the client the API reports (a hop, the raw peer, the bundled header) is nginx's text character for character. `app/config.py` and the web image's startup script refuse an IPv6 `TRUSTED_PROXIES` network inside `::ffff:0:0/96`, in one sentence of their own, by position.
  - **Merged:** `f971be1` on 2026-12-09, on the owner's word, at `4dcb06d`, with the sentences added to rules 20 and 22 and Deliberate call 1 approved. The Codex connector's opening pass was clean at that head. Briefed round 1 (GPT-6.1 Sol) was GO at that head with two P3s it found on `main` too, filed as #149 (the API's own start hides a startup refusal's sentence) and #150 (a dotted `255.255.255.255` hop is a client to the API and unreadable to nginx), both M0, `bug`, `briefed-review`. The orchestrator re-measured four chains through nginx against the API (alike at the head, different on `main`), the refusal at start in the web image, and a mutant of its own on the hop test. Lane 1's worktree, branch, `serialbox_test_117` and the two `serialbox-web-117` images are removed.
  - nginx measured first in the built web image (`main` and fix); the tests' expected clients are those literals, and the records are in the PR body. The script agrees with the API on 4,500 generated entries under busybox ash and dash.
  - Harness: 26 `map117-*` cases, all RED (1081 → 1107). `AGENTS.md` rules 20 and 22 gain one sentence each; both `.env` templates describe the mapped case.
- **Decisions:** eight Deliberate calls in the PR body. Every IPv6 address the API reports is in nginx's spelling (it differs from Python's only inside `::/96`); the raw peer is spelled too; the mapped refusal comes after the grammar check; "inside" means a subnet (`::/0` and `/95` are accepted and trust native IPv6 only); the raw-peer rows expect nginx's chain-of-two client because the image listens on IPv4 alone; `is_internal_peer`'s reading is explicit and tested with the interpreter's own reading put back.
- **State:** CI passed at `4dcb06d`; the local suite there gave 4958 passed and 1 xfailed. Negative control on `main`: 238 red / 877 green; 28 of the reds stop at the test helper's check that `Settings` refuses the network, before the client assertion (the reviewer's replay without that check shows the old walk fails on them too).
- **Waiting on the owner:** nothing.
- **Next:** #127 and #131 edit the startup script and `tests/test_ingress.py`. #133 should keep `tested_address` and `spell_address` as the one place the API compares a request's address with a network and spells it. #150 edits `app/ingress.py` too, so it shares a wave with none of #127, #131 and #133.

## 2026-12-07 — Claude Code (Fable 5.2, orchestrator) — the repository is public; #118, #67 and #124 merged; #142 to #146 filed; every lane free
- **Done:**
  - **The repository is public** since 2026-12-07, on the owner's word. PR #140 (`f51f332`) carried the docs: the brief's Name and licence row (an amendment within revision 12), `AGENTS.md`'s opening, rule 23 and Git conventions, and a new `README.md`. PR #141 (`d207beb`) set `CI_SCOPE: full`: a change that runs one job runs all three, and a docs-only change runs none.
  - **`main` has a ruleset** (id 28914228): the checks `Changes`, `Backend`, `Frontend` and `Integration` are required, with no review and no up-to-date requirement; deletion and force-pushes are blocked. The repository admin role can bypass it, which is what lets a hand-off commit push straight to `main`. A merge never uses the bypass (`--admin`).
  - **Merged, each on the owner's word:** #118 (PR #138, `f6055cb`), #67 (PR #137, `72ee9e8`), #124 (PR #139, `8b5702b`). Their entries are below or archived.
  - **Filed** from #139's briefed round, both `bug` and `briefed-review`: #142 (a stored attribution that cannot be parsed stops every purge) and #143 (an altered attribution is believed; carries rule 17's "from before #124" wording fix).
  - **Filed** on the owner's word, from the workers' proposals: #144 (a tool registered later under a declared tool's name is rendered with the earlier tool's constants; `bug`, `briefed-review`), #145 (the static `_build` call-site check's four blind forms; `enhancement`), #146 (the rebind and a local-mode start record an already-expired or vanished grant as revoked; `bug`, `briefed-review`; follows #33's answer on expiry). The fourth proposal was already #33's scope, so it is a comment there saying what #124 changed and what it left.
- **Decisions:**
  - Going public before the first alpha is recorded in the brief as an amendment, not a new revision, as #40 and #86 were.
  - #137 merged one merge of `main` past its round-2 GO, on the orchestrator's replay of that merge and no third round. #139's round 1 was cut off by the reviewer's safety filter on GPT-6.1 Sol and rerun whole on the fallback (GPT-6 Sol with Daybreak Blue) on the owner's word; the cut-off draft was kept as evidence only.
- **State:**
  - `main` is green. Nothing is in flight: no open PR, no worker lane, no lane database, no worktree on the main machine.
  - **`gh pr merge --auto` merges at once when no check is required.** #141 merged that way before its checks ran, while `main` had no ruleset; its run on `main` then passed. With the ruleset, `--auto` waits.
  - A worker on the second host cannot message the orchestrator's thread (the two environments are not linked). The PR watch is what wakes the orchestrator for a lane there. That host still has #118's worktree, which holds nothing GitHub lacks.
  - Greptile's free tier is out of quota for the month: a PR with no Greptile comment is expected.
- **Waiting on the owner:**
  - The M0 milestone's description still says CI is sized for a private repository.
  - Which issue starts next.
- **Next:** the ready list. Recovery, one at a time (they share `backend/app/auth/recovery.py`): #119, #121, #126. Settings, one at a time (they share `backend/app/config.py`): #127 to #132. Ingress, not together: #133, #117 (which also shares the startup script with #127 and #131). #142, #143 and #146 share `_purge_mcp_grants`, so one at a time, and #146 waits on #33's answer. #144 and #145 (the declaration snapshot) are not ready-triaged yet. #115 (the harness) and #134 (the packaged stack, main machine only) stand alone.

## 2026-12-07 — Claude Code (Opus 5.5, worker, lane 2) — #124: a purged grant's ending names its tenant and client even when its record is unread
- **Done:**
  - PR #139 (closes #124), head `605849b`. Briefed GO there from Codex (GPT-6 Sol), with two P3s, both reproduced by the worker and accepted as follow-ups with no code change.
  - **Merged:** `8b5702b`, on the owner's word, at `605849b`. #124 closed. The merge includes rule 17's sentence on the attribution and one line of `docs/schema.md` → `mcp_oauth_state`. The two P3s are filed as #142 and #143.
  - `backend/app/auth/mcp_oauth_state.py`: each grant row carries a clear `serialbox_attribution` (tenant id, client fingerprint) beside its encrypted record, written at issuance and on every refresh and removed with the row. `backend/app/services/oidc.py`: a purge that cannot read a record takes the ending's tenant and client from it, and a grant with none ends as `tenant=unknown`.
  - The PR body's record was corrected after the round: the negative control is 50 red / 258 green with its breakdown; Deliberate call 3 holds only for intact rows from the current process; call 5 establishes shape, not provenance.
- **Decisions:** the attribution lives in the grant's own row, so issuance, refresh, deletion and expiry move it with the record. Only the grant collection carries one. A readable record wins over its attribution, field by field. All nine calls are in the PR body.
- **State:**
  - CI passed at `605849b`. The reviewer's suite there: 4,677 passed, 1 xfailed. Harness: 12 `attr124-*` cases, 1081 in all.
  - Codex connector: no findings at `6030359`. Greptile posted nothing.
  - Lane databases dropped; worktree and branch removed.
- **Waiting on the owner:** nothing. The worker's two earlier proposals are #146 and a comment on #33.
- **Next:** #142, then #143, which decides between binding the attribution to its grant and narrowing what rule 17 claims for it.
