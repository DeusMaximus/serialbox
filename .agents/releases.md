# Releasing

The maintainer's procedure, from the commit to be released to a published release. The
workflows and helpers were copied by #2 from a sibling project that has run them. **No
step below has run in this repository yet.** v0.1.0-alpha (#267) is the first run, and
what each step observes is written into this file then, in place.

Every step that publishes waits for the owner's explicit word, each time
(`AGENTS.md` → Git conventions). They are marked **(owner's word)**.

## Before the candidate

1. **The owner has used `main`.** For the first alpha: real items entered on their own
   instance (#267's first line).
2. **The versions agree.** `backend/pyproject.toml`, `backend/uv.lock` and
   `backend/app/__init__.py` name the same `X.Y.Z`, and the release is spelled
   `vX.Y.Z` or `vX.Y.Z-alpha[.N]`. A version bump is an ordinary reviewed PR. Check it
   without publishing anything:
   `python3 backend/release_artifacts.py version v0.1.0-alpha "$(git rev-parse HEAD)"`.
3. **The README and `docs/backups.md` describe this release** (step 9 says how they
   got there).

## Candidate, gate, tag, promotion

4. **(owner's word)** Dispatch **Release candidate** on the exact commit, giving the
   version. It builds both architectures once and pushes them to
   `ghcr.io/deusmaximus/serialbox-api` and `serialbox-web` under
   `candidate-RUN-ATTEMPT` tags, which are build identifiers and never an update
   channel. It resolves `postgres:16` to the digest the tag names at that moment, and
   assembles the four files a user downloads.
   **First use:** a package GHCR has just created can be private in a public
   repository. The owner makes both public in the package settings. If the gate's
   anonymous pull fails for that reason, set the visibility and dispatch a new
   candidate.
5. **Wait for the whole run.** Its gate is CI itself (`ci.yml` with `release_bundle`),
   on native amd64 and arm64 runners: the Integration job downloads the bundle, pulls
   by digest with no registry credentials and `--no-build`, migrates an empty volume,
   checks that the running images are the candidate's, and runs the ingress matrix.
6. **The deployment gate**, on a disposable host, against the release's files and not
   a source tree: `.agents/deployment-gate/README.md` → "Against a release's files".
   It runs the candidate behind TLS in local and OIDC mode, links a real MCP client,
   and restores three times with `docs/backups.md`'s commands. Its results block goes
   into the release notes as printed, with network addresses replaced by placeholders
   (`<workstation>`, `<connector>`, `<visitor>`).
   **A restore is part of the gate** (`.agents/testing-and-review.md` → "The release
   gate"). The gate's restores start from an instance with a sign-in, a token, a
   setting and an MCP link, and no inventory. Until the driver seeds some, a restore of
   an instance that holds items, a tree and a receipt is run by hand on the candidate
   and recorded in the notes (the first, for #267, is in that issue's PR).
   **From the second release:** the update from the previous release's files, on the
   gate host before it is reset. Install the previous release, claim it, enter
   records, mint a token; replace the four files with the candidate's, keep `.env`,
   check `SHA256SUMS`, `docker compose up -d --wait`. Then check the version, the
   session, the token, the records, and that the database volume is the same one.
   The README's Updating section is written from this run.
7. **(owner's word)** Create and push the annotated tag at exactly the candidate's
   commit. It is never moved.
8. **(owner's word)** Dispatch **Promote release candidate** on that tag, with the
   candidate's run ID. It refuses unless the run succeeded on its first attempt, in
   this repository, at the tag's commit. It copies the tested image indexes to the
   version tag and checks the digests are the same, attaches the four files to a
   **draft** release, then downloads the draft's files and verifies them as a user
   would. If that read-back fails the draft stays unpublished: inspect it, delete it,
   fix the cause and gate a new version. The tag and the version's image tags already
   exist and stay where they are.
9. **Write the draft's notes, and bring the user-facing pages to this release.** The
   notes lead with what alters data someone already has, and a migration that has to
   guess says so, with what a downgrade loses. They carry the gate's results.
   `.agents/next-release.md` is the list of what changed for a user: write the notes
   from its **Release note** lines, and make the README and `docs/backups.md` changes
   its other lines name. Check it against `git log <previous tag>..<tag>` for a
   user-visible change with no entry, and read the README's own claims (the two lists
   under "What the alpha does", the milestone table, the version in the install
   command) against the release. An entry's "README: nothing" was a guess made when
   the change merged.
10. **(owner's word)** Publish the draft. An alpha keeps the prerelease flag. Then a
    docs commit on `main` removes from `next-release.md` the entries the release
    shipped and keeps any merged after the tag.

**A failed or partial run gets a new candidate, never a rerun of its jobs.** Promotion
requires attempt 1, so that an old passing gate is never combined with newly built
images. The bundle artifact is kept for 30 days: promote within them or gate a new
candidate. Promotion resumes a partial copy of image tags only when every tag that
exists already equals its candidate digest, and it never overwrites a draft or a
release.

## The files and the version policy

A release is four files: `docker-compose.yml` with the three images pinned by digest,
`env.example`, `release.json` (version, source commit, platforms, image digests, file
checksums) and `SHA256SUMS`. The template ships as `env.example` because GitHub
renames an asset whose name starts with a period. The `.env` is the operator's and is
never in a release.

- **A published version is never changed.** A fix, a rebuilt base image or a
  dependency update is a new version with its own candidate and gate.
- **No moving channel.** No `latest`, no `alpha`, no minor-version tag. An install
  names digests, through its `docker-compose.yml`.
- **Digests a published release names are never pruned.** A candidate's tags can go
  once its artifact has expired, keeping every promoted digest.
- **What a release stored survives the next.** A schema change is a new revision that
  migrates forward (`AGENTS.md` → Commands, Schema changes). No rollback across a
  migration is promised: the way back is the backup taken before the update.

A registry administrator can still move a tag, and a checksum is not a signature.
Installs pin digests and the promotion refuses to overwrite a version that differs.
That is the whole of the claim.
