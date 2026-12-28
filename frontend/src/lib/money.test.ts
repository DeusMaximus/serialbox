import { describe, expect, it } from "vitest";

import "../i18n";
import { amountText, currencyCode, formatMoneyWith, groupDecimalWith, isDecimalText } from "./money";

/** Money in the browser (rule 7): the server's decimal text is shown with its
 *  own currency, every digit kept, and nothing is read into a float. */

describe("amount text as the request model reads it", () => {
  it.each([
    ["", null],
    ["   ", null],
    ["\t12.50\n", "12.50"],
    ["0", "0"],
    // Unknown is not zero (rule 6): blank stays blank, never "0".
  ])("%j is %j", (raw, expected) => {
    expect(amountText(raw)).toBe(expected);
  });
});

describe("the shape of an amount: the server's grammar, scale left to the server", () => {
  it.each(["0", "12", "12.5", "12.50", "0.001", "00012.30", "99999999999999999999.99"])("%s has it", (text) => {
    expect(isDecimalText(text)).toBe(true);
  });
  it.each(["", ".5", "5.", "-1", "+1", "1,000.00", "1e3", "1 000", "١٢", "12.5.0", " 1"])("%j has not", (text) => {
    expect(isDecimalText(text)).toBe(false);
  });
});

describe("a currency code by its shape", () => {
  it.each([
    ["usd", "USD"],
    [" JPY ", "JPY"],
    ["US", null],
    ["USDT", null],
    ["U$D", null],
    ["", null],
  ])("%j is %j", (raw, expected) => {
    expect(currencyCode(raw)).toBe(expected);
  });
});

describe("display: the server's digits, in the locale's grouping", () => {
  it.each([
    ["en-AU", "1234567.50", "1,234,567.50"],
    ["en-AU", "0.00", "0.00"],
    ["en-AU", "1500", "1,500"],
    ["en-AU", "12.345", "12.345"],
    ["de-DE", "1234567.50", "1.234.567,50"],
    // Past a float's exact range: every digit kept, none rounded.
    ["en-AU", "92233720368547758.07", "92,233,720,368,547,758.07"],
  ])("%s %s reads %s", (locale, text, expected) => {
    expect(groupDecimalWith(locale, text)).toBe(expected);
  });

  it("keeps the fraction as written: the scale is the currency's, not the locale's", () => {
    expect(groupDecimalWith("en-AU", "5.1000")).toBe("5.1000");
  });

  it("shows anything that is not decimal text as it came", () => {
    expect(groupDecimalWith("en-AU", "n/a")).toBe("n/a");
  });

  it("always names the currency stored with the amount", () => {
    expect(formatMoneyWith("en-AU", "USD", "129.00")).toBe("USD 129.00");
    expect(formatMoneyWith("en-AU", "JPY", "1800")).toBe("JPY 1,800");
  });
});
