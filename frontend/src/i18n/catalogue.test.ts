/** The catalogue gate, in three layers:
 *
 *  1. Each validator is proven against inline bad fixtures: standing negative
 *     controls, so "the shipped files pass" can only be green because the files
 *     are right, not because a check went soft.
 *  2. The shipped manifest and every shipped catalogue pass every check, and an
 *     `enabled` language must cover 100% of en-AU's keys.
 *  3. What the compiler cannot see: dynamic lookups (enum → label) are driven
 *     through every runtime member, and the i18next behaviours the app relies
 *     on (interpolation, plural selection, en-AU fallback) are pinned.
 *
 *  Compile-time typing (src/i18n/i18next.d.ts) already refuses a typo in a
 *  static `t("...")` literal; this file owes the rest.
 */
/// <reference types="node" />
// Node's fs, as tokens.test.ts reads the stylesheet: the
// duplicate-key check needs each catalogue's text, which no import keeps.
import { readFileSync, readdirSync } from "node:fs";

import { describe, expect, it } from "vitest";

import {
  ACQUISITION_CONDITIONS,
  ACQUISITION_KINDS,
  ARRIVAL_STAGES,
  COST_REASONS,
  DATE_STYLES,
  DEVICE_ENTRIES,
  HOUR_CYCLES,
  ITEM_CONDITIONS,
  ITEM_FORMS,
  ITEM_STAGES,
  LINE_KINDS,
  PARTS_FILTERS,
  PLACE_KINDS,
  SELLER_TYPES,
} from "../api/types";
import {
  conditionLabel,
  formLabel,
  kindLabel,
  lineKindLabel,
  sellerTypeLabel,
  stageLabel,
} from "../components/purchases/text";
import { formatNumber } from "../lib/format";
import { counted, fieldLabel, placeKindLabel } from "../lib/labels";
import { resetFormatPreferences, setFormatPreferences } from "../lib/presentation";
import { conditionText, stageText } from "../pages/devices/labels";
import apiErrorCodes from "../lib/__fixtures__/api-error-codes.json";
import containmentRules from "../lib/__fixtures__/containment-rules.json";
import registeredRules from "../lib/__fixtures__/registered-rules.json";
import { camelizeKey } from "../lib/apiError";
import enAU from "./catalogues/en-AU.json";
import i18n, { manifest } from "./index";
import { CATALOGUES as REGISTRY } from "./registry";
import {
  catalogueProblems,
  compareToSource,
  duplicateKeys,
  flattenCatalogue,
  placeholderNames,
  pluralCategories,
  summarize,
  validateManifest,
} from "./validate";

/** THE registry: the same map i18next's resources are derived from
 * (src/i18n/registry.ts), widened for indexing by manifest tag. Validating the
 * runtime's own source list is the point: a test-only copy of it is how a
 * language passes every gate while the runtime never loads it. */
const CATALOGUES: Record<string, unknown> = REGISTRY;

const flatten = (raw: unknown) => {
  const { entries, problems } = flattenCatalogue(raw);
  expect(problems).toEqual([]);
  return entries;
};

describe("the validators refuse what they must (standing negative controls)", () => {
  it("an empty or whitespace-only value", () => {
    expect(flattenCatalogue({ a: "" }).problems).toEqual(['"a" is blank']);
    expect(flattenCatalogue({ a: "   " }).problems).toEqual(['"a" is blank']);
    expect(flattenCatalogue({ a: "\n\t" }).problems).toEqual(['"a" is blank']);
    // Whitespace *around* content is content — byte-preserved, not judged.
    expect(flattenCatalogue({ a: " · " }).problems).toEqual([]);
  });

  it("a separator inside a key segment", () => {
    expect(flattenCatalogue({ "a.b": "x" }).problems).toEqual([
      'key segment "a.b" contains a separator character',
    ]);
    expect(flattenCatalogue({ "a:b": "x" }).problems).toHaveLength(1);
  });

  it("a non-string leaf and a non-object root", () => {
    expect(flattenCatalogue({ a: 3 }).problems).toEqual(['"a" is not a string or group']);
    expect(flattenCatalogue(null).problems).toEqual(["catalogue root is not an object"]);
  });

  it("nesting past three levels", () => {
    expect(flattenCatalogue({ a: { b: { c: { d: "x" } } } }).problems).toEqual([
      '"a.b.c" nests deeper than 3 levels',
    ]);
  });

  it("unbalanced braces and a non-camelCase placeholder", () => {
    expect(placeholderNames("{{name} missing").problems).toEqual(["unbalanced {{ }} braces"]);
    expect(placeholderNames("{{Name}}").problems).toEqual([
      'placeholder "{{Name}}" is not a camelCase name',
    ]);
  });

  it("a bare key colliding with its plural forms", () => {
    const entries = flatten({ n: "x", n_one: "y", n_other: "z" });
    expect(catalogueProblems(entries, "en-AU")).toContain('"n" exists both bare and plural-suffixed');
  });

  it("a key declared twice in one object, which the parser swallows", () => {
    // The second wins and nothing downstream can tell: the parsed catalogue is
    // well-formed. Same name in two different objects is not a duplicate.
    const text = '{ "items": { "addedOn": "Added on", "n": "x", "addedOn": "Added {{date}}" }, "home": { "addedOn": "y" }, "list": [{ "a": 1 }, { "a": 2 }], "items": {} }';
    expect(JSON.parse(text).items).toEqual({});
    expect(duplicateKeys(text)).toEqual(["items.addedOn", "items"]);
    // A quote or a brace inside a value is not structure.
    expect(duplicateKeys('{ "a": "say \\"a\\": {", "b": "}", "c": { "a": "fine" } }')).toEqual([]);
  });

  it("an incomplete plural set for the language", () => {
    const entries = flatten({ n_one: "y" });
    const problems = catalogueProblems(entries, "en-AU");
    expect(problems).toEqual(['"n" has plural forms [one] but en-AU needs [one, other]']);
  });

  it("a key the source catalogue does not know", () => {
    const source = summarize(flatten({ a: "x" }));
    const target = summarize(flatten({ a: "x", rogue: "y" }));
    expect(compareToSource(source, target).problems).toEqual([
      '"rogue" is not a key en-AU knows',
    ]);
  });

  it("a placeholder set that drifted from the source", () => {
    const source = summarize(flatten({ a: "hello {{name}}" }));
    const target = summarize(flatten({ a: "bonjour {{nom}}" }));
    expect(compareToSource(source, target).problems).toEqual([
      '"a" placeholders [nom] differ from en-AU\'s [name]',
    ]);
  });

  it("a bare key where the source is plural", () => {
    const source = summarize(flatten({ n_one: "{{count}} x", n_other: "{{count}} xs" }));
    const target = summarize(flatten({ n: "{{count}} x" }));
    expect(compareToSource(source, target).problems).toContain(
      '"n" is plural in en-AU but not here',
    );
  });

  it("coverage counts missing base keys", () => {
    const source = summarize(flatten({ a: "x", b: "y", n_one: "z", n_other: "zs" }));
    const target = summarize(flatten({ a: "x" }));
    const { missing, coverage } = compareToSource(source, target);
    expect(missing.sort()).toEqual(["b", "n"]);
    expect(coverage).toBeCloseTo(1 / 3);
  });

  it("a manifest without en-AU, or with it disabled", () => {
    expect(validateManifest({ languages: [] })).toContain("en-AU is missing from the manifest");
    expect(
      validateManifest({
        languages: [{ tag: "en-AU", nativeName: "English", direction: "ltr", enabled: false }],
      }),
    ).toContain("en-AU must stay enabled and ltr");
  });

  it("a malformed manifest entry", () => {
    const entry = { tag: "en-AU", nativeName: "English (Australia)", direction: "ltr", enabled: true };
    expect(validateManifest({ languages: [entry, { ...entry, tag: "EN-au" }] })).toContain(
      '"EN-au" is not written in its canonical form',
    );
    expect(validateManifest({ languages: [entry, { ...entry, tag: "not a tag!" }] })).toContain(
      '"not a tag!" is not a valid BCP 47 tag',
    );
    expect(validateManifest({ languages: [entry, { ...entry, direction: "lrt" }] })).toContain(
      '"en-AU" direction must be "ltr" or "rtl"',
    );
    expect(validateManifest({ languages: [entry, entry] })).toContain('"en-AU" is listed twice');
    expect(validateManifest({ languages: [{ ...entry, nativeName: " \t " }] })).toContain(
      '"en-AU" has no native name',
    );
  });
});

describe("the shipped manifest and catalogues pass", () => {
  it("the manifest is valid", () => {
    expect(validateManifest(manifest)).toEqual([]);
  });

  it("every manifest language ships a catalogue and vice versa", () => {
    const tags = manifest.languages.map((entry) => entry.tag).sort();
    expect(Object.keys(CATALOGUES).sort()).toEqual(tags);
  });

  it("every registered catalogue is loaded into the runtime", () => {
    // The registry feeds i18next's resources by derivation; this holds if that
    // derivation is ever replaced with a hand-written list again.
    for (const tag of Object.keys(CATALOGUES)) {
      expect(i18n.hasResourceBundle(tag, "translation"), tag).toBe(true);
    }
  });

  it("no catalogue or manifest declares a key twice", () => {
    const files = [
      new URL("./manifest.json", import.meta.url),
      ...readdirSync(new URL("./catalogues/", import.meta.url))
        .filter((name) => name.endsWith(".json"))
        .map((name) => new URL(`./catalogues/${name}`, import.meta.url)),
    ];
    // Every registered catalogue is a file here, or this looked at too few.
    expect(files.length).toBeGreaterThanOrEqual(Object.keys(CATALOGUES).length + 1);
    for (const file of files) {
      expect(duplicateKeys(readFileSync(file, "utf8")), file.pathname).toEqual([]);
    }
  });

  it("every catalogue is structurally sound for its language", () => {
    for (const [tag, raw] of Object.entries(CATALOGUES)) {
      const { entries, problems } = flattenCatalogue(raw);
      expect(problems, tag).toEqual([]);
      expect(catalogueProblems(entries, tag), tag).toEqual([]);
      expect(entries.size, tag).toBeGreaterThan(0);
    }
  });

  it("an enabled language covers 100% of en-AU", () => {
    const source = summarize(flatten(enAU));
    for (const entry of manifest.languages) {
      const { problems, coverage } = compareToSource(
        source,
        summarize(flatten(CATALOGUES[entry.tag])),
      );
      expect(problems, entry.tag).toEqual([]);
      if (entry.enabled) expect(coverage, entry.tag).toBe(1);
    }
  });
});

describe("dynamic keys resolve for every runtime enum member", () => {
  it.each(DATE_STYLES)("date style %s has an option label", (style) => {
    const label = i18n.t(`dateStyle.${style}`);
    expect(label).not.toBe("");
    expect(label).not.toContain("dateStyle.");
  });

  it.each(HOUR_CYCLES)("hour cycle %s has an option label", (cycle) => {
    const label = i18n.t(`hourCycle.${cycle}`);
    expect(label).not.toBe("");
    expect(label).not.toContain("hourCycle.");
  });

  it.each(["light", "dark", "system"] as const)("theme %s has a name", (theme) => {
    expect(i18n.t(`theme.${theme}`)).not.toContain("theme.");
  });

  // The wire field names a refusal can name, restated as a literal so the
  // subject is independent of the code under test: the settings fields, the
  // token mint body, and the sign-in bodies.
  const FIELDS = [
    "interface_language",
    "date_style",
    "hour_cycle",
    "name",
    "scopes",
    "expires_at",
    "token",
    "setup_token",
    "login_name",
    "password",
    // The reference records' bodies (#258, backend/app/schemas/records.py): the
    // fields a `record.*` refusal or a validation finding can name.
    "kind",
    "parent_id",
    "notes",
    "url",
    "model_number",
    "manufacturer_party_id",
    "default_category_id",
    "end_of_life_on",
    "end_of_life_on_latest",
    "reason",
    "rename",
    "slot_type",
    "sort_order",
    "archived",
    "product_id",
    "membership_id",
    "section_id",
    "specifications",
    "field_id",
    // The receipt routes' fields (#261, #278), and the item fields a receipt
    // creates an item with.
    "currency",
    "acquired_on",
    "seller_party_id",
    "marketplace_party_id",
    "seller_type",
    "condition",
    "order_reference",
    "description",
    "amount",
    "snapshot",
    "allocated",
    "item_id",
    "shares",
    "lines",
    "add_lines",
    "form",
    "stage",
    "serial",
  ];

  it.each(FIELDS)("wire field %s has a display label", (field) => {
    expect(fieldLabel(field)).not.toBe(field);
    expect(fieldLabel(field)).not.toContain("fieldName.");
  });

  // `PlaceKind` in backend/app/schemas/records.py, restated as a literal.
  const SERVER_PLACE_KINDS = ["site", "room", "rack", "shelf", "box", "other"];

  it("the browser's place kinds are the server's, in its order", () => {
    expect([...PLACE_KINDS]).toEqual(SERVER_PLACE_KINDS);
  });

  it.each(SERVER_PLACE_KINDS)("place kind %s has a label", (kind) => {
    expect(placeKindLabel(kind)).not.toBe(kind);
    expect(placeKindLabel(kind)).not.toContain("places.");
  });

  // The receipt vocabularies in backend/app/models/vocabularies.py, restated as
  // literals, each with its label function.
  const RECEIPT_VOCABULARIES = [
    ["acquisition_kind", ACQUISITION_KINDS, ["purchase", "gift", "trade", "warranty_replacement", "harvest"], kindLabel],
    ["acquisition_line_kind", LINE_KINDS, ["item", "coverage", "shipping", "discount", "untracked"], lineKindLabel],
    ["seller_type", SELLER_TYPES, ["business", "private", "unknown"], sellerTypeLabel],
    ["acquisition_condition", ACQUISITION_CONDITIONS, ["new", "used", "refurbished", "unknown"], conditionLabel],
    ["item_form", ITEM_FORMS, ["device", "assembly", "part", "accessory", "expansion"], formLabel],
  ] as const;

  it.each(RECEIPT_VOCABULARIES)("the browser's %s is the server's, and every member has a label", (_, runtime, server, label) => {
    expect([...runtime]).toEqual(server);
    for (const value of server) {
      expect(label(value)).not.toBe(value);
      expect(label(value)).not.toContain("orders.");
    }
    expect(label("future_value")).toBe("future_value");
  });

  it.each(ARRIVAL_STAGES)("arrival stage %s has a label", (stage) => {
    expect(stageLabel(stage)).not.toBe(stage);
  });

  // The item vocabularies in backend/app/models/vocabularies.py, restated as
  // literals, each with its label function (#264).
  const ITEM_VOCABULARIES = [
    ["item_stage", ITEM_STAGES, ["planned", "ordered", "in_transit", "in_hand", "building", "in_service", "retired", "disposed"], stageText],
    ["item_condition", ITEM_CONDITIONS, ["working", "degraded", "failed", "unknown"], conditionText],
  ] as const;

  it.each(ITEM_VOCABULARIES)("the browser's %s is the server's, and every member has a label", (_, runtime, server, label) => {
    expect([...runtime]).toEqual(server);
    for (const value of server) {
      expect(label(value)).not.toBe(value);
      expect(label(value)).not.toContain("devices.");
    }
    expect(label("future_value")).toBe("future_value");
  });

  it.each(ITEM_FORMS)("item form %s says what it is", (form) => {
    expect(i18n.exists(`devices.forms.${form}`)).toBe(true);
  });

  // `event_type` in backend/app/models/vocabularies.py, restated as a literal:
  // a row whose sentence the History tab does not build is named by its type.
  const EVENT_TYPES = [
    "installed", "removed", "moved", "linked", "unlinked", "placed", "ownership_changed",
    "assignment_changed", "support_started", "support_ended", "role_changed", "stage_changed",
    "condition_changed", "section_changed", "verified", "rebuilt", "note",
  ];

  it.each(EVENT_TYPES)("event type %s has a name", (type) => {
    expect(i18n.exists(`history.types.${type}`)).toBe(true);
  });

  // The shared fixture is the subject: the backend suite pins it to
  // `app.refusals.CONTAINMENT_RULES` (backend/tests/test_history.py).
  it.each(Object.keys(containmentRules.rules))("containment rule %s has the browser's own words", (rule) => {
    expect(i18n.exists(`devices.refusal.${rule}`)).toBe(true);
  });

  it("the containment fixture is not empty", () => {
    expect(Object.keys(containmentRules.rules).length).toBeGreaterThan(10);
  });

  it.each(DEVICE_ENTRIES)("Devices entry %s has a title, a description and an empty state", (entry) => {
    for (const part of ["title", "description", "empty"]) {
      expect(i18n.exists(`deviceLists.${entry}.${part}`)).toBe(true);
    }
  });

  it.each(PARTS_FILTERS)("parts filter %s has a label", (filter) => {
    expect(i18n.exists(`devices.parts.${filter}`)).toBe(true);
  });

  // The four switches of `PATCH /settings/asset-tags` (schemas/items.py).
  it.each(["asset_tags_systems", "asset_tags_parts", "asset_tags_accessories", "asset_tags_expansions"])(
    "tag setting %s has a label",
    (kind) => {
      expect(i18n.exists(`tagSettings.kinds.${kind}`)).toBe(true);
    },
  );

  it.each(COST_REASONS)("cost reason %s says why", (reason) => {
    expect(i18n.exists(`purchases.why.${reason}`)).toBe(true);
  });

  it("an unknown place kind falls back to the wire value", () => {
    expect(placeKindLabel("garden_shed")).toBe("garden_shed");
  });

  it("an unknown field falls back to the canonical identifier", () => {
    expect(fieldLabel("future_column")).toBe("future_column");
  });
});

describe("runtime behaviour the app relies on", () => {
  it("looks a key up byte-exactly", () => {
    expect(i18n.t("nav.settings")).toBe("Settings");
    expect(i18n.t("settings.tokens.accessRead")).toBe("Read-only");
  });

  it("interpolates byte-exactly, escaping nothing", () => {
    expect(i18n.t("settings.tokens.confirmRevoke", { name: "<oops>" })).toBe(
      'Revoke "<oops>"? Anything using it stops working immediately.',
    );
  });

  it("uses the formatting locale for a counted phrase without changing plural selection", () => {
    setFormatPreferences({ locale: "de-DE", timeZone: "UTC", dateStyle: "locale", hourCycle: "locale" });
    expect(i18n.t("settings.tokens.expiryDays", counted({}, 1234))).toBe("In 1.234 days");
    expect(i18n.t("settings.tokens.expiryDays", { count: 1, countDisplay: formatNumber(1) })).toBe(
      "In 1 day",
    );
    resetFormatPreferences();
  });

  it("selects plural forms by count and falls back to en-AU per key", () => {
    // A probe language registered only here: one plural pair plus a hole where
    // nav.settings should be, so both behaviours are observed on a language
    // that is not the fallback. The private-use subtag is the collision guard:
    // no shipped catalogue can ever claim this name, and Intl still resolves
    // it to English plural rules.
    i18n.addResourceBundle("en-x-probe", "translation", {
      probe_one: "{{count}} widget",
      probe_other: "{{count}} widgets",
    });
    const t = i18n.getFixedT("en-x-probe") as (
      key: string,
      opts?: Record<string, unknown>,
    ) => string;
    expect(t("probe", { count: 1 })).toBe("1 widget");
    expect(t("probe", { count: 5 })).toBe("5 widgets");
    expect(t("nav.settings")).toBe("Settings");
  });

  it("pins en-AU's plural categories, explicitly tagged", () => {
    expect(pluralCategories("en-AU")).toEqual(["one", "other"]);
  });

  it("carries direction metadata for the resolved language", () => {
    const entry = manifest.languages.find((language) => language.tag === i18n.language);
    expect(entry?.direction).toBe("ltr");
  });
});

describe("registered validation rules: each has the browser's own words", () => {
  // The shared fixture is the subject; the backend suite pins `app.refusals.RULES` to
  // the same file, so a rule the server registers cannot reach the browser as its
  // English fallback (rule 20, #34).
  it("lists at least the rule the base request model enforces", () => {
    expect(registeredRules.rules).toContain("text_unstorable");
  });

  it.each(registeredRules.rules)("validation.request.%s resolves with its field", (rule) => {
    const key = `validation.request.${rule}`;
    expect(i18n.exists(key), key).toBe(true);
    const text = (i18n.t as (key: string, options?: Record<string, unknown>) => string)(key, {
      field: "‹field›",
    });
    expect(text).toContain("‹field›");
  });
});

describe("REST error codes: the registry, the catalogue, and the params agree", () => {
  // The shared fixture is the subject (never derive the enumeration from the
  // code under test); the backend's error-envelope test pins its registry to
  // the same file from the other side.
  const CODES = Object.entries(apiErrorCodes.codes) as [string, { params: string[] }][];

  // request.validation has a structured per-finding renderer under
  // `validation.request.*`, rather than a generic api.* sentence.
  const RENDERED = CODES.filter(([code]) => code !== "request.validation");

  it("covers every wire code, and request.validation is the only exception", () => {
    expect(CODES.length).toBeGreaterThan(20);
    expect(RENDERED.length).toBe(CODES.length - 1);
  });

  it.each(RENDERED)("api.%s resolves with its declared params", (code, entry) => {
    const counts = entry.params.includes("count") ? [1, 4] : [undefined];
    for (const count of counts) {
      const options: Record<string, unknown> = {};
      for (const param of entry.params) {
        options[camelizeKey(param)] = param === "count" ? count : `‹${param}›`;
      }
      if (count !== undefined) options.countDisplay = String(count);
      expect(i18n.exists(`api.${code}`, options), `api.${code}`).toBe(true);
      const text = (i18n.t as (key: string, options?: Record<string, unknown>) => string)(
        `api.${code}`,
        options,
      );
      expect(text, `api.${code}`).not.toBe("");
      expect(text, `api.${code}`).not.toContain("api.");
    }
  });

  it("no api.* entry interpolates a placeholder outside its code's declared params", () => {
    const PLURAL_SUFFIX = /_(zero|one|two|few|many|other)$/;
    const entries = [...flatten(enAU)].filter(([key]) => key.startsWith("api."));
    expect(entries.length).toBeGreaterThanOrEqual(RENDERED.length);
    for (const [key, value] of entries) {
      const code = key.slice("api.".length).replace(PLURAL_SUFFIX, "");
      const declared = apiErrorCodes.codes[code as keyof typeof apiErrorCodes.codes];
      expect(declared, `${key} maps to no wire code in api-error-codes.json`).toBeDefined();
      const allowed = new Set(declared.params.map(camelizeKey));
      if ((declared.params as readonly string[]).includes("count")) allowed.add("countDisplay");
      for (const name of placeholderNames(value).names) {
        expect(allowed.has(name), `${key} interpolates {{${name}}}, not declared for ${code}`).toBe(
          true,
        );
      }
    }
  });
});
