/** How the service reads text, restated for the browser's checks. A check that
 *  restates a service rule has to see the value the service will see, so it
 *  trims and counts the way Python does, not the way JavaScript does.
 *
 *  - **Trimming** is Python's `str.strip()`: it removes the characters
 *    `str.isspace()` is true for. That is not `String.prototype.trim()`'s set,
 *    which leaves U+001C–U+001F and U+0085 and removes U+FEFF, the other way
 *    round from Python.
 *  - **Length** is Python's `len()`: code points. `String.prototype.length`,
 *    and with it the `minLength` and `maxLength` attributes, counts UTF-16
 *    units, so an emoji is one character to the service and two to them.
 */

/** The characters Python's `str.strip()` removes. */
const SERVICE_WHITESPACE =
  "\\t\\n\\v\\f\\r\\x1c-\\x20\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000";
const SURROUNDING_WHITESPACE = new RegExp(
  `^[${SERVICE_WHITESPACE}]+|[${SERVICE_WHITESPACE}]+$`,
  "g",
);

/** `raw.strip()`, as the service would compute it. */
export function serviceStrip(raw: string): string {
  return raw.replace(SURROUNDING_WHITESPACE, "");
}

/** `len(value)`, as the service would compute it: code points. A lone
 *  surrogate counts as one, as it does in Python. */
export function serviceLength(value: string): number {
  return [...value].length;
}
