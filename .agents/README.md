# .agents/ — process material for coding agents

This isn't user documentation; that lives in `docs/`. This directory holds what
agents, and the people working with them, need *between* sessions. It's kept out of
the always-loaded `AGENTS.md` so it costs context only when someone reads it.

- `orchestration.md` is the loop for the session that hands issues to worker
  sessions. It covers what makes an issue ready, what can run together, which model
  takes which seat, the worker brief, what to check before a PR is called ready, and
  where to stop for the owner. Read it when you are orchestrating.
- `review-brief.md` is the PR-body shape and the fill-in template for briefing an
  external reviewer. Read it before opening a PR, and when a PR owes a briefed round.
- `testing-and-review.md` is the procedure, edited in place: running the suites,
  writing a regression test, CI, which reviewer for what, how to answer a review, and
  the release gate. Several of its sections are placeholders until the M0 issue that
  creates their subject has landed.
- `lessons.md` holds the case histories behind the rules in `AGENTS.md`: what a
  defect cost, what a test missed and why. It's append-only with stable headings, and
  it's empty until this repository earns its first lesson.
- `handoff/YYYY-MM.md` holds archived `HANDOFF.md` entries, verbatim, newest first,
  one file per month. `HANDOFF.md` in the repo root keeps the five newest, and its
  header has the rotation rule and the grep recipe. Grep an archive; never read one
  whole. The directory appears with the first rotation.

Scratch that shouldn't be committed (filled-in review briefs, reviews, drafts,
manual hand-overs, spike working files) goes in `.dev/<issue>/`, which is gitignored.

## Add these when first needed

Each file starts on the day it has real content, written from what happened in this
repository.

| File | Start it when | Holds |
| --- | --- | --- |
| `spikes/<issue>/` | an issue calls for a spike | the harness and raw output a later session can re-run, never code the app imports; the issue comment is the record |
| `releases.md` | the first release candidate is built | the maintainer's release runbook and update policy: candidate, gate, tag, promotion, publication |
| `next-release.md` | the first PR that changes user-visible behaviour after the first alpha | what the next release owes the release notes, the README and the docs site, one entry per change, written in the change's own PR |
| `deployment-gate/` | the starter template brings the deployment gate over | what a prepared test host needs for the release gate's deployment phase |

## Where this process comes from

This process is inherited from two sibling projects by the same owner. It adapts
plamotrack's process (its roster is dated 2026-11-19), which is the newer of the two
and the closer match (Postgres, Alembic, lanes). Where TLG-IPAM's process is simpler
and fits a repository with no code yet, it borrows from TLG-IPAM instead: the
"add these when first needed" table above, and the rule for moving work up to the
design seat. Everything specific to either sibling has been left out: their rules,
issue numbers, case histories and reviewer track records. This repository earns its
own. The starter template (M0) records the source repository and commit of each
area of code it copies, beside that code.

