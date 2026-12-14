# Briefing an external reviewer — the envelope

Every PR gets the automatic reviews. A **briefed round** is the heavier check, owed by
a PR whose issue carries `briefed-review`. The reviewer checks out the head, runs the
suites, writes down the contract on its own before reading the author's tests, and
breaks the code to see the tests go red.

A round starts from a brief. The parts that recur are the ones that cost time when
they're forgotten: `--body-file`, not `--body`; the phrase *mutation testing*; a
worktree rather than `git checkout --` for the negative control; the attribution
line. This file holds them once. The agent opening the PR, or its orchestrator,
fills in the `‹slots›` and **saves the finished brief as
`.dev/<issue>/review-brief-<round>.md`** (gitignored, in the main checkout). It then
starts the round through T3 Code with **one line** as the task: *"Follow the review
brief at `<absolute path>`"* (`testing-and-review.md` → "Starting a round"). Outside
T3 Code, the owner pastes that line into the Codex app. Either way, a few lines in
chat say what the round asks. **The whole brief isn't printed in chat:** the reviewer
reads the file. `testing-and-review.md` → "External review" says why the fixed parts
say what they say. This file is the shape, not the why.

**The PR body is the payload; the brief is the envelope.** The brief points at
sections of the PR body by heading rather than repeating them, so the PR thread stays
the one record that a second round reads. That works only if the PR body has the
sections.

## The PR body

| Section | Holds |
| --- | --- |
| opening line | the attribution (`AGENTS.md` → Git conventions) and the head sha |
| **What** | the change, by file; which rule or spec section it serves; what it deliberately doesn't touch |
| **Deliberate calls a reviewer may disagree with** | numbered, each with its reason: the list the reviewer judges. Any change the PR makes to `docs/brief.md` or a spec is one of these |
| **Tests** | the new files and counts; the value axis, state axis, surfaces and controls |
| negative control (in Tests) | *N red / M green on unfixed `main`*, what the greens are, and sampled reds on the intended assertion |
| mutation pass (in Tests) | a table, mutant → killed by, and the exact tuples in a `<details>` block when the tracked harness doesn't carry the cases |
| **Coverage record** | the whole feature, surface by surface: what was checked, by what, at which head; what's unresolved; what's **explicitly untested**. Updated every round, because findings alone don't carry continuity from one round to the next |
| closing line | suite counts, lint, build, migration yes or no, then the sign-off |

A docs-only PR keeps What, Deliberate calls and the Coverage record (what was checked
against what), and says it has no tests.

---

## The template

Everything outside `‹…›` is meant to be sent as written. Trim a paragraph only if it
genuinely doesn't apply (a docs-only PR has no mutation pass). Don't paraphrase the
fixed sentences: they're the wording that has worked.

````markdown
Review PR #‹N› on DeusMaximus/serialbox — branch `‹branch›`, head `‹sha›`, against
`main` at `‹main-sha›`. It closes ‹#issue(s)›. Read the issue, the PR body,
`AGENTS.md` (the rules — ‹the numbered rules this touches› are the ones in play), the
sections of `docs/brief.md` and of the specs the issue cites, and
`.agents/testing-and-review.md` ("Writing a regression test", "External review →
Responding to a review") before the diff.

**Context, one paragraph.** Serialbox is a self-hosted inventory for personal and
household technology, built around items that keep their identity, the systems
assembled from them, and their coverage and history; not yet released. ‹Two or three
sentences: the defect or feature in the issue's terms, and what this branch does about
it — file names, not adjectives.› ‹No migration / one migration, additive / migration
001.› The model is single-tenant today and tenant-ready by rule 15: a second tenant
exists only in the tests.

**Environment is ready.** You're in a worktree of your own, cut from the commit the
session that briefed you is on, which is not the PR's head: run `git fetch origin` and
`git checkout --detach ‹sha›` before anything else, and confirm `git rev-parse --short
HEAD` prints `‹sha›`. The main checkout is `‹absolute path of the main checkout›`.
‹What to symlink from it and what to install: the setup `AGENTS.md` → Commands gives.›
You are lane ‹L›: before you run any suite or server, set up as
`.agents/testing-and-review.md` → "More than one session at a time" says, with
`N=‹issue›r‹round›` and `LANE=‹L›`. Other sessions are running beside you on the
defaults. Don't migrate the dev database or run reproductions against it: HTTP
reproductions go through the test suite's fixtures. A scratch test of your own goes
under `backend/tests/` in your worktree, never outside it: the suite's `conftest.py`
has to load before any module of the app's, or the app keeps the dev database's URL
and the migrations fixture takes that database down to base (it happened on
2026-12-10). Delete it before you finish. Keep other scratch files in a temp
directory of your own and delete it before you finish, and drop the databases you
made. The one thing to leave in `.dev/‹issue›/` is your review, as
`review-‹round›.md`. **One test session at a time in your database.** ‹The suites to
run and how, from `AGENTS.md` → Commands; or "docs-only: no suite to run".›

**Two jobs, in this order.** *First,* examine the complete feature contract on your
own. Before you read the author's test plan or the "where I'd push" list below, write
down the surfaces the feature has and the value space of every field the spec, the
brief or the issue defines on each, including "unknown" wherever rule 6 says a value
can be unknown. Then compare your list with the PR body's *Coverage record*, which
says what the author checked, by what and at which head, what is unresolved, and what
is explicitly untested. Anything on your list and not in that record is yours to probe
before anything else; an "explicitly untested" entry is a question, not a pass.
*Second,* verify the author's claims (the negative control, the mutants, the
deliberate calls) as below. Killing every listed mutant proves those tests detect
those defects; it says nothing about completeness. ‹If this is a later round in the
same PR: the coverage record is the continuity between rounds — the thread holds the
findings, not the tentative concerns or the paths nobody walked; read it before the
newest reply.›

**Check the test claim — it is the claim most worth checking, and re-measure the
numbers rather than reading them: the author's counts are the first thing to get
wrong.** The PR body's *Tests* section says ‹N red / M green› on unfixed `main`, and
names what the greens are. Verify that in a **git worktree** of `main` (`git worktree
add <temp path> main`), copying the new test file(s) in — not `git checkout <branch>
-- <path>`, which can discard work. Check *which* tests go red and *why*: each should
fail on the assertion that names the defect ‹e.g. `201 == 409`, `DID NOT RAISE
ToolError`›, not on setup or an unrelated 500. Then all green at `‹sha›`. Remove the
worktree when you're done.

**Then mutation testing.** The PR body has a table of ‹K› single-site mutants it says
were all killed — count the rows, and check that an anchor or two really matches
once‹, and the exact tuples (anchor → replacement → selection) in a collapsed block›.
Re-run the ones you think are load-bearing — at minimum ‹two or three labels, and
why those›. Make sure the tree is clean before you mutate, and restore from a backup
copy afterwards, so a failed restore shows in `git status`.

**Rules in play.** ‹The `AGENTS.md` rules this change touches, one line each.› Check
each against the diff, and against every writer: REST, MCP, the importer, and
changeset preview and confirm. For any read path, check the visibility rule (rule 11)
and the tenant key (rule 15) on every related record in the response, not only the one
asked for.

**The PR body's "Deliberate calls" — judge each.** ‹Restate them in one line apiece,
numbered as on the PR, so the reviewer answers in the same numbering.› Say if you'd
overrule any. A change to `docs/brief.md` or a spec is the owner's to approve: say
whether the evidence for it holds.

**Where I'd push, because these are assumptions rather than proofs** — the author's
list, which comes after your own coverage list above, not instead of it:

- ‹Each bullet: one assumption, what would falsify it, where to look. Three to six.
  See "Filling this section" below.›

**Severity by real exposure, not shape:** an unreleased project that will be public
and self-hosted is a legitimate input to a P-level.

**A P3 alone isn't a NO-GO.** If your verdict would be NO-GO and every finding is a P3,
justify in each finding why it can't merge and be fixed later in a separate issue. A
reason that holds is specific to this merge: for example, something a later fix
couldn't recover, or a contract that's hard to change once shipped (a migration, the
CSV format). "It's a real defect" or "this PR introduced it" isn't enough alone.
Without that justification the verdict is GO, and you list the P3s as follow-ups to
file. Rate severity first, and don't raise a P-level to reach a verdict.

**If something can't run,** say so at the top and list every claim that depended on it
as not re-measured. That isn't a NO-GO, and it's never verified by reading.

**Output.** A verdict (GO / NO-GO), then findings numbered with P1–P3, each with the
reproduction at `‹sha›` and the remedy — say both halves if the defect is right and the
obvious remedy is wrong. Open with the attribution line and close with the sign-off:

```
‹reviewer attribution line — see the footer for your reviewer›
…
‹reviewer sign-off›
```

Post it with `gh pr comment ‹N› --body-file <path>` — `--body-file`, not `--body`,
because a shell string mangles backticks and `$`. Write the file first, then post
once. The PR thread is the session memory for the next round, so don't leave findings
only in this chat.
````

---

## Reviewer footers

Pick one. It supplies the two `‹reviewer …›` slots and adds its own last paragraph.
The reviewer names itself and its version.

**Codex (GPT-6.1 Sol, high): the default,** for any size of PR and for every round.

```
**Codex (OpenAI, ‹your model›) — independent review of PR #‹N›, replayed at head `‹sha›`.**
— **Codex (OpenAI, ‹your model›)**
```

(*independent re-review* or *third independent review* on later rounds.) Add:

> Replay, don't read: for each finding, a focused reproduction at the head, and which
> final-state assertion it fails on. If rounds keep landing in the same function, say
> so — that is a signal about the rule, not the patch. End with the coverage you added
> this round — surfaces and fields you examined that the PR body's record did not list,
> and what you left unexamined — so the next round starts from it rather than from the
> brief alone.

**Codex through the Claude Code plugin (the `codex:codex-rescue` task route).** Only
for a round with **no browser and no Docker leg**, when T3 Code and the Codex app
aren't available: its sandbox can't start a browser. The attribution lines are the
same as for Codex above. A plugin round **returns its review in the task output and
doesn't post on GitHub**, so replace the template's last paragraph ("Post it with `gh
pr comment`…") with:

> Return the full review as your final message. **Do not post to GitHub and do not
> run `gh pr comment`** — this round's output goes back to the author's session. You
> are in a `workspace-write` sandbox with no approval prompts: if something the brief
> asks for cannot run there (a browser, the Docker socket, a write to `.git`), say so
> at the top of your verdict and list every claim that depended on it as **not
> re-measured** — never mark it verified by reading. Leave the tree exactly as you
> found it: `git status --short` empty, on the same branch and head, no servers left
> running, any database or clone you made removed.

Hand it over with `--prompt-file <path>`, never as a shell string. Afterwards, check
what an unattended write-capable run left behind: the branch and head, `git status`,
stashes, worktrees, ports, databases, temp directories. If the round finds something
real, the record still has to reach the PR: fix it, and note the pre-review and its
finding in the PR body's coverage record.

**Claude Code (Opus or Fable),** for a PR GPT-6.3 Astra wrote (Opus 5.5, high: the
roster's seat) and for one the refusal fallback model wrote part of
(`orchestration.md` → "When a model refuses"). Then the author is from the Codex
reviewer's family, and a Claude model that didn't write the PR reviews it instead.
Say in the brief which model wrote which commits.

```
**Claude (Anthropic) — independent review of PR #‹N›, at head `‹sha›`.**
— **Claude ‹Opus 5.5 / Fable 5.2› (Anthropic)**, via Claude Code
```

---

## The diagnosis brief

The template above asks for defects and a verdict, and it gets them. When findings
keep landing in one mechanism (`orchestration.md` → "Briefed rounds", steps 6 and 7),
another verdict round finds the next defect and still names no cause. Send this
brief instead. It ends in a recommendation for the owner, not in GO or NO-GO, so it
doesn't count as a round. Save it as `.dev/<issue>/review-brief-<n>-diagnosis.md` and
start it the same way.

````markdown
Design review of ‹the mechanism› in PR #‹N› on DeusMaximus/serialbox — branch
`‹branch›`, head `‹sha›`, against `main` at `‹main-sha›`. The PR closes ‹#issue›.

This is not a defect-finding round and it does not end in GO or NO-GO. ‹K› passes
have each found a new defect in one part of this work, and each fix has been followed
by another. The owner wants to know what is actually wrong. Your job is a diagnosis
and a recommendation.

Read, before the diff: ‹the `AGENTS.md` rules in play, the brief's sections that put
requirements on the mechanism, the spec sections that describe it, and the owner's
answers that bear on it›. Then the PR's thread.

**Context, one paragraph.** ‹What the project is, what this PR is, and what the
mechanism does, in the issue's terms.›

**The history you are diagnosing.** ‹One line per pass: who, at which head, what it
found, and what the author changed in answer. Include the ones the owner has since
taken out of scope, marked as such.›

**What to answer, in this order.**
1. **The root cause.** What property of this design makes each new combination a new
   defect? Name it in terms of what is stored and what is derived, not as a list of
   the defects.
2. **What the brief actually requires.** Write the list yourself, as checkable
   statements. Say which parts of the mechanism serve no statement on it.
3. **Whether something simpler meets the list.** Propose at least two alternatives
   and compare all three against ‹the rules in play›, on ‹two or three named cases,
   one of them from the history›. Use rows or running code, not prose.
4. **What could leave this milestone.** ‹Name what the brief itself marks as
   cuttable.› Say how much of the mechanism each cut removes, and what could then not
   be recorded or done.
5. **If the present design is right,** say so, and state the one property that would
   make it checkable.
6. **Your recommendation,** as ranked options with what each costs: keep and prove,
   simplify, or cut scope.

**Environment.** ‹As in the template above: the checkout, the lane, a database of its
own, what it may read and what it must not touch, what to leave behind.›

**Measure, don't only read.** Reproduce the open findings at this head. For each
alternative, show the rows and the results for the named cases. Say which figures you
produced and which you reasoned.

**Limits.** ‹What can't be exercised because it doesn't exist yet. What is out of
scope.› A decision the owner has made can be questioned only where your diagnosis
shows it is part of the cause: say so plainly if it is.

**Output.** Open with the attribution line and close with the sign-off, as in the
template above, with "design review of ‹the mechanism›" in place of "independent
review". Lead with the root cause in two or three sentences, then the
recommendation, then the evidence. End with what you examined and what you left
unexamined. Post it with `gh pr comment ‹N› --body-file <path>`.
````

Give the reviewer the whole history, including what the author changed each time: a
fresh session sees only the newest state, and the pattern is in the sequence.

---

## Filling "Where I'd push"

This is the one section a template can't write, and in the sibling projects it is the
one that found the most. Answer these questions about the branch. Each answer that
comes down to "I reasoned, I didn't prove" is a bullet:

- **Which rule** (`AGENTS.md` number or spec section) does the change serve, and
  **which paths** did the sweep cover, exclude, and why? Name the exclusions: the
  reviewer checking the sweep is the cheapest second pair of eyes on it.
- **What does the fix assume about its neighbours?** The importer, changeset replay,
  the other writers, a write gate already held, an order of checks. Where two
  calculations are meant to agree (inventory spending and system cost, preview and
  confirm), say which way you believe any disagreement falls, and ask for the
  counter-example.
- **What would a client notice changed:** a status code, a stored value, a message,
  a CSV column?
- **Which test is least deterministic** (a race, a timing pin, a repeat count), and
  what is the evidence it's enough?
- **What did you decide rather than derive,** and would you mind being overruled?
  Those usually belong in the PR body's Deliberate calls. Point at them here only if
  you want a second opinion specifically.

Three to six bullets. With more than that, the reviewer reads the list as a checklist
to tick rather than as places to dig.
