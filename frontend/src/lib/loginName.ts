/** The sign-in name rule, restated from the service so the setup screen refuses
 *  a malformed name before the round trip. The service is the authority
 *  (`canonical_login_name` in `backend/app/services/tenancy.py`): it strips the
 *  name, lowers it, and requires a letter or digit first, then up to 63 letters,
 *  digits, dots, underscores or hyphens. Both sides are held to one fixture,
 *  `__fixtures__/login-names.json`, so a change to either alone fails a suite.
 */
import { serviceStrip } from "./serviceText";

/** `LOGIN_NAME_RE`, matched whole as the service's `fullmatch` does. */
const LOGIN_NAME = /^[a-z0-9][a-z0-9._-]{0,63}$/;

/** The stored form of a sign-in name, as the service would store it, or null
 *  for a name the service refuses. JavaScript's `toLowerCase()` and Python's
 *  `str.lower()` agree on every character that lowers into the alphabet. */
export function canonicalLoginName(raw: string): string | null {
  const value = serviceStrip(raw).toLowerCase();
  return LOGIN_NAME.test(value) ? value : null;
}

/** What a screen submits for a sign-in name: the stored form when the service
 *  would accept the name, else the name exactly as typed. Either way the
 *  service judges what the browser judged, and nothing is cut or trimmed by
 *  rules the service does not share. */
export function submittedLoginName(raw: string): string {
  return canonicalLoginName(raw) ?? raw;
}
