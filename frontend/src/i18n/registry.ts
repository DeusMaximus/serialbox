/** Every shipped catalogue, one import line per language, and that line IS
 * the registration: i18next's `resources` are derived from this map in
 * `index.ts`, and `catalogue.test.ts` validates exactly this map against the
 * manifest. One list feeding both is the point: when the runtime and the
 * validation suite keep separate lists, a language can pass every gate while
 * the browser silently falls back to English, because nothing ever loaded it. */
import enAU from "./catalogues/en-AU.json";

export const CATALOGUES = {
  "en-AU": enAU,
} as const;
