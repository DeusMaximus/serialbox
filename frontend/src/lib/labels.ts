import i18n from "../i18n";
import { formatNumber } from "./format";

/** Catalogue-backed labels for canonical wire values: the API value stays
 * untranslated everywhere it travels; only what the user reads resolves
 * through the catalogue, keyed by the wire value verbatim.
 *
 * Functions rather than maps on purpose: a `Record` filled at module scope
 * would call `t()` at import time and freeze the strings in whatever language
 * was active then. `catalogue.test.ts` drives the vocabularies through these. */

/** A wire field name (`interface_language`, `expires_at`) as a user-facing
 *  label. An unknown field falls back to its canonical name rather than to an
 *  invented label or a dotted catalogue key. */
export function fieldLabel(field: string): string {
  const key = `fieldName.${field}`;
  return i18n.exists(key) ? i18n.t(key as "fieldName.name") : field;
}

/** Count interpolation always carries both forms: raw `count` remains the
 *  i18next plural selector, while `countDisplay` is the locale-formatted text
 *  rendered into the catalogue. Keeping them apart stops a locale digit string
 *  from ever changing grammar. */
export function counted(values: Record<string, unknown>, count: number): Record<string, unknown> {
  return { ...values, count, countDisplay: formatNumber(count) };
}

/** The OpenID Connect provider as a person recognises it, the issuer's host
 *  (`id.example.com`), on the sign-in screens. An unparseable issuer is shown
 *  as given. */
export function providerName(issuer: string | null): string {
  if (!issuer) return i18n.t("auth.providerFallback");
  try {
    return new URL(issuer).host;
  } catch {
    return issuer;
  }
}

/** A place's kind as a person reads it; the wire value stays canonical. */
export function placeKindLabel(kind: string): string {
  const key = `places.kinds.${kind}`;
  return i18n.exists(key) ? i18n.t(key as "places.kinds.site") : kind;
}
