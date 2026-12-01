/** The access-token name rule, restated from the service so the form refuses a
 *  name before the round trip and submits the name the service will store. The
 *  service is the authority (`validate_name` in
 *  `backend/app/services/tokens.py`): it trims the name and requires 1 to 100
 *  characters of what is left. Both sides are held to one fixture,
 *  `__fixtures__/token-names.json`, so a change to either alone fails a suite.
 */
import { serviceLength, serviceStrip } from "./serviceText";

export const MAX_TOKEN_NAME_LENGTH = 100;

/** The service's refusal codes for a token name. */
export type TokenNameRefusal = "name.blank" | "value.out_of_range";

export type TokenNameVerdict =
  | { stored: string; code: null }
  | { stored: null; code: TokenNameRefusal };

/** The name the service would store, or the code it would refuse the name
 *  with. The limit is on the trimmed name, so the whole value as typed or
 *  pasted is judged: nothing is cut before the check. */
export function judgeTokenName(raw: string): TokenNameVerdict {
  const stored = serviceStrip(raw);
  if (stored === "") return { stored: null, code: "name.blank" };
  if (serviceLength(stored) > MAX_TOKEN_NAME_LENGTH) {
    return { stored: null, code: "value.out_of_range" };
  }
  return { stored, code: null };
}
