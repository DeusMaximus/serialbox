# Serialbox — UI direction

> **Status: a direction, not a specification.** This is where the interface is
> heading, agreed by the owner in a design session on 28–29/11/2026. It is expected to
> change as the screens are built: a PR that finds something doesn't work, or finds a
> better way, changes this document in the same diff and says so under Deliberate
> calls. Nothing here overrides `docs/brief.md` or a milestone spec. Where they
> disagree, the brief and the specs win, and the disagreement is listed in
> [Where the design and the model differ](#where-the-design-and-the-model-differ)
> until one side is changed.
>
> #38 brought it into line with the owner's answers of 30/11/2026: the two new forms
> and the new role are in the model, and what it says about asset tags, about what may
> be installed in what, about a record changing kind and about the second cost figure
> is now what `docs/schema.md` says.

The design session worked from the brief and the code, but not from `docs/schema.md`
in detail, so some of what it drew assumes things the model doesn't hold. Those are
kept apart from what is agreed. The document has three kinds of statement:

- **Agreed:** the principles, the visual language, the shell and the screens' layout.
- **Assumed:** behaviour a screen shows that the brief or the schema doesn't provide
  yet. Each is listed with the question it leaves.
- **Open:** not designed or not decided.

The session's mock-ups are not in the repository, because they were drawn with a real
inventory. They will be added once the screens can be generated from placeholder
data. Examples here use the brief's cast (ATLAS, ORION, pve02).

## Principles

1. **Answer first, detail on demand.** A record page opens on a short summary:
   identity, key specifications, cost, coverage and recent history. Everything else
   sits behind labelled tabs with counts. Tabs are never icon-only.
2. **Clicking opens, editing is an action.** Clicking a row in any list opens the
   record. Edit, move, remove and replace live in the row's menu or on the record
   page, never as the row's click target.
3. **Monospace is for machine values only:** asset tags, serials, slot names, dates in
   a history and money. Labels and headings are never monospace.
4. **Status is a labelled chip.** A colour never carries a meaning on its own.
5. **Plain surfaces.** No small upper-case letter-spaced labels, no gradient washes, no
   cards with a coloured left border, no emoji, no count tiles.
6. **Related to plamotrack, not a copy of it.** The shell is shared on purpose: a left
   menu, with settings, the theme switch and the signed-in user at the bottom. The
   typeface, the colours and the page patterns are Serialbox's own.
7. **Desktop-first, usable on a phone from the first release** (brief → *Everyday
   experience*). A mobile-specific layout stays in the UI design milestone.

Four more follow from the rules in `AGENTS.md`, and every screen is held to them:

8. **Unknown is shown as unknown** (rule 6). A missing cost is "not recorded", never
   0 and never a blank that reads as 0. Missing coverage is "not recorded", never
   "ended". An approximate or unknown date (rule 5) is rendered as what it is, never
   as an invented day.
9. **A derived value shows its basis** (rule 9). A specification derived from
   installed parts says so. A calculated coverage end says what it was calculated
   from. A total says what it couldn't include.
10. **Money is shown in the currency stored with it** (rule 7), and dates follow the
    instance's date style, not a fixed format.
11. **What a household user can't see isn't drawn** (rule 11). For a user there is no
    cost card, no cost column, no Purchases tab and no evidence. This is the service's
    answer rendered as given, never a filter the browser applies.

## Visual language

**Type.** Instrument Sans for the interface and JetBrains Mono for machine values.
Both are under the SIL Open Font License. They are served from the web image: the
frontend contacts no font host today (`frontend/src/index.css`), and that stays true.

**Colour, light theme.**

| Role | Value | Notes |
| --- | --- | --- |
| Ground | `#F6F4EF` | Warm off-white. |
| Surface | `#FFFFFF` | Cards and inputs. |
| Ink | `#1B1A17` | Text, primary buttons, the cost card. 15.8:1 on the ground. |
| Muted text | `#5E5A52` | 6.2:1 on the ground, 6.9:1 on a surface. |
| Border | `#E2DED4` | A card's edge. Decorative. |
| Strong border | `#D6D1C4` | A heavier card edge. Decorative. |
| Control edge | `#8F897B` | Inputs and outlined buttons. Proposed: see the note below. |
| Selected menu item | `#E9E5DA` | |
| Link and info | `#1F4FD1` on `#E4EBFC` | 5.7:1. 6.2:1 as a link on the ground. |
| Success | `#1E6B43` | In service, new. 6.5:1 on a surface. |
| Warning | `#8A4B00` on `#FBEBD3` | Ended, check. 5.8:1. |
| Danger | `#9B1C1C` on `#FBE3E1` | Failed, discard. 6.7:1. |

Every text pair clears the 4.5:1 floor that `frontend/src/lib/tokens.test.ts` holds.
**The session's strong border does not clear the floor for a control's edge.** The
test holds `--border-strong` on a surface to 3:1, and `#D6D1C4` on white is 1.5:1, so
an input or an outlined button drawn with it has an edge some people can't see. The
proposal is to keep both borders for cards and dividers, where an edge is decoration,
and to give controls their own edge: `#8F897B`, which is 3.5:1 on a surface and 3.2:1
on the ground. Outlined buttons get visibly heavier than the mock-ups drew them. That
is the cost of the floor, and the value is the lightest that clears it with a margin.

The existing tokens keep their names (`--bg`, `--surface`, `--border`, `--text`,
`--muted`, `--accent`, `--danger`, `--success`, `--warning` and the rest). The design
adds what they don't have: a tinted ground for each of info, warning and danger, and
the selected-item ground.

**Shape.** Buttons are pills: the primary is an ink fill, the secondary is outlined.
Cards have a 12 px radius and a 1 px border. An asset tag is a bordered monospace
label beside the record's name, drawn only when the record has one. The hardware cost sits in an ink card, so it stands
out without a colour.

**Theme.** Light, Dark and System, switched at the bottom of the menu. The dark
palette isn't designed. The app's default theme is dark today and the token test
holds both themes, so the tokens can't be retuned until it is.

**Icons.** Lucide, which the frontend already has.

## Shell and navigation

The side menu has the wordmark at the top (**serial**box), then Home with the count
of things needing attention, and Changesets with the count waiting for review. Three
groups follow. Settings, the theme switch and the signed-in user sit at the bottom.

- **Devices:** Systems, Phones & tablets, Parts, Accessories, Expansions.
- **Infrastructure:** from M2. Network first, then the section's other categories.
- **Records:** Orders, Coverage and claims, Locations, People, Products, Suppliers.

Groups collapse, and the collapsed state is remembered in the browser. Search sits at
the top of every page and takes a name, a tag or a serial.

- **An entry is in the menu once the list it opens exists** (#263). Until then it is
  left out, never shown disabled or empty, and a group with no entries is left out
  with them. In M1a that is the Records group's Locations, People, Products and
  Suppliers, Orders from #265, and the Devices entries and search from #264;
  Changesets arrive with M1b, Coverage and claims with M1c, and the Home count with
  M1d.
- **Search** (#264) is one box at the top of every page. It finds an item by its
  name, its asset tag or its serial, in the default section, and its results page has
  a toggle to search every section. It opens a results page, never a list that
  narrows as you type.
- **Products and Suppliers are Records entries** (#263). A product and a party each
  need a list, so that a row opens the record and its edit form, and neither is
  anything the other entries hold. **Suppliers** is the menu's name for parties, the
  brief's own word for them (rule 4's "supplier"): one record for a seller, a
  marketplace, a maker, a coverage provider or a claim counterparty. The model, the
  API and MCP keep "party", as Orders keeps "acquisition".
- **On a phone** (below 768 px) the menu is one bar across the top, with the wordmark
  and a Menu button that opens the same menu above the page and closes once an entry
  has been followed. It is one menu in the document at every width, never a second
  copy for small screens. A mobile-specific layout stays in the UI design milestone.

**What each entry lists.** Every entry opens a list ([Lists](#lists)). The entries
under Devices are views of one table, never separate kinds of record.

| Entry | Lists |
| --- | --- |
| Systems | Every assembly and every complete device, at every stage from planned to in service, except those whose role is smartphone or tablet. A device with no role, such as a printer or a UPS, is here. Servers are here (brief → *Servers stay in Devices*). |
| Phones & tablets | The same records, where the role is smartphone or tablet. |
| Parts | Every part, installed or spare, with an Installed or Spare filter that opens on Spare. |
| Accessories | Every accessory: equipment *used with* systems, such as a monitor, speakers or a keyboard, whether or not it is in use with anything. |
| Expansions | Every expansion: hardware that takes parts and is attached to a system, such as an eGPU dock or a drive enclosure, whether or not it is attached to anything. |

- **A smartphone or a tablet is a system like any other.** It has a role, parts,
  coverage and history, and it can be a server. Only the menu treats it differently:
  Systems leaves those two roles out, and Phones & tablets holds them. A phone whose
  role changes to server moves to Systems, because the role is what the menu reads.
- **An accessory is its own kind of item,** beside a complete device, an assembly and
  a part. It is like a part that can be in use with several systems at once: the
  monitor shared by ATLAS and ORION. It is recorded against the systems it is used
  with and never against a port. Which output the monitor is plugged into isn't
  tracked, and neither is a hub or a switch in between: a USB switch is one more
  accessory, used with the same systems. An accessory has no other kind of link. It is not a special device and not a special part, and it is an accessory
  from the moment it is recorded, before it is used with anything.
- **An accessory can be used with any system:** a USB drive with a laptop, a server, a
  tablet or a smartphone. **Nothing is installed in an accessory, and an accessory is
  never installed in anything.** Something that goes inside a machine is a part, and
  something that takes parts and connects to a system is an expansion.
- **An expansion is its own kind of item too.** It is like a part, with three
  differences: it is attached to a system and never installed, so it shows at the top
  level of that system's tree; it takes parts of its own whether or not it is attached
  to anything; and it never counts towards the cost of the system it is attached to.
- **A system is always at the top.** A complete device and an assembly are never
  installed in anything, so nothing under Systems or Phones & tablets is ever a row
  inside another record's tree. A blade chassis is the device, and its blades are parts
  in its slots.
- **The five kinds are the model's five forms** (schema → *One table for everything
  physical*, *What may go in what*): complete device, assembly, part, accessory and
  expansion. Smartphone is one of the model's roles. #38 added the two forms and the
  role.
- **A record never changes kind.** Nothing a record goes through moves it to another
  kind, and no ordinary edit offers it. A kind that was recorded wrongly is corrected
  on the same record, which keeps its tag, its purchase, its coverage and its history
  (schema → *A form never changes*). The correction is refused while something depends
  on the old kind, and it says what. The flow for that isn't designed. What does change
  is a role, so a phone that becomes a server moves from Phones & tablets to Systems
  and is the same record.
- **Orders** is the menu's name for acquisitions. The model, the API and MCP keep
  "acquisition". It is shown only to a principal who may read costs, an administrator
  (rule 11): a user would find an entry whose every read is refused (#265).

**Empty entries.** Four entries always show, because every inventory is expected to
use them: Systems, Parts and Accessories under Devices, and Network under
Infrastructure. Any other entry under those two groups is left out of the menu while
it would list nothing: one household doesn't track phones, another has no media
devices.

- Each group ends with a "+ n empty" link that reveals its hidden entries in a muted
  style, and a "Hide empty" link that puts them away again. What it reveals isn't
  remembered (#264).
- **Each Devices entry shows its count,** from `GET /item-counts`. While the counts
  are unknown (still loading, or unreadable) nothing is hidden: unknown is not zero
  (rule 6). The entry whose list is open is never hidden, even when it is empty, so
  following a link to an empty list never takes the entry out of the menu (#264).
- An entry can be set to show even when empty. Where that choice is stored isn't
  decided (see [Where the design and the model differ](#where-the-design-and-the-model-differ)).
- Adding an item always offers every kind, so a hidden entry never stops something
  being recorded.
- An entry holding only archived items counts as empty (rule 10: they are one toggle
  away, not in the default lists).
- Whether the Records entries ever hide isn't decided. They always show for now.

## Screens

Each screen names where its behaviour comes from. The layout is agreed; the behaviour
is the brief's and the specs'. The session's mock-ups are a guide to layout, not a
record of how any machine is built: where one drew something the model wouldn't hold,
this document describes what the model holds.

### Lists

The session didn't draw a list. What is agreed is what one holds. The layout below is
the one #263 built for the Records lists, and the Devices lists start from it.

- **A row is one link:** the record's name, one muted line of facts under it (a
  place's parent path, a product's maker and model number), and its chips at the end
  (a place's kind, "Signs in", "Archived"). A table's columns don't fit a phone, and a
  link per cell is a keyboard stop per cell. The record page holds the actions.
- **A filter box and a "Show archived" toggle** sit above the rows. The filter narrows
  the rows already read, every word anywhere in the row's text, and sends nothing. An
  empty list says that archived records are left out when they are. A list of records
  that cannot be archived, such as Orders (an acquisition is corrected, never
  archived), has the filter and no toggle (#265).
- **The Records lists are read whole,** every page of the API's, because a household
  has tens to hundreds of people, places, makers and models, and a place's path needs
  every place. **The Devices lists are read a page at a time** (#264), with "Show
  more" for the next, because an inventory can hold thousands of items. Their filter
  box asks the server, by name, tag or serial, and has no "Show archived" toggle in
  M1a: nothing in M1a can archive an item (retiring and disposing are M1c's), so the
  toggle would reveal nothing. It arrives with them.
- **A Devices row** (#264) is the item's name, its tag beside it, and one muted line:
  its product (when the item has a name of its own), its serial, and where it is ("M.2
  slot 2 of Example board, in ATLAS", or a loose item's place and position). Its stage
  is a chip unless it is in service. Parts opens on Spare, with Installed and All.
- **An item with no name is called by its product, else its tag, else its kind**
  ("Part, no name"), in every list, tree, picker, history row and heading (#264).

- **Every menu entry opens a list of its records.** Systems shows every system owned
  or being built, and a build in the planned or building stage shows its stage as a
  chip.
- **One row per record, and clicking a row opens it.** Actions are in the row's menu
  (principle 2).
- **Archived records are left out, one toggle away,** and an archived row says why it
  is archived (rule 10).
- **A list never mixes sections** (rule 12).
- **Lists can filter by role** (brief → *Servers stay in Devices*), so "servers" is a
  filter on Systems, not an entry of its own.

### System page

Brief → *Everyday experience*, System page. Schema → *Lineage and cost*,
*Expansions, shared equipment and builds*.

- **Header:** the name, the asset tag if it has one, the lifecycle stage as a chip, a
  one-line description, then the actions: Install part, Replace part, and a menu for
  the rest. M1a (#264) has Install part and Edit; Replace part is M1c's.
- **Facts row:** primary assignee, owner, place, built date, support and role. M1a
  (#264) shows the assignee, the owner and the place: nothing in M1a records a role or
  support, and the built date is a derived fact nobody has defined, so they wait for
  the slices that record them.
- **Tabs:** Overview, Parts, Used with, Coverage, Purchases, History, Files, each with
  its count. M1a (#264) has Overview, Parts, Purchases (#265's) and History; the others
  arrive with what they show. A count that is not known yet is drawn as nothing, and a
  history longer than a page as "…", never as a number it isn't.
- **History** (#264) is newest first by when it happened, with an undated event
  after the dated ones, and says when each was recorded (rule 5). A system's history
  includes what happened to its parts while they were in it, each row naming the
  part. A record the reader cannot see is said to be hidden (rule 11).
- **Overview, main column:** "At a glance", the specifications derived from the
  installed parts and labelled as derived. Below it, Coverage and Recent history side
  by side. M1a (#264) has the item's facts and Recent history: derived specifications
  and Coverage are later slices'.
- **Overview, narrow column (300 px):** the photo, the hardware cost and the
  used-with equipment. M1a (#264) has the item's own cost card (#265's), which for an
  assembly says it has no cost of its own; the hardware cost below is M1d's.
- **The cost card** leads with the system's own hardware cost (ATLAS: AUD 4,499.00)
  and breaks it down (case 189.00, installed parts 4,310.00). **That figure is the
  system's cost,** and it is the one used wherever a single cost for the system is
  wanted. Expansions and accessories never change it.
- **Below it, one second figure, "with expansions and accessories":** the system, each
  attached expansion with its own subtotal, and each accessory used with it. It is
  labelled as a second figure and never replaces the first. A laptop on a dock with
  its own graphics card, at a desk with a monitor, shows what the whole arrangement
  cost, and the laptop still has its own cost.
- **The second figure shows what it is made of** (rule 9), and marks each accessory
  that is also used with another system. It is never shown as a column in a list and
  never added up across systems, because a shared monitor is in the second figure of
  every system it is used with (rule 8).
- The card links to the working. When a part's cost is unknown it says how many parts
  each figure leaves out.

**Asset tags** (schema → *Which kinds use tags*). A tag is optional everywhere, and no
screen treats a missing one as something to fix. Whether a kind of item uses tags is a
setting: on for systems, off for parts, accessories and expansions, and a section or a
category can say otherwise.

- **A record with a tag always shows it,** whatever the setting for its kind says.
- **A record with no tag shows a tag field only where its kind uses tags.** Elsewhere
  there is no empty field, on the page or in the edit form.
- **Where a kind doesn't use tags, a tag that was recorded is read-only,** and the
  page says that tags are switched off for that kind and where to switch them on.
- **The setting is in Settings, with the tag prefix and the next number.** Switching it
  on fills nothing in.

An Infrastructure item's page is a single page with no tabs (brief → *A lighter
feature set*). Its design is M2's.

### System page: Parts tab

Schema → *The tree*, *Slots*, *What's in ATLAS?*.

- **Tree view, the default:** one row per item, indented by containment. Columns:
  part, slot, serial, acquired, coverage, cost, and the row's menu. The hardware cost
  total is the last row. M1a (#264) draws the part, its slot and its serial, with Move
  and Remove as two buttons on the row, which stay usable on a phone; acquired,
  coverage, cost and the total are the slices that hold them (M1c, M1d). Each node's
  children follow it, in the order of its slots.
- **One row per item, even for identical parts.** ATLAS's three 120 mm fans are three
  rows, told apart by their slots.
- **The tree is the containment tree as recorded.** A slot belongs to the item it is
  on, so a part in one of the case's mounts is installed in the case and sits under
  it, and a part installed straight into the assembly has no slot. Neither view
  implies a parent the data doesn't have.
- **An attached expansion is in the tree,** not under Used with. NOVA's eGPU dock is a
  row at the top level, beside the system's own top-level parts, with the graphics
  card under it. It is shown against the system and not against the port it is
  plugged into. The row is marked as attached, and its cost is its own subtotal: the
  tab totals the system's own hardware, then each expansion, and never folds an
  expansion into the first figure (rule 8). The second figure, with the accessories,
  is on the cost card.
- **Free slots are shown,** with a shortcut to install into one. A part whose product
  lists no slots says that its free slots will appear once the product lists them.
  M1a (#264) draws each free slot under its item with "Install here", and says of the
  page's own item when it has no slots that parts still install into it (slots are
  optional, rule 1).
- **Install, Move and Remove** (#264) each open a form above the tree. Install takes a
  spare part found by name, tag or serial, an item of the tree or one found by search,
  a slot, and when it happened; Move the same without the part; Remove a place, a
  position and when. A refusal from the service, such as an occupied slot or a loop, is
  said beside the button in the catalogue's words. An answer that never arrived says
  the outcome is unknown, links the item in a new tab, and is never sent again.
- **An item page for a part, an accessory and an expansion** (#264) has the same
  header, Overview, Purchases and History as a system's. A part's Overview leads with
  where it is installed (the slot, the item and the system, with Move and Remove) or
  that it isn't (with Install). An expansion has a Parts tab, and so does a part with
  slots or something installed in it; a drive has none, and an accessory never does.
- **Layout view:** the same tree drawn as nested boxes, each slot a cell.
- **Show removed parts:** a "Previously installed" list with each part's slot, when it
  was removed, what replaced it and where it is now.

### Reference records: pages and forms

Built by #263. Schema → *Reference records*, *What counts as a correction*; `docs/m1.md`
→ the conventions.

- **A record page** has the record's name with its chips, Edit and Archive (or
  Restore), and its facts as label and value. A value nobody recorded says "Not
  recorded" (rule 6). An archived record says since when, and that what refers to it
  still does. A person who signs in isn't offered Archive: their sign-in keeps its
  link (S12).
- **A product's page lists its slots,** one row each with its name and type in
  monospace, and adds, edits and archives them in place.
- **An edit form says which kind of change it is making.** A changed name asks, before
  it is sent, whether the record has a new name (a rename) or the name was recorded
  wrongly (a correction), with nothing preselected. A correction, whether of a name, a
  place's kind, a product's maker or model number or a slot's type, asks for a reason
  and names the facts it corrects. Filling in a fact nobody recorded asks for nothing.
  The form sends only the fields the person changed: changed by their input (typing,
  pasting, clearing, picking an option), never by focusing and leaving a control, which
  can rewrite a stored line break or show a value it has no option for. A field typed
  into and put back is not sent either. What a field becomes is sent as the server
  would store it; whether it was changed, and whether that is a correction, is judged
  against the record as it was stored.
- **A product's end of life** is chosen as not recorded, a day, or some time between
  two days, and shown the same way, never as an invented day (rule 5).

### Orders: the list, a receipt's page and its forms

Built by #265. Schema → *Acquisitions*, *Money*, *Where an item's cost comes from*;
`docs/m1.md` → *Acquisitions and item cost*.

- **The list** has a row per receipt: the seller ("Seller not recorded" when none
  was), the date, the order reference and the currency, with the kind as a chip.
  It is read whole, as the Records lists are, and has no archive toggle.
- **A receipt's page** has its facts as label and value, then its lines in the order
  entered. Each line shows its kind, its description and its amount in the receipt's
  currency, and under it the snapshot, labelled "Converted when entered", when one was
  recorded. An item line lists the items it paid for with each one's share, and what
  it leaves unallocated when that is not zero. Nothing is added up: totals are M1d's.
- **An amount is the server's decimal text in its stored currency** (rule 7), grouped
  for the reader's locale and never re-scaled or converted in the browser. An unknown
  amount or share says "Unknown" and why, never 0 or a blank (rule 6).
- **Recording a receipt** is one form: the kind (a purchase, a gift or a trade; a
  warranty replacement and a harvest are recorded where the item's history is), the
  currency, a date as not recorded, a day or some time between two days, the seller
  and marketplace, then its lines. An item line names the items it bought, each a new
  item or one already recorded, picked by its tag or ID and shown by name before it is
  saved. Search-based picking waits for search (#262). A share is asked for only
  when a line pays for more than one item; a blank one stays unknown.
- **A conversion is offered only into the reference currency,** and only when it can
  be: never when the reference currency is the receipt's own, is not yet chosen, or is
  one the server cannot render. The form then says why instead of offering it. A
  snapshot recorded under an earlier reference currency is shown in its own currency,
  never in the conversion field under today's: one entered there replaces it, as a
  correction.
- **Correcting a receipt** follows the edit-form rule above: only changed fields are
  sent, and a reason is asked for only when a known fact is changed or cleared. A
  receipt's currency is not corrected from the header form: correcting it means
  re-entering every known figure, and that flow isn't designed. Lines are added with
  Add lines and corrected one at a time; removing a line or a share is not offered.
- **A write whose answer is lost is never sent again, and nothing is concluded
  from it.** Neither a new receipt nor an append carries a key the server could
  recognise a copy by, so a second send while the first is still on its way records
  it twice. Reading the receipt back can't settle it either: another writer's
  identical lines look the same as this form's, and a request the gateway gave up
  on can still be waiting for the write gate, which a read doesn't take. So after
  a lost answer to Record order or Add lines the form says the outcome is unknown,
  keeps the draft, and links Orders or the receipt in a new tab, so the draft stays
  where it is while the person looks. It never says saved or not saved, never moves
  on by itself, and offers no way to send again. If what was sent isn't there, the
  person records it from a new form. Two writers can still each add the same line:
  a retry is the person's, made after looking, until the server can recognise a
  repeated request.
- **A conversion belongs to the currency it was typed under.** The reference currency
  can change while a form is open. A conversion typed before the change is set aside
  with a notice, never sent or shown under the new code, and the field is empty under
  it. Until a new figure is typed, the entry is kept with the currency it was typed
  under: if that currency is offered again, the figure comes back as it was.
- **An item's own cost and its Purchases tab** are components ready for the item and
  system pages (#264): the cost with its basis and a link to its receipt, and a card
  per receipt with that item's shares. Neither is shown to a principal who cannot read
  costs.

### Home

Brief → *What needs attention*. Schema → *Attention, notifications and the audit log*.

- **Until M1d it is a placeholder** (#263) that says what will be there and links to
  the lists the menu holds. It shows no count and no backup status it cannot know.
- It answers one question, "what needs you?", with a section filter (All, Devices,
  Infrastructure) and the coverage window.
- **The coverage window is the tenant's setting,** shown here because this is where
  its effect is seen. Changing it changes what the digest sends too, and the control
  says so.
- **Home is designed for one tenant.** It needs designing again if Serialbox ever
  serves more than one: a Home for each, and whatever sits above them. Nothing here
  is built towards that.
- **Now:** failed hardware with no case, unresolved cases, claims due a follow-up,
  coverage ending, drafts waiting for review, and backups that failed or are overdue.
  Each card says what, where and why, with one main action. "Where" is the full path:
  "M.2 slot 2 of pve02". Acknowledge and Snooze are on the card.
- **Gaps to close:** the data-debt view. Items with no coverage, no acquisition or no
  cost, grouped where the gap is shared ("4 drives in nas01 have no coverage"), each
  with one action that closes it.
- **The menu's Home count is the Now list.** Gaps aren't counted, so the count can
  reach zero while there is still data to fill in.
- **Narrow column:** builds in the planned and building stages with what has been
  spent so far, recently viewed records, and backup status as one quiet line that
  moves into Now when a backup fails.

### Changeset review

Brief → *Data entry through MCP*. Schema → *Changesets*.

The layout below is agreed. **The screen's behaviour isn't specified yet.** The
session drew several things the changeset manifest can't do as it stands, and they
are better settled together than one at a time. [Changeset review: what to
settle](#changeset-review-what-to-settle) lists them, each with a proposal.

- **Header:** the changeset's title, a Draft chip, where it came from, "nothing here is
  live until you confirm", **Discard changeset** and **Confirm N records**, where N
  follows the draft as it is edited.
- **Check these first:** anything that blocks confirmation, then the things worth a
  look before confirming. Only a refusal from the dry run blocks. The rest is
  advisory: confirming accepts the changeset as shown.
- **As it will look:** every record the changeset would create, in the Parts tab's
  tree, from the dry run. Each row can be discarded.
- **Discarding a record shows its dependants first** ("7 records are installed in it
  and will be discarded too"), which the brief requires.
- **Editing opens a side panel in place of the narrow column,** so the review stays on
  screen. A change is saved to the draft and checked at once.
- **Narrow column:** what confirming does (the count of each kind of record, in one
  transaction), the asset tags the draft holds, and the source notes with the external
  references.

## Where the design and the model differ

Each of these is something a screen showed that the brief or `docs/schema.md` doesn't
hold. None is settled. The issue that builds the screen settles it, in the spec or
here.

**Answered, and no longer in this list.** Four items that were here are settled by the
owner's answers of 30/11/2026, and #38 put them in the brief and the schema spec: what
the accessory form changes, what the expansion form changes, what may go in what
(schema → *What may go in what*), and a cost that includes accessories, which is now
the one second figure (schema → *Expansions, shared equipment and builds*). The
numbers below start again at 1.

**The menu**

1. **One menu or a section switcher.** The brief puts a section switcher at the top of
   navigation, and search covers "the current section" (brief → *Everyday
   experience*). The design shows both sections as groups in one menu. With one menu,
   what search's "current section" is needs saying (rule 12). In M1a there is one
   section, and search (#264) covers the default one with a toggle for every section;
   what "current" means once Infrastructure exists is M2's.
2. **Infrastructure's entries.** The design listed Network, Power, Telephony, IoT &
   smart home, Cameras, Printers and Media devices. The brief has four default
   categories, puts cameras under Network, and names neither printers nor media
   devices. These are default categories, so the difference is in the seed data, and
   it is M2's. Its tag defaults are the owner's: on for Network, off for the rest.
3. **Where "always show this entry" is stored.** Nothing stores it. The Devices
   entries aren't rows in any table, and the Infrastructure entries are categories. It
   is also undecided whether the choice belongs to the inventory or to each person who
   signs in. The session's third setting, "never show", isn't carried over: an entry
   that has items and is hidden from the menu has no clear use yet.
4. **"Orders" holds things that aren't orders.** An acquisition can be a gift, a
   trade, a warranty replacement or a harvest from another machine. The design's type
   filter had no entry for a harvest.

**Home**

5. **Ended coverage.** The attention rule is `coverage_ending`, inside the window. The
   design keeps coverage that has already ended in Now until it is acknowledged.
   Whether the rule covers an end that has passed is M1's to say.
6. **Recently viewed** has no table. Kept in the browser it needs none, and it is
   then per browser, not per person.

**Not in the brief**

7. **A command palette** (⌘K) that finds records and menu entries. Proposed.

### Changeset review: what to settle

These four belong to one piece of work: a short spec of how the review screen
behaves, written before M1 builds it. Each proposal is a starting point for that, not
a decision.

1. **Where the notes under "Check these first" come from.** The session drew notes
   such as "coverage read from the old tool, not verified" and "one record became
   three". The manifest has operations, skipped rows and one `source_notes` text, and
   nothing attaches a note to a record. *Proposed:* two sources. The writer (an agent
   or the importer) may attach a note to an operation, saying what it guessed or
   changed. The dry run adds the ones the service can see for itself: a coverage end
   that is recorded and not calculated, a cost left unknown, a slot whose type doesn't
   match the part. Only the first needs a change to the manifest.
2. **"Looks right".** It is a tick against an advisory note, and confirming never
   depends on it. *Proposed:* store it in the draft beside the note, as an edit to the
   draft like any other, so a review can be left and picked up. If that isn't worth a
   manifest change, drop the button: a tick that is lost on reload is worse than none.
3. **"Mark as confirmed (I have the evidence)".** A coverage's end has three bases:
   recorded, calculated and provider confirmed, and the last needs a note saying why.
   There is no "the owner checked it" state. *Proposed:* drop the checkbox. The panel
   shows the basis as it is and lets it be edited like the dates; choosing *provider
   confirmed* asks for the note. Evidence is a file attached to the draft, which the
   schema already has.
4. **Discarding one record, and undoing it.** Today a discard edits the record and
   everything that depends on it out of the manifest, so nothing is left to restore,
   and a mistaken click on a motherboard loses every part in it. The session drew
   discarded rows crossed out, with an Undo. *Proposed:* a discard marks the operation
   in the manifest. The replay skips it, the row stays on screen as Discarded and can
   be restored, and confirming leaves it out for good. That changes a sentence in the
   schema spec (*The manifest*), and "discarded completely" still holds, because the
   draft's contents go with the changeset either way.

One more is the model's and the session didn't draw it: **the draft changed while it
was being read.** An edit that names a stale `revision` is refused, and the agent that
wrote a draft may still be adding to it. The screen needs that state.

## Open

- The dark palette.
- Whether the control edge proposed under [Visual language](#visual-language) is the one to use.
- How the changeset review screen behaves ([what to settle](#changeset-review-what-to-settle)).
- Whether the frontend adds headless, accessible primitives (Radix or React Aria) for
  tabs, menus, dialogs, side panels and the tree. They carry no styling, so they don't
  change the look. They are a new dependency, so adding one is a stack decision
  (`AGENTS.md` → Stack).
- The "adding something" flow beyond the one form #264 built, which offers every
  kind and a tag field where the kind uses tags. The item pages are #264's
  ([System page](#system-page)), the acquisition page #265's
  ([Orders](#orders-the-list-a-receipts-page-and-its-forms)).
- Correcting a receipt's currency, which re-enters every known figure.
- The flow for correcting a kind that was recorded wrongly, and how it shows what is
  in the way (schema → *A form never changes*).
- How a total in more than one currency is drawn. An approximate date is drawn as its
  two bounds and an unknown one as "Not recorded", as a product's end of life is.
- The household user's view (M3).
- The mobile layout, QR scanning, camera capture and label printing (the UI design
  milestone).
- The brief's Scope keeps "the overall web layout, to the administrator's own design"
  in the UI design milestone, timing open. M1's screens follow this direction, so
  that line is at least partly answered. The brief is not edited here.
