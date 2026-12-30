# Serialbox

A self-hosted inventory for personal and household technology: the things a homelabber
owns or looks after for other people, the systems they assemble from them, and what
happens to those things over time.

> **Alpha.** The first release, v0.1.0-alpha, lets one person record what they own,
> put parts into systems, record what things cost, and find them again. Most of what
> the project is for is not built yet: the list is under
> [What the alpha does](#what-the-alpha-does). It does not back itself up
> ([Backing up](#backing-up)). Expect rough edges.

## What it is for

General-purpose asset managers are built for a company's laptops. A homelab is
different: a drive moves between machines, a PC is assembled from parts bought years
apart, a warranty replacement arrives for something that has since been moved, and
half the equipment belongs to someone else in the family. Serialbox is built around
six questions:

1. What do I have, and where is it?
2. What is it part of, and what was it part of before?
3. Whose is it, and am I the one who looks after it?
4. What did it cost, and where did it come from?
5. What covers it, and who do I claim against when it fails?
6. What needs my attention now?

An item keeps its identity (serial, acquisition, coverage, history) wherever it goes.
A system is an item with a name, a role and things installed in it, never a second
record. One service layer serves the web UI, a REST API and an MCP server, so an AI
assistant can read and enter data through the same rules the browser does.

[`docs/brief.md`](docs/brief.md) is the project brief: what Serialbox is and why each
decision was made.

## Where it is up to

| Milestone | What it brings | State |
| --- | --- | --- |
| M0: Foundation | Sign-in (local or OIDC), access tokens, the MCP endpoint, settings, the full database schema, the packaged stack, CI | Done |
| M1a: Enter and find things | Items and systems, installing and moving parts, acquisitions with what each thing cost, lists and search | Done: the first alpha |
| M1b to M1d: The rest of the core model | MCP data entry through draft changesets; coverage, failures and claims; cost totals, the attention view, backups, CSV import and export | Not started |
| M2: Infrastructure and custom fields | The Infrastructure section for network and rack equipment, and custom field groups | Not started |
| M3: Household users | Other people signing in to see their own devices and report a problem | Not started |
| M4: Observations | Serials, power-on hours and data written, read from the machines and from tools that already watch them | Not started |

[`docs/m1.md`](docs/m1.md) says what each part of M1 holds.

## What the alpha does

One administrator signs in, with a password or through an OpenID Connect provider,
and can:

- record devices, assemblies, parts, accessories and expansions, each with its
  serial, condition, stage, owner, the person or place it is assigned to, and where
  it is;
- give items asset tags, typed in or numbered automatically;
- install a part in a system, move it and remove it, to any depth, with the date it
  happened, and see what a system holds;
- record a purchase, gift or trade with its lines, its seller and what each item's
  share of it was, in the currency on the receipt;
- keep the people, locations, suppliers, categories and products those records name;
- find an item by name, asset tag or serial, and read its history;
- read all of it from a script through the REST API, with an access token;
- let an AI assistant look up an item, search, and read a system's tree and a
  receipt through the MCP server, with an access token.

It works in a phone's browser as well as a desktop's.

It does not yet:

- record warranties or other coverage, failures, repairs or claims;
- replace one part with another, or record that an item was retired, sold or
  disposed of;
- add up what a system cost or what was spent;
- show what needs attention: the Home screen is a placeholder;
- let an AI assistant enter or change anything: MCP is read-only;
- store a receipt's file, a photo or any other attachment;
- import or export CSV;
- back itself up;
- let anyone but the administrator sign in.

## Installing it

It needs Docker with Compose, and runs on amd64 and arm64. Make a folder for it and
download the release's four files:

```bash
mkdir serialbox && cd serialbox
for f in docker-compose.yml env.example release.json SHA256SUMS; do curl -fsSLO "https://github.com/DeusMaximus/serialbox/releases/download/v0.1.0-alpha/$f"; done
sha256sum -c SHA256SUMS        # on macOS: shasum -a 256 -c SHA256SUMS
```

Every file should say `OK`. Then:

```bash
cp env.example .env            # then set POSTGRES_PASSWORD in it
docker compose up -d --wait
docker compose logs api        # prints the setup token for the first sign-in
```

It answers on <http://127.0.0.1:8080>, from this machine only. Open it, enter the
setup token, and choose a sign-in name, a password and your reference currency. The
comments in `.env` say how to reach it from other machines, put it behind an HTTPS
proxy, and sign in through an OpenID Connect provider instead.

`docker compose down` stops it and keeps the data. Adding `-v` destroys the database.

## Backing up

The alpha has no backup of its own, so take one before you rely on it:
[`docs/backups.md`](docs/backups.md) has the `pg_dump` command, a script to schedule
it with, and the restore.

## Updating

From v0.1.0-alpha on, what you have entered is kept from one release to the next. A
change to the database is a migration that runs forward when the new version starts,
and nothing asks you to start again. Going back is not promised: once a newer
release has migrated the database, returning to an older one means restoring the
backup you took before updating.

To update: take a backup, read the release notes for every version newer than
yours, download the new release's four files over the old ones (your `.env` stays),
check them with `SHA256SUMS`, and run `docker compose up -d --wait`.
`docker compose logs migrate` shows what was migrated.

## Running it from source

To read the code alongside a running instance, or to try `main` between releases:

```bash
git clone https://github.com/DeusMaximus/serialbox.git && cd serialbox
cp .env.example .env        # then set POSTGRES_PASSWORD
docker compose up -d --build --wait
docker compose logs api     # prints the setup token for the first sign-in
```

`main` is where the next release is built, and it is not a release.

## How it is built

- **Stack:** Python 3.12 with FastAPI and SQLAlchemy, Postgres 16, React 19 with
  TypeScript, nginx, shipped as Docker images run with Compose and nothing else.
- **Development:** most of the code is written by AI coding agents working to the
  rules in [`AGENTS.md`](AGENTS.md), reviewed by a second model from a different
  vendor, and merged by the maintainer. `AGENTS.md` and [`.agents/`](.agents/) are that
  process, written down.
- **Contributions:** code is not being taken yet. Issues are welcome: say what you
  ran and what happened.

## Licence

[MIT](LICENSE).
