# AGENTS.md — Serialbox

Guidance for AI coding agents (Claude Code, Codex, …) and the humans working
alongside them. `CLAUDE.md` is a symlink to this file.

**Serialbox** is a self-hosted inventory for personal and household technology: the
things a homelabber owns or looks after for other people, the systems they assemble
from them, and what happens to those things over time. An item keeps its identity
(serial, acquisition, coverage, history) wherever it goes. A system is an item with
a name, a role and things installed in or used with it, never a second record.
Coverage, failures and claims stay with the physical item they concern. One service
layer serves the web UI, a REST API and an MCP server. Postgres stores the data, and
the whole thing ships as Docker images run with Compose. MIT licensed.

**M1a is built, and #267 releases it as the first alpha, v0.1.0-alpha.** Milestone M0 created the
codebase: sign-in, tokens, the MCP endpoint, settings, every table in `docs/schema.md`,
the packaged stack and CI. M0 is closed (2026-12-27). Reference records (#258),
items with asset tags (#259), containment (#260), acquisitions (#261) and
lists and search (#262) have a REST API. MCP reads items, search results,
installation trees and acquisitions (#266).
The browser has the acquisition screens (#265) and the Devices lists, search, and
item and system pages (#264).
M1 builds the inventory in four slices (`docs/m1.md`), and the first slice, M1a, is the first alpha.
The repository is public, and has no release until the owner publishes that one.

## The brief and what binds

`docs/brief.md` is the project brief: revision 12, frozen on 2026-11-21. Read it
whole before your first issue here. It is the source of truth for what Serialbox is
and why each decision was made, and the rules below cite it by section heading
(brief → *Heading*).

- **The brief is the agreed concept, not a specification.** It settles what to build
  and why. It leaves open decisions to the specs, which settle them.
- **Milestone specs are the contract for unshipped work.** They live in `docs/`,
  starting with `docs/schema.md` (M0). An issue cites the spec sections it builds.
  `docs/m1.md` says which slice of M1 builds what, and in what order.
- **`docs/design.md` is the UI direction, not a specification.** A screen follows it
  unless building shows a better way, and then the PR changes it in the same diff and
  lists the change under Deliberate calls. It never overrides the brief or a spec. Its
  "Where the design and the model differ" list is open questions, not decisions: the
  issue that builds a screen settles the ones it touches.
- **When building proves the brief wrong, the PR that finds out changes it.** The
  same diff edits `docs/brief.md` and lists the change under **Deliberate calls**,
  for the owner to approve at merge. A spec proved wrong is handled the same way.
  The brief is never edited outside such a PR, never quietly, and never to match
  code that drifted from it.
- **A disagreement between the code and the brief or a spec is a defect in one of
  them.** A PR says which and fixes that one. It is never settled by bending the other
  to fit without saying so.

## Workflow

- **Session start:** read the newest entry in `HANDOFF.md`. It holds live state:
  what is merged, in flight, broken, or waiting on the owner. It keeps the five
  newest entries. The rest are archived under `.agents/handoff/`: grep those, don't
  read them (the recipe is in `HANDOFF.md`'s header).
- **One issue, one branch, one PR.** Branch `<issue>-<slug>` from `main`. The PR
  closes the issue. The same diff carries the tests, any brief or spec change the
  work forced (listed under Deliberate calls), and the line in this file for any
  rule it adds or changes.
- **Green before the PR opens:** run the commands CI runs, locally (Commands, below).
- **The PR body is the record.** It opens with the attribution line (Git
  conventions) and the head sha, then **What**, **Deliberate calls**, **Tests** and
  **Coverage record**. `.agents/review-brief.md` holds the shape. Read it before
  opening a PR.
- **Every PR gets the automatic reviews.** The Codex connector and Greptile comment
  when a PR opens. Fix each finding, or reply on its thread with the reason it
  stands. The Codex connector gets one re-review, asked for with `@codex review`
  after the fix, and no third. A second pass that also finds something turns the PR
  over to a briefed round (`.agents/testing-and-review.md` → "Which reviewer").
- **A PR whose issue carries `briefed-review` also gets a briefed round.** The
  reviewer comes from outside the author's model family, and the verdict must be GO
  at the PR's current head. `.agents/testing-and-review.md` → "External review" is
  the procedure, and `.agents/review-brief.md` is the brief.
- **A change a user of the release would notice** adds its entry to
  `.agents/next-release.md` in the same PR. The README's user-facing sections and
  `docs/backups.md` describe a release, never `main` between releases, so they change
  in the PR that prepares the release shipping the change (`.agents/releases.md`
  step 3), not in the change's own PR.
- **The owner merges.** An agent never merges on its own judgement.
- **Session end:** add a `HANDOFF.md` entry using the template in its header, then
  rotate. A session working in a worktree for an orchestrator ends its final message
  with its entry instead, and the orchestrator commits it.
- **Hardening is a backlog, not a gate** (the owner, 2026-12-27). The earliest
  unfinished slice of M1 comes before any issue in the Hardening milestone. A finding
  that does not block its PR (a P3, a sibling, a test gap) is a line on the rolling
  backlog issue (#257), not an issue and a review round of its own. Rule 20 is held for every
  path a feature adds. A new spelling of an input a path already refuses, or a limit
  the rule already names, goes to the backlog. An issue comes out of Hardening when it
  bites in use or blocks a slice.
- **Orchestrating** (handing issues to worker sessions and checking their results):
  read `.agents/orchestration.md` first. It holds the loop, the roster, the worker
  brief, and where to stop for the owner.
- **`.agents/testing-and-review.md`** is the procedure: suites, how to write a
  regression test, CI, which reviewer for what, how to answer a review, the release
  gate. Read it before writing a regression test, before opening a PR for review,
  when responding to a review, and before cutting a release.
- **`.agents/lessons.md`** holds the case histories behind the rules, append-only.

## Rules (do not violate)

Rules 1 to 15 are the brief's invariants, numbered as the brief numbers them (brief →
*Rules the model must keep*). Rules 16 to 23 carry over the architecture the sibling
projects already paid for (brief → *Architecture carried over*). Each rule names the
**class of defect it exists to prevent**. A defect is named against a rule ("a rule 8
defect"), and the whole class is swept before the instance is fixed (the next
section). How the schema holds each rule (by constraint, index or service check) is
`docs/schema.md`'s to say, once it exists. That document maps every rule here to its
mechanism.

1. **Containment is a tree.** A part has at most one open installation, into a
   complete device, an assembly, an expansion or another part, to any depth, and
   installation never forms a loop. Only a part is installed: a device and an assembly
   are roots, an accessory is only ever *used with* systems and has nothing installed
   in it, and an expansion is attached, never installed. Slots are optional at every
   level. *Used with* is a typed link, not containment, and may point at several
   systems. For installation writes, use `services.containment`. Walk the
   current tree through `services.tree` and check the returned cycle marker
   in both directions. Check a proposed stay for a loop over its whole
   certain span, including both sides of a corrected move. Slots are the
   parent item's own copies (#260).
   (brief → *Rules*, 1; *Core concepts*; *Relationships and history*.)
   *Prevents:* an item counted in two systems; a cost roll-up or a "what's in ATLAS?"
   walk that never ends or returns a part twice; a system inside another system; a
   monitor that is part of a PC.
2. **Moves are atomic.** Install, remove, move, move contents, replace, harvest,
   split a kit while installed, and attach or re-attach an expansion each close one
   state and open the next in a single transaction, or nothing happens.
   One move event closes the old installation and opens the next. Amending its
   date checks both stays and records the correction on the event. Pass the
   current root to `Operation.event` at entry. A backdated action or a date
   correction leaves recorded systems alone (#260, #279). (brief →
   *Rules*, 2; *Relationships and history*.)
   *Prevents:* an item with no installation and no place halfway through a move; two
   open installations after a failure; a half-applied *move contents*.
3. **Condition, placement and claim progress are independent.** Lifecycle stage
   is a fourth. A drive can be *failed*, *installed in pve02* and *awaiting an RMA*
   at once, and none of these share a status field. (brief → *Rules*, 3; *Ownership,
   support and lifecycle*.)
   *Prevents:* recording one fact by overwriting another; "archived" meaning five
   things.
4. **History is fact.** An item, product, supplier or acquisition that history
   references can be retired or corrected, never deleted. A correction is recorded as
   a correction, never as an event. A draft changeset isn't history yet: until it's
   confirmed, it and everything in it can be discarded completely. Filling in an
   unknown identity fact is an ordinary audited update. Changing or clearing a
   recorded identity fact uses `audit_log.amended` with both images (#258).
   Apply the same rule to each acquisition, line and share separately. A first
   entry needs no reason. Changing or clearing a known fact does (#261).
   Correct a share's item on the same row. Adding a missing line and its
   shares is an audited creation (#278).
   (brief → *Rules*, 4; *Data entry through MCP*.)
   A verification date can advance. Taking one back needs a correction to the
   event, never a plain edit to the date (#259). It never advances past the
   server's UTC date plus one day (#273).
   *Prevents:* a delete that orphans history; a correction that reads as something
   that happened to the hardware.
5. **Every event has two dates:** when it happened (`occurred_at`: exact,
   approximate or unknown) and when it was recorded. Backdating is a normal
   operation, not an edit. Read event dates through `operations.Dates.take`,
   including amendments to an installation. An exact day or a range's later
   end may be at most one day ahead of the server's UTC date, the same limit
   as verification (`operations.latest_event_day`, #277). (brief → *Rules*, 5.)
   *Prevents:* a backdated event losing when it was entered; invented precision for
   "late 2025".
6. **Unknown is not zero.** An unknown cost isn't 0, unknown coverage isn't
   expired coverage, and missing telemetry isn't healthy telemetry. (brief →
   *Rules*, 6.)
   An unknown initial condition writes no observation (#259).
   *Prevents:* a default that turns "nobody recorded it" into a fact: a total that
   looks complete, an expiry badge on coverage nobody entered.
7. **Money is stored once, as entered.** Amounts are integer minor units with an
   ISO 4217 currency code, never floats. A converted figure is a snapshot taken at
   entry and never recalculated. An amount is rendered in the currency stored with it,
   never in the current reference currency. (brief → *Rules*, 7; *Cost*.)
   Use `services.money` for decimal entry and display. A line or share takes
   its receipt currency into each audit and correction image. Correcting that
   currency requires re-entering known figures and clears omitted snapshots (#261).
   *Prevents:* float rounding; a settings change or a new rate that silently
   reinterprets historical money.
8. **Nothing is counted twice.** *Inventory spending* sums acquisitions directly, and
   a no-charge warranty replacement is 0 there. *Current system hardware cost* sums
   the attributed cost of what is installed now, following *replacement for* lineage
   back to the paid acquisition, however deep. The two totals never share a
   calculation. Allocations divide a total and never add to it. An attached
   expansion is its own subtotal, *used with* equipment sits outside every system
   total, and bought coverage counts in historical spending only. A system has one
   cost, its own hardware. One second figure may be shown under it, the system with
   its attached expansions and the accessories used with it: it is labelled as that
   and shows what it is made of (rule 9), is never given as the system's cost, and is
   never summed across systems, because a shared accessory is in the second figure of
   every system it is used with. (brief → *Rules*, 8; *Cost*.)
   *Prevents:* pve02's cost falling when a failed drive is replaced under warranty; a
   dock counted in two systems; a bundle's allocations summing past its receipt; a
   shared monitor counted once for each system in a figure that adds systems together.
9. **Derived values show their basis.** A coverage expiry calculated from a
   duration says so. A specification derived from installed parts names the parts. A
   total says what it couldn't include (an unknown allocation, an amount it couldn't
   convert). (brief → *Rules*, 9; *Worked example: the network spreadsheet*.)
   *Prevents:* a number that silently omits something, like the spreadsheet total
   whose SUM range skipped a row.
10. **Archived is hidden, never gone.** Retired and disposed items leave the
    default lists and the attention view. They stay one toggle away in search, in
    history and in exports, their links (to systems, acquisitions and owners) stay
    intact, and an archived result says why it is archived. (brief → *Rules*, 10;
    *Everyday experience*.)
    *Prevents:* a search for a machine you sold finding nothing; a disposal that
    breaks the links its history depends on.
11. **Visibility is decided in one place.** Every read (lists, search, system and
    item pages, exports, MCP, notifications, digests) goes through one service-layer
    visibility rule, given the requesting principal and its tenant. The rule applies to
    every related record a response includes, not only the one asked for: a link to a
    record the principal can't see is masked. Users never see costs, acquisitions,
    receipts or evidence, even with read-all access. Sensitive fields need the
    sensitive scope. Token scopes narrow a principal and never widen it. Start each
    inventory query with `visibility.visible(principal, Model)` (#258). Use
    `costs.own_by_item` for item detail and pages so the same decision masks
    the entire cost, including receipt links (#262). (brief →
    *Rules*, 11; *Users and permissions*.)
    *Prevents:* a path that filters on its own and drifts; an export, digest or MCP
    answer that shows what the browser hides; a record leaking through a link.
12. **Sections don't mix.** An item belongs to exactly one section. A section's
    lists, attention view and search default to that section. Moving an item between
    sections is rare and is a recorded event, and a change of role never needs one.
    (brief → *Rules*, 12; *Infrastructure inventory*.)
    *Prevents:* a switch in the laptop list; a role change implemented as a section
    move.
13. **One thing, one record.** A physical device appears exactly once in lists,
    search, the API and MCP. No system record ever shadows the device it describes.
    An assembly is its own record, and its case is a part installed in it. Parts always
    install into a record. (brief → *Rules*, 13; *Core concepts*.)
    *Prevents:* a PC represented by its case; a device listed twice, once as itself
    and once as a system.
14. **Every record knows where it came from.** An item, product, place, person or
    acquisition can carry any number of external references, each a (source,
    external ID) pair that is unique within a tenant and points at exactly one record.
    Re-running an import updates or skips a record, never duplicates it. Matching on
    serial or MAC is a fallback for records with no reference yet, and a match
    confirmed that way is saved as a reference. (brief → *Rules*, 14; *Homelab
    integrations*.)
    *Prevents:* a re-run import duplicating records; two records claiming one RMM
    endpoint.
15. **Every record belongs to a tenant.** Every tenant-owned table carries a tenant
    key from the first migration. Uniqueness rules include it, foreign keys between
    tenant-owned tables include it, and the visibility rule (rule 11) is where it's
    enforced. Nothing in the UI, API or MCP exposes it. No code outside the service
    layer assumes there is only one tenant or only one administrator. Scheduled work
    loops over tenants. A reference ("LAB00019") resolves within the caller's tenant.
    (brief → *Rules*, 15; *Tenancy readiness*.)
    *Prevents:* `owner_id = 1`, a "get the administrator" helper, an unscoped unique
    index, a job that runs once instead of once per tenant. The brief names each of
    these as a rule 15 defect.

16. **All business logic lives in one service layer.** REST, MCP and the CSV
    importer are thin callers. The importer is a third writer: every guard REST
    and MCP hold, it holds too. Changeset preview and confirm replay their manifest
    through the same service functions, so there is no second validation path. Each
    rule gets one mutation path. Where a writer can't share it, the writers share the
    predicate, and one test matrix holds every writer to it. A count of days means one
    number to `AUDIT_RETENTION_DAYS` and to `prune-audit --older-than-days`: ASCII digits,
    leading zeros counted as written, between optional ASCII whitespace, read by one
    grammar and judged by one predicate (`config.days_written`, `counts_back_from_now`;
    #201, #211). (brief → *Architecture
    carried over*; *Data entry through MCP*.)
    *Prevents:* a guard that one writer holds and another lacks; a preview that
    passes what confirm refuses.
17. **Every write is audit-logged with its source.** One audit log, from the first
    write: who wrote, through what (`ui`, `api`, `mcp` or `import`, or `host` for a
    command run on the host, which has no principal: #58), and for records a
    confirmed changeset created, the changeset. The audit log records who changed a
    record. Domain events record what happened to the hardware. They are separate
    tables, and neither stands in for the other. Call `audit_log.record` once for all
    tenant rows in an operation (#258). For item writes, start one `Operation` before
    the first deciding read, write events through its `event` method, and call its
    `record` once before the caller commits (#259). A write path with no audit row is a
    defect. Where a write is recorded depends on what it writes, permanently: a write
    to a tenant-owned record is in the audit log (`audit_log`, which revision 001
    creates), and a write to a sign-in table or to instance settings (claims,
    sign-ins, tokens, instance settings) is in the security-event log, `security_event`
    (built by the starter template as `audit_event`, renamed by revision 001 (#4)). A
    deliberate exception is declared in this rule, by name, with its reason.
    Declared (#2): protocol bookkeeping no person decides, which records no row of
    its own — the in-flight OIDC login transactions (`oidc_login`; on a first claim
    the row also carries the chosen reference currency to the callback, whose write
    to `tenant_settings` is the audited one: #58), the MCP OAuth
    proxy's state store (client registrations, consent transactions, authorization
    codes, token mappings: registration is anonymous by protocol, so a row per
    registration would let anyone fill the table; the grants issued and ended are
    audited. A purge takes the client's fingerprint from the readable record, even
    the fingerprint of an empty client id, and takes the tenant it names. A named
    tenant that does not exist means `tenant=unknown`, with the same client and no
    second choice (#177). Only when the record cannot be read does the purge take
    the client from the attribution stored beside it, and only then or when the
    record names no tenant does it take the tenant from there. That attribution
    (#124) is usable only as a pair of the shape written, a tenant id and a client
    fingerprint, that Python can parse (#142) and whose tenant exists (#143). It
    is believed as written, even if rewritten to name another tenant or client.
    Nothing binds it to the grant. An ending without a tenant says `tenant=unknown`
    and one without a client omits it. A client's revocation or a use or refresh
    under another issuer that ends an unreadable grant takes the presented token's
    client and the tenant a purge would take (#169). One resolver (#177) checks
    each chosen tenant and holds it with `FOR KEY SHARE` through the event's insert),
    and the `last_used_at` touches on sessions and tokens. Also declared
    (#2, and #3 for the two rows revision 001 adds): the schema's own seed rows — the
    default tenant, the instance-settings singleton, the default tenant's settings row
    and its Devices section, which a migration inserts. No principal writes them, they
    are written before any request can be made, and they are the same on every
    instance. The settings row names no reference currency (#58): the first claim
    writes the one somebody chose, and that write is in the audit log like any other.
    A data migration that changes or derives existing records is not covered
    by this exception. Also declared (#38): revision 002's four `asset_tags_…` columns
    on `tenant_settings`, which take their column default on rows that already exist,
    the same on every instance. No other column. An exception for a write that a later
    PR adds is declared here by that PR, and not before. (brief → *Architecture carried over*.)
    *Prevents:* an agent's write that nobody can review afterwards.
18. **Read-decide-write operations take the write gate first.** An operation that
    decides from the current state of several rows (install, remove, move, move
    contents, replace, harvest, split, attach, confirming a changeset, allocating or
    reserving a tag) takes the write gate *before it reads the state it decides
    from*, not just before it writes. Plain reads never take it. An export reads one
    consistent snapshot, fixed at its first statement. Never put that snapshot on a
    helper a write path also calls. (brief → *Architecture carried over*.)
    *Prevents:* two writers that each saw one open installation and each opened
    another; 500s and silent loss under concurrent UI, API and MCP writes; an export
    whose files contradict each other.
19. **Enums are text with a CHECK constraint,** never native Postgres enums.
    Changing a vocabulary is a migration that changes a constraint. (brief →
    *Architecture carried over*.)
    *Prevents:* a vocabulary that can't change inside a transaction; a value the
    database accepts and the code doesn't know.
20. **Services raise domain errors, never HTTP exceptions.** The REST handler and
    MCP's tool-error conversion translate them. A refusal names the field and the rule,
    never a value the caller sent, and never a credential or a secret value from
    anywhere else. **Where the text ends up decides what it may hold:** what goes back
    only to the caller who sent it may name the caller's own keys; what the server keeps
    (a log record, a table) holds only text the server owns. **Each part of a refusal is
    the server's because of how it was made, never because of the name it travels
    under** (`app/refusals.py`):
    - **its words and parameters** are pydantic's template for its own error type,
      rendered from the parameters it keeps, or a registered rule's (`RULES`), or a fixed
      sentence. A parameter is kept only when it is one of the server's public
      declarations, fixed before the first request (#67): what each route's inputs, each
      tool's arguments, each request model and the JSON-RPC envelope state, copied when
      the app is built into a read-only snapshot that nothing added or changed later
      joins, and each registered rule's own registered values. It is shown as the
      snapshot's constant, never as the object the error carried. A tool is held by the
      function it was made from (#144): a call's refusal, and the record kept beside it,
      show only what the snapshot holds for the tool the call runs, so a tool registered
      later under a declared tool's name, and a call that names a version, are trusted
      for nothing, and no call shows another tool's constant. Any other is withheld,
      in the response and in every kept record alike, and the request is never searched.
      Every validator a request model, a REST parameter or a tool argument runs, at any
      depth, is a registered rule (`VALIDATORS`); a schema or an error context built
      from a request is never trusted. A tool body builds only a request model the
      snapshot holds (`_build` refuses any other class with a fixed sentence), and a
      choice that depends on data is checked in the service, with a registered sentence.
      A service never formats a submitted value into a `DomainError`;
    - **its type** is pydantic's own or a registered rule's, and the fixed label
      `unregistered` otherwise: whoever raised an error chose its type;
    - **its field path** (`detail[].loc`, `params.errors[].field`, an MCP refusal's
      path) names the caller's keys in the response only. Anything the server keeps
      spells a path with the schema's names, indices and a fixed marker;
    - **the MCP transport's JSON-RPC errors** keep their code and envelope, carry a
      message the server registered and no `data` but what it rebuilds from its own
      constants (`app/mcp_transport.py`). It reads them in these framings, as a client
      does: a whole body under any content type, a leading byte-order mark included;
      and an event stream's events, ended by LF, CRLF or CR and cut across chunks
      anywhere, with their `data:` lines joined and one byte-order mark at the stream's
      start read past. An event-stream line whose field the format does not define is
      not sent on, and an event stream leaves without the headers that describe its
      bytes. A body under any `content-encoding` but identity is not read and not sent:
      it is answered with the code's own sentence. A tool body's unexpected exception
      is masked;
    - **the MCP OAuth proxy's state store** answers a row this instance cannot read (one
      Python cannot parse, one that is not an object, one whose envelope opens to something
      not of its record's shape) as no record, on every read and for every collection, so
      each route answers in the protocol's terms and never 500. Its one log record names
      the collection and nothing of the value: each adapter goes on raising, as the SDK
      built it, and the proxy reads the refusal, so `key_value`, which logs a refusal it is
      told not to raise with the decrypted value in pydantic's error, writes nothing (#169);
    - **the MCP libraries' log records** keep their words only when registered, with a
      policy for each argument; any other keeps its code location, and an exception
      its frames and type, never its message (`app/log_hygiene.py`);
    - **`security_event.target`** is the route template the request matched, `unrouted`,
      or a host-side operation's name, never a path as it was sent;
    - **a request's method**, wherever a kept record names it (an ingress refusal's
      `security_event.detail`, uvicorn's access record, nginx's access line), is a verb
      the server declares, in the server's spelling (`DECLARED_METHODS` in
      `app/auth/registry.py`, which renders nginx's map), or the fixed word
      `undeclared`, never the text sent (#65).

    The CSV importer and changeset preview and confirm (M1) render their refusals
    through the same policy, and their logs and audit rows are kept records under this
    rule. Declared exceptions, each no wider than the protocol or the operator needs:
    - **the access log** keeps the request's path and never its query: it is the
      operator's log, and every proxy in front of the instance keeps the same path. The
      exception is the path's alone: the line's method is a kept record's, as above;
    - **the MCP OAuth routes** answer in the protocol's error bodies, which name back
      what the protocol defines as public: a `client_id`, a `redirect_uri`, a requested
      `scope`, a client's registered `grant_types`, the `state` an authorization
      request carried, and the provider's `error` and `error_description` relayed from
      the callback. "Public" is the protocol's classification, not a claim that the
      text is safe. Never a credential parameter;
    - **a JSON-RPC response's `id`** is the request's, as the protocol has it.

    **The process's other loggers** (swept by #64, held by #69 in `app/log_hygiene.py`).
    The app's own (`serialbox.*`) and FastAPI's write server sentences, counts, claim
    names and configured URLs. `uvicorn.error` writes fixed sentences. Under the shipped
    command (uvicorn's command line through `app.launch`, which takes no option from the
    environment: below), two kinds of its records are made from an
    exception's text rather than handed the exception, and each is one of the server's
    sentences with the exception's frames and type (#98): a lifespan's failure at startup or shutdown
    (Starlette sends the whole traceback as text, and it is written from the exception
    being handled when the text is exactly that exception's traceback; any other text
    keeps its code location only), and an exception written as a record's message (a
    bind that fails), which names its code location. `httpx` and
    `httpx2` write an outgoing request's method as a declared verb, its status with the
    status's standard phrase, its protocol version, and its URL only when the server
    named it: the configured issuer's discovery document and the endpoints that
    document names. Any other URL (a CIMD client's document, the key set that document
    names) is `<omitted>`. Any other record of theirs, and every record of their
    transports (`httpcore`, `httpcore2`), keeps only its code location. `asyncio` keeps
    a sentence registered for it and none of the context it appends, and
    `concurrent.futures` its registered sentences with the future withheld. Any other
    record of either keeps its code location. **An exception** on any of these loggers
    (a route's "Exception in ASGI application", a lifespan's failure, a task's, a
    callback's, a service's `log.exception`) keeps its frames and type, never its
    message, in Python's own layout: each link it was raised from or while handling after Python's sentence for a
    cause or a context, and an exception group's members (a task group's failures), each
    with its own chain, at any depth up to Python's bounds; a group's message is withheld
    like any other (#83). authlib (of which only an error class and a token generator
    run), `asyncpg`'s pool, `griffe`, `key_value`, `dotenv`, `watchfiles` and
    OpenTelemetry write nothing of a request,
    and the SDK's `client` logger runs in no server path. SQLAlchemy writes statements
    and their parameters only when its logger is set to INFO, which nothing here does.
    The engine leaves SQLAlchemy's parameter list out of its errors (`hide_parameters`),
    but a driver's own message can still quote a value it could not encode: one reason an
    exception keeps no message.

    **The recovery command's parser** (`app/auth/recovery.py`, #119) refuses a command
    line in the server's sentences, which name a command or an option only as the parser
    declared it. The command's parser and each of its commands' are one subclass of
    argparse's, whose `error` never writes the message argparse built from what was
    typed; each `type=` conversion refuses in a sentence of its own, and abbreviated
    options are off. It is the one argparse entry point an image ships and a document
    tells an operator to run: the others in `backend/` run from a checkout, for CI, the
    release gate or a developer.

    **All five recovery commands** (#235, #237) keep settings and service
    refusals in their own words. One path handles database failures by type.
    At connection setup an OS error, a raw Postgres error, an asyncpg client
    configuration error or a wrapped disconnect points to the database and its
    settings. Only data or constraint errors advise checking stored sign-in
    state (security events for `prune-audit`). An unexpected failure writes a
    fixed sentence to standard error followed by the exception's frames and
    type, chains and groups included as above. If rendering raises an
    `Exception`, the sentence stands alone. These failures exit 1. None prints
    a driver's message, arguments or notes, a stored row or a typed value.
    A stop anywhere in the command, including session close and refusal
    handling, keeps its own exit behaviour without printing the failure as
    context or cause. Python prints a `KeyboardInterrupt`'s own traceback.
    A `SystemExit` writes only what its exit code calls for.

    A later disconnect never says whether a write committed. The read-only
    `list-principals` can be retried once the database is reachable. Before
    retrying a write, check its record in `security_event`. For `reset-password`
    and `revoke-sessions` it is `auth.recovery_run` with the command's target.
    Check the intended principal with `list-principals` for a reset. A second
    revocation signs out new sessions too. For `prune-audit`, check
    `auth.audit_pruned` with target `maintenance prune-audit`. A retry uses a
    later cutoff. For other failures after a confirmed commit, the command
    says the change committed, once, and gives the same checks: a data or
    constraint error opens with it (`revoke-sessions` committed, then
    failed), and an unexpected one says it after its sentence (#240). A
    savepoint released inside the command's transaction is no commit.

    **What the recovery command reads and prints** (#240). `--password-stdin`
    reads its first line as bytes and takes it as UTF-8, as the sign-in form
    sends a password, whatever the locale and the stream's error handler: a
    line that is not UTF-8 is refused in a fixed sentence, exit 1, nothing
    written, and what follows the first line is never decoded. The prompt
    refuses what it cannot read as text, a byte its decoder refuses or one it
    kept as a lone surrogate, in a sentence of its own. Neither names a byte
    or its position. Standard output writes a character its encoding cannot
    hold as a backslash escape, as standard error always does, so a result,
    a stored display name and a committed rebind's report included, is
    printed whole on an ASCII stream. The module's own sentences are ASCII,
    and every refusal, a settings refusal included, goes to standard error,
    which escapes what its encoding cannot hold, so encoding never stops a
    refusal on a standard error that can be written.
    **A known limit, not an exception:** the command cannot deliver what it
    has nowhere to write. A closed or broken standard output loses what the
    command prints, a committed change's report included, and a closed or
    unwritable standard error loses a refusal (#240).

    **The OIDC rebind** after a disconnect directs the operator to
    `list-principals`. Retry with the same arguments if the original binding
    remains. If clear, skip the retry and follow the sign-in mode's next step.
    The binding alone cannot prove a commit. If the service result or session
    close fails after a confirmed commit, the command reports the cleared
    binding and next step. In either case the provider has yet to be asked to
    revoke purged grants. If the provider step itself raises after commit, the
    command reports the local counts and next step, marks the provider count
    unknown, warns on standard error and exits 1.

    **What the api process writes outside the logging module** is held the same way
    (#79, `app/log_hygiene.py`). It is installed with the record factory, by `app.main`
    alone and before it imports anything else (#84). The `migrate` service retains
    the interpreter's own output and recovery handles its failures as above.
    Neither imports `app.main`. An exception nothing caught, in the main thread (`sys.excepthook`) or ending a
    thread (`threading.excepthook`, which names the thread), and one Python ignores
    (`sys.unraisablehook`: a finaliser's, a generator's or an async generator's closed
    without a caller, at exit too, a weak reference's or an `atexit` callback's) is a
    record on `serialbox.process` and keeps its frames and type. So is one that ends a
    process `multiprocessing` started (#175): uvicorn imports the app in one under
    `--reload` and `--workers N`, which the shipped command passes neither of and refuses
    from the environment (`UVICORN_RELOAD`, below), and whose second the launcher refuses
    above one (#216, below), and that process's bootstrap prints what
    ended it with `traceback.print_exc()`, whose call from there, and from nowhere else, is
    the hook's. Each child writes the record the one process writes, the refusal of the
    settings below included, each time it starts: uvicorn's parent restarts a child that
    ends this way (`--workers`, under a direct `uvicorn` alone: below) or waits for a change
    (`--reload`). The object an exception
    was ignored in is named by its type and its code's name, never its repr, and the
    sentence is CPython's only when registered. A warning (`warnings.showwarning`, and
    `logging.captureWarnings`' record) keeps where it was raised and its category, never
    its words. A handler that fails to write a record (`logging.Handler.handleError`)
    names the record's code location and keeps the failure's frames and type, never the
    record's message or arguments. A hook that fails writes one fixed sentence. An exit that
    ends the one process or a child (`SystemExit`) is no uncaught exception as it ends it
    (#215): the interpreter ends the one process with it, and a child's bootstrap handles it
    before the branch that calls `print_exc`, each before any hook. They read the ordinary
    codes alike: one that is text is written as that text, with the status 1, and `None`
    and the integers pinned write nothing, `None` as the status 0 and an integer as its low
    eight bits, as Linux and macOS keep a status (`3` is 3, `-2` is 254, `256` is 0). Two
    codes are known to part them: `2**100`, too large for a status, is 255 in both, and the
    child alone also writes an exception Python ignores, held as above; a code whose `str()`
    raises is a bare line break in the one process and, in a child, an exception nothing
    caught, held as above, with the status 1 in both. No other integer too large for a
    status is pinned, and none is claimed. No library writes with `print` or to a standard stream in a path the
    server runs: the ones that can do so only in command-line entry points and debug helpers the server
    never calls. **A known limit, not an exception:** what the process writes before
    `app.main`'s first statement installs the record factory and the hooks (uvicorn's
    command-line errors, its records that the app could not be loaded, and an import that
    fails while `app.log_hygiene` loads, which imports libraries and no other module of the
    app's; these hold the operator's configuration and no request), what a spawned child
    writes before then, and what its parent, which never imports the app, writes at all
    (uvicorn's own records, #175), what the interpreter or the bootstrap writes of an exit's
    code that is neither an integer nor `None` (its text, for `sys.exit("…")`, #215), which
    no server path raises (the app's own are the
    recovery command's, which the api never imports, and the locked libraries' are in
    command-line paths the server never runs), and what native code
    writes to the stream itself (`faulthandler`, a fatal interpreter error, an extension's
    own output), is not held. An import inside `app.main` that fails is not in it, whether a
    library's settings refusing the operator's environment or one of the app's own modules:
    it is an exception nothing caught, held as above (#84). The one exception nothing caught
    that keeps its words is the refusal of the app's own `Settings`, which `app.main` builds
    before the app and hands the hook (#149): its one record is the server's sentence and
    the refusal's own text, as `migrate` prints it, with pydantic's input hidden, and no
    uncaught-exception record beside it. The hook knows it by that object, never by its type
    or its model, so a `ValidationError` of any other model, or of `Settings` built anywhere
    else, keeps its frames and type and no message. A lifespan's failure is not in it: the
    app is built, and the record factory installed, before the lifespan runs (#98). A
    failure under `--factory`, which the shipped command never passes and refuses from the
    environment (`UVICORN_FACTORY`, below), is also a known limit: importing `app.main`
    builds the app and installs the record factory, after which uvicorn writes the
    factory's failure with the exception's text, unheld (#98).

    **A startup refusal** (`app/config.py`, and the host grammar in `app/hostnames.py`)
    names the setting, its rule and, in a list, the entry's position, and quotes nothing
    of the value: text cannot tell a key pasted onto the wrong line from a typo, and
    `migrate`, the recovery command and the API's own start print a refusal whole (#149,
    above). A setting's text, and each entry of a list, is trimmed of ASCII's six
    whitespace characters and nothing else (`config._ASCII_SPACE`, `split_csv`): any other
    space beside it, or alone, is refused in the setting's own sentence, by the entry's
    position in a list, and never dropped (#211, #221, #227). A parser's or a
    conversion's own message (`urlsplit`'s, `ipaddress`'s, SQLAlchemy's URL parser's, a
    port's, `int()`'s past its digit limit) can say what it could not read, so every
    failure of a conversion a validator makes is translated to the server's sentence
    and never kept or chained (#61). `DATABASE_URL` requires a host, defaults an omitted
    authority port to 5432 so neither the engine nor the MCP OAuth state store falls back
    to `PGHOST` or `PGPORT` (the store also passes the URL's port to `asyncpg.create_pool`,
    since asyncpg's hostlist parser otherwise reads `PGPORT` even when the DSN carries a
    port), and admits only the `ssl` and `target_session_attrs` query parameters, each at
    most once with its declared values (`asyncpg_dsn` rewrites `ssl` to `sslmode`,
    percent-encodes the database path so `#`, `%`, tabs and newlines reach both readers
    alike without dropping the query, and clears an empty database path to `None`),
    refusing any other or malformed parameter by position and quoting nothing; `POSTGRES_DB`
    refuses `?` when assembling the URL (#132). `PUBLIC_BASE_URL`, each `ALLOWED_ORIGINS`
    entry (#110) and `OIDC_ISSUER` (#128, after #61's refusals) are judged as written,
    never as `urlsplit` reads them, which drops a tab, a carriage return and a newline
    anywhere and the controls before the scheme: the scheme as written, and the authority
    by the host grammar. `MCP_OAUTH_ALLOWED_REDIRECT_URIS` is not yet: its patterns are
    read by `urlsplit` and matched by FastMCP's `urlparse`, which drop the same characters
    (#253). An issuer's path holds no ASCII control, which httpx refuses in
    the discovery URL, and the issuer holds no `?` or `#`, not even an empty one, since the
    discovery URL is the issuer as kept with the document's path after it. A file a
    refusal points at is one a release bundle's operator has: `.env`.

    **What uvicorn reads from the environment** (#217, `app/launch.py`). uvicorn's command
    line reads each option it is not given from a variable named `UVICORN_` and the
    option's name, and Compose hands the `api` service the whole `.env`. So the image's
    command is `python -m app.launch`, which refuses every variable whose name begins
    `UVICORN_`, whatever it holds, the empty value included, before uvicorn reads one, and
    otherwise runs uvicorn's command line with its arguments. What these rules say of the
    shipped command's uvicorn options therefore holds in every environment the image
    accepts: they are the ones it passes and uvicorn's defaults. The refusal is a startup refusal's
    shape: the server's heading, a line naming each variable uvicorn declares in the
    declaration's spelling, a count of any other whose name begins `UVICORN_` (that name is
    the operator's text), and `.env` as the remedy; it quotes no value, writes nothing
    else and exits 1. uvicorn's two other variables are overridden by the command's own
    flags: `WEB_CONCURRENCY` by `--workers 1` and `FORWARDED_ALLOW_IPS` by
    `--no-proxy-headers`. **The API runs one worker** (#216): its sign-in failure budget
    (`app/auth/budget.py`) is held in the process's memory, and under uvicorn's supervisor a
    refused start never ends, since the supervisor restarts a child that dies with any
    status but its own startup failure's (3), and a refused import dies with 1. So the
    launcher refuses the start of a supervisor of more than one worker, in a startup
    refusal's shape: the server's heading, the count's source (`--workers`, or
    `WEB_CONCURRENCY`, the environment's or an `--env-file`'s), its remedy, nothing of the
    count, the status 1. It judges the count where uvicorn's `run` has resolved it, in the
    `Config` it builds: after `Config` has set up logging and loaded any `--env-file`
    (uvicorn's line that it is loading one is written first), and before a socket is bound,
    the app imported or a process started, so the start is refused once and the parent
    ends (#244). A `WEB_CONCURRENCY` uvicorn's `int()` cannot read, which `Config` would
    raise with the value in its message, is refused the same way, even where `Config`
    failed first on something else. Any other failure of `Config`'s, an invalid logging
    configuration among them, is uvicorn's and propagates as it would. A count under
    `--reload`, which uvicorn ignores with its own warning, running one serving process
    (the reloader and its child are two processes), is not refused. The image's
    `--workers 1` wins over `WEB_CONCURRENCY`, so its start, refused or not, is as before;
    the development command and the others below, which pass no count, are refused a
    `WEB_CONCURRENCY` above one. The development command, Playwright's,
    the first-claim spec's and the launch configuration's (`.claude/launch.json`) run the
    launcher too. **Known limits, not exceptions:** a direct `uvicorn app.main:app`, which
    no document or configuration of the project runs, reads its options from the
    environment as uvicorn declares, and runs the workers it is given: under `--workers N`
    a refused child is restarted, and writes its record again, for as long as the parent
    runs (#216). The launcher holds uvicorn's options and no other
    variable: `_UVICORN_COMPLETE`, click's shell completion, makes uvicorn's command line
    print a completion script and exit 0 with no server, and Python reads its own
    variables before the launcher runs, so an invalid `PYTHONWARNINGS` is printed by the
    interpreter before the app, as rule 20's limit on what precedes `app.main` says. The
    owner has not asked for either to be refused. `migrate` and the recovery command run
    no uvicorn and read no `UVICORN_` variable.

    **The web image's startup script** (`frontend/nginx/15-serialbox-server-names.envsh`)
    writes a kept record too: what it writes is `docker compose logs web`. It refuses a
    `TRUSTED_PROXIES` entry in the API's sentence, by its position, and judges each
    entry by the API's grammar before it renders it, so nginx, which quotes a value it
    cannot read as an address, never parses one the API would refuse (#111). An IPv6
    network inside IPv4-mapped space is refused by both in a sentence of its own
    (#117). It judges each host entry (`PUBLIC_BASE_URL`'s authority, `WEB_BIND`,
    `ALLOWED_HOSTS`) whole by the API's host grammar too, and renders no `server_name` for one the API refuses and
    writes nothing of it: the API's refusal, by position, is the one the operator reads.
    A coordinated start runs no `web` without a healthy `api`; a `web` started alone, or
    left running while `api` is recreated, still renders nothing of the entry (#110).

    (brief → *Architecture carried over*.)
    *Prevents:* a service that only works behind HTTP; an MCP client getting a 500
    for bad input; a 422 that hands back a password sent in the wrong field, under a
    name no list holds, or inside an object or a list; a parameter trusted for its
    name; a log or a table that keeps a path or a key as a caller spelled it; a thread
    that dies with an imported row's text and prints it to the operator's log.
21. **The import/export shape is declared once.** That declaration *is* the
    Serialbox CSV format: documented, versioned, and the only import path. Export,
    import and the templates all read it. Never hand-write a header or a parser
    anywhere else. An import lands as a draft changeset. Re-importing an archive is a
    no-op. Import never invents items, timestamps or costs. Authentication tables are
    never portable, and secret fields are never in an ordinary export. (brief →
    *Architecture carried over*; *Moving in from another tool*.)
    *Prevents:* a template describing columns the importer refuses; a re-import that
    duplicates; an export that doubles as a credential dump.
22. **Identity never comes from a request header.** The app never trusts identity
    headers such as `Remote-User` from a proxy. A forward-auth proxy or Cloudflare
    Access can sit in front as an outer gate, never as the sign-in. The instance's
    own names and origin come from configuration, never from `Host`, `Origin` or
    `X-Forwarded-*`. A forwarded client address is believed only from a configured
    trusted proxy. The API resolves it itself: uvicorn's own proxy-header middleware is
    off (`--no-proxy-headers`) and it sets no root path, so the app reads the socket's
    peer and the request's own path, and no environment changes either, since the image's
    command refuses every `UVICORN_` variable (#217, rule 20). The API and nginx read one
    chain alike: an IPv4-mapped peer or hop is tested as its IPv4 address, against the IPv4 networks alone, and the client is
    spelled as nginx spells it (#117). A dotted `255.255.255.255`, bare or as an IPv6
    address's last 32 bits, is a hop neither reads, and the walk tests the address it
    parsed, never its own spelling of it (#150). Both cut a chain into hops alike (#185): a
    comma or a space ends a hop, the separators at a line's end are dropped after each cut,
    a line's first character is never one, an empty line is one hop that is no address,
    and each header line is cut on its own, the last first. They read three spellings of a
    hop alike too: one with whitespace of any kind at an edge is no address (#181), a port
    is digits of any length, valued 1 to 65535, as nginx reads a hop's (#182), and seven
    IPv6 groups with a trailing `::`, bare or in brackets, are no address, where a `::`
    standing for one group elsewhere is (#183). The raw peer and the bundled header are
    addresses the socket or nginx already holds and keep the wider trim. **A known limit,
    not an exception:** a tab at the very start of an `X-Forwarded-For` value is removed by
    the server's HTTP parser (httptools and h11 alike) before the API reads it, and nginx
    keeps it, so where the API walks the chain itself the two readers can differ on such a
    value, and the API cannot tell (#185). Under `--http h11`, which the shipped command
    never selects and refuses from the environment (`UVICORN_HTTP`, #217), a tab at the
    very end of the value is removed too, so the API's walk reads a hop nginx does not;
    httptools keeps it, and the two agree (#185). The bundled API keeps the address nginx wrote for either tab, under either parser, since it walks no
    chain nginx resolved (below; measured by #184). **A second known limit, the owner's
    decision (#184):** nginx reads three spellings of a hop the API's own walk refuses, so
    nginx walks on past such a hop, or stops at it, where the walk stops at the trusted
    address before it. They are an octet padded with zeros or left empty, in an IPv4 address
    or an IPv6 address's dotted tail (`0192.0.2.1`, `192.0.2.`, `192..2.1`,
    `::ffff:0192.0.2.1`); a stray colon before an IPv6 address's first group or after its
    last (`:2001:db8::1`, `2001:db8::1:`), though never before a `::` or after a dotted
    tail, which neither reads; and an IPv4 address in brackets (`[192.0.2.1]`,
    `[192.0.2.1]:80`). Neither reader changes. Reading them would copy into the API an
    open-ended list of nginx's spellings, which no proxy writes, and keeping nginx from them
    would need a second copy of the hop grammar in nginx, applied after its real-ip module
    has chosen the client. The walk meets such a hop only behind trusted proxies, one of
    which wrote it or passed it on, and its answer is the conservative one: a trusted
    address, never one the client chose. What the API keeps depends on
    `SERIALBOX_BUNDLED_INGRESS`, which is configuration, not a property of the request. With
    it off (the source-run default) the API walks the chain itself: its sign-in failure
    ladder, MCP quota and `security_event` rows name the trusted address its walk stopped
    at, and nginx, reading the same chain, keys its rate limits and writes its access line
    with the address it read. With it on (the bundled stack), a request the web image's
    nginx forwards carries nginx's address in `X-Serialbox-Client-Address`, which the API
    keeps without walking the chain, so its ladder, quota and rows name the address nginx
    read, as nginx's own key and access line do: there the two sides agree, on nginx's
    reading, and the walk's conservative answer is not the one kept. Where that header is
    absent or empty, as from a Compose-network peer that reaches the API without the web
    image, the API falls back to its own walk; a header that is no address keeps the raw
    peer and walks nothing. A port in any setting means one number to every reader: one to
    five digits as written, leading zeros counted, valued 1 to 65535 (`hostnames.is_port`),
    judged as each reader parses it, in the API and the web image's startup script alike
    (#127). A setting that is a port alone (`WEB_PORT`, `POSTGRES_PORT`) reads it between
    optional ASCII whitespace, the six `config._ASCII_SPACE` names, and refuses any other
    space beside it or alone, as Compose refuses it (#221). (brief → *Homelab
    integrations*.)
    *Prevents:* anything that can reach the container logging in by setting a
    header.
23. **Placeholder domains only**, in code, docs, tests, fixtures, commits, issues
    and PRs: the names RFC 2606 and RFC 6761 reserve (`example.com`, `example.net`,
    `example.org`, `.example`, `.test`, `.invalid`, `.localhost`) and `home.arpa`.
    The one project domain is `serialbox.dev`, the project's own registered domain,
    wherever the project's public site is meant (docs, the README, config examples)
    and nowhere else. A real third-party domain appears only where a working endpoint
    is the point: the package, image and source hosts a build or install command
    fetches from, and a public service's published callback named in configuration
    documentation so an operator can admit it. A link a dependency writes into its
    own error text (pydantic's documentation link under a settings refusal, #149) stays
    as the dependency wrote it, in the record that keeps that text and where a PR quotes
    it as measured output; no file of the project's spells one. Never a person's, a
    household's or a deployment's own domain. (brief → *Architecture carried over*, *Ways of working*;
    *Open decisions*, Name and licence.)
    *Prevents:* a person's or a deployment's own domain, or a home-network detail, in
    a history that is public.

## Fixing a defect: sweep the class first

The rules above define defect *classes*, not single defects. A violation found in one
code path is evidence about every other path under the same rule. So before you fix
the instance in hand, list the rest of the class.

- **Name the rule** the defect violates: a numbered rule above, or a spec section. If
  it violates none, it's a one-off: fix it and move on.
- **List every path that rule governs** before you write the fix: the service layer,
  REST, MCP, the CSV importer, the CSV export, changeset preview and confirm, digests
  and notifications, the browser, and the schema itself. They diverge independently.
  A corrected service function doesn't mean the importer agrees. Prose counts too:
  grep the docs for the distinctive fragment, not the comfortable full phrase.
- **File the siblings even if you won't fix them now.** An unfiled sibling can't be
  told apart from a bug nobody has noticed.
- **Fix the class in one branch** where the instances share a root cause, and say so
  in the PR. Where they don't (a schema migration, an open design question), separate
  branches are right, but the issues should already exist.
- **Behaviour that crosses layers gets a shared fixture,** not a suite per side. Two
  hand-maintained lists drift, and a drifted pair reads green on both sides.

## Writing the test: sweep the values, not just the paths

The sweep above finds code paths that drifted apart. It does nothing about a test
that walks the right path carrying the wrong values. The procedure is in
`.agents/testing-and-review.md` → "Writing a regression test". The short form:

- **List what the field can hold** before writing assertions: null, empty,
  whitespace, the derived or default value, and something that genuinely differs.
  Drive at least the null and the default. Here "unknown" is a value too (rule 6).
- **Values are one axis; the record's state is another,** and it decides whether the
  field is even there to be wrong: draft or confirmed, installed or not, open or
  closed, retired or disposed. Drive at least two states, and prefer the one that
  makes the structure non-empty.
- **Rows that diverge need more than one row.** A rule about two tenants needs two
  tenants. A rule about a tree needs depth. A rule about lineage needs a chain longer
  than one.
- **A red test proves *something* refused the input, not that the rule under test
  did.** Assert the layer that spoke and the error class. Never derive the test's
  subject from the code under test: an empty parametrize is a skip, not a failure.
- **Running the test against the unfixed code is necessary, not sufficient.** Then
  mutate the fix one place at a time. The axis that keeps going unvaried is *which of
  several equivalent places the fix actually reached*.

## Settled decisions — raise a disagreement, never act on it

These are decided. Each line carries its reason, so that a model that disagrees can
argue rather than override. If you think one is wrong, say so: in the PR under
Deliberate calls, in your hand-off entry, or to the owner. Don't change it, and
don't design around it.

- **Web-only, shipped as Docker images run with Compose, and nothing else.** No
  native app, CLI, agent, installer, hosted offering or Python package. Anyone running
  Serialbox can host a container, and every extra artifact is one more thing to
  version and support. Integrations run inside the app. (brief → *Who it serves*;
  *Deployment and operations*.)
- **No product-specific importers.** The documented Serialbox CSV format is the only
  import path, and an MCP-driven pass is the other way in. Serialbox is never
  positioned as a replacement for any other product. It does a different job, and an
  importer per product is a maintenance burden that never ends. (brief → *Why a
  dedicated tool*, Positioning; *Moving in from another tool*.)
- **Postgres with Alembic, not SQLite.** The model has real constraints (one open
  installation per item, no cycles, history that can't be deleted) and three
  concurrent writers. (brief → *Architecture carried over*.)
- **Containment is a recursive tree, and relationships come in four kinds:**
  containment, typed links, lineage and placement. An expansion has at most one open
  *attached to* link. With four shapes, queries and the visibility rule handle four
  cases, and one open *attached to* link keeps a dock from counting towards two
  systems' subtotals. (brief → *Relationships and history*.)
- **Draft changesets are staging manifests stored apart from the live tables.**
  There is never an `is_draft` flag on a live table, because every query, unique
  index, cycle check and visibility predicate would have to remember to skip drafts,
  and one eventually wouldn't. Only creation is drafted, because only creation can
  leave a ghost record behind. Confirmation is in the UI in M1, so a human looks at
  every agent write. Auto-increment tags are allocated on confirm, so a discarded
  draft never burns a number. (brief → *Data entry through MCP*.)
- **Tenancy is ready, not built.** Every tenant-owned table has a tenant key from
  migration 001, and foreign keys between them are composite (they include the tenant
  key). There is no row-level security yet: with one tenant, its pooling and
  session-variable friction buys nothing. There is no tenant concept anywhere in the
  UI, settings or docs: readiness must never cost the homelab experience anything.
  (brief → *Tenancy readiness*.)
- **External references are (source, external ID) pairs, unique per tenant.** They
  make every re-import safe, and they are how an RMM endpoint maps to an item later.
  (brief → *Rules*, 14.)
- **"Administrator" is a role held through a tenant membership,** never a singleton
  account or `owner_id = 1`. A second administrator later is then a feature, not a
  rewrite. (brief → *Users and permissions*; *Tenancy readiness*.)
- **Users never see costs, acquisitions, receipts or evidence,** and visibility is
  decided in one service-layer rule. A receipt shows the price. One rule means tokens,
  MCP, exports and digests see exactly what the browser does. (brief → *Users and
  permissions*.)
- **A warranty replacement carries its predecessor's cost in system totals, and
  inventory spending and system cost are computed separately.** A system's hardware
  cost shouldn't fall when a failed part is replaced for free, and nothing is counted
  twice either way. (brief → *Cost*.)
- **The codebase starts from a copied starter template, not a shared package.** A
  copy avoids versioning one library across repositories with different release
  cadences. The cost is that fixes are ported by hand, so each copied area records
  its source repository and commit. (brief → *Architecture carried over*, Reuse,
  don't rebuild.)
- **MCP tools are hand-curated,** never generated from OpenAPI. They return
  denormalised answers. Every creating or relating write tool takes an optional
  `changeset_id` (there are no `draft_…` duplicates), and a tool that creates records
  always requires one. An asset tag or an external reference is accepted anywhere an
  ID is, resolved within the caller's tenant. (brief → *MCP interface*.)
  Tags and their prefix use printable ASCII. Compare through the ledger, including
  for a case-only edit, which preserves the original spelling (#259).
  Inventory reads take flat arguments. Pass `current_tool_principal()` to
  the same service as REST inside `_read_session()` (#266).
- **Scheduled backups of the database and attachments are part of the product,** with
  a documented, tested restore. A sibling project had only a manual download, was
  never actually backed up, and was lost with a failed drive. (brief → *Deployment
  and operations*.)
- **Identity headers from a proxy are never trusted** (rule 22). A trusted header
  would let anything that can reach the container log in. (brief → *Homelab
  integrations*.)

## Stack

The same as the starter template's source, confirmed on 2026-11-21 against plamotrack
at `e256f8e`, and checked by #2 against the copied code and its lockfiles:

- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2.0 (async) with asyncpg, Alembic,
  Pydantic v2 and pydantic-settings, FastMCP 4 (MCP mounted in the API process),
  httpx, argon2-cffi and joserfc. Managed with uv, linted and formatted with ruff,
  tested with pytest and pytest-asyncio against a real Postgres.
- **Database:** Postgres 16 (the `postgres:16` image).
- **Frontend:** React 19, Vite 8, TypeScript 6, Tailwind CSS v4, TanStack Query,
  react-hook-form, React Router 7 and i18next (`en-AU` is the canonical catalogue).
  Managed with npm (Node 22 in CI and in the web image's build stage), linted with
  oxlint, tested with vitest and Playwright.
- **Ingress:** nginx, in the web image, in front of the API.
- **Packaging:** Docker images (the API, which also runs migrations, and the web
  image) and a Compose stack of web, api, migrate and db.
- **CI:** GitHub Actions. **Docs:** Mintlify, once there is something to document.

A change to the stack is a settled-decision change: raise it, don't make it.

## Commands

Postgres comes from Docker. For development run **only** the `db` service and the
app from source: the packaged stack has no hot reload, and both want the same port.
Copy `.env.example` to `.env` at the repository root first and set a password; the
API and Compose both read it. A second session on the same machine (a worker, a
reviewer) follows `.agents/testing-and-review.md` → "More than one session at a
time" for its own database and ports.

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d db --wait
```

Backend, from `backend/` (uv-managed, Python 3.12 pinned by `.python-version`):

```bash
uv sync --frozen                      # install the locked dependencies
uv run pytest                         # the suite: creates <POSTGRES_DB>_test (or
                                      #   TEST_DATABASE_URL), migrates down and up,
                                      #   truncates between tests
uv run ruff check --fix . && uv run ruff format .   # lint + format; CI checks both
uv run alembic upgrade head           # migrate the dev database
uv run python -m app.launch app.main:app --no-proxy-headers  # REST on :8000, MCP at
                                      #   /mcp/; refuses any UVICORN_* variable (#217)
uv run python scripts/render_ingress.py             # regenerate the nginx template's
                                                    #   generated regions (--check verifies)
uv run python mutation_test.py        # the mutation harness (-k <label> for some)
uv run python -m app.auth.recovery list-principals  # host-side recovery; see --help
```

Frontend, from `frontend/` (npm-managed; the dev server proxies `/api/*` to the
API, stripping the prefix):

```bash
npm ci                                # install the locked dependencies
npm run dev                           # Vite on :5173
npm run build                         # tsc type-check + production build
npm run lint                          # oxlint, then the tokens-only colour check
npm test                              # vitest
npx playwright install chromium       # once
npm run test:e2e                      # Playwright; starts or reuses the API and Vite
```

The packaged stack, from the repository root (before touching a Dockerfile,
`frontend/nginx/`, or anything about startup order). A source checkout always
builds: `.env.example` selects `docker-compose.build.yml` through `COMPOSE_FILE`, and
`--build` is required, including on a first run, because `api` and `migrate` share
one image tag and a plain `up` reuses a stale one.

```bash
docker compose up -d --build --wait   # http://127.0.0.1:8080
docker compose logs migrate           # migrations; Exited (0) is success
docker compose logs api               # an unclaimed instance prints its setup token here
(cd backend && uv run python ingress_matrix.py http://127.0.0.1:8080 \
  --setup-token="$TOKEN" --password "$PASSWORD")   # T2: the ingress matrix
docker compose down                   # add -v ONLY to destroy the database
```

Schema changes: edit the models, `uv run alembic revision --autogenerate -m "…"`,
**hand-check the generated migration** (constraint names, `ondelete`, enum CHECKs:
rule 19), `upgrade head`, and run the suite, which migrates both directions. Revision
001 creates every table in `docs/schema.md` at once, and revision 002 (#38) is the
first to alter one. Revision 001 was edited in place once, with the owner's word (#58:
it seeds no reference currency), and revision 003 brings a database an earlier 001
built to the same shape. From the first alpha no revision is edited in place: a
schema change is a new revision that migrates forward, so what a release stored
survives the next (`docs/m1.md` → "What a slice must leave true"). A vocabulary is a `text` column
with a check `one_of` builds (`app/models/vocabularies.py`), so `alembic check` has no
enum to misread and the suite's drift test is the same comparison. A database stamped
with the template's removed provisional revision (`0a1b2c3d4e5f`) cannot migrate: drop
it and let it be created again.

## Layout

```
AGENTS.md              # this file; CLAUDE.md is a symlink to it
HANDOFF.md             # session hand-off log: the five newest entries only
PROVENANCE.md          # where each copied area came from; how to read `upstream #N`
LICENSE                # MIT
README.md              # what Serialbox is and where it is up to, for a visitor
docker-compose.yml     # the pull-only stack: web (nginx) + api + migrate + db; only web
                       #   is published, on WEB_BIND:WEB_PORT
docker-compose.build.yml  # explicit source build; CI and review use it
docker-compose.dev.yml # dev overlay: publishes Postgres on loopback only
.env.example           # the one config file's template (.env is gitignored)
release.env.example    # the template a release bundle ships as env.example
backend/
  Dockerfile           # multi-stage uv build; also the migrate service's image
  app/
    main.py            # app factory: middleware, routers, MCP mounted at /mcp
    launch.py          # the image's command: uvicorn, refusing any UVICORN_* variable
    config.py          # Settings, read from .env; the DSN assembled from POSTGRES_*
    auth/              # principal, route policy registry, default-deny dependency,
                       #   pre-routing gate, sessions, tokens, setup token, recovery,
                       #   MCP bearer and tool scopes, MCP OAuth proxy
    models/            # SQLAlchemy 2.0 async models: every table in docs/schema.md, by
                       #   area (auth, settings, records, items, history, relationships,
                       #   acquisitions, coverage, cases, changesets, provenance,
                       #   attention, audit_log), and the vocabularies (rule 19)
    schemas/           # Pydantic v2 request/response models (RequestModel is the base)
    services/          # ALL business logic (rule 16): tenancy, auth, oidc, tokens,
                       #   audit (security events), audit log, tenant settings, instance
                       #   settings, write gate, read snapshot, text, records, visibility
    routers/           # REST endpoints, thin over services
    mcp.py             # MCP metadata and inventory reads, thin over services
    mcp_transport.py   # the MCP transport's JSON-RPC errors, rebuilt by the refusal policy
    refusals.py        # what a refusal may say and what the server keeps of it (rule 20)
    log_hygiene.py     # what a log record may keep: access lines, library diagnostics
    ingress.py         # Host/Origin guard, forwarded-client resolution (rule 22)
  alembic/             # migrations: revision 001 creates every table and the seed rows;
                       #   002 adds two forms, a role, the form keys and the tag settings;
                       #   003 lets the reference currency be nobody's until the first claim
                       #   004 adds slot archives and category and slot corrections
  scripts/render_ingress.py  # writes the nginx template's generated regions
  scripts/first_claim_database.py  # the first-claim e2e spec's own database (#176)
  ingress_matrix.py    # T2: the ingress matrix against a running packaged stack
  deployment_gate.py   # the release gate's deployment harness (.agents/deployment-gate/)
  mutation_test.py     # the mutation harness (cases arrive with each rule)
  release_artifacts.py, promote_release.py  # the release workflows' helpers
  ci_changes.py        # CI's first job: which jobs a change runs
  ci_parts.py          # which test files each Backend part runs (#205)
  tests/               # pytest against real Postgres; oidc_fake.py is the fake provider
                       #   schema_doc.py reads docs/schema.md's literal lists, column
                       #   rows and check expressions; db_rows.py writes valid rows
                       #   straight into the database (test_schema_*); keeper.py runs a
                       #   process that may outlive the runner (a server, #230)
frontend/
  Dockerfile           # node build, then nginx
  nginx/               # THE ingress: default.conf.template (its generated regions come
                       #   from the registry) and the .envsh that assembles server_name
  src/
    api/               # hand-typed API client and types mirroring the backend schemas
    i18n/              # language manifest + en-AU catalogue (the canonical one)
    components/        # the shell, side menu and search box (Layout), RecordList (the
                       #   list each Records entry opens), AuthGate, ThemeSwitch, ui;
                       #   purchases/ holds an item's own cost and its Purchases tab
    lib/               # API errors, formatting, theme, sign-out, the menu, what an edit
                       #   form sends (records.ts), the sign-in name, password,
                       #   token-name and reference-currency checks, money (decimal
                       #   text as the server renders it), a receipt's drafts and edits
                       #   (acquisitions.ts) and what the Devices screens decide: the
                       #   menu's empty entries, the tag field, the tree (items.ts);
                       #   __fixtures__/ holds the fixtures the backend suite reads too
    pages/             # Home (a placeholder), records/ (locations, people, products,
                       #   suppliers), orders/ (the list, a receipt, its forms),
                       #   devices/ (the Devices lists, search, an item's page, its
                       #   Parts tree and forms) and settings/ (language, asset tags,
                       #   tokens, about)
  e2e/                 # Playwright: setup claims and signs in; a first claim through the
                       #   real setup form on its own API; auth, the setup form, tokens,
                       #   settings, theme, the Records lists at two widths, orders,
                       #   the Devices screens at two widths
deploy/caddy/          # the reference TLS front end the deployment gate runs against
docs/brief.md          # the frozen project brief (revision 12)
docs/schema.md         # the M0 schema spec: every table, the rule map, the worked examples
docs/m1.md             # M1 in four slices: what each builds, and the order within M1a
docs/design.md         # the UI direction: principles, visual language, shell, screens; no mock-ups yet
docs/backups.md        # for whoever runs an instance: the dump, scheduling it, the restore
.github/workflows/     # ci.yml (Changes, Backend, Frontend, Integration), release-candidate.yml
                       #   and release-promote.yml (workflow_dispatch only)
.claude/               # the cloud-session start hook (a no-op on local machines)
.agents/               # process material for agents, not user docs (README inside);
                       #   deployment-gate/ is the release gate's host kit
.dev/                  # gitignored scratch: review briefs, reviews, drafts, hand-overs
```

## Git conventions

- **The repository is public** (from 2026-12-07, before the first alpha). Every file,
  commit, issue, PR and comment is published the moment it is pushed or posted, and
  can't be taken back. No person's name, real domain outside rule 23's allowances, home-network
  detail, purchase record, or local path containing a username, in any file, commit,
  issue, PR or comment. Examples use placeholders (rule 23).
- **Feature work goes on a branch, then a PR,** never straight to `main`.
- Exception: small session bookkeeping and documentation commit on `main`:
  `HANDOFF.md` entries and their rotation into `.agents/handoff/`, a short note in
  this file, a new `.agents/` lesson or template. Branching a hand-off entry just
  delays the next agent from seeing it. The test is size and moving parts, not file
  type: this repository's bootstrap went through a PR because it had a lot of moving
  parts, and a docs change of that shape should again.
- **From the first alpha, a milestone whose PRs leave `main` in an intermediate state
  lands through an integration branch, as one release.** From then on `main` is what a
  `git clone` gets. Open the PRs against the integration branch. Merge `main` into it
  whenever `main` moves, never rebase it. Land it on `main` through a release PR with a
  merge commit. Before the first alpha, PRs go to `main` directly.
- **Commit or push only when the user asks.** A green test run isn't permission.
- **Merging.** The owner merges, or tells an agent to. "Merge it once it's green"
  means `gh pr merge --squash --auto --match-head-commit <reviewed sha>`. Once `main`
  has a ruleset that requires CI checks, **never pass `--admin` to `gh pr merge`**:
  every agent here pushes as the repository admin, so the rules hold only if merges
  never use the bypass.
- **Anything outward-facing** (pushing a tag, cutting a release, writing to a
  registry, changing repository settings or visibility, enabling an integration) needs
  explicit confirmation each time. Approval for one doesn't carry to the next.
- **Say which model wrote it.** Every agent here posts through the owner's GitHub
  account, so unsigned prose reads as the owner speaking, including its first-person
  claims about what was verified and its severity calls. Every issue body, PR body or
  comment an agent writes, including an issue drafted for the owner to file, opens
  with a line naming the model and what it is, and closes with a sign-off:

  ```markdown
  **Claude (Anthropic) — response to the Codex review, at head `9d751ca`.**
  …
  — **Claude Opus 5.6 (Anthropic)**, via Claude Code
  ```

  Docs carry no attribution line: `README.md`, `docs/*`, `AGENTS.md`, `.agents/*` and
  their kin are reference material, not utterances in a conversation.
- **Commit messages** start with a plain sentence saying what changed, with the issue
  number in parentheses: `An expansion re-attaches in one transaction (#41)`.
  Bookkeeping commits start `docs: hand-off — …`. A commit an agent wrote ends with a
  `Co-Authored-By:` trailer naming the model, such as
  `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`. A PR body written through
  Claude Code ends with its "Generated with Claude Code" line, after the sign-off.
- **`Closes #A, closes #B`:** one closing verb per reference, because GitHub binds
  only the first otherwise. A closing verb beside an issue closes it whatever the
  sentence says, so for an issue that stays open write "Part of #N".
