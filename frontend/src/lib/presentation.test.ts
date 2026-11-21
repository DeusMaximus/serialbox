/** Instance-wide presentation: the language fallback rule, the document
 * direction metadata, and the format helpers under contrasting locales, zones,
 * date styles and hour cycles. Everything here is the pure half; the DOM and
 * i18next side effects of `applyInstanceSettings` are e2e's to observe (the
 * suite runs without a DOM).
 *
 * Byte-exact assertions only where ICU output is stable across Node versions
 * (dates, grouped numbers); time-of-day strings are asserted by their
 * load-bearing parts, because newer ICU swaps the space before am/pm for
 * U+202F and a byte pin would break on a Node upgrade for no behavioural
 * reason.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import { formatDate, formatDateTimeWith, formatDateWith, formatNumber, formatNumberWith } from "./format";
import {
  documentDirection,
  enabledLanguages,
  formatPreferences,
  preferencesFor,
  resetFormatPreferences,
  resolveLanguage,
  setFormatPreferences,
} from "./presentation";

afterEach(resetFormatPreferences);

const AU_UTC = { locale: "en-AU", timeZone: "UTC", dateStyle: "locale", hourCycle: "locale" };

describe("resolveLanguage (the fallback rule)", () => {
  it("resolves a shipped, enabled language as itself", () => {
    const resolved = resolveLanguage("en-AU");
    expect(resolved.fallback).toBe(false);
    expect(resolved.entry.tag).toBe("en-AU");
    expect(resolved.entry.nativeName).toBe("English (Australia)");
  });

  it("falls back to en-AU for a language this build doesn't ship, and says so", () => {
    const resolved = resolveLanguage("ja-JP");
    expect(resolved.fallback).toBe(true);
    expect(resolved.entry.tag).toBe("en-AU");
  });

  it("offers exactly the manifest's enabled languages", () => {
    expect(enabledLanguages().map((entry) => entry.tag)).toEqual(["en-AU"]);
  });
});

describe("document direction metadata", () => {
  it("maps rtl to rtl and everything else to ltr", () => {
    expect(documentDirection("rtl")).toBe("rtl");
    expect(documentDirection("ltr")).toBe("ltr");
    expect(documentDirection("")).toBe("ltr");
    expect(documentDirection("sideways")).toBe("ltr");
  });

  it("the fallback language is ltr", () => {
    expect(documentDirection(resolveLanguage("nonsense").entry.direction)).toBe("ltr");
  });
});

describe("the preferences a settings row implies", () => {
  it("formats in the interface language, in the browser's own zone", () => {
    expect(
      preferencesFor({ interface_language: "en-AU", date_style: "long", hour_cycle: "h23" }),
    ).toEqual({ locale: "en-AU", timeZone: undefined, dateStyle: "long", hourCycle: "h23" });
  });

  it("an unshipped interface language formats as the en-AU the interface falls back to", () => {
    expect(
      preferencesFor({ interface_language: "ja-JP", date_style: "locale", hour_cycle: "locale" })
        .locale,
    ).toBe("en-AU");
  });

  it("before any row arrives, the defaults are en-AU in the browser's zone", () => {
    expect(formatPreferences()).toEqual({
      locale: "en-AU",
      timeZone: undefined,
      dateStyle: "locale",
      hourCycle: "locale",
    });
  });
});

describe("dates and times", () => {
  it("a plain calendar date renders as that day in every zone", () => {
    for (const timeZone of [undefined, "UTC", "Australia/Sydney", "America/New_York"]) {
      expect(formatDateWith({ ...AU_UTC, timeZone }, "2026-03-14")).toBe("14/03/2026");
    }
  });

  it("an instant renders in the zone it is shown in: the same moment is two calendar days", () => {
    const instant = "2026-03-14T02:00:00+00:00";
    expect(formatDateWith({ ...AU_UTC, timeZone: "Australia/Sydney" }, instant)).toBe("14/03/2026");
    expect(formatDateWith({ ...AU_UTC, timeZone: "America/New_York" }, instant)).toBe("13/03/2026");
  });

  it("with no zone pinned, an instant renders in the runtime's own zone", () => {
    vi.stubEnv("TZ", "America/New_York");
    try {
      expect(formatDateWith({ ...AU_UTC, timeZone: undefined }, "2026-03-14T02:00:00+00:00")).toBe(
        "13/03/2026",
      );
    } finally {
      vi.unstubAllEnvs();
    }
  });

  it("the locale changes punctuation, not the day", () => {
    expect(formatDateWith({ ...AU_UTC, locale: "de-DE" }, "2026-03-14")).toBe("14.3.2026");
  });

  it("an explicit date style renders through Intl's named styles", () => {
    expect(formatDateWith({ ...AU_UTC, dateStyle: "long" }, "2026-03-14")).toBe("14 March 2026");
  });

  it("the hour cycle decides 12- vs 24-hour output", () => {
    const prefs = { ...AU_UTC, timeZone: "Australia/Sydney" };
    const instant = "2026-03-14T04:00:00+00:00"; // 15:00 in Sydney
    const h23 = formatDateTimeWith({ ...prefs, hourCycle: "h23" }, instant);
    expect(h23).toContain("15:00");
    const h12 = formatDateTimeWith({ ...prefs, hourCycle: "h12" }, instant);
    expect(h12).toContain("3:00");
    expect(h12.toLowerCase()).toContain("pm");
  });

  it("an unservable zone degrades to the browser default instead of throwing", () => {
    expect(() =>
      formatDateWith({ ...AU_UTC, timeZone: "Not/A_Zone" }, "2026-03-14T02:00:00+00:00"),
    ).not.toThrow();
  });

  it("the degrade keeps a calendar date on the day it names", () => {
    // West of UTC, where a degrade into the runtime zone would render the
    // previous day. Node re-reads TZ per formatter, so the stub is observed.
    vi.stubEnv("TZ", "America/New_York");
    try {
      const rendered = formatDateWith({ ...AU_UTC, locale: "not a locale!!" }, "2026-03-14");
      expect(rendered).toContain("14");
      expect(rendered).not.toContain("13");
    } finally {
      vi.unstubAllEnvs();
    }
  });

  it("the module-level helpers read the applied preferences", () => {
    expect(formatDate("2026-03-14")).toBe("14/03/2026");
    setFormatPreferences({ ...AU_UTC, locale: "de-DE" });
    expect(formatDate("2026-03-14")).toBe("14.3.2026");
  });
});

describe("numbers", () => {
  it("grouping follows the locale", () => {
    expect(formatNumberWith("en-AU", 1234567)).toBe("1,234,567");
    expect(formatNumberWith("de-DE", 1234567)).toBe("1.234.567");
  });

  it("the module-level helper reads the applied preferences, digits included", () => {
    expect(formatNumber(4)).toBe("4");
    setFormatPreferences({ ...AU_UTC, locale: "ar-EG" });
    expect(formatNumber(4)).toBe("٤");
  });

  it("an unservable locale degrades to the plain number", () => {
    expect(formatNumberWith("not a locale!!", 1234)).toBe("1234");
  });
});
