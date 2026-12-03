/** The reference currency's rule, restated from the service so the setup screen
 *  refuses a malformed code before the round trip, and the list the screen
 *  offers. The service is the authority (`canonical_reference_currency` in
 *  `backend/app/services/tenant_settings.py`): it strips the code, requires
 *  three letters A to Z in either case, and stores them upper-cased. It holds the
 *  shape and no list of currencies. Both sides are held to one fixture,
 *  `__fixtures__/reference-currencies.json`, so a change to either alone fails a
 *  suite (#58).
 */
import { serviceStrip } from "./serviceText";

/** The service's pattern, matched whole as its `fullmatch` does. ASCII letters
 *  only, so that upper-casing can turn nothing else into one. */
const REFERENCE_CURRENCY = /^[A-Za-z]{3}$/;

/** The stored form of a reference currency, as the service would store it, or
 *  null for a code the service refuses (a blank one included). */
export function canonicalReferenceCurrency(raw: string): string | null {
  const value = serviceStrip(raw);
  return REFERENCE_CURRENCY.test(value) ? value.toUpperCase() : null;
}

/** What a screen submits: the stored form when the service would accept the
 *  code, else the code exactly as entered, so the service judges what the
 *  browser judged. */
export function submittedReferenceCurrency(raw: string): string {
  return canonicalReferenceCurrency(raw) ?? raw;
}

export interface CurrencyChoice {
  code: string;
  /** The currency's name in the interface language, or the code where the
   *  browser has no name for it. */
  name: string;
}

/** The currencies the setup screen offers: the browser's own list
 *  (`Intl.supportedValuesOf("currency")`), named in `locale`, in code order.
 *  Empty where the browser has no such list, and the screen then takes the code
 *  as text. Nothing here picks one: the choice starts empty (#58). */
export function currencyChoices(locale: string): CurrencyChoice[] {
  let codes: string[];
  try {
    codes = Intl.supportedValuesOf("currency");
  } catch {
    return [];
  }
  let names: Intl.DisplayNames | null = null;
  try {
    names = new Intl.DisplayNames([locale], { type: "currency" });
  } catch {
    names = null;
  }
  return codes
    .filter((code) => canonicalReferenceCurrency(code) === code)
    .sort()
    .map((code) => {
      let name: string | undefined;
      try {
        name = names?.of(code);
      } catch {
        name = undefined;
      }
      return { code, name: name ?? code };
    });
}
