# Serialbox

A self-hosted inventory for personal and household technology: the things a homelabber
owns or looks after for other people, the systems they assemble from them, and what
happens to those things over time.

> **Pre-alpha. There is nothing to use yet.** The foundation is built and the inventory
> itself is not: there is no screen for adding or viewing an item. The repository is
> public so the work can be followed, not because it is ready. There are no releases
> and no published images, and nothing here is supported.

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
| M1a: Enter and find things | Items and systems, installing and moving parts, acquisitions with what each thing cost, lists and search | Next |
| M1b to M1d: The rest of the core model | MCP data entry through draft changesets; coverage, failures and claims; cost totals, the attention view, backups, CSV import and export | Not started |
| M2: Infrastructure and custom fields | The Infrastructure section for network and rack equipment, and custom field groups | Not started |
| M3: Household users | Other people signing in to see their own devices and report a problem | Not started |
| M4: Observations | Serials, power-on hours and data written, read from the machines and from tools that already watch them | Not started |

The first alpha comes with M1a ([`docs/m1.md`](docs/m1.md)). Until then `main` can change in any way, including the
database schema, with no upgrade path.

## Running it

Only worth doing to read the code alongside a running instance. It needs Docker with
Compose.

```bash
cp .env.example .env        # then set POSTGRES_PASSWORD
docker compose up -d --build --wait
docker compose logs api     # prints the setup token for the first sign-in
```

It answers on <http://127.0.0.1:8080>. `docker compose down` stops it; add `-v` only
to destroy the database.

## How it is built

- **Stack:** Python 3.12 with FastAPI and SQLAlchemy, Postgres 16, React 19 with
  TypeScript, nginx, shipped as Docker images run with Compose and nothing else.
- **Development:** most of the code is written by AI coding agents working to the
  rules in [`AGENTS.md`](AGENTS.md), reviewed by a second model from a different
  vendor, and merged by the maintainer. `AGENTS.md` and [`.agents/`](.agents/) are that
  process, written down.
- **Contributions:** not being taken yet. Issues are welcome once there is something
  to try.

## Licence

[MIT](LICENSE).
