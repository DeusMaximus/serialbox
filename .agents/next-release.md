# What the next release owes

The README's user-facing sections and `docs/backups.md` describe a **release**, never
`main` between releases (`AGENTS.md` → Workflow). So a change a user would notice
reaches `main` without those pages, and this file holds what they owe until the
release that ships it.

- **Written in the same PR as the change,** one section per change, so it is reviewed
  with the code and merges with it. A change nobody using the release would notice
  (tests, CI, dev tooling, `docs/design.md`, `.agents/`) needs no entry.
- **Read at release.** The README and `docs/backups.md` get what the lines list in
  the PR that prepares the release, before the candidate (`.agents/releases.md`
  step 3). The release notes are written from the **Release note** and **Data** lines
  (step 9).
- **Trimmed once the release is published,** in a docs commit on `main` that removes
  the entries the release shipped and keeps any merged after the tag. So the file
  holds only what is unreleased, and git history keeps the rest.
- Hand-off entries point here. They do not copy the list.

Shape:

```markdown
## #NNN — what changed, in a user's words (PR #NNN, `sha`)
- **Release note:** one or two sentences a user of the release reads.
- **Data:** what it does to records someone already has, and what a downgrade
  loses. Or "nothing".
- **README:** which sections change. Or "nothing".
- **Backups page:** what it must say. Or "nothing".
```

v0.1.0-alpha is the first release, and its README and backup page were written with
it (#267). The entries below merged after those pages and before its candidate.

---

## #288 — a new order's currency starts as the reference currency (PR #289)
- **Release note:** Recording an order, the Currency field starts as the instance's
  reference currency. It can still be changed for a receipt in another currency.
- **Data:** nothing.
- **README:** nothing.
- **Backups page:** nothing.
