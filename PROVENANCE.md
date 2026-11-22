# Provenance of copied code

Serialbox's starter template (#2) is a copy, not a shared package (`AGENTS.md` →
Settled decisions; brief → *Architecture carried over*, Reuse, don't rebuild). This
file is the one record of where each copied area came from, so a fix made at the
source can be ported by hand, and a fix made here can be offered back.

**Source:** plamotrack (the GitHub repository `DeusMaximus/plamotrack`), `main` at
`e256f8ea781545e697070306dbe1ba818e4aabaa` (2026-11-21). Every area below was copied
from that commit and then changed as its row says. An area copied again later, from
a newer commit, gets its own row with that commit; never edit a row's commit in place.

## Reading copied code

Comments and docstrings in copied files keep the source's cross-references, rewritten
so that they cannot be mistaken for Serialbox's own:

- **`upstream #N`** is plamotrack's issue or pull request N, and **`upstream §N`**
  is a section of plamotrack's `docs/design.md`, both at the commit above. Serialbox's
  own issues are a bare `#N`.
- **Milestone names** such as `M6-3` and **review labels** such as `Codex upstream
  #212 round 1, f4` are the source's too.
- The source's design document is not copied. Where a copied comment's reasoning
  matters to a Serialbox decision, the decision is restated in this repository's own
  brief, specs or `AGENTS.md` rules, and those are what bind.

## The areas

| Area | Where it lives here | What changed from the source |
| --- | --- | --- |
| Backend skeleton: app factory, settings, database session, domain errors and their REST and MCP conversion, error codes, the request base model with its unstorable-text predicate, log hygiene | `backend/app/main.py`, `config.py`, `db.py`, `exceptions.py`, `error_codes.py`, `schemas/base.py`, `schemas/errors.py`, `services/text.py`, `log_hygiene.py`, `hostnames.py` | Gunpla routers and services removed; error codes cut to the plumbing's; `REFERENCE_CURRENCY` removed, then restored by #4 as what revision 001 seeds into the default tenant's settings |
| Authentication: principal, route policy registry and its default-deny dependency, pre-routing gate, sessions, setup token and claiming, local password sign-in (Argon2), personal access tokens, OIDC browser sign-in, recovery commands, MCP tool scopes, MCP OAuth | `backend/app/auth/`, `backend/app/services/auth.py`, `oidc.py`, `tokens.py`, `audit.py`, `backend/app/routers/auth.py`, `tokens.py`, `backend/app/schemas/auth.py` | Made tenant-aware (#2): the owner singleton became principals with a membership in a tenant; scopes became `read`, `write`, `admin`, `sensitive`; local sign-in names its principal by a sign-in name; tokens, sessions and MCP grants belong to one principal; recovery commands name their principal |
| Tenancy (new, not copied) | `backend/app/services/tenancy.py`, the `tenant`, `principal` and `membership` tables in `backend/app/models/auth.py` | Written for #2; provisional until *Schema design* (#3) and *Migration 001* (#4) |
| Ingress: the ingress policy, the nginx template and its generated rejection list, the ingress matrix harness | `backend/app/ingress.py`, `backend/scripts/render_ingress.py`, `frontend/nginx/`, `backend/ingress_matrix.py` | Matrix retargeted from the source's inventory routes to `/api/meta` and `/api/settings`; signs in with a sign-in name |
| Rate limiting and audit telemetry: in-process budgets, nginx limit zones, the security-event recorder and its pruning | `backend/app/auth/budget.py`, `backend/app/auth/body.py`, `backend/app/services/audit.py`, `frontend/nginx/default.conf.template` | Audit rows carry the tenant and the principal |
| Write gate and read snapshot | `backend/app/services/write_gate.py`, `read_snapshot.py` | The gate is reached through `acquire_write_gate(session, tenant_id=…)`; one instance-wide key |
| MCP mount | `backend/app/mcp.py`, `backend/app/mcp_hold_probe.py` | Every domain tool removed; `get_meta` is the one tool |
| Instance settings, as a mechanism | `backend/app/models/settings.py`, `services/instance_settings.py`, `routers/settings.py`, `schemas/settings.py`, `routers/meta.py`, `services/meta.py`, `schemas/meta.py` | Only interface language, date style and hour cycle; the formatting locale, time zone and reference currency are tenant settings by the brief and were removed |
| Frontend: Vite, React, TypeScript and Tailwind setup, hand-typed API client, i18n with an `en-AU` catalogue, sign-in, claiming, access-token and settings screens | `frontend/` | Gunpla pages removed; the source's UI shell (three shells, dialog frame, focus-by-record) not copied; neutral placeholder palette; the theme mechanism kept |
| Packaging: Compose layout, both Dockerfiles, `.env.example`, CI workflows, release candidate and promotion workflows, deployment gate harness and the reference TLS front end it runs against, cloud-session start hook | `docker-compose*.yml`, `.env.example`, `release.env.example`, `backend/Dockerfile`, `frontend/Dockerfile`, `.github/workflows/`, `backend/release_artifacts.py`, `backend/promote_release.py`, `backend/deployment_gate.py`, `.agents/deployment-gate/`, `deploy/caddy/` (the `Caddyfile` and its systemd drop-in), `.claude/` | Renamed; the release bundle no longer carries a skill archive; the gate's restore marker is an instance setting; `deploy/README.md` rewritten, and the Caddyfile's source-docs links replaced, since the deployment guide arrives with the docs site |
| Test harness: real Postgres, migrations in both directions each session, truncation between tests, the fake OIDC provider, the authentication and ingress suites, the mutation harness | `backend/tests/`, `backend/mutation_test.py` | Domain suites removed; the authentication suites rewritten for principals and tenants; the mutation harness has no cases |
| Repository hygiene | `.gitattributes`, `.gitignore` | Golden-archive rule removed |

## Not copied

The source's documentation (`docs/`, its README, its `.agents/` process files apart
from the deployment gate), its Claude skill, its deployment guide (the reference
Caddy files the gate reads were copied; see Packaging above), its
migrations (Serialbox has one provisional revision of its own), and everything
Gunpla-specific: kits, orders, the catalog, retailers, stock, the summary, the CSV
import and export and their spec, and the pages, strings, tests, fixtures and
scenarios that went with them.
