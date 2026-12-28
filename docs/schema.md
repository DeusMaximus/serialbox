# Serialbox schema

This is the first milestone spec (`AGENTS.md` → The brief and what binds). It proposes
the tables for the model in `docs/brief.md`, with the reasoning behind each choice, and
maps every rule the schema holds to the constraint, index or service check that holds
it. Once the owner signs it off it is the contract that revision 001 and M1 build to.

**Scope.** M1's tables in full, including the starter template's (tenants, principals,
memberships, tokens, credentials, sessions and MCP OAuth state), so that revision 001
can create every table at once. M2 to M4 are sketched only far enough to show that
M1's tables need no rework. The models, revision 001 and the service layer are not
here: the tables are, and what each one must refuse.

**Revisions.** Revision 001 creates every table here. Revision 002 (#38) changes what
the owner's answers of 2026-11-30 changed: two forms and a role, the forms an
installation and a link run between, and which kinds use asset tags
([What revision 002 changes](#what-revision-002-changes)). Revision 003 (#58) is the
reference currency's: nobody's until the first claim chooses it
([What revision 003 changes](#what-revision-003-changes)). Revision 004 (#258)
adds the missing archive and correction support for reference records
([What revision 004 changes](#what-revision-004-changes)). The document
describes the schema at the newest revision. "Revision 001's tests" are the tests that
compare the database with this document, and they run against the newest revision.

**How to read it.** [Conventions](#conventions) holds what every table shares, and is
not repeated per table. Sections 3 to 17 give the tables by area, each table followed
by the reasoning for the choices in it. [The invariants the service holds](#the-invariants-the-service-holds) lists every
rule that no constraint can hold, as a query, with the columns it reads.
[The rule map](#the-rule-map) is the index from `AGENTS.md`'s rules to mechanisms and
tests. [The worked examples](#the-worked-examples-row-by-row)
trace the brief's six examples through the tables. [Questions for the
owner](#questions-for-the-owner) lists every place this document disagrees with the
brief or had to choose where the brief is silent in a way the owner may want to
overrule. The appendices are the literal lists revision 001's tests compare the
database with.

**Three kinds of mechanism.** Every rule here is held by one of these, and the rule map
says which:

- **A constraint or index.** The database refuses the violation whoever writes it.
  Revision 001's tests prove each one against the database directly.
- **A service check under the write gate.** A rule about several rows that a constraint
  cannot express (a loop, a sum, a fact in two tables) is an invariant on the stored
  state. Any write that touches a column the invariant reads checks it, after taking
  the write gate (rule 18) and before reading the rows it decides from.
  [The invariants the service holds](#the-invariants-the-service-holds) gives each
  one as a query with its read set. M1's tests prove each one for every column in its
  read set.
- **Structure.** Some defects are impossible because there is nowhere to put them:
  there is no systems table to shadow a device, and no `is_draft` column to forget.

There are no triggers, no stored functions and no native enum types in this schema. A
trigger that re-checked a multi-row rule would be a second implementation of it, and
without the write gate it could not see a concurrent writer's uncommitted row anyway.

## Contents

1. [Conventions](#conventions)
2. [The tables at a glance](#the-tables-at-a-glance)
3. [Tenancy and sign-in](#tenancy-and-sign-in)
4. [Reference records](#reference-records)
5. [Items, sections and asset tags](#items-sections-and-asset-tags)
6. [Events and corrections](#events-and-corrections)
7. [Containment and placement](#containment-and-placement)
8. [Typed links](#typed-links)
9. [Lineage and cost](#lineage-and-cost)
10. [Ownership, assignment, support and roles](#ownership-assignment-support-and-roles)
11. [Acquisitions](#acquisitions)
12. [Coverage](#coverage)
13. [Cases and claims](#cases-and-claims)
14. [Changesets](#changesets)
15. [External references](#external-references)
16. [Attachments](#attachments)
17. [Attention, notifications and the audit log](#attention-notifications-and-the-audit-log)
18. [The invariants the service holds](#the-invariants-the-service-holds)
19. [The rule map](#the-rule-map)
20. [The worked examples, row by row](#the-worked-examples-row-by-row)
21. [Later milestones](#later-milestones)
22. [What M1's tables leave out](#what-m1s-tables-leave-out)
23. [Questions for the owner](#questions-for-the-owner)
24. [Appendix A: vocabularies](#appendix-a-vocabularies)
25. [Appendix B: table lists and foreign keys](#appendix-b-table-lists-and-foreign-keys)

## Conventions

### Names

Tables are `snake_case`. The tables this document adds are plural. The ten tables the
starter template creates keep the singular names they have there and in its source
(`tenant`, `principal`, `session` and the rest), so the copied code and any fix ported
to it name the same tables. Constraint and index names are deterministic, so a
generated migration can be checked by hand against this document:

| Object | Name |
| --- | --- |
| Primary key | `pk_<table>` |
| Unique constraint or unique index | `uq_<table>_<what it holds>` |
| Check constraint | `ck_<table>_<what it holds>`. A vocabulary check is `ck_<table>_<column>` |
| Foreign key | `fk_<table>_<column>_<target table>` |
| Other index | `ix_<table>_<what it serves>` |

Two groups of names differ. `mcp_oauth_state`'s shape and index name belong to the
storage library that reads it. And the starter template's tables keep the names the
template gave their unique indexes, some of which begin `ix_`
([The starter template's tables](#the-starter-templates-tables)).

### Keys and the tenant key

- **Every table has a `uuid` primary key called `id`,** generated by the application.
  The exceptions are `tenant_settings` (keyed by its tenant), `instance_settings` (one
  row) and `mcp_oauth_state`.
- **Every tenant-owned table has `tenant_id uuid NOT NULL`,** a foreign key to
  `tenant`, and a unique constraint on `(tenant_id, id)`.
- **A foreign key between two tenant-owned tables includes the tenant key:**
  `(tenant_id, x_id)` references `(tenant_id, id)`. A row therefore cannot point at
  another tenant's row, even through a service-layer bug (rule 15). Where a row must
  also belong to a particular parent (a slot to the item it is on, a category to the
  item's section, a claim to its case), the key has three columns, and the table says
  so.
- **A nullable reference stays a composite key.** Postgres checks a foreign key only
  when all its columns are non-null, so a null `x_id` beside a non-null `tenant_id` is
  simply unchecked. No foreign key here uses `ON DELETE SET NULL`, which would null
  the tenant key too.
- **A foreign key from a tenant-owned table to an instance-scoped one** (`tenant`,
  `principal`) is a single column.

**What the table sections leave unsaid, because it is the same everywhere:**

- The standard columns are listed in one line under each table, not as rows: `id`
  ("primary key, generated by the application"), `tenant_id` ("the tenant key"),
  `created_at` and `updated_at`. Each is the same wherever it appears, as the table
  after this list gives it.
- `pk_<table>` is on `id`, and a tenant-owned table has `uq_<table>_tenant_id_id`.
- A column whose row ends "→ `table`" has a foreign key `fk_<table>_<column>_<target>`
  to that table, composite as above when both tables are tenant-owned.
- A column whose type names a vocabulary has the check `ck_<table>_<column>`.
- A dated fact (below) is one row for its three columns, and has its shape check.

| Standard column | Type | Null | Meaning |
| --- | --- | --- | --- |
| `id` | uuid | no | The primary key. The application generates it, so it has no default. |
| `tenant_id` | uuid | no | The tenant key. |
| `created_at` | timestamptz, default `now()` | no | When the row was written. |
| `updated_at` | timestamptz, default `now()` | no | When the row last changed. |

[Appendix B](#appendix-b-table-lists-and-foreign-keys) lists every foreign key in full.

*Rejected: a composite primary key `(tenant_id, id)`.* It saves one index per table,
but every URL, MCP argument and ORM relationship would carry two parts for a value
that is already unique alone. *Rejected: integer identity keys.* A changeset's confirm
writes dozens of rows that refer to each other, and with keys minted by the
application it can write them in one pass and record which temporary id became which
record. Integer keys would also show one tenant how many records the instance holds.

### Deletion

Every foreign key is `ON DELETE RESTRICT` unless [Appendix B](#cascades) lists it,
as the starter template's are. So the
database refuses to delete an item, product, party, acquisition, person, place or
section that anything refers to, and the service layer has no delete operation for
them at all: they are retired (`archived_at`, or an item's stage) or corrected (rule
4). A row leaves a table in exactly three ways:

1. **A draft is discarded.** The changeset row goes, and its reserved tags and staged
   files cascade with it. Nothing else ever referred to them.
2. **A correction removes a mistaken row,** and the `corrections` row keeps what it
   said ([Events and corrections](#events-and-corrections)).
3. **Disposable state is pruned:** alert state, expired sign-in transactions, old
   security events, MCP OAuth entries.

### Vocabularies

A vocabulary is a `text` column with a check constraint, never a native enum (rule
19). [Appendix A](#appendix-a-vocabularies) lists every vocabulary and its values, and
is the literal list revision 001's tests use. Changing a vocabulary is a migration
that changes a constraint. Two kinds of text are deliberately not vocabularies:

- **Open vocabularies owned by the code:** `security_event.event_type`, which grows
  with every feature that emits an event. It has a format check and no value list. A
  value list would make every new event a migration, and nothing in the database
  branches on the value.
- **Free-text keys the administrator or a source defines:** `product_slots.slot_type`,
  `external_references.source`, units, `sections.key`.

### Money

Rule 7, as columns:

- **An amount is `bigint` minor units** in a column named `…_minor`, with an ISO 4217
  code in a `text` column checked against `^[A-Z]{3}$`. No money column is `numeric` or
  floating point. The only `numeric` or floating-point columns in the schema hold
  measurements and a library's timer: `mcp_oauth_state.ttl` (double precision), `product_field_values.value_number` (numeric), `coverage_usage_limits.limit_value` (numeric).
- **An amount is never negative.** A discount is a line of kind `discount` with a
  positive amount. What a thing does to a total comes from its kind, not its sign.
- **No money column has a default.** A null amount is unknown, and is never read as 0
  (rule 6). A zero is a fact that somebody entered: a warranty replacement cost 0.
- **An acquisition's currency is stored once, on the acquisition.** Its lines and
  shares are amounts in that currency. One receipt has one currency, and storing
  it once means a line cannot disagree with its receipt. Amounts that stand alone
  (`case_costs`, `disposals`) carry their own code.
- **Amounts never travel.** An amount is stored only on a row under the acquisition
  whose receipt it was entered from. Nothing copies an amount, or a figure derived
  from one, onto another acquisition. A cost an item inherits from the item it
  replaced is read through lineage, never written on the inheritor
  ([Lineage and cost](#lineage-and-cost)).
- **A conversion is a snapshot, and carries its own currency.** Where an amount was
  entered in a currency other than the tenant's reference currency of the day, the
  converted figure is stored beside it as a pair on the same row: the snapshot and
  the snapshot's own currency code, null together by a check. It is never
  recalculated, and because its code is on its own row it cannot be read under any
  other. A share of a line has no snapshot of its own: it reads its line's
  ([Reference currency](#reference-currency)). "The reference currency of the day"
  always names one: an amount is entered by an administrator, because users never
  see costs, and a tenant with an administrator has a reference currency (invariant
  S17). A tenant that holds only users may have none, and nobody there enters an
  amount.
- **A snapshot is of its amount.** Correcting an amount re-enters its snapshot or
  clears it, in the same write. A snapshot left beside a corrected amount would
  convert at a rate nobody entered.
- **An amount that is copied out of its row takes its currency with it.** An audit
  image or a correction's before and after of a line or a share includes the
  acquisition's `currency` as it was at that write. An amount in a changeset manifest
  has its currency in the same arguments. An export has a currency beside every
  amount. Otherwise a later correction to an acquisition's currency would silently
  relabel the history of what the row used to say.
- **A label is never changed under an amount.** Correcting an acquisition's `currency`
  (the receipt was in USD, not AUD) is a correction to every amount under it, and it
  clears the snapshots taken from the wrong currency unless the correction re-enters
  them. A snapshot's currency is corrected only together with its figure.
- **A total names its currency and what it left out.** An amount joins a total in
  reporting currency R when its own currency is R, or when its snapshot's own currency
  is R. Anything else is listed as not converted. Changing the reference currency
  therefore changes no stored row. It only changes which amounts a total can include,
  and the total says so (rule 9).

`bigint` rather than `integer`: a line is small, but a total is a sum, and a currency
with no minor unit reaches `integer`'s limit sooner than it looks.

**Minor units at entry and display (#71, #261).** The one scale table is
`app.services.money._DIGITS`, transcribed from the ISO 4217 Maintenance Agency's
List One of 2026-09-17, using every code with a numeric minor unit. Pinning it in
source keeps a library or locale update from moving a decimal point in history.
The service, MCP, the CSV importer and export use the same parser and renderer.
The browser sends decimal text and uses the returned decimal text. It must never
infer a scale from its locale or round a large JSON integer through a browser
number. The setup form still suggests codes from the browser and checks only
their shape (#58). It enters no amount. A code absent from the table, including
one with no numeric minor unit, is refused for a receipt or a snapshot. An
unsupported reference code therefore precludes a new snapshot in that code,
but a receipt can still be recorded without a conversion.

The table is versioned with the application. Append new codes in a reviewed
change. Keep withdrawn codes and their scales for historical entry and display.
Never replace an exponent in place. If ISO changes one under the same code,
supporting the new scale first requires a migration that distinguishes the two
versions on stored amounts, including their history. Until then that code
continues to mean its original scale.

### Dated facts

The brief gives every date three possible states: exact, approximate or unknown. A
dated fact is three columns:

| Column | Type | Null | Holds |
| --- | --- | --- | --- |
| `<fact>_on` (`occurred_at` on events and case entries) | date | yes | The date when exact. The earliest it can have been when approximate. Null when unknown. |
| `<fact>_on_latest` | date | yes | The latest it can have been. Equal to the first column when exact. Null when unknown. |
| `<fact>_precision` | text, `date_precision`, default `'unknown'` | no | `exact`, `approximate` or `unknown`. Defaults to `unknown`. |

One check constraint per fact, `ck_<table>_<fact>_date_shape`, allows exactly those
three shapes. It names both dates in every branch, so a known precision with either
date missing is refused and not waved through as unknown
([Nulls](#nulls) says why that needs saying). Examples: 12/02/2025 is `2025-02-12`, `2025-02-12`, `exact`. "03/2018"
is `2018-03-01`, `2018-03-31`, `approximate`. "Late 2025" is `2025-10-01`,
`2025-12-31`, `approximate`. Nothing recorded is null, null, `unknown`.

- **An approximate date is a range, not a guess.** The interface offers a day, a
  month, a year, a pair of dates, or unknown, and renders a range that is a whole
  month or year as "03/2018" or "2025".
- **Sorting is by the earliest date, then the latest,** with unknown last. "Late 2025"
  therefore sorts after a purchase on 12/02/2025, which a year-grained date stored as
  1 January would not.
- **Arithmetic applies to both ends, and the result's precision comes from the result.**
  A coverage end calculated from an approximate start has both ends moved by the term
  (rule 9). If they land on different days the end is approximate. If they land on the
  same day it is exact: a start between 30 and 31 January plus one month ends on 29
  February either way. The start keeps its own precision.
- **"Before today" means the latest date is before today.** Coverage whose end is
  approximate has expired only when its latest possible end has passed, and coverage
  whose end is unknown has never expired (rule 6).

*Rejected: a `timestamptz`.* Nobody knows what time of day a drive was installed, so a
timestamp invents precision (rule 5), and a civil date stored as an instant moves when
the time zone setting changes. Order within a day comes from `events.seq`. *Rejected: a
grain vocabulary* (`day`, `month`, `year`). It cannot say "late 2025" without either
inventing a month or sorting it before February.

The time a fact was **recorded** is a separate `timestamptz` column (`recorded_at`,
`created_at`). It defaults to the database clock, and **no writer supplies it**: no
request model, MCP tool or CSV column carries a recorded time, so the default is the
only value it ever gets. That is a service rule, since a default is not a constraint. A backdated event has an old `occurred_at`
and a new `recorded_at`, and that is a normal write, not an edit (rule 5).

### Nulls

Every nullable column's row in this document says what its null means. There are
three meanings, and a column has exactly one:

- **Unknown, or not recorded.** The usual meaning: a cost, a date, a seller, a serial.
  Nothing reads it as zero, as expired or as healthy (rule 6).
- **Not applicable,** where a check constraint says when: a disposition on an item
  that is not disposed, a `to_stage` on an event that is not a stage change.
- **Still open:** `closed_event_id` on a row whose state still holds.

**A check constraint passes when it evaluates to unknown.** SQL refuses a row only when
a check is false, and a comparison with a null is neither true nor false. Most checks
here rely on that on purpose: `amount_minor >= 0` means "if there is an amount, it is
not negative". A check that must hold whatever is null cannot be written that way. So
every check in this schema is one of three kinds, and revision 001's tests drive the
null case of each:

- **Cannot be unknown:** built from `IS NULL`, `IS NOT NULL`, `num_nonnulls`, `IS
  DISTINCT FROM`, or columns that are not null.
- **Unknown on purpose:** a comparison on a nullable column, where a null is allowed and
  means the value is absent. Vocabulary checks on nullable columns are of this kind.
- **Made total:** a shape that must hold. The date-shape checks name both dates as not
  null in every branch, and `ck_coverages_calculated_matches_inputs` wraps its
  comparison in `COALESCE(…, false)`.

Where "unknown" has to be a value a query can filter on, it is a vocabulary value and
the column's default: `items.condition`, `acquisitions.seller_type`,
`acquisitions.condition`, every `…_precision`.

### Text and timestamps

- A text value is trimmed and never blank. Blank input is stored as null. The service
  layer's request models hold this for every writer, as in the starter template's
  source. The database repeats it only where a blank would be a wrong key
  (`asset_tags.tag`, `external_references.external_id`).
- A name that must be unique is unique without regard to case, by a unique index on
  `lower(name)`.
- `text` and an unbounded `varchar` are the same thing to Postgres. This document says
  `text`. The starter template declares the latter, and need not change.
- Timestamps are `timestamptz`. `created_at` and `updated_at` are on every table whose
  rows change. A table whose rows change only by correction (`events`, the interval
  tables) has neither: `events.recorded_at` is when the row was written, and the
  audit log has the rest.
- **A request field is no wider than its column.** Every integer, decimal, date and
  timestamp a request takes states its column's bounds in its request schema, and
  where a schema cannot state one, its service refuses a value outside it with a domain
  error naming the field. A value the driver cannot encode is never a 500. A
  timestamp's bound is what it can be read back as: a UTC instant from year 1 to year
  9999, narrower than `timestamptz`'s own range. M0 has one such field,
  `personal_access_token.expires_at`, which the token service bounds (#69). In M1,
  money in minor units, counts, dates and measurements follow.

### Intervals and the events that bound them

Seven tables hold a state that lasts for a while: `installations`, `placements`,
`links`, `ownerships`, `assignments`, `support_periods` and `role_periods`. Each row
has `opened_event_id` and `closed_event_id`:

- The row is **open** while `closed_event_id` is null. "At most one open" rules are
  partial unique indexes on that condition.
- The dates are **on the events,** and nowhere else. An interval row never copies a
  date, so a correction to when something happened changes one row.
- One event can close one row and open another. That is what a move is.
- An interval's events are events of its own item. A three-column key
  (`tenant_id`, the item, the event) holds that, so one item's event can never bound
  another item's installation.

[Events and corrections](#events-and-corrections) gives the reasoning.

### The write gate

`AGENTS.md` rule 18 requires every read-decide-write operation to take the write gate
before it reads the state it decides from. The gate is the starter template's
transaction-scoped advisory lock: it is not a table, and nothing in this schema stores
it. Whether its key is one for the instance or one per tenant is the starter
template's question to answer (#2). Every multi-row check in this document reads rows
of one tenant only, so either answer is sound. The starter template's PR answers it:
one key for the instance, reached through a function that takes a tenant. This document relies on the gate in one
way: **wherever it says "service check under the write gate", the check is safe only
because no other writer can commit between the check's reads and its writes.**

## The tables at a glance

55 tables: 45 tenant-owned and 10
instance-scoped. [Appendix B](#appendix-b-table-lists-and-foreign-keys) has the
literal lists.

| Area | Tables |
| --- | --- |
| Tenancy and sign-in | `tenant`, `principal`, `membership`, `credential`, `session`, `personal_access_token`, `oidc_login`, `mcp_oauth_state`, `security_event`, `instance_settings`, `tenant_settings`, `backup_runs` |
| Reference records | `people`, `places`, `sections`, `categories`, `parties`, `products`, `product_slots`, `fields`, `product_field_values` |
| Items and tags | `items`, `item_slots`, `asset_tags` |
| Events and corrections | `events`, `corrections` |
| The four relationship kinds | containment: `installations`. Typed links: `links`. Lineage: `lineage`. Placement: `placements` |
| Facts about people | `ownerships`, `assignments`, `support_periods`, `role_periods`, `disposals` |
| Acquisitions | `acquisitions`, `acquisition_lines`, `acquisition_line_items` |
| Coverage | `coverage_templates`, `coverages`, `coverage_items`, `coverage_usage_limits` |
| Cases and claims | `cases`, `claims`, `case_entries`, `case_costs` |
| Changesets | `changesets`, `changeset_files` |
| Provenance and files | `external_references`, `attachments`, `attachment_links` |
| Attention | `notification_targets`, `alert_states`, `alert_deliveries` |
| Audit | `audit_log` |

```mermaid
flowchart LR
  P[products] -->|describes| I[items]
  I -->|installations: installed in| I
  I -->|links: used with, attached to, ...| I
  I -->|lineage: replacement for, harvested from| I
  I -->|placements| L[places]
  A[acquisitions] --> AL[acquisition_lines] -->|acquisition_line_items| I
  C[coverages] -->|coverage_items| I
  K[cases] --> I
  K --> CL[claims]
  E[events] -->|happened to| I
  O[ownerships / assignments] --> H[people]
  O --> I
  S[sections] --> I
  X[external_references] --> I
  CS[changesets] -. confirm creates .-> I
```

### What revision 002 changes

Revision 002 is #38's. It adds no table and converts no row:

| Change | In the schema | Section |
| --- | --- | --- |
| `item_form` gains `accessory` and `expansion` | `ck_items_form`, with the longer list | [One table for everything physical](#one-table-for-everything-physical) |
| `system_role` gains `smartphone` | `ck_role_periods_role`, with the longer list | [Ownership, assignment, support and roles](#ownership-assignment-support-and-roles) |
| What may be installed in what | `installations.item_form` and `parent_form`, the two keys to `items` with the form as a third column and `ON UPDATE CASCADE`, `ck_installations_only_a_part_is_installed`, `ck_installations_nothing_in_an_accessory`, and `uq_items_tenant_id_id_form` as the keys' target | [What may go in what](#what-may-go-in-what) |
| Which forms a link runs between | `links.from_form` and `to_form`, the two keys to `items` with the form as a third column and `ON UPDATE CASCADE`, and `ck_links_ends_by_type` | [The six types](#the-six-types) |
| A role is for a system | `role_periods.item_form`, its key to `items` with the form as a third column and `ON UPDATE CASCADE`, and `ck_role_periods_role_is_for_a_system` | [Ownership, assignment, support and roles](#ownership-assignment-support-and-roles) |
| Which kinds use asset tags | `tenant_settings.asset_tags_systems`, `asset_tags_parts`, `asset_tags_accessories` and `asset_tags_expansions`. `sections.asset_tags_in_use`. `categories.asset_tags_in_use`, which replaces `tags_by_default` | [Which kinds use tags](#which-kinds-use-tags) |

**It converts no row, on purpose.** The five form columns are `NOT NULL` with no
default, and nothing fills them in. `tags_by_default` is dropped, and its values are
not carried over. No service writes `installations`, `links`, `role_periods` or
`categories` before M1, so all four are empty on every instance. A database where one
is not was written by hand, and there the revision stops and does not guess: a
migration that derived rows would be a write with no audit row (rule 17). The first
three stop on their `NOT NULL` columns. `categories` has no such column, so the
revision checks it first and stops if it holds a row.

**Its downgrade stops where a row says what revision 001 cannot:** an item of a new
form, a role period of the new role, a section whose `asset_tags_in_use` is not null,
or a tenant whose four settings are not the defaults. It drops nothing that was set.
**It also stops on any category at all,** whatever its `asset_tags_in_use` says
(#41). Revision 001's `tags_by_default` is `NOT NULL DEFAULT false`, so adding it back
would give every surviving category a value nobody chose, a write with no audit row
that rule 17's exception does not name. With no category left, the default lands on no
row, and the downgrade gives no existing row a value. These stops, and the upgrade's,
are questions asked of the database, so a script written by `alembic upgrade --sql` or
`alembic downgrade --sql` carries none of them.

### What revision 003 changes

Revision 003 is #58's. It adds no table and writes no row:

| Change | In the schema | Section |
| --- | --- | --- |
| The reference currency is nobody's until the first claim | `tenant_settings.reference_currency` may be null | [`tenant_settings`](#tenant_settings) |
| The choice crosses the provider in OIDC mode | `oidc_login.reference_currency`, with `ck_oidc_login_reference_currency_code` | [`oidc_login`](#oidc_login) |
| A host-side command is a source of an audited write | `ck_audit_log_source`, with the longer list (`audit_source`), and `ck_audit_log_host_has_no_principal` | [The audit log](#the-audit-log-rule-17) |

**Revision 001 is edited as well, in place** (the owner's decision on #58, 2026-12-02).
It creates `tenant_settings.reference_currency` nullable and seeds the default
tenant's row with no currency, so a new installation holds none at any step of its
first migration. Until #58 it created the column `NOT NULL` and seeded it from a
`REFERENCE_CURRENCY` setting that defaulted to `AUD`. That setting is gone from the
application and from both templates.

**So revision 003's first change exists for one kind of database:** one an earlier
revision 001 built. There the column is `NOT NULL` and holds what was seeded.
Revision 003 drops the `NOT NULL` and leaves the stored currency as it is. On a
database the edited 001 built, the same statement changes nothing. **No revision
rewrites a stored currency,** in either direction, on any tenant's row.

**Its downgrade stops where a row says what revision 002 cannot:** an `audit_log` row
whose source is `host`, which the four-source check refuses. It does not put the
`NOT NULL` back: revision 001, as edited, creates the column without it, and that is
the shape a downgrade returns to. A sign-in in flight loses the currency it carried,
with the column, and is refused at the callback as any first claim with no currency
is.

### What revision 004 changes

#258 needs to archive a single product slot and correct a mistaken category or
slot name. Revision 003 could do neither. Revision 004 adds nullable
`product_slots.archived_at` and widens `ck_corrections_entity_type` to include
`categories` and `product_slots`. It changes no existing value. Downgrade stops
on an archived slot or a correction of either new kind, even in offline SQL.

## Tenancy and sign-in

Rule 15 is held here. The design of these tables belongs to this document. The starter
template (#2) implemented them provisionally, and revision 001 (#4) folds them in, in
the form below.

### The shape

- **A tenant** owns every record. There is one, the default tenant, and revision 001
  creates it with a generated id.
- **A principal** is a sign-in, and belongs to the instance. It holds no role.
- **A membership** is a principal's role in a tenant: administrator or user. Claiming
  an unclaimed instance creates the first principal, its administrator membership and
  the membership's person in the default tenant, in one transaction under the write
  gate. The same transaction writes the tenant's reference currency, which whoever
  claims chooses ([`tenant_settings`](#tenant_settings)). "Administrator" is never a
  row with a fixed id, and no code asks for "the administrator".
- **A person** (`people`, in [Reference records](#reference-records)) is a tenant
  record: an owner, an assignee, a secondary user. A person is linked to a membership
  only if they sign in, and every membership has a person, created with it
  ([Whose is it?](#ownership-assignment-support-and-roles), #26).
- **A credential, a session, a personal access token and an MCP grant each belong to
  one principal.** A request resolves to a principal, and the principal's one
  membership gives its tenant and its role.

#### `tenant`

*Instance-scoped.* The boundary that owns every record. Revision 001 inserts one row, the default tenant, with a generated id. Nothing in the UI, API or MCP exposes this table. As built by the starter template.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `name` | text | no | An internal label, for the operator and the tests. Never shown. |
| `is_default` | boolean, default `false` | no | True on the one tenant that claiming an unclaimed instance joins. |

Standard columns: `id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `uq_tenant_one_default`: unique (`is_default`) where `is_default`. At most one default tenant. The service layer finds it through this flag, never through a fixed id (rule 15).

#### `principal`

*Instance-scoped.* A sign-in. It belongs to the instance, and holds no role: a role is held in a tenant through a membership. As built by the starter template.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `login_name` | text | yes | What local password sign-in names the principal by, stored in lower case. Null: the principal signs in only at the OIDC provider. |
| `oidc_issuer` | text | yes | The issuer of the provider account bound to this principal. Null: none bound, as in local mode or after a rebind cleared it. |
| `oidc_subject` | text | yes | The provider's stable subject for that account. Null exactly when the issuer is. |
| `display_name` | text | yes | Shown in the UI. Never an authorisation input. Null: none given. |

Standard columns: `id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `uq_principal_login_name`: unique (`login_name`). A sign-in name names one principal, across the instance.
- `uq_principal_oidc_identity`: unique (`oidc_issuer`, `oidc_subject`). One principal per provider account.
- `ck_principal_oidc_identity_whole`: `(oidc_issuer IS NULL) = (oidc_subject IS NULL)`. An identity is an issuer and a subject, or neither.
- `ck_principal_login_name_lowercase`: `login_name = lower(login_name)`. A sign-in name is compared without case by being stored without it.

#### `membership`

*Tenant-owned.* A principal's role in a tenant. Claiming the instance creates the first principal, its administrator membership and the membership's person in the default tenant, in one transaction. As built by the starter template, plus the composite key target.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `principal_id` | uuid | no | Who. → `principal`. |
| `role` | text, `membership_role` | no | Administrator or user. A role, never a singleton account. |

Standard columns: `id`, `tenant_id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `uq_membership_principal_id`: unique (`principal_id`). Exactly one membership per principal in the first releases, held by the database, so a principal resolves to one tenant.

Indexes: `ix_membership_tenant_id` (`tenant_id`).

**One membership per principal is held by the database.** `uq_membership_principal_id`
makes "the principal's membership" a single row, so a session or a token can never
resolve to two tenants. It is the one unique index on a tenant-owned table that does
not begin with the tenant key, and it is so on purpose: it is a rule about a
principal across the instance. The brief asks for "exactly one membership per principal in
the first releases", and this is that sentence as a constraint.

**What a second membership will take, written down now.** The brief says a membership
table lets a technician later belong to several tenants "without a schema change".
Taken literally that needs a little more than this design gives. The owner has
accepted that (Q11): one membership per principal now, and two additive steps when
tenants are built:

1. add `membership_id` to `session` and `personal_access_token`, filled from each
   principal's one membership, so that a credential names the tenant it acts in;
2. drop `uq_membership_principal_id`, and add a unique constraint on
   `(tenant_id, principal_id)`.

Both steps are additive, and neither moves a row. *Rejected for now: pointing sessions
and tokens at a membership from revision 001.* It is what a second membership needs,
but it buys nothing while there is one tenant, and it would mean rewriting the
resolver in authentication code that was copied because it had already been through
a dozen review rounds.

**How the default tenant is found.** By `is_default`, through one service function.
`uq_tenant_one_default` allows at most one. Nothing outside the service layer reads it
(rule 15).

**Whether an instance is claimed** is not a column: it is claimed when an administrator
membership exists.

### The starter template's tables

**Checked against the starter template's provisional revision `0a1b2c3d4e5f`, as it is
on `main` at `b7b1a50`,** where the starter template has landed. That revision creates
ten tables. Each has a place below, column for column.

The principle used: **where the template's built shape is sound for one tenant, it is
signed off as built.** The copied authentication code is the most reviewed code this
project has, and a schema that forced it to change would spend that. The fold in
revision 001 therefore changes only what a rule requires.

| Template table | Here | What revision 001 changes |
| --- | --- | --- |
| `tenant` | `tenant` | Nothing. |
| `principal` | `principal` | Nothing. |
| `membership` | `membership` | Adds `uq_membership_tenant_id_id`, the target of the composite key from `people` (rule 15). |
| `credential` | `credential` | Adds `ck_credential_algorithm` (rule 19). |
| `session` | `session` | Nothing. |
| `personal_access_token` | `personal_access_token` | Adds `ck_personal_access_token_scopes` (rule 19). The column stays the comma-separated text the token service writes. |
| `oidc_login` | `oidc_login` | Nothing. |
| `mcp_oauth_state` | `mcp_oauth_state` | Nothing: the storage library owns the shape. |
| `audit_event` | `security_event` | **Renamed.** Adds `ck_security_event_event_type_shape` and `ck_security_event_principal_kind` (rule 19). |
| `instance_settings` | `instance_settings` | Adds the backup columns. Keeps the template's three settings. |

Three things this document does that the template does not:

- **The rename.** `audit_event` is the security-event log, pruned on a schedule. Rule
  17's audit log is `audit_log`, never pruned. Two tables with those names, one of
  which deletes its old rows, is a trap for the first person who writes or prunes the
  wrong one. Only the table name and its index and key names change.
- **Four checks,** so that the database accepts no scope, algorithm, event name or
  caller label the code does not know. None changes what the code writes.
- **One unique constraint on `membership`,** which only gives other tables something
  to point at.

What the check found that this document had wrong before it:

- **It had no sign-in name.** A local password needs something to name the principal
  it belongs to once there can be more than one. The template's `principal.login_name`
  is that, and is adopted.
- **It had a separate table for OIDC identities.** The instance has one provider and a
  principal has at most one account there, so the template's two columns on
  `principal` say the same thing with one table fewer. *Rejected: an identities
  table,* which pays only with a second provider.
- **It pointed sessions and tokens at a membership,** and stored scopes as an array.
  Both are answered above: as built, with a check where rule 19 wants one.
- **It renamed every template table to plural.** Only the one rename a rule needs
  remains.

The setup token has no table. It lives in the process, as in the template: a database
backup must not carry a way in.

#### `credential`

*Instance-scoped.* A principal's local password verifier. One per principal. As built by the starter template, plus the vocabulary check.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `principal_id` | uuid | no | Whose password. → `principal`. |
| `secret_hash` | text | no | The encoded Argon2id verifier. It carries its own salt and parameters. |
| `algorithm` | text, `credential_algorithm` | no | The scheme, recorded for a later rotation. |

Standard columns: `id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `uq_credential_principal_id`: unique (`principal_id`). One password per principal.

#### `session`

*Instance-scoped.* A principal's browser session. The cookie holds the opaque value and the row holds its digest. As built by the starter template.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `principal_id` | uuid | no | Whose session. Its tenant and role are those of the principal's one membership. → `principal`. |
| `token_hash` | text | no | Digest of the cookie value. |
| `auth_mode` | text, `auth_mode` | no | The mode that minted the session. It is authority only in that mode. |
| `last_used_at` | timestamptz | yes | Idle-expiry clock. Null: not used since it was minted. |
| `expires_at` | timestamptz | yes | Absolute expiry. Null: none set. |
| `revoked_at` | timestamptz | yes | Set on sign-out, a credential change, a rebind or a mode switch. Null: not revoked. |

Standard columns: `id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `ix_session_token_hash`: unique (`token_hash`). The lookup key.

Indexes: `ix_session_principal_id` (`principal_id`).

#### `personal_access_token`

*Instance-scoped.* A personal access token, shown once. It acts as its principal, narrowed by its scopes. As built by the starter template, plus the scopes check.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `principal_id` | uuid | no | Whose token. A reference such as LAB00019 resolves in the tenant of this principal's membership. → `principal`. |
| `token_prefix` | text | no | The public part, looked up on presentation. |
| `secret_hash` | text | no | Digest of the secret part. |
| `name` | text | no | The holder's label for it. |
| `scopes` | text, `token_scope` | no | The granted scopes, as the template stores them: canonical identifiers separated by commas, each one a `token_scope` value. A scope narrows the principal and never widens it (rule 11). |
| `expires_at` | timestamptz | yes | Null: no expiry. |
| `revoked_at` | timestamptz | yes | Null: not revoked. |
| `last_used_at` | timestamptz | yes | Null: never used. |

Standard columns: `id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `ix_personal_access_token_token_prefix`: unique (`token_prefix`). The lookup key.
- `ck_personal_access_token_scopes`: `scopes ~ '^(read|write|admin|sensitive)(,(read|write|admin|sensitive))*$'`. The `token_scope` vocabulary, held on the stored form, so the database accepts no scope the code does not know (rule 19).

Indexes: `ix_personal_access_token_principal_id` (`principal_id`).

#### `oidc_login`

*Instance-scoped.* One in-flight browser sign-in at the OIDC provider: single-use and short-lived. As built by the starter template, with one column revision 003 adds (#58).

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `state_hash` | text | no | Digest of the `state` value that travels through the provider. |
| `binding_hash` | text | no | Digest of the value held only in an `HttpOnly` cookie on this host. |
| `nonce` | text | no | Echoed in the signed ID token and compared on return. |
| `code_verifier` | text | no | The PKCE verifier sent with the code exchange. |
| `claiming` | boolean | no | True when the setup token matched at the start, so the callback may bind the first identity. |
| `reference_currency` | text | yes | ISO 4217 code: the reference currency chosen on the setup screen, carried through the provider to the callback that creates the first administrator. Null: this sign-in is not a first claim, so it chooses nothing. |
| `expires_at` | timestamptz | no | Ten minutes after creation. |
| `used_at` | timestamptz | yes | Null: not consumed yet. |

Standard columns: `id`, `created_at`.

Keys and constraints, beyond the standard ones:

- `ix_oidc_login_state_hash`: unique (`state_hash`). The lookup key.
- `ck_oidc_login_reference_currency_code`: `reference_currency ~ '^[A-Z]{3}$'`. An ISO 4217 code.

**The row carries a choice, and is never the setting.** In OIDC mode the first claim is
a sign-in at the provider, so what the setup screen asked for has to cross a redirect.
The start writes the chosen code here only when it is a first claim: the setup token
matched and no administrator exists. The callback writes it to `tenant_settings` only
in the branch that creates the first administrator, in that transaction. A rebind (an
administrator exists and has no identity yet) and an ordinary sign-in store nothing
here and write no setting. A first claim whose row holds no code is refused, and the
setup screen starts again. The row is deleted with the others once it is used or
expired, and the choice of record is the `audit_log` row the claim writes.

#### `mcp_oauth_state`

*Instance-scoped.* The MCP OAuth proxy's key-value store: registered clients, consent transactions and the consent page's CSRF tokens, authorisation codes, upstream tokens, the issued-token mapping and refresh-token metadata, one `collection` each (seven: this list named six until #169 found the CSRF tokens). Every `value` is encrypted by the application before it reaches the row. A grant's row also keeps its tenant id and its client's fingerprint in the clear beside the encrypted record (#124). Neither is a credential, and both go with the row. This attribution is usable only as a pair of the shape written, one Python can parse and whose tenant exists (#142, #143). It is believed as written, even if rewritten to name another tenant or client. Nothing binds it to the record.

A purge takes the client fingerprint from the readable record (even the fingerprint of an empty client id), otherwise from the stored pair. It takes the tenant a readable record names. If that tenant no longer exists the ending says `tenant=unknown` and keeps the record's client, even when the stored pair names a tenant that exists (#177). Only an unreadable record or one naming no tenant can take its tenant from the pair. An unknown tenant is null in `security_event.tenant_id` with `tenant=unknown` in the detail. An unknown client is omitted. The resolver checks each chosen tenant with `FOR KEY SHARE` in the transaction that inserts the ending, so the tenant cannot disappear between the two.

A row whose value this instance cannot read (one Python cannot parse, one that is not an object, one not of its record's shape, or one another signing key wrote) is read by the proxy as no record, so each of its routes answers as the protocol does for a record it does not hold (#169). A client's revocation, and a use or a refresh under another issuer, that meets a grant whose live row cannot be read ends it like any other: the row goes, and its ending names the presented token's client and the tenant the same resolver checks and holds through that insert.

The shape and the index name are the storage library's own DDL, owned by the migration so that the library's `CREATE TABLE IF NOT EXISTS` is a no-op. As built by the starter template.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `collection` | text | no | Which of the proxy's collections the row belongs to. |
| `key` | text | no | The key within the collection. |
| `value` | jsonb | no | The encrypted entry. A grant's entry names the principal it was issued to, and its row adds, in the clear, the grant's tenant and client fingerprint (#124). |
| `ttl` | double precision | yes | The library's time-to-live. Null: none. |
| `created_at` | timestamptz | yes | The library's own column, nullable as the library declares it. |
| `expires_at` | timestamptz | yes | Null: does not expire. |

Keys and constraints, beyond the standard ones:

- `pk_mcp_oauth_state`: primary key (`collection`, `key`).

Indexes: `idx_mcp_oauth_state_expires_at` (`expires_at`) where `expires_at IS NOT NULL`.

#### `security_event`

*Instance-scoped.* The security-event log: sign-ins, refusals, token and session changes, recovery runs, ingress rejections and writes to instance-scoped records. Append-only, and pruned on a documented schedule. It never holds a secret or a request body. The starter template builds this table as `audit_event`. It is the one template table this document renames: rule 17's audit log is `audit_log`, which is never pruned, and a pruned table called `audit_event` beside it is a standing trap.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `occurred_at` | timestamptz, default `now()` | no | When it happened. |
| `event_type` | text | no | A dotted name such as `auth.login_failed`. An open vocabulary owned by the code (Conventions → Vocabularies). |
| `tenant_id` | uuid | yes | The tenant the event concerns. Null: the event has no tenant, such as an ingress rejection. → `tenant`. |
| `principal_id` | uuid | yes | Null: no principal known, such as a failed sign-in. A refused token names the principal it belongs to, whether or not that principal still resolves to a caller. → `principal`. |
| `principal_kind` | text, `principal_kind` | yes | The label the template's authorisation matrix uses for the caller: the credential kind, and for a token or an MCP grant whether it carries write. A refused token is labelled by what its grant carries, before any role narrows it. Null: none. |
| `principal_subject` | text | yes | The credential's id (a session id, a token id). Never the secret. Null: none. |
| `client_address` | text | yes | The client address, believed from a forwarded header only behind a configured trusted proxy (rule 22). Null: not known. |
| `target` | text | yes | The template of the route the request matched (`/auth/tokens/{token_id}`), or `unrouted` when none did; for work no request started, the operation's own name (`startup`, `maintenance prune-audit`, a recovery command). Never a path as a caller sent it (rule 20). Null: none. |
| `detail` | varchar(500) | yes | A short structured note. An ingress refusal's names the request's method only when the server declares it, and `undeclared` otherwise, never the text sent (rule 20), so it always fits. Null: none. |

Standard columns: `id`.

Keys and constraints, beyond the standard ones:

- `ck_security_event_event_type_shape`: `event_type ~ '^[a-z]+(\.[a-z_]+)+$'`. The format of the open vocabulary.

Indexes: `ix_security_event_occurred_at` (`occurred_at`); `ix_security_event_event_type` (`event_type`); `ix_security_event_tenant_id` (`tenant_id`).

None of these tables is portable (rule 21). An export never includes them, so an
export cannot be a credential dump and an import cannot forge a session or a token.

### Settings by scope

The brief splits settings by scope "even while there's only one tenant". Each setting
has one home. The owner confirmed the placement of locale, time zone, reference
currency and interface language on 2026-11-21 (Q2):

| Setting | Scope | Held in |
| --- | --- | --- |
| Sign-in mode and the OIDC provider | Instance | The environment |
| Base URL, allowed hosts and origins, trusted proxies | Instance | The environment (rule 22) |
| Signing and encryption keys | Instance | The environment |
| Mail transport | Instance | The environment |
| Backup target and its credentials | Instance | The environment |
| Backup schedule and how many to keep | Instance | `instance_settings` |
| Interface language | Instance | `instance_settings`, as the template has it |
| Date style and hour cycle | Instance | `instance_settings`, as the template has it |
| Formatting locale, time zone | Tenant | `tenant_settings` |
| Reference currency | Tenant | `tenant_settings` |
| Asset-tag prefix, number length, auto-increment and next number | Tenant | `tenant_settings` |
| Which kinds use asset tags | Tenant | `tenant_settings`, one setting for each kind. `sections.asset_tags_in_use` says so for one section, and `categories.asset_tags_in_use` for one category |
| Digest schedule, and the "coverage ending" window | Tenant | `tenant_settings` |
| Sections and categories | Tenant | `sections`, `categories` |
| Field definitions (and M2's field groups) | Tenant | `fields` |
| Notification targets | Tenant | `notification_targets` |

- An instance setting stays in the environment when the process needs it before it can
  reach the database, or when it is a secret. A secret in a table would travel in
  every database backup.
- **The interface language is instance-scoped** because the sign-in and claiming pages
  are shown before any tenant is known. Reading it from "the tenant's settings" there
  would be assuming there is one tenant (rule 15).
- **Date style and hour cycle stay where the template has them.** They would sit more
  naturally beside the formatting locale. Moving them to `tenant_settings` when a
  second tenant needs its own is two added columns and a copy.

#### `instance_settings`

*Instance-scoped.* The instance-scoped settings that live in the database: one row, created by revision 001. The first three columns are as built by the starter template. The backup columns are added for M1. Settings the process needs before it can reach the database, and every secret, stay in the environment (Settings by scope).

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `id` | integer | no | Always 1. The singleton's own key, not a tenant's or a principal's. |
| `interface_language` | text | no | BCP 47 tag of the interface language. Instance-scoped because the sign-in and claiming pages are shown before any tenant is known. |
| `date_style` | text, `date_style` | no | How dates render. |
| `hour_cycle` | text, `hour_cycle` | no | 12- or 24-hour clock. |
| `backup_frequency` | text, `backup_frequency`, default `'daily'` | no | How often the scheduled backup runs. |
| `backup_time_utc` | time, default `'03:00'` | no | When, in UTC. The instance has no time zone of its own. |
| `backup_keep` | integer, default `14` | no | How many backups the target keeps. |

Standard columns: `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `ck_instance_settings_singleton`: `id = 1`. One row.
- `ck_instance_settings_backup_keep_positive`: `backup_keep > 0`. At least one backup is kept.

#### `tenant_settings`

*Tenant-owned.* A tenant's settings: one row per tenant, created with the tenant. Every one of these is read from here even while there is one tenant. The starter template creates no tenant setting, so this table is new in revision 001.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `tenant_id` | uuid | no | The tenant key, and the primary key. → `tenant`. |
| `formatting_locale` | text, default `'en-AU'` | no | BCP 47 tag for dates, numbers and money. Separate from the interface language on purpose. |
| `time_zone` | text, default `'UTC'` | no | IANA zone name. It decides what "today" is for a live event. |
| `reference_currency` | text | yes | ISO 4217 code. The default for new entries and the currency of new conversion snapshots. Changing it never restates a stored amount (rule 7). Null: nobody has chosen one, because the tenant has no administrator yet. Never a default (rule 6). |
| `asset_tag_auto` | boolean, default `true` | no | Whether a new record of a kind that uses tags gets the next number. |
| `asset_tags_systems` | boolean, default `true` | no | Whether devices and assemblies use asset tags. |
| `asset_tags_parts` | boolean, default `false` | no | Whether parts use asset tags. |
| `asset_tags_accessories` | boolean, default `false` | no | Whether accessories use asset tags. |
| `asset_tags_expansions` | boolean, default `false` | no | Whether expansions use asset tags. |
| `asset_tag_prefix` | text, default `''` | no | For example `LAB`. Empty: no prefix. |
| `asset_tag_digits` | smallint, default `5` | no | Zero-filled number length. |
| `asset_tag_next` | bigint, default `1` | no | The next number to try. A row, not a sequence, so a rolled-back preview gives its numbers back. |
| `digest_frequency` | text, `digest_frequency`, default `'weekly'` | no | How often the digest is sent. |
| `digest_weekday` | smallint, default `1` | no | ISO weekday for a weekly digest (1 is Monday). |
| `digest_time` | time, default `'08:00'` | no | When, in the tenant's time zone. |
| `coverage_window_days` | integer, default `90` | no | How far ahead "coverage ending" looks. |

Standard columns: `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `pk_tenant_settings`: primary key (`tenant_id`).
- `ck_tenant_settings_reference_currency_code`: `reference_currency ~ '^[A-Z]{3}$'`. An ISO 4217 code.
- `ck_tenant_settings_asset_tag_digits_range`: `asset_tag_digits BETWEEN 1 AND 12`. A sane zero-fill.
- `ck_tenant_settings_asset_tag_next_positive`: `asset_tag_next >= 1`. Tag numbers start at 1.
- `ck_tenant_settings_digest_weekday_range`: `digest_weekday BETWEEN 1 AND 7`. An ISO weekday.
- `ck_tenant_settings_coverage_window_positive`: `coverage_window_days > 0`. A window has a length.

`tenant_settings` has no `id`: its tenant is its key, so there cannot be two rows of
settings for one tenant. Revision 001 seeds the default tenant's row with `en-AU`,
`UTC` and no reference currency. The four `asset_tags_…` settings take their
defaults, on every tenant's row, when revision 002 adds them
([Which kinds use tags](#which-kinds-use-tags)).

**The reference currency is one somebody chose** (the owner's decision on #58,
2026-12-01). No setting, template line or column default names a currency, so an
installation cannot hold one by accident.

- **Before the first claim it is null.** The seeded row has none, and nothing can be
  recorded under it: with no administrator there is no principal to enter an amount.
- **The first claim writes it.** The operation that creates a tenant's first
  administrator writes the code that whoever claims chose, in the same transaction,
  after the write gate, to that tenant's row and no other. There are three such
  paths, and each refuses a claim that names no currency: the setup form
  (`POST /auth/setup`), the first provider sign-in in OIDC mode (the choice rides on
  [`oidc_login`](#oidc_login)), and the host-side `recovery reset-password` when it
  claims an unclaimed instance (`--reference-currency`, required exactly then).
- **Nothing else writes it.** An OIDC rebind, a recovery reset on a claimed instance
  and a sign-in never ask and never write. No migration writes it: revision 003
  changes whether the column may be null and touches no stored value, and no later
  revision rewrites a stored one (`tests/test_schema_seeds.py`). A screen that shows
  and changes it is a later issue, and that change will restate no stored amount
  (rule 7).
- **Nothing writes it back to null.** The service has no operation that clears it.
  Invariant S17 is the stored-state rule: a tenant with an administrator has a
  reference currency.
- **One predicate for every writer.** The service trims the submitted code, accepts
  exactly three of the letters A to Z, in either case, and stores them upper-cased:
  the shape the check holds. The letters are matched before the upper-casing, so a
  letter outside A to Z that upper-cases into it (a dotless i, a long s) is refused,
  and nothing is stored that nobody typed. Whether the three letters are a currency
  ISO 4217 lists is not checked anywhere in this schema, for any currency column. The
  setup form offers the browser's own list of currencies, so the ordinary path cannot
  mistype one. The browser restates the predicate, and one fixture holds both sides
  to it. The same predicate speaks for a claim that names none: left out, null, empty
  and blank are one refusal, the service's, through every path. No request schema
  holds a presence rule of its own for the field.
- **It is an audited write.** One `audit_log` row about the settings: an `update` of
  `tenant_settings`, with the row before and after
  ([The audit log](#the-audit-log-rule-17)). The form
  and the provider sign-in write it as `ui`, by the new principal, under the session
  the claim opens. The recovery command writes it as `host`, with no principal.
- **A database an earlier revision 001 built** holds the currency that revision
  seeded from the environment, `AUD` unless the operator set another. It is left
  alone: a claimed instance keeps what it has and is never asked. An unclaimed one is
  asked like any other, and the first claim's choice replaces the seeded value, which
  nobody could have recorded anything under.

#### `backup_runs`

*Instance-scoped.* One run of the scheduled backup, which covers the database and the attachments. The attention view reads this table for "failed" and "overdue". New in revision 001: the starter template has no such table.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `started_at` | timestamptz, default `now()` | no | When the run began. |
| `finished_at` | timestamptz | yes | Null: still running, or the process died before it could say. |
| `status` | text, `backup_status` | no | Where the run stands. |
| `size_bytes` | bigint | yes | Null: not known, because the run has not succeeded. |
| `error` | text | yes | What went wrong, without any credential. Null: nothing did. |

Standard columns: `id`.

Keys and constraints, beyond the standard ones:

- `ck_backup_runs_finished_when_done`: `(status = 'running') = (finished_at IS NULL)`. A finished run has an end.
- `ck_backup_runs_finished_not_before_started`: `finished_at >= started_at`. A run does not end before it began.
- `ck_backup_runs_no_error_when_succeeded`: `status <> 'succeeded' OR error IS NULL`. A run that succeeded has no error.
- `ck_backup_runs_size_when_succeeded`: `size_bytes IS NULL OR status = 'succeeded'`. Only a run that succeeded has a size.
- `ck_backup_runs_size_non_negative`: `size_bytes >= 0`. A size is not negative.

Indexes: `ix_backup_runs_started_at` (`started_at`).

Backups are instance-scoped because one backup covers the whole database and every
attachment. The attention view shows a failed or overdue backup to every tenant's
administrator, through a per-tenant alert with no subject
([Attention](#attention-notifications-and-the-audit-log)).

## Reference records

The records that items refer to. All are tenant-owned, and none is ever deleted once
something refers to it: each has `archived_at`, which removes it from pickers and
leaves every link intact (rule 4).

#### `people`

*Tenant-owned.* Someone who can own, use or borrow things. A person signs in only if linked to a membership.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `name` | text | no | The person's name. |
| `membership_id` | uuid | yes | The membership this person signs in with. Null: the person has no sign-in. → `membership`. |
| `notes` | text | yes | Null: none. |
| `archived_at` | timestamptz | yes | Set when the person is retired from pickers. Null: current. Never deleted once history names them (rule 4). |

Standard columns: `id`, `tenant_id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `uq_people_tenant_id_membership_id`: unique (`tenant_id`, `membership_id`). One person per membership.

#### `places`

*Tenant-owned.* The place hierarchy: site, then room, then rack, shelf or box. A supplier's premises or another household is a site.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `parent_id` | uuid | yes | The place this one is in. Null: a top-level place. → `places`. |
| `name` | text | no | The name within its parent. |
| `kind` | text, `place_kind` | no | What sort of place. |
| `notes` | text | yes | Null: none. |
| `archived_at` | timestamptz | yes | Set for a historical place, such as a previous address. Null: current. |

Standard columns: `id`, `tenant_id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `uq_places_path`: unique (`tenant_id`, `parent_id`, `lower(name)`), nulls not distinct. Sibling names are unique, so a place path is unique within a tenant (rule 15). Nulls are not distinct, so two top-level places cannot share a name.
- `ck_places_not_own_parent`: `parent_id <> id`. The one-row loop.

**Place paths.** The brief requires place paths to be unique within a tenant. A path is
the names from the top place down, so it is unique exactly when sibling names are.
`uq_places_path` holds that, with nulls not distinct so that two top-level places
cannot share a name. *Rejected: a stored `path` column with a unique index.* It would
be a second copy of the tree that a rename has to rewrite for every descendant.
Moving a place under one of its own descendants is refused by a service check under
the write gate: the same walk-up as containment's, on a tree that is a handful of rows
deep.

A place is anywhere an uninstalled item can be: a shelf, a rack, another household, or
a supplier's premises while an item is out on a claim ("With Example Computers"). A
position within a place (a rack unit) is on the placement, not the place.

#### `sections`

*Tenant-owned.* A separate inventory with its own lists, categories and feature set. Revision 001 creates Devices for the default tenant. M2 adds Infrastructure as a row, not as a schema change.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `key` | text | no | A stable slug, such as `devices`. |
| `name` | text | no | The display name. |
| `system_features` | boolean | no | Whether items here get roles, the building stage, assemblies and *used with* links. |
| `default_primary_assignee` | text, `assignee_kind` | no | What a new item's primary assignee defaults to: a person (Devices) or a place (Infrastructure). |
| `asset_tags_in_use` | boolean | yes | Whether items in this section use asset tags. Null: the section has no say, and the setting for the item's form decides. A category's own value comes first. |
| `sort_order` | integer, default `0` | no | Position in the section switcher. |
| `archived_at` | timestamptz | yes | Null: current. |

Standard columns: `id`, `tenant_id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `uq_sections_tenant_id_key`: unique (`tenant_id`, `key`). One section per key in a tenant.

#### `categories`

*Tenant-owned.* A section's categories: descriptions and filters such as "NVMe drive" or "monitor". A category can also say whether its items use asset tags, whatever the setting for their form says.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `section_id` | uuid | no | The section the category belongs to. → `sections`. |
| `name` | text | no | The category name. |
| `asset_tags_in_use` | boolean | yes | Whether items in this category use asset tags. Null: the category has no say, and its section's value decides, then the setting for the item's form. |
| `archived_at` | timestamptz | yes | Null: current. |

Standard columns: `id`, `tenant_id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `uq_categories_tenant_id_section_id_id`: unique (`tenant_id`, `section_id`, `id`). The target of the three-column key from `items`, which holds an item's category to the item's own section.
- `uq_categories_name`: unique (`tenant_id`, `section_id`, `lower(name)`). One category per name in a section.

**Sections (rule 12).** `items.section_id` is not null, so an item is in exactly one
section. A category belongs to a section, and the three-column key from `items` holds
an item's category to the item's own section, so a switch category cannot be put on
something in Devices. What a section offers is columns on its row
(`system_features`, `default_primary_assignee`), so M2's Infrastructure section and
any section an instance adds are rows, not schema.

#### `parties`

*Tenant-owned.* An outside party: a seller, a marketplace, a manufacturer, a coverage provider or a claim counterparty. One table, because the same business is often several of these. This is rule 4's "supplier".

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `name` | text | no | The party's name. |
| `url` | text | yes | Null: none recorded. |
| `notes` | text | yes | Null: none. |
| `archived_at` | timestamptz | yes | Null: current. Never deleted once history names it. |

Standard columns: `id`, `tenant_id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `uq_parties_name`: unique (`tenant_id`, `lower(name)`). One party per name, compared without case, so a typo cannot quietly make a second one.

**Seller, marketplace and manufacturer are separate parties** by being separate
columns that point here: `acquisitions.seller_party_id`,
`acquisitions.marketplace_party_id`, `products.manufacturer_party_id`. "Bought on a
marketplace" never stands in for who sold it.

**Seller type is on the acquisition, not on the party.** The brief records it "on each
acquisition", and that is also the safer place: rights depend on what the seller was
for that sale, and a type on the party would let a later edit rewrite what an old
purchase says.

#### `products`

*Tenant-owned.* Shared model information, reused by many items. Editing a product never rewrites an item's history.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `manufacturer_party_id` | uuid | yes | The maker. Null: not recorded. → `parties`. |
| `name` | text | no | The model name. |
| `model_number` | text | yes | Null: none recorded. |
| `default_category_id` | uuid | yes | Pre-fills a new item's category. Null: no default. → `categories`. |
| `end_of_life_on`, `end_of_life_on_latest`, `end_of_life_precision` | dated fact | yes | When the maker stops supporting the model. Unknown: not recorded. |
| `notes` | text | yes | Null: none. |
| `archived_at` | timestamptz | yes | Null: current. Never deleted once an item uses it. |

Standard columns: `id`, `tenant_id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `uq_products_identity`: unique (`tenant_id`, `manufacturer_party_id`, `lower(name)`, `lower(model_number)`), nulls not distinct. One product per maker, name and model number. Nulls are not distinct.

#### `product_slots`

*Tenant-owned.* What a model can physically take: one row per bay, port or socket. A "2 × SFP+" model has two rows.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `product_id` | uuid | no | The model. → `products`. |
| `name` | text | no | For example `M.2 slot 2` or `Bay 3`. |
| `slot_type` | text | yes | A free-text type key such as `m2-2280` or `sfp+`, compared with a part's form factor to warn, never to block. Null: untyped, so no fit warning is possible. |
| `sort_order` | integer, default `0` | no | Display order. |
| `archived_at` | timestamptz | yes | Null means current. An archived slot is no longer offered for new items. |

Standard columns: `id`, `tenant_id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `uq_product_slots_name`: unique (`tenant_id`, `product_id`, `lower(name)`). Slot names are unique on a model.

#### `fields`

*Tenant-owned.* A field definition. In M1 these are the typed product specifications (capacity, interface, form factor, rated endurance). M2's stackable field groups extend this table and do not replace it (Later milestones).

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `key` | text | no | A stable key, such as `capacity`. |
| `label` | text | no | The display label. |
| `description` | text | no | What the field means and which values are valid. MCP exposes it. |
| `target` | text, `field_target` | no | What carries the value. `product` in M1. |
| `data_type` | text, `field_data_type` | no | The value's type. |
| `unit` | text | yes | The default unit for a number. Null: the field has no unit. |
| `options` | jsonb | yes | The allowed values of a `select` field. Null: not a select. |
| `archived_at` | timestamptz | yes | Null: current. |

Standard columns: `id`, `tenant_id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `uq_fields_key`: unique (`tenant_id`, `target`, `key`). One field per key and target.
- `uq_fields_tenant_id_id_data_type`: unique (`tenant_id`, `id`, `data_type`). The target of the three-column key from `product_field_values`, which holds a value to its field's type.
- `ck_fields_options_for_select`: `(data_type = 'select') = (options IS NOT NULL)`. Only a select has options.
- `ck_fields_options_is_a_list`: `CASE WHEN options IS NULL THEN true WHEN jsonb_typeof(options) = 'array' THEN jsonb_array_length(options) > 0 AND NOT jsonb_path_exists(options, 'strict $[*] ? (@.type() != "string")') ELSE false END`. The options are a JSON array with at least one element, and every element is a string. The path is in strict mode: lax mode unwraps a nested array and tests its elements instead, so it would pass `["one", ["two"]]`.
- `ck_fields_unit_for_number`: `unit IS NULL OR data_type = 'number'`. Only a number has a unit.

#### `product_field_values`

*Tenant-owned.* One specification value of one product. No row means the value was never recorded, which is not the same as zero or "no" (rule 6).

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `product_id` | uuid | no | The model. → `products`. |
| `field_id` | uuid | no | The field. Held to the field's type by a three-column key. |
| `data_type` | text, `field_data_type` | no | The field's type, repeated here so that the key below holds it equal to `fields.data_type` and the check below can read it. |
| `value_text` | text | yes | Set for `text` and `select`. |
| `value_number` | numeric | yes | Set for `number`. Not money: money is never numeric (rule 7). |
| `value_unit` | text | yes | The unit as entered, such as `TB`. Null: the number has no unit, or the value is not a number. |
| `value_bool` | boolean | yes | Set for `yes_no`. |
| `value_date` | date | yes | Set for `date`. |

Standard columns: `id`, `tenant_id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `uq_product_field_values_product_field`: unique (`tenant_id`, `product_id`, `field_id`). One value per field on a product.
- `fk_product_field_values_field_id_fields`: (`tenant_id`, `field_id`, `data_type`) → `fields` (`tenant_id`, `id`, `data_type`). The value's type is its field's. A field's type cannot be changed while it has values, and a value cannot be moved to a field of another type.
- `ck_product_field_values_one_value`: `num_nonnulls(value_text, value_number, value_bool, value_date) = 1`. Exactly one typed value.
- `ck_product_field_values_value_matches_type`: `(data_type IN ('text', 'select') AND value_text IS NOT NULL) OR (data_type = 'number' AND value_number IS NOT NULL) OR (data_type = 'yes_no' AND value_bool IS NOT NULL) OR (data_type = 'date' AND value_date IS NOT NULL)`. The one value is in the column its type names.
- `ck_product_field_values_unit_with_number`: `value_unit IS NULL OR value_number IS NOT NULL`. A unit belongs to a number.

**Specifications.** M1 needs typed product specifications with units: capacity,
interface, form factor, rated endurance. M2 brings stackable custom field groups. So
that M2 needs no rework, M1's specifications are already field definitions plus
values. M2 adds the groups, the item-level values and more data types beside them
([Later milestones](#later-milestones)). *Rejected: a `specifications` JSON column on
`products`.* M2 would have to migrate its contents into rows.

A number keeps the unit it was entered with (`4`, `TB`). Converting between units of
one kind for a calculation (total storage, a fit check) is the service's job, from a
table of units in code.

**A value has the type its field declares, and the database holds it.** A value row
repeats its field's `data_type`, a three-column key holds the two equal, and
`ck_product_field_values_value_matches_type` puts the value in the column that type
names. So a number field cannot hold text, a field's type cannot be changed while it
has values, and a value cannot be moved to a field of another type. Whether a `select`
value is one of its field's options is invariant S15: the options are a list on
another row, which no constraint can read.

A system's specification is never stored. It is derived on read from the product
values of what is installed now, and the answer names the parts it came from (rule 9).

## Items, sections and asset tags

#### `items`

*Tenant-owned.* One individually tracked physical object, or one assembly. This is the only table a device, an assembly, a part, an accessory, an expansion or a kit is ever a row in. There is no systems table (rule 13).

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `section_id` | uuid | no | The one section the item belongs to (rule 12). → `sections`. |
| `category_id` | uuid | yes | Null: uncategorised. Held to the item's own section by a three-column key. |
| `form` | text, `item_form` | no | A complete device, an assembly, a part, an accessory or an expansion. Set when the item is created. Nothing that happens changes it, and one recorded wrongly is corrected (rule 4). |
| `product_id` | uuid | yes | The model. Null: no model recorded, and always null for an assembly. → `products`. |
| `name` | text | yes | A system's name, such as ATLAS. Null: unnamed. |
| `serial` | text | yes | Null: none recorded. Whether the hardware has no serial or nobody typed it in is not distinguished, and nothing in M1 depends on the difference. |
| `unit_count` | integer, default `1` | no | 1 for a single unit. More than 1 makes the item a kit of that many identical units, tracked as one item. |
| `stage` | text, `item_stage` | no | Lifecycle stage. |
| `disposition` | text, `item_disposition` | yes | How a disposed item went. Null: it is not disposed. |
| `condition` | text, `item_condition`, default `'unknown'` | no | Working, degraded, failed or unknown. Unknown is the default, never "working" (rule 6). |
| `visible_early` | boolean, default `false` | no | Lets household users see the record before it is in service (M3 reads it). |
| `last_verified_on` | date | yes | When someone last confirmed the item is where and what the record says. Null: never verified. |
| `original_purchase_on`, `original_purchase_on_latest`, `original_purchase_precision` | dated fact | yes | When the item was first sold at retail, by anyone. Unknown: not recorded. |
| `manufactured_on`, `manufactured_on_latest`, `manufactured_precision` | dated fact | yes | When the item was made. Unknown: not recorded. |
| `notes` | text | yes | Null: none. |

Standard columns: `id`, `tenant_id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `uq_items_tenant_id_id_form`: unique (`tenant_id`, `id`, `form`). The target of the three-column keys from `installations`, `links` and `role_periods`, which hold the form a row repeats to the item's own.
- `fk_items_category_id_categories`: (`tenant_id`, `section_id`, `category_id`) → `categories` (`tenant_id`, `section_id`, `id`). The category is one of the item's own section's. Moving an item to another section has to change or clear its category in the same statement.
- `ck_items_unit_count_positive`: `unit_count >= 1`. A kit has at least two units, and anything else has one.
- `ck_items_kit_is_a_part`: `unit_count = 1 OR form = 'part'`. Only a part can be a kit.
- `ck_items_assembly_has_no_identity`: `form <> 'assembly' OR (serial IS NULL AND product_id IS NULL AND unit_count = 1 AND original_purchase_precision = 'unknown' AND manufactured_precision = 'unknown')`. An assembly has no serial, model or purchase of its own. Its case is a part installed in it (rule 13).
- `ck_items_building_is_for_assemblies`: `stage <> 'building' OR form = 'assembly'`. The building stage is for assemblies only.
- `ck_items_disposition_matches_stage`: `(stage = 'disposed' AND disposition IS NOT NULL) OR (stage <> 'disposed' AND disposition IS NULL)`. A disposed item says how it went. Nothing else has a disposition.

Indexes: `ix_items_section_stage` (`tenant_id`, `section_id`, `stage`); `ix_items_serial` (`tenant_id`, `serial`); `ix_items_product_id` (`tenant_id`, `product_id`); `ix_items_name` (`tenant_id`, `lower(name)`).

### One table for everything physical

A complete device, an assembly, a part, an accessory, an expansion and a kit are all
rows of `items`, and a system is not a row anywhere else (rule 13). "System" is what
the interface calls a device or an assembly: something with a name, a role and things
installed in or used with it. A smartphone or a tablet is a system like any other, and
only the menu lists those two roles apart. Because there is no second table, a device
cannot be listed twice, and no record can shadow the device it describes.

`form` is the one structural distinction. It says what an item can be part of and what
can be part of it, and nothing else: an item of any form has purchases, coverage,
attachments and history like every other.

| Form | Is | Differs in |
| --- | --- | --- |
| `device` | A complete device: ORION, pve02, a laptop, a smartphone, a switch | A root: never installed in anything. Takes parts. May have a role. |
| `assembly` | A built system with no serial or purchase of its own: ATLAS, the new PC | A root, like a device. `ck_items_assembly_has_no_identity`. May be in the `building` stage. Contributes no cost of its own, which is "nothing to count", not "unknown" ([Lineage and cost](#lineage-and-cost)). The service refuses to fund one from an acquisition line. |
| `part` | Something that goes inside: a drive, a case, a motherboard, a kit | The only form that is installed. Takes parts of its own. May be a kit. |
| `accessory` | Equipment used with systems: a monitor, a keyboard, speakers, a USB drive | Never installed, and nothing is installed in it. *Used with* any number of systems, or with none. |
| `expansion` | Hardware that takes parts and is attached to a system: an eGPU dock, a drive enclosure | Never installed. Attached to at most one system at a time. Takes parts whether or not it is attached. Its cost is its own subtotal, never part of its host's. |

**A form does not depend on a link.** A monitor used with nothing is an accessory. A
dock that has been unplugged is an expansion, with its contents: a spare, like any item
not in use. Revision 001's document called an expansion "any item with an open
*attached to* link", so a detached dock was nothing in particular, and an accessory was
a device that happened to have *used with* links. The owner made both forms on
2026-11-29.

**Which of the three it is** follows the brief's tests. Something that goes inside a
machine is a part. Something that takes parts and changes what the machine is, from
outside it, is an expansion: a dock, in the brief's sense, is one. Anything else that
is used with a machine is an accessory, and that includes the power adaptor that came
with it, if it is recorded at all. An accessory is an end of no *powered by* link, so
what a *powered by* link names as its source is a device or a part: a PoE switch, a
UPS, a PoE injector.

**Serials are not unique.** Two makers can issue the same serial, and plenty of
hardware has none. `ix_items_serial` serves search and reconciliation, where a serial
match is only ever a proposal to confirm (rule 14).

A **kit** is a part with `unit_count` above 1, and is one item.
Splitting a kit into tracked units is M2's (#16): units that might be moved or claimed
separately are recorded as separate items when they are bought.

An installed item's assignment and support are its root's
([Ownership, assignment, support and roles](#ownership-assignment-support-and-roles)).

### What may go in what

Rule 1 limits the shape of containment: a tree, with no loop. This table limits the
forms. Revision 001's document said "anything can be installed in anything that is not
itself", which five forms make too loose (the owner's answers of 2026-11-30).

| Form | Installed in | What is installed in it | In a *used with* link | In an *attached to* link | In a *reserved for* link |
| --- | --- | --- | --- | --- | --- |
| `device` | Nothing: it is a root | Parts | The system the accessory is used with | The host the expansion is attached to | Neither end |
| `assembly` | Nothing: it is a root | Parts | The system the accessory is used with | The host the expansion is attached to | The build the part is held for |
| `part` | A device, an assembly, an expansion or another part | Parts | Neither end | Neither end | The part that is held |
| `accessory` | Nothing, ever | Nothing | The equipment that is used | Neither end | Neither end |
| `expansion` | Nothing: it is attached | Parts | Neither end | The expansion that is attached | Neither end |

**An accessory is an end of a *used with* link and of no other link** (the owner's
answer of 2026-11-30 on PR #40). What an accessory is plugged into is not recorded:
not which hub, switch or port, and not a chain of them. A USB switch is one more
accessory beside the keyboard and the mouse, each *used with* the systems it serves.

The other three link types (*connected to*, *uplinks to*, *powered by*) have one rule
about forms, which is that one: neither end is an accessory. Each says where a plug
goes, and either end is otherwise whatever has the plug or the port, such as a cable,
which is a part. What M2's Infrastructure section allows at their ends beyond that is
M2's to say.

**Every cell that refuses, and what holds it:**

| Refused | Held by |
| --- | --- |
| Installing a device, an assembly, an accessory or an expansion in anything | `ck_installations_only_a_part_is_installed`, through `fk_installations_item_id_items` |
| Installing anything in an accessory | `ck_installations_nothing_in_an_accessory`, through `fk_installations_parent_item_id_items` |
| A *used with* link from anything but an accessory, or to anything but a device or an assembly | `ck_links_ends_by_type`, through `fk_links_from_item_id_items` and `fk_links_to_item_id_items` |
| An *attached to* link from anything but an expansion, or to anything but a device or an assembly | The same check and keys |
| A *reserved for* link from anything but a part, or to anything but an assembly | The same check and keys |
| An accessory at either end of a *connected to*, *uplinks to* or *powered by* link | The same check and keys |
| A port named on a *used with* link | `ck_links_ports_by_type`, as in revision 001 |
| A role on anything but a device or an assembly | `ck_role_periods_role_is_for_a_system`, through `fk_role_periods_item_id_items` |

**The form is repeated on the row, and a key holds the copy.** A check constraint reads
one row, and a form is on another. So an installation repeats the form of its item and
of its parent (`item_form`, `parent_form`), and a link repeats the form at each end
(`from_form`, `to_form`). A role period repeats its system's (`item_form`). Each is the
third column of that row's key to `items`, whose target is
`uq_items_tenant_id_id_form`, so the database holds the copy to the item's own form,
as it holds `product_field_values.data_type` to its field's. The checks read the copy,
on open rows and closed rows alike. The keys are `ON UPDATE CASCADE`, so a corrected
form reaches every copy ([A form never changes](#a-form-never-changes)). A writer does not choose it: the service reads the form from the item, under
the write gate, with the rest of the state it decides from.

*Rejected: a service check alone.* That is what revision 001's document had for the two
rules money depends on, as invariants S4 and S5. A key holds the same rules against
every writer, a correction and a changeset's confirm included, with nothing to remember.
*Rejected: a trigger that reads the item.* A second implementation, in a second
language ([the introduction](#serialbox-schema) says why there are none).

What follows from the table:

- **A device is a root, and so is an assembly.** Neither is ever installed in
  anything. A blade chassis is the device, and its blades are parts in its slots, with
  their own parts under them.
- **The root of a tree is a device, an assembly, an expansion or a loose part.** An
  accessory is never in a tree at all.
- **Nothing at either end of an attachment is installed, and nothing is an expansion
  and a host at once.** Revision 001's document held these as S4 and S5. Now an
  expansion and its host are forms that are never installed, and an expansion is never
  a form a host can be, so the keys hold both
  ([The invariants](#the-invariants)).
- **An accessory's ports are not recorded.** Nothing is installed in an accessory, a
  *used with* link names no port, and no other link reaches one, so nothing could
  occupy a slot of an accessory. An accessory is given no `item_slots` rows, whatever
  its product lists, and no writer adds one ([Slots](#slots)). A form corrected to
  `accessory` is refused while the item has a present slot
  ([A form never changes](#a-form-never-changes)).
- **A system is always a root,** so a *used with* or *attached to* link can no longer
  point at something inside a system.
- **A section without system features** has no assemblies and no *used with* links, so
  it has no use for an accessory. What it refuses is M2's to build
  ([left for M1](#what-is-not-in-this-list) lists it).

### A form never changes

A form is set when the item is created, and nothing that happens to the hardware
changes it. There is no "kind changed" event. A tablet that ends its days as a wall
display is still a device. What it is doing is its role, which is dated and can change
or end.

**A form recorded wrongly is corrected, on the same record** (the owner's decision of
2026-11-30, which replaced an earlier answer: remove the record and create it again).
`form` is an identity field, so the change is an `amended` correction of the item's
row (rule 4) and never an event. The record keeps its id, its asset tag, its
acquisition, its coverage and its history.

- **The correction row** is of `entity_type` `items`, with the item as `entity_id` and
  `item_id`. `before` and `after` are the item's row, so they hold the old form and the
  new, and `reason` says why the first was wrong.
- **It is refused while anything depends on the old form:** a row the new form could
  not have. That is an installation of the item where the new form is not a part, an
  installation in it where the new form is an accessory, a link the new form may not
  be that end of, and a role where the new form is not a device or an assembly
  ([What may go in what](#what-may-go-in-what)). The administrator clears those first,
  each by its own operation or correction, and the refusal names what is in the way.
- **An accessory has no present slots** (#41). A correction to `accessory` is also
  refused while the item has an `item_slots` row whose `removed_at` is null: a device
  recorded with its ports, then corrected, would otherwise keep them. Each is cleared
  first, like the rows above: a slot that was on the hardware and is gone is ended
  (`removed_at` set), and one recorded in error is taken out by a `removed`
  correction, which the slot keys refuse while any installation or link, open or
  closed, still names it. A slot whose `removed_at` is set stays, under any form: it
  is not a port the item has now, and nothing deletes a row that history may point at.
  No key holds this, because `item_slots` repeats no form: the service does
  ([left for M1 by #38](#what-is-not-in-this-list)).
- **What the new form can have stays.** ATLAS recorded as a device and corrected to an
  assembly keeps its parts installed, its accessories and its role: nothing about
  them depended on which of the two it was.
- **A closed row counts as an open one does.** If the thing was really an accessory,
  it was never installed in anything, and a closed installation that says it was
  describes something that did not happen. It is removed by a correction of its own
  first. The table holds for history as it holds for the present, so a backdated
  installation of a device is refused like a current one.
- **The item's own row has to fit the new form too:** an assembly has no serial and no
  product, and only a part is a kit (`ck_items_assembly_has_no_identity`,
  `ck_items_kit_is_a_part`).
- **A tag already recorded stays.** If the corrected kind does not use tags, the tag
  is read-only from then on, as any tag recorded on such a kind is
  ([Which kinds use tags](#which-kinds-use-tags)).

**How the copies follow.** An installation, a link and a role period each repeat the
form of the item they name. The five keys that hold those copies are
`ON UPDATE CASCADE`, the only keys in the schema that act on an update
([Appendix B](#keys-that-follow-a-corrected-form)). Correcting `items.form` therefore
updates every copy in the same statement, on open and closed rows alike, and the four
checks then read the new value on each of those rows. So the database itself refuses a
correction that would leave a row the table does not allow, by the check that holds
that cell, and a correction that goes through leaves no copy behind.

*Rejected: keys that refuse the update.* Revision 002 was first written that way. With
a closed installation or a closed link naming the item, its form could then never be
corrected at all, because history is never deleted. *Rejected: checks that bind open
rows only.* The correction would pass over closed rows untouched, but so would a
backdated installation of a device, and the table would stop holding for history.

**What the database does not hold.** The keys keep each copy equal to the item's form.
They do not keep the form from changing: an update of `items.form` that the checks
allow is accepted. That a form changes only through a correction is the service's
rule, for every writer: no request model, MCP tool or CSV column writes `form` on an
existing item, and an import row that proposes to update a record it found and gives
another form than that record's is refused in the preview, naming the field and the
rule (rules 16, 20 and 21). In a draft a form can still be edited, because a draft is
not a record yet (rule 4).

**An older archive leaves a corrected form alone** (#41). A row of a Serialbox archive
whose id is already present in the caller's tenant is that record, and is skipped
before any of its fields is read as a write ([External references](#external-references),
by the id). So an archive taken before a correction, imported after it, finds each
record and writes nothing: the corrected form stays, and the row is not refused for
the form it carries. The refusal above is for a row that proposes to update a record
it matched, such as a converted sheet's row found by its pair. The importer never
writes a form back, by either path: it does not correct a form.

**The operation** is M1's ([left for M1](#what-is-not-in-this-list)). It takes the
write gate before it reads what depends on the form (rule 18), reads the item, its
installations in both directions, its links at both ends and its role periods, refuses
with the first thing in the way, and otherwise writes the item's row, the correction
and the audit rows in one transaction. Each row whose copy followed gets its audit
row like any other row written (rule 17).

### Stage, condition, placement and claim progress (rule 3)

The four facts the brief keeps apart are in four places, and no column combines them:

| Fact | Where |
| --- | --- |
| Lifecycle stage | `items.stage`, with `items.disposition` saying why an archived item is archived |
| Condition | `items.condition` |
| Placement | An open `installations` row, or an open `placements` row |
| Claim progress | `claims.status` |

A drive that is failed, installed in pve02 and waiting on a claim is three ordinary
rows. Nothing here is called `status` on an item, and no value of one of these implies
a value of another. The one coupling the schema enforces is inside lifecycle itself:
`ck_items_disposition_matches_stage`.

**Stages** are the brief's table, with "ordered / in transit" as two values because the
brief uses them as two states everywhere else:
`planned`, `ordered`, `in_transit`, `in_hand`, `building`, `in_service`, `retired`,
`disposed`. An item is **archived** when its stage is `retired` or `disposed`. That
predicate is written once, in the visibility rule (rules 10 and 11).

**Why stage and condition are columns, with events for their history.** An item always
has exactly one stage and one condition, and a not-null column says "exactly one"
better than a table of intervals can. Each change writes a `stage_changed` or
`condition_changed` event carrying the old and new values, in the same transaction, so
the column is the present and the events are the past.

**`visible_early`** and **`last_verified_on`** are plain columns. Each verification also
writes a `verified` event, so "last verified" has a history.

**Moving an item between sections** changes `section_id` (and, because of the
three-column key, its category) and writes a `section_changed` event naming both
sections. A change of role writes to `role_periods` and touches neither.

#### `item_slots`

*Tenant-owned.* The slots of one item. They are copied from the product's slots when the item is created or given a product, and can then be renamed, added to or removed on that item alone, when the hardware has been modified. Installations and link ends point here, never at `product_slots`, so editing a product never moves a part.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `item_id` | uuid | no | The item that has the slot. → `items`. |
| `product_slot_id` | uuid | yes | The product slot this was copied from. Null: added on this item. → `product_slots`. |
| `name` | text | no | For example `M.2 slot 2` or `Bay 3`. |
| `slot_type` | text | yes | As on `product_slots`. Null: untyped. |
| `sort_order` | integer, default `0` | no | Display order. |
| `removed_at` | timestamptz | yes | Set when the slot no longer exists on the hardware. Null: present. The row stays, because slot history points at it. |

Standard columns: `id`, `tenant_id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `uq_item_slots_tenant_id_item_id_id`: unique (`tenant_id`, `item_id`, `id`). The target of the three-column keys from `installations` and `links`, which hold a slot to the item it is on.
- `uq_item_slots_name`: unique (`tenant_id`, `item_id`, `lower(name)`) where `removed_at IS NULL`. Slot names are unique among an item's present slots.

### Slots

A product's current slots declare what the hardware can take. Archiving a product
slot leaves existing item slots intact. Each item gets its own copy of those
slots, because the brief lets a slot list be "edited or extended on an individual item
when the hardware has been modified", and because "editing a product never rewrites an
item's history": a part installed in "M.2 slot 2" must stay there whatever happens to
the product later. Installations and link ends point at `item_slots` only.

- Slots are created when an item is created with a product, or given one, unless the
  item is an accessory: nothing can occupy an accessory's port, so it has no slots. Adding a
  slot to a product offers it to that product's existing items, other than its
  accessories, and never moves anything. A slot is never added to an accessory by
  hand either, and a form is not corrected to `accessory` while the item has a present
  slot ([A form never changes](#a-form-never-changes)).
- An assembly has no product, so it has slots only if someone adds them.
- A slot is one position. "Several 3.5-inch bays" is several rows.
- `slot_type` is compared with the installed part's form factor to **warn, never
  block**.
- **Which bay is free?** A slot is free when no open installation has it as `slot_id`
  and no open link has it as `from_slot_id` or `to_slot_id`
  ([Typed links](#typed-links) gives the query).

#### `asset_tags`

*Tenant-owned.* The tag ledger: every asset tag that has ever been assigned to an item or is held by a draft. It is both the home of live tags and the reservation table, so one unique index holds a tag against live items, against other drafts and against reuse.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `tag` | text | no | The tag as written, such as `LAB00019`. |
| `state` | text, `asset_tag_state` | no | `reserved`: held by a draft changeset. `assigned`: an item's current tag. `retired`: an item's former tag, kept so it is never reused and an old label still resolves. |
| `origin` | text, `asset_tag_origin` | no | Allocated from the counter, or given explicitly (typed, or imported). |
| `item_id` | uuid | yes | The item the tag is or was on. Null: the tag is only reserved. → `items`. |
| `changeset_id` | uuid | yes | The draft holding the reservation. Null: the tag is not a reservation. Discarding the draft deletes the row and frees the tag. → `changesets`, `ON DELETE CASCADE`. |
| `changeset_local_id` | text | yes | The manifest's temporary id of the record the reservation is for. Null: not a reservation. |
| `retired_at` | timestamptz | yes | When the tag stopped being the item's current tag. Null: not retired. |

Standard columns: `id`, `tenant_id`, `created_at`.

Keys and constraints, beyond the standard ones:

- `uq_asset_tags_tag`: unique (`tenant_id`, `lower(tag)`). A tag is unique in a tenant, compared without case, across reserved, assigned and retired rows alike.
- `uq_asset_tags_current`: unique (`tenant_id`, `item_id`) where `state = 'assigned'`. An item has one current tag.
- `uq_asset_tags_one_per_draft_record`: unique (`tenant_id`, `changeset_id`, `changeset_local_id`) where `state = 'reserved'`. A draft record holds at most one reserved tag.
- `ck_asset_tags_tag_not_blank`: `btrim(tag) <> ''`. A tag has text.
- `ck_asset_tags_reserved_by_changeset`: `(state = 'reserved') = (changeset_id IS NOT NULL)`. A reservation belongs to a draft, and only a reservation does.
- `ck_asset_tags_reserved_has_no_item`: `(state = 'reserved') = (item_id IS NULL)`. A reservation has no item yet. An assigned or retired tag has one.
- `ck_asset_tags_reserved_local_id`: `(state = 'reserved') = (changeset_local_id IS NOT NULL)`. A reservation names the draft record it is for.
- `ck_asset_tags_reserved_is_explicit`: `state <> 'reserved' OR origin = 'explicit'`. Only an explicit tag is reserved. A draft gets an auto-increment tag only at confirm.
- `ck_asset_tags_retired_has_time`: `(state = 'retired') = (retired_at IS NOT NULL)`. A retired tag says when.

Indexes: `ix_asset_tags_changeset_id` (`tenant_id`, `changeset_id`).

### Asset tags

The brief asks for a per-tenant counter, tags that are never reused, auto-increment
tags for drafts allocated only on confirm, and "a small reservation table" for
explicit tags that drafts hold. This design uses **one table for both the live tags and the
reservations**, so one unique index, `uq_asset_tags_tag`, does all of it:

- two drafts cannot both hold `LAB00034`: the second insert is refused;
- a confirmed record cannot take a reserved tag, and a draft cannot reserve a live
  one: same index;
- a tag is never reused: an item's former tag stays as a `retired` row, and still
  resolves to the item, so an old physical label keeps working;
- two tenants can each have `LAB00001`: the index starts with the tenant key.

*Rejected: `items.asset_tag` plus a separate reservation table.* Uniqueness across two
tables is a service check, and "never reused" would need a third place to remember
tags that items no longer carry.

A reservation is not a draft row in a live table in the sense the brief forbids.
Nothing reads `asset_tags` to list or count items: a tag is reached by its text, and a
reserved row has no item to lead to. Resolving a tag that is only reserved answers
"held by a draft", never an item.

**How a tag is assigned.**

- **Explicitly, in a draft** (an imported `LAB00019`, or one typed by hand). When the
  operation is added to the draft, the service takes the write gate and inserts a
  `reserved` row. A clash is refused there and then. At confirm the row becomes
  `assigned` and gains its item. Discarding the draft, or the one record in it,
  deletes the row.
- **By auto-increment, at confirm,** for a record whose kind uses tags
  ([Which kinds use tags](#which-kinds-use-tags)). Under the write gate, the service reads
  `tenant_settings.asset_tag_next`, formats it with the prefix and the zero-fill,
  skips any number whose tag already has a row, inserts the `assigned` row and writes
  the next number back. A discarded draft never held a number.
- **By auto-increment, through the interface** (#259). A direct creation has no
  draft. The same allocation runs under the write gate in the creating transaction,
  so a refused creation consumes no number.
- **Explicitly, on a live item** through the interface: the same insert, as `assigned`.
- **Changing an item's tag** retires the old row and assigns a new one.

The counter is a row in `tenant_settings`, not a Postgres sequence. A preview replays
the draft in a transaction that is rolled back, and a sequence does not roll back, so
every preview would burn numbers.

Tags compare without case, so `lab00019` typed by hand finds `LAB00019`.
Submitting the current tag with different capitalisation leaves the original
label and its ledger row unchanged.

**Label text (#259).** A tag is an identifier for a printed label, barcode or
URL. A writer accepts only printable ASCII (U+0020 through U+007E) for a tag
or the tenant's auto-increment prefix. It trims outer spaces and keeps interior
spaces. Neither value may contain a slash or backslash, be a dot segment
(`.` or `..`) or be a canonical hyphenated UUID. The limits are 200 characters
for a label and 180 for a prefix. The same label check applies to an allocated
tag, including when a section or category enables tags. A non-ASCII reference
resolves to nothing. Names and notes remain Unicode.

### Which kinds use tags

A tag is always optional. Whether a kind of item **uses** tags is a setting, and the
setting decides three things and no more: whether a writer may set a tag on such an
item, whether auto-increment gives it one, and whether the interface shows a tag field
that is empty (the owner's answers of 2026-11-30).

**An item uses tags when its category says so, otherwise when its section does, and
otherwise when the setting for its form does:**
`COALESCE(categories.asset_tags_in_use, sections.asset_tags_in_use, <the setting for the item's form>)`.

| Kind | Setting | Default |
| --- | --- | --- |
| A device or an assembly: a system, smartphones and tablets included | `tenant_settings.asset_tags_systems` | On |
| A part | `tenant_settings.asset_tags_parts` | Off |
| An accessory | `tenant_settings.asset_tags_accessories` | Off |
| An expansion | `tenant_settings.asset_tags_expansions` | Off |
| The items of one section | `sections.asset_tags_in_use` | Null: the section has no say |
| The items of one category | `categories.asset_tags_in_use` | Null: the category has no say |

- **Every kind shares one sequence and one ledger.** The counter is one row, and
  `uq_asset_tags_tag` holds a tag unique across every kind.
- **A category overrides its section, and a section its form, in either direction.**
  "NAS drives" can use tags while parts as a whole do not, which is the brief's "tags
  on parts, on per category".
- **The section's value is what holds the owner's Infrastructure default:** on for
  Network and off for everything else. M2 seeds that section off and its Network
  category on ([Later milestones](#later-milestones)). "Everything else" then covers an
  item with no category and a category added later, which a value on each seeded
  category could not: both would have fallen through to "on", because Infrastructure's
  items are devices. This replaces the brief's "Infrastructure items get a tag by
  default". The Devices section is seeded null, so its items follow their forms.
- **`asset_tags_in_use` replaces `tags_by_default`,** which answered a narrower
  question (does a new part in this category get a tag?) with a yes or a no. The new
  column has a third answer, null, because a category that has no opinion is different
  from one that says no (rule 6), and a device's category needs to be able to say no.

*Rejected: copying the section's value into a category when it is created.* The copy
would not follow a later change to the section, and an uncategorised item would still
have nothing to read.

*Rejected: a table with one row for each kind.* It would need seed rows for every
tenant and a rule about a kind with no row. Four columns on a row that already exists
have a value from the moment the tenant does.

**Three things hold whatever the settings say:**

- **A tag is optional.** No item needs one. Nothing treats a missing tag as a problem:
  it is not a data-debt entry and raises nothing in the attention view. A record with
  no tag can always be edited.
- **A tag is unique in its tenant across every kind, and is never reused.**
- **Switching tags on fills nothing in.** Existing records get tags when someone gives
  them one.

**Off means read-only.** It hides nothing that was recorded.

- **No writer sets a tag on an item whose kind does not use tags:** not the interface,
  the API, MCP or the importer, and not a changeset's confirm (rule 16). Setting covers
  assigning a tag, changing it and retiring it. The service refuses, and the refusal
  names the field and the rule and never echoes the tag that was sent (rule 20). This
  is what stops an assistant inventing a tag when it creates or updates a record.
- **Auto-increment never allocates a tag for such an item.**
- **A tag that was already recorded stays.** It is returned by the API and MCP, found
  by search, resolves anywhere an id is accepted, holds its number against every other
  record, and is exported. To change or remove it, switch tags on for that kind.
- **An item with no tag shows no tag field:** no empty field in the interface, and no
  empty tag in an API or MCP answer. MCP's `get_meta` says which kinds use tags, so an
  assistant knows not to ask for one and not to mention that one is missing.
- **The check is made when the write is.** A draft's explicit tag is checked when the
  operation is added, and again at confirm by the same service function. If tags were
  switched off for that kind in between, confirm is refused and names the record and
  the field.
- **An item that moves to a kind that does not use tags keeps its tag,** read-only like
  any other recorded there. Changing its category, a setting, or its form by a
  correction rewrites no tag.
- **The check reads the record as the write leaves it.** It uses the category, the
  section and the settings the item will have once the operation is applied, ones the
  same draft or the same write creates or changes included. So an archive that carries
  a "NAS drives" category with tags on, and its tagged drives, imports in one
  changeset, and one write that moves a part into such a category and sets its tag is
  accepted. Whether the tenant's settings travel in an archive is the CSV format's to
  declare (rule 21). Where they do not, the check reads the instance's own.

**An import holds the same rule as every other writer.** A row that carries a tag for
an item whose kind does not use tags is refused in the preview, and the refusal names
the field and the rule. The administrator switches tags on for that kind and runs the
import again. The brief's "imported tags are kept exactly as they are" holds for every
kind that uses tags, and the two are one rule: an import never drops or rewrites a
tag, so where it may not set one it refuses the row. It does not import the record
without its tag. Re-importing an archive into the instance that wrote it finds each tag
row by its id and writes nothing, so it sets no tag. On another instance the rows are
new, and the same refusal applies.

**None of this is a constraint.** A tag recorded while its kind used tags has to stay
valid after the setting is switched off, so no rule about stored rows exists to check.
It is a rule about one write, held by the one path that writes `asset_tags`
([left for M1](#what-is-not-in-this-list)).

## Events and corrections

#### `events`

*Tenant-owned.* A dated thing that happened to hardware. Every change to an item's state or relationships writes one, and the row that holds the new state points back at it. The date a thing happened is stored here and nowhere else.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `item_id` | uuid | no | The item it happened to. → `items`. |
| `type` | text, `event_type` | no | What happened. |
| `occurred_at`, `occurred_at_latest`, `occurred_precision` | dated fact | yes | When it happened. Unknown: nobody knows when. |
| `recorded_at` | timestamptz, default `now()` | no | When it was recorded. For a record a changeset created, the moment of confirmation. |
| `operation_id` | uuid | no | Shared by every event of one operation, and by that operation's audit rows. A move of contents is one operation and many events. |
| `seq` | integer, default `0` | no | Order within the operation, which is also the order within a day. |
| `system_item_id` | uuid | yes | The root of the tree the item was in when it happened, as recorded. Null: the item was not installed in anything, or the item is itself the root. → `items`. |
| `from_stage` | text, `item_stage` | yes | `stage_changed` only: the stage before. Null on the event that records an item's first stage. |
| `to_stage` | text, `item_stage` | yes | `stage_changed` only: the stage after. |
| `to_disposition` | text, `item_disposition` | yes | `stage_changed` only: the disposition after. Null: none. |
| `from_condition` | text, `item_condition` | yes | `condition_changed` only: the condition before. |
| `to_condition` | text, `item_condition` | yes | `condition_changed` only: the condition after. |
| `from_section_id` | uuid | yes | `section_changed` only: the section left. → `sections`. |
| `to_section_id` | uuid | yes | `section_changed` only: the section joined. → `sections`. |
| `notes` | text | yes | Null: none. |

Standard columns: `id`, `tenant_id`.

Keys and constraints, beyond the standard ones:

- `uq_events_tenant_id_item_id_id`: unique (`tenant_id`, `item_id`, `id`). The target of the three-column keys from the interval tables, `disposals` and `cases`, which hold a row to events of its own item.
- `uq_events_operation_seq`: unique (`tenant_id`, `operation_id`, `seq`). Events of an operation are ordered.
- `ck_events_seq_non_negative`: `seq >= 0`. An ordinal: 0 is the first event of its operation.
- `ck_events_stage_change_shape`: `(type = 'stage_changed') = (to_stage IS NOT NULL)`. A stage change names the new stage, and nothing else does.
- `ck_events_stage_fields_only_on_stage_change`: `type = 'stage_changed' OR (from_stage IS NULL AND to_disposition IS NULL)`. Stage columns are empty on other events.
- `ck_events_disposition_with_disposal`: `(to_stage IS NOT DISTINCT FROM 'disposed') = (to_disposition IS NOT NULL)`. A change to `disposed` says how the item went, and no other event does. The same rule as `ck_items_disposition_matches_stage`.
- `ck_events_system_is_another_item`: `system_item_id <> item_id`. An event about the root itself names no system.
- `ck_events_condition_change_shape`: `(type = 'condition_changed') = (to_condition IS NOT NULL)`. A condition change names the new condition.
- `ck_events_condition_fields_only_on_condition_change`: `type = 'condition_changed' OR from_condition IS NULL`. Condition columns are empty on other events.
- `ck_events_section_change_shape`: `(type = 'section_changed') = (to_section_id IS NOT NULL) AND (type = 'section_changed') = (from_section_id IS NOT NULL)`. A section move names both sections (rule 12).
- `ck_events_note_has_text`: `type <> 'note' OR notes IS NOT NULL`. A note event has a note.

Indexes: `ix_events_item` (`tenant_id`, `item_id`, `occurred_at`); `ix_events_system` (`tenant_id`, `system_item_id`, `occurred_at`).

### Events are where dates live

Rule 5 gives every event two dates. Both are here: `occurred_at` with its precision,
and `recorded_at`. **The date a thing happened is stored on its event and nowhere
else.** An installation, a link, an assignment, an ownership, a support period and a
role each point at the event that opened them and the event that closed them, and
hold no date of their own.

*Rejected: dates on the interval rows, with the event table as a journal beside them.*
The same date would then be in two rows, and a correction that reached one and not the
other is a defect waiting for its day. *Rejected: no event table, with the timeline
assembled from the interval tables.* Every interval table would need four date
columns and two recorded times, the timeline would be a union of fourteen queries,
and things that are not intervals (a failure, a verification) would still need a
table.

The cost of this choice is that a query that orders intervals by date joins `events`
twice. At this scale that is cheap.

**What writes an event.** Every change to an item's state or relationships. The
types, and what each one opens or closes:

| Type | Written when | Opens or closes |
| --- | --- | --- |
| `installed` | An item goes into another | Opens an installation |
| `removed` | An item comes out | Closes an installation |
| `moved` | An item goes from one parent or slot to another in one step | Closes one installation and opens the next |
| `linked`, `unlinked` | A typed link starts or ends. Re-attaching an expansion is one `linked` event that closes the old link and opens the new one | A link |
| `placed` | An uninstalled item is put somewhere | Opens a placement, closing the one before |
| `ownership_changed` | An owner is recorded or changes | Closes one ownership, opens the next |
| `assignment_changed` | A primary assignee or a secondary user is set, changed or ended | Assignments |
| `support_started`, `support_ended` | Support starts or ends | A support period |
| `role_changed` | A system's role is set, changed or ended | Role periods |
| `stage_changed` | The lifecycle stage changes. Carries the old and new stage and the disposition | Nothing: the column holds the present |
| `condition_changed` | The condition changes. A recorded failure is this event with `to_condition = 'failed'` | Nothing |
| `section_changed` | An item moves between sections (rule 12) | Nothing |
| `verified` | Someone confirms the item is where and what the record says | Nothing |
| `rebuilt` | An owner keeps a system's identity through a rebuild | Nothing |
| `note` | A dated note on the item | Nothing |

Any event of an operation may close an open row of its item. The table gives the usual
pairing, and the database does not restrict it.

**Operations.** One service call is one operation: it writes all its events with one
`operation_id`, numbered by `seq`, in one transaction. A move of contents is one
operation and perhaps a dozen events, and the timeline shows it as one change. The
same id is on the operation's audit rows, so the review of what an agent did and the
history of the hardware can be read side by side.

**`system_item_id`** records which system the item was part of when the event
happened: the root of its tree at that time. It is what makes a system's timeline one
indexed read ("everything that happened to pve02 or in it": the events whose `item_id`
or `system_item_id` is pve02), and it is stored
because it cannot be derived later when dates are approximate or unknown. A correction
that changes when an installation began or ended, or what the item was installed in,
resets it on the affected events, in the same transaction.

For containment (#260), installation and movement name the destination root,
removal the departing root. The installation identifies the immediate parent
at that boundary. For other events start at the item. Carry the possible
days of the event up each path, intersecting with the days each stay could
have covered, including both boundary days. A path has to be possible on
one common day. Discard paths that repeat an item. An uncertain path that
returns to the item does not prove a loop in the stored tree (S1).

A move closes and opens on the same event. There is no loose interval
between those stays. Earlier and later moves bound even an undated move.
Exclude days certainly spent in a different installation. An item can
itself be the root on days when it could have been loose. Count each root
once however many paths lead to it. Apply the system attribution rule
after S19 below. Correct a changed attribution in the same operation,
including events on parts inside the item.

**What `system_item_id` does not answer.** It is the root at the moment of an event,
and an event is written for the item whose own state changed. When a populated item
goes into a system (a board with its processor already in it), the board gets an
`installed` event naming the system, and the processor gets no event: its
installation did not change. So this column alone does not answer "has this item
ever been part of that system?". The reads this document defines for M1 do not ask
it: "what's in X?" and the cost walk follow open installations, and a system's
timeline rightly shows the board arriving with what was in it.

**Recorded time of a drafted event.** A draft is not history. An event that a changeset
creates is recorded at the moment of confirmation.

**What is not an event.** A date that describes a record and is not a change of state:
when an acquisition was made, when coverage starts and ends, when symptoms began, when
an item was first sold or made. Those are dated facts on their own rows. The item
timeline a reader sees is a merge of events, acquisition dates and case entries, made
on read.

#### `corrections`

*Tenant-owned.* A record of a recorded fact being put right: what the row said before, what it says now, and why. A correction is never an event, and it never appears as something that happened to the hardware (rule 4).

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `entity_type` | text, correctable tables | no | The table of the corrected row. |
| `entity_id` | uuid | no | The corrected row's id. Not a foreign key: a `removed` correction outlives the row. |
| `item_id` | uuid | yes | The item whose history the correction belongs to, for the item page. Null: the corrected row has no single item, such as a product. → `items`. |
| `kind` | text, `correction_kind` | no | `amended`: fields changed in place. `removed`: a mistaken row was taken out. |
| `reason` | text | no | Why the earlier record was wrong. |
| `before` | jsonb | no | The row as it was. |
| `after` | jsonb | yes | The row as it is now. Null: the row was removed. |
| `recorded_at` | timestamptz, default `now()` | no | When the correction was made. |
| `operation_id` | uuid | no | Shared with the correction's audit rows. |

Standard columns: `id`, `tenant_id`.

Keys and constraints, beyond the standard ones:

- `ck_corrections_removed_has_no_after`: `(kind = 'removed') = (after IS NULL)`. A removed row has no after-image.
- `ck_corrections_item_is_itself`: `entity_type <> 'items' OR item_id IS NOT DISTINCT FROM entity_id`. A correction to an item is about that item.

Indexes: `ix_corrections_entity` (`tenant_id`, `entity_type`, `entity_id`); `ix_corrections_item` (`tenant_id`, `item_id`).

### Corrections (rule 4)

A recorded fact that turns out to be wrong is put right by a correction. A correction
is not an event: nothing happened to the hardware.

- **`amended`:** the row is changed in place. The correction keeps the row as it was,
  the row as it is, and the reason.
- **`removed`:** the row described something that never happened (a drive recorded
  into the wrong host, an event entered by mistake), and is taken out. The correction
  keeps what it said.

Either way the write also produces audit rows like any other write. The audit log
says who changed the record. The correction says what the record used to claim and
why it was wrong.

**No row is ever marked void.** A `voided` flag on events or installations would have
to be remembered by every query, every unique index and every tree walk, which is the
same hazard as an `is_draft` flag. The live tables hold what is believed now. What was
believed before is in `corrections`.

**What counts as a correction.** A change to a row of a history table, or to an
identity fact, after it is confirmed:

- any row of the correctable tables: `items`, `item_slots`, `asset_tags`, `events`, `installations`, `placements`, `links`, `lineage`, `ownerships`, `assignments`, `support_periods`, `role_periods`, `disposals`, `acquisitions`, `acquisition_lines`, `acquisition_line_items`, `coverages`, `coverage_items`, `coverage_usage_limits`, `cases`, `claims`, `case_entries`, `case_costs`, `external_references`, `people`, `places`, `parties`, `products`, `categories`, `product_slots`;
- within `items`, `products`, `parties`, `people`, `places`, `categories` and `product_slots`: identity fields only
  (a serial, a product, a model number, a name that was wrong, and an item's form:
  [A form never changes](#a-form-never-changes)). Changing or clearing a recorded
  identity fact is a correction. Where null means no fact was recorded, filling
  it in for the first time is an ordinary audited update. This includes an item's
  serial, a product's model number or manufacturer, and a slot's type. A rename,
  a note or a preference is also an ordinary audited update.
- Within `acquisitions`, `acquisition_lines` and `acquisition_line_items`, decide
  for each row separately. Filling a null field for the first time is an ordinary
  audited update, including a first amount, snapshot or allocation. The same
  holds for an unknown date, seller type or condition. Changing or clearing any
  recorded fact, including a note or an allocation of zero, is an `amended`
  correction with both images and a reason. The receipt currency is a recorded
  fact in line and share images too ([Money](#money)).

**What a correction cannot remove.** An item, product, party, acquisition, person or
place that anything refers to: the foreign keys refuse it. A `removed` correction
applies to events and to the rows that hang off them, and it removes an event's
interval rows with it or re-points them, in one transaction. A correction is the one
place a closed row opens again: removing a mistaken `installed` event removes the
closure it made, so the placement, assignment and support period it closed are open
as they were, because the install never happened. An ordinary `remove` never does
this. What is left is checked like any other write.
A confirmed item that never existed is retired, with a correction: the owner's answer
to Q7.

## Containment and placement

#### `installations`

*Tenant-owned.* One stay of an item inside another: the containment tree. A row is open while the item is still installed.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `item_id` | uuid | no | The installed item, which is always a part. → `items`, with `item_form`. |
| `item_form` | text | no | The installed item's form, repeated here to be the third column of its key. Always `part`. |
| `parent_item_id` | uuid | no | What it is installed in: a complete device, an assembly, an expansion or another part. → `items`, with `parent_form`. |
| `parent_form` | text | no | The parent's form, repeated here to be the third column of its key. Never `accessory`. |
| `slot_id` | uuid | yes | The parent's slot. Null: no particular slot. Slots are optional at every level. |
| `purpose` | text | yes | What the part does there, such as `VM storage`. Null: not said. |
| `opened_event_id` | uuid | no | The event that installed it. It holds the date. |
| `closed_event_id` | uuid | yes | The event that took it out. Null: still installed. |

Standard columns: `id`, `tenant_id`.

Keys and constraints, beyond the standard ones:

- `uq_installations_tenant_id_item_id_id`: unique (`tenant_id`, `item_id`, `id`). The target of the three-column key from `cases`, which holds a case's installation to the case's own item.
- `uq_installations_one_open`: unique (`tenant_id`, `item_id`) where `closed_event_id IS NULL`. At most one open installation per item (rule 1).
- `uq_installations_slot_open`: unique (`tenant_id`, `slot_id`) where `closed_event_id IS NULL AND slot_id IS NOT NULL`. At most one item installed in a slot at a time.
- `uq_installations_opened_event`: unique (`tenant_id`, `opened_event_id`). An event opens at most one installation.
- `uq_installations_closed_event`: unique (`tenant_id`, `closed_event_id`). An event closes at most one installation.
- `fk_installations_item_id_items`: (`tenant_id`, `item_id`, `item_form`) → `items` (`tenant_id`, `id`, `form`), `ON UPDATE CASCADE`. The form the row repeats is the item's own, and follows it when it is corrected.
- `fk_installations_parent_item_id_items`: (`tenant_id`, `parent_item_id`, `parent_form`) → `items` (`tenant_id`, `id`, `form`), `ON UPDATE CASCADE`. The form the row repeats is the parent's own, and follows it when it is corrected.
- `fk_installations_slot_id_item_slots`: (`tenant_id`, `parent_item_id`, `slot_id`) → `item_slots` (`tenant_id`, `item_id`, `id`). The slot is one of the parent's own.
- `fk_installations_opened_event_id_events`: (`tenant_id`, `item_id`, `opened_event_id`) → `events` (`tenant_id`, `item_id`, `id`). The event is one of the same item's (`item_id`).
- `fk_installations_closed_event_id_events`: (`tenant_id`, `item_id`, `closed_event_id`) → `events` (`tenant_id`, `item_id`, `id`). The event is one of the same item's (`item_id`).
- `ck_installations_not_in_itself`: `item_id <> parent_item_id`. The one-row loop. Longer loops are refused by the service under the write gate (Containment → The loop check).
- `ck_installations_only_a_part_is_installed`: `item_form = 'part'`. A device and an assembly are roots, an accessory is only ever used with something, and an expansion is attached.
- `ck_installations_nothing_in_an_accessory`: `parent_form <> 'accessory'`. Nothing is installed in an accessory.
- `ck_installations_closed_by_another_event`: `closed_event_id <> opened_event_id`. A row is not opened and closed by one event.

Indexes: `ix_installations_parent_open` (`tenant_id`, `parent_item_id`) where `closed_event_id IS NULL`; `ix_installations_parent` (`tenant_id`, `parent_item_id`); `ix_installations_item` (`tenant_id`, `item_id`); `ix_installations_slot` (`tenant_id`, `slot_id`).

#### `placements`

*Tenant-owned.* Where an item that is not installed physically is. An installed item has no open placement: its place is the place of the root of its tree.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `item_id` | uuid | no | The item. → `items`. |
| `place_id` | uuid | no | Where it is. → `places`. |
| `position` | text | yes | A position within the place, such as `U12`. Null: none. |
| `opened_event_id` | uuid | no | The event that put it there. |
| `closed_event_id` | uuid | yes | The event that moved it on. Null: still there. |

Standard columns: `id`, `tenant_id`.

Keys and constraints, beyond the standard ones:

- `uq_placements_one_open`: unique (`tenant_id`, `item_id`) where `closed_event_id IS NULL`. An item is in one place at a time.
- `fk_placements_opened_event_id_events`: (`tenant_id`, `item_id`, `opened_event_id`) → `events` (`tenant_id`, `item_id`, `id`). The event is one of the same item's (`item_id`).
- `fk_placements_closed_event_id_events`: (`tenant_id`, `item_id`, `closed_event_id`) → `events` (`tenant_id`, `item_id`, `id`). The event is one of the same item's (`item_id`).
- `ck_placements_closed_by_another_event`: `closed_event_id <> opened_event_id`. A row is not opened and closed by one event.

Indexes: `ix_placements_place_open` (`tenant_id`, `place_id`) where `closed_event_id IS NULL`; `ix_placements_item` (`tenant_id`, `item_id`).

### The tree (rule 1)

- **At most one open installation per item:** `uq_installations_one_open`. The
  database holds it against every writer.
- **Only a part is installed,** into a device, an assembly, an expansion or another
  part, to any depth: `ck_installations_only_a_part_is_installed` and
  `ck_installations_nothing_in_an_accessory`, which read the forms the row repeats
  ([What may go in what](#what-may-go-in-what)). So a device and an assembly are always
  roots.
- **Slots are optional at every level:** `slot_id` is nullable. A part installed
  directly in ATLAS can be given a slot later by a `moved` event.
- **A slot belongs to the parent:** the three-column key
  `fk_installations_slot_id_item_slots`.
- **One item per slot:** `uq_installations_slot_open`.
- ***Used with* is not containment:** it is a row of `links`, and can point at several
  systems.

### The loop check

**Chosen: a recursive walk up from the proposed parent, in the service, under the
write gate.** Before opening an installation of X into P, the service walks from P to
its root along open installations. If it meets X, the installation is refused, and the
refusal names the loop.

```sql
-- walk up: from an item to its root, along open installations
WITH RECURSIVE up AS (
  SELECT :from_item_id AS item_id, 0 AS depth
  UNION ALL
  SELECT i.parent_item_id, up.depth + 1
  FROM installations i
  JOIN up ON i.item_id = up.item_id
  WHERE i.tenant_id = :tenant_id AND i.closed_event_id IS NULL
) CYCLE item_id SET is_cycle USING path
SELECT item_id, depth, is_cycle FROM up;
-- the row with the greatest depth is the root. For the loop check, :from_item_id is the
-- proposed parent, and the installation is refused when the item to install is among the rows
```

Why this one:

- **The tree is shallow and the walk is exact.** Real trees here are three or four
  deep. The walk reads a handful of rows through `ix_installations_item`.
- **The write gate is what makes it sound.** Two installs that each pass alone and
  close a loop together (A into B while B goes into A) cannot interleave, because the
  second waits for the first to commit and then walks a tree that already contains it.
- **There is nothing to keep in step.** The installations are the only copy of the
  tree.

Rejected:

- **A closure table** (every ancestor and descendant pair). It answers "what's in
  ATLAS?" without recursion, but it is a second copy of the tree that every install,
  removal and move of contents must rewrite, for subtrees as well as rows. A missed
  update is a part counted in two systems, which is the defect rule 1 exists to
  prevent.
- **A materialised path** (an `ltree` or a text path on each row). The same second
  copy, and it holds only the present tree, while installations are history too.
- **A constraint trigger.** It would repeat the walk in a second language, and without
  the gate it cannot see the other writer's uncommitted row, so it would not close the
  race it appears to close.

**Every walk carries a `CYCLE` clause, selects `is_cycle`, and the service checks it.**
In the current tree or a shared certain span a loop cannot be written through
the service. If one ever existed anyway, a walk stops at it: the row that closes the loop comes back once, with `is_cycle` true. The service
raises an integrity error on any such row and returns nothing else. So no read can run
forever, and none can hand a caller a part twice. A query that dropped the column
would return that closing row as if it were a part, which is why every walk in this
document selects it. The attribution walk also explores merely possible
paths. A repeated item rules out that path. If a cycle leaves no root,
the service raises the integrity error.

**The past is checked less than the present.** Open installations are checked
regardless of their dates. S1 also refuses a loop wherever the stays have a
common certain span. Check this when opening a stay and when changing a
boundary, on both sides of a shared move. A correction may repair a corrupt
history. Judge the proposed spans directly, even where there is no event
inside them. For closed installations entered by backdating, the service
refuses two installations of one item whose known date ranges overlap. The same check applies to a slot: two installations in one slot whose known
ranges overlap are refused, because slot history is read from exactly these rows.
Where a range is unknown it cannot be compared and is accepted: an unknown date is
not a contradiction (rule 6).

### What's in ATLAS?

A walk down from the root, through `ix_installations_parent_open`:

```sql
-- walk down: what is in an item, to any depth
WITH RECURSIVE tree AS (
  SELECT :root_item_id AS item_id, NULL::uuid AS parent_item_id, NULL::uuid AS slot_id, 0 AS depth
  UNION ALL
  SELECT i.item_id, i.parent_item_id, i.slot_id, t.depth + 1
  FROM installations i
  JOIN tree t ON i.parent_item_id = t.item_id
  WHERE i.tenant_id = :tenant_id AND i.closed_event_id IS NULL
) CYCLE item_id SET is_cycle USING path
SELECT t.item_id, t.parent_item_id, s.name AS slot, t.depth, t.is_cycle
FROM tree t
LEFT JOIN item_slots s ON s.tenant_id = :tenant_id AND s.id = t.slot_id;
-- any row with is_cycle true is an integrity error, not a result
```

One query returns the whole composition, with slots, to any depth. Each item appears
once, because each has at most one open installation. The cost roll-up starts from the
same walk ([Lineage and cost](#lineage-and-cost)).

### Placement is derived from the root

Only an item that is not installed has a placement of its own:

- **Installed:** its place is the open placement of the root of its tree. The root is
  the last row of the walk up.
- **Not installed:** its open `placements` row.
- **Neither:** its whereabouts are unknown, and the interface says so. That is not the
  same as "nowhere", and it is a data-debt entry.

`uq_placements_one_open` holds one place at a time. That an item never has an open
installation and an open placement together is invariant S2. `install` closes the
item's open placement in the same transaction, placing an installed item is refused,
and `remove` opens a placement if the caller says where the item went.

*Rejected: one table for installations and placements, with "in an item or in a
place" as a check.* It would let one index hold both "one open installation" and
"installed or placed, never both". But the tree would then share a table with rows
that are not part of it, and every walk would have to remember to skip them.

### Moves are single transactions (rule 2)

Each operation below is one service function, which takes the write gate, reads,
checks, writes every row and commits, or writes nothing. Its events share one
`operation_id`.

| Operation | Closes | Opens |
| --- | --- | --- |
| **Install** | The part's open placement, own assignment and own support period, if any | An installation |
| **Remove** | The open installation | A placement, if a destination is given, and what a new root needs (below) |
| **Move** (another parent or slot) | The open installation | An installation, both on one `moved` event |
| **Move contents** (a board swap) | For each part in the old parent, by the administrator's choice: its installation (to the new parent, or to spares), or nothing (it leaves with the old parent). And the old parent's own installation | The matching installations in the new parent, placements for parts going to spares, the new parent's installation, and what each new root needs |
| **Replace** | The old part's installation | The replacement's installation in the same slot, and for the old part a placement or a disposal, and what a new root needs |
| **Harvest** | The part's installation in the old machine | An installation elsewhere, or a placement and what a new root needs |
| **Attach, re-attach, detach an expansion** | The open *attached to* link | The next *attached to* link |

**A move never changes a stage by itself.** Placement and lifecycle stage are separate
facts (rule 3), and no operation above derives one from the other. Where a part's
stage should follow it, the caller says so: `remove`, `replace` and `harvest` take an
optional new stage for the part that is leaving ("to spares" is `in_hand`, "sold" is
`disposed` with its disposition), and when one is given the operation writes a
`stage_changed` event of its own, in the same transaction. Given none, the stage
stays as it was. The interface proposes the obvious stage and never applies it
silently. The owner confirmed this (Q13).

**What a new root needs.** `install` closes a part's own assignment and support
period, because an installed item inherits its root's. Every operation that leaves a
part with no open installation therefore gives back what it needs, in the same
transaction and on the same operation's events. That is `remove`, `replace` and
`harvest` for the part that leaves, `move contents` for each part it sends to spares
and for the old parent, and a correction that removes an installation
([Corrections](#corrections-rule-4)).

- **The part gets a support period** if the root it came out of was supported, so a
  spare that was looked after stays looked after.
- **It gets no assignee.** A loose part needs none (Q4), and the assignment that
  `install` closed stays closed: the time in the system is part of the part's history.
  Secondary users are not carried over either: they are the system's.

Only a part is ever installed ([What may go in what](#what-may-go-in-what)), so only a
part ever comes out. Revision 001's document also said what a device or an assembly
needed when it came out of a system: a primary assignee. No device or assembly can be
in one now, so that case is gone, and S11 holds a device or an assembly to one primary
assignee for as long as it is not disposed. Moving a part to another parent or slot
opens nothing, because it is never a root.

What makes each atomic is the single transaction. What makes a half-applied state
impossible to commit even if the service were wrong is the set of one-open indexes: a
second open installation, placement or attachment is refused by the database.

**Move contents, step by step.** Old board O is in ATLAS, with CPU, RAM and three
drives in its slots. New board N replaces it:

1. Take the write gate. Read O's open installation and the open installations whose
   parent is O.
2. Check N: it has no open installation, and the walk up from ATLAS does not meet it.
3. Close O's installation in ATLAS (`removed`). Open N's (`installed`).
4. For each part in O, as chosen: write one `moved` event that closes its installation
   in O and opens one in N, in the slot chosen; or write `removed` and `placed`, to
   spares; or write nothing, and it stays in O.
5. Write `placed` for O (to spares) or dispose of it, with whatever stayed in it.
6. Give each item that went to spares, and O if it is kept, what a new root needs.
7. Write the audit rows. Commit.

A failure at any step rolls back all of them.

**Splitting a kit is not in this table.** The brief names it among these operations.
The owner moved it to M2 on 2026-11-21 (#16), with the allocation it needs
([What moved to M2](#what-moved-to-m2)). In M1 a kit is one item: it occupies one slot
record even when it physically fills two, which is the imprecision the brief accepts
for not splitting.

## Typed links

#### `links`

*Tenant-owned.* A typed, dated link between two items. It never contains anything and never rolls up into a system's core cost.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `type` | text, `link_type` | no | Which of the six links. |
| `from_item_id` | uuid | no | The item the link is a fact about: the accessory, the expansion, the cable, the downstream device, the powered device, the reserved part. → `items`, with `from_form`. |
| `from_form` | text | no | The `from` item's form, repeated here to be the third column of its key. |
| `to_item_id` | uuid | no | What it is linked to: the system, the host, the far-end device, the upstream device, the power source, the build. → `items`, with `to_form`. |
| `to_form` | text | no | The `to` item's form, repeated here to be the third column of its key. |
| `from_slot_id` | uuid | yes | The port on the `from` item that the link uses. Null: none named. |
| `to_slot_id` | uuid | yes | The port on the `to` item that the link occupies. Null: none named. |
| `opened_event_id` | uuid | no | The event that made the link. |
| `closed_event_id` | uuid | yes | The event that ended it. Null: the link stands. |
| `notes` | text | yes | Null: none. |

Standard columns: `id`, `tenant_id`.

Keys and constraints, beyond the standard ones:

- `uq_links_one_open_attachment`: unique (`tenant_id`, `from_item_id`) where `type = 'attached_to' AND closed_event_id IS NULL`. An expansion has at most one open *attached to* link, held the way containment is.
- `uq_links_one_open_reservation`: unique (`tenant_id`, `from_item_id`) where `type = 'reserved_for' AND closed_event_id IS NULL`. A part is reserved for at most one build at a time (the owner's answer to Q3, 2026-11-21).
- `uq_links_no_duplicate_open`: unique (`tenant_id`, `type`, `from_item_id`, `to_item_id`, `from_slot_id`, `to_slot_id`) where `closed_event_id IS NULL`, nulls not distinct. The same open link is not recorded twice. Nulls are not distinct.
- `uq_links_to_slot_open`: unique (`tenant_id`, `to_slot_id`, `type`) where `closed_event_id IS NULL AND to_slot_id IS NOT NULL`. A port is the far end of at most one open link of a type.
- `uq_links_from_slot_open`: unique (`tenant_id`, `from_slot_id`, `type`) where `closed_event_id IS NULL AND from_slot_id IS NOT NULL`. A port is the near end of at most one open link of a type.
- `fk_links_from_item_id_items`: (`tenant_id`, `from_item_id`, `from_form`) → `items` (`tenant_id`, `id`, `form`), `ON UPDATE CASCADE`. The form the row repeats is the `from` item's own, and follows it when it is corrected.
- `fk_links_to_item_id_items`: (`tenant_id`, `to_item_id`, `to_form`) → `items` (`tenant_id`, `id`, `form`), `ON UPDATE CASCADE`. The form the row repeats is the `to` item's own, and follows it when it is corrected.
- `fk_links_from_slot_id_item_slots`: (`tenant_id`, `from_item_id`, `from_slot_id`) → `item_slots` (`tenant_id`, `item_id`, `id`). The near port is on the `from` item.
- `fk_links_to_slot_id_item_slots`: (`tenant_id`, `to_item_id`, `to_slot_id`) → `item_slots` (`tenant_id`, `item_id`, `id`). The far port is on the `to` item.
- `fk_links_opened_event_id_events`: (`tenant_id`, `from_item_id`, `opened_event_id`) → `events` (`tenant_id`, `item_id`, `id`). The event is one of the same item's (`from_item_id`).
- `fk_links_closed_event_id_events`: (`tenant_id`, `from_item_id`, `closed_event_id`) → `events` (`tenant_id`, `item_id`, `id`). The event is one of the same item's (`from_item_id`).
- `ck_links_not_to_itself`: `from_item_id <> to_item_id`. An item is not linked to itself.
- `ck_links_ports_by_type`: `(type IN ('attached_to', 'connected_to', 'uplinks_to', 'powered_by') OR to_slot_id IS NULL) AND (type IN ('attached_to', 'uplinks_to') OR from_slot_id IS NULL)`. A link names only the ports its type has: none for *used with* and *reserved for*, a far port for *connected to* and *powered by*, either for *attached to* and *uplinks to*.
- `ck_links_ends_by_type`: `(type <> 'used_with' OR (from_form = 'accessory' AND to_form IN ('device', 'assembly'))) AND (type <> 'attached_to' OR (from_form = 'expansion' AND to_form IN ('device', 'assembly'))) AND (type <> 'reserved_for' OR (from_form = 'part' AND to_form = 'assembly')) AND (type = 'used_with' OR (from_form <> 'accessory' AND to_form <> 'accessory'))`. A link runs between the forms its type names: an accessory is *used with* a system, an expansion is *attached to* a system, and a part is *reserved for* a build. An accessory is an end of a *used with* link and of no other. Beyond that, the other three types have no rule about forms.
- `ck_links_closed_by_another_event`: `closed_event_id <> opened_event_id`. A row is not opened and closed by one event.

Indexes: `ix_links_from_open` (`tenant_id`, `from_item_id`, `type`) where `closed_event_id IS NULL`; `ix_links_to_open` (`tenant_id`, `to_item_id`, `type`) where `closed_event_id IS NULL`.

### The six types

Every link is a fact about its `from` item, and is dated by its events, which are
events of that item. A link that ends because the item at its far end went away is
closed by an `unlinked` event on the `from` item, written in the far item's operation.

| Type | `from` | `to` | Ports | At once |
| --- | --- | --- | --- | --- |
| `used_with` | An accessory: a monitor, a keyboard | A system: a device or an assembly | None | Any number |
| `attached_to` | An expansion: an eGPU dock, a drive enclosure | The host system: a device or an assembly | Optional | **At most one open per expansion** |
| `connected_to` | A cable, or anything with a plug that is not an accessory | What is at the other end, which is not an accessory | `to_slot_id`: the far port | Any number |
| `uplinks_to` | The downstream device | The upstream device | `from_slot_id` and `to_slot_id`: port to port | Any number |
| `powered_by` | The powered device | The power source: a PoE switch, a UPS, a PoE injector. Never an accessory, so not the adaptor that came with a laptop | `to_slot_id`: the PoE port or outlet | Any number |
| `reserved_for` | A part | The build it is held for: an assembly | None | **At most one open per part** |

**The forms at each end** of the first, second and last are held by
`ck_links_ends_by_type`, through the two keys that repeat each end's form
([What may go in what](#what-may-go-in-what)). The same check holds the one rule the
other three have about forms: neither end is an accessory.

**Used with.** An accessory is used with any number of systems at once, a smartphone
or a tablet included, and the link names no port (`ck_links_ports_by_type`): which
output the monitor is plugged into is not recorded, and neither is a hub or a switch
between them. An accessory used with nothing has no link and is still an accessory.

**Attached to.** `uq_links_one_open_attachment` is a partial unique index on the
expansion, exactly as `uq_installations_one_open` is on the installed item, so the
database refuses a second open attachment and a dock cannot count towards two systems'
subtotals. Re-attaching is one operation that closes one link and opens the next. The
expansion's contents are installed in the expansion, not in the host, so they and
their history travel with it.

The index refuses a second attachment. Two more rules complete it, and the forms hold
both. Revision 001's document held them as invariants S4 and S5, which the service
checked, because an expansion was then any item that happened to be attached:

- **Nothing at either end of an *attached to* link is installed.** The `from` end is an
  expansion and the `to` end is a device or an assembly, and none of the three is a
  form that can be installed. So an enclosure cannot be in one system's own hardware
  and in another's expansion subtotal, and an expansion cannot be attached to a part
  inside a system, where it would be on no page.
- **Nothing is an expansion and a host at once.** A host is a device or an assembly,
  and an expansion is neither. So there is no chain: enclosure B cannot be attached to
  enclosure A, whichever is attached first.

A system page sums the expansions attached to the system itself, each as its own
tree. These two rules are what make that sum complete and free of overlap, and they
hold against every writer, a correction that changes a link's ends included.

**A detached expansion** has no open *attached to* link. It is still an expansion, its
parts are still installed in it, and it is in no system's figures until it is attached
again. Parts go in and out of it either way.

**Reserved for.** A part with an open `reserved_for` link is not a free spare: the
spares list excludes it. A part is reserved for at most one build at a time, held by
`uq_links_one_open_reservation` in the same way as an attachment (the owner's answer
to Q3). Installing the part in the build it is reserved for closes the reservation in
the same transaction.

**Completing a build** moves the assembly to `in_service` and installs every part
still only reserved for it, each installation dated the build date. An installation
recorded earlier, while the machine was on the bench, keeps the date it was given:
changing it would be a correction (the owner's answer to Q6).

### Port occupancy

A two-ended cable is installed at one end and linked at the other. The DAC cable has
one installation (in the gateway's SFP+ port 1) and one `connected_to` link whose
`to_slot_id` is the switch's SFP+ port 1. **A slot is occupied when an open
installation has it, or an open link has it at either end.** So neither port looks
free, and the cable still has one installation.

```sql
-- free slots: the slots of an item that nothing occupies
SELECT s.id, s.name
FROM item_slots s
WHERE s.tenant_id = :tenant_id AND s.item_id = :item_id AND s.removed_at IS NULL
  AND NOT EXISTS (
    SELECT 1 FROM installations i
    WHERE i.tenant_id = s.tenant_id AND i.slot_id = s.id AND i.closed_event_id IS NULL)
  AND NOT EXISTS (
    SELECT 1 FROM links l
    WHERE l.tenant_id = s.tenant_id AND l.closed_event_id IS NULL
      AND (l.to_slot_id = s.id OR l.from_slot_id = s.id));
```

What the database holds, and what the service holds:

- A slot named on a link belongs to the item at that end (the two three-column keys).
- A port is the far end of at most one open link of a type, and the near end of at
  most one (`uq_links_to_slot_open`, `uq_links_from_slot_open`). The index includes
  the type because one port legitimately carries two links from one device: an access
  point's uplink and its power, on the same PoE port.
- That a port is not taken by an installation and by another item's link at once, or
  by links from two different items, is invariant S6. It spans two tables, so no index
  can hold it. Its read set covers an installation's slot as well as a link's ports, so
  a write to either checks it.

## Lineage and cost

#### `lineage`

*Tenant-owned.* Where an item came from: the item it replaced under warranty, or the device it was harvested from. A permanent fact, not an interval.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `type` | text, `lineage_type` | no | Which kind. |
| `item_id` | uuid | no | The newer item: the replacement, or the part harvested. → `items`. |
| `predecessor_item_id` | uuid | no | The item it replaced, or the device it was taken out of. → `items`. |
| `notes` | text | yes | Null: none. |

Standard columns: `id`, `tenant_id`, `created_at`.

Keys and constraints, beyond the standard ones:

- `uq_lineage_item_type`: unique (`tenant_id`, `item_id`, `type`). An item replaces at most one item and is harvested from at most one device. This makes *replacement for* a chain, never a tree upwards.
- `uq_lineage_one_replacement`: unique (`tenant_id`, `predecessor_item_id`) where `type = 'replacement_for'`. An item is replaced by at most one item, so its cost cannot be carried by two (rule 8).
- `ck_lineage_not_its_own_predecessor`: `item_id <> predecessor_item_id`. The one-row loop. Longer loops are refused by the service under the write gate.

Indexes: `ix_lineage_predecessor` (`tenant_id`, `predecessor_item_id`).

### Lineage

Two kinds in revision 001, each pointing from the newer item to the older one:

- ***Replacement for:*** the item a warranty replacement replaced. `uq_lineage_item_type`
  gives an item at most one predecessor, and `uq_lineage_one_replacement` gives a
  predecessor at most one replacement. So *replacement for* is a simple chain: no item
  has two ways back, and no cost can be carried forward by two items.
- ***Harvested from:*** the complete device a part was taken out of when it began to be
  tracked on its own, such as pve02's factory drive. The owner added this kind on
  2026-11-21 (Q14), because "what a harvested part came out of" was otherwise recorded
  only as a closed installation, which is history and marks nothing. An item is
  harvested from at most one device (`uq_lineage_item_type`).

The brief names a third kind, *split from*. It arrives with kit splitting, which the
owner moved to M2 on 2026-11-21 (#16): one more value of this vocabulary, added by the
migration that adds the operation ([What moved to M2](#what-moved-to-m2)).

Moving a part that is already tracked out of one machine and into another is not
lineage: it is a `remove` and an `install`.

A loop is refused by a service check under the write gate (invariant S9): before adding
a row, walk from the predecessor along lineage of either kind, and refuse if the walk
meets the item. Along *replacement for* alone each item has at most one predecessor, so
the walk that prices an item is a single path.

Replacing a part by buying a better one is not lineage. The old graphics card and the
new one are two purchases, linked only by the operation that swapped them. Lineage
*replacement for* is for the case where cost has to follow the hardware: a no-charge
replacement.

### Where an item's cost comes from

Two tables say what was paid, and for what ([Acquisitions](#acquisitions) defines
them):

- `acquisition_lines.amount_minor` is what a receipt line cost.
- `acquisition_line_items` links a line to each item it funded, with that item's
  **share** (`allocated_minor`), which is explicit or unknown. A share is one figure:
  it has no snapshot of its own ([Reference currency](#reference-currency)).

**A line is divided once, and flat.** A share is a part of its line and of nothing
else. No share is a part of another share, and no row here points at another row. What
a line's items are is settled when the line is recorded.

**Amounts never travel.** Every amount in these tables is stored once, on a row under
the acquisition whose receipt it was entered from, and is read in that acquisition's
`currency`. Every conversion snapshot carries its own currency on its own row. No
amount, and no figure derived from one, is ever written under another acquisition. A
cost that an item inherits (a replacement, from the item it replaced) is **read**
through lineage every time it is wanted, and is never written down on the inheritor.
So there is no second copy of an amount to drift (rule 8), and no amount that can be
read under a currency or a snapshot it was not entered with (rule 7).

From those, one definition:

> **An item's attributed cost** is found in two steps.
>
> 1. **Find its origin.** While the item's own row is on a `warranty_replacement`
>    acquisition, go to the item it is a *replacement for*. The item where that stops
>    is the origin: an item that was paid for. A replacement with no predecessor
>    recorded has no origin, and its cost is unknown.
> 2. **Take the origin's share,** from its row in `acquisition_line_items`, in the
>    currency of the acquisition that row is on. No row, or a null share, means the
>    cost is unknown.
>
> An assembly has no cost of its own. That is "nothing to count", not "unknown".

Nothing is subtracted, and nothing is read from any row but the origin's. The figure a
total adds is a figure one write stored and one check accepted.

**A part harvested from a complete device has no share of its own.** Its cost is inside
what was paid for the device, and in M1 nobody divides that. So:

- the part has a *harvested from* row, no row in `acquisition_line_items`, and a cost
  that is unknown and says why: "inside the cost of the device it was harvested from";
- the device keeps its whole share, and its figure is marked "includes a removed part
  with no allocation", which is the brief's wording for pve02. The mark is read from
  lineage: it is set when a *harvested from* row names the item, or names an item
  whose cost it carries.

The cost is never invented and never split by guesswork (rule 6). Putting a known
amount on such a part is M2's (#16).

**Why the walk terminates.** Each step follows the one *replacement for* row an item
can have (`uq_lineage_item_type`), so there is no branching. The chain is finite and
loop-free, by the insert-time check above. The walk stops at the first item that was
paid for. The query also carries a `CYCLE` clause, so that even a corrupt chain ends in
an integrity error and not in a loop.

**Correcting a replacement's predecessor moves no money.** If R was recorded as
replacing P and in fact replaced Q, the correction changes one `lineage` row. R's cost
is read through that row, so from then on it is Q's. No share is rewritten, because no
share was ever written for R but its own zero.

### Two totals that share nothing (rule 8)

| | Inventory spending | Current system hardware cost |
| --- | --- | --- |
| Question | What has been spent on hardware? | What did the hardware that is in this system now cost? |
| The amount it sums | `acquisition_lines.amount_minor` | `acquisition_line_items.allocated_minor` |
| Also reads | `acquisitions`, for the date and the currency | `installations` and `lineage`, and `acquisitions.kind` and `currency` through the line, to tell a replacement from a purchase |
| Never reads | `acquisition_line_items`, `lineage`, `installations` | `acquisition_lines.amount_minor`. Converting a total to another currency reads it beside the line's snapshot, as a rate and never as an amount to add ([Reference currency](#reference-currency)) |
| A warranty replacement | Its line is 0, so it adds nothing | Carries the cost of the item it replaced |
| A part harvested from a device | Changes nothing: no line is written | The device keeps its whole share, marked. The part's cost is unknown |

**Inventory spending** is the sum of `amount_minor` over lines of kind `item`, grouped
by currency:

```sql
-- inventory spending: item lines, by currency
SELECT a.currency,
       sum(al.amount_minor)                             AS spending_minor,
       count(*) FILTER (WHERE al.amount_minor IS NULL)  AS lines_with_unknown_amount
FROM acquisition_lines al
JOIN acquisitions a ON a.tenant_id = al.tenant_id AND a.id = al.acquisition_id
WHERE al.tenant_id = :tenant_id AND al.kind = 'item'
GROUP BY a.currency;
```

It reports beside it, each by name and never folded in: lines whose amount is unknown,
and the totals of `shipping`, `discount`, `untracked` and `coverage` lines. An
item's cost appears in it once however many systems the item has passed through,
because an item is on one line (`uq_acquisition_line_items_item`) and a line is summed
once.

**Current system hardware cost** is one query. It walks the tree, follows each item to
its origin, and prices it by the two steps of the definition. It returns one row per
item in the tree, with its amount, its currency and where the amount came from:

```sql
-- system cost: one row per item in the tree, with its attributed cost
WITH RECURSIVE tree AS (
  SELECT :root_item_id AS item_id
  UNION ALL
  SELECT i.item_id FROM installations i JOIN tree t ON i.parent_item_id = t.item_id
  WHERE i.tenant_id = :tenant_id AND i.closed_event_id IS NULL
) CYCLE item_id SET tree_cycle USING tree_path,
chain AS (
  -- each item in the tree, then each item it is a no-charge replacement for
  SELECT t.item_id AS installed_item, t.item_id AS chain_item, 0 AS hops, t.tree_cycle
  FROM tree t
  UNION ALL
  SELECT c.installed_item, l.predecessor_item_id, c.hops + 1, c.tree_cycle
  FROM chain c
  JOIN acquisition_line_items li ON li.tenant_id = :tenant_id AND li.item_id = c.chain_item
  JOIN acquisition_lines al ON al.tenant_id = li.tenant_id AND al.id = li.line_id
  JOIN acquisitions a ON a.tenant_id = al.tenant_id AND a.id = al.acquisition_id
                     AND a.kind = 'warranty_replacement'
  JOIN lineage l ON l.tenant_id = :tenant_id AND l.item_id = c.chain_item
                AND l.type = 'replacement_for'
) CYCLE chain_item SET lineage_cycle USING lineage_path,
origin AS (
  -- the last item of each chain is the origin
  SELECT DISTINCT ON (installed_item) installed_item, chain_item AS origin_item, hops
  FROM chain ORDER BY installed_item, hops DESC
),
flags AS (
  SELECT c.installed_item, bool_or(c.tree_cycle) AS tree_cycle,
         bool_or(c.lineage_cycle) AS lineage_cycle,
         -- a part was harvested from this item, or from an item whose cost it carries
         bool_or(EXISTS (SELECT 1 FROM lineage h
                         WHERE h.tenant_id = :tenant_id AND h.type = 'harvested_from'
                           AND h.predecessor_item_id = c.chain_item)) AS part_removed
  FROM chain c GROUP BY c.installed_item
),
priced AS (
  SELECT o.installed_item, o.origin_item, o.hops, it.form,
         li.id AS origin_row, li.line_id, a.kind, a.currency, li.allocated_minor,
         EXISTS (SELECT 1 FROM lineage h
                 WHERE h.tenant_id = :tenant_id AND h.type = 'harvested_from'
                   AND h.item_id = o.origin_item) AS harvested,
         f.part_removed, f.tree_cycle, f.lineage_cycle
  FROM origin o
  JOIN flags f ON f.installed_item = o.installed_item
  JOIN items it ON it.tenant_id = :tenant_id AND it.id = o.installed_item
  LEFT JOIN acquisition_line_items li ON li.tenant_id = :tenant_id AND li.item_id = o.origin_item
  LEFT JOIN acquisition_lines al ON al.tenant_id = :tenant_id AND al.id = li.line_id
  LEFT JOIN acquisitions a ON a.tenant_id = :tenant_id AND a.id = al.acquisition_id
)
SELECT installed_item, origin_item, origin_row, line_id, hops, kind, currency,
       CASE WHEN form = 'assembly' OR origin_row IS NULL OR kind = 'warranty_replacement'
            THEN NULL ELSE allocated_minor END AS attributed_minor,
       CASE WHEN form = 'assembly' THEN 'assembly: no cost of its own'
            WHEN origin_row IS NULL AND harvested
              THEN 'unknown: inside the cost of the device it was harvested from'
            WHEN origin_row IS NULL THEN 'unknown: no acquisition recorded'
            WHEN kind = 'warranty_replacement'
              THEN 'unknown: a warranty replacement with no predecessor recorded'
            WHEN allocated_minor IS NULL THEN 'unknown: share not recorded'
            WHEN part_removed THEN 'includes a removed part with no allocation'
            WHEN hops > 0 THEN 'carried from the item it replaced'
            ELSE 'own acquisition' END AS basis,
       tree_cycle, lineage_cycle
FROM priced;
-- a true tree_cycle or lineage_cycle on any row is an integrity error, not a result
```

**The total is a sum of `attributed_minor` over distinct `origin_row`, by currency**
([Reference currency](#reference-currency) prints the query), so
if a failed drive and its replacement were ever both in one tree, the cost they have
in common would count once. It is returned with its working (rule 9): the rows above,
each with its basis ("own acquisition", "carried from the item it replaced", "includes
a removed part with no allocation"), the items whose cost is unknown, and any amount
that could not be converted.

**The query carries two cycle flags and the service checks both.** `tree_cycle` comes
from the containment walk and `lineage_cycle` from the walk along *replacement for*.
Each is carried to the final rows, because a flag that stays inside a subquery tells
nobody. A true value on any row is an integrity error, and the service returns no
total.

Consequences worth stating:

- **A no-charge replacement leaves the system's cost unchanged.** pve02's failed drive
  comes out and its replacement goes in: the replacement's origin is the failed
  drive, whose share is AUD 379.00.
- **An empty slot costs nothing.** Between the removal and the replacement, the drive
  is not in pve02, and pve02's total is lower by its share. The total describes what
  is installed now, as the brief defines it.
- **The two totals stay correct whatever stage the failed original is in,** because
  neither reads the stage.
- **One system's total cannot count a share twice.** Two different systems could each
  show the same share only if a failed original and its replacement were installed in
  both at once. Each total is still right about its own tree, and inventory spending
  still counts the purchase once.
- **A harvested part adds nothing and takes nothing.** Reinstalled in the device it
  came out of, or installed in another system, it is listed with an unknown cost. The
  device's share is counted once, whole, wherever the device is.

### Expansions, shared equipment and builds

A system page shows two figures, each from the same walk (the owner's answer of
2026-11-30):

- **The system's cost:** the total of the system's own tree. It is the canonical
  figure: the most prominent on the page, and the one used wherever a single cost for
  the system is wanted. Nothing attached to the system or used with it changes it.
- **With expansions and accessories:** one second figure under it, labelled as that. It
  is the system's cost, plus the total of each attached expansion's own tree, plus the
  attributed cost of each accessory used with the system, over distinct origin rows.

**The second figure is for display, and is not a total of the system** (rule 8):

- **It is never the system's cost.** A list column, a digest, an export or an MCP
  answer that gives one cost for a system gives the first figure. Where the second is
  given, it is given beside the first, under its own label.
- **It is never summed across systems.** A shared accessory is in the second figure of
  every system it is used with, so adding two of them counts it twice. No list, report
  or export adds second figures together. Inventory spending is the figure that counts
  everything once.
- **It shows what it is made of** (rule 9): the system's cost, each attached expansion
  with its subtotal, each accessory with its cost and whether it is also used with
  other systems, the items whose cost is unknown, and any amount that could not be
  converted.

**Only open links count.** The second figure reads the *attached to* and *used with*
links to the system that are open now. An expansion that has been detached, or an
accessory no longer used with the system, is in neither figure.

**Each attached expansion** is an open `attached_to` link whose `to` item is the
system, and its subtotal is the total of the expansion's own tree. Moving the expansion
moves its subtotal, because the subtotal belongs to the expansion. An expansion is
never installed, is attached only to a device or an assembly, and is never itself a
host ([Typed links](#typed-links)), so its tree is in no system's cost and nothing
attached to the system is missing from the list. Detached, it is in no system's
figures at all.

**On the system page's tree an attached expansion is at the top level,** beside the
system's own top-level parts and marked as attached, with its own tree under it. It is
not listed under "used with". The walk down from the system does not reach it, because
an attachment is not an installation: the page reads the open `attached_to` links to
the system as well, and walks each expansion's tree.

**An accessory** is listed under "used with", with its own attributed cost. It is in
the second figure of each system it is used with, and in no other figure of any
system.

Revision 001's document had three levels: core hardware, each expansion, and "as
connected", which was the first two together. The second figure replaces "as
connected", and adds the accessories the owner asked to see.

**Bought coverage** is a `coverage` line: it is in neither total above
and counts in historical spending only. **Spent so far** on a build is the same walk
over the build's tree and over each item with an open `reserved_for` link to it, again
over distinct origin rows, so a part that is both reserved and installed counts once.

**Historical spending is not specified here.** The brief calls it "the second
measure": purchases, upgrades, repairs and bought coverage attributed to a system over
time. No milestone's scope names it, and this document does not define the
calculation (the owner's decision, 2026-11-21). It comes after M1, as issue #11 (Q12). What the tables store that the calculation will read:

- what has been in a system, and when: `installations`, open and closed, with their
  events;
- what each item cost: its share in `acquisition_line_items`;
- repairs: `case_costs`, through `cases.item_id` and `cases.system_item_id`;
- bought coverage: the `coverage` lines behind the coverages on an item.

Whoever specifies it starts from two things review of an earlier draft of this
section established. The system's own purchase counts as well as its contents'. And an
item carried into a system inside its parent has no event of its own naming that
system, so membership over time has to come from installations, and cannot always be
decided where dates are approximate or unknown
([Events and corrections](#events-and-corrections)).

**"The system" always means the system and its contents.** `system_item_id` is null
on a row about the root itself, so every read over a system selects on both columns:
its timeline is the events whose `item_id` or `system_item_id` is the system, and its
cases are those whose `item_id` or `system_item_id` is the system.

### Reference currency

Totals follow [Conventions → Money](#money). **A share has no snapshot of its own.**
The snapshot is its line's: `acquisition_lines.ref_minor`, in `ref_currency`, taken
when the line was entered. A share's part of it is derived on read, in proportion: the
share over the line's amount, times the line's snapshot. So the snapshot is stored
once, a correction to it is one write, and every figure that reads it follows.

An attributed cost joins a total in reporting currency R in one of three ways:

- at its own amount, when the `currency` of the acquisition its row is on is R;
- at its part of its line's snapshot, when the line's `ref_currency` is R;
- otherwise it is listed as not converted, with the amount and currency it does have.

The total is a second query, over the rows the cost query returns: for one tree, or
for several together (a system with its expansions, a build with its reserved parts).
`system_cost_rows` stands for those rows:

```sql
-- cost total: the cost rows of one tree or of several, added up and converted
WITH once AS (
  -- each origin row once, however many of the items in scope carry it
  SELECT DISTINCT ON (origin_row) origin_row, line_id, currency, attributed_minor
  FROM system_cost_rows
  WHERE attributed_minor IS NOT NULL
  ORDER BY origin_row
),
by_line AS (
  -- what one receipt line contributes, converted together
  SELECT o.currency, al.amount_minor, al.ref_minor, al.ref_currency,
         sum(o.attributed_minor) AS attributed_minor
  FROM once o
  JOIN acquisition_lines al ON al.tenant_id = :tenant_id AND al.id = o.line_id
  GROUP BY o.line_id, o.currency, al.amount_minor, al.ref_minor, al.ref_currency
),
converted AS (
  SELECT currency, attributed_minor,
         CASE WHEN currency = :reporting_currency THEN attributed_minor
              WHEN ref_currency = :reporting_currency AND amount_minor = 0 THEN 0
              WHEN ref_currency = :reporting_currency
                THEN div(attributed_minor * ref_minor, amount_minor)
         END AS reporting_minor
  FROM by_line
)
SELECT currency, reporting_minor IS NOT NULL AS converted,
       sum(attributed_minor) AS attributed_minor,
       sum(reporting_minor) AS reporting_minor
FROM converted
GROUP BY currency, reporting_minor IS NOT NULL;
-- a row with converted = false is listed as not converted, in its own currency
```

- **Each origin row counts once,** so a failed original and its replacement in one
  scope count their common cost once.
- **Conversion is done once per line, not once per item.** The attributed amounts that
  come from one line are added first and converted together, rounded down. So the
  items of a fully allocated line convert to exactly the line's snapshot, and a total
  never drifts by a rounding per item. An item shown alone is converted the same way.
- **A line of 0 converts to 0,** which `ck_acquisition_lines_ref_zero_when_amount_zero`
  keeps consistent with its snapshot.
- **It is never a later rate.** The figure is a proportion of a snapshot that was
  stored at entry (rule 7), and it says so (rule 9): "at the rate this receipt was
  entered at".
- **The unknowns are not in this query.** They are the rows of the cost query whose
  `attributed_minor` is null. A total is returned with both: a tree in which nothing
  is priced has no row here and a list of unknowns there, and is never shown as 0.

*Rejected: a snapshot stored on each share.* An earlier draft had one, written as the
share's proportion of the line's snapshot when the share was set. It was a second
copy: review showed that correcting, clearing or re-entering the line's snapshot left
the share's copy as it was, with nothing to say the two disagreed. Holding the copies
equal would have taken a predicate over four columns and a rounding rule at every
write. Deriving the figure needs neither.

**The case that tests it.** A drive is bought for USD 100.00 while the reference
currency is AUD, with a snapshot of AUD 150.00. The reference currency is later
changed to EUR. The drive then fails and is replaced under warranty, on a replacement
acquisition recorded in EUR. The replacement's own row is its zero. Its cost is read
from the original's row, on the **USD purchase line**: `allocated_minor = 10000` under
an acquisition whose `currency` is USD, on a line whose snapshot is 15000 in AUD. A
total in USD counts 100.00. A total in AUD counts 150.00. A total in EUR lists it as
not converted. Nothing anywhere reads 150.00 as EUR: the replacement's acquisition
holds a zero line and no share of anyone's money.

### How a line is divided

A share is explicit or unknown, never invented:

- **A line that funds one item** gives it the whole line.
- **A line with a unit price** (four drives at one price each) gives each item that
  price. The receipt states it, so it is explicit.
- **A bundle** (one price, several different things) leaves each share null until
  someone enters it.
- **A kit** (a RAM pair, a fan three-pack) is one item with a `unit_count`, and has one
  share. Units that might later be moved or claimed separately are recorded as
  separate items when they are bought, each with its own row on the line.

These sums are invariant S8, and any write to a column it reads checks it: a share or
a line's amount.

- The explicit shares a line funds add up to no more than the line's amount.
- No explicit share is accepted under an unknown amount: a part cannot be a known
  fraction of an unknown whole.

What a line's explicit shares leave over belongs to no item. It is shown on the
acquisition as not allocated, and is in inventory spending and in no system's cost.

### What moved to M2

Two operations are not in M1, by the owner's decision of 2026-11-21, and are issue #16
in the M2 milestone:

- **Splitting a kit into tracked units.** A kit bought as one item stays one item.
- **Putting a known amount on a newly tracked factory part.** The part is recorded,
  with its lineage and an unknown cost, as above.

Both divide a share after its line was recorded. An earlier draft of this document did
that by carving shares out of shares: a row could divide another row's share, and an
item's cost was its share less what had been carved from it. Review kept finding
defects in that mechanism, each in a combination the pass before had not tried. A
design review of it (on PR #6, 2026-11-21) put the cause in the representation: the
rows stored gross budgets and a parent for each share, the same parentage was derived
again from lineage, and every write had to keep the two in agreement, in two
currencies. Revision 001 therefore stores no share that is a part of another share.
What that removes: the carve parent and its key, the nested checks on shares, the
invariant that tied a carved share to lineage, and the relocation of shares when a
replacement's predecessor was corrected.

What M1 keeps is everything that reads a share and nothing that divides one twice: a
tracked part moves and keeps its acquisition, a no-charge replacement reads its cost
through *replacement for* to any depth, and a line divides among its items when it is
recorded. M2 designs redistribution, and [Later milestones](#later-milestones) says
where it starts.

## Ownership, assignment, support and roles

Four questions the brief keeps apart, in four tables. Each is an interval table, so
each has a history and each start and end can be exact, approximate or unknown.

#### `ownerships`

*Tenant-owned.* Whose an item is, over time. Every item has an owner from the moment it is confirmed.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `item_id` | uuid | no | The item. → `items`. |
| `person_id` | uuid | no | The owner. → `people`. |
| `opened_event_id` | uuid | no | The event that made them the owner. |
| `closed_event_id` | uuid | yes | The event that transferred it on. Null: the current owner. |

Standard columns: `id`, `tenant_id`.

Keys and constraints, beyond the standard ones:

- `uq_ownerships_one_open`: unique (`tenant_id`, `item_id`) where `closed_event_id IS NULL`. One owner at a time.
- `fk_ownerships_opened_event_id_events`: (`tenant_id`, `item_id`, `opened_event_id`) → `events` (`tenant_id`, `item_id`, `id`). The event is one of the same item's (`item_id`).
- `fk_ownerships_closed_event_id_events`: (`tenant_id`, `item_id`, `closed_event_id`) → `events` (`tenant_id`, `item_id`, `id`). The event is one of the same item's (`item_id`).
- `ck_ownerships_closed_by_another_event`: `closed_event_id <> opened_event_id`. A row is not opened and closed by one event.

Indexes: `ix_ownerships_person_open` (`tenant_id`, `person_id`) where `closed_event_id IS NULL`; `ix_ownerships_item` (`tenant_id`, `item_id`).

#### `assignments`

*Tenant-owned.* Who or what an item or system is for: one primary assignee, a person or a place, and any number of secondary users, who are people.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `item_id` | uuid | no | The item or system. → `items`. |
| `kind` | text, `assignment_kind` | no | Primary assignee or secondary user. |
| `person_id` | uuid | yes | The person. Null: the assignee is a place. → `people`. |
| `place_id` | uuid | yes | The place it serves. Null: the assignee is a person. → `places`. |
| `opened_event_id` | uuid | no | The event that made the assignment. |
| `closed_event_id` | uuid | yes | The event that ended it. Null: current. |

Standard columns: `id`, `tenant_id`.

Keys and constraints, beyond the standard ones:

- `uq_assignments_one_primary`: unique (`tenant_id`, `item_id`) where `kind = 'primary' AND closed_event_id IS NULL`. At most one open primary assignee.
- `uq_assignments_person_once`: unique (`tenant_id`, `item_id`, `person_id`) where `closed_event_id IS NULL AND person_id IS NOT NULL`. A person is assigned to an item once at a time, as primary or as secondary.
- `fk_assignments_opened_event_id_events`: (`tenant_id`, `item_id`, `opened_event_id`) → `events` (`tenant_id`, `item_id`, `id`). The event is one of the same item's (`item_id`).
- `fk_assignments_closed_event_id_events`: (`tenant_id`, `item_id`, `closed_event_id`) → `events` (`tenant_id`, `item_id`, `id`). The event is one of the same item's (`item_id`).
- `ck_assignments_one_assignee`: `num_nonnulls(person_id, place_id) = 1`. A person or a place, never both and never neither.
- `ck_assignments_secondary_is_a_person`: `kind = 'primary' OR person_id IS NOT NULL`. Secondary users are people.
- `ck_assignments_closed_by_another_event`: `closed_event_id <> opened_event_id`. A row is not opened and closed by one event.

Indexes: `ix_assignments_person_open` (`tenant_id`, `person_id`) where `closed_event_id IS NULL`; `ix_assignments_place_open` (`tenant_id`, `place_id`) where `closed_event_id IS NULL`; `ix_assignments_item` (`tenant_id`, `item_id`).

#### `support_periods`

*Tenant-owned.* When the administrator looks after an item. An item is supported while a row is open. The start and the end are events, so each can be exact, approximate or unknown.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `item_id` | uuid | no | The item. → `items`. |
| `opened_event_id` | uuid | no | The event that started support. |
| `closed_event_id` | uuid | yes | The event that ended it. Null: still supported. |

Standard columns: `id`, `tenant_id`.

Keys and constraints, beyond the standard ones:

- `uq_support_periods_one_open`: unique (`tenant_id`, `item_id`) where `closed_event_id IS NULL`. One open support period per item.
- `fk_support_periods_opened_event_id_events`: (`tenant_id`, `item_id`, `opened_event_id`) → `events` (`tenant_id`, `item_id`, `id`). The event is one of the same item's (`item_id`).
- `fk_support_periods_closed_event_id_events`: (`tenant_id`, `item_id`, `closed_event_id`) → `events` (`tenant_id`, `item_id`, `id`). The event is one of the same item's (`item_id`).
- `ck_support_periods_closed_by_another_event`: `closed_event_id <> opened_event_id`. A row is not opened and closed by one event.

Indexes: `ix_support_periods_item` (`tenant_id`, `item_id`).

#### `role_periods`

*Tenant-owned.* What a system is doing: a dated attribute, never a section. An item with no open row has no role, which is the only state of a part, an accessory or an expansion, and the normal state of everything in a section without system features.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `item_id` | uuid | no | The system. → `items`, with `item_form`. |
| `item_form` | text | no | The system's form, repeated here to be the third column of its key. A device or an assembly. |
| `role` | text, `system_role` | no | The role. |
| `opened_event_id` | uuid | no | The event that gave it the role. |
| `closed_event_id` | uuid | yes | The event that ended it. Null: its current role. |

Standard columns: `id`, `tenant_id`.

Keys and constraints, beyond the standard ones:

- `uq_role_periods_one_open`: unique (`tenant_id`, `item_id`) where `closed_event_id IS NULL`. One role at a time.
- `fk_role_periods_item_id_items`: (`tenant_id`, `item_id`, `item_form`) → `items` (`tenant_id`, `id`, `form`), `ON UPDATE CASCADE`. The form the row repeats is the system's own, and follows it when it is corrected.
- `ck_role_periods_role_is_for_a_system`: `item_form IN ('device', 'assembly')`. A role is for a system. A part, an accessory and an expansion have none.
- `fk_role_periods_opened_event_id_events`: (`tenant_id`, `item_id`, `opened_event_id`) → `events` (`tenant_id`, `item_id`, `id`). The event is one of the same item's (`item_id`).
- `fk_role_periods_closed_event_id_events`: (`tenant_id`, `item_id`, `closed_event_id`) → `events` (`tenant_id`, `item_id`, `id`). The event is one of the same item's (`item_id`).
- `ck_role_periods_closed_by_another_event`: `closed_event_id <> opened_event_id`. A row is not opened and closed by one event.

Indexes: `ix_role_periods_item` (`tenant_id`, `item_id`).

#### `disposals`

*Tenant-owned.* What a disposal needs beyond the stage change: who it went to when that is a business, and what came back for it. A person it went to is the item's next owner, in `ownerships`.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `item_id` | uuid | no | The disposed item. → `items`. |
| `event_id` | uuid | no | The `stage_changed` event that disposed of it. It holds the date. |
| `recipient_party_id` | uuid | yes | The business it went to. Null: it went to a person, or to nobody (recycled, lost). → `parties`. |
| `proceeds_minor` | bigint | yes | What was received for it, in minor units. Null: not known, or nothing was received. Never read as 0. |
| `proceeds_currency` | text | yes | ISO 4217 code of the proceeds. Null exactly when the amount is. |
| `proceeds_ref_minor` | bigint | yes | The proceeds in the reference currency of the day, snapshotted at entry. Null: no conversion was taken. |
| `proceeds_ref_currency` | text | yes | The snapshot's currency. Null exactly when the snapshot is. |
| `notes` | text | yes | Null: none. |

Standard columns: `id`, `tenant_id`, `created_at`.

Keys and constraints, beyond the standard ones:

- `uq_disposals_event`: unique (`tenant_id`, `event_id`). One disposal record per disposal event.
- `fk_disposals_event_id_events`: (`tenant_id`, `item_id`, `event_id`) → `events` (`tenant_id`, `item_id`, `id`). The event is one of the same item's (`item_id`).
- `ck_disposals_proceeds_pair`: `(proceeds_minor IS NULL) = (proceeds_currency IS NULL)`. An amount and its currency travel together.
- `ck_disposals_proceeds_ref_pair`: `(proceeds_ref_minor IS NULL) = (proceeds_ref_currency IS NULL)`. A snapshot and its currency travel together.
- `ck_disposals_proceeds_ref_in_another_currency`: `proceeds_ref_currency <> proceeds_currency`. A snapshot is a conversion: it is in another currency than its amount.
- `ck_disposals_proceeds_ref_zero_when_proceeds_zero`: `proceeds_minor <> 0 OR proceeds_ref_minor = 0`. Nothing converts to something: proceeds of 0 have a snapshot of 0, if they have one.
- `ck_disposals_proceeds_ref_needs_amount`: `proceeds_ref_minor IS NULL OR proceeds_minor IS NOT NULL`. A snapshot is of an amount.
- `ck_disposals_proceeds_non_negative`: `proceeds_minor >= 0 AND proceeds_ref_minor >= 0`. Amounts are not negative.
- `ck_disposals_proceeds_currency_code`: `proceeds_currency ~ '^[A-Z]{3}$' AND proceeds_ref_currency ~ '^[A-Z]{3}$'`. ISO 4217 codes.

Indexes: `ix_disposals_item` (`tenant_id`, `item_id`).

**Whose is it?** `ownerships`, one open row per item (`uq_ownerships_one_open`). Every
item has an owner: the service opens an ownership when an item is created, defaulting
to the person linked to the membership that is acting. There is no "the administrator"
to default to, and no owner is ever invented:

- **Every membership has a person.** The operation that creates a membership creates
  or links its person in the same transaction. One path writes a membership
  (`tenancy.create_principal`), and it creates the person, linked by
  `people.membership_id` in the membership's tenant, and holds the tenant to S12
  before it returns ([The invariants](#the-invariants)). Its one caller so far is a
  first claim, on all three of its paths: the setup form, the first provider sign-in
  in OIDC mode and `recovery reset-password` on an unclaimed instance (#26). Linking a
  person who already exists is M1's, with the operation that adds a user.
- **A membership's person is named as the interface names its principal:** the
  provider's display name in OIDC mode (the first of `email`, `name` and
  `preferred_username` the provider sends), else the sign-in name, both as stored.
  A principal with neither, bound at a provider that sends none of the three, gives
  its person the name of its role (`Administrator` for a claim's), because
  `people.name` is never null. The name is the person's from then on: a later change to the principal's
  display name does not rename the person, and renaming the person changes no sign-in.
- **An instance claimed before #26** has an administrator membership with no person.
  Nothing writes one for it: no migration derives a person, because rule 17 covers no
  data migration that derives records, and the instance is pre-alpha, with no release
  to carry it. S12's query reports the membership, and `create_principal` refuses to
  give that tenant another membership, naming S12. Such a database is dropped and
  claimed again, as a database stamped with the starter template's revision is.
- **An operation with no acting person** (scheduled work, which has no principal) must
  be given an owner, and is refused with the field named if it is not. In practice
  scheduled work opens drafts, and the person who confirms a draft is the default
  owner of what it creates.
 A sale, a gift or a hand-down is one `ownership_changed` event that
closes one row and opens the next, and the new owner is who it went to.

**Who or what is it for?** `assignments`:

- **Exactly one primary assignee, a person or a place.** "A person or a place, never
  both" is `ck_assignments_one_assignee`. "At most one" is
  `uq_assignments_one_primary`. "At least one" is a service check (S11), and it applies
  to every device and assembly that is not disposed: the service gives a new one the
  section's default kind of assignee and refuses to end a primary assignment without
  starting another.
- **Any number of secondary users, who are people:**
  `ck_assignments_secondary_is_a_person`, and `uq_assignments_person_once` stops the
  same person being assigned twice.
- **Installed items inherit.** An installed item's assignment is its root's, found by
  the walk up. It has no rows of its own while installed: `install` closes them in the
  same transaction, and assigning an installed item is refused (S3). Only a part is
  ever installed, so only a part ever inherits. A loose part may have an assignment and
  need not (the owner's answer to Q4), and the same goes for an accessory and an
  expansion: neither is installed, and neither is a system (the owner's answer of
  2026-11-30, Q24). Before revision 002 a monitor was a device and had to have one.
  What follows for M3 is accepted: a household user sees what is used with or attached
  to their systems, so an accessory linked to nothing, or a detached expansion, with
  no assignee of its own is not visible to a user who neither owns the item, is
  assigned it, reaches it through a system they can see, nor has read-all access. The
  owner's decision took away only the need for a primary assignee: ownership and
  read-all access still show the item, as the brief's *Users and permissions* says.
- **Lending is an assignment.** There is no lending feature and no table for one. To
  lend something, record the borrower as a person and assign the item to them. The
  note that says it is a loan goes on the `assignment_changed` event (the owner's
  answer to Q5).

**Am I looking after it?** `support_periods`. An item is supported while a row is open.
"Optional start and end dates" are the precision of its two events. Installed items
inherit their root's support, as with assignment. When an item comes out of a supported
system the operation that takes it out opens a support period for it, so a spare that
was looked after stays looked after.

**What is it doing?** `role_periods`. A role is a dated attribute of a system and has
nothing to do with its section. A role change that should come with a new assignment
is offered by the interface and is two writes in one operation, never an implied one.
Only a device or an assembly has a role: `ck_role_periods_role_is_for_a_system`, which
reads the form the row repeats ([What may go in what](#what-may-go-in-what)). `smartphone` joined the roles in revision
002: a smartphone or a tablet is a system like any other, with parts, coverage and
history, and only the menu lists those two roles apart from the rest. A phone whose
role changes to `server` is still the same device.

**Where did it go?** A disposal is a `stage_changed` event to `disposed`, with the
disposition, plus:

- an ownership change, when it went to a person (sold to Riley);
- a `disposals` row, when it went to a business, or when something came back for it.

An archived search result says why from these: "disposed: sold to Riley" is the
disposition and the open ownership. The sale price, if known, is
`disposals.proceeds_minor`. It joins no total in M1: net outlay is deferred, and the
row is there so the fact is not lost.

## Acquisitions

#### `acquisitions`

*Tenant-owned.* How one or more items arrived: one order, gift, trade, warranty replacement or harvest. One receipt, in one currency.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `kind` | text, `acquisition_kind` | no | How the items arrived. |
| `acquired_on`, `acquired_on_latest`, `acquired_precision` | dated fact | yes | When the acquisition happened: the order date of a purchase. Unknown: not recorded. |
| `condition` | text, `acquisition_condition`, default `'unknown'` | no | New, used or refurbished. Unknown is the default. |
| `seller_party_id` | uuid | yes | Who sold or gave it. Null: not recorded. → `parties`. |
| `seller_type` | text, `seller_type`, default `'unknown'` | no | A business or a private individual, as it was for this sale. Unknown is the default, and is never read as private. |
| `marketplace_party_id` | uuid | yes | The marketplace it went through. Null: none recorded. → `parties`. |
| `order_reference` | text | yes | The seller's order number. Null: none recorded. |
| `currency` | text | no | ISO 4217 code of every amount on this acquisition's lines and shares. Stored once, here. No amount entered on another receipt is ever stored under it. |
| `claim_id` | uuid | yes | `warranty_replacement` only: the claim that produced it. Null: not a replacement, or no claim was recorded. → `claims`. |
| `notes` | text | yes | Null: none. |

Standard columns: `id`, `tenant_id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `ck_acquisitions_currency_code`: `currency ~ '^[A-Z]{3}$'`. An ISO 4217 code.
- `ck_acquisitions_claim_for_replacement`: `claim_id IS NULL OR kind = 'warranty_replacement'`. Only a warranty replacement names a claim.

Indexes: `ix_acquisitions_acquired` (`tenant_id`, `acquired_on`); `ix_acquisitions_seller` (`tenant_id`, `seller_party_id`).

#### `acquisition_lines`

*Tenant-owned.* One line of a receipt. Everything the receipt charged or took off is a line, so the lines add up to what was paid.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `acquisition_id` | uuid | no | The acquisition. → `acquisitions`. |
| `position` | integer | no | Order on the receipt. |
| `kind` | text, `acquisition_line_kind` | no | `item`: funds one or more items. `coverage`: buys coverage. `shipping`: delivery and handling. `discount`: an amount taken off. `untracked`: things bought that are not inventory. |
| `description` | text | yes | The line as the receipt words it. Null: none. |
| `amount_minor` | bigint | yes | The line total in the acquisition's currency, in minor units. A discount is stored positive. Null: unknown, allowed on `item` and `coverage` lines only. Zero is a fact: a warranty replacement's line is 0. |
| `ref_minor` | bigint | yes | The line total converted to the reference currency of the day, snapshotted at entry and never recalculated. Null: no snapshot was taken, usually because the receipt was already in the reference currency. |
| `ref_currency` | text | yes | The snapshot's own currency. Null exactly when the snapshot is. It is on the row, so a snapshot can never be read under another label. |

Standard columns: `id`, `tenant_id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `uq_acquisition_lines_position`: unique (`tenant_id`, `acquisition_id`, `position`). Lines are ordered.
- `uq_acquisition_lines_one_untracked`: unique (`tenant_id`, `acquisition_id`) where `kind = 'untracked'`. An acquisition has one untracked amount.
- `ck_acquisition_lines_ref_pair`: `(ref_minor IS NULL) = (ref_currency IS NULL)`. A snapshot and its currency travel together.
- `ck_acquisition_lines_ref_currency_code`: `ref_currency ~ '^[A-Z]{3}$'`. An ISO 4217 code.
- `ck_acquisition_lines_position_positive`: `position >= 1`. An ordinal: the first line of a receipt is 1.
- `ck_acquisition_lines_amount_non_negative`: `amount_minor >= 0 AND ref_minor >= 0`. Amounts are not negative.
- `ck_acquisition_lines_amount_known_unless_item_or_coverage`: `kind IN ('item', 'coverage') OR amount_minor IS NOT NULL`. A shipping, discount or untracked line exists only to hold an amount.
- `ck_acquisition_lines_ref_needs_amount`: `ref_minor IS NULL OR amount_minor IS NOT NULL`. A snapshot is of an amount.
- `ck_acquisition_lines_ref_zero_when_amount_zero`: `amount_minor <> 0 OR ref_minor = 0`. Nothing converts to something: a line of 0 has a snapshot of 0, if it has one. A share's part of the snapshot is in proportion to the amount, so this is what keeps the proportion defined.

Indexes: `ix_acquisition_lines_acquisition` (`tenant_id`, `acquisition_id`).

#### `acquisition_line_items`

*Tenant-owned.* The link between an `item` line and each item it funded, with that item's share of the line. An item appears here once in its life, so its cost can be counted once.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `line_id` | uuid | no | The line. → `acquisition_lines`. |
| `item_id` | uuid | no | The item. → `items`. |
| `allocated_minor` | bigint | yes | The item's share of the line's amount, in the acquisition's currency. Null: unknown. Never invented, and never read as 0. It has no snapshot of its own: its part of the line's snapshot is derived on read. |

Standard columns: `id`, `tenant_id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `uq_acquisition_line_items_item`: unique (`tenant_id`, `item_id`). An item is funded once (rule 8).
- `ck_acquisition_line_items_allocated_non_negative`: `allocated_minor >= 0`. A share is not negative.

Indexes: `ix_acquisition_line_items_line` (`tenant_id`, `line_id`).

### An acquisition is a receipt

- **Kinds:** purchase, gift, trade, warranty replacement, harvest.
- **Dates:** `acquired_on` is when the acquisition happened, and is a dated fact. It is
  separate from when the item was first sold (`items.original_purchase_on`), when it
  was made (`items.manufactured_on`), when it was installed (an event) and when
  coverage starts (`coverages.starts_on`). Each can be exact, approximate or unknown
  independently, so changing one never forces a compensating edit to another.
- **Parties:** the seller and the marketplace are separate columns to `parties`, and
  the manufacturer is on the product.
- **Seller type** is `business`, `private` or `unknown`, and defaults to `unknown`.
- **Evidence** is attachments of kind `evidence` linked to the acquisition
  ([Attachments](#attachments)). An acquisition with none is shown as not evidenced.
- **Arrival** is the item's stage: `ordered`, `in_transit`, `in_hand`. An item exists
  from the moment it is ordered, so a replacement in the post is an item in transit.

### Lines

Everything on the receipt is a line, so the lines add up to what was paid:

| Kind | Holds | In inventory spending | In a system's cost |
| --- | --- | --- | --- |
| `item` | One or more items | Yes | Through shares |
| `coverage` | Bought coverage: an extended warranty, a care plan | No. Historical spending only | No |
| `shipping` | Delivery and handling | No. Reported beside it | No |
| `discount` | An amount taken off the order | No. Reported beside it | No |
| `untracked` | The brief's untracked amount: cables, keystones | No. Reported beside it | No |

What was paid is the sum of the `item`, `coverage`, `shipping` and `untracked` lines
less the `discount` lines. It is derived on read and never stored, so there is no
header total to disagree with the lines.

- **The untracked amount** is at most one line per acquisition
  (`uq_acquisition_lines_one_untracked`). Recording it is optional.
- **`shipping` and `discount`** are not in the brief. They are here for the reason the
  brief gives for the untracked amount: without them an acquisition cannot match its
  receipt, and an agent has nowhere honest to put a delivery charge. The owner
  confirmed them, and that inventory spending sums `item` lines only (Q9): when an
  item goes back for a refund, the amount that matters is what that item cost.
- **There is no quantity column.** A line for four drives has four rows in
  `acquisition_line_items`. A count stored beside them could disagree with them.
- **A used bundle** is one `item` line at the price actually paid, with a row per item
  and shares left null until someone decides them.

### Shares and harvests

`acquisition_line_items` is where "nothing is counted twice" is held:

- **An item is funded once:** `uq_acquisition_line_items_item`. An item has at most one
  row here in its life.
- **A share is a part of one line:** a row names a line and an item, and nothing else.
- **Shares never add to a total:** inventory spending does not read this table.
- **Only an `item` line funds items,** and never an assembly. Both are service checks
  (invariant S10), since the line's kind and the item's form are on other tables.

**Harvest, in the brief's senses.** Each is what M1 records; the owner's answer to Q8,
as revised on 2026-11-21.

- **Moving a tracked part** out of one machine and into another, or into spares, is a
  movement: `remove`, then `install` or a placement. The part keeps its row here and so
  keeps its acquisition. Nothing in this section changes. pve02's 512 GB boot drive is
  this case.
- **Starting to track a part that came inside a complete device** (pve02's factory
  drive) gives the part a *harvested from* row in `lineage` and a closed installation
  in the device, so that its time in the machine is history too. It gets no row here:
  what it cost is inside what the device cost. The part's cost is unknown, and the
  device's own cost stays whole and marked "includes a removed part with no
  allocation". RAM pulled from a bought system for another build is the same case.
- **A part harvested from a machine that has no purchase in the inventory** gets an
  acquisition of kind `harvest`, with one `item` line whose amount is null: how it
  arrived is known and what it cost is not. If the source machine is a record, the
  part also has its *harvested from* row, and that row is the only place the source
  is stored. An earlier draft also named the machine on the acquisition, and review
  showed the two could disagree and put the removed-part mark on the wrong device.
  One harvest acquisition can hold parts from several machines, each named by its own
  part's row. A working part pulled from a device with no known purchase date or price is
  this case.

Two service checks keep a harvested part from being paid for twice (invariant S10). A
`harvest` acquisition's `item` lines have no amount. And an item with a *harvested
from* row is funded, if at all, by a `harvest` acquisition: it cannot also be put on a
purchase line, because its price is already in the device's.

**"Items missing an acquisition"** in the attention view are items with no row here
and no *harvested from* row. A harvested part is not missing one: how it arrived is
recorded.

**A warranty replacement** is an acquisition of kind `warranty_replacement`, naming the
claim, with an `item` line of amount 0 and the replacement funded by it at 0.
`claim_id` says which claim sent it, and the *replacement for* row says which item it
replaced. They are two facts and need not name one item: a claim on a laptop can
produce a battery. The zero
is a fact. A fee charged for the exchange is a `shipping` line on it, or a row in
`case_costs`. That a replacement's `item` lines are 0 is a service check, since the
kind is on another table. A replacement's acquisition can be in any currency: it
holds only its own zeros and fees, and nobody else's amount is ever stored under it.

**Bought coverage** is a `coverage` line, and `coverages.acquisition_line_id` points
at it.

## Coverage

#### `coverage_templates`

*Tenant-owned.* A reusable description of coverage, such as "manufacturer warranty, five years from purchase". Applying it to an item creates that item's own `coverages` row, so one drive's coverage can change without touching its neighbours'.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `name` | text | no | The template's name. |
| `type` | text, `coverage_type` | no | The kind of coverage. |
| `provider_party_id` | uuid | yes | Who provides it. Null: not recorded. → `parties`. |
| `product_id` | uuid | yes | The model it is offered for by default. Null: any. → `products`. |
| `duration_months` | integer | yes | The term. Null: the template sets no term. |
| `terms` | text | yes | Null: none. |
| `claim_instructions` | text | yes | Null: none. |
| `claim_via_party_id` | uuid | yes | Who a claim goes to. Null: not recorded. → `parties`. |
| `archived_at` | timestamptz | yes | Null: current. |

Standard columns: `id`, `tenant_id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `uq_coverage_templates_name`: unique (`tenant_id`, `lower(name)`). One template per name.
- `ck_coverage_templates_duration_positive`: `duration_months > 0`. A term has a length.

#### `coverages`

*Tenant-owned.* A warranty, extended warranty or protection, linked to the items it covers. An item with no coverage row has unknown coverage, which is not expired coverage (rule 6).

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `type` | text, `coverage_type` | no | The kind of coverage. |
| `name` | text | yes | The plan's name. Null: none. |
| `provider_party_id` | uuid | yes | Who provides it. Null: not recorded. → `parties`. |
| `template_id` | uuid | yes | The template it was created from. Null: entered directly. → `coverage_templates`. |
| `acquisition_line_id` | uuid | yes | The `coverage` line that bought it. Null: it was not bought separately. → `acquisition_lines`. |
| `starts_on`, `starts_on_latest`, `starts_precision` | dated fact | yes | When coverage starts. Unknown: not recorded. |
| `duration_months` | integer | yes | The term. Null: no term recorded. |
| `ends_on`, `ends_on_latest`, `ends_precision` | dated fact | yes | When coverage ends. Unknown: the end is not known, or the coverage is open-ended. Never read as expired. |
| `end_basis` | text, `coverage_end_basis` | yes | Where the end date comes from: entered as recorded, calculated from the start and the term, or confirmed by the provider. Null exactly when the end is unknown. |
| `basis_note` | text | yes | Why a provider-confirmed date stands in place of the calculation. Null: none. |
| `open_ended` | boolean, default `false` | no | True for coverage with no fixed end, such as a lifetime warranty. |
| `terms` | text | yes | Null: none. |
| `claim_instructions` | text | yes | Null: none. |
| `claim_via_party_id` | uuid | yes | Who a claim goes to. Null: not recorded. → `parties`. |
| `notes` | text | yes | Null: none. |

Standard columns: `id`, `tenant_id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `uq_coverages_acquisition_line`: unique (`tenant_id`, `acquisition_line_id`). A coverage line buys one coverage.
- `ck_coverages_duration_positive`: `duration_months > 0`. A term has a length.
- `ck_coverages_basis_when_end_known`: `(ends_precision = 'unknown') = (end_basis IS NULL)`. A known end says where it comes from, and an unknown end has no basis.
- `ck_coverages_open_ended_has_no_end`: `NOT open_ended OR ends_precision = 'unknown'`. Open-ended coverage has no end date.
- `ck_coverages_ends_not_before_start`: `ends_on_latest >= starts_on`. Coverage does not certainly end before it starts. An unknown start or end is not compared.
- `ck_coverages_calculated_matches_inputs`: `end_basis IS DISTINCT FROM 'calculated' OR COALESCE(duration_months IS NOT NULL AND starts_precision <> 'unknown' AND ends_precision <> 'unknown' AND ends_on = (starts_on + make_interval(months => duration_months))::date AND ends_on_latest = (starts_on_latest + make_interval(months => duration_months))::date, false)`. A calculated end is the start plus the term, at both ends of the start's range. Its precision is whatever those two results make it: exact when they land on the same day, approximate otherwise, which the end's own shape check then holds. The stored date cannot drift from its basis (rule 9). `COALESCE` makes an unknown result a refusal.
- `ck_coverages_confirmed_has_note`: `end_basis IS DISTINCT FROM 'provider_confirmed' OR basis_note IS NOT NULL`. A provider-confirmed date says why.

Indexes: `ix_coverages_ends` (`tenant_id`, `ends_on`).

#### `coverage_items`

*Tenant-owned.* Which items a coverage covers.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `coverage_id` | uuid | no | The coverage. → `coverages`. |
| `item_id` | uuid | no | A covered item. → `items`. |

Standard columns: `id`, `tenant_id`, `created_at`.

Keys and constraints, beyond the standard ones:

- `uq_coverage_items_pair`: unique (`tenant_id`, `coverage_id`, `item_id`). An item is on a coverage once.

Indexes: `ix_coverage_items_item` (`tenant_id`, `item_id`).

#### `coverage_usage_limits`

*Tenant-owned.* A usage limit that ends coverage early, whichever comes first: written data, power-on hours, pages, distance. Stored from M1 and compared with nothing until M4's telemetry.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `coverage_id` | uuid | yes | The coverage the limit is on. Null: it is on a template. → `coverages`. |
| `template_id` | uuid | yes | The template the limit is on. Null: it is on a coverage. → `coverage_templates`. |
| `metric` | text, `usage_metric` | no | What is limited. |
| `limit_value` | numeric | no | The limit. Not money. |
| `unit` | text | no | The unit as stated, such as `TB` or `h`. |

Standard columns: `id`, `tenant_id`, `created_at`.

Keys and constraints, beyond the standard ones:

- `uq_coverage_usage_limits_coverage_metric`: unique (`tenant_id`, `coverage_id`, `metric`). One limit per metric on a coverage.
- `uq_coverage_usage_limits_template_metric`: unique (`tenant_id`, `template_id`, `metric`). One limit per metric on a template.
- `ck_coverage_usage_limits_one_owner`: `num_nonnulls(coverage_id, template_id) = 1`. A limit is on a coverage or on a template.
- `ck_coverage_usage_limits_limit_positive`: `limit_value > 0`. A limit is a positive amount.

**Coverage is linked to the items it covers** through `coverage_items`. An item can
have several coverages at once, and one coverage can cover several items.

**Templates are applied per item.** The four NAS drives share one template, and
applying it creates four `coverages` rows, one per drive, each with its own dates.
When one drive is replaced, only that drive's row changes. *Rejected: one coverage row
shared by the four drives.* The first claim would have to split it. `template_id`
remembers where a row came from and nothing reads it afterwards: editing a template
never changes coverage already applied.

**Bought coverage is an acquisition.** An extended warranty or a care plan is a
`coverage` line on an acquisition, with its cost, and `acquisition_line_id` points at
it. `uq_coverages_acquisition_line` keeps one line to one coverage. A plan paid
monthly is not tracked payment by payment: the brief links it out to a subscription
tracker.

**The three bases (rule 9).** `end_basis` says where the end date comes from:

| Basis | Meaning | What the schema holds |
| --- | --- | --- |
| `recorded` | The date was entered as it was found | Nothing more |
| `calculated` | The date is the start plus the term | `ck_coverages_calculated_matches_inputs`: each end of the stored date equals the matching end of the start plus `duration_months`. Its precision is what those two results make it, exact when they are the same day. The inputs stay on the row, so the basis can always be shown, and the stored date cannot drift from them |
| `provider_confirmed` | The provider stated the date, overriding the calculation | `ck_coverages_confirmed_has_note`: a note says why. The start and the term stay on the row, so the calculation it overrides can still be shown |

The end date is stored even when calculated, because "coverage ending in the next six
months" sorts and filters on it. The check is what keeps a stored derived value honest.
The service asks the database for the calculated date, so the two cannot disagree
about what a month is at the end of a short one.

**What a null end means.** `ends_precision = 'unknown'` with `open_ended` false: the
end is not known. With `open_ended` true: there is no fixed end. Neither is ever
expired. Coverage has expired only when `ends_on_latest` is before today. An item with
no coverage rows has unknown coverage, and appears in the data-debt view, not in a
list of expired coverage (rule 6).

**New ownership or a replacement does not restart coverage.** A replacement item gets
the coverage the supplier states: either it is added to the original's coverage
(`coverage_items`), or a new row is entered. Nothing creates coverage as a side
effect.

**Usage limits are stored and compared with nothing in M1.** `metric` is a vocabulary
so that M4's telemetry can be matched to it. "Whichever comes first" needs no column:
coverage ends at its date or at any of its limits.

**Coverage types.** The three the brief has for M1. Statutory rights are deferred, and
arrive as a new value of `coverage_type` with a regional rule set
([Later milestones](#later-milestones)). The seller and seller type they depend on are
already on every acquisition.

## Cases and claims

#### `cases`

*Tenant-owned.* A failure or maintenance matter concerning one item: symptoms, entries, costs and outcome.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `item_id` | uuid | no | The affected item. → `items`. |
| `kind` | text, `case_kind` | no | Failure or maintenance. |
| `status` | text, `case_status`, default `'open'` | no | Open or resolved. |
| `title` | text | no | A one-line summary. |
| `symptoms` | text | yes | Null: none recorded. |
| `first_symptoms_on`, `first_symptoms_on_latest`, `first_symptoms_precision` | dated fact | yes | When the trouble was first noticed. Unknown: not recorded. |
| `failure_event_id` | uuid | yes | The `condition_changed` event that recorded the failure. It holds the failure date. Null: the case has no failure event, such as maintenance. |
| `system_item_id` | uuid | yes | The system the item was in. Null: it was in none, or that was not recorded. → `items`. |
| `installation_id` | uuid | yes | The installation the item was in. It gives the slot, which is what makes slot history. Null: not installed, or not recorded. |
| `reported_by_person_id` | uuid | yes | The household user who reported it (M3). Null: the administrator opened it. → `people`. |
| `outcome` | text | yes | What came of it, in words. Null: none yet. |
| `resolved_on`, `resolved_on_latest`, `resolved_precision` | dated fact | yes | When the case was resolved. Unknown: not resolved, or resolved at a time nobody recorded. |

Standard columns: `id`, `tenant_id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `fk_cases_installation_id_installations`: (`tenant_id`, `item_id`, `installation_id`) → `installations` (`tenant_id`, `item_id`, `id`). The installation is one of the case's own item's.
- `fk_cases_failure_event_id_events`: (`tenant_id`, `item_id`, `failure_event_id`) → `events` (`tenant_id`, `item_id`, `id`). The event is one of the same item's (`item_id`).
- `ck_cases_resolved_date_needs_status`: `resolved_precision = 'unknown' OR status = 'resolved'`. Only a resolved case has a resolution date.
- `ck_cases_resolved_not_before_symptoms`: `resolved_on_latest >= first_symptoms_on`. A case is not certainly resolved before its first symptoms. An unknown date is not compared.
- `ck_cases_failure_event_for_failure`: `failure_event_id IS NULL OR kind = 'failure'`. Only a failure has a failure event.
- `ck_cases_system_is_another_item`: `system_item_id <> item_id`. A case about the system itself names no system.

Indexes: `ix_cases_item` (`tenant_id`, `item_id`); `ix_cases_system` (`tenant_id`, `system_item_id`); `ix_cases_installation` (`tenant_id`, `installation_id`); `ix_cases_open` (`tenant_id`, `status`).

#### `claims`

*Tenant-owned.* A case taken to a supplier. Its progress is a status and a follow-up date, with dated entries on the case. Claim progress lives here and nowhere on the item (rule 3).

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `case_id` | uuid | no | The case. → `cases`. |
| `party_id` | uuid | yes | Who the claim is with. Null: not recorded. → `parties`. |
| `coverage_id` | uuid | yes | The coverage claimed under. Null: none recorded. → `coverages`. |
| `reference` | text | yes | The supplier's reference, such as an RMA number. Null: none yet. |
| `status` | text, `claim_status`, default `'open'` | no | Open, waiting on the supplier, or resolved. |
| `follow_up_on` | date | yes | When to chase it. A plan, not a fact, so it has no precision. Null: no follow-up set. |
| `outcome` | text, `claim_outcome` | yes | How it ended. Null: not resolved, or resolved with no outcome recorded. |

Standard columns: `id`, `tenant_id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `uq_claims_tenant_id_case_id_id`: unique (`tenant_id`, `case_id`, `id`). The target of the three-column key from `case_entries`.
- `ck_claims_outcome_when_resolved`: `outcome IS NULL OR status = 'resolved'`. Only a resolved claim has an outcome.

Indexes: `ix_claims_follow_up` (`tenant_id`, `follow_up_on`) where `status <> 'resolved'`.

#### `case_entries`

*Tenant-owned.* A dated entry on a case: a note, an action taken, a diagnostic, a piece of correspondence. A claim's progress is its entries.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `case_id` | uuid | no | The case. → `cases`. |
| `claim_id` | uuid | yes | The claim the entry is about. Null: it is about the case as a whole. |
| `kind` | text, `case_entry_kind` | no | What sort of entry. |
| `occurred_at`, `occurred_at_latest`, `occurred_precision` | dated fact | yes | When it happened. Unknown: nobody knows when. |
| `recorded_at` | timestamptz, default `now()` | no | When it was recorded. |
| `body` | text | no | The entry. |

Standard columns: `id`, `tenant_id`.

Keys and constraints, beyond the standard ones:

- `fk_case_entries_claim_id_claims`: (`tenant_id`, `case_id`, `claim_id`) → `claims` (`tenant_id`, `case_id`, `id`). The claim is one of this case's.

Indexes: `ix_case_entries_case` (`tenant_id`, `case_id`, `occurred_at`).

#### `case_costs`

*Tenant-owned.* Money spent on a case: a repair, a part that is not inventory, a shipping fee for a return. It counts in historical spending only, never in inventory spending and never in a system's hardware cost (rule 8).

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `case_id` | uuid | no | The case. → `cases`. |
| `description` | text | no | What it was for. |
| `amount_minor` | bigint | yes | The amount, in minor units. Null: a cost was incurred and its amount is unknown. Never read as 0. |
| `currency` | text | no | ISO 4217 code. |
| `ref_minor` | bigint | yes | The amount in the reference currency of the day, snapshotted at entry. Null: no snapshot. |
| `ref_currency` | text | yes | The snapshot's currency. Null exactly when the snapshot is. |
| `incurred_on`, `incurred_on_latest`, `incurred_precision` | dated fact | yes | When the cost was incurred. Unknown: not recorded. |
| `party_id` | uuid | yes | Who was paid. Null: not recorded. → `parties`. |

Standard columns: `id`, `tenant_id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `ck_case_costs_currency_code`: `currency ~ '^[A-Z]{3}$' AND ref_currency ~ '^[A-Z]{3}$'`. ISO 4217 codes.
- `ck_case_costs_ref_pair`: `(ref_minor IS NULL) = (ref_currency IS NULL)`. A snapshot and its currency travel together.
- `ck_case_costs_ref_in_another_currency`: `ref_currency <> currency`. A snapshot is a conversion: it is in another currency than its amount.
- `ck_case_costs_ref_zero_when_amount_zero`: `amount_minor <> 0 OR ref_minor = 0`. Nothing converts to something: a cost of 0 has a snapshot of 0, if it has one.
- `ck_case_costs_ref_needs_amount`: `ref_minor IS NULL OR amount_minor IS NOT NULL`. A snapshot is of an amount.
- `ck_case_costs_amount_non_negative`: `amount_minor >= 0 AND ref_minor >= 0`. Amounts are not negative.

Indexes: `ix_case_costs_case` (`tenant_id`, `case_id`).

**A case** concerns one item, and records the system it was in (`system_item_id`) and
the installation it was in (`installation_id`). The installation gives the slot, and
**slot history** is cases joined to installations by slot: pve02's two failures in
"M.2 slot 2" are two cases whose installations share a `slot_id`. The inventory shows
the pattern and does not diagnose it. A three-column key holds a case's installation
to the case's own item, so slot history cannot be read through another item's
installation. A case about the system itself has the system as
its `item_id` and a null `system_item_id`, so a system's cases are those with the
system in either column.

**Recording a failure** is two rows in one operation: a `condition_changed` event to
`failed`, which holds the failure date, and a case whose `failure_event_id` points at
it and whose `first_symptoms_on` holds when the trouble began. The drive's condition
is now `failed`, and its installation is untouched until someone records a removal
(rule 3).

**A claim** is a case taken to a supplier, kept as simple as the brief asks: a status,
a follow-up date and dated entries. A case can have more than one claim, one after
another (the retailer declines, the manufacturer accepts). The three-column key from
`case_entries` holds an entry's claim to the entry's own case.

**A replacement** that a claim produces is an acquisition of kind
`warranty_replacement` naming the claim, and a `lineage` row. Neither is a column on
the claim.

**Entries have two dates,** like events: when it happened, with a precision, and when
it was recorded. They are not in `events` because they are about a matter, not a
change to the hardware.

**Costs** on a case (a repair, a shipping fee for a return) are `case_costs`. They
count in historical spending only.

## Changesets

#### `changesets`

*Tenant-owned.* A draft changeset and, once confirmed, the record of what it created. The draft's records exist only inside `manifest`. No other table holds a draft row, apart from the tags and files the draft holds for itself.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `status` | text, `changeset_status`, default `'draft'` | no | Draft or confirmed. A discarded changeset is deleted, not marked. |
| `source` | text, `write_source` | no | What wrote it. |
| `title` | text | yes | A label for the review list. Null: none. |
| `source_notes` | text | yes | The agent's or importer's notes on where the data came from. Null: none. |
| `manifest` | jsonb | no | The ordered operations with their temporary local ids, and the rows an import skipped (Changesets → The manifest). |
| `revision` | integer, default `0` | no | Bumped on every edit to the draft, so two editors cannot overwrite each other. |
| `result` | jsonb | yes | Written at confirm: each local id and the record it became. Null: still a draft. |
| `created_by_principal_id` | uuid | yes | Who opened it. Null: scheduled work with no signed-in caller. → `principal`. |
| `confirmed_at` | timestamptz | yes | Null: still a draft. |
| `confirmed_by_principal_id` | uuid | yes | Who confirmed it. Null: still a draft. → `principal`. |

Standard columns: `id`, `tenant_id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `uq_changesets_tenant_id_id_status`: unique (`tenant_id`, `id`, `status`). The target of the three-column key from `audit_log`, which lets an audit row name a confirmed changeset and never a draft.
- `ck_changesets_confirmed_fields`: `(status = 'confirmed') = (confirmed_at IS NOT NULL) AND (status = 'confirmed') = (result IS NOT NULL) AND (status = 'confirmed') = (confirmed_by_principal_id IS NOT NULL)`. A confirmed changeset says when, by whom and what it became. A draft says none of them.
- `ck_changesets_manifest_has_version`: `CASE WHEN jsonb_typeof(manifest -> 'version') = 'number' THEN (manifest ->> 'version')::numeric >= 1 AND (manifest ->> 'version')::numeric = trunc((manifest ->> 'version')::numeric) ELSE false END`. The manifest says which version of the format it is: a whole number from 1. The version is stored once, inside the manifest. The check reads the number's value, not how it is written, so `1.0` is 1, as JSON has it. The `CASE` casts only a number, and makes a missing or non-numeric version a refusal.
- `ck_changesets_revision_non_negative`: `revision >= 0`. A counter: 0 until the first edit.

Indexes: `ix_changesets_status` (`tenant_id`, `status`, `created_at`).

#### `changeset_files`

*Tenant-owned.* A file uploaded for a draft, such as the receipt an agent read. It becomes an `attachments` row at confirm, pointing at the same stored bytes. Until then nothing outside the draft can see it.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `changeset_id` | uuid | no | The draft. Discarding it deletes the row. → `changesets`, `ON DELETE CASCADE`. |
| `local_id` | text | no | The temporary id the manifest uses for the file. |
| `filename` | text | no | The original file name. |
| `media_type` | text | no | The MIME type. |
| `byte_size` | bigint | no | The size. |
| `sha256` | text | no | The content digest. |

Standard columns: `id`, `tenant_id`, `created_at`.

Keys and constraints, beyond the standard ones:

- `uq_changeset_files_local_id`: unique (`tenant_id`, `changeset_id`, `local_id`). Local ids are unique in a draft.
- `ck_changeset_files_byte_size_non_negative`: `byte_size >= 0`. A size is not negative. An empty file is 0.
- `ck_changeset_files_sha256_shape`: `sha256 ~ '^[0-9a-f]{64}$'`. The digest is 64 lower-case hexadecimal digits, because the file's storage key is made from it.

### Staging apart from the live tables

A draft changeset is one row of `changesets`. Everything it would create exists only
as JSON in `manifest`. **No table has an `is_draft` column,** and no live table holds a
row for a drafted record. Two tables hold things a draft keeps for itself, and neither
is reachable from a live record:

- `asset_tags` rows in state `reserved`: the explicit tags the draft holds
  ([Asset tags](#asset-tags));
- `changeset_files`: files uploaded for the draft, such as the receipt an agent read.

Both cascade when the draft is deleted. So a draft is invisible to every query, every
unique index except the tag's, every tree walk and every visibility predicate, without
any of them having to remember it.

**Nothing permanent holds a draft's contents, or points at a draft.** The audit log is
the one permanent table that knows about changesets. A write to a draft is audited as
one row about the changeset itself, with no image and no key to the changeset, only
its id. `audit_log.changeset_id` can name a confirmed changeset and never a draft, by
a three-column key. So deleting a draft is never blocked, and leaves nothing of it
behind ([The audit log](#the-audit-log-rule-17)).

**Only creation is drafted.** A changeset holds operations that create records and
operations that relate them. A move, an edit or a failure recorded against confirmed
records, with nothing new created, is written directly.

### The manifest

`manifest` is a JSON document. This schema fixes its envelope, and M1's service
functions define the operations, since an operation is a service function's name and
its arguments.

```json
{
  "version": 1,
  "operations": [
    {"n": 1, "op": "create_assembly", "local_id": "t1",
     "args": {"name": "ATLAS", "asset_tag": "LAB00034"}},
    {"n": 2, "op": "create_item", "local_id": "t2",
     "args": {"form": "part", "product": {"id": "9c1f…"}}},
    {"n": 3, "op": "install", "args": {"item": {"local": "t2"}, "parent": {"local": "t1"}}},
    {"n": 4, "op": "install",
     "args": {"item": {"id": "5b2e…"}, "parent": {"local": "t1"}},
     "observed": {"item": {"installation_id": "77aa…", "placement_id": null}}}
  ],
  "skipped": [
    {"source_row": 16, "label": "Keystone blanks", "amount_minor": 4000,
     "currency": "AUD", "reason": "not tracked"}
  ]
}
```

- **`operations`** is ordered. Each has a number, a verb, its arguments and, when it
  creates a record, a temporary `local_id`. The explicit tag is on the assembly: a
  system uses tags by default and a part does not, so the same tag on the part would
  be refused when the operation was added
  ([Which kinds use tags](#which-kinds-use-tags)).
- **A reference is `{"local": …}` or `{"id": …}`,** never a bare string. A local
  reference names a record created earlier in the same manifest. An id names a
  confirmed record. A tag or an external reference given by a caller is resolved to
  an id when the operation is added. Nothing outside a changeset can hold a local id,
  so nothing outside can refer to a draft record.
- **`observed`** is on an operation that changes a confirmed record: the state of that
  record the operation was validated against when it was added.
- **`skipped`** lists what an import chose not to create, with the reason, so the
  review screen can show it and nothing disappears without a decision.

Editing or discarding one record edits the JSON. Removing a record that later
operations refer to removes those operations too, after the review screen has shown
them. `revision` is bumped on every edit, and an edit that names a stale revision is
refused, so two editors cannot overwrite each other.

*Rejected: a row per operation.* The brief settles on one self-contained staging
record. The manifest is read and written whole, reordering is a rewrite, and a row per
operation would need its own table of temporary ids.

### Preview, confirm and discard

**Adding an operation** validates it against the manifest so far and the live tables,
by the same rolled-back replay that preview uses. An agent hears about a mistake while
it is still working. A long draft pays for that replay on every addition. If M1
measures it as too slow, the thing to change is how much is replayed, not which code
does the checking.

**Preview is a dry run.** The service opens a transaction, replays the manifest
through the ordinary service functions, reads the result back for the review screen,
and rolls back. There is no second validation path: what preview accepts is what
confirm accepts, because it is the same code on the same data (rule 16). The replayed
functions take the write gate like any write, and it is released at the rollback.
Auto-increment tags shown in a preview are what confirm would allocate if nothing else
were confirmed first, and they are given back by the rollback.

**Confirm is the same replay, committed.** In one transaction, under the write gate:

1. Lock the changeset row and check it is still a draft at the expected `revision`.
2. Replay every operation in order through the service functions. Each one runs the
   same checks as a direct write, against the live tables as they are now.
3. Turn the draft's reserved tags into assigned ones, and allocate auto-increment tags.
4. Write external references. Turn `changeset_files` rows into `attachments` rows and
   their links.
5. Each replayed function writes its audit rows as it goes, one per row created, each
   naming the changeset.
6. Set `status`, `confirmed_at`, `confirmed_by_principal_id` and `result`. The key from
   `audit_log` to a confirmed changeset is checked at commit, by which time this step
   has made the changeset confirmed.

If anything is refused, nothing is applied, and the refusal names the operation and
the rule.

**Discard** deletes the changeset row, or edits one record out of the manifest. The
audit log keeps who opened the draft, who edited it and who discarded it, each with
its time and source, and nothing of what it held. Those rows name the draft by its id
in `entity_id`, which is not a foreign key, so they do not stop the delete and they
outlive it. The rows a draft holds for itself (a staged file, a reserved tag) have no
audit rows of their own while it is a draft: reserving a tag or staging a file is an
edit to the draft, and is audited as one. So once the changeset row is deleted, the
draft's contents are in no table, which is what "discarded completely" means (rule
4). The bytes of its staged files go too: a stored
file is deleted from the attachment store when no `attachments` row and no
`changeset_files` row holds its key any longer.

### A draft that touches a live record

Take the issue's example: a draft holds a new assembly and an operation that installs
a confirmed drive, currently installed in another machine, into it.

1. **The install is an operation in the manifest.** It is not applied when it is
   added. The drive's live rows do not change while the draft waits.
2. **It is validated when it is added,** against the drive's live state at that
   moment, and that state is written into the operation as `observed`: here, the id of
   the drive's open installation.
3. **Preview shows the change to the live record.** The replay runs the real `install`
   on the real drive, so the review screen shows the drive leaving its current
   installation as well as arriving in the new assembly. The reviewer sees what
   confirm will close.
4. **At confirm it is checked against the drive's live state at that moment, under the
   write gate.** The replay first compares `observed` with the drive's state now. If
   the drive has been moved, removed or installed elsewhere since the draft was made,
   **confirm fails and names the drive and the operation.** Nothing is applied. It
   does not silently take the drive from wherever it now is.
5. **If the state is unchanged,** `install` runs exactly as it would for a direct
   write: it closes the open installation and opens the new one, in the confirming
   transaction.

What `observed` holds for each kind of live record touched: an item being installed,
moved or placed has its open installation and open placement; an expansion being
attached has its open *attached to* link; a slot being filled on a confirmed parent
has its occupant. Two
drafts that both want the same live drive can both be valid as drafts. The first to
confirm wins, and the second fails at step 4.

### Tags, references and provenance

- **Auto-increment tags are allocated at confirm,** so a discarded draft never burns a
  number.
- **Explicit tags are reserved when drafted,** and held from then on.
- **External references are written at confirm.** Two drafts that claim the same
  `(source, external id)` are not held apart while both are drafts. The second to
  confirm is refused by `uq_external_references_pair`, and the refusal names the pair.
- **`result`** maps each `local_id` to the record it became. With the audit rows'
  `changeset_id`, it is the record of what a changeset created.

Confirmation happens in the interface in M1. Nothing in these tables depends on that:
`confirmed_by_principal_id` records who it was.

## External references

#### `external_references`

*Tenant-owned.* Where a record came from: a (source, external id) pair pointing at exactly one item, product, place, person or acquisition.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `source` | text | no | The source system's key, such as `oldtool`, `unifi` or `action1`. |
| `external_id` | text | no | The record's id in that source, such as `asset/27`. |
| `item_id` | uuid | yes | Set when the reference points at an item. → `items`. |
| `product_id` | uuid | yes | Set when it points at a product. → `products`. |
| `place_id` | uuid | yes | Set when it points at a place. → `places`. |
| `person_id` | uuid | yes | Set when it points at a person. → `people`. |
| `acquisition_id` | uuid | yes | Set when it points at an acquisition. → `acquisitions`. |
| `matched_by` | text, `external_reference_match` | no | How the reference was established: carried by an import, confirmed from a serial or MAC match, or entered by hand. |

Standard columns: `id`, `tenant_id`, `created_at`.

Keys and constraints, beyond the standard ones:

- `uq_external_references_pair`: unique (`tenant_id`, `source`, `external_id`). A pair is unique in a tenant, across every kind of record (rule 14).
- `ck_external_references_one_target`: `num_nonnulls(item_id, product_id, place_id, person_id, acquisition_id) = 1`. A pair points at exactly one record.
- `ck_external_references_source_shape`: `source ~ '^[a-z0-9][a-z0-9_.-]*$'`. A source key has no colon, so `source:external_id` splits at the first colon.
- `ck_external_references_external_id_not_blank`: `btrim(external_id) <> ''`. An external id has text.

Indexes: `ix_external_references_item` (`tenant_id`, `item_id`); `ix_external_references_product` (`tenant_id`, `product_id`); `ix_external_references_place` (`tenant_id`, `place_id`); `ix_external_references_person` (`tenant_id`, `person_id`); `ix_external_references_acquisition` (`tenant_id`, `acquisition_id`).

**One pair, one record, across five kinds of record (rule 14).** The table has one
nullable foreign key per kind, and three constraints do the work:

- `uq_external_references_pair`: `(tenant_id, source, external_id)` is unique. The
  index does not include the kind, so `unifi:abc` cannot be claimed by an item and
  also by a place.
- `ck_external_references_one_target`: exactly one of the five target columns is set.
- Each target column is a composite foreign key, so the record exists and is in the
  same tenant.

A record can have any number of references: several rows point at it.

Rejected:

- **A polymorphic pair** (`entity_type`, `entity_id`) with no foreign key. The database
  could not refuse a reference to a row that does not exist, or to another tenant's
  row.
- **A reference table per kind.** Each would be unique alone, but "a pair points at
  exactly one record" spans all five, and no index could hold it.

**How an import uses it, and what makes a re-import a no-op (rules 14 and 21).** An
import finds an existing record in one of two ways, and creates one only when neither
finds it:

- **By the pair.** A row from another source (a converted spreadsheet, a controller, an
  RMM) carries a `(source, external id)` for each record of the five kinds, such as
  `sheet:row/7`. The importer looks the pair up in the caller's tenant: found means
  update or skip, never create. When it creates the record, confirm writes the pair,
  so the same file imported again finds every record it made. A row of one of these
  kinds with no pair cannot be imported twice safely, so the format requires one.
- **By the id.** A Serialbox archive's rows carry the ids their records had, and an
  import keeps them. A record whose id already exists in the caller's tenant is that
  record. So re-importing an archive is a no-op for every table, including the ones
  that cannot carry a pair, on the instance that wrote it or on another. This is
  possible because ids are generated by the application and are unique everywhere.

For a record with no reference yet, the importer may fall back to a serial or MAC
match, which is proposed for confirmation and never applied silently. A confirmed
match is saved as a reference with `matched_by` saying how, so the next run finds it
by the pair.

One thing is left to the M1 work that declares the CSV format (rule 21): how a row
from another source that is not one of the five kinds (a coverage, an installation, a
line) is recognised on a second import. It has no pair of its own and no Serialbox id.
The format has to give each such row a key under its parent's reference, and this
schema needs no new table for it.

**As an identifier.** Anywhere the API or MCP takes an id, it also takes
`source:external_id`, split at the first colon and resolved in the caller's tenant.
`ck_external_references_source_shape` keeps colons out of the source.

## Attachments

#### `attachments`

*Tenant-owned.* A file record: a photo, a manual, or evidence such as a receipt. The row points into the instance's attachment store by key, or out to a document held in another system. It never holds the bytes.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `kind` | text, `attachment_kind` | no | What it is. `evidence` is what the visibility rule hides from users and puts behind the sensitive scope. |
| `storage` | text, `attachment_storage` | no | `stored`: in the instance's attachment store. `linked`: held elsewhere and referred to. |
| `filename` | text | yes | The original file name. Null: a linked document with no name recorded. |
| `media_type` | text | yes | The MIME type. Null: not known for a linked document. |
| `byte_size` | bigint | yes | The size. Null: a linked document. |
| `sha256` | text | yes | The content digest. Null: a linked document. |
| `external_source` | text | yes | The system that holds a linked document, such as `paperless`. Null: stored here. |
| `external_id` | text | yes | The document's id there. Null: stored here. |
| `external_url` | text | yes | A link to it. Null: none recorded. |
| `description` | text | yes | Null: none. |

Standard columns: `id`, `tenant_id`, `created_at`.

Keys and constraints, beyond the standard ones:

- `ck_attachments_stored_shape`: `(storage = 'stored') = (sha256 IS NOT NULL) AND (storage = 'stored') = (byte_size IS NOT NULL)`. A stored file has its digest and size, and a linked one has neither.
- `ck_attachments_stored_has_name`: `storage <> 'stored' OR (filename IS NOT NULL AND media_type IS NOT NULL)`. A stored file has a name and a media type.
- `ck_attachments_byte_size_non_negative`: `byte_size >= 0`. A size is not negative. An empty file is 0.
- `ck_attachments_linked_shape`: `(storage = 'linked') = (external_source IS NOT NULL) AND (storage = 'linked') = (external_id IS NOT NULL)`. A linked document names its system and its id there.
- `ck_attachments_sha256_shape`: `sha256 ~ '^[0-9a-f]{64}$'`. The digest is 64 lower-case hexadecimal digits, because the file's storage key is made from it. A linked document has none.

Indexes: `ix_attachments_sha256` (`tenant_id`, `sha256`).

#### `attachment_links`

*Tenant-owned.* What an attachment is attached to: exactly one item, product, acquisition, coverage, case or case entry. Every read reaches an attachment through this table, which is where the visibility rule applies.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `attachment_id` | uuid | no | The file. → `attachments`. |
| `item_id` | uuid | yes | Set when it is attached to an item. → `items`. |
| `product_id` | uuid | yes | Set when it is attached to a product. → `products`. |
| `acquisition_id` | uuid | yes | Set when it is attached to an acquisition. → `acquisitions`. |
| `coverage_id` | uuid | yes | Set when it is attached to a coverage. → `coverages`. |
| `case_id` | uuid | yes | Set when it is attached to a case. → `cases`. |
| `case_entry_id` | uuid | yes | Set when it is attached to a case entry. → `case_entries`. |
| `note` | text | yes | What the file shows. Null: none. |

Standard columns: `id`, `tenant_id`, `created_at`.

Keys and constraints, beyond the standard ones:

- `uq_attachment_links_once`: unique (`tenant_id`, `attachment_id`, `item_id`, `product_id`, `acquisition_id`, `coverage_id`, `case_id`, `case_entry_id`), nulls not distinct. A file is attached to a record once. Nulls are not distinct.
- `ck_attachment_links_one_target`: `num_nonnulls(item_id, product_id, acquisition_id, coverage_id, case_id, case_entry_id) = 1`. An attachment link has exactly one target.

Indexes: `ix_attachment_links_item` (`tenant_id`, `item_id`); `ix_attachment_links_acquisition` (`tenant_id`, `acquisition_id`); `ix_attachment_links_coverage` (`tenant_id`, `coverage_id`); `ix_attachment_links_case` (`tenant_id`, `case_id`).

**A record that points into a store.** `attachments` holds what a file is and where
its bytes are, never the bytes:

- **`stored`:** the bytes are in the instance's attachment store, under a key derived
  from the tenant and the content digest (`sha256`), so the same file uploaded twice
  is stored once. The key is not a column: it is computed from the two columns it is
  made of, so a row cannot name another tenant's bytes or bytes that do not match its
  digest. `ck_attachments_sha256_shape` and `ck_changeset_files_sha256_shape` hold the
  digest to 64 lower-case hexadecimal digits, so a key made from it is always one shape
  and never carries a path separator or a second spelling of the same digest. Which store it is (a volume, an object store) is instance configuration,
  which M1 chooses. A row never names the backend, so changing or moving the store
  rewrites no row.
- **`linked`:** the document lives in another system (a receipt in a document
  manager), and the row holds that system's key and the document's id there. This is
  the brief's "link, don't duplicate".

**`kind` is what the visibility rule reads.** `evidence` (a receipt, an invoice, a
screenshot, an order email) is never shown to a user and needs the sensitive scope on
a token, because a receipt shows the price. `photo` and `manual` follow the record
they are attached to.

**Every read reaches an attachment through `attachment_links`.** It uses the same
shape as external references: one nullable composite foreign key per kind of target,
and exactly one set. So the visibility rule decides on the linked record and the
attachment's kind, in one place, and an attachment with no link is unreachable.

**Backups** cover the database and the attachment store together (`backup_runs`).

## Attention, notifications and the audit log

#### `notification_targets`

*Tenant-owned.* Where digests and webhooks go: one URL-style target each (ntfy, email, a webhook for n8n or Home Assistant).

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `name` | text | no | The target's label. |
| `url_ciphertext` | text | no | The target URL, encrypted with an instance key. A target URL usually carries a token, so it is a credential: never exported, never logged, never echoed in an error (rule 20). |
| `url_hint` | text | no | The scheme and host only, for display. |
| `enabled` | boolean, default `true` | no | Whether anything is sent to it. |
| `sends_digest` | boolean, default `true` | no | Whether it receives the digest. |

Standard columns: `id`, `tenant_id`, `created_at`, `updated_at`.

Keys and constraints, beyond the standard ones:

- `uq_notification_targets_name`: unique (`tenant_id`, `lower(name)`). One target per name.
- `ck_notification_targets_url_hint_shape`: `url_hint ~ '^[a-z][a-z0-9+.-]*://[^/?#@]+$'`. The hint is a scheme and a host and nothing more: no path, no query and no user part, any of which could carry the secret.

#### `alert_states`

*Tenant-owned.* What the administrator has done about a condition the attention view found: acknowledged it, or snoozed it. The conditions themselves are computed on every read and are never stored, so this table can be emptied without losing a fact.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `rule` | text, `alert_rule` | no | Which attention rule. |
| `subject_type` | text, `alert_subject` | yes | What kind of record the condition is about. Null: the condition has no record, such as a failed backup. |
| `subject_id` | uuid | yes | That record's id. Not a foreign key: this is disposable state about a computed condition, pruned when its subject or its condition goes. Null exactly when the type is. |
| `basis_key` | text, default `''` | no | What makes this occurrence distinct, such as the expiry date an alert is about. A changed basis is a new alert. |
| `first_seen_at` | timestamptz, default `now()` | no | When the condition was first found. |
| `acknowledged_at` | timestamptz | yes | Null: not acknowledged. |
| `acknowledged_by_principal_id` | uuid | yes | Null: not acknowledged. → `principal`. |
| `snoozed_until` | timestamptz | yes | Null: not snoozed. |

Standard columns: `id`, `tenant_id`.

Keys and constraints, beyond the standard ones:

- `uq_alert_states_occurrence`: unique (`tenant_id`, `rule`, `subject_type`, `subject_id`, `basis_key`), nulls not distinct. One row per occurrence. Nulls are not distinct.
- `ck_alert_states_subject_pair`: `(subject_type IS NULL) = (subject_id IS NULL)`. A subject has a type and an id, or neither.
- `ck_alert_states_acknowledged_pair`: `(acknowledged_at IS NULL) = (acknowledged_by_principal_id IS NULL)`. An acknowledgement has a time and a person, or is neither.

#### `alert_deliveries`

*Tenant-owned.* One delivery of one alert to one target, so the same condition is not sent every day.

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `alert_state_id` | uuid | no | The occurrence. → `alert_states`, `ON DELETE CASCADE`. |
| `target_id` | uuid | no | Where it went. → `notification_targets`, `ON DELETE CASCADE`. |
| `delivered_at` | timestamptz, default `now()` | no | When. |
| `outcome` | text, `delivery_outcome` | no | Sent or failed. |
| `detail` | text | yes | A failure's reason, without the target URL. Null: none. |

Standard columns: `id`, `tenant_id`.

Indexes: `ix_alert_deliveries_alert` (`tenant_id`, `alert_state_id`, `target_id`).

**The attention view is computed, not stored.** Each rule is a query over the tables
above: failed items with no open case, unresolved cases, claims past their follow-up
date, coverage ending inside the window, items missing an acquisition, a cost or any
coverage, backups that failed or are overdue, drafts waiting for review. Storing the
results would be a second copy that could disagree with the facts.

**What is stored is what a person did about a condition,** and what was sent:
`alert_states` (acknowledged, snoozed) and `alert_deliveries`. `basis_key` makes an
occurrence distinct: an alert about coverage ending on one date is not the same alert
after the date is corrected, so an old acknowledgement does not hide a new fact.

These two tables are **disposable state**. `alert_states` names its subject by a type
and an id with no foreign key, as `audit_log` and `corrections` name the row they are
about (`entity_type`, `entity_id`), and for the same reason: one column cannot be a key
to many tables. The difference is that those two are history and this is not. Losing every row loses no fact about the inventory, and
a job prunes rows whose subject or condition has gone. Everywhere a link is history
(external references, attachments, corrections' items), it is a real foreign key.

**Scheduled work loops over tenants** (rule 15): digests and attention calculations
read `tenant_settings` and `notification_targets` per tenant.

#### `audit_log`

*Tenant-owned.* Who changed a record: one row per row written, from the first write. Append-only and never pruned. It is not the event table, and neither stands in for the other (rule 17).

| Column | Type | Null | Meaning, and what a null means |
| --- | --- | --- | --- |
| `recorded_at` | timestamptz, default `now()` | no | When the write happened. |
| `source` | text, `audit_source` | no | What the write came through. |
| `principal_id` | uuid | yes | Who wrote. Null: scheduled work or a host-side command, neither of which has a signed-in caller. → `principal`. |
| `credential_kind` | text, `credential_kind` | yes | The kind of credential used: a session, a personal access token, an MCP grant. Null: scheduled work or a host-side command. |
| `credential_id` | uuid | yes | The credential's id, never its secret. Not a foreign key: a credential can be removed, and the audit row stays. Null: scheduled work or a host-side command. |
| `changeset_id` | uuid | yes | The confirmed changeset that created the record. Null: the write was not a confirmed changeset's. Always null on a row written while a changeset is still a draft. |
| `changeset_status` | text | yes | `confirmed` whenever `changeset_id` is set, and null otherwise. It exists to be the third column of the key below. |
| `operation_id` | uuid | no | Shared by every row of one operation, and by that operation's events. |
| `entity_type` | text, audited tables | no | The table written. |
| `entity_id` | uuid | no | The row written. For `tenant_settings`, the tenant's id. Not a foreign key: the audit row outlives a removed row. |
| `action` | text, `audit_action` | no | What was done to it. |
| `summary` | text | no | A one-line description for the review list. |
| `before` | jsonb | yes | The row before. Null: it was created, or the row is about a changeset. Secret values are never written here. |
| `after` | jsonb | yes | The row after. Null: it was deleted, or the row is about a changeset. |

Standard columns: `id`, `tenant_id`.

Keys and constraints, beyond the standard ones:

- `fk_audit_log_changeset_id_changesets`: (`tenant_id`, `changeset_id`, `changeset_status`) → `changesets` (`tenant_id`, `id`, `status`). An audit row can name only a confirmed changeset. The key is deferred to the end of the transaction, because a confirm writes its audit rows before it marks the changeset confirmed. Nothing permanent can therefore point at a draft, and a confirmed changeset that audit rows name can be neither deleted nor made a draft again.
- `ck_audit_log_create_has_no_before`: `action <> 'create' OR before IS NULL`. A created row has no before-image.
- `ck_audit_log_delete_has_no_after`: `action <> 'delete' OR after IS NULL`. A deleted row has no after-image.
- `ck_audit_log_update_has_both_images`: `action <> 'update' OR entity_type = 'changesets' OR (before IS NOT NULL AND after IS NOT NULL)`. An update records what the row was and what it became.
- `ck_audit_log_changeset_actions`: `action NOT IN ('confirm', 'discard') OR entity_type = 'changesets'`. Only a changeset is confirmed or discarded.
- `ck_audit_log_who_is_whole`: `num_nulls(principal_id, credential_kind, credential_id) IN (0, 3)`. A write by a principal names the credential, and scheduled work and a host-side command name neither.
- `ck_audit_log_host_has_no_principal`: `source <> 'host' OR principal_id IS NULL`. A host-side command is run by whoever holds the host, never by a signed-in principal.
- `ck_audit_log_no_draft_images`: `entity_type <> 'changesets' OR (before IS NULL AND after IS NULL AND changeset_id IS NULL)`. An audit row about a changeset carries no image and no key to it, only its id as `entity_id`. So a draft's contents cannot outlive its discard in a log that is never pruned, and the row cannot hold the draft in place.
- `ck_audit_log_changeset_status_confirmed`: `changeset_status = 'confirmed'`. The only status an audit row can name.
- `ck_audit_log_changeset_status_pair`: `(changeset_id IS NULL) = (changeset_status IS NULL)`. The status travels with the changeset.

Indexes: `ix_audit_log_recorded` (`tenant_id`, `recorded_at`); `ix_audit_log_entity` (`tenant_id`, `entity_type`, `entity_id`); `ix_audit_log_changeset` (`tenant_id`, `changeset_id`); `ix_audit_log_operation` (`tenant_id`, `operation_id`).

### The audit log (rule 17)

- **One row per row written,** in the same transaction as the write. An install writes
  an event, an installation and perhaps a closed placement, and so three audit rows
  with one `operation_id`. The rule for what gets a row is mechanical, so no write
  path has to decide whether it is worth auditing.
- **Who:** `principal_id`, with the kind and id of the credential used.
- **Through what:** `source`, one of `ui`, `api`, `mcp`, `import`, `host`. The first
  four are the ways a principal or a changeset writes, and are all a changeset's
  `source` can be. **`host` is a command run on the host** (`python -m
  app.auth.recovery`), by whoever holds the machine: it has no principal and no
  credential, and `ck_audit_log_host_has_no_principal` holds that. It is the fifth
  source since #58 (the owner's decision, 2026-12-02), because the recovery command
  writes a tenant-owned record when it claims an unclaimed instance, and none of the
  four says what wrote it.
- **The source follows the credential the row names** (the owner's decision,
  2026-12-04, #70). A write made directly under a browser session is `ui`, under a
  personal access token `api`, and under an MCP grant `mcp`. A command run on the
  host is `host`, with no credential. The client that sent the request plays no part:
  the server is sent the same request by a browser and by anything else, so the source
  is never a guess at the client. **An import keeps its own source:** the rows a
  confirmed import creates are `import`, though M1 confirms it in the browser, as
  the worked example has them
  ([The network spreadsheet](#the-network-spreadsheet-10-tracked-rows-10-skipped-and-an-untracked-amount)).
  What a confirmed changeset's rows name otherwise (their source, principal and
  credential) is M1's to settle, with the changeset writer.
- **One operation has one actor.** Every audit row one operation writes carries the
  same source, principal and credential, as it carries the same `operation_id`. A
  first claim writes three such rows: its update of the tenant's settings (the
  reference currency, #58), the creation of the administrator's membership (#70) and
  the creation of the membership's person (#26), each create with its row's whole
  image after.
- **A claim made through a request is `ui`:** the setup form's route, and the
  provider's callback in OIDC mode. Its credential is the browser session the claim
  itself opens, so the principal and its first credential are created by the write
  they are named on. That is so whichever client sent the request, by the rule above:
  the session the claim opens is a browser session either way. A claim made by the
  recovery command is `host`.
- **From which changeset:** `changeset_id`, on every row a confirmed changeset
  created.
- **Never a secret:** secret field values (M2) and target URLs are left out of
  `before` and `after`.
- **Never an amount without its currency.** The image of an `acquisition_lines` or
  `acquisition_line_items` row includes its acquisition's `currency` as it was at
  the write, because that row's own columns do not hold it (rule 7). The same goes
  for `corrections.before` and `after`.
- **Never a draft's contents, and never a key to a draft.** A draft can be discarded
  completely (rule 4), and this log is never pruned. Two constraints hold it:
  - `ck_audit_log_no_draft_images`: a row about a changeset has no `before`, no
    `after` and no `changeset_id`. It names the changeset by `entity_id` alone, which
    is not a foreign key, so it neither holds the draft's contents nor holds the
    draft in place.
  - `fk_audit_log_changeset_id_changesets`: `changeset_id` can name only a changeset
    whose status is `confirmed`. It is the one deferred key in the schema, checked at
    commit, because a confirm writes its audit rows before it marks itself confirmed.

  Two service rules finish it. While a changeset is a draft, every write to it and to
  the rows it holds for itself (a staged file, a reserved tag) is one audit row about
  the changeset, saying who, when, through what and how many operations it then held.
  And no audit `summary` about a draft quotes a manifest, a source note, a file name
  or a tag. A confirmed changeset loses nothing by this: its row, with its manifest
  and `result`, is kept, and every record it created has its own audit row with a full
  image, naming the changeset.
- **Append-only.** Nothing updates or deletes an audit row, and the same goes for
  `corrections`. With triggers ruled out, the database does not hold this: it is a
  service rule, with a test that no service function issues either statement against
  these two tables. Database privileges could hold it without a trigger, by giving the
  application's role only `INSERT` and `SELECT` on them. That needs a second role for
  migrations, which is a packaging decision and is proposed as an issue, not made
  here.

**It is not the event table.** `events` says what happened to the hardware, with a date
it happened and a precision. `audit_log` says who changed which row, when the write
ran. An install has both: one event and its audit rows. A correction to a serial has
audit rows and a `corrections` row, and no event. Neither table can be rebuilt from
the other, and no read uses one in place of the other.

**Which tables are audited here.** Every tenant-owned table except `audit_log` itself,
`alert_deliveries`, and `changeset_files`, whose writes are audited through the draft's
own row: `membership`, `tenant_settings`, `people`, `places`, `sections`, `categories`, `parties`, `products`, `product_slots`, `fields`, `product_field_values`, `items`, `item_slots`, `asset_tags`, `events`, `corrections`, `installations`, `placements`, `links`, `lineage`, `ownerships`, `assignments`, `support_periods`, `role_periods`, `disposals`, `acquisitions`, `acquisition_lines`, `acquisition_line_items`, `coverage_templates`, `coverages`, `coverage_items`, `coverage_usage_limits`, `cases`, `claims`, `case_entries`, `case_costs`, `changesets`, `external_references`, `attachments`, `attachment_links`, `notification_targets`, `alert_states`. That is the vocabulary of `entity_type`.

**What is recorded elsewhere (the owner's decision on Q1, 2026-11-21).** `audit_log`
is tenant-owned, so a write to an instance-scoped table has no row to go in:

- writes to tenant-owned records are in `audit_log`;
- writes to the sign-in tables and to instance settings are in the security-event log,
  `security_event`, as the starter template already does for claims, sign-ins, tokens
  and instance settings.

**The exceptions.** Rule 17 declares each exception in the rule itself, by name, and
its text is the authority. The PR that adds this document amends it in two ways, with
the owner's approval, so that the rule and this section say the same thing:

- **The split between the two logs is permanent.** The rule used to say the
  security-event log carried the template's writes "until the audit log of record
  writes exists". It now says what the owner decided on Q1: tenant-owned records in
  `audit_log`, sign-in tables and instance settings in the security-event log, for
  good.
- **The seed-row exception names the rows revision 001 adds:** the default tenant's
  `tenant_settings` row and its Devices section, beside the default tenant and the
  instance-settings row.

#58 amended it once more (2026-12-02), again with the owner's approval. The seeded
settings row names no reference currency, so the rule's "the same on every instance"
is now true of every seeded value: it was not while revision 001 read one from the
environment. The currency is a principal's or the host operator's write at the first
claim, and is audited. And the rule names five sources, with `host` for a command run
on the host.

Three writes below are not declared, on purpose. Their tables are in revision 001,
which #4 creates, and nothing writes a row to them until M1. Rule 17 says an exception
for a write that a later PR adds is declared by that PR. So each is owed by the M1 PR
that adds the writer: the scheduled attention run, the delivery of notifications, and
the backup run.

| Write that gets no audit row | Why | In rule 17 |
| --- | --- | --- |
| In-flight OIDC sign-in transactions (`oidc_login`) | Protocol bookkeeping no person decides. On a first claim the row also carries the reference currency chosen on the setup screen to the callback: a person decided that, and it is recorded where it takes effect, as the callback's audited write to `tenant_settings`, never as a row about the sign-in (#58) | Declared |
| The MCP OAuth state store (`mcp_oauth_state`) | The same. Grants issued and ended are in the security-event log | Declared |
| `last_used_at` on sessions and tokens | A clock, not a decision | Declared |
| The migration's seed rows: the default tenant and the instance-settings row | Written by the migration, before anyone can act | Declared |
| The migration's seed rows: the default tenant's settings and its Devices section | The same. The settings row names no reference currency: the first claim writes that, and it is audited (#58) | Declared |
| Revision 002's four `asset_tags_…` columns on `tenant_settings`, which take their column default on rows that already exist | A column's own default, the same on every instance. No row is derived from another. No other column of revision 002 writes a value: the two `asset_tags_in_use` columns are added null, the five form columns and the dropped `tags_by_default` are on tables the revision requires to be empty. Its downgrade adds `tags_by_default` back with a default, and stops on any category first (#41), so that default lands on no row | Declared (#38), for these four columns and no others |
| `alert_deliveries` | A record of what a scheduled run sent | By the M1 PR that adds notification delivery |
| `alert_states` rows created and pruned by the scheduled attention run | The run computes a condition, and decides nothing. A person's acknowledgement or snooze is audited | By the M1 PR that adds the attention run |
| `backup_runs` | A record of a scheduled run | By the M1 PR that adds the backup run |

A draft's staged files and reserved tags are not on this list. Writing one is an edit
to the draft, and is audited as one row about the changeset.

`entity_id` is not a foreign key, and `entity_type` is a name: an audit row has to
outlive a row that a correction removed or a discard deleted.

## The invariants the service holds

A rule that spans two tables, or several rows of one, cannot be an index. Each such
rule is stated here once, as an **invariant on the stored state**: a predicate over
rows, written out as the query that returns what breaks it.

### The rule that closes the list

An invariant's **read set** is the set of columns its predicate reads. The rule is one
sentence:

> **Any write that touches a column in an invariant's read set checks that invariant,**
> under the write gate, before it reads the rows it decides from.

"Touches" means inserting or deleting a row of a table in the read set, or updating a
column listed in it. Primary keys and the tenant key never change, so they are left
out of the lists.

**What the rule closes.** For one invariant, it closes the set of writes that can
break it. Whether a predicate holds is
a function of the values it reads and nothing else. A write that changes none of them
leaves every term of the predicate as it was, so it cannot make a true invariant
false. Every write that could break an invariant is therefore a write to its read
set, whatever the operation is called and whoever calls it: an ordinary operation, a
correction that amends or removes a row, a changeset's confirm, an import. An earlier
draft of this section listed operations per invariant, and review found the lists
incomplete each time they were extended, because a list of operations has no end. A
read set does: it is the columns of one query.

**What it does not close.** The rule says which writes check a predicate. It cannot say
whether the predicates below are all the rules there are. They are the list known when
this document was signed off: two rounds of review each found a rule about stored rows
that the prose stated and that neither a constraint nor a query held. A rule that
building M1 finds is added here, as a query with its read set, by the PR that finds it
(a spec proved incomplete is handled like one proved wrong).
[What is not in this list](#what-is-not-in-this-list) says what a sweep of the prose
found and where each rule is held.

**How M1 builds it.** Each table in a read set has one mutation path, and nothing else
writes it (rule 16). That path checks the invariants whose read sets include what it
writes. Public operations and corrections are compositions of those paths, so none of
them has to remember a check. Which operation uses which path is M1's to lay out.

**How it is tested.** For each invariant and each column in its read set: an insert,
an update and a delete that would break the invariant are each refused, and the
refusal names the invariant. At least one case per invariant is driven through every
writer. The list of read sets in the test is the literal table below, not derived
from the code.

### The invariants

| | Invariant | Read set | Rule |
| --- | --- | --- | --- |
| S1 | Neither open installations nor stays sharing a certain span form a loop. | `installations.item_id`, `installations.parent_item_id`, `installations.opened_event_id`, `installations.closed_event_id`, `events.occurred_at`, `events.occurred_at_latest` | 1 |
| S2 | No item has an open installation and an open placement. | `installations.item_id`, `installations.closed_event_id`, `placements.item_id`, `placements.closed_event_id` | 2 |
| S3 | No installed item has an open assignment or an open support period of its own. | `installations.item_id`, `installations.closed_event_id`, `assignments.item_id`, `assignments.closed_event_id`, `support_periods.item_id`, `support_periods.closed_event_id` | None numbered |
| S4 | *Held by the database since revision 002, and no longer a service check.* No item at either end of an *attached to* link has an installation. | None: `ck_links_ends_by_type` and `ck_installations_only_a_part_is_installed` | 1, 8 |
| S5 | *Held by the database since revision 002, and no longer a service check.* No item is an expansion and a host at once. | None: `ck_links_ends_by_type` | 8 |
| S6 | A slot is used by one item. | `installations.slot_id`, `installations.item_id`, `installations.closed_event_id`, `links.from_item_id`, `links.from_slot_id`, `links.to_slot_id`, `links.closed_event_id` | 1 |
| S7 | The known date ranges of one item's installations do not overlap, and neither do those of one slot's. | `installations.item_id`, `installations.slot_id`, `installations.opened_event_id`, `installations.closed_event_id`, `events.occurred_at`, `events.occurred_at_latest`, `events.occurred_precision` | 1 |
| S8 | Shares divide and never add: the explicit shares a line funds fit the line, and nothing explicit sits under an unknown amount. | `acquisition_lines.amount_minor`, `acquisition_line_items.line_id`, `acquisition_line_items.allocated_minor` | 8 |
| S9 | Lineage forms no loop: no item is its own predecessor by any chain of *replacement for* and *harvested from*. | `lineage.item_id`, `lineage.predecessor_item_id` | 8 |
| S10 | Only an `item` line funds items, and an assembly is never funded. A warranty replacement's `item` lines are 0 and a harvest's have no amount. A harvested part is funded, if at all, by a harvest, and a replacement by a warranty replacement. Nothing is harvested from an assembly. Bought coverage is on a `coverage` line. | `acquisition_line_items.line_id`, `acquisition_line_items.item_id`, `acquisition_lines.kind`, `acquisition_lines.amount_minor`, `acquisition_lines.acquisition_id`, `acquisitions.kind`, `items.form`, `lineage.type`, `lineage.item_id`, `lineage.predecessor_item_id`, `coverages.acquisition_line_id` | 8, 13 |
| S11 | A device or assembly that is not disposed has exactly one open primary assignee. Every item has an open ownership. | `items.form`, `items.stage`, `assignments.item_id`, `assignments.kind`, `assignments.closed_event_id`, `ownerships.item_id`, `ownerships.closed_event_id` | None numbered |
| S12 | Every membership has a person who is not archived. | The rows of `membership`, `people.membership_id`, `people.archived_at` | 6, 15 |
| S13 | The place tree has no loop. | `places.parent_id` | 15 |
| S14 | No interval certainly ends before it starts. | `installations.opened_event_id`, `installations.closed_event_id`, `placements.opened_event_id`, `placements.closed_event_id`, `links.opened_event_id`, `links.closed_event_id`, `ownerships.opened_event_id`, `ownerships.closed_event_id`, `assignments.opened_event_id`, `assignments.closed_event_id`, `support_periods.opened_event_id`, `support_periods.closed_event_id`, `role_periods.opened_event_id`, `role_periods.closed_event_id`, `events.occurred_at`, `events.occurred_at_latest`, `events.occurred_precision` | 5 |
| S15 | A `select` value is one of its field's options. | `product_field_values.field_id`, `product_field_values.value_text`, `fields.data_type`, `fields.options` | None numbered |
| S16 | A line's snapshot is in another currency than its acquisition's. | `acquisition_lines.ref_currency`, `acquisition_lines.acquisition_id`, `acquisitions.currency` | 7 |
| S17 | A tenant with an administrator has a reference currency. | The rows of `membership`, `membership.role`, the rows of `tenant_settings`, `tenant_settings.reference_currency` | 6, 7 |
| S18 | Every installed event opens an installation. | `events.type`, `installations.opened_event_id` | 1, 2 |
| S19 | A removed slot holds no open installation. | `item_slots.removed_at`, `installations.slot_id`, `installations.closed_event_id` | 1 |

The [rule map](#the-rule-map) says which constraint holds each rule that is not in this
table. A rule about one write alone, such as "no writer supplies a recorded time", is
not an invariant on stored state and is in the section that owns it.
[What is not in this list](#what-is-not-in-this-list) says what else the prose states
and where it is held, or that M1 owes it.

### What breaks each one

Each query returns the rows that break its invariant, across every tenant. Empty means
the invariant holds. The read sets above are the columns these queries read, less the
keys.

```sql
-- S1: open installations that close a loop
WITH RECURSIVE walk AS (
  SELECT i.tenant_id, i.item_id AS start_item, i.parent_item_id AS at_item
  FROM installations i
  WHERE i.closed_event_id IS NULL
  UNION ALL
  SELECT w.tenant_id, w.start_item, i.parent_item_id
  FROM walk w
  JOIN installations i ON i.tenant_id = w.tenant_id AND i.item_id = w.at_item
                      AND i.closed_event_id IS NULL
) CYCLE at_item SET is_cycle USING path
SELECT DISTINCT tenant_id, start_item AS item_id FROM walk WHERE at_item = start_item;

-- S1: intersect the certain spans, using an unbounded end only for an open stay
WITH RECURSIVE stays AS (
  SELECT i.tenant_id, i.item_id, i.parent_item_id,
         a.occurred_at_latest AS lo, b.occurred_at AS hi
  FROM installations i
  JOIN events a ON a.tenant_id = i.tenant_id AND a.id = i.opened_event_id
  LEFT JOIN events b ON b.tenant_id = i.tenant_id AND b.id = i.closed_event_id
  WHERE a.occurred_at_latest IS NOT NULL
    AND (i.closed_event_id IS NULL OR a.occurred_at_latest < b.occurred_at)
), spans AS (
  SELECT tenant_id, item_id AS start_item, parent_item_id AS at_item, lo, hi FROM stays
  UNION ALL
  SELECT p.tenant_id, p.start_item, s.parent_item_id, greatest(p.lo, s.lo), least(p.hi, s.hi)
  FROM spans p JOIN stays s ON s.tenant_id = p.tenant_id AND s.item_id = p.at_item
  WHERE least(p.hi, s.hi) IS NULL OR greatest(p.lo, s.lo) < least(p.hi, s.hi)
) CYCLE at_item SET is_cycle USING path
SELECT DISTINCT tenant_id, start_item AS item_id, is_cycle FROM spans WHERE at_item = start_item;
```

```sql
-- S2: items that are installed and placed at once
SELECT i.tenant_id, i.item_id
FROM installations i
JOIN placements p ON p.tenant_id = i.tenant_id AND p.item_id = i.item_id
WHERE i.closed_event_id IS NULL AND p.closed_event_id IS NULL;
```

```sql
-- S3: installed items with an assignment or a support period of their own
SELECT i.tenant_id, i.item_id
FROM installations i
WHERE i.closed_event_id IS NULL
  AND (EXISTS (SELECT 1 FROM assignments a
               WHERE a.tenant_id = i.tenant_id AND a.item_id = i.item_id
                 AND a.closed_event_id IS NULL)
    OR EXISTS (SELECT 1 FROM support_periods s
               WHERE s.tenant_id = i.tenant_id AND s.item_id = i.item_id
                 AND s.closed_event_id IS NULL));
```

**S4 and S5 have no query any more.** Each was a join the service ran, because an
expansion was any item with an open *attached to* link. An expansion is now a form, so
`ck_links_ends_by_type` holds an attachment to run from an expansion to a device or an
assembly, and `ck_installations_only_a_part_is_installed` holds all three out of every
installation, open or closed. Neither rule can be broken by any write, so no write has
to check it. The numbers are kept and not reused, so that S6 to S17 mean what they did.

```sql
-- S6: slots used by more than one item
WITH uses AS (
  SELECT tenant_id, slot_id, item_id FROM installations
  WHERE closed_event_id IS NULL AND slot_id IS NOT NULL
  UNION
  SELECT tenant_id, to_slot_id, from_item_id FROM links
  WHERE closed_event_id IS NULL AND to_slot_id IS NOT NULL
  UNION
  SELECT tenant_id, from_slot_id, from_item_id FROM links
  WHERE closed_event_id IS NULL AND from_slot_id IS NOT NULL
)
SELECT tenant_id, slot_id FROM uses
GROUP BY tenant_id, slot_id HAVING count(DISTINCT item_id) > 1;
```

```sql
-- S7: installations of one item, or in one slot, whose known ranges overlap
WITH span AS (
  SELECT n.tenant_id, n.id, n.item_id, n.slot_id, n.closed_event_id,
         o.occurred_precision AS start_precision,
         o.occurred_at_latest AS starts_by,   -- certainly installed from this day
         c.occurred_precision AS end_precision,
         c.occurred_at        AS ends_from    -- certainly installed until this day
  FROM installations n
  JOIN events o ON o.tenant_id = n.tenant_id AND o.id = n.opened_event_id
  LEFT JOIN events c ON c.tenant_id = n.tenant_id AND c.id = n.closed_event_id
)
SELECT a.tenant_id, a.id AS installation_id, b.id AS other_installation_id
FROM span a
JOIN span b ON b.tenant_id = a.tenant_id AND a.id < b.id
           AND (b.item_id = a.item_id OR b.slot_id = a.slot_id)
WHERE a.start_precision <> 'unknown' AND b.start_precision <> 'unknown'
  AND (a.closed_event_id IS NULL OR a.end_precision <> 'unknown')
  AND (b.closed_event_id IS NULL OR b.end_precision <> 'unknown')
  AND (b.closed_event_id IS NULL OR a.starts_by < b.ends_from)
  AND (a.closed_event_id IS NULL OR b.starts_by < a.ends_from);
```

```sql
-- S8: shares that add to more than their line
SELECT li.tenant_id, li.line_id,
       'shares exceed the line, or are explicit under an unknown amount' AS why
FROM acquisition_line_items li
JOIN acquisition_lines al ON al.tenant_id = li.tenant_id AND al.id = li.line_id
GROUP BY li.tenant_id, li.line_id, al.amount_minor
HAVING sum(li.allocated_minor) > al.amount_minor
    OR (al.amount_minor IS NULL AND count(li.allocated_minor) > 0);
```

```sql
-- S9: lineage that closes a loop
WITH RECURSIVE walk AS (
  SELECT tenant_id, item_id AS start_item, predecessor_item_id AS at_item
  FROM lineage
  UNION ALL
  SELECT w.tenant_id, w.start_item, l.predecessor_item_id
  FROM walk w
  JOIN lineage l ON l.tenant_id = w.tenant_id AND l.item_id = w.at_item
) CYCLE at_item SET is_cycle USING path
SELECT DISTINCT tenant_id, start_item AS item_id FROM walk WHERE at_item = start_item;
```

```sql
-- S10: funding that breaks a rule about what a line can fund
SELECT li.tenant_id, li.id AS row_id, 'a share on a line that is not an item line' AS why
FROM acquisition_line_items li
JOIN acquisition_lines al ON al.tenant_id = li.tenant_id AND al.id = li.line_id
WHERE al.kind <> 'item'
UNION ALL
SELECT li.tenant_id, li.id, 'an assembly is funded'
FROM acquisition_line_items li
JOIN items i ON i.tenant_id = li.tenant_id AND i.id = li.item_id
WHERE i.form = 'assembly'
UNION ALL
SELECT al.tenant_id, al.id, 'a warranty replacement''s item line is not 0'
FROM acquisition_lines al
JOIN acquisitions a ON a.tenant_id = al.tenant_id AND a.id = al.acquisition_id
WHERE a.kind = 'warranty_replacement' AND al.kind = 'item'
  AND al.amount_minor IS DISTINCT FROM 0
UNION ALL
SELECT al.tenant_id, al.id, 'a harvest''s item line has an amount'
FROM acquisition_lines al
JOIN acquisitions a ON a.tenant_id = al.tenant_id AND a.id = al.acquisition_id
WHERE a.kind = 'harvest' AND al.kind = 'item' AND al.amount_minor IS NOT NULL
UNION ALL
SELECT li.tenant_id, li.id, 'a harvested part is on a line that is not a harvest''s'
FROM acquisition_line_items li
JOIN lineage h ON h.tenant_id = li.tenant_id AND h.item_id = li.item_id
              AND h.type = 'harvested_from'
JOIN acquisition_lines al ON al.tenant_id = li.tenant_id AND al.id = li.line_id
JOIN acquisitions a ON a.tenant_id = al.tenant_id AND a.id = al.acquisition_id
WHERE a.kind <> 'harvest'
UNION ALL
SELECT li.tenant_id, li.id, 'a replacement for another item is on a line that is not a warranty replacement''s'
FROM acquisition_line_items li
JOIN lineage r ON r.tenant_id = li.tenant_id AND r.item_id = li.item_id
              AND r.type = 'replacement_for'
JOIN acquisition_lines al ON al.tenant_id = li.tenant_id AND al.id = li.line_id
JOIN acquisitions a ON a.tenant_id = al.tenant_id AND a.id = al.acquisition_id
WHERE a.kind <> 'warranty_replacement'
UNION ALL
SELECT h.tenant_id, h.id, 'a part harvested from an assembly'
FROM lineage h
JOIN items i ON i.tenant_id = h.tenant_id AND i.id = h.predecessor_item_id
WHERE h.type = 'harvested_from' AND i.form = 'assembly'
UNION ALL
SELECT c.tenant_id, c.id, 'bought coverage on a line that is not a coverage line'
FROM coverages c
JOIN acquisition_lines al ON al.tenant_id = c.tenant_id AND al.id = c.acquisition_line_id
WHERE al.kind <> 'coverage';
```

```sql
-- S11: systems with no single primary assignee, and items with no owner
SELECT i.tenant_id, i.id AS item_id, 'not exactly one open primary assignee' AS why
FROM items i
WHERE i.form IN ('device', 'assembly') AND i.stage <> 'disposed'
  AND (SELECT count(*) FROM assignments a
       WHERE a.tenant_id = i.tenant_id AND a.item_id = i.id
         AND a.kind = 'primary' AND a.closed_event_id IS NULL) <> 1
UNION ALL
SELECT i.tenant_id, i.id, 'no open ownership'
FROM items i
WHERE NOT EXISTS (SELECT 1 FROM ownerships o
                  WHERE o.tenant_id = i.tenant_id AND o.item_id = i.id
                    AND o.closed_event_id IS NULL);
```

```sql
-- S12: memberships with no person
SELECT m.tenant_id, m.id AS membership_id
FROM membership m
WHERE NOT EXISTS (SELECT 1 FROM people p
                  WHERE p.tenant_id = m.tenant_id AND p.membership_id = m.id
                    AND p.archived_at IS NULL);
```

```sql
-- S13: places that close a loop
WITH RECURSIVE walk AS (
  SELECT tenant_id, id AS start_place, parent_id AS at_place
  FROM places
  WHERE parent_id IS NOT NULL
  UNION ALL
  SELECT w.tenant_id, w.start_place, p.parent_id
  FROM walk w
  JOIN places p ON p.tenant_id = w.tenant_id AND p.id = w.at_place
  WHERE p.parent_id IS NOT NULL
) CYCLE at_place SET is_cycle USING path
SELECT DISTINCT tenant_id, start_place AS place_id FROM walk WHERE at_place = start_place;
```

```sql
-- S14: intervals that certainly end before they start
WITH spans AS (
  SELECT tenant_id, 'installations' AS in_table, id, opened_event_id, closed_event_id FROM installations
  UNION ALL
  SELECT tenant_id, 'placements', id, opened_event_id, closed_event_id FROM placements
  UNION ALL
  SELECT tenant_id, 'links', id, opened_event_id, closed_event_id FROM links
  UNION ALL
  SELECT tenant_id, 'ownerships', id, opened_event_id, closed_event_id FROM ownerships
  UNION ALL
  SELECT tenant_id, 'assignments', id, opened_event_id, closed_event_id FROM assignments
  UNION ALL
  SELECT tenant_id, 'support_periods', id, opened_event_id, closed_event_id FROM support_periods
  UNION ALL
  SELECT tenant_id, 'role_periods', id, opened_event_id, closed_event_id FROM role_periods
)
SELECT s.tenant_id, s.in_table, s.id
FROM spans s
JOIN events o ON o.tenant_id = s.tenant_id AND o.id = s.opened_event_id
JOIN events c ON c.tenant_id = s.tenant_id AND c.id = s.closed_event_id
WHERE o.occurred_precision <> 'unknown' AND c.occurred_precision <> 'unknown'
  AND c.occurred_at_latest < o.occurred_at;
```

```sql
-- S15: select values that are not one of their field's options
SELECT v.tenant_id, v.id AS value_id
FROM product_field_values v
JOIN fields f ON f.tenant_id = v.tenant_id AND f.id = v.field_id
WHERE f.data_type = 'select' AND NOT (f.options ? v.value_text);
```

```sql
-- S16: line snapshots in the currency of their own acquisition
SELECT al.tenant_id, al.id AS line_id
FROM acquisition_lines al
JOIN acquisitions a ON a.tenant_id = al.tenant_id AND a.id = al.acquisition_id
WHERE al.ref_currency = a.currency;
```

```sql
-- S17: tenants with an administrator and no reference currency
SELECT DISTINCT m.tenant_id
FROM membership m
WHERE m.role = 'administrator'
  AND NOT EXISTS (SELECT 1 FROM tenant_settings s
                  WHERE s.tenant_id = m.tenant_id
                    AND s.reference_currency IS NOT NULL);
```

```sql
-- S18: an installed event without its installation
SELECT e.tenant_id, e.id
FROM events e
WHERE e.type = 'installed'
  AND NOT EXISTS (
    SELECT 1 FROM installations i
    WHERE i.tenant_id = e.tenant_id AND i.opened_event_id = e.id
  );
```

```sql
-- S19: an open installation in a removed slot
SELECT i.tenant_id, i.id
FROM installations i
JOIN item_slots s ON s.tenant_id = i.tenant_id AND s.id = i.slot_id
WHERE i.closed_event_id IS NULL AND s.removed_at IS NOT NULL;
```

S18 is checked after the operation has written its intervals, before audit and
commit. S19 permits the history of a slot that is now gone. A later slot removal
must check the same rule under the gate.

**System attribution on write (#260).** For a new event use the current root
if possible over the occurrence range. For an amendment keep the recorded
root if still possible. An unknown date rules neither out. Otherwise use
the sole possible root. If the dates leave several possibilities, refuse
the operation on the date field and ask for the move date to be corrected
first. This is a decision at entry or correction, including each affected
event, so the current root at a later read has no bearing on it.

Seven notes on what these say:

- **S6 counts the item a link is a fact about.** A port named as `to_slot_id` is used by
  the link's `from` item, and so is a port named as `from_slot_id`. A module installed
  in a device's own port, with that device's uplink recorded as leaving through the
  same port, therefore counts as two items in one slot. That is how the rule has read
  since the first draft. Whether it is right for uplinks belongs with the
  Infrastructure section in M2, and is proposed as an issue.
- **S7 compares only what is certain.** An installation certainly spans from the latest
  day it can have started to the earliest day it can have ended. Two installations
  overlap when those spans share more than a day. A start or an end of unknown
  precision is never compared (rule 6).
- **S14 refuses only what is certain.** An interval is refused when the latest day its
  end can have been is before the earliest day its start can have been. An unknown
  date at either end is never compared, and two approximate ranges that overlap are
  left alone, because their order is genuinely not known (rule 6). An interval that
  opens and closes on one day is accepted: dates do not order events within a day,
  and inside one operation `seq` does. A correction to either event's date is a write
  to this read set, so it is checked like any other.
- **S15 is the one rule about field values that needs a query.** That a value has the
  type its field declares is held by the database: `fk_product_field_values_field_id_fields`
  and `ck_product_field_values_value_matches_type`. Whether a `select` value is one
  of the options is in a JSON list on another row, which no constraint can read.
- **S16 is the cross-table half of a rule the database holds on one row.** A snapshot
  is a conversion, so it is in another currency than its amount. `case_costs` and
  `disposals` hold both codes on one row, and a check holds it. A line's amount is in
  its acquisition's currency, which is on another row. This is also what makes
  correcting an acquisition's currency clear or re-enter the snapshots under it: a
  correction to the currency a snapshot is already in would be refused.
- **S17 is checked where an administrator is made.** A reference currency cannot be
  required by a `NOT NULL`: before the first claim there is none, and that is a fact,
  not a gap (rule 6). So the rule is about two tables: the write that gives a tenant
  an administrator membership is refused unless the tenant's settings row already
  holds a currency in that transaction. Each first-claim path therefore writes the
  currency before it creates the administrator. A tenant with no settings row at all
  breaks S17 too, once it has an administrator. No operation clears a currency, so the
  other column in the read set has no write that could break it.
- **S11 leaves out disposed items.** A device that has been sold or recycled keeps its
  owner and needs no assignee. It no longer leaves out installed ones, because a device
  or an assembly is never installed. A part, an accessory and an expansion need an
  owner and no assignee.

### What is not in this list

The prose of this document was swept twice for every rule about stored rows, once by
its author and once by a reader who had not written it, after review found three that
were stated and not held. Each rule the sweeps found is in one of five places. This is
the list as known at sign-off, like the invariants above.

**Held by the database.** Where a constraint can hold a rule, one does, and the
[rule map](#the-rule-map) names it. The sweeps moved these there:

- a value has its field's type (`fk_product_field_values_field_id_fields`,
  `ck_product_field_values_value_matches_type`), a field's options are a list of
  strings with something in it, and only a number has a unit;
- a snapshot is in another currency than its amount, where both are on one row
  (`case_costs`, `disposals`), and an amount of 0 has a snapshot of 0 in each of the
  three tables that hold one;
- a size, an ordinal, a counter and a version are in their domains: a byte size is not
  negative, an event's `seq` and a changeset's `revision` start at 0, a line's
  `position` and a manifest's version at 1. A `sort_order` is a sort key and may be
  any integer;
- coverage, a case and a backup run do not certainly end before they start;
- an event carries a disposition exactly when it is a change to `disposed`, and
  neither an event nor a case names its own item as its system;
- a link names only the ports its type has (`ck_links_ports_by_type`), so a *used
  with* link cannot occupy a slot;
- only a part is installed, nothing is installed in an accessory, and a *used with*,
  *attached to* or *reserved for* link runs between the forms its type names
  (`ck_installations_only_a_part_is_installed`,
  `ck_installations_nothing_in_an_accessory`, `ck_links_ends_by_type`, each reading a
  form that a key holds to the item's own), and a role is for a device or an assembly
  (`ck_role_periods_role_is_for_a_system`, the same way). Revision 002 moved these
  here, and S4 and S5 with them;
- a draft record holds at most one reserved tag, a manifest says its version, a stored
  file has a name and a digest of one shape, a webhook's hint is a scheme and a host and nothing else, an
  acknowledgement has its person, a maintenance case has no failure event, a
  correction to an item is about that item, and an audit row's images and principal
  fit its action.

**Stored once, so nothing can disagree.** Four facts used to have a second copy, and
the copy is gone:

- a share's part of its line's snapshot is derived
  ([Reference currency](#reference-currency));
- a harvest's source machine is named by the *harvested from* row alone
  ([Shares and harvests](#shares-and-harvests));
- a stored file's key is computed from its tenant and its digest
  ([Attachments](#attachments));
- a manifest's version is inside the manifest.

**Stored a second time on purpose.** Each column below repeats something another row
says, or said. None is held equal by a query, and the table says why and what keeps it.

| Column | What it repeats | Why it is stored | What keeps it |
| --- | --- | --- | --- |
| `product_field_values.data_type`, `audit_log.changeset_status`, `installations.item_form` and `parent_form`, `links.from_form` and `to_form`, `role_periods.item_form` | A column of the row it points at | To be the third column of a key | The key: the database holds them equal. The five form keys are `ON UPDATE CASCADE`, so a corrected form reaches its copies |
| `events.system_item_id`, `cases.system_item_id` | The root of the item's tree, as it was at that moment | It cannot be derived later when dates are approximate or unknown ([Events are where dates live](#events-are-where-dates-live)) | A correction that changes when an installation began or ended, or what the item was installed in, resets it on the affected events and cases in the same transaction |
| `events.from_stage`, `from_condition`, `from_section_id` | What the item's column held when the event was written | A backdated event has no chronological predecessor to read it from | Nothing compares it with an earlier event. It is a record of the write, not a link in a chain |
| `items.stage`, `disposition`, `condition`, `section_id`, `last_verified_on` | The newest value among the item's events of that kind | "Newest" is not decidable by date when dates are approximate, and every read needs the present | One mutation path writes the column and its event together (rule 16). A correction to the event that set the present value corrects the column in the same transaction |
| `item_slots.name` and `slot_type`, and the terms on `coverages` | The product slot or the coverage template it was made from | A copy taken once, free to differ afterwards: this board has a slot its model does not | Nothing, by design. `product_slot_id` and `template_id` say where the row came from, and are not held to the item's present product |
| `corrections.item_id`, and the images in `corrections` and `audit_log` | The item the corrected row belonged to, and the row as it was | The corrected row may be gone | Written once, with the write they describe, and never changed |
| `notification_targets.url_hint` | The host inside the encrypted URL | The URL is a secret and the list needs something to show | Written with the URL, by the one path that encrypts it |
| An explicit tag in a draft's manifest, and its `asset_tags` row | Each other | The row is what holds the tag against everyone else, from the moment it is drafted | The reserved row is the authority at confirm. An edit that changes the tag changes the row in the same write |

Three pairs are not on this list, because each is two facts. `acquisitions.claim_id`
says which claim sent a replacement, and the *replacement for* row says which item was
replaced. A *harvested from* row says which device a part came inside, and its closed
installation there says when it was in it. And two attachment rows can share bytes and
differ in `kind`: what a user may see is decided by the row and its links, never by
the bytes.

**Not a rule, though it reads like one.** Three states are accepted on purpose:

- an `item` line with no item, or with shares that do not use it up: the remainder is
  in inventory spending and is shown as not allocated;
- a `coverage` line that no coverage points at, and a coverage with no items: data to
  finish, not refused;
- a part still *reserved for* a build after it is installed in it: it is counted once
  either way, and installing it closes the reservation.

**Rules about one write.** These say what a write does, not what the rows must look
like afterwards, so no query over stored state can hold them. M1's operations hold
them, each through one mutation path, and M1's tests name them:

- a text value is trimmed and never blank, and no writer supplies a recorded time;
- every change of stage, condition or section writes its event in the same
  transaction, and a correction writes none;
- correcting an amount re-enters its snapshot or clears it;
- `install` closes the item's own placement, assignment and support period, and an
  operation that makes an item a root opens what a root needs;
- an operation's events share one `operation_id`, each row written gets its audit
  row, and the image of a line or a share carries its currency;
- `audit_log` and `corrections` are append-only, no audit summary quotes a draft, and
  a confirmed changeset's manifest is not edited;
- a correction or an audit row names a row that exists, in its own tenant;
- no writer sets a tag on an item whose kind does not use tags, and auto-increment
  gives it none ([Which kinds use tags](#which-kinds-use-tags));
- an item's form changes only through a correction
  ([A form never changes](#a-form-never-changes)).

**Left for M1.** Rules about stored rows that this document states, or leans on, and
that neither a constraint nor a query above holds. None changes a table. M1 adds each
here, with its query and read set, in the PR that builds the write it guards.

| Rule | What is not held | Why it waits |
| --- | --- | --- |
| The type of the event a row points at | `disposals.event_id` should be a `stage_changed` event to `disposed`, and `cases.failure_event_id` a `condition_changed` event to `failed`. The keys hold each to its own item, and nothing holds the type. S18 holds the installation case | Each is written by one operation that writes both rows. The predicate is a join on `events.type` |
| What may be at each end of a link | Revision 002 holds the three types that name their forms, and holds an accessory out of the other three (`ck_links_ends_by_type`). What else may be at each end of a *connected to*, *uplinks to* or *powered by* link is held by nothing | They say where a plug goes, and M2's Infrastructure section is the first to use two of them |
| A section's `system_features` against its items | Nothing stops a role, an assembly, an accessory, a *used with* link or the building stage in a section whose flag says it has none, or the flag being turned off under them | M2 builds the Infrastructure section, the first with the flag off |
| History in the other six interval tables | S7 compares the past of installations only. Two closed ownerships of one item can overlap, and so can a closed placement and an installation. The one-open indexes hold the present | The brief's reads use the present. The first read of this history is historical spending (#11) |
| A reserved tag or a staged file against its changeset's status | A reserved tag, or a `changeset_files` row, can be left on a confirmed changeset. Confirm turns reservations into assigned tags and files into attachments, and nothing refuses a leftover | It is the last step of confirm, which M1 builds |
| A principal against a tenant | A principal with a credential and no membership resolves to no tenant. A principal named on a tenant's row (`audit_log`, `changesets`, `alert_states`) is not held to that tenant | One tenant, one administrator. A key through the membership arrives with the second membership ([Tenancy and sign-in](#tenancy-and-sign-in)) |
| Seed rows that must exist | A tenant with no `tenant_settings` row, no default tenant, an empty `instance_settings`: the constraints say "at most one", and nothing says "one" | Revision 001 seeds them and nothing deletes them. A missing row is a failed read, not a wrong answer |
| A claim's coverage | The coverage a claim names should cover the case's item or the system it was in. "Or the system it was in" needs the tree as it was | M1's claim operation proposes the coverages that apply |
| A place's kind against its parent's | "Site, then room, then rack, shelf or box" is the usual order, and a site inside a box is accepted | The order is a default for the picker, not a rule the brief gives |

**Left for M1 by #38.** The owner's answers of 2026-11-30 added rules that only a
service can hold. No service creates an item, links one, installs one or imports one
yet, so each is listed here with the writers it binds (rule 16), and M1 builds it with
the write it guards. #23 tracks the list.

| Rule | What the service holds | Writers it binds |
| --- | --- | --- |
| No tag on a kind that does not use tags | Assigning, changing or retiring an item's tag is refused when `COALESCE(categories.asset_tags_in_use, sections.asset_tags_in_use, the setting for the item's form)` is false, read as the write leaves the record: a category, a section or a setting the same draft or the same write creates or changes counts. There is no exception. The refusal names the field and the rule and echoes no tag (rule 20). A tag already recorded is left as it is and stays readable | The interface and the API (REST), MCP, the CSV importer, and changeset preview and confirm: one check in the one path that writes `asset_tags` |
| A drafted tag is checked twice | An explicit tag is checked against the setting when the operation is added to a draft, and again at confirm, by the same function. A setting switched off in between refuses the confirm | MCP and the importer, which draft. Changeset preview and confirm |
| Auto-increment skips those kinds | A new item whose kind does not use tags is given no number, and `asset_tag_next` does not move | Changeset confirm, and a direct create through REST |
| An import row with a tag for such a kind | Refused in the preview, naming the field and the rule. The record is not imported without its tag. Tags of kinds that use them are kept exactly as given (rule 21). An archive whose own category says its items use tags imports those items' tags onto an instance with the default settings | The CSV importer, through changeset preview and confirm |
| Which kinds use tags is readable | MCP's `get_meta` names the kinds that use tags: the four settings, and each section and category that overrides them. An answer about an item with no tag, of a kind that does not use them, carries no tag field | MCP and REST reads |
| A missing tag is not a fault | No attention rule, data-debt entry or validation reads the absence of a tag, and an item with none is edited like any other (rule 6) | The attention calculation and digests, and every writer |
| A form changes only through a correction | No ordinary write changes `items.form` on a confirmed item: no request model, MCP tool or CSV column carries it for an existing item. An import row that proposes to update a record it matched, and gives another form than that record's, is refused in the preview. A Serialbox archive row whose id is already present is skipped before any of its fields is read as a write, so an archive taken before a correction is a no-op and leaves the corrected form (#41). The test: an item exported, then corrected from a device to an accessory, then the archive imported again: the preview shows each row skipped and no refusal, confirm writes no row and no audit row, and the item is still an accessory. A converted sheet's row found by its pair, giving the old form, is refused in the preview, naming the field and the rule | REST, MCP, the CSV importer, and changeset preview and confirm |
| Correcting a form | One operation, which takes the write gate before it reads what depends on the form (rule 18). It is refused, naming what is in the way, while an installation of the item or in it, a link at either end, a role period, or the item's own row (a serial or a product on what would be an assembly, a kit that would not be a part) is something the new form cannot have, open rows and closed alike, and, where the new form is `accessory`, while the item has a present slot (`removed_at` null; #41). A slot whose `removed_at` is set stays: the correction itself deletes no slot. Otherwise it writes the item's row, an `amended` correction whose `before` and `after` hold the old form and the new, and the audit rows, in one transaction, and writes no event. The record keeps its id, tag, acquisition, coverage and history. The database refuses the same cases by its checks, so the service's refusal is the readable one, not the only one ([A form never changes](#a-form-never-changes)) | The correction operation, through REST and MCP. The importer never corrects a form |
| An accessory has no slots | No write leaves an accessory with a present `item_slots` row (#41). Creating an item with a product, or giving it one, copies no slot to an accessory. Adding a slot to an item is refused on an accessory. A slot added to a product is offered to its existing items other than its accessories. Each reads the form as the write leaves the record, so a draft that creates an accessory with a product creates no slot for it. The test: an accessory created with a product that has two slots has none; adding a slot to it is refused, naming the field and the rule; a slot added to its product afterwards reaches the product's devices and not the accessory; each through every writer | REST, MCP, the CSV importer, changeset preview and confirm, and the form correction (the row above) |
| The second cost figure | "With expansions and accessories" is the system's cost, each attached expansion's subtotal and each accessory used with the system, over distinct origin rows, returned with what it is made of. It is never returned as the system's cost, and no read adds it across systems ([Expansions, shared equipment and builds](#expansions-shared-equipment-and-builds)) | Reads: the system page through REST, MCP's `get_system`, exports and digests |

## The rule map

One row per rule the schema holds or supports: rules 1 to 15, and 17, 18 and 19. Rule 7
has its own row among the fifteen. For each: the mechanism, and the test that will
prove it. "001" is a test in revision 001's PR (#4), written against the database
itself, bypassing the services. "002" is a test of the same kind in revision 002's PR
(#38). "M1" is a test of the service layer, run through every
writer the rule reaches (REST, MCP, the importer, and changeset preview and confirm).

Constraint names are as in the table sections above. Where a rule has a database part
and a service part, both are listed, and both are tested.

| Rule | Held by | Proved by |
| --- | --- | --- |
| **1. Containment is a tree** | **Constraints:** `uq_installations_one_open` (one open installation per item). `ck_installations_not_in_itself`. `uq_installations_slot_open` and `fk_installations_slot_id_item_slots` (a slot holds one item, and is the parent's own). `uq_links_one_open_attachment` (one open *attached to* per expansion) and `uq_links_one_open_reservation` (one open *reserved for* per part). What may go in what ([the table](#what-may-go-in-what)): `ck_installations_only_a_part_is_installed`, `ck_installations_nothing_in_an_accessory` and `ck_links_ends_by_type`, each reading a form that `fk_installations_item_id_items`, `fk_installations_parent_item_id_items`, `fk_links_from_item_id_items` or `fk_links_to_item_id_items` holds to the item's own. `ck_role_periods_role_is_for_a_system`, through `fk_role_periods_item_id_items`: a role is for a device or an assembly. Together they also hold what S4 and S5 said: nothing at either end of an attachment is installed, and nothing is an expansion and a host at once. **Service checks under the write gate:** the walk up from the proposed parent refuses a loop ([The loop check](#the-loop-check)). Invariants S1, S6, S7 and S13 ([The invariants the service holds](#the-invariants-the-service-holds)): no loop, a slot is used by one item, and known date ranges do not overlap. **Structure:** *used with* is a row of `links`, not of `installations`. Every walk carries a `CYCLE` clause and hands back `is_cycle`, and the service raises on it. | **001:** a second open installation of one item is refused. An item installed in itself is refused. A second item in an occupied slot is refused. A slot of another item is refused. A second open *attached to* link is refused, and so is a second open *reserved for* link. Each is red with its constraint removed. **002:** installing a device, an assembly, an accessory or an expansion is refused, each by form, and a part is accepted. Installing a part in an accessory is refused, and in each of the other four forms accepted. For each of *used with*, *attached to* and *reserved for*: every wrong form at one end with a right form at the other is refused, every right pair is accepted, and each of the other three types refuses an accessory at either end and takes any other pair. A role on a part, an accessory or an expansion is refused, and on a device or an assembly accepted. A row whose repeated form is not its item's is refused by the key, for each of the five keys, and those five are the only keys that act on an update. A corrected form is followed by every copy, on open and closed rows, and the correction is refused by the cell's own check while a row is one the new form could not have: nine cases, each with the control that the same correction of a loose item goes through. A detached expansion keeps its form and its contents, takes another part, and attaches to another system. Each is red with its constraint removed. **M1:** a loop three deep (a part in a part in a system, then the system into the innermost part) is refused through each writer, and the refusal names the loop. Two concurrent installs that would close a loop together leave one refused. "What's in X?" on a tree three deep returns each item once. With a two-row loop written straight into the database, every printed walk reports it on a returned row (the tree walk, the walk up, the cost query's `tree_cycle`, the coverage read), and the service raises an integrity error and returns no rows. Each invariant is driven for every column in its read set, by an insert, an update and a delete that would break it, including through a correction. For S1: correcting an installation's parent so that it closes a loop. Each refusing cell of the table is driven through every writer, and the refusal names the field and the rule: installing an expansion, installing a system, installing into an accessory, a *used with* link from a part, and a correction that changes a link's source to an item of another form. |
| **2. Moves are atomic** | **One transaction per operation,** in one service function that takes the write gate first ([Moves are single transactions](#moves-are-single-transactions-rule-2)). **Constraints as the backstop:** the one-open indexes on `installations`, `placements` and `links` refuse a second open row even if the service were wrong. `uq_installations_opened_event` and `uq_installations_closed_event`. **Structure:** an operation's events share `operation_id`. | **M1:** for each of install, remove, move, move contents, replace, harvest, and attach and re-attach (splitting a kit joins the list in M2, #16): a fault injected after the first write leaves every table as it was, and the completed operation leaves exactly one open installation or placement per item touched. The assertion names the row, not "somewhere in the tree". A half-applied move of contents (some parts chosen to move, some to spares, some to stay) either lands whole or not at all. A part taken out of a system by remove, replace, harvest, a move of contents or a correction that removes its installation ends with an open support period exactly when the root it left was supported, and with no assignment of its own. Driven with a supported root, an unsupported one, and a root that is an expansion. **001:** the two event-uniqueness constraints. |
| **3. Condition, placement and claim progress are independent, and lifecycle is a fourth** | **Structure:** four places and no shared column: `items.condition`, `items.stage` (with `items.disposition`), an open `installations` or `placements` row, `claims.status`. **Constraints:** `ck_items_disposition_matches_stage` is the only coupling, and it is inside lifecycle. `ck_events_disposition_with_disposal` holds the same rule on the event that records the change. | **001:** an item that is `failed`, has an open installation, and has a case with a claim `waiting_on_supplier` is accepted, and no column of `items` is named `status`. A disposed item with no disposition is refused, and so is a change to `disposed` that does not say how, or a disposition on any other event. **M1:** recording a failure changes `condition` and nothing else. Removing the part with no new stage given changes placement and nothing else. Removing it "to spares" also writes one `stage_changed` event in the same operation, and no operation changes a stage it was not asked to. Updating the claim changes `claims` and nothing else. |
| **4. History is fact** | **Constraints:** every foreign key is `ON DELETE RESTRICT` except the cascades listed in [Appendix B](#cascades), so a referenced item, product, party or acquisition cannot be deleted. **Structure:** `corrections` is a table of its own, and a correction writes no event. Drafts live in `changesets.manifest`, and no table has an `is_draft` column. `ck_audit_log_no_draft_images` keeps a draft's contents out of the permanent audit log, and `fk_audit_log_changeset_id_changesets` lets an audit row name a confirmed changeset only, so nothing permanent points at a draft. **Service:** no delete operation exists for items, products, parties, acquisitions, people, places or sections. A form recorded wrongly is put right by an `amended` correction of the item's own row, and never by an event ([A form never changes](#a-form-never-changes)). | **001:** deleting an item an event refers to, a party an acquisition names, a product an item uses, and an acquisition with lines are each refused. The database's cascading foreign keys are exactly the literal list. No table has an `is_draft` column. Deleting a draft changeset removes its reserved tags and staged files and nothing else. An audit row about a changeset that carries an image or a `changeset_id` is refused. An audit row whose `changeset_id` names a draft is refused at commit. A draft with audit rows about it can be deleted, and a confirmed changeset that audit rows name cannot be deleted or made a draft again. **M1:** a correction leaves a `corrections` row with before and after, an audit row, and no new row in `events`. A discarded draft leaves no row in any live table, and a distinctive string placed in its manifest, its source notes, a staged file's name and a reserved tag is found in no table afterwards, `audit_log` included. The test drives a draft that was created, edited and then discarded, not only one discarded untouched. Correcting a form: a device with a tag, an acquisition, coverage and two events, corrected to an accessory, has the same id, tag, funding row, coverage link and events afterwards, one `corrections` row whose `before` and `after` hold the two forms, audit rows, and no new event. The correction is refused, naming what is in the way, for each kind of row the new form cannot have, open and closed, and for a present slot when the new form is an accessory, and goes through once it is cleared, with a slot whose `removed_at` is set still there. Two corrections of one item's form that race leave one waiting for the other. **002:** an item that a correction names cannot be deleted. |
| **5. Every event has two dates** | **Constraints:** `events.occurred_at`, `occurred_at_latest` and `occurred_precision`, held to three shapes by `ck_events_occurred_date_shape`. `events.recorded_at` is not null and defaults to the database clock. `case_entries` has the same pair. **Service:** no writer supplies a recorded time, so the default is the only value it gets. Every other dated fact has the same triple ([Appendix B](#dated-fact-columns)). Invariant S14: no interval certainly ends before it starts, in any of the seven interval tables. | **001:** each precision is accepted in its shape. An exact date with no date, an unknown date with a date, and an approximate date whose ends are equal or reversed are each refused. For every dated fact in Appendix B, a known precision with the upper date missing and with the lower date missing is refused, for `exact` and for `approximate`: four cases a fact. `recorded_at` cannot be null. **M1:** a backdated event keeps today's `recorded_at`, and writes no correction. No request model, MCP tool or CSV column accepts a recorded time, for `events`, `case_entries`, `corrections` or `audit_log`: each writer is driven with one and it is refused or ignored, never stored. "Late 2025" is stored and returned as a range, and sorts after a date in February 2025. An interval whose closing event is certainly dated before its opening event is refused in each of the seven interval tables, on an insert and on a correction to either event's date, and one that closes on the day it opened, or whose ranges overlap, is accepted. A drafted event's `recorded_at` is its confirmation. |
| **6. Unknown is not zero** | **Constraints:** no `…_minor` column has a default, and each is nullable where unknown is possible ([Appendix B](#money-columns)). `items.condition`, `acquisitions.seller_type`, `acquisitions.condition` and every `…_precision` default to `unknown`. `ck_acquisition_lines_amount_known_unless_item_or_coverage`. **Structure:** no coverage row means unknown coverage. No value row means an unrecorded specification. `categories.asset_tags_in_use` is nullable, and null means the category has no say, not "no". `tenant_settings.reference_currency` is nullable with no default, and null means nobody has chosen one: no setting, template line or seed names a currency. **Service:** a tenant is given an administrator only once it has a reference currency (S17). Every total reports its unknowns. "Expired" means `ends_on_latest` is before today. A missing asset tag is not a fault: nothing reads its absence. | **001:** no money column has a default. A new item's condition is `unknown`. A shipping line with no amount is refused. **M1:** a total over a tree with one unknown share reports the share as unknown and does not add 0 for it. An item with no coverage is in the data-debt view and not in "expired". Coverage with an unknown end is never expired. Each is driven with the null and with the default value. An item with no tag is in no attention rule and no data-debt entry, whether or not its kind uses tags. **002:** a new category's `asset_tags_in_use` is null, and true and false are stored as given. **003 (#58):** a database migrated from empty holds no reference currency at any revision, whatever the environment says. Each first-claim path (the setup form, the first provider sign-in, the recovery command) refuses a claim that names no currency, and leaves no administrator behind. Giving a tenant an administrator while it has no currency is refused, naming S17, with the null, with no settings row, and with a second tenant that has one. |
| **7. Money is stored once, as entered** | **Constraints:** every amount is `bigint` minor units ([Appendix B](#money-columns)). Currency codes are checked against `^[A-Z]{3}$`. Amount and currency pairs are null together, and so is every snapshot with its own currency (`ck_acquisition_lines_ref_pair`, and the pairs on `case_costs` and `disposals`). Amounts are not negative. An amount of 0 has a snapshot of 0, on each of the three tables that hold one (`ck_acquisition_lines_ref_zero_when_amount_zero`, `ck_case_costs_ref_zero_when_amount_zero`, `ck_disposals_proceeds_ref_zero_when_proceeds_zero`). A snapshot is in another currency than its amount (`ck_case_costs_ref_in_another_currency`, `ck_disposals_proceeds_ref_in_another_currency`, and invariant S16 for a line, whose amount is in its acquisition's currency). The only `numeric` or floating-point columns are the three listed in [Conventions → Money](#money). **Structure:** an acquisition's currency is on the acquisition once. A snapshot is a stored pair with its own currency, and no code path writes one except entry and correction. A share has no snapshot of its own: its part of its line's is derived on read, so a line's snapshot is stored once. Amounts never travel: a share is an amount of its own line and of nothing else, and an inherited cost is read through lineage, never copied. **Service, each a rule about one write:** correcting an amount re-enters its snapshot or clears it. Correcting an acquisition's currency clears the snapshots under it. An audit image or a correction's image of a line or a share includes the acquisition's currency at the write. The reference currency is written by the first claim, as chosen, and by no migration. | **001:** the columns named `…_minor` are exactly the literal list and are all `bigint`. The `numeric` and floating-point columns are exactly the literal list, each with its type. A lower-case or four-letter code is refused. A negative amount is refused. A snapshot without its currency, or a currency without its snapshot, is refused on each of the three tables that hold one. An amount of 0 with a snapshot that is not 0 is refused on each of the three. **M1:** amounts round-trip exactly at zero, two and three minor-unit digits (JPY, AUD, BHD). Reject excess places even when zero and codes with no declared scale. Changing the reference currency changes no stored row. A drive bought in one currency with a snapshot in a second, replaced under warranty after the reference currency became a third: the replacement's cost is the original's share in the first currency, a total in the second converts it at the original line's snapshot, a total in the third lists it as not converted, and no amount is stored under the replacement's acquisition. Driven with the snapshot present and absent. Three items on one line whose snapshot does not divide evenly: together they convert to exactly the line's snapshot, and one alone converts rounded down. A line's snapshot corrected, cleared and re-entered in another currency: every total that reads it follows, with no other row written. After an acquisition's currency is corrected, the audit image of an earlier write to one of its lines still shows the old currency beside the amount. A total then lists the old amounts as not converted. An amount is rendered in the currency stored with it. **003 (#58):** a first claim stores the chosen code trimmed and upper-cased, and refuses one that is not three of the letters A to Z, through each path, with one fixture read by the service's suite and the browser's. No revision after 001 rewrites a stored reference currency, up or down, on two tenants' rows, one of them null. Revision 003 on a database an earlier 001 built drops the `NOT NULL` and leaves the stored code. |
| **8. Nothing is counted twice** | **Structure:** inventory spending reads `acquisition_lines` and system cost reads `installations`, `acquisition_line_items` and `lineage`, and the two sum different amount columns: `acquisition_lines.amount_minor` and `acquisition_line_items.allocated_minor` ([Two totals that share nothing](#two-totals-that-share-nothing-rule-8)). A share is a part of one line and of no other share, so no figure is reached by subtraction. **Constraints:** `uq_acquisition_line_items_item` (an item is funded once). `uq_lineage_item_type` and `uq_lineage_one_replacement` (a cost is carried by one chain, and a part is harvested from one device). `uq_acquisition_lines_one_untracked`. `uq_links_one_open_attachment` (an expansion has one host). `ck_links_ends_by_type` and `ck_installations_only_a_part_is_installed`: nothing at either end of an attachment is installed and nothing is an expansion and a host at once, which is what makes an expansion count towards one system and leaves none out (S4 and S5 in revision 001's document). **Service, invariants S8, S9 and S10:** the explicit shares a line funds add up to no more than the line. A loop in lineage is refused. A warranty replacement's item lines are 0, a harvest's have no amount, and a harvested part is on no purchase line. Bought coverage is on a `coverage` line, so a correction cannot move it into inventory spending. A system total sums distinct origin rows. The second figure, "with expansions and accessories", is labelled, shows what it is made of, is never returned as the system's cost and is never added across systems ([Expansions, shared equipment and builds](#expansions-shared-equipment-and-builds)). | **001:** a second funding row for one item, a second replacement for one predecessor, a second *harvested from* row for one item, a second untracked line and a second open attachment are each refused. **M1:** the pve02 fixture: AUD 1,767.00 before and after the replacement, with inventory spending counting AUD 379.00 once. A replacement of a replacement still carries the original share. A part harvested from a device has an unknown cost that names the device, and the device's total is unchanged and marked, also when the device is itself a warranty replacement. A harvested part put on a purchase line is refused, and so is an amount on a harvest's line. Correcting a replacement's predecessor changes whose share the replacement reads and rewrites no share. A bundle whose shares would exceed its line is refused. **002:** an expansion cannot be installed, and nothing can be attached to an expansion, so an enclosure's cost cannot be in one system's own hardware and another's expansion subtotal, and no chain leaves an expansion off its system's page. **M1:** a dock moved between two systems moves its subtotal and is never in both, and detached it is in neither. An accessory is in no system's cost. A monitor used with two systems is in the second figure of each, the working of each says it is shared, and no read returns the two second figures added together. A system's cost is the same with and without its expansions and accessories. A `coverage` line that a coverage was bought on cannot be corrected to an `item` line, and a coverage cannot be pointed at one. |
| **9. Derived values show their basis** | **Constraints:** `coverages.end_basis`, with `ck_coverages_basis_when_end_known`, `ck_coverages_calculated_matches_inputs` and `ck_coverages_confirmed_has_note`. **Structure:** a system's specification and every total are computed on read, never stored. **Service:** a total returns its working: the items it counted and where each amount came from, the items it could not price, and the amounts it could not convert. A derived specification names the parts. The second cost figure names the expansions and accessories in it. | **001:** a calculated end that is not the start plus the term is refused. A start between 30 and 31 January with a one-month term is stored with an exact end of 29 February, and is refused when stored as approximate. An end date with no basis is refused. A provider-confirmed date with no note is refused. **M1:** a total over a tree with an unknown share, a device with a removed part with no allocation and an unconvertible amount names all three. A derived specification lists the parts it came from, and changes when a part is replaced. |
| **10. Archived is hidden, never gone** | **Structure:** archived means `stage` is `retired` or `disposed`, and the predicate is written once, in the visibility rule. An archived item keeps every row that points at it, because nothing is deleted (rule 4). **Constraint:** `ck_items_disposition_matches_stage`, so an archived result can say why. | **001:** the disposition check, in each stage. **M1:** a disposed item is absent from the default list and the attention view, and present with the archive toggle, in history and in an export. Its installations, acquisition and owner are intact. The result says "disposed: sold to" and the new owner. |
| **11. Visibility is decided in one place** | **Service:** one visibility rule, given a principal and its tenant. **What the schema gives it:** `tenant_id` on every tenant-owned row. `membership.role`. Token scopes. `items.stage` and `items.visible_early`. `assignments` and `ownerships`. `attachments.kind`, reached only through `attachment_links`. **Where a cost or an acquisition can be read**, which is every place the rule has to cover: `acquisitions`, `acquisition_lines`, `acquisition_line_items`, `case_costs`, `disposals` (proceeds), `coverages.acquisition_line_id`, the before and after images in `corrections` and `audit_log`, `changesets.manifest` and `result`, and attachments of kind `evidence`. | **M1:** the visibility suite, with a second tenant: nothing of tenant B in tenant A's lists, search, item and system pages, exports, MCP answers, notifications or digests, including through a link from a visible record. A token without the sensitive scope gets no evidence attachment. The user-role cases are M3's, and they are driven over each place in the list of where a cost can be read: an archive reason shows no proceeds, and a correction or a changeset shown to a user shows no amount. |
| **12. Sections don't mix** | **Constraints:** `items.section_id` is not null and a foreign key. `fk_items_category_id_categories` holds the category to the item's section. `ck_events_section_change_shape`. **Structure:** a role is a row of `role_periods` and touches no section. | **001:** an item with no section is refused. An item with a category from another section is refused. A `section_changed` event that names one section is refused. **M1:** a section's list, attention view and search return only its items by default. Moving an item writes one `section_changed` event. Changing a role writes none. |
| **13. One thing, one record** | **Structure:** there is no systems table. A device, an assembly, a part, an accessory and an expansion are rows of `items` and of nothing else. **Constraints:** `ck_items_assembly_has_no_identity`. `ck_installations_only_a_part_is_installed`, so a system is always a root and is never also a part of another. **Service:** an assembly is never funded by an acquisition line. | **001:** the database's tables are exactly the literal list, so a second table for systems fails the test. An assembly with a serial, or with a product, is refused. **M1:** a complete device with parts installed appears once in the list, in search, in the API and in MCP. An assembly's case is an item installed in it. After an item's form is corrected it is the same record, listed once, under its new form. |
| **14. Every record knows where it came from** | **Constraints:** `uq_external_references_pair`. `ck_external_references_one_target`. The five composite foreign keys. | **001:** the same pair twice in one tenant is refused. The same pair in two tenants is accepted. A row with two targets, or none, is refused. **Service:** an import finds a record by its pair, or by its id for a Serialbox archive, and creates one only when neither finds it ([External references](#external-references)). **M1:** importing the same archive twice creates nothing the second time, on the instance that wrote it and on another. Confirming the same converted sheet twice creates nothing the second time. A serial match proposed and confirmed is saved as a reference, and the next run finds the record by it. |
| **15. Every record belongs to a tenant** | **Constraints:** `tenant_id` not null on every tenant-owned table. `uq_<table>_tenant_id_id`. Every foreign key between tenant-owned tables includes the tenant key ([Appendix B](#foreign-keys-between-tenant-owned-tables)). Per-tenant uniqueness: `uq_asset_tags_tag`, `uq_external_references_pair`, `uq_places_path`. `uq_tenant_one_default`. `uq_membership_principal_id`, so a principal resolves to one tenant. **Structure:** a role is a row of `membership`. A session and a token name a principal, and its membership names the tenant. | **001:** the tenant-owned tables are exactly the literal list, and each has a not-null tenant key. The foreign keys between them are exactly the literal list, and each starts with the tenant key. With the second-tenant fixture: the same asset tag, external reference and place path are each accepted in two tenants and refused twice in one. A foreign key that crosses tenants is refused. **M1:** the isolation suite of rule 11. Scheduled work runs once per tenant. A tag resolves in the caller's tenant. |
| **17. Every write is audit-logged with its source** | **Structure:** `audit_log`, separate from `events`. **Constraints:** `ck_audit_log_source` (the five sources). `ck_audit_log_host_has_no_principal`. `ck_audit_log_entity_type` (the audited tables). `ck_audit_log_credential_kind`. `ck_audit_log_who_is_whole` (a principal with its credential, or scheduled work or a host-side command with neither). `ck_audit_log_update_has_both_images`, with the two that hold a create and a delete. `ck_audit_log_changeset_actions`. `ck_audit_log_no_draft_images`. The deferred three-column key to a confirmed changeset. **Service:** one audit row per row written, in the write's transaction. Audit rows are append-only: nothing updates or deletes one. Writes to instance-scoped tables go to `security_event`, and the named exceptions get no row ([The audit log](#the-audit-log-rule-17)). | **001:** a source outside the five is refused. An update with one image, a principal with no credential named, and a confirm of anything but a changeset are each refused. **M1:** one matrix over every service function that writes: each row it writes has an audit row with the right source and principal, through each writer. Rows a confirmed changeset created name the changeset. A correction has audit rows and no event. No service function issues `UPDATE` or `DELETE` against `audit_log` or `corrections`. The matrix's list of functions is a literal, not derived from the code under test, and every function in it is either audited, recorded in the security-event log, or one of the named exceptions. **003 (#58):** `host` is accepted as an audit source and refused as a changeset's. A `host` row that names a principal is refused. Each first-claim path writes exactly one `audit_log` row about the claimed tenant's settings, an update with both images, in the claim's transaction: `ui` with the new principal and the session the claim opens, or `host` with neither. The count is of rows about `tenant_settings`. A rebind, a reset on a claimed instance, a sign-in and a refused claim write no such row. **#70:** each first-claim path also writes exactly one `audit_log` row about the membership it creates, a create with the membership's whole row after and none before, and those two rows are the claim's only audit rows: one `operation_id`, and the same source, principal and credential on both. A refused claim, a claim on a claimed instance, a rebind, a reset on a claimed instance and a sign-in write no membership row. |
| **18. Read-decide-write operations take the write gate first** | **No schema object:** the gate is an advisory lock taken by the service. **What the schema relies on it for:** the loop checks, the share sums, "installed or placed, never both", port occupancy across tables, tag allocation and reservation, and confirm. The tag counter is a row, so a rolled-back preview returns its numbers. | **M1:** concurrency tests, coordinated on database state and not on sleep: two installs of one item. Two installs that close a loop. A confirm racing a move of an item the draft observed. Two confirms allocating tags. In each, one writer waits and then decides from what the other committed. An export reads one snapshot. |
| **19. Enums are text with a check** | **Constraints:** one `ck_<table>_<column>` per vocabulary column ([Appendix A](#appendix-a-vocabularies)), including `ck_personal_access_token_scopes` on the stored list of scopes, `ck_credential_algorithm`, `ck_audit_log_credential_kind` and `ck_security_event_principal_kind`. No native enum type exists. | **001:** for each vocabulary column, every value in the literal list is accepted and a value outside it is refused. The database has no enum types. **002:** `item_form` takes `accessory` and `expansion`, and `system_role` takes `smartphone`, by the same matrix. For every check that compares a nullable column, the null case is in the matrix with the outcome [Conventions → Nulls](#nulls) gives its kind: accepted where unknown is on purpose, refused where the check is made total. |

Rules 16 and 20 to 23 are held outside the schema. Two of them shape it anyway: rule 16
is why every multi-row check has one home in one service function, and rule 21 is why
no sign-in table is in an export and why a secret is never in an ordinary one. Rules
16, 20 and 21 are also what the tag rule and the form rule are held to: one check for
every writer, the importer included, and a refusal that names the field and the rule
([left for M1 by #38](#what-is-not-in-this-list)).

## The worked examples, row by row

Each of the brief's six examples, as the rows it becomes and the read that answers its
acceptance line. Amounts are shown in AUD and stored as minor units (AUD 189.00 is
`18900`). Where the brief gives a total and not its parts, the per-part figures are
**illustrative** and say so. They are chosen to add up to the brief's figure, and
nothing depends on any one of them. Rows that every item has (its ownership, and the
events that opened each interval) are mentioned once and then left out.

### ATLAS: AUD 4,499.00, and the shared monitor outside it

**`items`.** ATLAS is one row: `form = 'assembly'`, `name = 'ATLAS'`,
`stage = 'in_service'`, no serial and no product. Each physical thing is its own row:
the case, the motherboard, the power supply, four fans, the processor, the cooler,
the RAM kit (`unit_count = 2`), three NVMe drives and the graphics card are parts. The
monitor, the speakers and the USB switch are accessories. There is no row for "the PC"
other than ATLAS, and the case is a part like any other.

**`installations` and `acquisition_line_items`.** One open installation per part. The
brief gives the case (189.00) and the sum of the other installed components
(4,310.00). The split of the 4,310.00 is illustrative.

| Item | Installed in (`parent_item_id`) | Slot (`slot_id`) | Funded by | Share |
| --- | --- | --- | --- | ---: |
| ATLAS | not installed, placed in the study | | nothing: an assembly | none to count |
| Case | ATLAS | none | build order, line 1 | 189.00 |
| Motherboard | ATLAS | none | build order, line 2 | 499.00 |
| Power supply | ATLAS | none | build order, line 3 | 269.00 |
| 140 mm fan | ATLAS | none | build order, line 4 | 36.00 |
| 120 mm fan, three of them | ATLAS | none | build order, line 11: one line of 90.00, three rows | 30.00 each |
| Processor | Motherboard | CPU socket | build order, line 5 | 699.00 |
| Cooler | Motherboard | Cooler mount | build order, line 6 | 159.00 |
| RAM kit | Motherboard | DIMM A2 | build order, line 7 | 339.00 |
| NVMe drive 1 | Motherboard | M.2 slot 1 | build order, line 8 | 249.00 |
| NVMe drive 2 | Motherboard | M.2 slot 2 | build order, line 9 | 249.00 |
| NVMe drive 3 | Motherboard | M.2 slot 3 | build order, line 10 | 122.00 |
| Graphics card | Motherboard | PCIe x16 | its own purchase of 02/03/2026, line 1 | 1,599.00 |

The motherboard's `item_slots` rows also include "DIMM B2" and "M.2 slot 4", which no
open installation or link uses, so "which M.2 slot is free?" answers "M.2 slot 4".

**`links`.** Six open rows of type `used_with`: the monitor, the speakers and the USB
switch, each `from` itself `to` ATLAS, and each again `to` ORION. Each row repeats
`from_form = 'accessory'`, and `to_form` is `assembly` for ATLAS and `device` for
ORION. The monitor has its own purchase, at 1,890.00. The speakers (149.00) and the USB
switch (59.00) have theirs: the brief gives them costs and no figures, so these two are
illustrative.

**The read.** The walk down from ATLAS returns 14 items at depths 1 and 2. Each
resolves to its own row in `acquisition_line_items`, and ATLAS itself adds nothing:

- Case: 189.00.
- Other installed components: 499 + 269 + 36 + 90 + 699 + 159 + 339 + 249 + 249 + 122 +
  1,599 = 4,310.00.
- **Current hardware cost: AUD 4,499.00.**

The monitor is not in the walk, because a link is not an installation, and it could
not be: it is an accessory, and `ck_installations_only_a_part_is_installed` refuses to
install one. It appears under "used with" at 1,890.00, with the speakers and the
switch, outside the total. Counting it as part of the PC would give 6,389.00, the
figure the brief warns about.

**The second figure.** Under the 4,499.00 the page shows "with expansions and
accessories": 4,499.00 + 1,890.00 + 149.00 + 59.00 = AUD 6,597.00. ATLAS has no
expansion attached. The working lists the three accessories and says each is also used
with ORION. ORION's own second figure has the same three accessories in it, beside
its 2,300.00 and whatever else is used with it, which is why no read adds the two:
their 2,098.00 would be counted twice. ATLAS's cost is 4,499.00 wherever one figure is
wanted.

**Replacing the graphics card** on 09/03/2026 is one operation with one
`operation_id`: a `removed` event that closes the old card's installation, a `placed`
event that opens its placement in the spares box, a `stage_changed` event from
`in_service` to `in_hand` because the caller sent the old card "to spares", and an
`installed` event that opens the new card's installation in the same slot. The stage
change is the caller's choice, not a consequence of the removal. Before it, with an old card bought for an illustrative
1,099.00, the same read gives 3,999.00. The old card keeps its closed installation in
ATLAS and is findable where it went. ATLAS's row is untouched.

### ORION: both purchase histories

| Table | Row |
| --- | --- |
| `items` | `form = 'device'`, `name = 'ORION'`, `original_purchase_on = 2022-06-14`, `original_purchase_precision = 'exact'` |
| `asset_tags` | `tag = 'LAB00019'`, `state = 'assigned'`, `origin = 'explicit'`, the item |
| `acquisitions` | `kind = 'purchase'`, `acquired_on = 2025-08-18` (`exact`), `condition = 'used'`, `currency = 'AUD'`, `marketplace_party_id` → the marketplace's row in `parties`, `seller_party_id` → the seller's own row, `seller_type` as recorded for this sale |
| `acquisition_lines` | `kind = 'item'`, `amount_minor = 230000` |
| `acquisition_line_items` | the line, the item, `allocated_minor = 230000` |
| `coverages` | `type = 'manufacturer_warranty'`, `starts_on = 2022-06-14` (`exact`), `duration_months = 12`, `ends_on = 2023-06-14` (`exact`), `end_basis = 'calculated'` |
| `coverage_items` | the coverage, the item |
| `ownerships` | the current owner, opened by an `ownership_changed` event dated 2025-08-18 |

**The read.** One page shows all of it at once, and no field is borrowed for another's
purpose:

- **First sold** 14/06/2022, from `items`. It is a date on the item, not an
  acquisition, so it is in no total.
- **Acquired** 18/08/2025, used, for AUD 2,300.00, through a marketplace, from a seller
  who is a separate party with a recorded type.
- **Manufacturer coverage** 12 months from 14/06/2022, ended 14/06/2023, "calculated".
  It is expired because `ends_on_latest` is before today.
- **What is evidenced.** The acquisition has no `attachment_links` row of kind
  `evidence`, so it is shown as recorded and not evidenced. The same goes for the
  coverage, and for the first-sale date, whose evidence would be an attachment on the
  item.

Changing the acquisition date touches `acquisitions` only. The coverage is calculated
from its own start, so nothing else has to be edited to compensate.

### pve02: AUD 1,767.00 before and after the warranty replacement

**The rows before the failure.**

| Item | Acquisition | Line amount | Row in `acquisition_line_items` | Installed |
| --- | --- | ---: | --- | --- |
| pve02 (`device`, `LAB00024`) | purchase, 12/02/2025, new | 999.00 | share 999.00 | is the root |
| Factory 1 TB drive, with a `lineage` row *harvested from* pve02 | none of its own: it came inside pve02 | | **no row.** Its cost is unknown | a closed installation in pve02, both dates unknown. Now: whereabouts unknown |
| 512 GB boot drive | purchase, `acquired_on = 2018-03-01`, `acquired_on_latest = 2018-03-31`, `approximate` | 389.00 | share 389.00 | pve02, "M.2 slot 1", purpose "Boot" |
| 4 TB drive | purchase, 12/02/2025, from Example Computers, `seller_type = 'business'` | 379.00 | share 379.00 | pve02, "M.2 slot 2", purpose "VM storage" |

Coverage: pve02 has a manufacturer warranty of 24 months from 12/02/2025, ending
12/02/2027, calculated. The 4 TB drive has one of 60 months from 12/02/2025, ending
12/02/2030, calculated, with `claim_via_party_id` → Example Computers and a
`coverage_usage_limits` row: `metric = 'data_written'`, `limit_value = 800`,
`unit = 'TB'`.

**The read, before.** The tree is pve02 and two drives:

- pve02: its share is 999.00, whole. A *harvested from* row names it, so the figure is
  marked "includes a removed part with no allocation".
- Boot drive: 389.00, "own acquisition".
- 4 TB drive: 379.00, "own acquisition".
- **999.00 + 389.00 + 379.00 = AUD 1,767.00,** with the brief's flag.

**The failure and the claim.**

| Step | Rows written |
| --- | --- |
| Record failure | `events`: `condition_changed` on the drive, `occurred_at = 2026-09-14`, `to_condition = 'failed'`, `system_item_id` → pve02. `items.condition = 'failed'`. `cases`: `kind = 'failure'`, `first_symptoms_on = 2026-09-03`, `failure_event_id` → that event, `system_item_id` → pve02, `installation_id` → the drive's installation. The installation stays open. |
| Remove | `events`: `removed`, which closes the installation, and `placed`. `placements`: the drive at the place "With Example Computers". |
| Open a claim | `claims`: the case, `party_id` → Example Computers, `coverage_id` → the drive's warranty, `status = 'waiting_on_supplier'`, `follow_up_on`. `case_entries`: one dated row per step. |
| Record the earlier failure, in retrospect | An item for the earlier drive, a closed installation in the same slot, a `condition_changed` event with `occurred_at = 2025-10-01`, `occurred_at_latest = 2025-12-31`, `approximate`, and a case. Every `recorded_at` is today. |

After the first step the drive is failed (`items.condition`), installed (an open
installation) and has an open case, and after the third it is waiting on a claim
(`claims.status`). None of the three shares a column (rule 3). The two cases'
installations share the `slot_id` of "M.2 slot 2", so pve02's timeline shows both
storage failures side by side. With the drive out and no replacement in, the same read
gives 999.00 + 389.00 = 1,388.00: the slot is empty, and the total says what is
installed.

**The replacement.**

| Table | Row |
| --- | --- |
| `items` | the replacement drive, with its own serial |
| `acquisitions` | `kind = 'warranty_replacement'`, `claim_id` → the claim |
| `acquisition_lines` | `kind = 'item'`, `amount_minor = 0` |
| `acquisition_line_items` | the line, the replacement, `allocated_minor = 0` |
| `lineage` | `type = 'replacement_for'`, `item_id` → the replacement, `predecessor_item_id` → the failed drive |
| `installations` | the replacement in pve02, "M.2 slot 2" |
| `items` (the failed drive) | `stage = 'disposed'`, `disposition = 'returned_in_claim'`, with its `stage_changed` event |
| `disposals` | the failed drive, that event, `recipient_party_id` → Example Computers, no proceeds |

No coverage row is created for the replacement. Its coverage is whatever the supplier
states, entered when it is known.

**The read, after.** The tree is pve02, the boot drive and the replacement:

- The replacement's own acquisition is a warranty replacement, so the walk follows its
  *replacement for* row to the failed drive, whose acquisition is a purchase: the
  origin. Its share is 379.00, "carried from the item it replaced".
- **999.00 + 389.00 + 379.00 = AUD 1,767.00.** The cost did not fall.

**Inventory spending** over the same four acquisitions reads only the lines:
999.00 + 389.00 + 379.00 + 0.00 = AUD 1,767.00. The 379.00 is one line and is counted
once. The replacement's line is 0. If that replacement fails too, its own replacement
resolves through two *replacement for* rows to the same origin and still carries
379.00.

### The NAS drives: each expiry reachable by host and bay

| Table | Rows |
| --- | --- |
| `items` | nas01 (`device`). Four drives (`part`), each with its own `serial`. |
| `role_periods` | nas01, `role = 'server'` |
| `assignments` | nas01, `kind = 'primary'`, `place_id` → Home. A place, so no household user is assigned. |
| `item_slots` | on nas01: "Bay 1" to "Bay 4" |
| `installations` | one open row per drive: `parent_item_id` → nas01, `slot_id` → its bay |
| `acquisitions`, `acquisition_lines` | one purchase, 20/05/2024, from Example Computers. One `item` line, `amount_minor = 159600`. |
| `acquisition_line_items` | four rows on that line, one per drive, `allocated_minor = 39900` each. The unit price is on the receipt, so each share is explicit. |
| `coverage_templates` | one: "NAS drive, manufacturer warranty", with a term in months |
| `coverages`, `coverage_items` | four coverages, one per drive, each created from the template with `starts_on = 2024-05-20`, and each linked to its one drive |

The brief leaves the term as "n years". With an illustrative 36 months each coverage
has `ends_on = 2027-05-20`, `end_basis = 'calculated'`.

VEGA's enclosure is an item with `form = 'expansion'`, four `item_slots`, an open
`links` row (`type = 'attached_to'`, `from` the enclosure, `to` VEGA), and its drives
installed in its own bays. The drives are in the enclosure's tree, not in VEGA's, so
they are in the enclosure's subtotal and in VEGA's second figure, and not in VEGA's
cost. Unplugged from VEGA, the enclosure is the same row with the same drives in it
and no open link: a spare expansion, in no system's figures.

**The read.** "Coverage ending in the next six months" starts from `coverages` and
reaches the host and bay through the tables above:

```sql
-- coverage ending: each covered item with its bay, its system and its host
WITH RECURSIVE up AS (
  -- from each covered item, up its open installations to its root
  SELECT ci.item_id AS covered_item, ci.item_id AS item_id, 0 AS depth,
         ARRAY[ci.item_id] AS chain
  FROM coverage_items ci
  JOIN coverages c ON c.tenant_id = ci.tenant_id AND c.id = ci.coverage_id
  WHERE ci.tenant_id = :tenant_id
    AND c.ends_precision <> 'unknown'
    AND c.ends_on <= :window_end AND c.ends_on_latest >= :today
  UNION ALL
  SELECT up.covered_item, i.parent_item_id, up.depth + 1, up.chain || i.parent_item_id
  FROM installations i
  JOIN up ON i.item_id = up.item_id
  WHERE i.tenant_id = :tenant_id AND i.closed_event_id IS NULL
) CYCLE item_id SET is_cycle USING path,
roots AS (
  SELECT DISTINCT ON (covered_item) covered_item, item_id AS root_item_id, chain,
         bool_or(is_cycle) OVER (PARTITION BY covered_item) AS is_cycle
  FROM up ORDER BY covered_item, depth DESC
)
SELECT coalesce(it.name, it.serial) AS item, c.ends_on, c.end_basis,
       s.name      AS bay,          -- item_slots, through the open installation
       parent.name AS installed_in, -- the installation's parent
       r.root_item_id,              -- the system the item is in, however deep
       root.name   AS system,
       r.chain,                     -- every item from the covered one up to the root
       host.name   AS attached_to,  -- the root's open attached_to link, if any
       r.is_cycle                   -- true is an integrity error, not a result
FROM coverages c
JOIN coverage_items ci ON ci.tenant_id = c.tenant_id AND ci.coverage_id = c.id
JOIN items it          ON it.tenant_id = c.tenant_id AND it.id = ci.item_id
JOIN roots r           ON r.covered_item = it.id
JOIN items root        ON root.tenant_id = c.tenant_id AND root.id = r.root_item_id
LEFT JOIN installations n ON n.tenant_id = c.tenant_id AND n.item_id = it.id
                         AND n.closed_event_id IS NULL
LEFT JOIN item_slots s    ON s.tenant_id = c.tenant_id AND s.id = n.slot_id
LEFT JOIN items parent    ON parent.tenant_id = c.tenant_id AND parent.id = n.parent_item_id
LEFT JOIN links a  ON a.tenant_id = c.tenant_id AND a.from_item_id = r.root_item_id
                  AND a.type = 'attached_to' AND a.closed_event_id IS NULL
LEFT JOIN items host ON host.tenant_id = c.tenant_id AND host.id = a.to_item_id
WHERE c.tenant_id = :tenant_id
  AND c.ends_precision <> 'unknown'
  AND c.ends_on <= :window_end AND c.ends_on_latest >= :today;
```

It returns one row per drive: "Bay 3 of nas01, ends 20/05/2027, calculated", and for
VEGA "Bay 2 of the four-bay enclosure attached to VEGA". `system` is the root of the
drive's tree however deep the drive is, so a drive in a motherboard's M.2 slot inside
ATLAS is reported under ATLAS and not only under the board. `chain` is every item from
the drive up to the root, for an alert that names each level. The visibility rule
applies to every record a row names, not only to the drive. Replacing the drive in bay 3
closes one installation and opens another, and touches one drive's coverage. The other
three rows are not read or written.

### The new PC: planned, then building, with reserved parts, hidden until visible early

| Table | Row |
| --- | --- |
| `items` | the build: `form = 'assembly'`, `stage = 'planned'`, `name` null until it is named, `visible_early = false` |
| `ownerships` | the administrator's person |
| `assignments` | `kind = 'primary'`, `person_id` → Alex. Two rows of `kind = 'secondary'`: Sam and Jordan. |
| `support_periods` | one open row |
| `items` | the motherboard: `form = 'part'`, `stage = 'in_hand'` |
| `acquisitions`, lines, line items | purchase, 15/08/2026, one `item` line of `44900`, the motherboard's share `44900` |
| `placements` | the motherboard, in the spares box |
| `links` | `type = 'reserved_for'`, `from` the motherboard, `to` the build |
| `events` | later: `stage_changed` on the build, `from_stage = 'planned'`, `to_stage = 'building'`. `ck_items_building_is_for_assemblies` allows it because the item is an assembly. |

**The reads.**

- **It exists before it is built.** The build is an ordinary `items` row with nothing
  installed in it.
- **The motherboard is not a free spare.** The spares list is items in hand with no
  open installation and no open `reserved_for` link, so the board is not on it.
- **Spent so far: AUD 449.00.** The cost walk over the build's tree (empty) and over
  the items with an open `reserved_for` link to it (the board).
- **Hidden.** The visibility rule hides an item from users while its stage is before
  `in_service` and `visible_early` is false, whoever its assignee is. Alex is the
  primary assignee and still does not see it. Setting `visible_early` shows it to her,
  Sam and Jordan, without costs.
- **Everything about people is recorded:** owner, primary assignee, secondary users
  and support are four separate sets of rows.

Parts bought later arrive through the same acquisition rows and are reserved the same
way. Installing one closes its reservation in the same transaction. Completing the build
installs whatever is still only reserved, dated the build date, and leaves earlier
installations' dates alone (Q6).

### The network spreadsheet: 10 tracked rows, 10 skipped, and an untracked amount

The sheet has 20 rows worth AUD 5,615.00. Its own total says 4,415.00, because the
1,200.00 switch sits outside the SUM range. The brief gives the subtotals: nine
devices at 3,860.00 including that switch, a DAC cable at 35.00, nine rows of
passive parts at 820.00, and cable runs at 900.00. The per-device prices and two of
the three order dates below are illustrative.

**The draft.** Converted to the Serialbox CSV format and imported, the sheet becomes
one `changesets` row: `status = 'draft'`, `source = 'import'`. Its `manifest` holds:

- `operations`: ten `create_item` operations, the acquisitions that group them, a
  coverage for each device, the installation of the cable, and its link;
- `skipped`: ten entries, one per row not carried over, each with its label, amount
  and reason. Nine are the passive parts (820.00 together) and one is the cable runs
  (900.00): 1,720.00 in all.

No live table has a row for any of it. The review screen shows ten records to create
and ten rows skipped, so nothing disappears without a decision.

**After confirm.**

| Table | Rows |
| --- | --- |
| `items` | Nine devices in the Infrastructure section: a gateway (620.00), a 24-port PoE switch (1,200.00), a small switch (180.00) and six access points (310.00 each). One part: the DAC cable (35.00). |
| `assignments` | each device: `kind = 'primary'`, `place_id` → Home |
| `acquisitions` | three, grouping rows bought together, each from Example Networks with `seller_type = 'business'`. The brief's order of 12/03/2024 is one of them. |
| `acquisition_lines` for 12/03/2024 | three `item` lines: 310.00, 310.00 (two access points) and 35.00 (the cable). One `untracked` line: 40.00, "Keystone blanks". |
| `acquisition_line_items` | one row per item, each with its line's amount as its share |
| `coverages`, `coverage_items` | one manufacturer warranty per device: 12 months from its purchase, `end_basis = 'calculated'` |
| `item_slots` | the gateway and the switch each get their product's SFP+ ports |
| `installations` | the cable in the gateway's "SFP+ 1" |
| `links` | `type = 'connected_to'`, `from` the cable, `to` the switch, `to_slot_id` → the switch's "SFP+ 1" |
| `external_references` | one per item and per acquisition, as the converted sheet gave them: `source = 'sheet'`, `external_id = 'row/2'` and so on, `matched_by = 'import'` |
| `audit_log` | one row per row above, `source = 'import'`, `changeset_id` → the changeset |

**The reads.**

- **Ten tracked rows:** ten `items` rows in Infrastructure, with their acquisitions and
  coverage.
- **Ten skipped rows:** still listed in the confirmed changeset's `manifest`.
- **Importing the sheet again creates nothing.** Each row's pair is found, so each is
  an update or a skip.
- **The untracked amount:** the order of 12/03/2024 adds up to its receipt:
  310.00 + 310.00 + 35.00 + 40.00 = 695.00. The 40.00 created no item.
- **A total that says what it left out.** Inventory spending over the three orders is
  3,895.00 (3,860.00 of devices and the 35.00 cable), with "untracked: 40.00" named
  beside it. The remaining 1,680.00 of skipped rows was never entered as an
  acquisition, and the changeset says so. This is the opposite of a SUM range that
  silently skipped a row (rule 9).
- **Both ports are used.** "SFP+ 1" on the gateway has an open installation. "SFP+ 1"
  on the switch is the `to_slot_id` of an open link. The free-slot query returns
  "SFP+ 2" on each. The cable has one installation.
- **Coverage shows its basis.** Each device's warranty reads "12 months from purchase,
  calculated", and has expired. The retailer and seller type are on each acquisition
  for when statutory rights arrive.

Two parts of this example are M2's and are named here so the trace is honest: the
Infrastructure section is a `sections` row M2 adds, and each device's MAC address is
an item-level field value in M2's `item_field_values`
([Later milestones](#later-milestones)). Nothing above changes shape when they land.

## Later milestones

Sketched only far enough to show that each is additive: new tables, new nullable
columns, new rows, or a wider vocabulary check. None changes the meaning of a column
above, and none moves existing data.

### M2: Infrastructure and custom fields

- **The Infrastructure section** is a row of `sections` with `system_features = false`
  and `default_primary_assignee = 'place'`, plus its categories. Sections beyond the
  two defaults are more rows. What a section's feature set switches on is read from
  the row, so a new section needs no schema.
- **Asset tags in Infrastructure** are the owner's default of 2026-11-30: on for
  Network and off for everything else. M2 seeds the section's row with
  `asset_tags_in_use` false and its Network category with true, and leaves the other
  categories null ([Which kinds use tags](#which-kinds-use-tags)). An item with no
  category, and a category added later, then follow the section.
- **Field groups.** New table `field_groups` (tenant-owned: name, description). New
  nullable `fields.field_group_id`. New table `field_group_attachments`: a group
  attached to exactly one of a section, a category or a product, in the same
  one-of-several shape as `external_references`. A model can then carry several
  groups, and there are no combination fieldsets.
- **Per-unit values.** New table `item_field_values`, the twin of
  `product_field_values`. `field_target` gains `item`.
- **More types.** `field_data_type` gains `long_text`, `multi_select`, `url`, `mac`,
  `ip` and `secret`.
- **Secret fields.** `item_field_values` gets a `value_ciphertext` column, used only
  when the field's type is `secret`, encrypted with an instance key as
  `notification_targets.url_ciphertext` is. A secret value is never in an ordinary
  export, never in `audit_log.before` or `after`, and needs the sensitive scope.
- **Redistribution (#16): splitting a kit into tracked units, and putting a known
  amount on a factory part that is harvested and tracked on its own.** The owner moved
  both out of M1 on 2026-11-21, and M2 designs them. The direction to start from is the
  design review's flat allocation plans (on PR #6, its alternative A): one current
  plan for each paid share, whose cells each point at that share and never at another
  cell, replaced whole when a split or an allocation changes it, with nothing
  subtracted on read. What it adds here is new tables beside `acquisition_line_items`,
  the *split from* value of `lineage_type`, a `split` event type and a `split`
  disposition. No column of revision 001 changes meaning.
- **Network fields and physical links** are a field group and the link types that
  already exist (`uplinks_to`, `powered_by`). "Mounted in a rack at a U position" is a
  placement with a position.

### M3: household users

- `membership.role` already has `user`. A nullable `membership.read_all` adds the
  optional read-only access to everything. Turning a household user's sign-in off is a
  nullable `principal.disabled_at`.
- `people.membership_id` already links a person to a sign-in. `items.visible_early`,
  `assignments`, `ownerships` and `attachments.kind` are what the visibility rule
  needs for the user role.
- `cases.reported_by_person_id` is already there for "report a problem".
- Per-user digests: a nullable `notification_targets.person_id`.
- Passkeys: a new instance-scoped table beside `credential`.
- Per-user MCP grants live in `mcp_oauth_state`, whose grant entries already name a
  principal.

### M4: observations

- **Telemetry snapshots.** New table `observations`: an item, a source, when it was
  observed, a `usage_metric`, a value and a unit. A drive's written data is compared
  with `coverage_usage_limits` by metric. No row means nothing was observed, which is
  not a healthy reading (rule 6).
- **Reconciliation** (serials a host actually sees) produces suggestions, never writes:
  a new table of reconciliation runs and their proposed changes, each of which becomes
  an ordinary operation or a draft changeset when accepted.
- **RMM and controller imports** need nothing new: an endpoint maps to an item through
  `external_references`, and a matched serial or MAC is saved with `matched_by`.

### Later

- **Statutory rights:** a new `coverage_type` value and a regional rule set in
  `tenant_settings`. The seller and `seller_type` it reads are on every acquisition
  from M1.
- **Net outlay, refunds and trade credits:** a transactions table beside `case_costs`
  and `disposals`, which already hold their amounts.
- **Setups, planned build lines, age policies, an iCal feed, depreciation:** each a new
  table or a read, with no change here.
- **More tenants:** the two additive steps in
  [Tenancy and sign-in](#tenancy-and-sign-in), and nothing else. Row-level security
  would be added on top of the tenant keys that are already there.

## What M1's tables leave out

Each is absent on purpose:

| Not here | Why |
| --- | --- |
| A systems table | Rule 13. A system is an item. |
| `is_draft` anywhere, and a `voided` flag on history | A flag every query must remember ([Changesets](#changesets), [Corrections](#corrections-rule-4)). |
| A stored tree: closure table or path | A second copy of containment ([The loop check](#the-loop-check)). |
| Stored totals, a stored system specification, stored attention results | Derived on read, with their basis (rule 9). |
| A header total on acquisitions, and a quantity on lines | Each would be a second copy of what the lines and their rows already say. |
| Triggers, stored functions, native enums, row-level security | Nothing clever in the data layer. Row-level security waits for a second tenant, as the brief says. |
| Stock, consumables, cabling, software entitlements, setups | Out of scope or deferred in the brief. |
| Splitting a kit, and a share that is a part of another share | The owner's decision: moved to M2 as issue #16 ([What moved to M2](#what-moved-to-m2)). A kit is one item, and a harvested factory part's cost is unknown. |
| A definition of historical spending | The owner's decision: not specified here ([Lineage and cost](#expansions-shared-equipment-and-builds)). It comes after M1, as issue #11. |
| A lending feature, or a loans table | The owner's decision (Q5): never. To lend something, record the borrower as a person and assign the item to them, with a note. |
| A "kind changed" event | The owner's decision (Q17): nothing that happens changes a form. One recorded wrongly is corrected on the same record, as a correction ([A form never changes](#a-form-never-changes)). |
| A stored second cost figure, and an "as connected" total | Derived on read (rule 9), and the second figure is never a total of the system ([Expansions, shared equipment and builds](#expansions-shared-equipment-and-builds)). |
| Age policies, planned build lines | Not in M1's scope list. Each is an added table later. |
| An external reference on coverage (a link to a subscription tracker) | Rule 14 names five kinds of record. Adding a sixth target column later is additive. |
| Item-level custom field values, field groups, telemetry | M2 and M4, above. |

## Questions for the owner

Each is a place where this document disagrees with the brief, found the brief saying
two things, or had to choose where the brief is silent and the owner may want
otherwise. None is designed around: the schema follows the brief's own wording where it
has one, until the owner says otherwise. Numbers are stable, so an answered question
keeps its number. Twenty-nine of the thirty are answered: fourteen on 2026-11-21,
ten on 2026-11-30 for #38, and five on 2026-12-02 for #58.

### Open

**Q1a. What source does scheduled work write as?** The part of Q1 the owner did not
rule on. Scheduled work that writes a tenant-owned record (a collector opening a draft
in M4) has no principal and fits none of rule 17's sources exactly. This document
records it as `import` with a null principal. It is M4's to settle, since M4 builds
the first such writer. `host`, the fifth source (Q28), is a command a person runs on
the host, and is not scheduled work's.

### Answered by the owner, 2026-11-21

**Q1. Rule 17's "one audit log". The proposal is accepted.** `audit_log` is
tenant-owned, so a write to an instance-scoped table has no tenant to carry.
**Decision:** writes to tenant-owned records are in `audit_log`, and writes to sign-in
tables and instance settings are in the security-event log. *In the schema:* as it
was. *In `AGENTS.md`:* rule 17 is edited in the same PR as this document, with the
owner's approval, to say that the split is permanent and to name the seed rows
revision 001 adds. The exceptions are set out beside the audit log: the ones the rule
declares, and three for writes that only M1 adds, each declared by the PR that adds the
write. Q1a is the part left open.

**Q2. Which scope are locale, time zone and reference currency? Tenant.** The brief
placed them in two scopes. **Decision:** they are tenant settings, as the schema has
them, and the interface language stays instance-scoped, because the sign-in page is
shown before any tenant is known. *In the brief:* the line in *Architecture carried
over* that listed them as instance settings is edited in the same PR as this document.

**Q3. Should a part be reserved for at most one build at a time? Yes.** The brief
named *attached to* as the one link limited to a single open row. A part reserved for
two builds would be in both builds' "spent so far". **Decision:** a part is reserved
for at most one build at a time. *In the schema:* `uq_links_one_open_reservation`. *In
the brief:* the two sentences that called *attached to* the only exception are edited
in the same PR.

**Q4. Does a loose part need a primary assignee? No.** **Decision:** the schema
stands. "Exactly one primary assignee" is required of devices and assemblies. An
installed item has none of its own. A loose part may have one and need not.

**Q5. Which milestone is lending in? None.** "Lend" and "return" were in the brief's
common actions, and no milestone's scope listed them. **Decision:** there is no lending
system and no loans table, in M1 or later. To lend something to someone, record them
as a person and assign the item to them, with a note. *In the schema:* nothing is
added. The note goes on the `assignment_changed` event. *In the brief:* three lines
that named lending as a feature are edited in the same PR.

**Q6. "Installation dates become the build date." The first reading.** **Decision:**
completing a build installs the parts that are still only reserved, dated the build
date. An installation already recorded keeps its date.

**Q7. A confirmed item that never existed. Retired, with a correction.** **Decision:**
that is enough. There is no `recorded_in_error` disposition.

**Q8. Is a harvest an acquisition or a movement? The schema's three cases.**
**Decision:** they match what the owner means
([Shares and harvests](#shares-and-harvests)), with two scenarios: a
working part pulled from a device with no known purchase date or price has an unknown
cost, and RAM pulled from a bought system for another build has no definite cost
while the system's price is known. **Revised on 2026-11-21:** in the second case the
schema as first answered let the owner allocate part of the device's cost to the part,
or leave it unknown. In M1 it is always unknown, and the device keeps its whole cost,
marked. Allocating a known amount is M2's (#16). The three cases themselves stand.

**Q9. What is in inventory spending, and may a receipt have shipping and discount
lines? The document's way.** **Decision:** every receipt line keeps its kind (`item`,
`coverage`, `shipping`, `discount`, `untracked`), and inventory spending sums `item`
lines only, with the other kinds reported beside it by name. The owner's reason: when
an item goes back for a refund, the amount that matters is what that item cost. So an
order discount lowers what was paid and lowers no item's cost.

**Q10. A split kit is "retired". As the brief says.** **Decision:** a split kit is
`retired` with disposition `split`. Splitting moved to M2 on 2026-11-21 (#16), and the
`split` disposition arrives with it: revision 001's vocabulary does not have it.

**Q11. "Without a schema change." The as-built design is acceptable.** *Tenancy
readiness* says a membership table lets a technician later belong to several tenants
"without a schema change". **Decision:** one membership per principal now, held by a
unique constraint, with credentials naming a principal, as the starter template built
it. A second membership will take the two additive steps written down in
[Tenancy and sign-in](#tenancy-and-sign-in). Sessions and tokens are not pointed at a
membership now. *In the brief:* the sentence is edited in the same PR to say two
additive steps.

**Q12. Which milestone does historical spending belong to? After M1.** The brief's
*Cost* section calls it "the second measure" and no milestone's scope names it.
**Decision:** it comes after M1, as an issue of its own, #11. This document does not
define the calculation. It says what the tables store for it and what a definition
has to get right ([Lineage and cost](#expansions-shared-equipment-and-builds)).

**Q13. Is a stage ever implied by where a part is? No.** The brief's stage table
defines *in service* as "installed or in use" and *in hand* as "spares, or parts
waiting for a build". **Decision:** the schema's way. No operation changes a lifecycle
stage by itself. `remove`, `replace` and `harvest` take an optional new stage, the
interface proposes the obvious one, and nothing applies it silently
([Moves are single transactions](#moves-are-single-transactions-rule-2)). So a part
can be `in_service` and on a shelf until someone says otherwise.

**Q14. How is "what a harvested part came out of" stored? As a lineage kind.** For a
harvested part it was only a closed installation, which is history and marks nothing.
**Decision:** *harvested from* is a lineage kind, beside *replacement for*. *In the
schema:* the `lineage_type` vocabulary. *In the brief:* the line that named two
lineage kinds is edited in the same PR. **Revised on 2026-11-21:** the answer had a
second half, that a correction to a replacement's predecessor moves the shares that
depend on it to the new origin's line and sets them to unknown. That procedure existed
because shares were carved out of other shares. Revision 001 has no such shares
([What moved to M2](#what-moved-to-m2)), so there is nothing to move, and the
procedure is gone. The first half stands: the lineage row is what marks a device's
cost as including a removed part.

### Answered by the owner, 2026-11-30 (#38)

The owner made an accessory and an expansion forms of their own, and a smartphone a
role, on 2026-11-29. #38 asked five questions about what follows, and two more came out
of the answers. Each answer is recorded on the issue. Here is where each one is in
this document.

**Q15. Can an accessory itself be installed in something? No.** **Decision:** an
accessory is never installed in anything. It is only ever *used with* a system.
Something that goes inside a machine is a part. *In the schema:*
`ck_installations_only_a_part_is_installed`, and `ck_links_ends_by_type` for the link
([What may go in what](#what-may-go-in-what)). The owner added on 2026-11-30, on PR
#40: an accessory is an end of a *used with* link and of no other link, and what it is
plugged into is not recorded. A USB switch is one more accessory beside the keyboard
and the mouse. *In the brief:* the example of a keyboard connected to a USB switch is
replaced in the same PR.

**Q16. Which kinds get an asset tag? A setting for each kind.** **Decision:** a tag is
always optional and always unique across everything that can carry one. Nothing treats
a missing tag as a problem, and a record without one can always be edited. Whether a
kind uses tags is a setting: on for systems (devices and assemblies, smartphones and
tablets included, on one sequence), off for parts, accessories and expansions, and in
Infrastructure on for Network and off for everything else. Switching tags on later
fills nothing in. *In the schema:* four columns on `tenant_settings`,
`sections.asset_tags_in_use` and `categories.asset_tags_in_use`
([Which kinds use tags](#which-kinds-use-tags)). *In the
brief:* this replaces "Infrastructure items get a tag by default", edited in the same
PR.

**Q17. Is a form ever changed? Never as something that happened. A wrong one is
corrected in place.** **Decision:** a record never changes kind: there is no "kind
changed" event, and a form is set when the item is created. A form recorded wrongly is
fixed by a recorded correction on the same record, which keeps its id, its asset tag,
its acquisition, its coverage and its history. The correction is refused while
anything depends on the old form, and the administrator clears that first. **Revised
on 2026-11-30:** the first answer was to remove the mistaken record and create it
again. The implementer seat's check of PR #40 found that a removal had nowhere to name
its replacement, would bring the record back on a re-import of an older archive, and
filed true history as mistaken, and the owner withdrew it. *In the schema:*
[A form never changes](#a-form-never-changes). The keys that repeat a form follow a
correction, and `fk_corrections_item_id_items` is as revision 001 made it.

**Q22. Where is the Infrastructure default held? On the section.** **Decision:** the
tag default is held for each section, between the category's and the form's, so an
item with no category and a category added later follow their section. *In the
schema:* `sections.asset_tags_in_use`.

**Q23. Is "a role belongs to a system" a key or a service check? A key.**
**Decision:** it is held the way the installation and link rules are. *In the schema:*
`role_periods.item_form`, `fk_role_periods_item_id_items` and
`ck_role_periods_role_is_for_a_system`.

**Q24. Does an accessory or an expansion need a primary assignee? No.** **Decision:**
neither needs one. A detached expansion or an accessory linked to nothing is then not
visible to a user who neither owns the item, is assigned it, reaches it through a
system they can see, nor has read-all access, and that is accepted. Ownership and
read-all access are unchanged by the decision (#41). *In the
schema:* S11, and [Ownership, assignment, support and roles](#ownership-assignment-support-and-roles).

**Q18. Is an assembly ever installed in anything, and can a device be installed in a
device? No to both.** **Decision:** a device is a root, and so is an assembly. A blade
chassis is the device, and its blades are parts in its slots with their own parts under
them. *In the schema:* `ck_installations_only_a_part_is_installed`.

**Q19. Should there be a cost figure that includes accessories? One second figure.**
**Decision:** the system's own hardware cost is the canonical figure and the most
prominent. Under it is one second figure: the system with its attached expansions and
its accessories, labelled as that. It is never the system's cost and never summed
across systems, and it shows what it is made of. *In the schema:*
[Expansions, shared equipment and builds](#expansions-shared-equipment-and-builds),
where it replaces "as connected". *In `AGENTS.md` and the brief:* rule 8 gains a clause
for it, in the same PR.

**Q20. What does switching tags off for a kind do? It makes the tag read-only.**
**Decision:** no writer can set a tag on a kind whose tags are off, the importer
included. A tag already recorded stays: returned, searched, resolved, exported, and
still holding its number. An item with no tag shows no tag field on such a kind,
MCP's `get_meta` says which kinds use tags, and auto-increment allocates none. Nothing
recorded is hidden. *In the schema:* [Which kinds use tags](#which-kinds-use-tags), as
a rule about one write that M1 builds.

**Q21. What does an import do with a tagged row of a kind whose tags are off? It
refuses the row.** **Decision:** an import holds the same rule as every other writer.
The row is refused in the preview, naming the field and the rule, and the
administrator switches tags on for that kind and runs the import again. The brief's
"imported tags are kept exactly as they are" still holds for every kind whose tags are
on. *In the schema:* the same section, beside the refusal.

### Answered by the owner, 2026-12-02 (#58)

The owner decided on 2026-12-01 that an installation's reference currency is one
somebody chose, never a default, and that it is chosen on the setup screen, at claim.
A database that already holds a currency is left alone, and changing the currency
later is a later issue. #58 asked five questions about what follows. Each answer is
recorded on the issue. Here is where each one is in this document.

**Q25. How is "unknown until the claim" stored? As a null.** **Decision:**
`tenant_settings.reference_currency` is nullable, the seeded row holds none, and the
first claim fills it. *In the schema:* the column, and invariant S17, which no
constraint can hold because it spans two tables. *Rejected: no settings row until the
claim.* The column would stay `NOT NULL`, but "one row per tenant, created with the
tenant" and the seed rows would both change, and every reader would have a missing
row to handle where it now has a null.

**Q26. Is revision 001 edited in place? Yes.** **Decision:** revision 001 creates the
column nullable and seeds no currency, and revision 003 only drops the `NOT NULL` on a
database an earlier 001 built. No revision rewrites a stored currency. *In the
schema:* [What revision 003 changes](#what-revision-003-changes). *Rejected: a
revision that clears the currency of an unclaimed tenant.* It would rewrite a stored
currency, and a migration that changes existing records is a write with no audit row.

**Q27. Where is the claim's currency write recorded? In `audit_log`.** Rule 17 said
two things: a tenant-owned record is in `audit_log`, and "claims" are in the
security-event log. **Decision:** the claim itself stays a security event, and the
currency it writes is an `audit_log` row, an `update` of the tenant's settings row.
This is the first write to `audit_log`. *In the schema:*
[`tenant_settings`](#tenant_settings) and [The audit log](#the-audit-log-rule-17).
*Rejected: the code on the claim's security event.* That log is pruned, so who chose
the currency would be lost.

**Q28. What does the recovery command do when it claims? It takes the currency, and
writes as `host`.** **Decision:** `recovery reset-password` takes
`--reference-currency`, required exactly when it claims an unclaimed instance, and its
audit row carries a fifth source, `host`, with no principal. A changeset's source
stays one of four. *In the schema:* `audit_source`, `ck_audit_log_source` and
`ck_audit_log_host_has_no_principal`. *In the brief and in `AGENTS.md`:* the line in
*Architecture carried over* and rule 17 each named four sources, and are edited in the
same PR as this section.

**Q29. What does the form offer, and what does the service accept? The browser's list,
and the three-letter shape.** **Decision:** the setup form picks from the browser's own
list of currencies and starts empty, with no suggestion from the locale. The service
trims, accepts three of the letters A to Z in either case and stores them upper-cased,
for every writer. *In the schema:*
[`tenant_settings`](#tenant_settings), as a rule about one write.

Settled with those, with no objection from the owner: only a first claim asks and
writes; a first claim's choice replaces a currency an earlier revision 001 seeded on a
database nobody has claimed, and a claimed database is never asked; the OIDC choice
rides on `oidc_login`; and no read of the stored currency is added by #58.

## Appendix A: vocabularies

Every vocabulary, as a literal list. Each column in "Used by" has a check constraint
named `ck_<table>_<column>` that allows exactly these values. There are
50.

| Vocabulary | Values | Used by |
| --- | --- | --- |
| `membership_role` | `administrator`, `user` | `membership.role` |
| `token_scope` | `read`, `write`, `admin`, `sensitive` | `personal_access_token.scopes` (each identifier in the list) |
| `auth_mode` | `local`, `oidc` | `session.auth_mode` |
| `credential_algorithm` | `argon2id` | `credential.algorithm` |
| `date_precision` | `exact`, `approximate`, `unknown` | `products.end_of_life_precision`, `items.original_purchase_precision`, `items.manufactured_precision`, `events.occurred_precision`, `acquisitions.acquired_precision`, `coverages.starts_precision`, `coverages.ends_precision`, `cases.first_symptoms_precision`, `cases.resolved_precision`, `case_entries.occurred_precision`, `case_costs.incurred_precision` |
| `date_style` | `locale`, `short`, `medium`, `long`, `full` | `instance_settings.date_style` |
| `hour_cycle` | `locale`, `h12`, `h23` | `instance_settings.hour_cycle` |
| `digest_frequency` | `off`, `daily`, `weekly` | `tenant_settings.digest_frequency` |
| `backup_frequency` | `off`, `daily`, `weekly` | `instance_settings.backup_frequency` |
| `backup_status` | `running`, `succeeded`, `failed` | `backup_runs.status` |
| `place_kind` | `site`, `room`, `rack`, `shelf`, `box`, `other` | `places.kind` |
| `assignee_kind` | `person`, `place` | `sections.default_primary_assignee` |
| `field_target` | `product` | `fields.target` |
| `field_data_type` | `text`, `number`, `yes_no`, `date`, `select` | `fields.data_type`, `product_field_values.data_type` |
| `item_form` | `device`, `assembly`, `part`, `accessory`, `expansion` | `items.form` |
| `item_stage` | `planned`, `ordered`, `in_transit`, `in_hand`, `building`, `in_service`, `retired`, `disposed` | `items.stage`, `events.from_stage`, `events.to_stage` |
| `item_condition` | `working`, `degraded`, `failed`, `unknown` | `items.condition`, `events.from_condition`, `events.to_condition` |
| `item_disposition` | `sold`, `given_away`, `recycled`, `lost`, `returned_in_claim` | `items.disposition`, `events.to_disposition` |
| `system_role` | `desktop`, `laptop`, `server`, `headless_host`, `handheld`, `tablet`, `smartphone` | `role_periods.role` |
| `asset_tag_state` | `reserved`, `assigned`, `retired` | `asset_tags.state` |
| `asset_tag_origin` | `auto`, `explicit` | `asset_tags.origin` |
| `event_type` | `installed`, `removed`, `moved`, `linked`, `unlinked`, `placed`, `ownership_changed`, `assignment_changed`, `support_started`, `support_ended`, `role_changed`, `stage_changed`, `condition_changed`, `section_changed`, `verified`, `rebuilt`, `note` | `events.type` |
| `link_type` | `used_with`, `attached_to`, `connected_to`, `uplinks_to`, `powered_by`, `reserved_for` | `links.type` |
| `lineage_type` | `replacement_for`, `harvested_from` | `lineage.type` |
| `assignment_kind` | `primary`, `secondary` | `assignments.kind` |
| `acquisition_kind` | `purchase`, `gift`, `trade`, `warranty_replacement`, `harvest` | `acquisitions.kind` |
| `acquisition_condition` | `new`, `used`, `refurbished`, `unknown` | `acquisitions.condition` |
| `seller_type` | `business`, `private`, `unknown` | `acquisitions.seller_type` |
| `acquisition_line_kind` | `item`, `coverage`, `shipping`, `discount`, `untracked` | `acquisition_lines.kind` |
| `coverage_type` | `manufacturer_warranty`, `extended_warranty`, `marketplace_protection` | `coverage_templates.type`, `coverages.type` |
| `coverage_end_basis` | `recorded`, `calculated`, `provider_confirmed` | `coverages.end_basis` |
| `usage_metric` | `data_written`, `power_on_hours`, `page_count`, `distance` | `coverage_usage_limits.metric` |
| `case_kind` | `failure`, `maintenance` | `cases.kind` |
| `case_status` | `open`, `resolved` | `cases.status` |
| `claim_status` | `open`, `waiting_on_supplier`, `resolved` | `claims.status` |
| `claim_outcome` | `replaced`, `repaired`, `refunded`, `rejected`, `withdrawn` | `claims.outcome` |
| `case_entry_kind` | `note`, `action`, `diagnostic`, `correspondence` | `case_entries.kind` |
| `correction_kind` | `amended`, `removed` | `corrections.kind` |
| `changeset_status` | `draft`, `confirmed` | `changesets.status` |
| `write_source` | `ui`, `api`, `mcp`, `import` | `changesets.source` |
| `audit_source` | `ui`, `api`, `mcp`, `import`, `host` | `audit_log.source` |
| `audit_action` | `create`, `update`, `delete`, `confirm`, `discard` | `audit_log.action` |
| `credential_kind` | `session`, `pat`, `mcp` | `audit_log.credential_kind` |
| `principal_kind` | `anon`, `session`, `internal`, `pat:read`, `pat:write`, `mcp:read`, `mcp:write` | `security_event.principal_kind` |
| `external_reference_match` | `import`, `serial`, `mac`, `manual` | `external_references.matched_by` |
| `attachment_kind` | `photo`, `manual`, `evidence`, `other` | `attachments.kind` |
| `attachment_storage` | `stored`, `linked` | `attachments.storage` |
| `alert_rule` | `failed_without_case`, `case_unresolved`, `claim_follow_up_due`, `coverage_ending`, `data_debt`, `backup_failed`, `backup_overdue`, `changeset_pending` | `alert_states.rule` |
| `alert_subject` | `item`, `case`, `claim`, `coverage`, `changeset` | `alert_states.subject_type` |
| `delivery_outcome` | `sent`, `failed` | `alert_deliveries.outcome` |

Two more checks hold a column to a list of table names:

- `ck_audit_log_entity_type`, the audited tables (42): `membership`, `tenant_settings`, `people`, `places`, `sections`, `categories`, `parties`, `products`, `product_slots`, `fields`, `product_field_values`, `items`, `item_slots`, `asset_tags`, `events`, `corrections`, `installations`, `placements`, `links`, `lineage`, `ownerships`, `assignments`, `support_periods`, `role_periods`, `disposals`, `acquisitions`, `acquisition_lines`, `acquisition_line_items`, `coverage_templates`, `coverages`, `coverage_items`, `coverage_usage_limits`, `cases`, `claims`, `case_entries`, `case_costs`, `changesets`, `external_references`, `attachments`, `attachment_links`, `notification_targets`, `alert_states`.
- `ck_corrections_entity_type`, the correctable tables: `items`, `item_slots`, `asset_tags`, `events`, `installations`, `placements`, `links`, `lineage`, `ownerships`, `assignments`, `support_periods`, `role_periods`, `disposals`, `acquisitions`, `acquisition_lines`, `acquisition_line_items`, `coverages`, `coverage_items`, `coverage_usage_limits`, `cases`, `claims`, `case_entries`, `case_costs`, `external_references`, `people`, `places`, `parties`, `products`, `categories`, `product_slots`.

Open vocabularies, with a format check and no value list: `security_event.event_type`.

Five columns hold a form and are not in the table above: `installations.item_form` and
`parent_form`, `links.from_form` and `to_form`, and `role_periods.item_form`. Each repeats `items.form` as the
third column of a key, so the key holds it to one of the five values, and it has no
vocabulary check of its own.

## Appendix B: table lists and foreign keys

The literal lists revision 001's tests compare the database with, in both directions:
anything extra fails as well as anything missing.

### Tables

**Tenant-owned (45).** Each has `tenant_id uuid NOT NULL`:

`membership`, `tenant_settings`, `people`, `places`, `sections`, `categories`, `parties`, `products`, `product_slots`, `fields`, `product_field_values`, `items`, `item_slots`, `asset_tags`, `events`, `corrections`, `installations`, `placements`, `links`, `lineage`, `ownerships`, `assignments`, `support_periods`, `role_periods`, `disposals`, `acquisitions`, `acquisition_lines`, `acquisition_line_items`, `coverage_templates`, `coverages`, `coverage_items`, `coverage_usage_limits`, `cases`, `claims`, `case_entries`, `case_costs`, `changesets`, `changeset_files`, `external_references`, `attachments`, `attachment_links`, `notification_targets`, `alert_states`, `alert_deliveries`, `audit_log`.

**Instance-scoped (10).** None has a tenant key, except
`security_event`, whose `tenant_id` is nullable:

`tenant`, `principal`, `credential`, `session`, `personal_access_token`, `oidc_login`, `mcp_oauth_state`, `security_event`, `instance_settings`, `backup_runs`.

Alembic's own `alembic_version` table is the only other table. Ten of these are the
starter template's: `tenant`, `principal`, `membership`, `credential`, `session`,
`personal_access_token`, `oidc_login`, `mcp_oauth_state`, `security_event` (built as
`audit_event`) and `instance_settings`.

**Checked against the brief's list.** *Tenancy readiness* names the tenant-owned
records as "items, products, places, people, acquisitions, coverage, cases, events,
sections, field groups, external references, attachments, notification targets and the
audit log". Each is in the list above: `items`, `products`, `places`, `people`,
`acquisitions`, `coverages`, `cases`, `events`, `sections`, `external_references`,
`attachments`, `notification_targets`, `audit_log`, and `fields` for field groups,
which M2 adds as `field_groups`. The other tenant-owned tables are the records that
hang off those. The only tables without a tenant key are the instance-scoped ones,
and each of those is about the instance or about signing in.

### Foreign keys between tenant-owned tables

All 100. Every one starts with the tenant key on both sides. Revision 002 gave five of
them the item's form as a third column.

| Table | Columns | References | Columns |
| --- | --- | --- | --- |
| `people` | `tenant_id`, `membership_id` | `membership` | `tenant_id`, `id` |
| `places` | `tenant_id`, `parent_id` | `places` | `tenant_id`, `id` |
| `categories` | `tenant_id`, `section_id` | `sections` | `tenant_id`, `id` |
| `products` | `tenant_id`, `manufacturer_party_id` | `parties` | `tenant_id`, `id` |
| `products` | `tenant_id`, `default_category_id` | `categories` | `tenant_id`, `id` |
| `product_slots` | `tenant_id`, `product_id` | `products` | `tenant_id`, `id` |
| `product_field_values` | `tenant_id`, `product_id` | `products` | `tenant_id`, `id` |
| `product_field_values` | `tenant_id`, `field_id`, `data_type` | `fields` | `tenant_id`, `id`, `data_type` |
| `items` | `tenant_id`, `section_id` | `sections` | `tenant_id`, `id` |
| `items` | `tenant_id`, `product_id` | `products` | `tenant_id`, `id` |
| `items` | `tenant_id`, `section_id`, `category_id` | `categories` | `tenant_id`, `section_id`, `id` |
| `item_slots` | `tenant_id`, `item_id` | `items` | `tenant_id`, `id` |
| `item_slots` | `tenant_id`, `product_slot_id` | `product_slots` | `tenant_id`, `id` |
| `asset_tags` | `tenant_id`, `item_id` | `items` | `tenant_id`, `id` |
| `asset_tags` | `tenant_id`, `changeset_id` | `changesets` | `tenant_id`, `id` |
| `events` | `tenant_id`, `item_id` | `items` | `tenant_id`, `id` |
| `events` | `tenant_id`, `system_item_id` | `items` | `tenant_id`, `id` |
| `events` | `tenant_id`, `from_section_id` | `sections` | `tenant_id`, `id` |
| `events` | `tenant_id`, `to_section_id` | `sections` | `tenant_id`, `id` |
| `corrections` | `tenant_id`, `item_id` | `items` | `tenant_id`, `id` |
| `installations` | `tenant_id`, `item_id`, `item_form` | `items` | `tenant_id`, `id`, `form` |
| `installations` | `tenant_id`, `parent_item_id`, `parent_form` | `items` | `tenant_id`, `id`, `form` |
| `installations` | `tenant_id`, `parent_item_id`, `slot_id` | `item_slots` | `tenant_id`, `item_id`, `id` |
| `installations` | `tenant_id`, `item_id`, `opened_event_id` | `events` | `tenant_id`, `item_id`, `id` |
| `installations` | `tenant_id`, `item_id`, `closed_event_id` | `events` | `tenant_id`, `item_id`, `id` |
| `placements` | `tenant_id`, `item_id` | `items` | `tenant_id`, `id` |
| `placements` | `tenant_id`, `place_id` | `places` | `tenant_id`, `id` |
| `placements` | `tenant_id`, `item_id`, `opened_event_id` | `events` | `tenant_id`, `item_id`, `id` |
| `placements` | `tenant_id`, `item_id`, `closed_event_id` | `events` | `tenant_id`, `item_id`, `id` |
| `links` | `tenant_id`, `from_item_id`, `from_form` | `items` | `tenant_id`, `id`, `form` |
| `links` | `tenant_id`, `to_item_id`, `to_form` | `items` | `tenant_id`, `id`, `form` |
| `links` | `tenant_id`, `from_item_id`, `from_slot_id` | `item_slots` | `tenant_id`, `item_id`, `id` |
| `links` | `tenant_id`, `to_item_id`, `to_slot_id` | `item_slots` | `tenant_id`, `item_id`, `id` |
| `links` | `tenant_id`, `from_item_id`, `opened_event_id` | `events` | `tenant_id`, `item_id`, `id` |
| `links` | `tenant_id`, `from_item_id`, `closed_event_id` | `events` | `tenant_id`, `item_id`, `id` |
| `lineage` | `tenant_id`, `item_id` | `items` | `tenant_id`, `id` |
| `lineage` | `tenant_id`, `predecessor_item_id` | `items` | `tenant_id`, `id` |
| `ownerships` | `tenant_id`, `item_id` | `items` | `tenant_id`, `id` |
| `ownerships` | `tenant_id`, `person_id` | `people` | `tenant_id`, `id` |
| `ownerships` | `tenant_id`, `item_id`, `opened_event_id` | `events` | `tenant_id`, `item_id`, `id` |
| `ownerships` | `tenant_id`, `item_id`, `closed_event_id` | `events` | `tenant_id`, `item_id`, `id` |
| `assignments` | `tenant_id`, `item_id` | `items` | `tenant_id`, `id` |
| `assignments` | `tenant_id`, `person_id` | `people` | `tenant_id`, `id` |
| `assignments` | `tenant_id`, `place_id` | `places` | `tenant_id`, `id` |
| `assignments` | `tenant_id`, `item_id`, `opened_event_id` | `events` | `tenant_id`, `item_id`, `id` |
| `assignments` | `tenant_id`, `item_id`, `closed_event_id` | `events` | `tenant_id`, `item_id`, `id` |
| `support_periods` | `tenant_id`, `item_id` | `items` | `tenant_id`, `id` |
| `support_periods` | `tenant_id`, `item_id`, `opened_event_id` | `events` | `tenant_id`, `item_id`, `id` |
| `support_periods` | `tenant_id`, `item_id`, `closed_event_id` | `events` | `tenant_id`, `item_id`, `id` |
| `role_periods` | `tenant_id`, `item_id`, `item_form` | `items` | `tenant_id`, `id`, `form` |
| `role_periods` | `tenant_id`, `item_id`, `opened_event_id` | `events` | `tenant_id`, `item_id`, `id` |
| `role_periods` | `tenant_id`, `item_id`, `closed_event_id` | `events` | `tenant_id`, `item_id`, `id` |
| `disposals` | `tenant_id`, `item_id` | `items` | `tenant_id`, `id` |
| `disposals` | `tenant_id`, `recipient_party_id` | `parties` | `tenant_id`, `id` |
| `disposals` | `tenant_id`, `item_id`, `event_id` | `events` | `tenant_id`, `item_id`, `id` |
| `acquisitions` | `tenant_id`, `seller_party_id` | `parties` | `tenant_id`, `id` |
| `acquisitions` | `tenant_id`, `marketplace_party_id` | `parties` | `tenant_id`, `id` |
| `acquisitions` | `tenant_id`, `claim_id` | `claims` | `tenant_id`, `id` |
| `acquisition_lines` | `tenant_id`, `acquisition_id` | `acquisitions` | `tenant_id`, `id` |
| `acquisition_line_items` | `tenant_id`, `line_id` | `acquisition_lines` | `tenant_id`, `id` |
| `acquisition_line_items` | `tenant_id`, `item_id` | `items` | `tenant_id`, `id` |
| `coverage_templates` | `tenant_id`, `provider_party_id` | `parties` | `tenant_id`, `id` |
| `coverage_templates` | `tenant_id`, `product_id` | `products` | `tenant_id`, `id` |
| `coverage_templates` | `tenant_id`, `claim_via_party_id` | `parties` | `tenant_id`, `id` |
| `coverages` | `tenant_id`, `provider_party_id` | `parties` | `tenant_id`, `id` |
| `coverages` | `tenant_id`, `template_id` | `coverage_templates` | `tenant_id`, `id` |
| `coverages` | `tenant_id`, `acquisition_line_id` | `acquisition_lines` | `tenant_id`, `id` |
| `coverages` | `tenant_id`, `claim_via_party_id` | `parties` | `tenant_id`, `id` |
| `coverage_items` | `tenant_id`, `coverage_id` | `coverages` | `tenant_id`, `id` |
| `coverage_items` | `tenant_id`, `item_id` | `items` | `tenant_id`, `id` |
| `coverage_usage_limits` | `tenant_id`, `coverage_id` | `coverages` | `tenant_id`, `id` |
| `coverage_usage_limits` | `tenant_id`, `template_id` | `coverage_templates` | `tenant_id`, `id` |
| `cases` | `tenant_id`, `item_id` | `items` | `tenant_id`, `id` |
| `cases` | `tenant_id`, `system_item_id` | `items` | `tenant_id`, `id` |
| `cases` | `tenant_id`, `reported_by_person_id` | `people` | `tenant_id`, `id` |
| `cases` | `tenant_id`, `item_id`, `installation_id` | `installations` | `tenant_id`, `item_id`, `id` |
| `cases` | `tenant_id`, `item_id`, `failure_event_id` | `events` | `tenant_id`, `item_id`, `id` |
| `claims` | `tenant_id`, `case_id` | `cases` | `tenant_id`, `id` |
| `claims` | `tenant_id`, `party_id` | `parties` | `tenant_id`, `id` |
| `claims` | `tenant_id`, `coverage_id` | `coverages` | `tenant_id`, `id` |
| `case_entries` | `tenant_id`, `case_id` | `cases` | `tenant_id`, `id` |
| `case_entries` | `tenant_id`, `case_id`, `claim_id` | `claims` | `tenant_id`, `case_id`, `id` |
| `case_costs` | `tenant_id`, `case_id` | `cases` | `tenant_id`, `id` |
| `case_costs` | `tenant_id`, `party_id` | `parties` | `tenant_id`, `id` |
| `changeset_files` | `tenant_id`, `changeset_id` | `changesets` | `tenant_id`, `id` |
| `external_references` | `tenant_id`, `item_id` | `items` | `tenant_id`, `id` |
| `external_references` | `tenant_id`, `product_id` | `products` | `tenant_id`, `id` |
| `external_references` | `tenant_id`, `place_id` | `places` | `tenant_id`, `id` |
| `external_references` | `tenant_id`, `person_id` | `people` | `tenant_id`, `id` |
| `external_references` | `tenant_id`, `acquisition_id` | `acquisitions` | `tenant_id`, `id` |
| `attachment_links` | `tenant_id`, `attachment_id` | `attachments` | `tenant_id`, `id` |
| `attachment_links` | `tenant_id`, `item_id` | `items` | `tenant_id`, `id` |
| `attachment_links` | `tenant_id`, `product_id` | `products` | `tenant_id`, `id` |
| `attachment_links` | `tenant_id`, `acquisition_id` | `acquisitions` | `tenant_id`, `id` |
| `attachment_links` | `tenant_id`, `coverage_id` | `coverages` | `tenant_id`, `id` |
| `attachment_links` | `tenant_id`, `case_id` | `cases` | `tenant_id`, `id` |
| `attachment_links` | `tenant_id`, `case_entry_id` | `case_entries` | `tenant_id`, `id` |
| `alert_deliveries` | `tenant_id`, `alert_state_id` | `alert_states` | `tenant_id`, `id` |
| `alert_deliveries` | `tenant_id`, `target_id` | `notification_targets` | `tenant_id`, `id` |
| `audit_log` | `tenant_id`, `changeset_id`, `changeset_status` | `changesets` | `tenant_id`, `id`, `status` |

### Other foreign keys

The 55 that touch an instance-scoped table. None includes a tenant
key, because one side has none.

| Table | Column | References |
| --- | --- | --- |
| `membership` | `tenant_id` | `tenant` (`id`) |
| `membership` | `principal_id` | `principal` (`id`) |
| `credential` | `principal_id` | `principal` (`id`) |
| `session` | `principal_id` | `principal` (`id`) |
| `personal_access_token` | `principal_id` | `principal` (`id`) |
| `security_event` | `tenant_id` | `tenant` (`id`) |
| `security_event` | `principal_id` | `principal` (`id`) |
| `tenant_settings` | `tenant_id` | `tenant` (`id`) |
| `people` | `tenant_id` | `tenant` (`id`) |
| `places` | `tenant_id` | `tenant` (`id`) |
| `sections` | `tenant_id` | `tenant` (`id`) |
| `categories` | `tenant_id` | `tenant` (`id`) |
| `parties` | `tenant_id` | `tenant` (`id`) |
| `products` | `tenant_id` | `tenant` (`id`) |
| `product_slots` | `tenant_id` | `tenant` (`id`) |
| `fields` | `tenant_id` | `tenant` (`id`) |
| `product_field_values` | `tenant_id` | `tenant` (`id`) |
| `items` | `tenant_id` | `tenant` (`id`) |
| `item_slots` | `tenant_id` | `tenant` (`id`) |
| `asset_tags` | `tenant_id` | `tenant` (`id`) |
| `events` | `tenant_id` | `tenant` (`id`) |
| `corrections` | `tenant_id` | `tenant` (`id`) |
| `installations` | `tenant_id` | `tenant` (`id`) |
| `placements` | `tenant_id` | `tenant` (`id`) |
| `links` | `tenant_id` | `tenant` (`id`) |
| `lineage` | `tenant_id` | `tenant` (`id`) |
| `ownerships` | `tenant_id` | `tenant` (`id`) |
| `assignments` | `tenant_id` | `tenant` (`id`) |
| `support_periods` | `tenant_id` | `tenant` (`id`) |
| `role_periods` | `tenant_id` | `tenant` (`id`) |
| `disposals` | `tenant_id` | `tenant` (`id`) |
| `acquisitions` | `tenant_id` | `tenant` (`id`) |
| `acquisition_lines` | `tenant_id` | `tenant` (`id`) |
| `acquisition_line_items` | `tenant_id` | `tenant` (`id`) |
| `coverage_templates` | `tenant_id` | `tenant` (`id`) |
| `coverages` | `tenant_id` | `tenant` (`id`) |
| `coverage_items` | `tenant_id` | `tenant` (`id`) |
| `coverage_usage_limits` | `tenant_id` | `tenant` (`id`) |
| `cases` | `tenant_id` | `tenant` (`id`) |
| `claims` | `tenant_id` | `tenant` (`id`) |
| `case_entries` | `tenant_id` | `tenant` (`id`) |
| `case_costs` | `tenant_id` | `tenant` (`id`) |
| `changesets` | `tenant_id` | `tenant` (`id`) |
| `changesets` | `created_by_principal_id` | `principal` (`id`) |
| `changesets` | `confirmed_by_principal_id` | `principal` (`id`) |
| `changeset_files` | `tenant_id` | `tenant` (`id`) |
| `external_references` | `tenant_id` | `tenant` (`id`) |
| `attachments` | `tenant_id` | `tenant` (`id`) |
| `attachment_links` | `tenant_id` | `tenant` (`id`) |
| `notification_targets` | `tenant_id` | `tenant` (`id`) |
| `alert_states` | `tenant_id` | `tenant` (`id`) |
| `alert_states` | `acknowledged_by_principal_id` | `principal` (`id`) |
| `alert_deliveries` | `tenant_id` | `tenant` (`id`) |
| `audit_log` | `tenant_id` | `tenant` (`id`) |
| `audit_log` | `principal_id` | `principal` (`id`) |

### Cascades

Every foreign key is `ON DELETE RESTRICT` except these:

- `asset_tags.changeset_id` → `changesets`: `ON DELETE CASCADE`
- `changeset_files.changeset_id` → `changesets`: `ON DELETE CASCADE`
- `alert_deliveries.alert_state_id` → `alert_states`: `ON DELETE CASCADE`
- `alert_deliveries.target_id` → `notification_targets`: `ON DELETE CASCADE`

Each cascades from something disposable: a draft's reserved tags and staged files go
with the draft, and an alert's deliveries go with the alert or the target.

### Keys that follow a corrected form

Every foreign key takes no action on an update except these five, which repeat an
item's form and follow it when it is corrected
([A form never changes](#a-form-never-changes)):

- `installations.item_id` → `items`: `ON UPDATE CASCADE`
- `installations.parent_item_id` → `items`: `ON UPDATE CASCADE`
- `links.from_item_id` → `items`: `ON UPDATE CASCADE`
- `links.to_item_id` → `items`: `ON UPDATE CASCADE`
- `role_periods.item_id` → `items`: `ON UPDATE CASCADE`

### Money columns

Every column that holds an amount, and the one place its currency is. All are
`bigint`, and none has a default. An amount with no row here does not exist, and no
amount is read in any currency but the one its row names:

| Amount | Read in the currency of |
| --- | --- |
| `disposals.proceeds_minor` | `disposals.proceeds_currency`, on the same row |
| `disposals.proceeds_ref_minor` | `disposals.proceeds_ref_currency`, on the same row |
| `acquisition_lines.amount_minor` | `acquisitions.currency`, of the line's own acquisition |
| `acquisition_lines.ref_minor` | `acquisition_lines.ref_currency`, on the same row |
| `acquisition_line_items.allocated_minor` | `acquisitions.currency`, of the acquisition its line is on |
| `case_costs.amount_minor` | `case_costs.currency`, on the same row |
| `case_costs.ref_minor` | `case_costs.ref_currency`, on the same row |

### Dated fact columns

Every `…_precision` column. Each has its date, its `…_latest` date and a
`ck_<table>_<fact>_date_shape` check:

- `products`: `end_of_life_precision`
- `items`: `original_purchase_precision`, `manufactured_precision`
- `events`: `occurred_precision`
- `acquisitions`: `acquired_precision`
- `coverages`: `starts_precision`, `ends_precision`
- `cases`: `first_symptoms_precision`, `resolved_precision`
- `case_entries`: `occurred_precision`
- `case_costs`: `incurred_precision`

