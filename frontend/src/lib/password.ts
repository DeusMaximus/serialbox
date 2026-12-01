/** The password rule, restated from the service so the setup screen refuses a
 *  password before the round trip. The service is the authority
 *  (`validate_password` in `backend/app/services/auth.py`, with its limits in
 *  `backend/app/auth/credentials.py`): length is the one rule, counted in
 *  characters and never trimmed. Both sides are held to one fixture,
 *  `__fixtures__/passwords.json`, so a change to either alone fails a suite.
 */
import { serviceLength } from "./serviceText";

export const MIN_PASSWORD_LENGTH = 12;
export const MAX_PASSWORD_LENGTH = 1024;

/** The service's refusal codes for a password, which the screen renders
 *  through the same catalogue entries as the service's own refusal. */
export type PasswordRefusal = "auth.password_too_short" | "auth.password_too_long";

/** The code the service would refuse this password with, or null when it
 *  would accept it. The password is judged exactly as typed. */
export function passwordRefusal(password: string): PasswordRefusal | null {
  const length = serviceLength(password);
  if (length < MIN_PASSWORD_LENGTH) return "auth.password_too_short";
  if (length > MAX_PASSWORD_LENGTH) return "auth.password_too_long";
  return null;
}
