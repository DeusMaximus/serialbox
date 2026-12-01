/** The setup screen's password check against the shared fixture
 *  (`__fixtures__/passwords.json`). The backend's
 *  `tests/test_password_fixture.py` drives the same rows through the service,
 *  so the two can only disagree by one suite going red (#21). */
import { describe, expect, it } from "vitest";

import fixture from "./__fixtures__/passwords.json";
import { passwordRefusal } from "./password";

const ROWS = fixture.passwords;

/** A row's name in the report: its `why`, since a password can be 1025
 *  characters long. */
function label(row: (typeof ROWS)[number]): string {
  return row.why;
}

describe("the password fixture", () => {
  // An empty list would make every `it.each` below a skip, not a failure.
  it("has rows of every verdict, the issue's two among them", () => {
    const codes = new Set(ROWS.map((row) => row.code));
    expect(codes).toEqual(new Set([null, "auth.password_too_short", "auth.password_too_long"]));
    // Six emoji, and 1025 ASCII characters: the cases #21 names.
    expect(ROWS.map((row) => row.password)).toContain("\u{1F600}".repeat(6));
    expect(ROWS.map((row) => row.password)).toContain("a".repeat(1025));
  });

  it.each(ROWS.map((row) => [label(row), row] as const))(
    "%s: judged as the service judges it",
    (_label, row) => {
      expect(passwordRefusal(row.password), row.why).toBe(row.code);
    },
  );
});
