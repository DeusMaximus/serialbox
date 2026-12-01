/** resolveApiError: known codes render through the catalogue, everything else
 *  falls back to the English the server sent, pinned byte-for-byte against the
 *  en-AU entries, with a sentinel detail so a pass can only come from the
 *  catalogue path, never from echoing the fallback.
 */
import { afterEach, describe, expect, it } from "vitest";

import { LABELLED_PARAMS, camelizeKey, resolveApiError } from "./apiError";
import enAU from "../i18n/catalogues/en-AU.json";
import { resetFormatPreferences } from "./presentation";

// Deliberately nothing like any catalogue string: a test that sees this text in
// `message` is seeing the fallback path.
const SENTINEL = "backend english sentence, not catalogue copy";

afterEach(resetFormatPreferences);

describe("camelizeKey", () => {
  it("bridges snake_case wire params to camelCase placeholders", () => {
    expect(camelizeKey("retry_after")).toBe("retryAfter");
    expect(camelizeKey("existing_id")).toBe("existingId");
    expect(camelizeKey("field")).toBe("field");
  });
});

describe("resolveApiError", () => {
  it("renders a known code through the catalogue, not the detail", () => {
    const resolved = resolveApiError("Forbidden", {
      detail: SENTINEL,
      code: "auth.login_failed",
      params: {},
    });
    expect(resolved.message).toBe("That sign-in name or password isn't right.");
    expect(resolved.detail).toBe(SENTINEL);
    expect(resolved.code).toBe("auth.login_failed");
  });

  it("interpolates camelized wire params into the rendering", () => {
    const resolved = resolveApiError("Too Many Requests", {
      detail: SENTINEL,
      code: "auth.too_many_attempts",
      params: { retry_after: 30 },
    });
    expect(resolved.message).toBe("Too many failed attempts. Try again in 30 seconds.");
  });

  it("renders a known field param as its label, an unknown one as its canonical name", () => {
    const body = (field: string) => ({
      detail: SENTINEL,
      code: "settings.value_invalid",
      params: { field },
    });
    expect(resolveApiError("Unprocessable Entity", body("date_style")).message).toBe(
      "That's not a valid value for Date style.",
    );
    expect(resolveApiError("Unprocessable Entity", body("future_field")).message).toBe(
      "That's not a valid value for future_field.",
    );
  });

  it("falls back to the detail for a code it doesn't know", () => {
    const resolved = resolveApiError("Conflict", {
      detail: SENTINEL,
      code: "future.condition",
      params: { anything: 1 },
    });
    expect(resolved.message).toBe(SENTINEL);
    // The code still travels: a caller switching on it is not the render path.
    expect(resolved.code).toBe("future.condition");
  });

  it("falls back to the detail for a body with no code", () => {
    const resolved = resolveApiError("Conflict", { detail: SENTINEL });
    expect(resolved.message).toBe(SENTINEL);
    expect(resolved.code).toBeNull();
    expect(resolved.params).toEqual({});
  });

  it("falls back to the status text for a non-JSON body", () => {
    const resolved = resolveApiError("Bad Gateway", null);
    expect(resolved.message).toBe("Bad Gateway");
    expect(resolved.detail).toBe("Bad Gateway");
    expect(resolved.code).toBeNull();
  });

  it("renders known request-validation findings through the catalogue while keeping detail", () => {
    const resolved = resolveApiError("Unprocessable Entity", {
      detail: [
        { loc: ["body", "name"], msg: "Field required", type: "missing" },
        { loc: ["body", "scopes"], msg: "Field required", type: "missing" },
      ],
      code: "request.validation",
      params: {
        errors: [
          { field: "name", type: "missing" },
          { field: "scopes", type: "missing" },
        ],
      },
    });
    expect(resolved.message).toBe("Name is required.; Scopes is required.");
    expect(resolved.detail).toBe("name: Field required; scopes: Field required");
    expect(resolved.code).toBe("request.validation");
  });

  it("renders a registered rule's finding through the catalogue", () => {
    const resolved = resolveApiError("Unprocessable Entity", {
      detail: [
        {
          loc: ["body", "name"],
          msg: "contains a character serialbox can't store",
          type: "text_unstorable",
        },
      ],
      code: "request.validation",
      params: { errors: [{ field: "name", type: "text_unstorable" }] },
    });
    expect(resolved.message).toBe(
      "Name contains a character Serialbox can't store. Remove it and try again.",
    );
  });

  it("keeps each original English finding when its future validation type is unknown", () => {
    const resolved = resolveApiError("Unprocessable Entity", {
      detail: [
        { loc: ["body", "name"], msg: "Field required", type: "missing" },
        { loc: ["body", "scopes"], msg: "Unrecognised future rule", type: "future.rule" },
      ],
      code: "request.validation",
      params: {
        errors: [
          { field: "name", type: "missing" },
          { field: "scopes", type: "future.rule" },
        ],
      },
    });
    expect(resolved.message).toBe("Name is required.; scopes: Unrecognised future rule");
  });

  /** Equal length is not correspondence. The two arrays are parallel by the
   *  handler's construction; these drive the cases where that construction is
   *  wrong, and each asserts the *other* field's message is not what renders. */
  it("keeps the English finding when the structured field names a different one", () => {
    const resolved = resolveApiError("Unprocessable Entity", {
      detail: [{ loc: ["body", "name"], msg: "Field required", type: "missing" }],
      code: "request.validation",
      params: { errors: [{ field: "scopes", type: "missing" }] },
    });
    expect(resolved.message).toBe("name: Field required");
    expect(resolved.message).not.toContain("Scopes");
  });

  it("keeps the English finding when the structured type contradicts it", () => {
    const resolved = resolveApiError("Unprocessable Entity", {
      detail: [{ loc: ["body", "name"], msg: "Input should be a valid string", type: "string_type" }],
      code: "request.validation",
      params: { errors: [{ field: "name", type: "missing" }] },
    });
    expect(resolved.message).toBe("name: Input should be a valid string");
    expect(resolved.message).not.toContain("required");
  });

  it("degrades only the reordered item, not its correctly paired neighbour", () => {
    const resolved = resolveApiError("Unprocessable Entity", {
      detail: [
        { loc: ["body", "name"], msg: "Field required", type: "missing" },
        { loc: ["body", "scopes"], msg: "Field required", type: "missing" },
      ],
      code: "request.validation",
      params: {
        errors: [
          { field: "name", type: "missing" },
          { field: "expires_at", type: "missing" },
        ],
      },
    });
    expect(resolved.message).toBe("Name is required.; scopes: Field required");
  });

  /** A real FastAPI body path, not a bare field: the server spells `loc[1:]`
   *  dot-joined into `field`, so this is what correspondence has to compare.
   *  `fieldName.scopes.0` is not a catalogue key, so the label falls back to
   *  the canonical path. */
  it("matches a nested body path the way the server spells it", () => {
    const resolved = resolveApiError("Unprocessable Entity", {
      detail: [{ loc: ["body", "scopes", 0], msg: "Input should be 'read'", type: "enum" }],
      code: "request.validation",
      params: { errors: [{ field: "scopes.0", type: "enum" }] },
    });
    expect(resolved.message).toBe("scopes.0 must be one of the available choices.");
  });

  it("keeps the English finding when a nested path disagrees on its index", () => {
    const resolved = resolveApiError("Unprocessable Entity", {
      detail: [{ loc: ["body", "scopes", 0], msg: "Input should be 'read'", type: "enum" }],
      code: "request.validation",
      params: { errors: [{ field: "scopes.1", type: "enum" }] },
    });
    expect(resolved.message).toBe("scopes.0: Input should be 'read'");
  });

  it("survives a params payload that isn't an object", () => {
    const resolved = resolveApiError("Conflict", {
      detail: SENTINEL,
      code: "auth.setup_claimed",
      params: [1, 2],
    });
    expect(resolved.params).toEqual({});
    expect(resolved.message).toBe("This instance already has an administrator. Sign in instead.");
  });
});

/** Every labelled param must be one some `api.*` entry actually interpolates.
 *  A branch for a placeholder no entry names computes a label nothing renders,
 *  and its mutant survives the whole suite. Derived from the shipped catalogue
 *  rather than a second hand-written list, so the two cannot drift. */
describe("presentation labelling reaches the catalogue", () => {
  const placeholders = (() => {
    const found = new Set<string>();
    const walk = (node: unknown): void => {
      if (typeof node === "string") {
        for (const [, name] of node.matchAll(/\{\{(\w+)\}\}/g)) found.add(name);
      } else if (node && typeof node === "object") {
        for (const value of Object.values(node)) walk(value);
      }
    };
    walk((enAU as Record<string, unknown>).api);
    return found;
  })();

  it("finds placeholders at all: the walk itself is not vacuous", () => {
    expect(placeholders.has("field")).toBe(true);
    expect(placeholders.size).toBeGreaterThan(3);
    expect(Object.keys(LABELLED_PARAMS).length).toBeGreaterThan(0);
  });

  it.each(Object.keys(LABELLED_PARAMS))(
    "%s is interpolated by at least one api.* entry",
    (param) => {
      expect(placeholders).toContain(camelizeKey(param));
    },
  );
});
