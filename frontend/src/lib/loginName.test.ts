/** The setup screen's sign-in name check against the shared fixture
 *  (`__fixtures__/login-names.json`). The backend's
 *  `tests/test_login_name_fixture.py` drives the same rows through the service,
 *  so the two can only disagree by one suite going red (#10). */
import { describe, expect, it } from "vitest";

import fixture from "./__fixtures__/login-names.json";
import { canonicalLoginName, submittedLoginName } from "./loginName";

const ROWS = fixture.names;

/** The name as a quoted literal with everything outside printable ASCII
 *  escaped, so a row about U+0085 or U+FEFF names it in the report. */
function label(name: string): string {
  const escaped = name.replace(
    /[^\x20-\x7e]/g,
    (c) => `\\u${c.charCodeAt(0).toString(16).padStart(4, "0")}`,
  );
  return `"${escaped}"`;
}

describe("the sign-in name fixture", () => {
  // An empty list would make every `it.each` below a skip, not a failure.
  it("has rows of both verdicts, the defaults among them", () => {
    expect(ROWS.filter((row) => row.canonical === null).length).toBeGreaterThan(0);
    expect(ROWS.filter((row) => row.canonical !== null).length).toBeGreaterThan(0);
    for (const name of ["", "admin", "e2e-admin", "_admin", ".admin", "-admin"]) {
      expect(ROWS.map((row) => row.name)).toContain(name);
    }
  });

  it.each(ROWS.map((row) => [label(row.name), row] as const))(
    "%s is judged as the service judges it",
    (_label, row) => {
      expect(canonicalLoginName(row.name), row.why).toBe(row.canonical);
    },
  );

  // What the setup and sign-in screens submit (#21): the stored form, and a
  // refused name exactly as typed, never cut or trimmed by JavaScript's rules.
  it.each(ROWS.map((row) => [label(row.name), row] as const))(
    "%s is submitted as the service would store it",
    (_label, row) => {
      expect(submittedLoginName(row.name), row.why).toBe(row.canonical ?? row.name);
    },
  );
});
