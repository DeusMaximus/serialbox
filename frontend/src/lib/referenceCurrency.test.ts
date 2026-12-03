/** The setup screen's reference-currency check against the shared fixture
 *  (`__fixtures__/reference-currencies.json`), and the list the screen offers.
 *  The backend's `tests/test_reference_currency_fixture.py` drives the same rows
 *  through the service, so the two can only disagree by one suite going red
 *  (#58). */
import { afterEach, describe, expect, it, vi } from "vitest";

import fixture from "./__fixtures__/reference-currencies.json";
import {
  canonicalReferenceCurrency,
  currencyChoices,
  submittedReferenceCurrency,
} from "./referenceCurrency";

const ROWS = fixture.currencies;

/** The code as a quoted literal with everything outside printable ASCII
 *  escaped, so a row about U+0085 or U+FEFF names it in the report. */
function label(code: string): string {
  const escaped = code.replace(
    /[^\x20-\x7e]/g,
    (c) => `\\u${c.charCodeAt(0).toString(16).padStart(4, "0")}`,
  );
  return `"${escaped}"`;
}

describe("the reference currency fixture", () => {
  // An empty list would make every `it.each` below a skip, not a failure.
  it("has rows of both verdicts, the blank and the non-ASCII ones among them", () => {
    expect(ROWS.filter((row) => row.canonical === null).length).toBeGreaterThan(0);
    expect(ROWS.filter((row) => row.canonical !== null).length).toBeGreaterThan(0);
    for (const code of ["", "   ", "EUR", "eur", "EURO", "ısk", "﻿EUR"]) {
      expect(ROWS.map((row) => row.code)).toContain(code);
    }
  });

  it.each(ROWS.map((row) => [label(row.code), row] as const))(
    "%s is judged as the service judges it",
    (_label, row) => {
      expect(canonicalReferenceCurrency(row.code), row.why).toBe(row.canonical);
    },
  );

  it.each(ROWS.map((row) => [label(row.code), row] as const))(
    "%s is submitted as the service would store it",
    (_label, row) => {
      expect(submittedReferenceCurrency(row.code), row.why).toBe(row.canonical ?? row.code);
    },
  );
});

describe("the currencies the setup screen offers", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("are the browser's own, each one a code the service would store as it is", () => {
    const choices = currencyChoices("en-AU");
    expect(choices.length).toBeGreaterThan(100);
    for (const choice of choices) {
      expect(canonicalReferenceCurrency(choice.code)).toBe(choice.code);
      expect(choice.name).not.toBe("");
    }
    expect(choices.map((choice) => choice.code)).toEqual(
      [...choices.map((choice) => choice.code)].sort(),
    );
    expect(choices.find((choice) => choice.code === "EUR")?.name).toBe("Euro");
  });

  it("leave out anything the browser lists that is not three letters", () => {
    vi.spyOn(Intl, "supportedValuesOf").mockReturnValue(["EUR", "eur", "EURO", "AUD", "12X"]);
    expect(currencyChoices("en-AU").map((choice) => choice.code)).toEqual(["AUD", "EUR"]);
  });

  it("are none where the browser has no list, and the screen takes the code as text", () => {
    vi.spyOn(Intl, "supportedValuesOf").mockImplementation(() => {
      throw new RangeError("Invalid key : currency");
    });
    expect(currencyChoices("en-AU")).toEqual([]);
  });
});
