import { formatPreferences } from "./presentation";
import type { FormatPreferences } from "./presentation";

/** Presentation formatting under the instance's preferences
 * (`presentation.ts`). Each helper has a `…With` twin taking explicit
 * preferences: the Language section's live preview drives drafts through them
 * before anything is saved, and the unit suite drives them without touching
 * module state. */

/** A plain count or quantity in the interface locale: grouping and digit
 *  punctuation only; the value itself is canonical. */
export function formatNumberWith(locale: string, value: number): string {
  try {
    return new Intl.NumberFormat(locale).format(value);
  } catch {
    return String(value);
  }
}

export function formatNumber(value: number): string {
  return formatNumberWith(formatPreferences().locale, value);
}

/** A bare `YYYY-MM-DD`: a calendar date with no time attached. */
const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;

/** The zone a value renders in. A plain calendar date names a day, not an
 *  instant: it renders as that day verbatim (via UTC, the zone its midnight
 *  parse landed in), never shifted into another zone. An instant renders in
 *  the preferences' zone, which is the browser's own unless a test pins one. */
function renderZone(iso: string, prefs: FormatPreferences): string | undefined {
  return DATE_ONLY.test(iso) ? "UTC" : prefs.timeZone;
}

export function formatDateWith(prefs: FormatPreferences, iso: string): string {
  const value = new Date(iso);
  try {
    if (prefs.dateStyle === "locale") {
      return value.toLocaleDateString(prefs.locale, { timeZone: renderZone(iso, prefs) });
    }
    return new Intl.DateTimeFormat(prefs.locale, {
      dateStyle: prefs.dateStyle as Intl.DateTimeFormatOptions["dateStyle"],
      timeZone: renderZone(iso, prefs),
    }).format(value);
  } catch {
    // A locale or zone this browser can't serve must degrade, not white-screen,
    // and the degrade keeps the verbatim-day rule: a calendar date stays the
    // day it names even here.
    return value.toLocaleDateString(undefined, DATE_ONLY.test(iso) ? { timeZone: "UTC" } : undefined);
  }
}

export function formatDate(iso: string): string {
  return formatDateWith(formatPreferences(), iso);
}

export function formatDateTimeWith(prefs: FormatPreferences, iso: string): string {
  const value = new Date(iso);
  const hourCycle =
    prefs.hourCycle === "locale"
      ? undefined
      : (prefs.hourCycle as Intl.DateTimeFormatOptions["hourCycle"]);
  try {
    if (prefs.dateStyle === "locale") {
      return value.toLocaleString(prefs.locale, { timeZone: renderZone(iso, prefs), hourCycle });
    }
    return new Intl.DateTimeFormat(prefs.locale, {
      dateStyle: prefs.dateStyle as Intl.DateTimeFormatOptions["dateStyle"],
      // The setting names a date style; the time part stays compact beside it.
      timeStyle: "short",
      timeZone: renderZone(iso, prefs),
      hourCycle,
    }).format(value);
  } catch {
    return value.toLocaleString();
  }
}

export function formatDateTime(iso: string): string {
  return formatDateTimeWith(formatPreferences(), iso);
}
