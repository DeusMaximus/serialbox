**Serialbox · project brief · revision 12 · frozen 21/11/2026**

> **Status: frozen as the project brief.** This is the agreed concept that schema design and migration 001 start from. It's still not a specification: open decisions are settled in the schema and milestone specs, and the brief is revised only when building proves part of it wrong. It went through twelve revisions as a concept for discussion, each checked against a real homelab inventory and reviewed by models outside the author's family.
>
> **This is the public copy.** People, machine names, places, retailers, prices and dates in the examples are placeholders. The figures are illustrative but internally consistent, so every worked calculation still checks out.

Serialbox is a self-hosted inventory for homelabbers and technology enthusiasts. It's built around the things they own (or look after for other people), the systems they assemble from them, and what happens to those things over time. It should answer six questions quickly:

1. **What do I have, and where is it?**
2. **What is it part of, and what was it part of before?**
3. **Whose is it, and am I the one who looks after it?**
4. **What did it cost, and where did it come from?**
5. **What covers it, and who do I claim against when it fails?**
6. **What needs my attention now?**

An assembled PC such as ATLAS deserves an identity of its own, separate from its case. A complete device such as ORION should be quick to record without listing every internal part. A drive in a NAS bay should be able to warn you before its warranty runs out, and nobody should have to remember to type that date into a notes field.

# The problem to solve

The prompt for this concept is real. A hypervisor's 4 TB NVMe drive failed, and its warranty date was found only because someone had typed it into the notes field of a general-purpose asset manager. The tool couldn't alert on that date, sort by it or report on it. For many other items there was nothing to find at all: the four drives in the NAS had no coverage recorded anywhere.

General-purpose asset managers let their categories decide where information can live:

- **Systems don't exist.** An assembled PC ends up represented by its case. Most of its cost and specification sits in component records, so the asset itself is valued at a fraction of the machine.
- **Coverage has nowhere to go.** Component warranties end up as prose. Bought extended warranties get recorded as *components* in a "Warranty" category, because that's the only place left.
- **Identity gets pooled.** Case fans, NAS drives and mice become one record each with a quantity, and their serials are packed into one text field, with a different separator in each record. When one drive fails, its warranty and history can't be told apart from the others.
- **History is lost.** A drive that failed and was thrown away has no record, so the fact that a host has now lost two drives can't be seen from the inventory.
- **Second-hand dates fight each other.** A used Mac's original retail purchase date drives the warranty fields, so the date its current owner actually bought it is stuck in a note.
- **Integrations have to reconstruct everything.** To answer "what's in ATLAS?" through the API, a client has to scan every component and check its assignment one at a time.
- **"Archived" means five things:** sold, pending sale, decommissioned, broken, or waiting to be repurposed. Archived assets also drop out of default search, so searching for a machine you sold finds nothing.
- **Network gear has nowhere sensible to go.** Recording it would mix switches and access points into the same lists as laptops and PCs, so it gets kept out of the inventory entirely, usually in a spreadsheet.
- **Custom fields multiply.** When each model gets exactly one fieldset, covering a handful of fields takes a fieldset for every combination ("with GPU", "with LTE", "with LTE and GPU"), and some of them end up used by nothing.

Success means ordinary ownership events fit naturally: buying a used Mac, assembling a PC, harvesting a drive from an old machine, moving it into a server, lending a monitor, retiring a part, or making a warranty claim. Detailed tracking should be available without making every item an admin project.

# Why a dedicated tool

The available alternatives have been tried, and none fits this job well. A sibling project, plamotrack, showed what does: a tool built for exactly one problem beats a general one that's almost right, as Notion and Baserow were for tracking a plastic-model collection. Serialbox takes the same approach for personal technology. The core is the **assembly and history model**: systems made of items that move between them, with coverage and purchase provenance that stay with each physical item, and an MCP interface designed in from the start.

**Positioning:** Serialbox is never pitched as a replacement for any other product, and it ships no importer for one. General-purpose IT asset managers are good at what they're designed for: organisational IT asset management. Serialbox is for a different job, which is personal and household technology, and the people who look after it.

## What general-purpose asset managers get right, and what carries over

| Feature | Carries over as |
| - | - |
| Sequential asset tags with QR and barcode labels | The same, and tags brought over from a previous tool keep working on existing physical labels |
| Asset models with images, model numbers and EOL | Products |
| Typed, validated custom fields (MAC, IP, number, date, list, encrypted) | Custom fields, redesigned so they compose (see Custom fields) |
| Checkout and check-in history per asset | Installation and assignment history. A loan is an assignment, with a note |
| Typed status labels | Split into lifecycle stage and condition (see Ownership and lifecycle) |
| Maintenance records with supplier, cost and dates | Cases |
| Audits with a next-audit date | A lighter "last verified" date, useful for spares and for things at other people's houses |
| Expiry email alerts | The attention view and digests, extended to every item including drives, not only assets and licences |
| CSV import with field mapping, full REST API, attachments, report export | Serialbox's own documented CSV format for import and export, plus the REST API and attachments. No product-specific importers. |
| Mature, stable data that has lasted years | A design goal: boring storage, careful migrations, nothing clever in the data layer |

Not carried over: EULAs and acceptance, requestable assets, companies, depreciation schedules, and licence seat management (subscriptions belong in a subscription tracker). Companies, in tools that have them, are the closest thing to tenants. Tenancy isn't built here either, but the model is kept ready for it (see Tenancy readiness).

# Who it serves and where it stops

The target user manages personal computers, family devices, gaming equipment, storage, network equipment and homelab infrastructure. They're often the household's (and the extended family's) technical support, so plenty of what they look after belongs to someone else. They may have one location or several. They buy from retailers, marketplaces and private sellers, and they reuse and hand down parts over many years.

Anyone running Serialbox knows how to host it, so it ships as Docker images run with Compose, and nothing else: no hosted offering, installer, native app, CLI or agent.

If it proves itself in homelabs, it may attract small businesses and MSPs. They aren't a target for the first releases, and nothing is built for them yet. Two decisions keep that door open cheaply: imported records remember their source (invariant 14), because a business will import from its RMM rather than type anything in, and every record belongs to a tenant from the first migration (invariant 15).

**In scope:** ownership and support responsibility, composition, purchases, coverage, failures and claims, infrastructure (network gear, phones, smart speakers and the like) as its own inventory, and access through the UI, API and MCP. Household members can optionally sign in to see their own devices.

**Out of scope:** company structures, procurement approval, employee onboarding and offboarding, workload orchestration, remote control and monitoring. Virtual machines, containers and services may eventually *link* to their physical host, but they are not inventory. "Assembled system" always means hardware, never a VM. IP addressing belongs to TLG-IPAM, and the two link through stable identifiers rather than one absorbing the other.

# Core concepts

| Concept | Meaning |
| - | - |
| Item | One individually tracked physical object: a particular drive, case, monitor or laptop. It keeps its identity (serial, acquisition, coverage, history) wherever it goes. |
| Product | Shared model information (manufacturer, model number, specifications and **slots**) reused by many items. Slots are what the hardware can physically take: a UDM Pro has one 3.5" drive bay and two SFP+ ports, and a motherboard has DIMM and M.2 slots. Editing a product never rewrites an item's history. |
| System | Not a separate record. A **system** is what an item becomes when it has a name, a role and things installed in or used with it. A **complete device** (ORION, pve02, a laptop, a pre-built, a UDM Pro) is one record: the device itself, with its serial, purchase, coverage, role and assignment on one page. An **assembly** (ATLAS, Alex's new PC) is one record with no serial or purchase of its own. Its case and motherboard are parts installed in it, and further parts install into those (drives in the board's M.2 slots), to any depth. Either way, the UI, API and MCP show one thing. A smartphone or a tablet is a system like any other. |
| Form | What an item is, structurally. There are five: a **complete device**, an **assembly**, a **part** (something that goes inside a machine), an **accessory** (equipment used with systems, such as a monitor or a keyboard) and an **expansion** (hardware that takes parts and is attached to a system, such as an eGPU dock or a drive enclosure). A form decides what an item can be installed in, what can be installed in it and which links it can be an end of. It's set when the record is created. Nothing that happens changes it, and one recorded wrongly is corrected on the same record. |
| Acquisition | How one or more items arrived: purchase, gift, trade, warranty replacement, or harvest from another machine. One order can fund several items. |
| Coverage | A warranty, extended warranty, support plan or statutory right, linked to the items it actually covers. Coverage can itself be bought. |
| Event | A dated thing that happened to hardware: installed, removed, moved, failed, repaired, sold, retired. |
| Case | A failure or maintenance matter with its symptoms, actions, correspondence, costs and outcome. A claim (RMA) is a case that goes to a supplier. |
| Place | A hierarchy: site → room → rack, shelf or box. "Cabin", "Home › garage › spares box" and "nas01 › bay 3" are all places or positions. |
| Person | Someone who can own, use or borrow things. A person may optionally have a sign-in. |
| Assignment | Who or what an item or system is for: one **primary assignee** (a person or a location) and any number of **secondary users** (people). |
| Section | A separate inventory with its own navigation, lists, categories, fields and feature set. Two ship by default: **Devices** (computers in any role, the parts they're built from and the equipment used with them) and **Infrastructure** (standalone equipment that serves a place: network gear, power, phones, smart home). Items never appear in another section's lists. |
| Role | What a system is doing at the moment: desktop, laptop, server, headless host, handheld, tablet, smartphone. A dated attribute, not a section. ORION and VEGA can each change role without changing anything else. |
| External reference | A (source, external ID) pair recording where a record came from, such as a record in a previous tool, a UniFi device or an Action1 endpoint. A record can have several, and each makes re-importing safe. |
| Tenant | The boundary that owns every record. There's exactly one, and it's invisible in the first releases. It exists so more can be added later without a rewrite (see Tenancy readiness). |

**An accessory and an expansion are forms of their own** (decided 29/11/2026), because "what is this item?" needs an answer that doesn't depend on a link. A monitor used with nothing is still an accessory. A dock that has been unplugged is still an expansion, with its contents. A form is a structural distinction and nothing more, and it doesn't create a separate feature set: a monitor, a keyboard, a dock and an SSD all have purchases, coverage, attachments and history. "Component" and "peripheral" remain useful descriptions and filters.

**What may go in what** (decided 30/11/2026). Only a part is ever installed: in a complete device, an assembly, an expansion or another part. A complete device is a root, and so is an assembly: neither is ever installed in anything. A blade chassis is the device, and its blades are parts in its slots, with their own parts under them. An accessory is never installed, and nothing is installed in it. It's only ever *used with* systems, any number of them, a smartphone or a tablet included, and the link names no port. It's an end of no other kind of link, and what it's plugged into isn't recorded: not which hub, switch or port. A USB switch is one more accessory beside the keyboard and mouse, each used with the systems it serves. An expansion is attached to a system, never installed. It takes parts whether or not it's attached, and it never counts towards the cost of the system it's attached to.

**A record never changes kind** (decided 30/11/2026). A form is set when the record is created, and there's no "kind changed" event: nothing that happens to hardware changes what it is. A tablet that ends its days as a wall display is still a device. A form that was recorded wrongly is a mistake, and it's put right on the same record, as a correction (invariant 4). The record keeps its ID, its asset tag, its purchase, its coverage and its history. The correction is refused while anything depends on the old form, such as a part installed in what would become an accessory, and the administrator clears that first.

**Tracking depth is optional.** ORION's soldered memory stays a specification. ATLAS's RAM can start as one tracked kit. If the modules ever need to move or be claimed separately, the kit splits (from M2: in M1 a kit stays one item, and units that might be separated are recorded as separate items when they are bought). Splitting is one defined transition, so history stays intact: the kit is retired with disposition *split*, each new item references the same acquisition line and carries a *split from* link to the kit, and the kit's cost is allocated across them explicitly or marked unknown (never invented, never added to). The kit's earlier installation history stays on the kit, and each new item's timeline starts at the split. Kits are usually split *while installed*, because one stick has died. So, like *move contents*, the split closes the kit's installation and, for each new item, the administrator chooses whether it stays installed in the same parent, goes to spares or goes out on a claim. All of it happens in one transaction. Anything with a serial number that might fail, move or be claimed separately is an individual item. The NAS drives are the obvious case.

**Not everything is worth tracking.** The test is whether it's likely to be replaced, swapped, moved or claimed on. Switches, access points, SFP modules and drives pass. Patch panels, keystones, blanking plates, patch cables, cable runs and thermal paste don't: they live in the rack or the wall until they rust, and recording them would make the inventory an admin project. There's no stock or consumables tracking. If one of those things ever matters, it can be recorded as an ordinary item.

**Deferred concepts:** *Setups* (named groupings such as "the desk", with combined totals) and *software entitlements* are deferred, not dropped. Shared use is still recorded, because a monitor can be **used with** several systems from day one. Subscriptions belong in a subscription tracker, and licences are rarely where existing tools hurt.

```mermaid
flowchart LR
  P[Product] -->|describes| I[Item]
  A[Acquisition] -->|funded| I
  C[Coverage] -->|covers| I
  I -->|installed in| S[System]
  I -->|used with| S
  I -->|located at| L[Place]
  I -->|owned by| H[Person]
  I -->|primary: person| H
  I -->|primary: place| L
  I -->|secondary users| H
  I -->|belongs to| X[Section]
  E[Event] -->|happened to| I
  K[Case / claim] -->|concerns| I
```

# Rules the model must keep

These are the invariants. In plamotrack's terms, they are the rules a defect gets named against.

1. **Containment is a tree.** A part has at most one open installation, into a device, an assembly, an expansion or another part, to any depth. Only a part is ever installed: a device and an assembly are roots, an accessory is only ever used with systems and has nothing installed in it, and an expansion is attached, never installed. Installation can't form a loop. Shared use ("used with") is a separate relationship and may point at several systems.
2. **Moves are atomic.** Moving, replacing or harvesting a part closes one installation and opens the next in a single transaction, or neither happens.
3. **Condition, placement and claim progress are independent.** A drive can be *failed*, still *installed in pve02*, and *awaiting an RMA* at once. None of these compete for one status field.
4. **History is fact.** An item, product, supplier or acquisition referenced by history can be retired or corrected but never deleted. Corrections are recorded as corrections, not as events. A **draft changeset** isn't history yet: until it's confirmed, it and everything in it can be discarded completely (see Data entry through MCP).
5. **Every event has two dates:** when it happened (`occurred_at`, which can be exact, approximate or unknown) and when it was recorded. Backdating is a normal operation, not an edit.
6. **Unknown is not zero.** An unknown cost isn't AUD 0, unknown coverage isn't expired coverage, and missing telemetry isn't healthy telemetry.
7. **Money is stored once, as entered.** Amounts are integer minor units with an ISO 4217 currency code. Any converted figure is a snapshot taken at entry and never recalculated (plamotrack rule 4).
8. **Nothing is counted twice.** An item's acquisition cost appears once in the inventory total, however many systems it has passed through. A no-charge warranty replacement creates no new expense, but it carries its predecessor's attributed cost in system totals, so a system's hardware cost doesn't fall when a failed part is replaced under warranty. A system has one cost: its own hardware. A system page may show one second figure under it, the system with its attached expansions and the accessories used with it. That figure is labelled as what it is and shows what it's made of. It's never the system's cost and is never added up across systems, because a shared accessory is in the second figure of every system it's used with.
9. **Derived values show their basis.** A coverage expiry calculated from "5 years from purchase" says so. A specification derived from installed parts says which parts.
10. **Archived is hidden, never gone.** Retired and disposed items leave the default lists and the attention view. They remain one toggle away in search, in history and in exports, and their links (to systems, acquisitions, owners) stay intact.
11. **Visibility is decided in one place.** Every read (lists, search, system pages, exports, MCP, notifications) goes through one service-layer visibility rule for the requesting principal. No path filters on its own (the plamotrack "declared once" rule, applied to who can see what).
12. **Sections don't mix.** An item belongs to exactly one section. A section's lists, attention view and search default to that section only. Moving an item between sections is rare and is a recorded event. A change of role (desktop to server and back) never needs one.
13. **One thing, one record.** A physical device appears exactly once in lists, search, the API and MCP. There is never a separate system record shadowing the device it describes. An assembly is its own record, and its case is a part installed in it, never the assembly itself. Parts always install into a record (a complete device, an assembly, an expansion such as a drive enclosure, or another part).
14. **Every record knows where it came from.** An item, product, place, person or acquisition can carry any number of **external references**, each a (source, external ID) pair such as `oldtool:asset/27`, `unifi:<device id>` or `action1:<endpoint id>`. A pair is unique within a tenant and points at exactly one record. Re-running any import updates or skips the record and never duplicates it. Matching on serial or MAC is a fallback for records with no reference yet, and a match confirmed that way is saved as a reference.
15. **Every record belongs to a tenant.** The first releases have exactly one tenant, and nothing in the UI, API or MCP exposes it. Still, every tenant-owned table carries a tenant key from the first migration, uniqueness rules include it, and the visibility rule (invariant 11) is where it's enforced. No code outside the service layer assumes there is only one tenant or only one administrator.

# Relationships and history

Every relationship between items is one of four kinds, so queries and the visibility rule only ever deal with four shapes:

| Kind | Rules | Examples |
| - | - | - |
| **Containment** | A strict tree (invariant 1). Optional slot or bay. Moves are atomic. Cost rolls up to the root. | An NVMe drive in the motherboard's "M.2 slot 2", the motherboard and case in ATLAS, NOVA's graphics card in its OCuLink eGPU dock, a NAS drive in bay 3 of nas01 |
| **Typed links** | Many-to-many and dated. Never roll up into a system's core cost. Types: *used with*, *attached to*, *connected to*, *uplinks to*, *powered by*, *reserved for*. *Used with* runs from an accessory to a system, *attached to* from an expansion to a system, and *reserved for* from a part to a build. An accessory is an end of a *used with* link and of no other. *Attached to* and *reserved for* are the exceptions: an expansion has at most one open *attached to* link, and its cost shows as a separate subtotal (see Cost), and a part is reserved for at most one build at a time. | The monitor used with ATLAS and ORION, the eGPU dock attached to NOVA over OCuLink, a four-bay enclosure attached to VEGA, a DAC cable connected to a switch's SFP+ port, a switch powered by a UPS outlet, a motherboard reserved for Alex's build |
| **Lineage** | Where an item came from: *replacement for*, *split from* (from M2, with kit splitting), *harvested from* | The warranty replacement for pve02's 4 TB drive, RAM modules split from a kit, pve02's factory drive harvested from it |
| **Placement** | Where it physically is. An installed item's place is derived from the root of its tree, so only uninstalled items carry a place of their own. A place can have a position (a rack at a U position). | A spare drive in "Home › garage › spares box", the USW Enterprise 24 PoE mounted in the rack at U12 |

Ownership, assignment and support are facts about people, not relationships between items (see Ownership, support and lifecycle). Lending has no feature of its own: to lend something, record the borrower as a person and assign the item to them, with a note.

**Containment is recursive.** "What's in ATLAS?" is a walk down its tree. Slots are optional at every level: a part can install directly into an assembly when which slot it's in doesn't matter, and gain a slot later. Swapping a motherboard is a single **move contents** operation in one transaction. For each part seated in the old board, the administrator chooses whether it moves to the new board, goes to spares, or comes out with the old board. In practice a board swap usually arrives with a new CPU and RAM anyway, and the history records all of it as one change.

**Expansions are their own things.** An eGPU dock, an OCuLink or Thunderbolt chassis, or a drive enclosure is substantial hardware that moves between hosts, so it's its own item, of a form of its own, with its own contents (the GPU and PSU inside the dock, the drives inside the enclosure) and its own history. An *attached to* link records which system it's on at the moment. Unplugged, it's still an expansion, with its contents: a spare, in no system's figures. Unlike most typed links, an expansion has **at most one open *attached to* link**, enforced like containment, so the same dock can never count towards two systems' subtotals. Moving it to another machine is one atomic re-attach that ends one link and starts another, and its contents and history travel with it. It never becomes part of a host, because it doesn't belong to one. Alerts name the full path, for example "10 TB drive, bay 2 of the enclosure attached to VEGA".

The test between *attached to* and *used with*: does it change what the machine is? An eGPU or a drive enclosure does, and is an expansion. A monitor, keyboard or speakers don't, and are accessories.

**Links can occupy ports.** A two-ended cable such as a DAC is installed at one end (the UDM Pro's SFP+ port), and its *connected to* link names the port at the other end (the switch's SFP+ port). Port occupancy counts both, so neither port looks free, and the cable still has only one installation.

Moving a drive closes the old installation and opens the new one. Its serial number, acquisition, coverage and health observations go with it. Replacing a case keeps the system's identity. Rebuilding a machine can keep its identity if the owner considers it the same system, and the history records what changed.

**Slots have history too.** When pve02's second NVMe drive fails in the same role, the system's timeline should show both failures side by side. A second failure in one bay is a hint that the cause might be the host, cooling or workload rather than the drives. The inventory should make that pattern visible, not diagnose it.

# Ownership, support and lifecycle

Four questions that general-purpose asset managers fold into "assigned to" and "status" are answered separately here.

**Whose is it?** Every item and system has an **owner**, a person, defaulting to the administrator. Ownership changes are dated events. A sale, gift or hand-down transfers ownership and records who it went to.

**Who or what is it for?** Assignment is separate from ownership:

- **Primary assignee:** exactly one, either a **person** or a **location**. A person means it's theirs to use (LYRA → Alex). A location means it serves a place rather than anyone in particular (nas01 → Home).
- **Secondary users:** any number of people who also use it. The shared family PC can have Alex as primary and Sam and Jordan as secondary users.

General-purpose asset managers already separate checkout to a user from checkout to a location, so this keeps a distinction they get right and adds the secondary users they lack. Assignment is dated history, like everything else. Items installed in a system inherit the system's assignment, so there's no need to assign every RAM stick.

**Am I looking after it?** **Supported** is a separate flag with optional start and end dates. Alex's and Jordan's devices are owned by them and supported by the administrator. A handheld sold to Riley was supported for a while afterwards, then support ended. The attention view and alerts cover supported items, whoever owns them. Unsupported items owned by someone else are kept for history and don't raise alerts.

**Where is it in its life?** A **lifecycle stage** is separate from condition (working, degraded, failed, unknown) and from placement:

| Stage | Meaning | Default visibility |
| - | - | - |
| Planned | Wanted or part of a build plan, not bought yet | Visible |
| Ordered / in transit | Bought, not in hand | Visible |
| In hand | Owned and available: spares, or parts waiting for a build | Visible |
| Building | Assemblies only: parts being gathered, or the machine is on the bench | Visible |
| In service | Installed or in use | Visible |
| Retired | Kept but no longer used (for example an old tablet, or a decommissioned microserver) | Archived |
| Disposed | Sold, given away, recycled, lost or returned in a claim, with the disposition recorded | Archived |

An archive in a general-purpose tool mixes these together. Here, two machines sold to Riley become *disposed: sold to Riley*, with the sale date, price if known and the support window. An old laptop waiting to be sold is *retired* with a note that it's for sale. A laptop with a broken screen is *retired*, condition *failed*. Each stays searchable and keeps its full history: what it was, what was in it, what it cost and where it went.

# Acquisitions and second-hand ownership

An acquisition records the date, condition (new, used, refurbished), amount paid and currency, the **seller**, the **marketplace** if any, the order reference and the evidence (invoice, screenshot, email). Seller, marketplace and manufacturer are different parties. "Bought on eBay" says nothing about who actually sold it.

The seller's *type* matters: a business or a private individual. It affects which rights apply (see Coverage), so it is recorded rather than implied.

Original purchase, manufacture, acquisition, installation and coverage start are separate dates. Each can be exact, approximate or unknown.

A single order can fund several items. Like plamotrack's order lines, which fan out into kits, each acquisition line spawns or links items and records where they came from. A used bundle can be recorded at its actual total without inventing prices for each part. Allocations divide that total and never add to it. An order that also bought untracked things (cables, keystones) can show them as one **untracked amount**, so the acquisition still matches the receipt without creating any items. Recording it is optional. Items arrive through the same states plamotrack already uses: ordered, in transit, received. An RMA replacement in the post is just another item in transit.

A part removed from an old machine keeps its acquisition history. Harvesting it into spares, or into another server, is a movement, not a purchase. pve02's boot drive (a 512 GB NVMe drive bought in 03/2018, years before pve02) is probably this case. Sale proceeds, refunds and trade credits are separate transactions.

# Cost

The system view leads with **current hardware acquisition cost** and shows the working.

- **Assembly:** the attributable acquisition cost of every item currently installed anywhere in its tree, including the case.
- **Complete device:** the device's acquisition plus tracked upgrades. If a factory part has been removed and tracked separately, its allocation is unknown in M1 and the device keeps its whole cost. From M2 the owner can allocate part of the device's cost to it. Either way the view says so instead of implying precision.

- **Warranty replacements carry their predecessor's cost.** A no-charge replacement's attributed cost follows its *replacement for* lineage back to the original paid acquisition, however many replacements deep (a replacement can fail and be replaced too). Swapping pve02's failed AUD 379.00 drive for a free replacement therefore leaves pve02's hardware cost unchanged.
- **The two totals never share a calculation.** *Inventory spending* sums acquisitions directly, where a warranty replacement is AUD 0, so nothing is ever counted twice. *Current system hardware cost* sums the attributed cost of what's installed now, walking lineage. Because they're separate, both stay correct whether or not the failed original has been marked disposed yet.
- **A system has one cost, and one second figure under it** (decided 30/11/2026). The system's cost is its own hardware: everything in its tree. It's the canonical figure, the most prominent on the page, and the one used wherever a single cost is wanted. Under it, one second figure, **with expansions and accessories**: the system, plus each **attached expansion** with its own subtotal (the eGPU dock with its GPU and PSU, the four-bay enclosure with its drives), plus each accessory used with it. The second figure is labelled as that and shows what it's made of. It's never the system's cost, and it's never summed across systems, because a monitor shared by two machines is in the second figure of both. Because an expansion's cost is its own, moving it to another machine moves the subtotal with it, and inventory spending counts it once.
- **Bought coverage isn't hardware.** Premium Care, AppleCare and other paid coverage count in historical spending, never in current hardware cost.

**Historical spending** (purchases, upgrades, repairs and bought coverage attributed to the system over time) is the second measure. Removing a GPU changes the current composition, while its purchase stays in the history.

Net outlay after resale, estimated value and depreciation are deferred. Amounts in different currencies keep their original values. A combined total names its reporting currency and lists anything it couldn't convert.

# Coverage, failures and claims

Coverage is a record with a provider, a type, start and end, the items it covers, terms, evidence and claim instructions. An item can have several coverages at once, and coverage can be **bought**. An extended warranty or AppleCare plan is an acquisition with its own cost, which is where warranties recorded as components in a general-purpose tool belong.

**Terms are more than a date.** Many drive warranties end at a time limit *or* a usage limit, whichever comes first. A typical consumer NVMe warranty, for example, runs five years or until the drive reaches its rated TBW as reported by SMART (800 TBW for a 4 TB model). Coverage therefore needs optional usage limits (TBW, power-on hours, page count, mileage) alongside dates. When telemetry exists, the app can compare against them.

**Coverage types the model must distinguish:**

| Type | Example | Notes |
| - | - | - |
| Manufacturer warranty | A drive maker's 5-year limited warranty | Time and/or usage limited. Claims may go to the manufacturer or through the retailer. |
| Retailer or extended warranty | Lenovo Premium Care, AppleCare | Often bought, sometimes monthly. Linked to an acquisition. |
| Statutory rights *(later milestone)* | Australian Consumer Law consumer guarantees | No fixed expiry. Applies against the business that sold it, not a private seller. |
| Marketplace or seller protection | eBay money-back guarantee | Short-lived and only if actually offered. Never assumed. |

Statutory rights are deferred to a later milestone. Until then, the first release records the seller and seller type on each acquisition, so the information is there when the feature arrives, and a note on the item covers the rest. The intended behaviour: in Australia, the ACL consumer guarantees are separate from any manufacturer warranty and can apply after the warranty has expired. The consumer can enforce them against the retailer. They generally don't apply to private sales, such as individuals selling through Gumtree or Facebook Marketplace. The app shouldn't give legal advice, but it should be able to say: *"Bought new from Example Computers (a business). The manufacturer warranty runs to 12/02/2030 or 800 TBW. Consumer-guarantee rights may also apply; claim through Example Computers."* Statutory rules are a regional setting, so other countries can add their own rather than inheriting Australian assumptions.

Coverage dates can be entered directly or derived from a duration and start date. The basis stays visible, and a provider-confirmed date overrides the calculation with a note explaining why. New ownership or a replacement doesn't restart coverage unless there is evidence that it does.

**Cases.** A failure case links the affected item, the system it was in, symptoms, dates, diagnostics, actions, correspondence, costs and outcome. A claim (RMA) is kept simple: a status (open, waiting on supplier, resolved), a follow-up date, and dated notes as it progresses. A fuller claim workflow can come later if this proves too thin.

# What needs attention

The home screen answers one question: **what needs me?** It covers supported items in every section, with a section filter.

- Failed hardware with no case or no resolution
- Claims waiting on a follow-up date
- Coverage ending within a chosen window, per item, with the system and bay it's in
- Items missing an acquisition date, cost or coverage (a "data debt" view, so gaps get closed instead of discovered during a failure)
- Optional age policies (for example "drives older than 5 years"), each stating its basis. Usage policies ("SSDs above 80% of rated TBW") arrive in M4 with telemetry. Until then, usage limits are stored on coverage but never alerted on.
- **Backups that failed or are overdue.** The app's own scheduled backups are part of what needs attention, and they appear in the digest too.
- **Draft changesets awaiting review**, with their age and source (MCP or import), so a forgotten draft doesn't sit unconfirmed holding explicit asset tags.

Every item also has an optional **last verified** date, a lighter version of the audits general-purpose tools have: useful for spares and for things at other people's houses. It's recorded from M1. An "unverified for more than N months" rule can be added later.

Alerts stay boring and cheap: a **daily or weekly digest** (email, ntfy or a webhook for n8n or Home Assistant). An iCal feed of expiries is a later nice-to-have. Each alert names its basis and the affected item and system. Alerts can be acknowledged and snoozed, and delivery is tracked so the same condition doesn't produce a message every day.

Age is not health. "Acquired one year ago", "first purchased five years ago" and "40,000 power-on hours" remain distinct facts.

# Users and permissions

**Two roles.**

| | Administrator | User |
| - | - | - |
| Who | The person who runs the instance | A household member linked to a Person record |
| Sees | Everything, in every section | Items and systems where they're the primary assignee, a secondary user or the owner, plus anything installed in, attached to or used with those systems, and anything installed inside an attached expansion. Optionally (per user) read-only access to everything else. |
| Changes | Everything | Their own items' notes and photos. **Report a problem**, which opens a case for the administrator. Nothing else. |
| Costs, acquisitions, receipts and evidence | Visible | **Never**, including with read-all access |
| Sensitive fields (product keys, secret custom fields) | Visible with the sensitive scope | Never |
| Alerts | Everything supported | Optional digest for their own items only |

Visibility follows assignment, with these refinements:

- **Nothing shows before it's in service.** Items and systems in the planned, ordered, in-transit, in-hand or building stages are hidden from users, even when they're the primary assignee, unless the administrator ticks **visible early** on that record. A gift or a half-planned build doesn't spoil itself, and a build Alex is helping plan can still be shown to her on purpose.
- **Retired stays, disposed goes.** A retired item stays visible to the people it was assigned to, behind the same archive toggle the administrator uses, so Alex can still look up LYRA's history after it's retired. A disposed item (sold, given away, recycled, lost or returned in a claim) disappears from every user's view and stays visible only to the administrator.
- **Links are masked, not followed.** When a user can see a shared item, such as a monitor used with both her PC and one of the administrator's machines, links to records she can't see appear as "another system" at most, with no name, tag or link. The visibility rule (invariant 11) applies to every related record a response includes, not only to the record asked for.

Alex sees LYRA (her primary), the family PC (her primary) and its monitor (used with it). She doesn't see nas01, because its primary assignee is a location and she's neither a secondary user nor the owner. Sam and Jordan see the family PC because they're secondary users of it. A user with read-all access sees the NAS, but still without costs.

Users never see money. What they need from their own record is identity, condition and coverage status ("covered until 03/2028"), not price. Receipts are hidden with costs, because a receipt shows the price. If a user ever needs to make a claim, the administrator handles the evidence.

Visibility is one service-layer rule (invariant 11), so a user's personal access tokens, MCP sessions, exports and digests see exactly what their browser sees. Token scopes (read, write, admin, sensitive) narrow a principal further and never widen it.

**Sign-in.** Users sign in with a local password or passkey, or through the instance's OIDC provider. The administrator creates the user and binds it to an identity, and nobody is provisioned automatically from a provider's group claim. This builds on plamotrack's authentication but goes beyond it: plamotrack is deliberately single-owner, so additional principals and a visibility rule are new work. It belongs in its own milestone (see Scope).

**What this isn't:** no custom roles, no per-field permissions beyond "sensitive", and no multi-administrator editing in the first versions. "Administrator" is still a role held by a principal, not a hard-coded single account, so a second administrator later is a feature rather than a rewrite.

# Tenancy readiness

Multiple tenants aren't being built. Without care, though, the single-owner shape of a homelab app ends up spread through every query, constraint and background job, and undoing that later is a rewrite. The aim is that adding tenants means building features, not unpicking assumptions.

**Not built:** more than one tenant, tenant switching, per-tenant administration, cross-tenant reporting, billing, or any tenant-facing UI. No tenant concept appears anywhere in the UI, settings or docs until a second tenant actually exists. Readiness must never cost the homelab experience anything.

**Done from the first migration, because it's cheap now and expensive later:**

- **A tenant key on every tenant-owned record:** items, products, places, people, acquisitions, coverage, cases, events, sections, field groups, external references, attachments, notification targets and the audit log. In the first releases it always holds the single default tenant.
- **Uniqueness is per tenant.** Asset tags, external references (invariant 14) and place paths are unique *within* a tenant. Today that's the same as unique across the instance. Later it means two tenants can each have a LAB00001.
- **The database enforces it too.** Foreign keys between tenant-owned tables include the tenant key (composite keys), so a record can't link to another tenant's record, even through a service-layer bug. Postgres row-level security waits until tenants are real, because with one tenant its connection-pooling and session-variable friction buys nothing.
- **The visibility rule takes the tenant as well as the principal** (invariant 11). Because every read already goes through one rule, the tenant filter lives in exactly one place.
- **Settings are split by scope now.** Instance settings: sign-in providers, base URL, backup target, mail transport. Tenant settings: locale, time zone, reference currency, asset-tag prefix and next number, which kinds use asset tags, sections, field groups, digest schedule and notification targets. Each setting is read from its scope even while there's only one tenant.
- **Principals are separate from tenants.** A sign-in belongs to the instance. Its role (administrator or user) is held in a tenant through a membership record, and there is exactly one membership per principal in the first releases. People (owners, assignees, secondary users) are tenant records, linked to a principal only if they sign in. This is what lets an MSP technician later belong to several tenants without a redesign: it takes two additive steps, a membership on each session and token, and one constraint swapped for another.
- **Scheduled work runs per tenant.** Digests, attention calculations, imports and exports loop over tenants, even though the loop runs once.
- **References resolve within the caller's tenant.** "LAB00019" in the API or MCP means LAB00019 in the caller's tenant.
- **Isolation is tested now.** The visibility test suite creates a second tenant and checks that nothing from it leaks into lists, search, exports, MCP or digests. That's a small fixture, and it's the test that catches the bugs that would otherwise surface on the day tenancy ships.

**Left open until tenancy is built:** whether products become a shared catalogue across tenants (useful for an MSP buying the same laptop model for many clients, but it leaks product names between tenants) or stay per tenant. They're tenant-scoped for now. A shared catalogue could be added as a layer on top without moving existing data.

**The cost:** one column on most tables, the tenant in a handful of constraints, and a second-tenant fixture in the tests. If an agent finds itself writing `owner_id = 1`, a "get the administrator" helper or an unscoped unique index, that's a defect named against invariant 15.

# Infrastructure inventory

## Servers stay in Devices

A server is a computer doing a job, and the job changes. ORION was a server until it wasn't, and VEGA may become a desktop again. Servers have components, drives in bays, accessories and upgrades, exactly like desktops. So Proxmox hosts, the NAS and the backup server are **Devices**, with **role: server**.

Role is dated history, like assignment. Changing a role usually goes with an assignment change, because a server tends to be assigned to a location and a desktop to a person. When a role changes, the app offers to update the assignment, but never changes it silently. ORION's timeline would read: *desktop (the owner) → server (Home)*, or the other way round. Its hardware, purchase and coverage are untouched.

Lists and the attention view can filter by role, so "servers" is still a view, just not a separate inventory.

## What Infrastructure is

**Infrastructure** is a **separate section** for standalone equipment that serves a place. It has its own navigation, lists, attention view and default categories:

- **Network:** gateway, switch, access point, modem, camera and NVR
- **Power:** UPS and PDU
- **Communications:** desk phones and ATAs
- **Smart home:** smart speakers, hubs and bridges

A switch never appears in a list of laptops, and a laptop never appears in the infrastructure view. Infrastructure items usually have a **location** as their primary assignee. That's the default when creating one, and it's why they stay out of household users' views unless someone is added as a secondary user.

## A lighter feature set

An access point doesn't need what a computer needs. Infrastructure items don't get the **system features**: no role, no build stage, no accessories or "used with" links, and no assemblies. The item page is a single page with identity, network fields, placement, assignment, coverage, cases and history. Lists are tables built for scanning many similar things, with bulk edit, and bulk add from a UniFi device list.

What it keeps, because the underlying model is shared: acquisitions (one order can still fund several access points), coverage and expiry alerts, cases and claims, places, ownership, assignment, lifecycle and the archive, and the audit log. A UniFi switch's warranty alerts like any drive's.

## Parts come from slots, not from the section

Whether something can take parts depends on the hardware, not on which section it's in. **If its product declares slots, an item can have items installed in it.** If not, the installed-parts panel never appears.

| Product | Slots | Typically installed |
| - | - | - |
| UDM Pro | 1 × 3.5" bay, 2 × SFP+ | A surveillance drive for Protect, an SFP+ module or DAC cable |
| UNAS | Several 3.5" bays | NAS drives, exactly like nas01 |
| USW Enterprise 24 PoE | SFP+ ports | SFP+ modules or DAC cables |
| U6 In-Wall, U6+ | None | Nothing, so the page stays simple |
| UPS | Replaceable battery | Battery packs, so replacements have dates and history |

Installed parts in Infrastructure behave exactly as they do in Devices. The drive in a UDM Pro gets the same coverage alerts, slot history and claim tracking as a drive in the NAS. A product's slot list can be edited or extended on an individual item when the hardware has been modified. Slot types also let the app warn (never block) when a part doesn't match, such as a 2.5" drive in a 3.5" bay without an adaptor.

The same rule applies in Devices. Slots on the motherboard, case and complete devices are what make "which bay is free?" and "does this drive fit?" answerable.

Fields come from stackable field groups rather than one fixed network schema, because a smart speaker doesn't have uplinks or PoE:

- **Network management** group: role, MAC addresses, management IP (linked to TLG-IPAM or NetBox by MAC rather than copied), firmware version, controller and site (for example the UniFi site it's adopted to)
- **Physical** relationships, available to any infrastructure item: **uplinks to** (port to port), **powered by** (a PoE port, PoE injector or UPS outlet) and **mounted in** (a rack, at a U position)
- **Telephony** group: extension and PBX, for example the PBX it registers with

Topology diagrams, VLANs and live status stay out of scope. Those belong to the controller, TLG-IPAM and the monitoring stack. Reconciling against the UniFi controller's device list (by serial and MAC) is an import, not a sync (see Homelab integrations).

Sections are a general mechanism. Devices and Infrastructure are the defaults, and an instance can add more.

# Custom fields

The aim is the typed, validated fields of general-purpose tools without the fieldset combinations.

- **Specifications belong to the product.** CPU, memory, capacity, interface and form factor describe a model, not one unit. They're typed and carry units (4 TB, PCIe 4.0 ×4, M.2 2280), so the app can calculate with them: total storage, rated TBW against observed writes, whether a drive fits a slot. A system's specification is derived from its installed parts, so ATLAS's GPU line updates when the GPU is replaced.
- **Per-unit fields belong to the item.** MAC address, IMEI, firmware version and a manufacturer service tag differ between physical units.
- **Field groups stack.** A group ("LTE", "Discrete GPU", "Network management") attaches to a section, category or product independently. A model can have several groups, so there's no "Asset with LTE and GPU" fieldset.
- **Types and validation:** text, long text, number with unit, date, yes/no, single and multi-select, URL, MAC, IP, and **secret**. Secret values are encrypted at rest, need the sensitive scope and are never included in ordinary exports.
- **Every field has a description.** The MCP interface exposes it, so Claude knows what "Device Classification" means and which values are valid.
- Fields are searchable and filterable. Core facts (dates, owner, coverage, placement) are always structured fields, never custom ones.

# Homelab integrations

Integrations stay narrow so the app doesn't turn into an integration hub. All of them are optional.

There's nothing to install alongside Serialbox: no CLI, agent or package. Every integration runs inside the app, either by calling the source's API with credentials the administrator configures, or by reading a pasted or uploaded export. Every import stores external references (invariant 14), so running it again is safe.

**Authentication.** Any standard OIDC provider: Pocket ID (passkey-only, already a supported provider for plamotrack), Authentik, Authelia's OIDC provider, Keycloak or Kanidm. Cloudflare Access or a forward-auth proxy can sit in front as an *outer* gate. The app never trusts identity headers such as `Remote-User` from a proxy: a trusted header would let anything that can reach the container log in. That's plamotrack's ingress rule, kept here.

**Outbound (cheap, M1):**

- Notifications through URL-style targets (ntfy, Gotify, email, Discord, Pushover and similar), the way Scrutiny uses Shoutrrr URIs, rather than one integration per service
- Later: an iCal feed of coverage expiries and claim follow-ups
- Webhooks for n8n and Home Assistant
- M4: a small read-only summary endpoint for dashboards (Homepage, Homarr): items needing attention and coverage ending soon

**Inbound observations (M4):** each is an import of what a source has *seen*, matched by serial or MAC, previewed and never applied automatically.

| Source | What it contributes |
| - | - |
| Scrutiny (the maintained fork) | Drive serial, host, SMART health, power-on hours and data written, compared against coverage usage limits |
| Proxmox, Unraid, TrueNAS disk lists | Which drives each host actually sees, for serial reconciliation |
| UniFi controller | Network devices with serial, MAC, model and firmware |
| Action1 first, then other RMM and endpoint tools (NinjaOne and similar) | Laptops, desktops and servers with serials and hardware summaries. Action1 is first, as a common free option for small fleets. For a business, importing from its RMM is the likely way it would adopt Serialbox at all, so every RMM connector follows the same shape: an RMM organisation maps to a tenant later, and an endpoint maps to an item through an external reference. |

For an instance whose owner already uses Claude with MCP access to those systems, reconciliation can go through MCP with no integration code in the app at all. The built-in collectors are for everyone else.

**Link, don't duplicate:** receipts can live in Paperless-ngx and be linked by document ID. Subscription coverage (AppleCare monthly) can link to its Wallos entry. Network devices link to TLG-IPAM or NetBox by MAC.

# Worked example: ATLAS

## Starting point

ATLAS is the primary gaming PC. In a general-purpose asset manager it's represented by its case (AUD 189.00, with the case's serial). Twelve component records are checked out to it, including a 45" monitor, and three accessories and two licences are assigned separately.

## Proposed representation

ATLAS is an **assembly**, and its parts form a tree. The case, motherboard, PSU and four case fans (one 140 mm and three 120 mm, each an item even if bought together) are installed in ATLAS. The processor, cooler, RAM kit, three NVMe drives and graphics card are installed in the motherboard's socket and slots, which makes "which M.2 slot is free?" answerable. If that detail isn't wanted, any of them can be installed directly in ATLAS instead, and moved into a slot later.

The monitor, the desktop speakers and a USB switch are accessories, **used with** both ATLAS *and* ORION. The two machines share the monitor through input switching, and the USB switch moves the speakers and a headset DAC between them. Those items belong to neither system's hardware cost. They're shared equipment, and a future "desk" setup would count them once.

## Cost

| Scope | AUD |
| - | -: |
| Case | 189.00 |
| Installed components (excluding the monitor) | 4,310.00 |
| **Current assembled hardware** | **4,499.00** |

The system page leads with AUD 4,499.00, with the AUD 189.00 case visible as one line of the breakdown. The monitor (AUD 1,890.00), speakers and peripherals appear under "used with" with their own costs, outside the system total. A second figure under the total, labelled "with expansions and accessories", adds them, and it's never ATLAS's cost: the same monitor is in ORION's second figure too. A tool that counts the shared monitor as part of the PC reports AUD 6,389.00 instead.

## Replacing the graphics card

A new graphics card bought on 02/03/2026 replaced the old one on 09/03/2026. A general-purpose tool needs a checkout, a checkin and a separate edit to a GPU text field, and afterwards the old card sits unassigned, with nothing recording where it went or what's planned for it.

Proposed flow: **Replace part** → pick the installed GPU → pick or create the replacement → confirm the effective date → say where the old card goes (spares, sold, given away). One operation closes the old installation, opens the new one and refreshes the derived specification and cost.

**Acceptance:** ATLAS keeps its name and history. Its configuration contains the new card exactly once. The old card is findable where it went, with its time in ATLAS intact. The cost breakdown explains the change.

# Worked example: ORION

## Starting point

ORION (LAB00019) is an M1 Ultra Mac Studio. Its original retail purchase was 14/06/2022, and Apple's 12-month warranty expired on 14/06/2023. The current owner bought it used on 18/08/2025 for AUD 2,300 through eBay. In a general-purpose tool that date lives in a note, because the purchase-date field is needed for the warranty calculation.

## Proposed record

| Fact | Value |
| - | - |
| Form | Complete device: one record |
| Original purchase | 14/06/2022 (as recorded; evidence unknown) |
| Current owner's acquisition | 18/08/2025, used, AUD 2,300 |
| Marketplace | eBay |
| Seller | Recorded separately, with seller type (business or private) |
| Manufacturer coverage | 12 months from 14/06/2022, expired 14/06/2023 |
| Statutory rights | Depends on seller type. Likely not applicable if a private individual sold it. |

The purchase view shows when the current owner acquired it and what they paid. The coverage view shows the original basis and the recorded expiry. Changing one date never forces a compensating edit elsewhere. Soldered memory, SoC and internal storage stay as specifications. The keyboard and mice are accessories **used with** ORION, and its dock is an expansion **attached to** it.

**Acceptance:** ORION shows both purchase histories, the AUD 2,300 acquisition and expired manufacturer coverage at the same time, and is honest about which of those facts are evidenced.

# Worked example: pve02 and its failed SSD

## Starting point

pve02 (LAB00024) is a Ryzen mini PC running a hypervisor, bought new on 12/02/2025 for AUD 999.00, with a 24-month warranty to 12/02/2027. Its model name says "64GB/1TB", but it now boots from a 512 GB NVMe drive bought in 03/2018, seven years before pve02 and most likely reused from an older machine. Where the factory 1 TB drive went isn't recorded.

A 4 TB NVMe drive (rated 800 TBW) was bought from Example Computers the same day for AUD 379.00. It was pve02's VM-storage drive, and its warranty runs five years or 800 TBW, whichever comes first. The timeline: timeouts from 03/09/2026, the drive dropped off on 14/09/2026, and a claim is pending. An earlier NVMe drive in the same host failed in late 2025 and was never recorded.

## Proposed representation

pve02 is a **complete device with upgrades**. Its factory 1 TB drive is a removed original part, allocation unknown. The 512 GB boot drive is a harvested item that keeps its 2018 acquisition (AUD 389.00). The 4 TB drive is installed in "M.2 slot 2 · VM storage".

Current hardware acquisition cost: 999.00 + 379.00 + 389.00 = **AUD 1,767.00**, flagged as "includes a removed original part with no allocation".

## Recording the failure and the claim

1. From pve02, select the 4 TB drive → **Record failure**. Enter first symptoms (03/09/2026) and the failure date (14/09/2026). The drive becomes *failed* and stays *installed* until removal is recorded.
2. The case shows the drive's coverage in one place: *manufacturer warranty 5 years from 12/02/2025 or 800 TBW, whichever first; bought new from Example Computers, a business, so consumer-guarantee rights may also apply; claim path: Example Computers*. The last SMART reading is shown if one was ever captured, and if not the case says so.
3. **Remove** the drive and record where it is now (a shelf, or "with Example Computers"). pve02's timeline shows the slot empty.
4. **Open a claim** against the same item, with a follow-up date, and add dated notes as it progresses (submitted, shipped, assessed, outcome).
5. pve02's timeline now shows both storage failures in this host side by side, once the earlier failure is recorded retrospectively.

## Replacement

If the retailer or manufacturer sends a replacement, it's a new item linked as *replacement for* the failed drive. Its acquisition is "warranty replacement", at no cost. It gets its own serial, and its coverage is whatever the supplier states, never an automatic fresh five years. Any shipping fee is a separate cost. The original AUD 379.00 is counted once in inventory spending, and the replacement carries it in pve02's hardware cost through its *replacement for* lineage, so pve02 still shows AUD 1,767.00 after the swap. Installing the replacement opens a new installation, which doesn't by itself mean the host or its workloads are healthy again.

**Acceptance:** from pve02 you can reach the failed drive, its purchase, its coverage terms and the claim in two clicks. The replacement keeps the history, doesn't reset coverage without evidence, doesn't double the expense, and doesn't make pve02's hardware cost drop.

# Worked example: drives in a NAS

## Starting point

nas01 holds four 12 TB NAS drives. In a general-purpose tool they're **one** component with quantity 4, bought 20/05/2024 from Example Computers at AUD 399 each (AUD 1,596). The four serials sit in one field separated by semicolons. No coverage is recorded at all.

VEGA, a Mac mini, has a four-bay USB enclosure holding a 10 TB drive and three 8 TB drives, which aren't in the inventory at all.

## Proposed representation

The NAS is a Devices system with role *server*. Its primary assignee is the Home location, so it and its drives stay out of household users' views. Each drive is an item with its own serial, installed in a named bay of the NAS (or of VEGA's enclosure, which is an expansion *attached to* VEGA). The four NAS drives share one acquisition line and one coverage *template* ("manufacturer warranty, n years from purchase"), applied to each drive individually. When one drive is replaced, only that drive's coverage and history change.

## What this enables

- "Coverage ending in the next 6 months" lists each drive by bay, not "12 TB ×4".
- When a drive throws errors, its record shows exactly which serial, bay, purchase and coverage are involved.
- **Serial reconciliation:** paste or fetch the list of serials a host actually sees (Unraid, Proxmox or `smartctl` output). The app matches them to items, then flags unknown drives (VEGA's archive disks), drives the inventory thinks are elsewhere, and recorded drives that have gone missing. Nothing is overwritten. Each discrepancy is a suggested move or a new item to confirm.

**Acceptance:** a coverage expiry for any single drive in any enclosure shows up in the digest, naming the host and bay, without anyone having written it in a note.

# Worked example: a new PC for Alex

## Starting point

A motherboard with an integrated CPU was bought on 15/08/2026 for AUD 449.00. In a general-purpose tool it's an unassigned component, because there's no way to represent a machine that doesn't exist yet. The build will be mostly Alex's, for modern games that LYRA (her laptop) struggles with. It will also be a shared family PC.

## Proposed representation

- A **system** in stage *planned*, later *building*, named when it gets its name. Its **owner** is the administrator, its **primary assignee** is Alex, its **secondary users** are Sam and Jordan, and it's **supported**.
- The motherboard is an item in stage *in hand*, already **reserved for** the build, so it doesn't show up as a free spare.
- Parts still to buy (case, PSU, RAM, storage, GPU) are a note on the build for now. Planned lines with budgets are deferred (see Scope). Parts become items when they're bought, through the normal acquisition flow, or are pulled from spares, and each is reserved for the build.
- The build page shows **spent so far**: the cost of the parts reserved for it and installed in it.
- Completing the build moves it to *in service*. Installation dates become the build date. LYRA stays Alex's, and can later move to *retired* or be handed down, keeping its history.

## Who sees it

While the PC is planned or being built, it's hidden from household users unless the administrator marks it **visible early**, so it can stay a surprise or be shared on purpose. Once it's in service, if Alex has a user account, she sees this PC, LYRA, her MacBook Air (LAB00030) and the handheld she owns, plus anything used with them. Sam and Jordan see the PC too, as secondary users. None of them see what it cost or the "spent so far" figure, which is administrator-only. Any of them can report a problem from their phone, which opens a case for the administrator.

**Acceptance:** a machine can exist and accumulate parts and spending before it's built. Parts bought for it never look like loose spares. Its owner, primary assignee, secondary users and supporter are all recorded. Each of its users can see it once it's in service (or earlier, if marked visible early) without seeing the rest of the inventory or any costs.

# Worked example: the network spreadsheet

## Starting point

Network gear has lived in a spreadsheet of 20 rows: Name, Type, Serial/MAC, Manufacturer, Retailer, Cost, Purchased, Expired and Location. Only some of it is worth carrying over:

| Kind | Rows | Recorded cost (AUD) | Carried over? |
| - | -: | -: | - |
| Network devices: a gateway, a 24-port PoE switch, a small switch and six access points | 9 | 3,860.00 | Yes, as items |
| DAC SFP+ cable | 1 | 35.00 | Yes, as a component |
| Patch panels, patch cables, keystones, blanks and a cable reel | 9 | 820.00 | No |
| Installed cable runs | 1 | 900.00 | No |
| **Total** | **20** | **5,615.00** | |

Two data problems are already visible:

- The sheet's own total says **AUD 4,415.00**. That's exactly AUD 1,200.00 short: the 24-port switch sits outside the SUM range, most likely because it was added at the top after the formula was written. A total that silently omits a row is the reason for invariant 9 (derived values show their basis).
- The **Serial/MAC** column holds MAC addresses, not serials, and the switch has neither. The coverage column is a single "Expired" date, one year after purchase for every device, so everything now reads as expired, even where retailer consumer-guarantee rights might still apply.

## Proposed representation

- The 9 network devices become **Infrastructure items**, assigned to the Home location, each with its MAC in the network-management fields. A UniFi import then adds serials, firmware and adoption details, matched by MAC.
- The gateway and the 24-port switch get their products' **slots**. The DAC cable is a component. If it links the two (the likely use), it's **installed** in one's SFP+ port, and its *connected to* link occupies the other's, so both ports show as used. SFP modules bought later go the same way.
- Patch panels, cabling, keystones, cable runs and the reel aren't imported. The import preview lists them as skipped, so nothing disappears without a decision. If an order mixed devices with these, the skipped amount can be kept as that acquisition's untracked amount, so the order still matches its receipt.
- Acquisitions group rows bought together. The 12/03/2024 order from Example Networks becomes one acquisition: two access points and the DAC cable as items, and the keystone blanks as untracked.
- Each device's coverage becomes a manufacturer-warranty record (calculated, 12 months, basis shown). The retailer and seller type are recorded on each acquisition, so consumer-guarantee rights can be shown once statutory rights arrive in a later milestone.
- The sheet is converted to the Serialbox CSV format (a one-off, by hand or with Claude) and imported through the ordinary CSV import with its preview. There's no spreadsheet-specific importer.

**Acceptance:** converted to the Serialbox CSV format, the spreadsheet imports in one previewed pass. The 10 tracked rows land as items with their acquisitions and coverage. The 10 skipped rows are listed, not silently dropped, and the sheet can be retired.

# Everyday experience

- **Home:** what needs attention, plus search. A section switcher (Devices, Infrastructure) sits at the top level of navigation.
- **Search** covers names, tags, models and serials across the current section, with toggles for all sections and for archived items. An archived result says why it's archived ("disposed: sold to Riley").
- **System page:** current composition with slots, equipment used with it, cost breakdown, coverage summary and a dated timeline.
- **Item page:** follows one object across systems, places and owners.
- **Acquisition page:** an order and every item it funded, with evidence.
- **Adding something** starts from the situation: complete device, assembled system, standalone part, accessory, expansion, batch of identical parts (each still gets its own serial), or "harvested from…". Only identity and placement are required at first. Purchases, photos and coverage can be added later, and the data-debt view keeps track of what's missing.
- **Web only, permanently.** There will be no native app. The UI is designed desktop-first, but from the first release it must work on a phone: lists, item pages, search and (from M3) report a problem have to be usable on a small screen without a separate mobile site. A mobile-specific layout, QR scanning and camera capture belong to the UI design milestone (see Scope). Until then, photos and receipts are uploaded through the web UI.
- **Common actions:** install, remove, move, move contents, replace, harvest, split a kit (from M2), attach or detach an expansion, confirm or discard a changeset, transfer ownership, start or end support, record failure, open claim, sell, retire. Each is one operation with a reviewable history.
- **For users:** a simple "my devices" view, split into "mine" (primary) and "shared with me" (secondary), with coverage status and a **report a problem** button.

Custom fields exist for unusual needs. Core dates, relationships and coverage are always structured fields, never custom fields.

## Asset tags

Asset tags work the way they do in general-purpose asset managers, because that part works:

- **Auto-increment** on or off. When on, each new record of a kind that uses tags gets the next number.
- **Optional prefix** (LAB) and a **number length with zero-fill** (5), giving LAB00033.
- **Next number** is editable. After a migration it continues from the previous tool's sequence, and imported tags are kept exactly as they are, so the physical labels keep working.
- A tag can be typed by hand, which overrides auto-increment for that record. Tags are unique within a tenant (today, the whole instance) and never reused, even after an item is disposed of. Auto-increment tags are allocated when a changeset is **confirmed**, not when a draft is created, so a discarded draft never burns a number. A tag given explicitly in a draft (an imported LAB00019, or one typed by hand) is checked for clashes when it's drafted, and held from then on. Prefix, number length and next number are tenant settings.
- **A tag is always optional, and always unique** across everything that can carry one, whatever the settings say. Nothing treats a missing tag as a problem, and a record without one can always be edited.
- **Whether a kind of item uses tags is a setting** (decided 30/11/2026). The defaults: **on** for systems (complete devices and assemblies, smartphones and tablets included, all on one sequence), and **off** for parts, accessories and expansions. A section can say otherwise for everything in it, and a category for its own items: on for a category of parts (for example, if you label NAS drives), and in Infrastructure **off** for the section and **on** for Network, so that everything else there is off. Switching tags on later fills nothing in: existing records get tags when someone gives them one.
- **Off means read-only.** No writer can set a tag on a kind whose tags are off: not the UI, the API, MCP or an import. That's what stops an assistant inventing a tag when it creates or updates a record, and auto-increment never allocates one either. A tag that was already recorded stays: it's still shown, found by search, resolved anywhere an ID is accepted, and exported, and it still holds its number. To change or remove it, switch tags on for that kind. An item with no tag shows no tag field on such a kind, and MCP says which kinds use tags, so an assistant doesn't ask for one or report one missing.

Tags are searchable everywhere, and the API and MCP accept a tag anywhere they accept an ID ("LAB00019" resolves to ORION). Printing labels belongs to the later UI design milestone.

## Data entry through MCP

The administrator's MCP access is read and write from the first milestone. The workflow that matters most is **recording a purchase from a receipt**: Claude reads the order email and writes the acquisition, with its items, products and coverage, into a **draft changeset** for review.

Keeping the inventory current is the hardest part of any inventory, so this is a core feature, not an integration.

**Draft changesets.** Drafts exist because invariant 4 forbids deleting history, and an agent will sometimes get things wrong: shipping counted twice, GST split wrongly, four items against the wrong product, a drive installed in the wrong host. So every write that **creates** records through MCP or an import goes into a **draft changeset** rather than straight into history. A changeset can hold anything: acquisitions, standalone items with no purchase record, assemblies, installations, links and backdated events.

- **Records in a changeset can refer to each other.** A drafted drive can be installed in a drafted ATLAS in the same changeset, so a whole system (or a whole migration) is drafted in one pass. Nothing outside a changeset can refer to a draft record.
- **Review is one screen.** The changeset shows everything it would create, as it would look once confirmed, with the agent's source notes (the receipt, the old tool's record).
- **Confirm all at once.** Confirming applies the whole changeset in one transaction, runs every invariant against it, and allocates auto-increment tags. If anything fails, nothing is applied and the problem is named. This is the bulk confirm: one action, not forty.
- **Discard freely.** A whole changeset, or single records within it, can be discarded before confirmation. Removing a record that others depend on (a drafted motherboard that drafted drives are installed in) shows those dependants and removes them too.
- **Drafts are invisible elsewhere.** They don't count in totals, alerts, search or users' views.
- **Changes to existing records aren't drafted.** Moving, editing or recording a failure on a confirmed record writes directly, through the audit log, and is corrected like any other history. Only creation is drafted, because only creation can leave a ghost record behind.
- In M1, confirmation happens in the UI, so there's always a human look at what an agent wrote.

**How changesets are stored.** Drafts never live in the live tables. There's no `is_draft` flag on items, acquisitions, installations or links, because then every query, unique index, cycle check and visibility predicate would have to remember to skip drafts, and one eventually wouldn't. Instead:

- A changeset is a **self-contained staging record**: an ordered manifest of operations with temporary local IDs (stored as JSONB), plus its source notes. Editing or discarding a node, or the whole changeset, only ever touches the staging record.
- **Explicit asset tags** a draft claims go into a small reservation table, so two drafts can't both hold LAB00034 and a confirmed record can't take a reserved tag.
- **Preview is a dry run.** The manifest is replayed through the ordinary service layer inside a database transaction, the result is read back for the review screen, and the transaction is rolled back. The preview is checked by exactly the same rules as the real confirm, so there's no second validation path to drift.
- **Confirm is the same replay, committed.** Auto-increment tags are allocated, external references are written, and the audit log records the changeset as the source of every record it created.
- Each operation is validated as it's added, so an agent finds out about a mistake while it's still working, not only at confirm time.

# Architecture carried over from plamotrack and TLG-IPAM

The technology stack is still open, but the lessons aren't. Both projects have already paid for these.

**Shape of the application**

- **All business logic lives in one service layer.** REST, MCP and the CSV importer are thin callers. The importer is a *third writer*, and plamotrack learned that every guard has to reach it too (plamotrack rule 1, #44). Shared predicates, one mutation path per rule.
- **One audit log of every write, from day one,** with source `ui` / `api` / `mcp` / `import` (TLG-IPAM §3.6), or `host` for a command run on the host itself, which no principal runs (added 02/12/2026, with the reference currency chosen at claim). This is separate from domain events: the audit log says who changed a *record*, while events say what happened to the *hardware*. When Claude writes through MCP, you need to be able to review what it did.
- **A write gate for read-decide-write operations.** Install, move, replace and harvest all decide from the current state of several rows, which is exactly the class plamotrack's write gate exists for (rule 7.1). Exports read one consistent snapshot (rule 7.2).
- **Money in minor units with a currency code; enums as text with CHECK constraints; domain errors, never HTTP exceptions, from services** (plamotrack rules 4–6).
- **Postgres with Alembic migrations**, as in plamotrack, rather than TLG-IPAM's SQLite with additive-only columns. This model has real constraints (one open installation per item, no cycles, history that can't be deleted) and three concurrent writers. Single-container SQLite was right for IPAM and would be the wrong economy here.
- **Tenant key and external references from the first migration** (invariants 14 and 15). Both are cheap at the start and painful to add once real data exists.
- **Import/export shape declared once**, read by export, import and the templates. That declaration *is* the published **Serialbox CSV format**: documented, versioned, and the only import path. Anyone coming from another tool converts to it. Serialbox never carries product-specific importers. Re-importing an archive is a no-op, and import never invents items, timestamps or costs (plamotrack rules 9–10).

**Reuse, don't rebuild**

- **Authentication, ingress and MCP OAuth** took plamotrack more than a dozen review rounds across M6 (owner login, personal access tokens, OIDC, MCP OAuth, rate limiting, audit telemetry). The new app should **inherit that work**. Re-deriving it is the single largest avoidable cost in this project. The proposed route is a **starter template**: a repository copied from plamotrack's auth, ingress, MCP OAuth and Compose plumbing, not a shared package. plamotrack's MCP OAuth is implemented and was hardened over M6's review rounds. TLG-IPAM's built-in OAuth server is specified in its v0.2 but not built, so there is nothing of it to copy, and per-user MCP grants (M3 here) are new work either way. With three apps on the same stack it's now clear what's genuinely common, and a copy avoids versioning one library across three repositories with different release cadences. The cost is that fixes are ported by hand, so the copied areas stay small and each one records where it came from. Multi-user and tenant-aware auth then lands in Serialbox's copy without touching plamotrack's single-owner model.
- The settings mechanism carries over, split by scope as Tenancy readiness says: the interface language (`en-AU` canonical), date style and hour cycle are instance settings, and the formatting locale, time zone and reference currency are tenant settings. The Docker Compose layout, the release gate and the docs approach (Mintlify) carry over as they are.
- The Cloudflare Zero Trust setup for MCP ("Bypass" versus "Service Auth" for the MCP route) is already documented. Follow it rather than rediscovering it.

**Ways of working**

- `AGENTS.md` (invariants and commands), a project brief kept in sync with behaviour (TLG-IPAM's "source of truth, not documentation theatre"), and a `HANDOFF.md` with a rolling window from the first commit, not after it reaches 177 KB.
- Defects are named against the invariants above, and the whole class gets swept before the instance is fixed (plamotrack "Sweeping the class").
- Placeholder domains only in code, docs and tests.

# MCP interface

MCP access is a headline feature, not an adapter. Lessons from both projects:

- **Hand-curated tools, never generated from OpenAPI.** Tools return denormalised answers. `get_system("ATLAS")` returns composition with slots, equipment used with it, coverage summary and cost explanation in one call (TLG-IPAM §5.1).
- **References by ID, with explicit select-or-create.** plamotrack's `retailer` argument resolved by name and silently created a junk retailer named after a UUID when given an ID. Here, every reference takes an ID from a search or resolve tool. Creating a new product or supplier is an explicit `new_…` block, never a side effect of a typo.
- **One argument shape across tools.** plamotrack mixed flat arguments with wrapper objects (`changes: {…}`, `tool: {…}`). Pick one convention and test it.
- **Write parity with the UI from the first release,** including backdated events and edit-after-create. These were real MCP gaps in plamotrack.
- **Sensitive fields need explicit scope.** During research for this brief, a general-purpose asset manager's licence API returned full product keys to an MCP client. Here, keys, secret custom fields and receipts sit behind a separate scope.
- **MCP sees what its principal sees.** The administrator gets read and write. Household users, when they arrive, would get read-only MCP filtered by the same visibility rule as their browser (invariant 11), possibly with **report a problem** as the one write (an open question for M3).
- **Tags and external references are references too.** Any tool that takes an item ID also accepts an asset tag or an external reference (`oldtool:asset/27`), resolved within the caller's tenant.
- **Idempotent writes and per-record bulk results.** Retries never duplicate, and one bad row never aborts a batch (TLG-IPAM bulk endpoints).

- **Changesets use the same verbs.** There are no `draft_install` or `draft_link` duplicates. Every creating or relating write tool (`record_acquisition`, `create_item`, `create_assembly`, `install`, `attach`, `link`, `record_failure` and so on) takes an optional `changeset_id`. With it, the operation is appended to that changeset's manifest and validated against the changeset so far, and it can refer to the changeset's temporary IDs. Without it, the tool acts on live records, except that tools that create records always require a changeset (see Draft changesets). Claude builds a whole ATLAS migration with the verbs it uses every day.

Indicative tool set: `search`, `get_system`, `get_item`, `attention`, `open_changeset`, `get_changeset`, `discard_changeset`, `record_acquisition`, `create_item`, `create_assembly`, `install`, `remove`, `move`, `attach`, `link`, `replace_part`, `record_failure`, `open_claim`, `update_claim`, `add_coverage`, `reconcile_serials` (preview only), `list_changes`.

# Deployment and operations

- Runs on a modest home server with Docker Compose, a relational database and as few moving parts as practical. No public internet exposure or vendor account required.
- **Distributed as Docker images run with Compose, and nothing else.** No PyPI package, CLI or installer. (The `serialbox` name on PyPI belongs to an unrelated project, which doesn't matter given this.)
- **Scheduled backups are part of the product, not a download button.** A sibling project had only a manual backup download, was never actually backed up, and was lost with a failed drive. This app's backups cover the database *and* attachments, run on a schedule to a configured target, and have a documented, tested restore. Being able to survive the failure that prompted it is part of the acceptance test.
- Attachments (receipts, photos, manuals) are core data here, so their storage backend is decided in the first release. In plamotrack that decision is still open at M7.
- Export preserves items, relationships, history, acquisitions, coverage and attachments in a documented portable format.

# Moving in from another tool

Serialbox has no product-specific importers (see Positioning). Anyone moving in brings their data one of two ways:

- **Through the Serialbox CSV format.** Convert the export by hand or with a script, then import it through the ordinary CSV import, which previews the result and lands it as a draft changeset.
- **Through an MCP-driven pass.** An assistant reads the old tool through its own connector and writes to Serialbox as draft changesets, with external references back to the old tool's IDs. Because records in a changeset can refer to each other, each system arrives whole: an assembled PC with its parts installed, a hypervisor with its harvested and failed drives, a NAS with its drives in their bays. Everything is reviewed and confirmed in the UI, and a bad mapping is discarded, not left behind as a ghost record.

Either way, the data that general-purpose tools collect is messy in predictable ways, and a migration should expect it: warranty dates written as prose in several formats (candidates for review, never verified coverage), pooled serials in one field (split into items by explicit decision), warranties recorded as components (which become coverage), assets that are really cases (which become assemblies), shared peripherals checked out to one machine (flagged for "used with" review), archive notes such as "Sold to Riley" (suggestions for a lifecycle stage, never applied automatically), previous addresses (historical sites), and per-asset specification text (moved to the product, with the original kept as a note). Existing asset tags are kept exactly as they are, so physical labels keep working, and the tag sequence continues from the old tool's next number. That holds for every kind of item that uses tags. An import is a writer like any other, so a row that carries a tag for a kind whose tags are off is refused in the preview, and it's imported once tags are switched on for that kind.

# Scope

**M1: the core model (fixes the failed-drive and NAS-drive problems)**

*Amended 27/12/2026:* M1 is built in four slices, and the first alpha is the first slice, not the whole of M1. The first slice is direct entry through the interface: reference records, items and tags, install, remove and move, acquisitions with cost, lists and search. Changesets and MCP writing follow, then coverage, claims and the remaining operations, then totals, attention, backups and the CSV format. `docs/m1.md` has the slices. Nothing below leaves M1.

- Items, products with specifications and slots, place hierarchy and people
- One record per thing: complete devices, assemblies and parts in a recursive containment tree, with accessories and expansions as forms of their own, and with planned and building stages (no planned lines or budgets)
- The four relationship kinds: containment, typed links (including port occupancy by a link), lineage and placement
- Sequential asset tags with an optional prefix, a setting for which kinds of item use them, and a last-verified date on items
- Installation history with atomic install, remove, move, move contents, replace and harvest, plus backdating
- Acquisitions with multiple lines, used purchases, seller and seller type, evidence, harvested parts and untracked amounts
- **Draft changesets** (acquisitions, items, assemblies, installations, links, backdated events) with review, all-at-once confirm and discard, used by MCP and imports, and auto-increment tags allocated on confirm. Stored as staging manifests apart from the live tables, previewed by a rolled-back dry run, with a tag reservation table
- Kits, each tracked as one item. Splitting a kit moved to M2 on 21/11/2026: until then, units that might be separated are recorded as separate items when they are bought.
- Attached expansions (eGPU docks, drive enclosures), each with its own subtotal, and one second cost figure for a system with its expansions and accessories
- Structured coverage: multiple per item, bought coverage, time limits alerted. Usage limits (TBW, hours) stored but not alerted until M4
- Failure cases, and claims as a status plus a follow-up date
- Ownership, support, assignment (primary person or location, secondary users), lifecycle stages and a searchable archive
- Current hardware cost with its working, including cost carried along warranty-replacement lineage
- Attention view (including backup health and pending changesets), digest notifications and webhooks
- The visibility rule in the service layer, with the administrator as the only principal
- Tenancy readiness: a tenant key on every tenant-owned record, per-tenant uniqueness, settings split by scope, principals held in a tenant through a membership, composite tenant foreign keys, and a second-tenant isolation test (no tenant UI)
- External references on imported records
- Responsive basics: usable on a phone, without a mobile-specific layout
- Audit log, scheduled backups, export
- REST and read/write MCP for the administrator on the shared service layer, including recording a purchase from a receipt
- OIDC and local sign-in reused from plamotrack
- The Serialbox CSV format: documented, with import (previewed, landing as a draft changeset) and export
- Not in the app: importers for other products. Moving in goes through the CSV format or an MCP-driven pass (see Moving in from another tool)

**M2: Infrastructure and custom fields**

- The Infrastructure section with its lighter feature set
- Stackable custom field groups, including secret fields
- Redistributing a cost after its purchase is recorded: splitting a kit into linked items, including while installed, and allocating part of a complete device's cost to a factory part that is removed and tracked separately
- The network spreadsheet, converted to the Serialbox CSV format and imported

**M3: household users**

- User accounts with the two roles, binding to local or OIDC identities, "my devices" view, report a problem, per-user digests
- Early-stage hiding (nothing before in service unless marked visible early) and masking of links to records a user can't see
- Open question: read-only MCP for users, with report a problem as the only write

**M4: observations**

- Serial reconciliation from Scrutiny, Proxmox, Unraid, TrueNAS and UniFi, plus pasted `smartctl` output
- RMM and endpoint import, starting with Action1, in a connector shape other RMMs can follow
- Telemetry snapshots (power-on hours, data written) against coverage usage limits, with usage policies and alerts
- Dashboard summary endpoint

**UI design milestone (timing open)**

- The overall web layout, to the administrator's own design
- Mobile layout, QR scanning, camera capture and label printing

**Later or never**

- Planned build lines with budgets, a multi-step claim workflow, an "unverified for N months" attention rule, MCP confirmation of drafts, product-specific importers (never), statutory rights as a coverage type, iCal feed, setups with combined totals, stock and consumables, cabling records, software entitlements, net outlay and estimated value, depreciation, custom roles, multi-administrator editing, multiple tenants (the model is ready; see Tenancy readiness), a native app (never), a CLI or agent (never), retailer integrations, receipt OCR, links to VMs and services, network topology

# Open decisions

| Decision | Proposed starting position | What needs discussion |
| - | - | - |
| Timing | Chosen as the next big project (21/11/2026) | How much review time it takes from plamotrack and TLG-IPAM while both are active. The agents parallelise; the owner's review doesn't. |
| Codebase origin | A starter template copied from plamotrack (auth, ingress, MCP and its OAuth, Compose), not a shared package. TLG-IPAM's built-in OAuth server is specified but not built | Which areas get copied, and how fixes made in plamotrack get ported across |
| Name and licence | **Decided (21/11/2026, visibility revised 7/12/2026):** Serialbox, at serialbox.dev (registered). Open source (MIT, as plamotrack). The repository is public from 7/12/2026, before the first alpha: the history was kept publishable from its first commit, and a private repository's CI allowance ran out. The first alpha is still the first release | Licence and alpha timing only. Known name overlaps, for reference, none of them a self-hosted inventory: serialisation libraries of the same name (GridTools, a .NET library), a supply-chain serial-number API that holds the PyPI name, and an iOS "Serial Box" app for storing serial numbers. Web-only, Docker-only distribution avoids the package and App Store clashes. |
| Role names | Administrator and user | Whether "steward" (the person who looks after things, including other people's) reads better than "administrator" in the UI |
| Products and tenancy | Tenant-scoped products | Whether a shared product catalogue across tenants is worth having once tenants exist |
| Ownership and visibility | Owning an item also makes it visible to its owner | Is that right, or should visibility come from assignment alone? |
| What users can do | Notes, photos and report a problem only | Can users edit anything else? |
| Support window | Supported flag with optional end date | Is an end date useful, or is a simple yes/no enough? |
| System identity after a rebuild | Owner chooses: keep identity and record a rebuild event | When should the app suggest a new system instead? |
| Kits | Allow kits (a RAM pair, a fan three-pack), each one item in M1. From M2, splitting retires the kit (disposition: split) and creates linked items with explicit or unknown cost allocation (see Tracking depth) | Which categories default to individual tracking (drives always)? |
| Confirming drafts through MCP | UI only in M1, so every agent write gets a human look | Whether a trusted, explicitly scoped MCP confirmation is worth adding later |
| Bundle and complete-device cost | Preserve actual transactions; allocations explicit; unknowns visible | Default policy for removed factory parts |
| Coverage certainty | Separate recorded, calculated and provider-confirmed | What evidence marks coverage confirmed or transferable? |
| Statutory rights (later) | A regional rule set, Australia first, shown as information not advice | How much to model beyond "applies or doesn't, claim against whom" |
| Which kinds use tags | **Decided (30/11/2026):** a setting for each kind. On for systems, off for parts, accessories and expansions, and a category can say otherwise (see Asset tags) | Which categories of parts, if any, get tags on a given instance (NAS drives) is that instance's choice |
| User MCP (M3) | Read-only, filtered by visibility | Should report a problem be allowed as a write? |

The concept is ready to build when six examples hold:

- ATLAS can be understood without treating its case as the computer.
- ORION keeps both purchase histories.
- pve02's failed SSD can be followed from installation through coverage and claim to replacement, without pve02's hardware cost dropping.
- Any single drive in any enclosure can warn about its coverage without a note.
- Alex's new PC can exist and collect parts before it's built, hidden from her unless marked visible early.
- The network spreadsheet, converted to the Serialbox CSV format, imports its devices and SFP parts cleanly, and lists everything it skipped.

# Revision history

The full revision notes for revisions 1 to 12 refer to the real inventory the brief was checked against, so they're kept privately. The decisions they record are all reflected in the text above.

Amendments since the freeze are dated where they were made. 27/12/2026: M1 is built in slices and the first alpha is its first slice (Scope). Building showed the foundation could absorb every session there was while nothing could be entered.