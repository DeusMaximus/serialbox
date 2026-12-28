import i18n from "../i18n";
import { formatPreferences } from "./presentation";
import { recordStrip } from "./serviceText";

/** Money in the browser (rule 7; `docs/schema.md` → *Minor units at entry and
 *  display*). The browser sends decimal text and shows the decimal text the
 *  server rendered. It never reads an amount into a JavaScript number, never
 *  adds two amounts, and never infers a currency's scale from its locale: how
 *  many decimals a currency takes is the server's to judge, from its one scale
 *  table. Pure, so `money.test.ts` drives it without a browser. */

/** The shape the server parses (`money.parse`): ASCII digits, then optionally a
 *  point and one or more digits. No sign, separator or exponent. */
const DECIMAL_TEXT = /^[0-9]+(?:\.[0-9]+)?$/;

/** An amount field as the request model reads it: stripped as `Input` strips,
 *  and blank meaning not entered (an unknown amount, rule 6). */
export function amountText(raw: string): string | null {
  const text = recordStrip(raw);
  return text === "" ? null : text;
}

/** Whether entered text has the shape of an amount. The currency's precision
 *  is not checked here: the server refuses too many decimals by name. */
export function isDecimalText(text: string): boolean {
  return DECIMAL_TEXT.test(text);
}

/** A currency code by its shape: three letters. Whether ISO 4217 lists it with a
 *  minor unit is the server's to say. Upper-cased, as the server stores it. */
export function currencyCode(raw: string): string | null {
  const text = recordStrip(raw).toUpperCase();
  return /^[A-Z]{3}$/.test(text) ? text : null;
}

function decimalMark(locale: string): string {
  try {
    return (
      new Intl.NumberFormat(locale).formatToParts(1.5).find((part) => part.type === "decimal")
        ?.value ?? "."
    );
  } catch {
    return ".";
  }
}

/** The server's decimal text in the locale's grouping and decimal mark, every
 *  digit kept: the whole part goes through `BigInt`, which groups exactly, and
 *  the fraction is copied as the server wrote it, so its scale is the
 *  currency's, never the locale's. Anything that is not decimal text is shown
 *  as it came. */
export function groupDecimalWith(locale: string, text: string): string {
  const match = /^([0-9]+)(?:\.([0-9]+))?$/.exec(text);
  if (!match) return text;
  let whole: string;
  try {
    whole = BigInt(match[1]).toLocaleString(locale);
  } catch {
    whole = match[1];
  }
  return match[2] === undefined ? whole : `${whole}${decimalMark(locale)}${match[2]}`;
}

/** An amount as a person reads it: its own currency code and the server's
 *  digits ("USD 1,234.50"). The code is always shown, because an amount is
 *  never read under any other (rule 7). */
export function formatMoneyWith(locale: string, currency: string, text: string): string {
  return i18n.t("money.amount", { currency, amount: groupDecimalWith(locale, text) });
}

export function formatMoney(currency: string, text: string): string {
  return formatMoneyWith(formatPreferences().locale, currency, text);
}
