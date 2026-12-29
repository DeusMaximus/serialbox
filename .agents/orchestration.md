# Orchestrating

Read this when you are the **orchestrator**: the session that hands issues to worker
sessions, checks what comes back, and keeps `HANDOFF.md` current. A worker needs only
`AGENTS.md`, `HANDOFF.md` and its issue.

The orchestrator writes briefs and checks results. Workers write the application
code. **The goal is a PR the owner can sign off:** green, reviewed at its current
head, every finding answered, and every claim either re-measured by you or named as
the worker's alone.

## The loop

Run these steps in order. Each step ends when its last line is true.

1. **Pick.** Read the newest `HANDOFF.md` entry and the open issues: the earliest
   unfinished slice of M1 first, in the order `docs/m1.md` gives, then the later
   milestones. The Hardening milestone is never picked from by itself: an issue leaves
   it on the owner's word (`AGENTS.md` → Workflow). An issue is **ready** when
   it has a readiness comment (step 2), every issue in its "Depends on" line is
   closed, and it doesn't carry the `owner` label. Done when you can name the ready
   issues and the ones worth making ready.
2. **Triage** each issue you want to start that isn't ready. Draft a readiness
   comment for each (shape below) and put the wave to the owner. Post the comments once
   the owner agrees. Done when every issue in the wave is ready.
3. **Decide what runs together** by the lane rules below. Done when each issue has a
   lane, or is waiting for one.
4. **Choose the seat** from the roster. The implementer is the default. An issue
   moves to the design seat under the rule beneath the roster. Done when each issue
   has a seat.
5. **Launch.** One standalone T3 Code thread per issue, on its seat, in its own
   worktree cut from the base branch, on branch `<issue>-<slug>`, with the worker
   brief below. The base is `origin/main`, or the integration branch when the
   milestone lands through one (`AGENTS.md` → Git conventions). Done when the thread
   reports a run in progress.
6. **Wait** for the worker's final message. The worker answers its own review
   findings, and the PR is its work until it hands back. A launched thread doesn't
   wake you when it finishes, so the brief has the worker message your thread when the
   PR opens, when it hands back and when it is stopped. Watch the PR
   (`watch_pull_request`) when the worker reports it open: you're then woken when its
   checks or reviews change. A wake isn't a hand-back, so read the worker's last
   message each time, and use the wait to read the diff. A worker that says it has no
   `t3_thread_send` can't wake you: read its thread whenever something else does. Done
   when the final message has the PR URL, the head sha, the review states and a
   hand-off entry.
7. **Review.** A PR whose issue carries `briefed-review` gets a briefed round (below).
   Add the label yourself, and say so in your report, when the work turns out bigger
   than the issue looked: the diff reaches a shared mechanism or a second writer, adds
   a migration, an automatic review raises a P1 or P2, or the Codex connector knocks
   the PR back twice in a row (`.agents/testing-and-review.md` → "Which reviewer").
   Done when the PR has the review it owes at its current head.
8. **Verify** with the checklist below. Done when every line is ticked or reported as
   failed.
9. **Report to the owner:** ready or not, which claims you re-measured and which are
   the worker's alone, and each follow-up worth an issue. Done when the owner has what
   they need to sign off.
10. **Close out** once the owner signs off. Merge with `gh pr merge --squash --auto
    --match-head-commit <sha>`. Check the state of every issue the PR names, drop the
    lane's databases, remove its worktree, and commit the hand-off entry (rule below).
    Done when the base branch has the merge, `main` has the entry, and the lane is
    free.

## A ready issue

The readiness comment is what a worker builds to. It opens with the attribution line
(`AGENTS.md` → Git conventions) and holds:

```markdown
**Depends on:** ‹#N, #M / nothing›
**Rule:** ‹the numbered `AGENTS.md` rule or spec section the work falls under, or "none: a one-off"›
**Review:** ‹automatic reviews / automatic reviews plus a briefed round›
**Seat:** ‹only when it isn't the implementer: the seat, and why›
**Bar:** ‹only on the design seat: what the document freezes for the issue that builds on it›

## Scope
- ‹What changes, by file or surface. For a defect under a rule: the paths the class sweep covers.›

## Acceptance
- [ ] ‹One checkable line each. For a defect: the regression test that is red on the base and green on the branch.›
- [ ] ‹A line only the owner can tick (a real device, a real account, the deployed instance) says so.›
```

- An issue that already has these parts needs only the lines it lacks.
- **For M1's feature work, `briefed-review` is for what can damage recorded data**
  (the owner, 2026-12-27): containment and moves (rules 1–2), deletion and corrections
  (rule 4), money, cost and lineage (rules 7–8), the write gate (rule 18), a
  changeset's confirm, and a migration. Other feature work gets the automatic reviews.
  The fuller list below still decides for work outside M1's slices.
- **Set `briefed-review` at triage** for work on a shared mechanism everything flows
  through: the service layer's write gate and read snapshot (rule 18), containment
  and moves (rules 1–2), cost and lineage (rules 7–8), changesets and tag
  reservation, the visibility rule (rule 11), tenant keys and composite foreign keys
  (rule 15), external references (rule 14), the importer and the CSV format
  declaration (rules 16, 21), the audit log (rule 17), a migration, authentication,
  tokens, OAuth, ingress (rule 22), and backups and restore.
- **An issue is `owner`** when it needs a decision, a real account or device, the test
  host, a release, a repository setting, or the docs site.
- **A design-seat issue names its bar at triage:** what the document freezes for the
  issue that builds on it (for a schema, what the migration creates). Only a finding
  that changes that blocks a GO. Everything else the document states as a list of what
  is known and what is left, and a review can't prove that list complete.

## Lanes

**Three workers at a time** (the owner raised it from one to two on 2026-11-21, and to
three on 2026-12-27 for M1's slices, where backend and interface issues share no
files; raise it again only on the owner's word). A worker is a lane,
with its own checkout, test database and ports. `.agents/testing-and-review.md` → "More
than one session at a time" has the setup, and the brief gives the worker its `N` and
`LANE`. Lanes 1 to 3 are the workers. A reviewer takes a lane number from 4 up. The
main checkout, yours, keeps the defaults.

When there is more than one lane, two issues share a wave when all of these hold:

- Their Scope sections name different code files.
- At most one of them adds an Alembic migration: two revisions cut from one head
  leave two heads.
- Neither depends on the other.

Files most PRs append to (`AGENTS.md`, `docs/brief.md`, a spec, `.agents/lessons.md`)
may be edited by both. Tell each worker which sections the other owns. The PR that
merges second takes the base in with a merge commit, and its suites run again on the
result.

## Roster

The owner's working experience, as of 2026-12-14; Opus 5.6 took both Opus seats from 5.5 on
2026-12-29, the owner's word. Edit in place when a seat changes or
a model surprises you in either direction. Each reviewer's measured record here starts
in `.agents/testing-and-review.md` → "Which reviewer" once it has one.

| Seat | Model | Use for |
| --- | --- | --- |
| Orchestrator | Claude Fable 5.2, high | The loop, triage, the shape of the work |
| Implementer | Claude Opus 5.6, high | Every issue with code in it; the default |
| Second implementer | GPT-6.3 Astra through Codex, high | The hardest issues with code in them, under the rule below; never UI design (seated by the owner on 2026-12-14, after #177 and #235) |
| Design and spec work | Claude Fable 5.2, high | Issues whose work is deciding what to build (the schema design), under the rule below for moving work up to Fable |
| Briefed reviewer | GPT-6.1 Sol through Codex, high | Every briefed round on a PR a Claude model wrote |
| Briefed reviewer for the second implementer | Claude Opus 5.6, high | Every briefed round on a PR GPT-6.3 Astra wrote |
| Refusal fallback | GPT-6 Sol with Daybreak Blue through Codex, high | A review or work a model here has refused |

- **Sonnet has no seat,** as in the sibling project this process comes from.
- **Every PR gets a read from outside the author's model family:** a Claude
  implementer's PR is reviewed by Sol, and Astra's by Opus. Keep that true when a seat
  changes. On Astra's PR the Codex connector is from the author's family: its passes
  are still asked for and answered, and they are never the outside read.
- **Give an issue to Astra** when it is among the hardest in the wave: a shared
  mechanism with several writers, a concurrency or ordering defect, a class sweep
  across layers, work the default implementer's PR has already struggled with. It is
  meant to be in Fable's league, so it isn't spent on routine issues for their own
  sake. **A hard issue goes to Astra by default,** not only when Claude usage is tight
  (the owner's decision, 2026-12-17): the Claude allowance runs short by the end of a
  week and the Codex one doesn't. Its briefed rounds still cost Opus.
- **UI design stays with Claude models** until Astra has a record there: a screen, a
  component, `docs/design.md`, anything whose work is how the interface looks or
  behaves. Backend work behind a screen can be Astra's. The owner lifts this, not the
  orchestrator.
- **Astra's settings:** `t3_thread_launch` with instance `codex`, model
  `gpt-6.3-astra`, option `reasoningEffort: high`. Its brief says not to end the turn
  when the PR opens: its first run here did (#177).
- **Gemini 4 Neon is a reserve and has no seat** (the owner's decision, 2026-12-17, after
  two trials). It is for late in the week, when the Claude allowance runs short, and it
  starts on the owner's word.
  - **Give it** a contained backend issue whose whole context is in the repository or on
    GitHub. It cannot read the owner's notes kept elsewhere, as the Claude and Codex seats
    can: put what an issue needs from them in the brief, and nothing private on GitHub.
    Nobody has tried it on concurrency, a migration or UI.
  - **Its allowance is small.** The two trials together used about a fifth of a week's, so
    count on about a tenth for an issue of their size.
  - **Settings:** `t3_thread_launch` with instance `antigravity`, model `gemini-4-neon`,
    option `thought_level: high`. Its briefed rounds go to GPT-6.1 Sol, and the Codex
    connector also counts as a read from outside its family.
  - **#129 (PR #245), 2026-12-17,** a contained settings issue: two rounds, each GO, with
    two P3s and then none, about level with Opus's PRs of that week. Its claims held up
    when re-measured, it stayed in scope, and it fixed both P3s in one pass.
  - **#132 (PR #246), 2026-12-17,** two libraries reading one URL: two rounds, each GO, with
    one P3 each, both about a test helper. It found by itself that `POSTGRES_DB` could leak a
    key the same way, and this time waited for CI before handing back. It missed what a
    difference it had noticed cost: a `#` in the database name also dropped the URL's TLS
    mode in one reader, which the orchestrator found.
  - **Watch for:** an early hand-back (it ended its turn before CI and the Codex review,
    though the brief said to wait, citing T3 Code's rule for delegated children: the brief
    says that it is a top-level worker, which worked for #132), a local path
    with a username in its hand-off entry, and loose ends after a fix (a helper with no
    caller, one unmeasured claim, a result that cited a commit not on the branch). It
    corrected each when told.
- **No GPT-6.2 model has a seat,** the owner's decision on 2026-12-14. GPT-6.1 Sol stays
  the reviewer.
- **Move an issue up to the design seat** when the work is deciding what to build (a
  schema design, a spike's write-up, a spec change), or when an implementer's PR has
  failed two briefed rounds. Say which in the readiness comment's Seat line.
- **The refusal fallback** is Sol with OpenAI's access programme for defensive security
  work. T3 Code reaches it: `delegate_task` with model `gpt-6-sol` and the option
  `cyberAccessProgram: daybreakBlue`. The option exists on `gpt-6-sol` and `gpt-6-luna`
  only, not on the briefed reviewer's `gpt-6.1-sol`. See "When a model refuses".

## The worker brief

A worker starts with no context from you. The brief carries what `AGENTS.md`,
`HANDOFF.md` and the issue don't. Keep it to these parts, in this order:

```markdown
Implement GitHub issue #‹N› in this repository: "‹title›". Read the issue and its comments first (`gh issue view ‹N› --comments`); the Scope and Acceptance lists in its readiness comment are the definition of done.

Before you start, read `AGENTS.md`, the newest entry in `HANDOFF.md`, and the sections of `docs/brief.md` and of the specs the issue cites. ‹For a defect: "Then `.agents/testing-and-review.md` → 'Writing a regression test'."›

What is already known, so you do not have to rediscover it:
- You are in a fresh git worktree cut from `‹base›` (`‹sha›`), on branch `‹N›-‹slug›`. The main checkout is `‹absolute path›`. You are lane ‹L›: set up as `.agents/testing-and-review.md` → "More than one session at a time" says, with `N=‹N›` and `LANE=‹L›`, before you run any suite or server.
- ‹Each other issue in flight, and the files or document sections it owns. "No other issue is in flight" when that is so.›
- ‹Facts this session has measured that bear on the issue: a count, a failing command, a decision taken since the issue was written.›

Scope: only what issue #‹N› lists. ‹Name the neighbouring issue that owns the nearest out-of-scope work.›

Rules beyond `AGENTS.md`:
- Treat the repository as public. Commits and the PR carry no person's name, real domain outside rule 23's allowances, home-network detail, purchase record, or local path containing a username.
- Open one PR against `‹base›` that closes #‹N›, its body in the shape `.agents/review-brief.md` gives. It owes ‹the automatic reviews only / the automatic reviews and a briefed round, which the orchestrator starts and briefs: write no review brief›.
- Wait for CI and for the Codex connector's review. Answer every finding posted by then, Greptile's included, as `.agents/testing-and-review.md` → "Responding to a review" says. The Codex connector gets two passes and no more: the one at opening, and one re-review, which you ask for with `@codex review` after the fix commit. If that second pass also has a finding, stop asking, answer it, and tell the orchestrator: the PR then gets a briefed round.
- If the work shows the brief or a spec is wrong, change it in the same PR and list the change under Deliberate calls. Never design around it.
- The owner merges. List any issue worth filing in your final message; file none.
- Leave `HANDOFF.md` alone on your branch. End your final message with your hand-off entry, written to its template.
- If a safety filter or a refusal stops you on a step, stop there. Push what you have, and report the step, the message you got word for word, and what is left on the acceptance list.
- Tell the orchestrator when it has something to do. Its T3 Code thread id is `‹thread id›`. Send it one short message with `t3_thread_send` (load the tool with ToolSearch if it is deferred) at each of these points and no others: when the PR opens, with its number; when you hand back, with the PR's head sha; and when you are stopped and need the owner. If the tool is not available to you, say so in your final message and carry on.

Finish with: the PR URL, its head sha, the state of CI, the commit each automatic review covered, each acceptance line you could not verify and why, the issues you propose, then the hand-off entry.
```

Give facts, not instructions on how to do the work. A brief that needs more than the
"already known" list to be usable means the issue is underspecified: fix the
readiness comment.

When an acceptance line can only be shown by running something CI doesn't run (a
from-empty e2e run, the packaged stack, a restore), say so in the "already known" list
and ask for the commands and output in the PR body.

## Verifying a result

A worker's report is a claim. Before telling the owner a PR is ready:

- [ ] Every required CI check is green at the head sha the worker named, and that sha
      is still the head.
- [ ] Every automatic finding has a fix or a reply on its thread, each reply with its
      attribution line and sign-off.
- [ ] The current head has a read from outside the author's model family: one of the
      Codex connector's two passes (its summary names the commit), or a briefed round
      at that head. Greptile's first pass is a bonus and isn't asked for again.
- [ ] Each acceptance line maps to evidence in the PR body, and the body has its
      sections: What, Deliberate calls, Tests, Coverage record.
- [ ] **You re-measured one claim CI doesn't cover.** Pick the one the acceptance list
      leans on most: the negative control (the new tests on the base, in a worktree),
      a mutant from the table, the from-empty e2e run, a restore. A harness that
      generates an artefact and tests it from one source shows the artefact agrees
      with itself, and re-running it shows no more: rebuild one example from the spec
      yourself, or break something yourself.
- [ ] For a defect under a rule: the PR names the rule and the paths its sweep
      covered, and lists the siblings it found.
- [ ] When the base has moved since the branch was cut, the suites have run on the PR
      merged with it, and `alembic heads` prints one head.
- [ ] The diff stays inside the issue's Scope. Anything extra is reverted, or listed
      under the PR's Deliberate calls.
- [ ] A change to `docs/brief.md` or a spec is listed under Deliberate calls, and you
      have named it in your report to the owner.
- [ ] The diff, the PR body and every comment carry no person's name, real domain
      outside rule 23's allowances, home-network detail, purchase record, or local path.
- [ ] You checked the counts and procedural claims in the hand-off entry against the
      repo.
- [ ] For `briefed-review`: the verdict is GO at the current head.

Tell the owner which lines you ticked by running something, and which by reading.

## Briefed rounds

`.agents/testing-and-review.md` → "External review" is the procedure: the brief, how
to start the round with `delegate_task`, and how to answer it. The loop adds:

1. Start the round as soon as CI is green and the opening automatic pass is answered,
   or named in the brief as open. It never waits for a clean pass, and it doesn't need
   the worker's final message.
2. A P1 or P2 goes back to the worker's thread to fix. A fix is a new head: run the
   next round, with a new brief, on that head. Once a briefed round has run, the
   Codex connector isn't asked again: the round is the read that counts.
3. When the head moves after a GO for another reason (an automatic finding fixed, the
   base merged in), run a short round briefed on the new commits only. When they carry
   no hand-written code (a merge whose tree equals a mechanical one outside the
   conflicted documents), check that yourself, and say in your report that you did and
   how.
4. P3s on a GO become lines on the rolling backlog issue (`AGENTS.md` → Workflow),
   each with the PR and the round it came from. Propose an issue of its own to the
   owner only for one that loses or misstates recorded data. Folding one into the PR
   moves the head, so the round repeats.
5. The worker answers the review on the PR, a GO included, and brings the PR body's
   coverage record up to date with it. It has usually handed back before the round
   posts, so send the review's link to its thread and say whether a push is wanted.
6. **Change tracks when the rounds loop.** Stop and go to the owner when a PR gets a
   second NO-GO, or when a round's finding lands in the function or rule the last
   round's fix touched. More patching there buys another round. Bring the options with
   your recommendation: ship the PR as scoped, state its contract honestly and file the
   structural fix; or make the structural fix here, when it's small and in the PR's own
   files. **The options always include a scope cut and a diagnosis,** and a bigger
   fix at the same level is never the only thing on offer.
7. **A recurrence gets a diagnosis, not another verdict.** When findings keep landing
   in one mechanism, the next brief is `.agents/review-brief.md` → "The diagnosis
   brief": the cause, alternatives tried on rows, and what could leave scope. A
   verdict brief asks for defects and gets them (`.agents/lessons.md` → "A design
   chased through the automatic review").

## A design-seat issue

An issue on the design seat (the schema design first) produces a document, not code,
and its review runs in a fixed order:

1. **Questions first.** The design seat's first deliverable is short: the inventory
   of what the document will hold (for a schema, the tables), and every question for
   the owner, which is each place the brief says two things, is silent, or marks
   something as the first to cut. The owner answers before the full document is
   written. A disagreement with the brief is raised as a question, addressed to the
   owner, and never designed around.
2. The design seat writes the document and opens the PR.
3. The implementer seat checks the document against the rules in `AGENTS.md` line by
   line, and posts the check on the PR as a comment. It starts once the opening
   automatic pass is answered, and doesn't wait for a clean one.
4. A briefed round, as for any `briefed-review` PR, judged against the bar the
   readiness comment names.
5. The owner signs off, on the PR. The issues that build on the document depend on
   that sign-off, not just on the merge.

A design has no suite, so the automatic review never converges on one: each pass
finds the next local defect. The Codex connector's two passes are spent early, and
everything after them is steps 3 to 5.

## When a model refuses

Some of this repository's work looks like offensive tooling to a safety filter, even
though it's the owner's own instance: OAuth and token handling, ingress and
rate-limit tests that send hostile input, and security scans and their follow-ups. A
worker, a reviewer or you may be refused or cut off partway through.

A refused review round is rerun on the refusal fallback (Roster) without asking: the
owner gave that as a standing word on 2026-12-09. Say in your next report what was
refused, at which step, and the refusal message word for word. Refused *work on an
issue* still goes to the owner first, with the same three things, and continues on the
fallback, started from T3 Code, on the owner's word. The owner can also run it in the
Codex app with Daybreak Blue enabled.

**A refused review round** needs no new file, and it is run again whole, not continued.
A refused run posts nothing, and a verdict has to come from one run that saw
everything. Start the round as `.agents/testing-and-review.md` →
"Starting a round" says, with the same brief and this target: model `gpt-6-sol`,
options `reasoningEffort: high` and `cyberAccessProgram: daybreakBlue`. Later rounds
on the same PR use the same target. The reviewer is still from outside the author's
model family, so the round counts like any other. The refused run's partial draft and
logs are evidence for the author, never a review: nothing in them is a finding until a
posted review carries it. Check what the refused run left behind (worktrees,
databases, images) before the rerun takes its lane.

PR #123's round 1 went this way on 2026-12-06: GPT-6.1 Sol was cut off during the
mutation replay, and the rerun and round 2 both completed on the fallback.

**Refused work on an issue:**

1. Leave the branch as it is, with everything committed and pushed.
2. Write `.dev/<issue>/manual-handover.md` in the main checkout. The session that
   picks it up, whether the owner starts it in the Codex app or you start it on the
   fallback through T3 Code on the owner's word, has no context, so the file stands
   alone:
   - the repository, the branch and the issue number, with "read `AGENTS.md` and the
     issue first";
   - what is done, by commit;
   - the step that was refused, and the refusal message word for word;
   - what is left on the issue's acceptance list;
   - how to finish: push to the same branch, and name the model in the PR body's
     opening line.
3. Tell the owner the path and that the issue is waiting on them. Carry on with other
   ready issues.
4. When the branch moves again, verify it as you would any worker's result. The part
   the fallback model wrote comes from the briefed reviewer's own model family, so its
   briefed round goes to a Claude model that didn't write the PR.

Send the same task to the same seat again only when the refusal is plainly about
wording in your brief. Retry once, then hand over.

## Hand-off entries

- A worker in a worktree doesn't commit to `main`. It ends its final message with its
  entry, and you commit it.
- **One entry per issue, committed after the merge.** Take the worker's entry as
  written and add a `Merged:` line under **Done**, with the merge commit, how each
  review ended, and any follow-up issues filed. Commit it before the merge only when
  the PR will sit unmerged past the end of your session.
- Then apply the rotation rule in `HANDOFF.md`'s header. Count the entries yourself.
- **End your own session with an orchestrator entry on top.** It holds live state for
  the next orchestrator: what is merged, what is in flight and in which lane, which
  issues are ready, what's waiting on the owner, and the wave you would start next.

## Stop for the owner

Ask before any of these. Everything else in the loop is yours.

- Merging a PR.
- Filing or closing an issue, creating a milestone or a label, posting a wave's
  readiness comments, or removing a label.
- Starting an issue labelled `owner`, or the part of an issue that needs a real
  account, a real device, the test host or a deployed instance.
- Anything `AGENTS.md` → Git conventions calls outward-facing: a tag, a release, a
  registry write, a repository setting or integration, the repository's visibility.
  The docs site is the same.
- Any change to `docs/brief.md`, and any change that reverses a call `AGENTS.md` or a
  spec records as the owner's, or a settled decision.
- Writing application code outside an issue's Scope.
- A review loop, as "Briefed rounds" step 6 describes.
- A refusal or safety block on legitimate work, except a refused review round, which
  is rerun on the refusal fallback ("When a model refuses") and reported.
- Changing a seat in the roster, or the number of lanes.
