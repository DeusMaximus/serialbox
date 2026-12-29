# Testing and review — how it is done here

This is procedure, kept current and edited in place. When something here changes (a
harness gains a flag, a reviewer's limits move, the release gate gains a step),
overwrite the line rather than appending a note below it. The reasons behind these
steps go in `lessons.md`, and the binding short-form rules are in `AGENTS.md`.

**Read this** before writing a regression test, before opening a PR for review, when
responding to a review, and before cutting a release. You don't need it on every
turn, which is why it isn't in `AGENTS.md`.

A section whose subject doesn't exist yet has its heading and one line naming the
issue that creates it. That issue replaces the line with the procedure.

Contents: [Running the suites](#running-the-suites) ·
[More than one session at a time](#more-than-one-session-at-a-time) ·
[Writing a regression test](#writing-a-regression-test) ·
[Concurrency tests](#concurrency-tests) · [Fixtures](#fixtures) ·
[Mutation testing](#mutation-testing) · [CI](#ci) ·
[External review](#external-review) · [The release gate](#the-release-gate)

---

## Running the suites

All from `backend/` unless noted. The counts are those when this was last edited, so
a large jump either way is worth a look.

| What | Command | Notes |
| --- | --- | --- |
| Backend (~9,950) | `uv run pytest` | Creates `<POSTGRES_DB>_test` (or the database `TEST_DATABASE_URL` names), upgrades it to head, clears committed test rows left by an interrupted run, then runs `alembic downgrade base` + `upgrade head` at session start. The same guarded cleanup runs after each test. Needs the dev `db` container up. CI runs it in parts (`ci_parts.py`, see CI); one part alone is `uv run pytest $(python3 ci_parts.py files 2)`, and `python3 ci_parts.py check` says whether every test file is in exactly one. A new test file goes into a part in the same diff. |
| Lint + format | `uv run ruff check --fix . && uv run ruff format .` | Before every commit. CI checks both. |
| Ingress template | `uv run python scripts/render_ingress.py --check` | The suite holds it too (`test_ingress_generation.py`); run the script without `--check` after a registry change. |
| Frontend unit (~325) | `npm test` (in `frontend/`) | vitest, including the i18n catalogue checks against the shared error-code fixture, and the browser's sign-in name, password, token-name and reference-currency checks against their shared fixtures. |
| Frontend build | `npm run build` | `tsc -b` then Vite; also the compile-time check on every static `t("…")` key. |
| Frontend lint | `npm run lint` | oxlint, then `scripts/check-palette.mjs`: colours come from the tokens in `src/index.css`, never a stock Tailwind palette utility. |
| E2E (~25) | `npm run test:e2e` | Playwright; reuses an API on `DEV_API_PORT` (8000) and Vite on `DEV_WEB_PORT` (5173), else starts both. The `setup` project claims an **unclaimed** instance through `recovery reset-password --login-name … --reference-currency …` (`E2E_LOGIN_NAME`, `E2E_PASSWORD`, `E2E_REFERENCE_CURRENCY`, default `AUD`; see `e2e/api.ts`) and only signs into a claimed one. `e2e/setup.spec.ts` drives the setup form with every row of the sign-in name and password fixtures, the currency field in three browser locales, and every row of the currency fixture through the text field a browser with no currency list shows; the page is told the instance is unclaimed and its setup request is answered in the page, so it never claims. `e2e/first-claim.spec.ts` (#90) is the one real claim through the form, in a project of its own with no dependency either way: it drops and creates `<the suite's database>_first_claim` (`backend/scripts/first_claim_database.py`: within the 63 bytes Postgres reads of a name, by a digest when the suffix would not fit, and refused before any `DROP` when it would read as the configured database's, #176), migrates it, starts its own API and Vite on ports the system hands out, reads the setup token from that API's output by its line's shape, claims, checks the stored reference currency in that database, and drops it. It needs a Postgres user that may create databases (the dev `db` container's and CI's are). `npx playwright install chromium` once. |
| Mutation harness | `uv run python mutation_test.py` | 1623 cases: the CI classifier's 75 (#5, two added by #217; `-k ci-`, about 12 minutes), the sign-in name rule's 6 (#10; `-k login-`), the password and token-name rules' 12 (#21; `-k pw-`, `-k tokname-`), the MCP grant tenant's 7 (#8; `-k grant-`, about 3 minutes), the revisions' 365 (#4, #38 for revision 002's, #41 for its four stops and #58 for revision 003's two checks and its one stop, `-k db-stop`; `-k db-`, about an hour), the refusal-redaction policy's and its route walk's 19 (#9, #35; `-k redact-`), the refusal provenance and output contract's 24 (#34; `-k prov34-`) and its declared bounds, kept records, walk and transport shapes' 19 (#64; `-k prov64-`), what the server declared before its first request, 31 (#67; `-k decl67-`) and the transport's framings' 12 (#68; `-k prov68-`), the request method a kept record names, 10 (#65; `-k method65-`), what the process's other loggers keep and the token expiry's bound, 22 (#69; `-k log69-`), what the process writes outside the logging module, 20 (#79; `-k log79-`), what a kept exception holds of a group and a chain, 10 (#83, #88; `-k log83-`), the guards that end a cycle of exceptions, 3 (#87; `-k log87-`), what `uvicorn.error` keeps of a record made from an exception's text, a lifespan's failure among them, 19 (#98; `-k life98-`), what an import inside `app.main` that fails keeps, 4 (#84; `-k log84-`), the refused token's description 7 (#32; `-k token-refused`), the templates' settings and the stored currency no revision writes, 17 (#19, re-anchored and extended by #58; `-k env19-`, `-k env58-`), the reference currency a first claim chooses, 28 (#58, re-anchored by #70; `-k cur58-`), the membership a first claim creates and its audit row, 13 (#70; `-k mem70-`), the templates' warnings' 12 (#57; `-k env57-`) and the sign-in settings' 8 (#60; `-k env60-`), the schema document's comparisons' 37 (#20; `-k 20-`) and the harness's own verdict's 48 (#78, #106, #115; `-k mut78-`) and its limit's 17 (#87, #93; `-k mut87-`), the address the setup token's log line names, 14 (#75; `-k url75-`), which setup its banner says the token is for, 6 (#103; `-k bind103-`), what a startup refusal points at and that it quotes nothing, 46 (#61, two retired by #127; `-k file61-`), how the web image's startup script judges and refuses a `TRUSTED_PROXIES` entry, 41 (#111; `-k proxy111-`), what `recovery reset-password` refuses and that its refusals quote nothing typed, 12 (#102; `-k reset102-`), and what a change of issuer or of sign-in mode ends, 38 (#101, four removed by #125; `-k bind101-`), with the templates' sentences on what it leaves at the provider and on the issuer's spelling, 6 (`-k env101-`), and how a host setting is judged whole by the API and the web image's startup script, and that its refusals quote nothing, 56 (#110; `-k host110-`), and how `recovery reset-password --password-stdin` frames the line it reads, 10 (#120, one re-anchored by #240; `-k stdin120-`, about 20 minutes), and the three answers the start's sweep reads a row as, by one clock, 9 (#125; `-k sweep125-`), and that `recovery reset-password` reads a `--login-name` typed otherwise in its stored form wherever it uses it, 5 (#118; `-k canon118-`), and a grant's attribution beside its record, written, read and removed with it, and the fixed word for a grant with none, 12 (#124; `-k attr124-`), and how nginx and the API read an IPv4-mapped peer or hop alike, spell the client as nginx does and refuse a network inside mapped space, 26 (#117; `-k map117-`), and that the recovery command's parser refuses a command line in the server's sentences and quotes nothing typed, 19 (#119, two re-anchored by #201 and two by #211; `-k parse119-`), and that a tool is held by the function it was made from, 9 (#144; `-k decl144-`), and that no recovery command reports success for a principal it leaves unable to sign in, 23 (#121; `-k way121-`), and that a refused recovery command leaves every row of the ten tables its tests compare as it was, whole, 5 (#159; `-k snap159-`), and that a port is at most five digits as written to every reader of every setting that holds one, 19 (#127; `-k port127-`), and that a stored value Python cannot parse never stops a purge, 5 (#142; `-k unparse142-`), and that the api's own start writes a refusal of its settings as its own text and nothing else's, 12 (#149; `-k start149-`), and that a grant's attribution naming no tenant that exists is none and a record the purge reads is believed over it, 3 (#143; `-k claim143-`), and that a dotted `255.255.255.255` is a hop neither nginx nor the API reads, that the walk tests the hop it parsed and never its own spelling, and that the raw peer and the bundled header are read whole, 8 (#150, two #117 cases re-anchored; `-k map150-`), and that the API cuts a forwarded chain into hops as nginx does, 9 (#185; `-k map185-`), and that a rebind naming no principal where nobody is bound refuses before it writes, 6 (#160; `-k nobody160-`), and that the suite migrates and empties only the database its conftest chose, 16 (#170; `-k guard170-`), and that a rebind naming a principal that holds no binding refuses before it writes, under the gate and after #121's refusals, 9 (#187; `-k unbound187-`), and that the API reads a hop as nginx does, its edges, its port's bounds and zeros and a trailing `::`, 8 (#181, #182, #183; `-k map181-`, `-k map182-`, `-k map183-`), and that the first-claim spec's own database is never the configured one as Postgres reads a name, 8 (#176; `-k fcdb176-`), and that a process a test starts with an environment it assembled reaches the suite's own database and never the configured one, 9 (#178; `-k child178-`), and that the argparse-template check refuses a template no row holds on any release and a row argparse cannot build unless a later 3.12 release is named as adding it, 9 (#158; `-k arg158-`), and that the API refuses the hops nginx alone reads, the limit rule 22 declares, and that the bundled API keeps the address nginx read and falls back to its own walk only for an absent or empty header, 8 (#184; `-k map184-`), and that a row of the MCP OAuth proxy's state store this instance cannot read reads as absent and a grant whose record cannot be read is ended with its event, 20 (#169; `-k unread169-`), and that `AUDIT_RETENTION_DAYS` refuses a count the clock cannot count back from the day of the start, in the server's sentence and quoting nothing of it, 6 (#154, re-anchored by #201; `-k ret154-`), and that rebind-oidc's refusal beside another unbound administrator names no step that refuses, 1 (#190; `-k step190-`), and that an accepted `prune-audit --older-than-days` is the count written, carried to the cutoff the prune deletes before and named in its report, 4 (#153; `-k prune153-`), and that the api's start shows a refusal pydantic raises itself, alone or beside a validator's, in each of the three places that decide it, 5 (#174, its rows re-anchored by #211; `-k start174-`), and that `AUDIT_RETENTION_DAYS` and `prune-audit --older-than-days` judge a count by one predicate, on the clock every prune counts back on, 3 (#201; `-k one201-`), and that a row of the MCP OAuth proxy's state store read as no record has no lifetime on any read, the batch read included, 3 (#197; `-k ttl197-`), and that an exception ending a process `multiprocessing` started, as uvicorn's `--reload` and `--workers N` import the app in one, keeps its frames and type, and a refusal of the api's settings its own text, 4 (#175; `-k spawn175-`), and that `AUDIT_RETENTION_DAYS` and `prune-audit --older-than-days` read a count in one grammar, ASCII digits between ASCII whitespace, 9 (#211; `-k gram211-`), and that both prune cutoffs count back on the UTC clock whatever the local date, 2 (#212; `-k naive212-`), and that an exit ending the one process or such a child is written as its text when its code is text, the known limit rule 20 states, that the two readers part only where rule 20 says, each initial worker reaching the exit, and that no module the api imports raises one, 11 (#215; `-k exit215-`), and that `WEB_PORT` and `POSTGRES_PORT` trim ASCII's six whitespace characters and nothing else, and that Unicode space alone is no blank, 3 (#221; `-k ascii221-`), and that a runner's uvicorn supervisors go with it however it ends, SIGTERM, a ^C and this harness's limit included, 5 (#222, re-anchored by #230; `-k orphan222-`), and that a real server and a command with no terminal go with it too, the keeper handing its command the socket and the standard input it was given, 4 (#230; `-k orphan230-`), and that `AUTH_MODE`, `OIDC_ISSUER`, `MCP_OAUTH_SIGNING_KEY` and every list `split_csv` reads trim ASCII's six whitespace characters and refuse any other space at an edge, 7 (#227; `-k ascii227-`), and that the harness, ended by a signal or killed outright while a mutant is applied, leaves the file byte for byte as it was and nothing of its run, 19 (#229; `-k term229-`), and that one resolver supplies a grant ending's tenant and client and holds the tenant through the insert of its event, the proxy's unreadable ending and the rebind's refusal included, 11 (#177, one re-anchored by #235 and by #240; `-k ending177-`), and what the OIDC rebind says when the database is unreachable, a stored row is refused or something unexpected fails, 25 (#235, re-anchored by #237; `-k rebind235-`), and what all five recovery commands report on failure, 7 (#237, one re-anchored by #240; `-k recovery237-`), and what the recovery command does with a password it cannot decode and a result its stdout cannot encode, that a released savepoint is no commit and that a stored-state failure after a commit says so once, 12 (#240; `-k recovery240-`), and that the API's command refuses every `UVICORN_` variable before uvicorn reads one, and that the launch configuration's starter does too, 18 (#217, one re-anchored by #216; `-k env217-`), and that the API's command runs one worker, refusing the start of a supervisor of more than one, once, from `--workers` or `WEB_CONCURRENCY`, quoting nothing of the count, and that the image's command keeps its `--workers 1`, and that the worker-count test leaves uvicorn's logging as it found it, 9 (#216; `-k one216-`), and that the launcher's `Config` lets any other `ValueError` through, a real invalid logging configuration's, refusing only an unreadable count that the command line did not override, 3 (#244; `-k one244-`), and that an unbracketed `POSTGRES_HOST` and `DATABASE_URL`'s host obey the database host grammar, each refusing in words naming the rule broken, quoting nothing and pointing at `.env`, 26 (#129, one `host110-` and one `port127-` case re-anchored; `-k dbhost129-`), and that `DATABASE_URL`'s query string is judged by its allowlist (`ssl` and `target_session_attrs`), its authority host is required, an omitted authority port defaults to 5432, `POSTGRES_DB` refuses `?`, the MCP OAuth state store maps `ssl` to `sslmode`, percent-encodes the database path (and clears an empty one), and passes the URL's port, and `_child_reaches_configured` flags database-steering queries, 33 (#132, three `dbhost129-` cases and one `guard170-` case re-anchored; `-k dbquery132-`), and that `OIDC_ISSUER` is judged as written, its scheme as written, its authority by the host grammar, its path for the controls httpx refuses and no `?` or `#` even when empty, that the issuer kept and the discovery URL fetched are that text, that its new refusals quote nothing, that its checks run in their order, that every C0 control and DEL in its path is refused and that a discovery document naming an issuer that differs from it at all is refused, and the templates' sentence on an issuer an earlier version accepted, 26 (#128, two `file61-` cases re-anchored; `-k issuer128-`, `-k env128-`), and that each of the three claims creates the membership's person, linked to it in the claimed tenant, and records its audit row in the claim's one operation under the claim's actor, that a claim that fails keeps no person, and that invariant S12 is checked where a membership is written, 18 (#26, five `mem70-` cases and one `cur58-` case re-anchored; `-k person26-`), and reference record visibility, archiving, invariants, audit and correction images and the downgrade and restart guards, 18 (#258, `-k ref258-`); see "Mutation testing". |

**One pytest session per database.** Two runs against one database interfere: the
conftest truncates between tests and migrates at session start, and the failure mode
is a deadlock on `TRUNCATE` and phantom failures. Under the write gate a hung run
parked on `wait_event='advisory'` in `pg_stat_activity` is the tell.

**Verify e2e against a database migrated from empty before trusting a green run.**
CI starts empty; the dev database does not. Playwright's `webServer` starts uvicorn
itself when nothing is on its API port, and the app reads `DATABASE_URL`, so the
whole thing is one script (from the repository root, the dev `db` up, the lane's
variables exported as below; the main checkout uses `N` unset and the plain names):

```bash
eval "$(grep -E '^POSTGRES_(USER|PASSWORD|PORT)=' .env | sed 's/^/export /')"
DB="serialbox_e2e${N:+_$N}"
DSN="postgresql+asyncpg://$POSTGRES_USER:$POSTGRES_PASSWORD@127.0.0.1:${POSTGRES_PORT:-5432}/$DB"
# COMPOSE_PROJECT_NAME: the main checkout's Compose project (its directory's name). A
# worktree's own name finds no `db` service and answers `service "db" is not running`.
psqlc() { COMPOSE_PROJECT_NAME="${MAIN_PROJECT:-serialbox}" docker compose -f docker-compose.yml -f docker-compose.dev.yml exec -T db psql -U "$POSTGRES_USER" -d "$1" -tAqc "$2"; }
psqlc postgres "DROP DATABASE IF EXISTS $DB;"                  # separate calls: DROP DATABASE
psqlc postgres "CREATE DATABASE $DB OWNER $POSTGRES_USER;"     # can't share a transaction
( cd backend  && DATABASE_URL="$DSN" uv run alembic upgrade head )
( cd frontend && DATABASE_URL="$DSN" npx playwright test --workers=1 )
psqlc "$DB" "select count(*) from principal union all select count(*) from personal_access_token where revoked_at is null"   # 1 and 0
psqlc postgres "DROP DATABASE $DB;"
```

Afterwards the database holds the one administrator the setup project claimed, its
sessions, and only revoked tokens (history is never deleted, rule 4); the instance
settings row is back at its defaults, and the tenant's holds the reference currency
the claim chose; `people` holds the administrator's person, and `audit_log` the claim's three rows, about the settings (#58), the membership (#70) and the person (#26). Anything else a spec left behind will collide with the
next one.

`first-claim.spec.ts` claims a database of its own, `${DB}_first_claim`, and drops
it as it ends. A configured name too long for the suffix (more than 51 bytes) gets the
name cut, with `_first_claim_` and a digest after it, so the spec never drops the
configured database (#176). A run stopped part-way can leave that one behind; the next run drops
it first.

**In a Claude Code cloud session** `.claude/hooks/session-start.sh` starts the
image's own Postgres 16 with the credentials `Settings()` defaults to, exports CI's
`TEST_DATABASE_URL`, migrates the dev database when `Settings()` resolves to that
local one, and installs both sides as CI does (`uv sync --frozen`, and `npm ci` when
the lockfile changed or `node_modules` is incomplete; never `npm install`). Docker's
daemon is not started there, so the packaged stack, the ingress matrix and the e2e
suite are not set up; the Backend and Frontend checks reproduce.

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
  head. The suite refuses, before it creates, migrates or deletes anything, when its
  URL or the configured one carries a query option (`?database=` and its like override
  what the path names, so give both without one), when its database has the configured
  database's name as Postgres reads one (the first 63 bytes), and when the app's engine,
  its sessions or Alembic resolve to any database but the one `tests/conftest.py` chose
  (#170). It asks the connections themselves too, before migrating and before each
  test's cleanup deletes: a URL can name the chosen database while `connect_args` or a
  `creator` sends its connections elsewhere. The URL check is what a test file outside `tests/` meets when it imports the app (even
  `tests.oidc_fake`) before the conftest: the settings are cached on first use, with
  the configured database in them. Such a file imports `tests.conftest` first, or lives
  under `tests/`, where pytest loads the conftest before it. A process a test starts with an
  environment it assembled (`alembic`, the recovery command, `uvicorn`) builds settings
  of its own, which the guard does not hold: the test gives it the suite's own database
  and asserts, before it runs, that its environment reaches no name the configured
  database goes by (`tests/child_database.py`, #178).
- **Its own ports,** so that a browser test never exercises another checkout's
  servers.

From the worktree's root, with its `.env` copied from the main checkout's. The main
checkout owns the one shared Postgres container (`docker compose -f docker-compose.yml
-f docker-compose.dev.yml up -d db --wait`, run there), and its `.env` holds that
container's password. A lane never starts, stops or recreates that container. A
`docker compose … exec db` run from a worktree names the main checkout's project for
that one command (`COMPOSE_PROJECT_NAME`, as `psqlc` does above): Compose names a project
after its directory, so a worktree looks for a `db` of its own. Never export it in a lane,
where a packaged stack started later would land in the main checkout's project:

```bash
N=2        # anything unique to the session: usually the issue number
LANE=1     # 1, 2, …: the main checkout keeps 8000 and 5173
eval "$(grep -E '^POSTGRES_(USER|PASSWORD|PORT)=' .env | sed 's/^/export /')"
export TEST_DATABASE_URL="postgresql+asyncpg://$POSTGRES_USER:$POSTGRES_PASSWORD@127.0.0.1:${POSTGRES_PORT:-5432}/serialbox_test_$N"
export DEV_API_PORT=$((8000 + LANE)) DEV_WEB_PORT=$((5173 + LANE))
```

Export them in every shell that runs a suite, the mutation harness or a dev server.
`DEV_API_PORT` and `DEV_WEB_PORT` are read by Vite, Playwright and the e2e helpers
from `frontend/devPorts.ts`; Playwright reuses whatever answers on the ports it
expects, so two checkouts on one pair means one tests the other's code. The from-empty
e2e recipe above takes the same treatment: its database is `serialbox_e2e_$N`. All
lanes share the one Postgres container on `POSTGRES_PORT`; only the databases differ.
A session that writes code installs its own dependencies (`uv sync --frozen` in
`backend/`, `npm ci` in `frontend/`), since its branch may change a lockfile. A
reviewer that changes nothing may symlink `backend/.venv` from another checkout (with
`UV_NO_SYNC=1`), but anything that runs e2e needs its own `npm ci`. When the session
ends, drop its databases and remove its worktree.

**Drop a database by its exact name, never by a prefix or a pattern.** A reviewer's `N`
that began with the worker's (`26r1` beside `26`) lost its database mid-round to the
worker's cleanup by prefix. So a reviewer's `N` also shares no prefix with any worker's:
`rev264b` for round 2 on #264, not `264r2`. List what the session created
(`serialbox_test_$N`, `serialbox_e2e_$N`, and `serialbox_e2e_${N}_first_claim` when the
first-claim spec ran), drop each by name, and name them in the final message. The dev
database (`POSTGRES_DB`) is never a lane's to migrate, run against or drop.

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

- **The second-tenant fixture** is `Rows.second()` in `backend/tests/db_rows.py`,
  created by #4 (migration 001): a tenant beside the default one, with its settings
  row, inside the test's own rolled-back transaction. `test_schema_tenancy.py` uses it
  to prove the composite foreign keys and the per-tenant uniqueness rules. For a test
  that commits, `second_tenant()` in `conftest.py` inserts one that the teardown
  removes.
- **Rows written straight into the database** (`Rows.add(table, **values)` in
  `db_rows.py`): one valid row of any table, with whatever it points at, so a schema
  test changes one value and asserts the constraint that refused it by name. The
  literal lists those tests compare with are read from `docs/schema.md` by
  `tests/schema_doc.py`, never from the models or the migration. The visibility suite that uses it for lists, search, exports, MCP and
  digests (brief → *Tenancy readiness*) is M1's.
- **The golden archive** (an export pinned member for member, so that a format change
  is a visible contract change) is created by the M1 issue that declares the
  Serialbox CSV format.
- **The worked examples** (ATLAS, ORION, pve02, the NAS drives, the new PC, the
  network spreadsheet) are traced through the schema by #3 (schema design). Turning
  them into fixtures is M1's.

---

## Mutation testing

`backend/mutation_test.py` is the hand-rolled, tracked harness. #2 carried it with no
cases; #5 added the first, the CI classifier's (`ci-*`), and #10 the sign-in name
rule's service side (`login-*`; the harness runs pytest only, so the browser side's
mutants are vitest's, run by hand and listed in the PR). #21 added the password and
token-name rules' service sides the same way (`pw-*`, `tokname-*`): each limit, the
count and the trim broken on their own, and a fixture row flipped. #4 added revision 001's
(`db-*`): each check, unique key and tenant-to-tenant foreign key the document names,
removed from the revision, with the schema test that must go red. Those anchors are
found by parsing the revisions, from names read out of `docs/schema.md`: #38 added
revision 002, and where a later revision creates a name again its call is the anchor. #41 added
one case per stop in revision 002 (`db-stop-*`), each held by
`tests/test_schema_revision_stops.py`. #20 added the document's comparisons with the
catalog (`doc20-*`, `read20-*`, `db20-*`): a fault in `docs/schema.md` (a column row, a
type, a nullability, a default, an Appendix A value or list, a check's expression), in
the reader that parses it, or in revision 001, each held by the one comparison that
must see it, so `docs/schema.md` is one of `EXTRA_TARGETS`. #8 added the
MCP grant tenant's (`grant-*`): each path that ends a grant, each place the grant
record's tenant is written or carried, and the tenant put in an issued token. #9 added the
refusal-redaction policy's (`redact-*`): each part of `app/refusals.py` broken on its
own, and each caller (the REST handler, the MCP conversion, `_build`, the log hygiene,
the settings service's sentences) bypassing it, all held by
`tests/test_refusal_redaction.py`. #35 added the route walk's (`redact-service-token-name`,
`redact-walk-*`): a service sentence only a field in an otherwise valid request reaches,
and the route table moving away from the walk's hand-written inventory (a body read with
no model, as JSON, as a form or through the ASGI receive; a body that is a mapping; an
unlisted input; a listed route gone). #34 added the provenance and output contract's
(`prov34-*`, held by `tests/test_refusal_provenance.py`): the backstop and what each writer
feeds it, a registered rule's words and parameters, the validator registry, the MCP
transport's wrapper and each of its parts (an event stream held back included, held by
`tests/test_mcp_modern_hold.py`), the scope check's unknown tool, FastMCP's
masking, each part of the libraries' log policy, and each writer of
`security_event.target`; it re-anchored #9's cases on the policy as rewritten. #64 added
the declared schema's (`prov64-*`, held by the same file): the trust in what a declared
schema states and each writer that hands the policy its schema (REST's route and its
dependencies, a tool's arguments, `_build`, the envelope, the kept record), each part of
reading a schema, the kept record's declared-only rule, the type's label, each reading of
the validator walk (in the test file itself, since the walk is the check), the backstop's
two costs, and each shape the transport rebuilds; it re-anchored twelve #9 and #34 cases. #67
added what the server declared before its first request (`decl67-*`, held by
`tests/test_declared_only.py` and, where they already held the part, the two refusal files):
an undeclared parameter shown again, the object the error carried shown in place of the
declared constant, a registered rule showing whatever travels under its name, its error
carrying no registered value or registering one that is not a constant, `_build` building
a class it does not hold, reading the class's schema now, or holding a model by its name,
no request model held, the snapshot read again when frozen again or never frozen at all,
each reader that could read live again (a tool's argument refusal, the kept record's
parameters and names, REST's handler), a route looked up by its path, an app keeping no
routes or not reading an included router's, each part of the snapshot left writable, the
backstop's cost brought back over the findings, and the call-site check missing a shadowed
name, `_build` taken as a value, or any module-level name. It retired the backstop's twelve
cases with the backstop (`redact-leaves-*`, `prov34-backstop`, `prov34-backstop-request`,
`prov34-rest-sent`, `prov34-mcp-sent`, `prov34-build-sent`, `prov64-log-unseen`,
`prov64-unseen-kept`, `prov64-collect-per-finding`, `prov64-scan-every-string`), and
the two whose mutant the declared-only lookup made equivalent with the list of
pydantic's parameter names it removed (`redact-context-input-keys`,
`redact-context-custom-words`), and re-anchored seventeen #9, #34 and #64 cases on the
declared-only code. Its review's first round added the call-site check's wider reach:
`_build` imported under another name, a name or an attribute another module bound to it,
`_build` as a module's attribute, and a call through an attribute read as one. #68 added the transport's framings (`prov68-*`, held by the same file): the byte-order mark at a stream's start read past, held across chunks and read past nowhere else, the lines whose field the event-stream format does not define dropped and the ones it does kept, the headers that describe a body's bytes dropped from an event stream's start and from a rebuilt body, and a body under an encoding refused, with the request's id. #65 added the
request method's (`method65-*`): each writer that names a method (the ingress refusal's
row, uvicorn's access record, nginx's access line) given the text sent again, nginx's map
passing an undeclared method through, the render matching a map's case-blind plain string,
the comparison ignoring case, passing a value that is not text or keeping a short
upper-case token as sent, and the list of verbs dropping one the server serves or keeping
one nothing serves. #69 added what the process's other loggers keep (`log69-*`, held by
`tests/test_library_records.py`, and the expiry's by `tests/test_auth_tokens.py`): the HTTP
clients' record naming any URL, or one for its origin, or keeping the method, version or
phrase as sent, or left as written; their other records and their transports' keeping
their words; the provider not naming its discovery document or its endpoints; each logger
whose exception keeps frames and type keeping its message (the HTTP clients and their
transports included), and the shared helper; asyncio keeping its context or an
unregistered record; concurrent.futures keeping the future; the engine putting its
parameter list back in its errors; and an expiry UTC can't hold reaching the database. It
re-anchored two #34 cases on the shared helper. #79 added what the process writes outside
the logging module (`log79-*`, held by `tests/test_outside_logging.py`): each hook left
uninstalled, and the app installing none; the channels writing through a logger the
factory does not frame; an unraisable exception keeping an unregistered sentence or its
object's repr; a thread that exits writing a record; a hook handed no exception saying
nothing of its type, or one whose record fails writing nothing; a warning keeping its
words, `py.warnings` left as written, or the server's template kept with a line that is
not a number or a category that is not text, or any template with the server's argument
shape kept; a handler's failure naming the record's arguments or keeping its exception's
message; and the hooks going in on every call, over one installed later. #83 added what a
kept exception holds of a group and a chain (`log83-*`, held by `tests/test_kept_exceptions.py`):
a group's members not walked, or walked without their own chains; a group inside a group
written as its frames and type alone; a group's message kept; the cause's and the context's
sentences swapped; a suppressed context written; a member already written walked again; and
Python's bounds on a group's width and depth moved. #88 added a group's members read
through `exc.exceptions`, which a subclass can replace, rather than from the group's own
tuple (`log83-own-members`). #98 added `uvicorn.error`'s records made from an
exception's text rather than handed the exception (`life98-*`, held by
`tests/test_kept_exceptions.py`): the records of `uvicorn.error` not looked at; a message
that is an exception object written as its text, without its code location, without its
frames, or over the exception the record was handed (always, read as the tuple, or when it
is no `Exception` subclass), or `exc_info=True` with nothing handled, or `exc_info=False`
read as a tuple, taken for an exception handed; the lifespan's failure message written
as sent, told by its function's name alone or its file alone, or looked for at another of
its functions; any text written while an exception is handled given its frames, or Python's
text for no exception taken for a traceback; the traceback kept as the record's text (under
a real server), or its sentence written without the frames; and other text kept, or
withheld without its code location. #84 added the log hygiene's place in `app.main`
(`log84-*`, held by `tests/test_outside_logging.py`): the install left to `create_app`,
after every import; a library, or one of the app's own modules, imported above it; and
`app.log_hygiene` importing another module of the app's at its top. #87 added the guards that end a cycle of exceptions in a kept
record (`log87-*`, each expecting a hang, below): a cause or a context already written
followed again, and a link followed but not marked as written. A group's members are fixed
when it is built, so every cycle passes through a cause or a context; the check that keeps
a shared member from being walked twice ends none on its own, and is `log83-shared`. #32
added the refused token's
(`token-refused-*`): each field of a use-after-revoke row broken on its own in
`resolve_bearer`, and the row described
through the authorisation resolver again. #19 added the reference currency's
(`env19-*`): a setting added to either template, `migrate` left without `.env`, and
revision 002 rewriting stored currencies four ways and on its way down, so
`.env.example`, `release.env.example` and `docker-compose.yml` are `EXTRA_TARGETS` too.
#58 removed the setting, and with it #19's four cases on the templates' block. It added
`env58-*`: a currency named in either template again, revision 001 seeding one (a
literal, and the environment's), revision 003 seeding one where there is none, clearing
an unclaimed tenant's, keeping the `NOT NULL` an earlier 001 created, and rewriting on
its way down. And `cur58-*`: each first-claim path (the setup form, the recovery
command, the first provider sign-in) broken at each thing it owes, the predicate, the
audit row and whose it is; the request schema refusing an empty code itself, and the
recovery command naming no flag; a currency carried on a rebind or on any start, a claim from a
sign-in row that carries none, a recovery reset that takes one on a claimed instance; the
write reaching every tenant's row and the after-image being the before; invariant S17
unchecked, reading any tenant's currency, and holding users too; the session read's
`first_claim` always and never; and the predicate against the fixture the browser's
suite reads too (`reference-currencies.json`, an `EXTRA_TARGETS` path). #70 re-anchored
six of them on the claim's one call to the audit writer, its actor and the image's line, and added `mem70-*`, held by
`tests/test_membership_audit.py`: each claim (the setup form, the recovery command, the
first provider sign-in) leaving its membership's row out, recording it as an operation of
its own, and (the form) under another actor; the writer giving each row its own
operation or recording the first row only; the membership's row given the principal's
image or the principal's id; its summary the user's sentence; and the writer committing
the claim's rows before the claim does. #57 added the templates' warnings'
(`env57-*`): the Postgres settings' read-once note dropped from either template or parted
from the settings by a blank line, its consequence dropped, each of the release template's
four carried warnings dropped or moved off its setting, `.env.example`'s firewall warning
softened, and a setting both templates carry dropped from one. #60 added the sign-in settings' (`env60-*`): what a switch of `AUTH_MODE` and a new `OIDC_ISSUER` do to the bound administrator, each consequence and each recovery command dropped from either template, the issuer's refusal softened, and the block parted from its settings by a blank line; what each sentence says is held by `tests/test_sign_in_changes.py`. #61 added what a startup
refusal points at and that it quotes nothing (`file61-*`, held by
`tests/test_settings_errors.py`): each refusal that named `.env.example` given it back,
each refusal made to quote what it refused (`file61-echo-*`), each translation of a
parser's own message undone (`urlsplit`, a port, `ip_network`, `IPv6Address`, `int()`
past its digit limit) and DATABASE_URL left to the engine, each translation's `from None`
dropped (`file61-chained-*`), a pointer extended past the file it names, each check that let a credential in through
`parsed.username` put back, the issuer refusing any `@` (its path may hold one) or no
longer checking its port, each list refusal losing its entry's position, and the test's
list of refusals losing a row. #111 added the web image's startup script's (`proxy111-*`, held by the corpus in `tests/test_ingress.py`, which runs the script under `sh` and builds `Settings` over the same rows): each part of the `TRUSTED_PROXIES` grammar on each side (an octet, a group, an IPv4 group in an IPv6 address, the group counts, each prefix and its family, a word read as an absent prefix, the limited broadcast address, the split, the trim and the empty entry), the script skipping its check, its refusal quoting the entry or losing its position, and a refused entry rendered anyway; it re-anchored two of #61's on the validator's new shape. #102 added the recovery reset's (`reset102-*`, held by the reset-password tests in `tests/test_sign_in_changes.py`): the refusal of a principal with no sign-in name gone, or the password or the sessions written and committed before it; each check on the name `--login-name` gives gone (another principal's, one that differs from the principal's own) and the name not given; `--login-name` alone naming the only administrator; and each refusal quoting what was typed (a held name, an unknown name, an unknown id in `reset-password` and in `rebind-oidc`, and argparse's own refusal of `--principal`). #101 added what a change of issuer or of sign-in mode ends (`bind101-*`, held by `tests/test_sign_in_changes.py` and, for each ended grant's row in its tenant, `tests/test_mcp_oauth_tenancy.py`): the issuer predicate gone on each path (the browser session, the grant's use, the grant's refresh) or always holding, and each path's ending of the grant; each thing the start's sweep ends (sessions, grants and their token mappings, codes, consent transactions) left alone or ended whatever its binding, and a grant's issuer left unread; the purge in local mode; the summary row, a count in it, its word on the provider, the sessions' row and each grant row's `ended_by`; the write gate taken after the read; and the lifespan never sweeping. Its review's first round added the rest: a grant record, mapping or code the instance cannot read (another signing key's) kept, or the grant's row for it gone; an expired row listed as an unreadable one, at each of the three listings and in the helper; the mappings never listed; the consent transactions not taken with a code alone; a code naming no issuer kept; a principal bound nowhere kept by SQL `!=`; and an ending on refresh or on use leaving the presented token's own entry. It added `env101-*` for the templates' sentences on what a change leaves at the provider and on writing the issuer exactly as the provider spells it, and re-anchored three `env60-*` cases on what a change now ends. #110 added the host grammar's (`host110-*`, held by the host corpus in `tests/test_ingress.py`, which runs the script under `sh` and builds `Settings` over the same rows, and by `tests/test_settings_errors.py`): each new check on each side (the API's character set, the text after a closing bracket and a bracket never closed, a port's digits, value and length, each DNS length, the unspecified addresses; the script's character set, read before any command substitution (its review's first round), its label characters and hyphens, a port's value, zeros and length, the wildcard, a bare IPv6 address in a URL), each setting that could skip it (judging `urlsplit`'s host in `PUBLIC_BASE_URL` and `ALLOWED_ORIGINS`, trimming any whitespace, the scheme read after controls, the script's split, trim and scheme), the redirect patterns' userinfo, the database driver and `POSTGRES_HOST`'s brackets, each new refusal quoting its entry, and the script writing a line for a refused entry; it re-anchored two of #61's, re-pointed three of #61's host echo cases at rows that still reach their refusals, and pointed two of #61's credentials cases (`file61-*-password-alone`) at the test that asks which rule spoke, since the host grammar now refuses the same `@` in a sentence of its own. #120 added the stdin password's framing (`stdin120-*`, held by `tests/test_recovery_stdin.py`, which runs the command as a real process in a claimed instance and an unclaimed one): CRLF or LF not removed, every trailing CR and LF removed, the check for a carriage return left at the end gone, run before the ending is removed, or widened to one anywhere in the password, its refusal quoting the line, leading or trailing whitespace stripped, and the lines after the first read into the password. #125 added the start's sweep's read (`sweep125-*`, held by `tests/test_sign_in_changes.py`): each of its three answers (a record read, a live row the instance cannot read, a row that is gone, expired or deleted since the listing) merged back into another, gone read as unreadable for a grant, for a code, for a mapping and in the helper, unreadable read as gone, a record read as unreadable and as gone, an expired row read as live, and the read judged by the process's clock. It removed #101's four cases that listed an expired row, since the read, not the listing, now says which rows are live. #124 added a grant's attribution beside its record (`attr124-*`, held by `tests/test_mcp_oauth_tenancy.py`): its write dropped or made from the raw client id, its read by the purge dropped or each of its shape checks loosened (any client text, any spelling of the tenant, another field), the fixed word for a grant with none dropped or the tenant guessed from the other grant, and its removal: since the attribution is part of its grant's row, each removal case keeps the row past what should end it (the rebind's and a local start's delete, a start's selective delete, a client's revocation, the cull), and the tests see the attribution left in the clear before they see the record. It re-anchored `bind101-sweep-unread-grant-row-gone` on the purge's new loop. It pointed #8's `grant-purge-no-tenant` at a grant from before #124 whose record is read, the only row where the record's own tenant shows, since a stored attribution names the same one. #117 added the mapped reading's (`map117-*`, held by the rows in `tests/test_ingress.py` whose expected clients are nginx's, measured in the built web image, and by `tests/test_settings_errors.py`): the trust test reading a mapped address as IPv6 again, an IPv4-compatible one read as IPv4 too, the `internal` peer left to the interpreter's reading, a hop and the bundled header spelled as Python spells them, each of nginx's dotted-tail rules and its first-longest run of zeros, the raw peer kept as given (untrusted, and trusted with no hop to read), the API's refusal gone, widened to a network that only overlaps mapped space, or quoting its entry, and each part of the script's (skipped, judged before the grammar, its prefix at 95 and 97, an entry with none, `::` written out one short, the groups before or after it dropped, the zero groups unchecked, `ffff` in lower case only, its sentence quoting the entry or losing its position, and the entry rendered after it). #119 added the recovery command's parser's (`parse119-*`, held by the rows of `tests/test_sign_in_changes.py` that run the command as a real process, and by the test that hands the parser's `error` every refusal argparse can build with a placeholder in it): argparse's own `error` back, and the commands' parsers left as argparse's; each of the five shapes (an unknown command, an unknown option, an extra argument, a value on a flag that takes none, a value `--older-than-days` cannot read) quoting what was typed or read as another; `--` read as an option; argparse's own `parse_args`; `--older-than-days`'s sentence quoting, its floor and its bound at the calendar gone, and a conversion's sentence not read as one; the parser's own sentences unread, its no-command sentence left as argparse's, an argument named otherwise than argparse names it, each fallback quoting, and abbreviations back on. #144 added a tool held by the function it was made from (`decl144-*`, held by `tests/test_declared_only.py`): the snapshot holding a tool by its name alone, or by the component FastMCP wraps the function in, so a tool registered again from the same function in a second app is no longer held; the middleware's lookup, and the refusal's, falling back to the name; a call that names a version held by the tool its name resolves to without one; the call's tool never said, so the record kept beside a refusal trusts nothing; and that record shown, or spelled, with what every declared tool states, inside a call or outside one. It re-anchored four cases on the middleware's resolution and the record's per-call reading (`prov64-mcp-stated`, `decl67-arguments-live`, `decl67-kept-live`, `decl67-names-live`). #121 added what no recovery command reports success for (`way121-*`, held by the refusal rows, the sweep, the other-administrator test and the write-gate test in `tests/test_sign_in_changes.py`): the membership check in `reset-password` gone or left unread on a principal named by id or by name, and the password or the sessions written and committed before it; the administrator check in `rebind-oidc` gone, letting a user or a principal with no membership past, and the binding, the sessions or the MCP grants written and committed before it; the other-administrator check gone, counted in local mode, counting the subject, counting one tenant's administrators or counting users, read with no write gate held, and the grants purged before it; each of the three refusals quoting the principal's id; and each report giving the other mode's next step. #127 added a port's bound (`port127-*`, held by the host corpus in `tests/test_ingress.py`, by the origin tests beside it, which read every origin `Settings` accepts through both guards' normalisers against the `Origin` a browser sends, and by the rows in `tests/test_settings_errors.py` that drive each setting that holds a port at five digits and past them): the bound's value on each side and the bound measured after the zeros come off (the defect itself, on each side), each setting that could skip it (ALLOWED_HOSTS, WEB_BIND, PUBLIC_BASE_URL's first check, ALLOWED_ORIGINS, OIDC_ISSUER through the URL port, the redirect patterns, DATABASE_URL, POSTGRES_PORT, WEB_PORT), `int()` reading the digits before the bound, each reader a helper spells out (`urlsplit`'s port, FastMCP's redirect pattern port, SQLAlchemy's) read otherwise, and each new refusal quoting the port. It re-anchored ten cases on the predicate every port setting now shares (`url75-port-range-unchecked`, `url75-port-digits-unchecked`, `file61-echo-web-port`, `host110-api-port-unchecked`, `host110-api-port-65536`, `host110-api-port-zero`, `host110-api-port-digits-unchecked`, `host110-api-port-length-unchecked`, `host110-script-port-to-test-whole`, `host110-echo-host-port`), and retired `file61-web-port-int-native` and `file61-chained-web-port` with the `int()` translation they held: WEB_PORT's length is judged before `int()` reads its digits, and `port127-int-before-bound` holds that order. It pointed `host110-echo-host-port` at an `ALLOWED_ORIGINS` row, since `PUBLIC_BASE_URL`'s own port check now speaks before the grammar's, and `file61-database-url-left-to-the-engine` at a `DATABASE_URL` only `make_url` refuses, since the port rule now refuses a port `make_url` cannot read too. #142 added a stored value Python cannot parse (`unparse142-*`, held by `tests/test_mcp_oauth_tenancy.py`): each half of the one catch the readers in a purge's transaction parse through (`parse_stored`: a number past the integer digit limit, nesting past the parser's depth) gone, and each reader reading past it: the attribution beside a grant's record, the whole stored value a purge holding a key opens, and the payload of the id_token a pending code's stored provider response holds, which a start's sweep reads for its issuer; each case names the run of every purge it reaches. #149 added the api's own start writing a refusal of its settings (`start149-*`, held by the shipped command over every refusal row in `tests/test_settings_errors.py`, and by the hook and its controls in `tests/test_outside_logging.py`): the start never handing its refusal over, or building the settings inside the app; the hook knowing the refusal by its type, by its model, by its text, or showing every exception, and reading a hook handed no exception as the refusal while none is held; anything handed over held, not only a `ValidationError`; the refusal rendered as pydantic's errors with their input, as the sentence alone, or withheld; and the uncaught-exception record written beside it. #143 added what a grant's attribution is believed for (`claim143-*`, held by `tests/test_mcp_oauth_tenancy.py`): the check that an attribution names a tenant that exists gone, which the purges that cannot read the record show by rolling back, and a record the purge reads losing to the attribution beside it, its tenant and its client each, which rows rewritten to name the other grant's tenant or client show. #160 added a rebind naming no principal where nobody is bound (`nobody160-*`, held by `tests/test_sign_in_changes.py`): the refusal gone, a session, a grant or a rebind's security event written and committed before it, the instance's issuer quoted in its sentence, and who is bound read before the write gate. #187 added a rebind naming a principal that holds no binding (`unbound187-*`, held by `tests/test_sign_in_changes.py`, and for which sentence speaks first by #121's refusal rows): the refusal gone; the sessions, every grant or a rebind's security event written and committed before it; the sessions written and left uncommitted, which a caller that commits after the refusal sees; the principal's id quoted in its sentence; the refusal moved ahead of #121's role check and of its other-administrator check; and the named principal read before the write gate and not again. #185 added the cut of a forwarded chain (`map185-*`, held by the rows in `tests/test_ingress.py` whose expected clients are nginx's, measured in the built web image, by the refused request's stored address and refusal-budget key, and by the shared rows in `tests/test_audit_privacy.py`): a comma alone separating hops, the separators at a line's end kept or dropped only once, separators at a line's start dropped, an empty line no hop, and the lines joined, walked first to last, joined by the middleware or cut to the last. #181, #182 and #183 added the hop grammar's (`map181-*`, `map182-*`, `map183-*`, held by the same file's rows over every character `str.strip()` removes, a hop's ports and the IPv6 spellings with a `::` for one group, through the policy, the middleware and the app's stored address, and by the leading-tab limit's test): a hop trimmed as before or of spaces alone, a port of 0 read, leading zeros counted as a setting's are, the upper bound one past 65535, and a trailing `::` read, read only outside brackets, or refused at the start too. #176 added the first-claim spec's own database (`fcdb176-*`, held by `tests/test_first_claim_database.py`, which runs `scripts/first_claim_database.py` as the spec does against a throwaway stand-in for the configured database, and asks Postgres how it reads each name): the name left unbounded, the configured name left whole before the digest, a character the cut splits kept as a replacement character, the digest made from the name as spelled, the refusal of a name that reads as the configured database's gone or comparing the names as spelled, and the refusal of a URL that names no database or carries a query option gone or letting a query option through. #169 added a state row this instance cannot read (`unread169-*`, held by `tests/test_mcp_oauth_unreadable.py`, which damages each collection's row through Postgres and drives it on the real app): the store's read handed back to the library, its parse made `json.loads` again, and its object check loosened to let a scalar through; the proxy's adapters left as built, raising on a record of another shape that no route catches, their refusal left unread, or told not to raise, which lets the library log the refusal with the decrypted value in pydantic's error (#169's second review, held by encrypted records of the wrong shape and a capture of every logger); the refusal read as absent and recorded nowhere, or recorded with the value; the guard over the adapters blind to a moved switch, a moved validation or a collection FastMCP adds; a revocation, and a use or a refresh under another issuer, deleting an unreadable grant with no ending recorded; an unreadable grant never found, or an expired one taken for live; its tenant never read from the row, and the detail silent where it names none; an access token whose mapping, and a refresh token whose metadata, cannot be read left unlocated; and the damaged read's record naming the value. It re-anchored `grant-revoke-no-tenant` on revocation's tenant as it now reads. #184 added the limit's (`map184-*`, held by the rows in `tests/test_ingress.py` over the spellings nginx alone reads, whose answer is the trusted address the walk stopped at, through the policy, the middleware and the app's stored address and refusal-budget key, and by the bundled stack's rows, whose answer is the address nginx read): a padded octet read, an empty last octet read, an IPv4 address read in brackets, a stray colon dropped before the first group or read after the last, the bundled header ignored, an unreadable bundled header walked past and an empty one believed. #190 added rebind-oidc's refusal beside another administrator left unbound (`step190-*`, held by #190's states in `tests/test_sign_in_changes.py`, where the claim at the provider is driven after the refusal, and by #121's refusal rows): #121's sentence back, which sent the operator to the setup token's claim, the step that refuses with two administrators unbound. #121's and #187's cases anchor on the refusal's `raise`, which #190 left as it was. #201 added the one predicate `AUDIT_RETENTION_DAYS` and `prune-audit --older-than-days` judge a count by (`one201-*`, held by one table of counts in `tests/test_settings_errors.py` that drives both on a clock pinned with a local zone whose date is not UTC's, and by each entry point's own tests): the setting's validator, and `_days`, each going back to the floor alone, and the predicate reading the local wall time. It re-anchored #119's floor and calendar cases (`parse119-days-floor-gone`, `parse119-days-calendar-gone`) and #154's six on the predicate and the validator's call of it. #197 added a lifetime beside no record (`ttl197-*`, held by the lifetime matrix in `tests/test_mcp_oauth_unreadable.py`, over a record of another shape and a value another signing key sealed on every adapter, and by the guard over the adapters): the batch read left as the library built it, every lifetime cleared, a readable record's included, and an adapter whose batch read moved left unheld. #175 added an exception that ends a process `multiprocessing` started (`spawn175-*`, held by the spawned-child rows in `tests/test_outside_logging.py`, which run uvicorn under `--workers 2` and `--reload` as real subprocesses with a library's settings refusal and the api's own, and by the install probe and the test of another caller of `traceback.print_exc`): the hold uninstalled, the bootstrap's own call handed to the interpreter's `print_exc`, every caller held, and the bootstrap's exception written past the settings hook, so a child's refusal of the api's settings keeps no words. #212 added the two prune cutoffs' clocks (`naive212-*`, held by a clock pinned in each cutoff's own module with a local zone whose date is a day behind UTC's and one a day ahead, rows either side of the UTC cutoff and the prune's own row, in `tests/test_settings_errors.py` for the retention pass and `tests/test_sign_in_changes.py` for `prune-audit`): each cutoff reading the local wall time, which #153's and #154's pins, one instant for any zone, never saw. #215 added an exit that ends the one process or such a child (`exit215-*`, held by the pins in `tests/test_outside_logging.py`, which run uvicorn under `--workers 2` and `--reload` and both shapes' exit status for a text, an integer and a `None` code as real subprocesses, and by the scan of the app's own exits; its review's first round added each code `EXITS` lists, each initial worker's own word that it reached the exit, and the scan's reading of a call's arguments, and its second the scan's refusal of any keyword): since the text is a known limit, each mutant holds what the pins say is printed or breaks the limit's premise: a child's text exit held, every child exit rewritten, the one process's held at the import the rows exit in, the hooks that hold the two codes the readers part at undone, an initial worker that never reaches the exit, a text exit in a module the api imports, one with two arguments, the scan reading only the first argument, the scan reading a keyword as an argument, and the recovery command imported by the api. #227 added the trim of five more settings (`ascii227-*`, held by #221's spellings driven through each of the five in two states in `tests/test_settings_errors.py`): `split_csv`, `AUTH_MODE`'s, `OIDC_ISSUER`'s and `MCP_OAUTH_SIGNING_KEY`'s trim put back to `str.strip()`'s set, and the edge check gone from `OIDC_ISSUER` and from each list's entries. It re-anchored three of #61's echo cases on the sentence each URL setting now names once (`file61-echo-oidc-issuer-not-a-url`, `file61-echo-redirect-uris`, `file61-echo-origins-not-an-origin`), and `host110-api-hosts-any-whitespace-trimmed`, whose mutant was `split_csv` and is now `str.strip()`'s split written out. #229 added the harness's own end (`term229-*`, held by the drives in `tests/test_mutation_verdict.py`, each a real harness, the module's own entry point, over a probe case whose mutant's run stalls, ended by SIGTERM, SIGINT, SIGHUP and SIGKILL, by the run's report of its own group and session, by the guard driven alone and under `judge`, and by the handlers' own test): the entry point unwrapped or its handlers never installed, each of the three signals left to its default, a signal the harness was started ignoring handled, the handlers left behind, the harness ending with a status rather than by the signal, SIGINT's default left as Python's handler; the guard restoring nothing, ending before the harness does, in the harness's session, keeping its backup, not waited for, or never released by `judge`; and the run's keeper with no lifeline, in the harness's session, or ending with a status that is not the run's. It re-anchored five of #87's and #93's cases on the keeper (`mut87-no-session`, now the run's own group, `mut87-first-process-only`, `mut87-kill-only-when-stopped`, `mut87-no-wait-after-the-kill`, `mut87-sigterm`) and one of #106's on the keeper's command line (`mut78-each-options-unused`). #235 added the OIDC rebind's failure sentences (`rebind235-*`, held by the closed-port,
driver, service and provider cases in `tests/test_sign_in_changes.py`). A connection
failure and a bug each get the old stored-state advice again, the driver's type or the
lost connection is ignored, or an exception's message is printed at connect, on a bug
or after commit. It re-anchored `ending177-recovery-driver-message` on the stored-state
sentence, still held by a real constraint failure. The first review added five cases:
a server refusal overlooked, every checkout error blamed on the connection, only OS
errors caught at the provider, its unknown count reported as zero or the committed
rebind's report lost. The second review added nine: frames missing or printed with
messages, a renderer failure that prints its own message, a disconnect during setup
or a client configuration error misread, and the advice after a later disconnect
wrong about a binding still in place, one already clear, the provider or the next
sign-in step. The third review added four: an interrupt outside the guard while
converting a refusal, a guard limited to KeyboardInterrupt, or an interrupt that
prints the original failure as context or as an explicit cause. #237 extended
the guard to all five commands (`recovery237-*`). Its cases narrow the guard to
the handler, swallow service refusals, print driver or unexpected exception
text, treat a read as a write, claim a rollback after a disconnect or overlook a
confirmed commit. Each names every affected command in the new matrix. It
re-anchored #177's driver case and #235's two connection refusals and two
interrupt cases on the shared path.
#217 added the launcher's (`env217-*`, held by `tests/test_uvicorn_environment.py`): the
image's command put back to uvicorn's own, the refusal skipped or blind to the names
uvicorn does not declare, a value read (the empty one passing), the operator's names
written, the prefix matched anywhere or in any case, either of click's two sources of a
declared name dropped, the refusal's status, remedy or plural wrong, and uvicorn run
without its arguments or its own name. Round 1 of its review added four: the process's
own arguments dropped (`args=argv or []`), proxy headers turned on in the image's
command, and the launch configuration's starter (`.claude/launch.json`) put back to
uvicorn's own or without `--no-proxy-headers`; and the classifier's two for that file's
rule.

Each case is a label, a file, an exact source string, its replacement, and the
`-k` expression over `tests/` that must go red. A PR adds the cases for the rules it
implements. `uv run python mutation_test.py` runs every case, `-k <label part>` some;
it refuses to start on a dirty tree (`app/`, `tests/`, `alembic/` and the paths in
`EXTRA_TARGETS`), runs each selection unmutated first (SICK if that fails, NONE if it
selects nothing), restores from a backup in a `finally` and, should that never run, by a guard (#229, below), and counts a kill only as a
test failure with no errors. A kill's line names the test that went red, read from
pytest's short test summary (`-rf`) as the first `FAILED` node id; that is the entry
for a PR's mutation table, so its "killed by" column is copied from the run, never
filled in by hand. The run stops at the first failure (`-x`), so another test the
mutant would also fail is not named, and a kill whose summary names no test is an
ERROR (#74). `tests/test_mutation_anchors.py` counts every anchor on
every suite run, so a change that moves an anchored line fails in its own PR.

A case may name the tests it was written for, as a sixth element: a tuple of node ids,
each a test file under `tests/`, a test in it, or one parametrization of a test
(`tests/test_auth_tokens.py::test_use_after_revoke_describes_the_token_from_its_row`). A
case naming one test reads RED when its kill's first failure is that test, or a
parametrization of it. A kill that `-x` stopped at another test runs the named test alone
against the same mutant, under the case's own `-k`: RED if it goes red, naming it as the
kill and the test that stopped the run on a line of its own, and **WRONG** if it passes,
which fails the run like GREEN, since the test the case was written for does not see its
mutant. A named test the `-k` doesn't select is an ERROR. The extra run happens only on a
mismatch. A case naming no test reads as before.

**A case naming several tests owes a kill by each of them** (#106). After any kill it
runs the tests it names alone against the same mutant, under its own `-k` and without
`-x`, and reads every `FAILED` line of the summary. Each named entry must be seen: at
least one failure is that entry, a test in the file it names, or a parametrization of
the test it names. Then it reads RED, naming the kill as above and the named tests' own
summary; a named entry that nothing failed under makes it **BLIND**, which fails the run
like WRONG and names each entry that passed; named tests that all pass are WRONG, and
named tests that never end in that run are HANG. That run lists every outcome in its
summary by node id (`EVERY_OPTIONS`: passed, skipped, xfailed and xpassed beside failed,
skips unfolded), so it says which named tests it ran (#115). A named entry it ran nothing
under is one the case's `-k` does not select: it never ran against the mutant, so the
case reads **ERROR**, naming each such entry, as a case naming one test does, and not
BLIND. BLIND is a named test that ran and did not fail, whatever its outcome. That is one more run on every kill, of
the named tests alone: measured over the 92 cases naming several tests when #106
landed, 450 seconds in all (a median of 4, at most 22), against 3,167 for their
unmutated and mutant runs. Where any one of several tests going red is what a case
means, its sixth element is `AnyOf((…), "why")` in place of the tuple. The case then
reads as one naming one test does (RED on a named first failure, the named tests alone
under `-x` after a mismatch), and `why` carries the reason in the case itself.
`tests/test_mutation_anchors.py` refuses an `AnyOf` of fewer than two tests or with no
reason, and a case that expects a hang and names several tests in a plain tuple, since a
stopped run cannot say which of them hung. #106 added a case for each branch it made
(`mut78-each-*`, `mut78-blind-*`, `mut78-any-of-*`, `mut78-seen-*`, and their kin), held
by `tests/test_mutation_verdict.py` against the probe. Name the test
whenever the `-k` selects more than the one test a case is about: a file, a group of
tests, or a word several share. `tests/test_mutation_anchors.py` checks on every suite
run that each named test exists, so renaming a test fails the PR that renames it (#78),
and that the case's `-k` selects each one (#115), judged by pytest's own `-k` parser and
keyword matcher over one collection of `tests/` (`collected_keywords`,
`selection_problems`), so no case's tests run: a test named without its parameters is
selected when one of its parametrizations is, a named parametrization when that one is,
and a file when a test in it is. A named test the `-k` leaves out then fails the PR that
names it, before any mutant runs; the harness's own ERROR is for a case driven alone.
#115 added a case for each branch of both (`mut78-unselected-*`, `mut78-each-no-*`,
`mut78-ran-*`, `mut78-selection-*`, and their kin).
Every case names its tests (#82 named the groups #78 left) except two kinds. Those whose
`-k` selects one test, or one parametrization of one, need no name: the document's
(`doc20-*`, `read20-*`, `db20-*`), the revisions' (`db-*`, one test and one constraint)
and the sign-in settings' (`env60-*`). The CI classifier's (`ci-*`) and the sign-in name,
password and token-name rules' (`login-*`, `pw-*`, `tokname-*`) name none yet, though
each `-k` selects a whole file.

**Every run has a time limit** (#87): `DEFAULT_LIMIT`, 600 seconds, for a case that sets
none. That is about fifteen times the slowest run any case made when #87 measured them
(41 seconds, `-k 'refusal_redaction or refusal_provenance'`, `uv` and collection
included), so a mutant that never ends costs ten minutes rather than the whole run. A case sets its own limit as
a seventh element, a `Limit(seconds)`, after the tests it names. A run that reaches its
limit is stopped whole: each run is a process group of its own, started by a keeper
(`RUN_KEEPER`, #229) that leads a session of its own outside that group, and the whole
group is sent SIGKILL (`uv`, the pytest it started and anything a test started), which a
test cannot catch or ignore as it can SIGTERM. The keeper sends it when its standard
input, a pipe only the harness holds, closes: the harness closes it to stop the run, and
the kernel closes it when the harness goes, however it goes. The keeper reaps the run's
own process and ends with its status, and the harness waits for the keeper, so the
status is the kill's when `run()` returns; the rest of the group ends as the kernel
delivers the same kill, a moment later, and is not waited for one by one. A run that
ended is killed the same way, so a process a test left behind does not go on using the
test database while the next run starts (#93). **A test never starts a process in a
session or a process group of its own** (`start_new_session`, `process_group`, `setsid`,
`setpgid`): the kill reaches the run's one group, and such a process outlives it (#93;
the runs, keepers and guards `tests/test_mutation_verdict.py` starts are the harness's own:
each ends when the test process holding its pipe goes, and the harness it drives is in the
test's own group). The
one exception is the keeper, `supervised` in `tests/keeper.py` (#222; #230 moved it there
from `tests/test_outside_logging.py`): uvicorn's `--workers` and `--reload` parents never
end on their own, so the spawned-child rows stop each one's group whole, and its keeper,
the group's leader, ends that group when the runner goes, however it goes. Its standard
input is a pipe only the runner holds, which the kernel closes on the runner's exit, a
SIGTERM or this kill alike. A `finally` is no such stop: SIGTERM and SIGKILL end a process
without running one. #175 started those groups bare, and a runner ended by SIGTERM, or by
this limit, left them running. **A test starts a process that may not end on its own only
under the keeper** (#230): a process in the run's group goes with this kill, but a SIGTERM
to the runner alone leaves it running, reparented, with its port and its database
connection. So a real server is `serving`'s, a start a mutant may let serve
(`tests/test_uvicorn_environment.py`'s `_run`) is `supervised`, and a command that must
find no terminal, which only a session of its own gives it, is `without_a_terminal`'s
(the recovery prompt's test). Every other process a test starts is waited for by the call
that starts it and ends on its own. `STARTS_UNWAITED` in `tests/test_outside_logging.py`
lists every start a test does not wait for, held by a scan of `tests/`, and #222's runner,
ended three ways, holds a server and a command with no terminal up beside the supervisors
and reads every process descending from it.
The mutated file is restored as after any other verdict.

**Stopping the harness** (#229). ^C, SIGTERM (a `kill`, a cancelled run) and SIGHUP (a
terminal or a session that closes) stop the harness by unwinding it: each is raised as
`Stopped` where it lands, so the run in progress is stopped and the file restored as after
any verdict, the harness says `stopped by <signal>: the run in progress stopped, its file
restored`, and it ends by that signal. A signal it was started ignoring (`nohup`, a shell's
background job) stays ignored. Nothing runs when it is killed outright (SIGKILL, the OOM
killer), so neither the restore nor the run's stop rests on the harness alone: the run's
keeper (above) stops the run, and from before the mutant is written until after the
restore a guard (`MUTANT_GUARD`), in a session of its own, holds the read end of another
pipe only the harness holds, and when it closes writes the file's backup back, byte for
byte. Both act a moment after the harness has gone. Before #229 a SIGTERM, a SIGHUP or a
kill left the mutant in the file and the run going; ^C alone unwound. What survives is a
guard ended with the harness (a signal sent to it as well, the machine going down): the
next start then finds the tree dirty and refuses, and `git diff` names the file. Since a
start needs a clean tree, the file's committed bytes are the original: `git restore` it,
and remove the backup the harness left in the temporary directory (`mutation-backup-*`). A stopped run names no test, so what it
reads as depends on which run it was and on the case:

- an **unmutated selection** that reaches the limit is **SICK**, whatever the case
  expects: the mutant's run would be stopped whether it hung or not. Raise the case's
  limit, or look at the environment;
- a **mutant** that reaches the limit is **HANG**, a finding that fails the run like
  GREEN, unless the case says it expects a hang;
- a case expects a hang with `Limit(seconds, hangs=True)`, and then a mutant stopped at
  the limit is RED. Such a case runs only the tests it names, unmutated and mutated: a
  stopped run cannot say which test hung, so the named tests are the whole run. A named
  test that ends instead (passes, or goes red) reads as for any other case.

Keep a hang case's limit a few times its named tests' own run and no more: a mutant that
loops may also grow memory until it is stopped (the cycle guards' grow a list by about
270 MB a second, so theirs is 10 seconds against a run of about 4).
`tests/test_mutation_verdict.py` drives each of these against a
probe whose test never ends on its mutant, ignores SIGTERM and starts a child of its own,
and drives `run()` against one whose test passes and leaves a child running, looking at
the run's own process as `run()` returns, with no grace (#93); and
`tests/test_mutation_anchors.py` checks that a case's seventh element is a `Limit` of
some seconds. The cases expecting a hang so far are the cycle guards' (`log87-*`) and the
harness's own (`mut87-no-limit`, `mut87-no-session` and the two that give a run the
default limit rather than the case's).

Two rules hold from the first case:

- **An anchor that matches zero places or two is a failure, not a skip.** A mutant
  that never applied hasn't been killed.
- **Say "mutation testing",** not "neutering" or "sabotage": the plain term is the one
  reviewers and safety filters both read correctly.

---

## CI

`.github/workflows/ci.yml` has four required checks. Keep their names stable:
**Changes**, **Backend**, **Frontend**, **Integration**.

- **Changes** — runs `backend/ci_changes.py`, which classifies the change and decides
  which of the other three run. Its job summary lists each changed path, the rule it
  matched and the jobs it asked for.
- **Backend** — the suite in parallel parts. Each **Backend part** matrix job (`Backend
  part (1)` …) has a `postgres:16` service container of its own, since the suite
  migrates and truncates its database; checks with `python3 ci_parts.py check` that
  every file pytest collects from `tests/` is in exactly one part and that the matrix
  has one job per declared part, in order, before installing anything; runs `uv sync
  --frozen`, then `ruff check` and `ruff format --check` in part 1 only, then `pytest`
  over its part's files, and uploads its JUnit XML (`backend-part-N-junit`, 14 days).
  The parts are whole test files, written out in `PARTS` in `backend/ci_parts.py`: a
  new test file fails every part until it is assigned, so the diff that adds one puts
  it in a part (the one with the least time is right until the next rebalance). The
  required **Backend** check is a separate small job that passes only if every part
  succeeded: a failed part, and one cancelled at its time limit, leave it red. It is
  skipped, under its own name, exactly when the parts are, and is built the way
  Integration is, for the same reason. On 2026-12-13 the five parts' slowest took 5½
  to 7½ minutes, against 19 to 31 for the suite in one job, and their cap is 15. To
  rebalance, download one run's reports (`gh run download <run> -p 'backend-part-*'`)
  and run `python3 ci_parts.py times --propose 5 backend-part-*/*.xml`; changing the
  number of parts changes the matrix in `ci.yml` and `PARTS` together.
- **Frontend** — `npm ci`, lint, vitest, the translation coverage report into the job
  summary, the build.
- **Integration** — the e2e suite against a freshly migrated database, the
  documented backup and restore commands, then the packaged stack from an empty
  volume: the ingress smoke test, the setup token read from `docker compose logs
  api`, the ingress matrix (which claims the stack and mints the tokens), the bound on
  the refusal audit rows, MCP through nginx with a personal access token (FastMCP 4
  and a frozen 3.x client), and a scan of the access logs for the token. The work
  runs in the **Integration leg** matrix job, one leg per runner: amd64 on a pull
  request, amd64 and arm64 in the release gate. The required **Integration** check is
  a separate small job that passes only if every leg succeeded. A skipped matrix job
  can't evaluate a name that uses the matrix, and reports under the raw expression
  instead, so the required name sits on a job without a matrix. That job is skipped,
  under its own name, exactly when the legs are.

**What runs on which event.** The repository is public, so its standard runners are
not metered. A change that runs one job runs all three, and a docs-only change runs
none:

| Event | Diff classified | Jobs that run |
| --- | --- | --- |
| Pull request push | the PR's merge commit against its first parent (the base branch's tip) | all three if any changed path asks for a job, else none |
| Push to `main` (a squash merge, a hand-off) | `before`..`after`, the whole push | all three if any changed path asks for a job, so a docs-only hand-off runs none |
| `workflow_dispatch` (Actions → CI → Run workflow, or `gh workflow run ci.yml --ref <branch>`) | none | all three, on that branch's head |
| `release-candidate.yml` calling CI (the release gate) | none | all three, Integration on amd64 **and arm64** |

What a path asks for (`RULES` in `backend/ci_changes.py`; first match wins). The
rows are what `CI_SCOPE: diff` runs. Under `full`, a path whose row names any job
runs all three:

| Paths | Jobs |
| --- | --- |
| `ci.yml`, `backend/ci_changes.py`, `.gitattributes`, and any path no rule matches | all three |
| `backend/tests/`, `backend/deployment_gate.py`, `promote_release.py`, `mutation_test.py`; the files outside `backend/` the backend suite reads (`release.env.example`, `deploy/`, `.agents/deployment-gate/`, the release workflows, `docs/schema.md`) | Backend |
| the rest of `backend/` | Backend, Integration |
| `frontend/nginx/`, `docker-compose.yml`, `docker-compose.build.yml`, `.env.example` | Backend, Integration |
| `frontend/src/lib/__fixtures__/` (the fixtures both suites read: error codes, sign-in names, passwords, token names) | Backend, Frontend |
| `frontend/src/i18n/manifest.json` | all three |
| `frontend/src/**/*.test.ts(x)`, `frontend/scripts/` | Frontend |
| the rest of `frontend/` (the app, `e2e/`, the Dockerfile, the lockfile) | Frontend, Integration |
| `docker-compose.dev.yml` | Integration |
| `*.md` (but the deployment-gate README and `docs/schema.md`), `docs/`, `.agents/`, `LICENSE`, `.claude/`, `.gitignore` | none |

A skipped job reports as skipped, which a required check accepts as passing, so a
docs-only PR is mergeable with no suite run. A path filter on the workflow would
leave the required checks pending forever instead; that is why the classifier is a
job. If **Changes** fails, it is red and every other job runs anyway.

**A cancelled run satisfies nothing** (#214, measured on PR #224). When a run is
cancelled, every job it hasn't finished ends **cancelled**, including a job that never
started and one whose `if` turned false because of the cancellation. A cancelled check
doesn't satisfy the ruleset, so the pull request is `BLOCKED`. Skipped, which does
satisfy it, is what a job gets only when its `if` is false in a run nobody cancelled:
Changes' verdict. So the `!cancelled()` in the gathering jobs' `if` never turns a
cancelled run into a passing **Backend** or **Integration**, and nothing in `ci.yml`
was changed for it. Measured at `412a564`, run 49088561017:

| Cancelled | Changes | Frontend | Backend | Integration | PR |
| --- | --- | --- | --- | --- | --- |
| attempt 1, by hand, with Changes and Frontend green and every part and the leg running | success | success | cancelled | cancelled | `BLOCKED` |
| attempt 2, by hand, while Changes ran | cancelled | cancelled | cancelled | cancelled | `BLOCKED` |

In attempt 1 the parts and the leg ended cancelled, and Backend and Integration then
ended cancelled without running a step. The rest of the gathering jobs' contract is
shown by these runs, all at `main`'s gathering jobs:

- a failed part leaves Backend red (49059343138, #205), and so does a part stopped at
  its time limit (49059345727, #205);
- a failed leg leaves Integration red (49088883844), and so does a leg stopped at its
  time limit (49088886385), each a dispatch on a scratch branch that #214 deleted;
- a change Changes runs no suite for leaves Backend and Integration skipped, and the
  run passes (49088297842, the docs-only hand-off push `c805768`), and the pull request
  is `CLEAN` (49089642918, #224 at `0940204`).

Not measured: a cancel in the moment between the last part or leg finishing and its
gathering job starting, which these runs never hit. A run cancelled by a newer push is
the same cancellation, on a head the pull request no longer has. What a cancelled run
leaves on the runner's machine is #222's.

**A cancelled release gate is never promoted.** A cancelled run concludes `cancelled`
as a whole, whichever jobs had finished (both attempts above did, read from the API's
run record), and so does a run in which a job stopped at its time limit (49088886385),
and `promote_release.py` promotes only a `release-candidate.yml` run whose
conclusion is `success` at its first attempt. A candidate cancelled at any point can't
be promoted, and neither can a re-run of one: the release gate starts again from a new
candidate run. That is read from the code and measured on a CI run, not on a candidate:
running `release-candidate.yml` writes to a registry and needs the owner's word.

`backend/tests/test_ci_changes.py` holds the rules:

- **`PINNED`**: one path per rule, with the jobs it must run. It's the policy written
  down a second time, on purpose, so changing a rule's verdict fails a test. Every
  rule must be some pinned path's first match, so a new rule needs a row.
- **Every tracked file matches a declared rule**, so a new kind of file is classified
  on purpose rather than by the fallback.
- **Every file outside `backend/` that backend code names in a literal must run
  Backend.** When you add a backend test that reads such a file, this test tells you
  to add its rule. It can't see a path built from variables at run time; nothing
  reads one today.
- **`main()` and `changed_paths()`**: both scopes, `--all`, no base, a failed diff, and
  a file moved out of `backend/` in a real git repository.

Its mutation cases are `mutation_test.py -k ci-`: every rule's verdict changed and
the rule deleted, plus the sites in `main()`. Re-run them when you change a rule.

**Concurrency.** A newer push to a pull request cancels its older run. Nothing else
cancels anything: every push to `main`, every dispatch and every release gate runs in
a group of its own, so a hand-off pushed straight after a squash merge no longer
cancels the merge's run.

**Caches.** `setup-uv` caches the uv download cache keyed on `backend/uv.lock`, and
`setup-node` the npm cache keyed on `frontend/package-lock.json`. Both hit on every
job of a warm run.

**The arm64 leg** runs only in the release gate, which starts only on
`workflow_dispatch`. Running `release-candidate.yml` or `release-promote.yml`
writes to a registry and needs the owner's word, every time.

**The switch.** `CI_SCOPE` at the top of `ci.yml` is `full` since the repository went
public on 2026-12-07: a public repository's standard runners are free, so the reason
to narrow went away. `CI_SCOPE: diff` runs only the jobs the changed paths ask for,
and is what the repository ran while it was private. Changing it changes no job name
(the required checks). Edit this section's tables in the same PR.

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

**For M1's feature work, the label is for what can damage recorded data** (the owner,
2026-12-27): containment and moves, deletion and corrections, money, cost and lineage,
the write gate, a changeset's confirm, and a migration. Other feature work in M1's
slices rides on the automatic reviews, and gets a briefed round only when the Codex
connector's second pass also finds something (below). `orchestration.md` → "A ready
issue" holds the list, and the fuller one that decides for work outside M1's slices.

### Which reviewer

**Every PR gets the automatic GitHub reviews. A PR whose issue carries
`briefed-review` gets a briefed round as well.**

- **The automatic reviews** read the diff. Neither runs this repository's suites, so a
  clean pass isn't a measured GO.
  - **What they are for:** a cheap first pass that catches a defect local to the
    diff. On a PR that owes no briefed round, the Codex connector is also the one read
    from outside the author's model family.
  - **What they are not:** a gate on a briefed step, a sign that anything is complete,
    or a diagnosis. A pass names a defect and never a cause.
  - **The Codex connector gets two passes on a PR, and no more** (the owner's rule,
    2026-11-21): the one when the PR opens, and one re-review, asked for with a PR
    comment, `@codex review`, optionally followed by what to look at. Spend the second
    on the fix for the first pass's findings, or, when the first was clean, on the
    final head.
  - **Two knockbacks in a row end it.** When the second pass has a finding too, stop
    asking. The PR gets a briefed round. If its issue doesn't carry `briefed-review`,
    the orchestrator adds the label and says so in its report.
  - **After the two passes,** a head that moves gets its outside read from a briefed
    round on the new commits, or from the orchestrator's own check when those commits
    carry no hand-written code (`orchestration.md` → "Briefed rounds", step 3).
  - **Greptile** reviews a PR's first push on its own, and that pass is a bonus:
    answer what it finds, and don't wait on or ask for another. Re-runs are the
    owner's to trigger, and the plan caps them each month.
  - Both are enabled on this repository (2026-11-21).
- **A briefed round** is the review this repository relies on: Codex, GPT-6.1 Sol on
  high, or Claude Opus 5.6 on high for a PR GPT-6.3 Astra wrote, started through T3
  Code (below). Browser and Docker legs run there, so the
  route doesn't depend on the kind of change. When you're unsure whether a PR owes
  one, run one.
  - **Outside T3 Code,** the owner pastes the same one line into the Codex app.
  - The Claude Code plugin's task route is for a round with no browser or Docker leg,
    when neither of those is available (`review-brief.md` → its footer).
- **Which model holds which seat** is `orchestration.md` → "Roster". Each reviewer's
  measured record on this repository is kept here: its rounds, what they found that
  nothing else had, and where its remedies needed measuring.
  - **GPT-6.1 Sol, high (briefed rounds), 2026-11-21:**
    - PR #7 (starter template), round 1: GO with six P3s. It reran every suite, the
      packaged stack and the OIDC grant. Found by nothing else: a grant-ending audit
      row that lost its tenant, and the breadth of a redaction fix the Codex connector
      had already passed. Its own first full run failed on a Host setting it had
      changed, and it said so and discarded the run.
    - PR #6 (schema design), round 1: NO-GO with two P2s and four P3s. Found by
      nothing else: a CHECK that passes on SQL UNKNOWN across eleven dated facts, which
      64 author probes and the orchestrator's re-run had both passed, and service
      invariants that corrections could break. It rebuilt two worked examples from the
      brief before reading the author's.
    - PR #239 (#217), two rounds, each GO: one P3, then nothing. It built both images and
      compared them. Found by nothing else: a checked-in starter that bypassed the new
      launcher, against the PR's claim that none did, and two mutants no test killed. Its
      remedy worked as written.
    - PR #242 (#240), two rounds, each GO: two P3s, then one. Found by nothing else: two
      mutants no test killed, and a rule 20 sentence that claimed too much. The sentence
      written to fix it claimed too much again: it gave exact outcomes for an unavailable
      stream, and two of them were wrong. Deleting the examples was the fix.
    - PR #243 (#216), one round, GO with two P3s, filed as #244: a mutant that answers every
      startup `ValueError` as a bad worker count survived all 33 new tests, and a rule 20
      sentence said more than the code does.
    - PR #245 (#129, written by Gemini 4 Neon), two rounds, each GO: two P3s, then nothing.
      Found by nothing else: refusals that asked for what the value already was (`0.0.0.0`
      was told to be an IPv4 address), and two decisions about a URL's shape that no test
      held.
    - PR #246 (#132, written by Gemini 4 Neon), two rounds, each GO with one P3. It made the
      TLS connections the author had not, against a Postgres of its own. Found by nothing
      else: a guard that keeps tests off the configured database, held by no test; then that
      the tests written for it fail falsely when that database's name is unusual (#248).
    - PR #285 (#264, the Devices screens), two rounds, 2026-12-29: NO-GO on one P2 with
      two P3s, then GO with three P3s. Found by nothing else: a tag settings control
      that was edited and put back, then re-sent after another writer had moved it. The
      fix redefined the form's draft, and round 2 found two smaller orderings in the same
      draft and said they were one gap, wanting one model of the form's transitions
      and not another patch. It replayed round 1's findings against a running API,
      re-measured both negative controls, killed 12 mutants of its own and drove the
      screens in a browser. It did not see the later merge with `main`.
  - **Claude Opus 5.5, high (the implementer's rule-by-rule check of a design),
    2026-11-21:** PR #6, at `1dc04d2`: two P2s and eleven P3s, none declined by the
    author. It tested rows in a database of its own.
  - **Claude Opus 5.6, high,** has held both Opus seats since 2026-12-29 and has no
    briefed round on record yet. Add its first here.
  - **Claude Opus 5.5, high (briefed rounds on GPT-6.3 Astra's PRs), 2026-12-14:**
    - PR #233 (#177), round 1: GO with three P3s. It ran the negative control, the
      race tests five times over and two mutants of its own, both of which survived
      and became #234. It missed the harness's counts row, left at 1411.
    - PR #236 (#235), four rounds, each GO: four P3s, then one P3 and two nits, then
      one P3 and a nit, then two nits. It ran the command as a process against real
      refusals, real constraint errors and real signals. Found by nothing else: a
      server's refusal at connect read as a bug, and a second ^C inside the renderer
      printing the failure's message. Two of its remedies needed measuring, and the
      author's measurement showed each incomplete (a binding flag that cannot prove a
      commit; a suppressed context that leaves an explicit cause printed). A single ^C
      while the session closed after a failure printed the stored row from the PR's
      first head on; three rounds passed it, and round 4 found it only after the
      author's wider guard had closed it.
    - PR #238 (#237), round 1: GO with two P3s and four nits. It forced real server
      errors with triggers and constraints, with no Python patch, and terminated
      backends just before COMMIT. Found by nothing else: an acceptance line the author had reported
      as met and was not (a password byte and a stored character printed by an encoding
      error), and a committed rebind that reported nothing.
    - PR #280 (#278, receipt repairs), round 1, 2026-12-28: GO with four P3s, all lines
      on the backlog issue.
  - **The Codex connector, 2026-11-21:** on code with tests it converged: three
    passes on PR #7 and four on PR #12, the last clean each time. On PR #6, a design,
    it made eleven passes and found something in seven, each in the place the last fix
    had touched, and never named the cause. That record is why it now gets two passes
    (`lessons.md` → "A design chased through the automatic review").

### Starting a round

The orchestrator starts a round, or the authoring agent in a session that has no
orchestrator:

1. Write the brief from `review-brief.md`, and save it as
   `.dev/<issue>/review-brief-<round>.md` in the main checkout.
2. Call `delegate_task` with `target` provider `codex`, model `gpt-6.1-sol`, option
   `reasoningEffort: high` (T3 Code's default for Sol is lower, so set it), `role:
   review` and `isolation: worktree`. For a PR GPT-6.3 Astra wrote, the target is
   provider `claudeAgent`, model `claude-opus-5-6`, option `effort: high`. The task is the one line, *"Follow the review
   brief at `<absolute path>`"*. The file stays in the main checkout, and the worktree
   reads it by that path. A round the reviewer's safety filter refused is run again on
   another target, without asking: `.agents/orchestration.md` → "When a model
   refuses".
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
   at `<sha>`, a line on the backlog issue, filed as #N, or declined with the reason. When a finding is right about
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
   GO and each P3 becomes a line on the rolling backlog issue (`AGENTS.md` → Workflow,
   "Hardening is a backlog"), with the PR and the round it came from. Whether a
   justification holds is the owner's call, not the author's, and a P3 the author can
   fix cheaply can still be fixed before the merge, which moves the head and repeats
   the round.
8. **Record the siblings a review turns up** as lines on the backlog issue too. One
   that loses or misstates recorded data is proposed to the owner as an issue of its
   own. Don't fold a sibling in unless it shares the root cause and the branch says so.
9. **Update the coverage record** in the PR body: what this round checked and at
   which head, what it opened, and what stays explicitly untested. The next reviewer
   reads it before the reply.
10. **After the merge, check the state of every issue the PR names,** including the
    ones meant to stay open (`AGENTS.md` → Git conventions, on closing verbs).

`gh pr merge` works from an agent session. When asked, try it once, and if it's
refused, hand over the command rather than routing around it through the API.

---

## The release gate

#2 copied the pieces: `release-candidate.yml` builds both architectures once and runs
CI against the recorded digests; `release-promote.yml` accepts only a successful
candidate and an existing tag at that commit, copies the image manifests, attaches
the tested bundle (`backend/release_artifacts.py`: `docker-compose.yml` with pinned
digests, `env.example`, `release.json`, `SHA256SUMS`) to a **draft** release, and
verifies what a user would download; nothing is published automatically. The
deployment gate (`backend/deployment_gate.py`, the host kit in
`.agents/deployment-gate/`, the reference front end in `deploy/caddy/`) runs the
candidate behind TLS on a disposable host, in local and OIDC mode, through the
backup and restore phases. The first alpha is the gate's first run, and the runbook
goes into `releases.md` then (`README.md` → "Add these when first needed").

Three rules hold from the first release:

- **Every tag, release and registry write needs the owner's explicit word,** each
  time.
- **Release notes lead with what alters data someone already has,** and a migration
  that has to guess is disclosed as one, with what a downgrade loses.
- **A restore is part of the gate.** The backup that covers the database and the
  attachments is restored, by the documented commands, before the release ships
  (brief → *Deployment and operations*).
