import { useSyncExternalStore } from "react";

import type { InstanceSettings } from "../api/types";
import i18n, { manifest } from "../i18n";

/** Instance-wide presentation: which language the interface speaks and how
 * dates, times and numbers render. One module holds the resolved values;
 * `src/lib/format.ts` reads them, and `Layout` calls `applyInstanceSettings`
 * whenever the settings row arrives or changes, so every browser renders from
 * the same persisted values. The one per-browser input is the time zone: an
 * instant renders in the zone of the browser showing it.
 *
 * Presentation only: nothing here writes. Canonical identifiers (BCP 47 tags,
 * enum values) stay untranslated wherever they travel.
 */

export interface ManifestLanguage {
  tag: string;
  nativeName: string;
  direction: string;
  enabled: boolean;
}

/** The languages a selector may offer: the manifest's enabled entries, which
 *  the backend's parity test holds equal to what PATCH /settings accepts. */
export function enabledLanguages(): ManifestLanguage[] {
  return manifest.languages.filter((entry) => entry.enabled);
}

export interface ResolvedLanguage {
  entry: ManifestLanguage;
  /** True when the saved tag is unknown to this build or disabled: the UI
   *  renders the en-AU fallback and says so, recoverably. */
  fallback: boolean;
}

const EN_AU: ManifestLanguage = { tag: "en-AU", nativeName: "English (Australia)", direction: "ltr", enabled: true };

/** The saved interface language, resolved against the shipped manifest, or the
 *  unconditional `en-AU` fallback when this build can't serve it. Pure, so the
 *  fallback rule is testable without a DOM. */
export function resolveLanguage(tag: string): ResolvedLanguage {
  const entry = manifest.languages.find((candidate) => candidate.tag === tag);
  if (entry && entry.enabled) return { entry, fallback: false };
  return { entry: manifest.languages.find((candidate) => candidate.tag === "en-AU") ?? EN_AU, fallback: true };
}

export interface FormatPreferences {
  /** The resolved interface language's tag. */
  locale: string;
  /** An IANA zone, or undefined for the browser's own. Only tests pin one. */
  timeZone?: string;
  dateStyle: string;
  hourCycle: string;
}

/** What renders before the settings row has arrived, so first paint and a
 *  fresh instance agree. */
const DEFAULTS: FormatPreferences = {
  locale: "en-AU",
  timeZone: undefined,
  dateStyle: "locale",
  hourCycle: "locale",
};

let preferences: FormatPreferences = DEFAULTS;

// Bumped on every preference change and observable through
// `usePresentationVersion`, the subscription that actually reaches the pages.
// A Layout-level re-render cannot: React Router's Outlet hands back the same
// element reference from route context, so the page subtree bails out of
// parent-driven renders entirely.
let version = 0;
const listeners = new Set<() => void>();

export function formatPreferences(): FormatPreferences {
  return preferences;
}

/** Subscribe the calling component to presentation changes. Pages that render
 *  dates, times or numbers call this once; when the settings row arrives or
 *  changes, they re-render and the plain format helpers read the new
 *  preferences. Returns the version so the call is not dead code to a linter;
 *  callers may ignore it. */
export function usePresentationVersion(): number {
  return useSyncExternalStore(
    (onChange) => {
      listeners.add(onChange);
      return () => listeners.delete(onChange);
    },
    () => version,
    // A render with no browser (the components' unit tests) reads the same.
    () => version,
  );
}

/** Replace the formatting preferences, notifying subscribers if anything moved.
 *  The format helpers read them on every call, so anything re-rendered after a
 *  change shows the new shape. */
export function setFormatPreferences(next: FormatPreferences): void {
  const changed =
    next.locale !== preferences.locale ||
    next.timeZone !== preferences.timeZone ||
    next.dateStyle !== preferences.dateStyle ||
    next.hourCycle !== preferences.hourCycle;
  preferences = next;
  if (changed) {
    version += 1;
    for (const listener of listeners) listener();
  }
}

/** Test-only escape hatch: the module is a singleton and vitest cases must not
 *  leak preferences into each other. */
export function resetFormatPreferences(): void {
  preferences = DEFAULTS;
  version = 0;
  listeners.clear();
}

/** The formatting preferences a settings row implies: the resolved interface
 *  language as the locale (an unshipped tag formats as the en-AU the interface
 *  falls back to, so words and dates agree), the browser's own zone. */
export function preferencesFor(
  settings: Pick<InstanceSettings, "interface_language" | "date_style" | "hour_cycle">,
): FormatPreferences {
  return {
    locale: resolveLanguage(settings.interface_language).entry.tag,
    timeZone: undefined,
    dateStyle: settings.date_style,
    hourCycle: settings.hour_cycle,
  };
}

/** Everything a settings row implies for this browser: formatting preferences,
 *  the interface language (falling back to en-AU when the saved tag isn't
 *  shipped), and the document's own lang/dir metadata. Idempotent: the Layout
 *  effect runs it on every settings change, including the first load. */
export function applyInstanceSettings(settings: InstanceSettings): ResolvedLanguage {
  setFormatPreferences(preferencesFor(settings));
  const resolved = resolveLanguage(settings.interface_language);
  if (i18n.language !== resolved.entry.tag) {
    void i18n.changeLanguage(resolved.entry.tag);
  }
  document.documentElement.lang = resolved.entry.tag;
  document.documentElement.dir = documentDirection(resolved.entry.direction);
  return resolved;
}

/** The document `dir` a manifest entry implies: anything but an explicit "rtl"
 *  is "ltr", so a malformed entry can't leave the attribute unset. Pure,
 *  because the vitest suite runs without a DOM. */
export function documentDirection(direction: string): "ltr" | "rtl" {
  return direction === "rtl" ? "rtl" : "ltr";
}
