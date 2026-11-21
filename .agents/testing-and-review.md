# Testing and review — how it is done here

This is procedure, kept current and edited in place. When something here changes (a
harness gains a flag, a reviewer's limits move, the release gate gains a step),
overwrite the line rather than appending a note below it. The reasons behind these
steps go in `lessons.md`, and the binding short-form rules are in `AGENTS.md`.

**Read this** before writing a regression test, before opening a PR for review, when
responding to a review, and before cutting a release. You don't need it on every
turn, which is why it isn't in `AGENTS.md`.

Nothing is built yet. A section whose subject doesn't exist yet has its heading and
one line naming the M0 issue that creates it. That issue replaces the line with the
procedure. Until the M0 drafts are filed as issues they're cited by title. Replace
each title with its issue number when the issues are filed.

Contents: [Running the suites](#running-the-suites) ·
[More than one session at a time](#more-than-one-session-at-a-time) ·
[Writing a regression test](#writing-a-regression-test) ·
[Concurrency tests](#concurrency-tests) · [Fixtures](#fixtures) ·
[Mutation testing](#mutation-testing) · [CI](#ci) ·
[External review](#external-review) · [The release gate](#the-release-gate)

---

## Running the suites

Created by M0 *Starter template*: the table of suites with their commands and the
counts on `main`, the from-empty e2e run, and the cloud-session notes.

Two rules hold from the first suite:

- **The backend suite runs against a real Postgres,** migrated through both
  directions at session start. One test session per database: two sessions that
  share a database interfere with each other's truncation and migrations.
- **A green run against a database that wasn't migrated from empty isn't the run CI
  does.** Before you trust an e2e result, run it against a database created and
  migrated from empty, and check that every row count is zero afterwards.

### More than one session at a time

Two sessions on one machine (an orchestrator's worker, a reviewer beside an author)
share three things unless told otherwise: the checkout, the test database and the dev
servers' ports. Every session gets its own of each.

- **Its own checkout:** a git worktree. Two sessions in one checkout race each other's
  branch switches and uncommitted edits, and a mutation harness that restores its
  targets from backups silently reverts what another session wrote to them.
- **Its own test database,** named by `TEST_DATABASE_URL`. That also keeps a branch
  with a migration from moving the shared database past another branch's Alembic
  head.
- **Its own ports,** so that a browser test never exercises another checkout's
  servers.

The variables and the recipe (`N` for anything unique to the session, usually the
issue number, and `LANE` for the lane, with the main checkout keeping the defaults)
are created by M0 *Starter template*. When the session ends, drop its databases and
remove its worktree.

---

## Writing a regression test

The checklist. `AGENTS.md` carries the short form, and `lessons.md` will carry the
case that taught each line here once this repository has one.

1. **Reproduce first, at the head under review.** Every finding is reproduced before
   it's fixed. A fix for a defect nobody reproduced is a guess.
2. **List the field's values before writing assertions:** null, empty, whitespace,
   the derived or default value, and something that genuinely differs. Drive at least
   the null and the default. In this model, *unknown* is a value of its own (rule 6):
   an unknown cost, an approximate or unknown `occurred_at`, an allocation left
   unknown. For a field a protocol defines (OAuth, OIDC, MCP), the value space is the
   protocol's, unrecognised values included.
3. **List the record's states.** Draft or confirmed, installed or loose, open or
   closed, in service, retired or disposed, the action (create, update, skip, error),
   the import mode: whichever classification decides the shape of the structure the
   fix touches. Drive at least two, and prefer the one that makes the structure
   non-empty.
4. **When one matrix in a file varies a state axis, every matrix over the same field
   owes a reason why it doesn't.** The neighbouring test is the cheapest place to
   notice.
5. **Rows that diverge need more than one row.** A tenancy rule needs a second tenant.
   A tree rule needs depth (a part in a part in a system). A lineage rule needs a
   chain longer than one (a replacement of a replacement). A rule about timing needs
   the timing pinned, not hoped for.
6. **Assert the layer that spoke and the error class,** not a substring two layers
   happen to share, and not merely that a refusal happened. Where the point of the test
   is which status a bad input earns, use a client that returns the 500 as a response
   rather than raising it into the test.
7. **Assert the named thing, not containment.** "The drive is somewhere in pve02's
   tree" can't see a mechanism that moved it from one bay to another.
8. **Never derive the test's subject from the code under test.** A parametrize list
   built by calling the function being tested can be emptied by a mutant, and an empty
   parametrize *skips*. Read the list from the spec, the fixtures or a literal.
9. **Behaviour that crosses layers gets a shared fixture,** read by both sides, not a
   hand-maintained list per side.
10. **Run the suite against the unfixed code, and check *which* tests go red and why
    each one does.** That step is necessary, not sufficient: a red test proves only
    that it detects the case you thought of. Do it in a **worktree**, never with `git
    checkout <branch> -- <paths>`, which can discard uncommitted work. Size and assert
    off literals, not off the fix's new constant: a test naming a symbol the old tree
    lacks fails to import, and that masks the whole file.
11. **Then mutate the fix, one place at a time.** A fix that lands in several
    equivalent places (REST and MCP, preview and confirm, the importer and the
    service) is checked by breaking each place separately. Breaking the fix as a whole
    proves only that the test sees *a* fix.
12. **State the negative controls in the PR body:** which tests fail against unfixed
    `main`, and why each one does. Reviewers here check the test claim before the
    diff.

---

## Concurrency tests

The UI, REST and MCP write concurrently by design, and the importer and changeset
confirm write too, so races are in scope. These held up in the sibling projects:

- **Coordinate on Postgres state, not on sleep.** Wait for the racer either to finish
  or to show up in `pg_stat_activity` parked on the lock, and fail if neither happens.
  A sleep creates an opportunity, not an occurrence.
- **Under the write gate (rule 18), launch the racer as a task and await it after the
  operation under test.** Awaiting it inline while the operation holds the gate
  deadlocks the test against itself.
- **A pinned barrier** (a third transaction holding a row lock so writers park on it)
  is safe only when the code under test takes a single lock and always releases it.
  Where pinning would put the test inside a lock cycle, **repeat the race and assert
  the end state** instead, and check that the repeat count catches the unfixed code
  every time.
- **A test pool that opens a fresh connection each time hides anything that leaks
  back into a pool** (an isolation level, `READ ONLY`). Test that with an engine of
  its own and a pool size of one.

---

## Fixtures

- **The second-tenant fixture** is created by M0 *Migration 001*, whose tests insert a
  second tenant to prove the composite foreign keys and the per-tenant uniqueness
  rules. The visibility suite that uses it for lists, search, exports, MCP and
  digests (brief → *Tenancy readiness*) is M1's.
- **The golden archive** (an export pinned member for member, so that a format change
  is a visible contract change) is created by the M1 issue that declares the
  Serialbox CSV format.
- **The worked examples** (ATLAS, ORION, pve02, the NAS drives, the new PC, the
  network spreadsheet) are traced through the schema by M0 *Schema design*. Turning
  them into fixtures is M1's.

---

## Mutation testing

Created by M0 *Starter template*, which copies the hand-rolled, tracked harness with
no cases. Each case is a label, a file, an exact source string, its replacement, and
the test selection that must go red. A PR adds the cases for the rules it implements.

Two rules hold from the first case:

- **An anchor that matches zero places or two is a failure, not a skip.** A mutant
  that never applied hasn't been killed.
- **Say "mutation testing",** not "neutering" or "sabotage": the plain term is the one
  reviewers and safety filters both read correctly.

---

## CI

Created by M0 *Starter template* (the jobs) and M0 *CI* (when each job runs, sized for
a private repository's Actions minutes until the repository is public). *CI* writes
the table of what runs on which event here, and the switch to make when the
repository goes public.

---

## External review

In the sibling projects, reviews found what tests didn't on every branch that touched
a boundary. So the loop is part of the process, not a formality.

### When to buy one

**Buy a review for a shared mechanism everything flows through.** A small, local
change whose worst failure is a false refusal rides on the automatic reviews instead.
The call is the `briefed-review` label on the issue, set at triage, or added once the
work turns out bigger than it looked (`orchestration.md` → "A ready issue", and step 7
of its loop). State the call and the reason in the hand-off entry.

### Which reviewer

**Every PR gets the automatic GitHub reviews. A PR whose issue carries
`briefed-review` gets a briefed round as well.**

- **The automatic reviews** read the diff. Neither runs this repository's suites, so a
  clean pass isn't a measured GO.
  - **The Codex connector** reviews when a PR opens. Re-run it with a PR comment,
    `@codex review`, optionally followed by what to look at. On a PR that owes no
    briefed round it has to cover the final head, because it's then the PR's one read
    from outside the author's model family.
  - **Greptile** reviews a PR's first push on its own, and that pass is a bonus:
    answer what it finds, and don't wait on or ask for another. Re-runs are the
    owner's to trigger, and the plan caps them each month.
  - Both need enabling on this repository first. That's the owner's to-do.
- **A briefed round** is the review this repository relies on: Codex, GPT-6.1 Sol on
  high, started through T3 Code (below). Browser and Docker legs run there, so the
  route doesn't depend on the kind of change. When you're unsure whether a PR owes
  one, run one.
  - **Outside T3 Code,** the owner pastes the same one line into the Codex app.
  - The Claude Code plugin's task route is for a round with no browser or Docker leg,
    when neither of those is available (`review-brief.md` → its footer).
- **Which model holds which seat** is `orchestration.md` → "Roster". Each reviewer's
  measured record on this repository starts here once it has one: its rounds, what
  they found that nothing else had, and where its remedies needed measuring.

### Starting a round

The orchestrator starts a round, or the authoring agent in a session that has no
orchestrator:

1. Write the brief from `review-brief.md`, and save it as
   `.dev/<issue>/review-brief-<round>.md` in the main checkout.
2. Call `delegate_task` with `target` provider `codex`, model `gpt-6.1-sol`, option
   `reasoningEffort: high` (T3 Code's default for Sol is lower, so set it), `role:
   review` and `isolation: worktree`. The task is the one line, *"Follow the review
   brief at `<absolute path>`"*. The file stays in the main checkout, and the worktree
   reads it by that path.
3. Tell the owner in a few lines what the round asks, and link the thread. Completion
   wakes the session, so don't poll.
4. Read the posted review, and check what the run left behind: `git worktree list`
   (T3 Code's worktree and branch stay until removed), ports, databases, temp
   directories, `.dev/<issue>/`.

**Each round is a new `delegate_task` with a new brief,** never a message to the last
reviewer's thread. What carries over is the PR thread and the coverage record.

**The review posts on the PR,** as a public record of what came up and how it was
answered, and the next round reads that thread. Don't run a suite against the
reviewer's database while it runs.

### Briefing a reviewer

**The brief is a template, `review-brief.md`.** Fill in its `‹slots›`, and don't write
a brief from memory: the fixed sentences are the wording that has worked. The last
section of the file is the checklist that produces the per-PR "where I'd push"
bullets, which is where the findings come from. The reasons for the fixed parts:

- **One line, not a wall of text.** The reviewer reads the file.
- **Prepare the environment first.** A worktree has no `.env` and no dependencies, and
  shares the main checkout's database and ports unless told otherwise. So the brief
  gives the reviewer a lane, says what to symlink and what to install, and says that
  HTTP reproductions never touch the dev database.
- **Tell it where to post:** `gh pr comment N --body-file <path>`. Use `--body-file`,
  not `--body`, because a shell string mangles backticks and `$`. A review that can't
  run a leg says so and lists what it didn't re-measure, and that isn't a NO-GO.
- **Give the reviewer two jobs, in order: the whole contract first, the claims
  second.** A brief that says exactly how to verify the reported fixes gets those
  verified very well, and steers the reviewer past everything outside the author's
  test plan. So the reviewer first writes its own list of the feature's surfaces and
  each field's value space, compares it with the PR body's coverage record, and probes
  the gap before it checks anything the author claimed.
- **Carry a coverage record in the PR body,** updated every round: surface by surface,
  what was checked, by what and at which head; what's unresolved; what's explicitly
  untested. Findings survive in the thread, but tentative concerns, unexplored paths
  and the reasons for choosing particular checks don't. Every round through T3 Code is
  a fresh session that otherwise rebuilds its understanding from the newest brief
  alone.
- **Point it at the test claim, and tell it to re-measure.** The PR body lists which
  tests fail against unfixed `main` and why. That's the claim most worth checking, and
  the author's counts are the first thing to get wrong.
- **One reviewer per round,** from a different model family from the author's. Don't
  push to the branch during a round.

### Responding to a review

1. **Open with the attribution line and close with the sign-off** (`AGENTS.md` → Git
   conventions), in every reply and every round. Name the head: *"response to the
   Codex review, at head `9d751ca`"*.
2. **Reproduce each finding at the reviewed head** before touching anything. Then fix
   it, then re-verify by mutating, not by reading.
3. **Answer each finding** in the reviewer's numbering, and say what was done: fixed
   at `<sha>`, filed as #N, or declined with the reason. When a finding is right about
   the defect and wrong about the remedy, say both halves.
4. **Triage severity by real exposure, not by the bug's shape.** An unreleased project
   is a legitimate input to a P-level. Say so, rather than rating a shape.
5. **Push back on the wrong ones,** on the PR, with the evidence (the type, the
   version, the test), so they aren't left standing for the next reader.
6. **Expect another round.** Merging on a NO-GO throws away the review it was sent out
   for. If rounds keep landing in the same function, stop patching it and look for the
   rule one level up.
7. **A P3 alone isn't a NO-GO.** A reviewer whose every finding is a P3 and whose
   verdict is NO-GO must say, in each finding, why it can't merge and be fixed later in
   a separate issue, with a reason specific to this merge. Without that, the verdict is
   GO and the P3s are follow-ups to file. Whether a justification holds is the owner's
   call, not the author's, and a P3 the author can fix cheaply can still be fixed
   before the merge.
8. **File the siblings a review turns up** as issues of their own. Don't fold them in
   unless they share the root cause and the branch says so.
9. **Update the coverage record** in the PR body: what this round checked and at
   which head, what it opened, and what stays explicitly untested. The next reviewer
   reads it before the reply.
10. **After the merge, check the state of every issue the PR names,** including the
    ones meant to stay open (`AGENTS.md` → Git conventions, on closing verbs).

`gh pr merge` works from an agent session. When asked, try it once, and if it's
refused, hand over the command rather than routing around it through the API.

---

## The release gate

Created by M0 *Starter template*, which copies the candidate-and-promotion release
workflows and the deployment gate. The first alpha is the gate's first run, and the
runbook goes into `releases.md` then (`README.md` → "Add these when first needed").

Three rules hold from the first release:

- **Every tag, release and registry write needs the owner's explicit word,** each
  time.
- **Release notes lead with what alters data someone already has,** and a migration
  that has to guess is disclosed as one, with what a downgrade loses.
- **A restore is part of the gate.** The backup that covers the database and the
  attachments is restored, by the documented commands, before the release ships
  (brief → *Deployment and operations*).
