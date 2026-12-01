/** The access-token form's name check against the shared fixture
 *  (`__fixtures__/token-names.json`). The backend's
 *  `tests/test_token_name_fixture.py` drives the same rows through the service,
 *  so the two can only disagree by one suite going red (#21). */
import { describe, expect, it } from "vitest";

import fixture from "./__fixtures__/token-names.json";
import { judgeTokenName, MAX_TOKEN_NAME_LENGTH } from "./tokenName";

const ROWS = fixture.names;

describe("the token name fixture", () => {
  // An empty list would make every `it.each` below a skip, not a failure.
  it("has rows of every verdict, and pasted names at the limit among them", () => {
    const codes = new Set(ROWS.map((row) => row.code));
    expect(codes).toEqual(new Set([null, "name.blank", "value.out_of_range"]));
    // A name stored at the limit that arrives longer, because of the
    // whitespace around it: the value a `maxLength` used to cut.
    const atTheLimit = ROWS.filter(
      (row) =>
        row.stored !== null &&
        [...row.stored].length === MAX_TOKEN_NAME_LENGTH &&
        row.name.length > MAX_TOKEN_NAME_LENGTH &&
        /^\s/u.test(row.name),
    );
    expect(atTheLimit.length).toBeGreaterThan(0);
  });

  it.each(ROWS.map((row) => [row.why, row] as const))(
    "%s: judged as the service judges it, and submitted as it would store it",
    (_label, row) => {
      // `stored` is what the form submits; `code` is the refusal it shows.
      expect(judgeTokenName(row.name), row.why).toEqual({ stored: row.stored, code: row.code });
    },
  );
});
