/** The sign-in name rule, restated from the service so the setup screen refuses
 *  a malformed name before the round trip. The service is the authority
 *  (`canonical_login_name` in `backend/app/services/tenancy.py`): it strips the
 *  name, lowers it, and requires a letter or digit first, then up to 63 letters,
 *  digits, dots, underscores or hyphens. Both sides are held to one fixture,
 *  `__fixtures__/login-names.json`, so a change to either alone fails a suite.
 */

/** The characters Python's `str.strip()` removes: those `str.isspace()` is true
 *  for. Not `String.prototype.trim()`'s set, which leaves U+001C–U+001F and
 *  U+0085 and removes U+FEFF, the other way round from Python. */
const SERVICE_WHITESPACE =
  "\\t\\n\\v\\f\\r\\x1c-\\x20\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000";
const SURROUNDING_WHITESPACE = new RegExp(
  `^[${SERVICE_WHITESPACE}]+|[${SERVICE_WHITESPACE}]+$`,
  "g",
);

/** `LOGIN_NAME_RE`, matched whole as the service's `fullmatch` does. */
const LOGIN_NAME = /^[a-z0-9][a-z0-9._-]{0,63}$/;

/** The stored form of a sign-in name, as the service would store it, or null
 *  for a name the service refuses. JavaScript's `toLowerCase()` and Python's
 *  `str.lower()` agree on every character that lowers into the alphabet. */
export function canonicalLoginName(raw: string): string | null {
  const value = raw.replace(SURROUNDING_WHITESPACE, "").toLowerCase();
  return LOGIN_NAME.test(value) ? value : null;
}
