import { describe, expect, it } from "vitest";

import { ApiError } from "../../api/client";
import i18n from "../../i18n";
import { nameRules, reasonRules, reasonText, refusalMessage } from "./data";

/** A reference route's refusal said in the person's terms. The bodies are the
 *  shapes `backend/app/services/records.py` and `audit_log.amended` send: a
 *  code, the server's English, and the field it concerns. */

function refusal(status: number, code: string, field: string | null, detail = "server text") {
  return new ApiError(status, {
    message: detail,
    detail,
    code,
    params: field === null ? {} : { field },
  });
}

describe("refusalMessage", () => {
  it.each([
    [409, "record.conflict", "name", "records.refusal.nameTaken"],
    [409, "record.conflict", "archived", "records.refusal.signsIn"],
    [409, "record.conflict", "membership_id", "records.refusal.signsIn"],
    [409, "record.conflict", "key", "records.refusal.conflict"],
    [422, "record.invalid", "reason", "records.refusal.reasonRequired"],
    [422, "record.invalid", "parent_id", "records.refusal.placeLoop"],
    [422, "record.invalid", "rename", "records.refusal.nameOrRename"],
    [404, "record.missing", "id", "records.refusal.gone"],
  ] as const)("%i %s naming %s says %s", (status, code, field, key) => {
    const text = refusalMessage(refusal(status, code, field));
    expect(text).toBe(i18n.t(key));
    expect(text).not.toContain("server text");
  });

  it("an invalid field it has no sentence for is named by its label", () => {
    expect(refusalMessage(refusal(422, "record.invalid", "end_of_life_on_latest"))).toBe(
      i18n.t("records.refusal.invalid", { field: "Latest end of life" }),
    );
  });

  it("a link to a record that is gone names the link", () => {
    expect(refusalMessage(refusal(404, "record.missing", "manufacturer_party_id"))).toBe(
      i18n.t("records.refusal.missingLink", { field: "Maker" }),
    );
  });

  it("any other refusal is the client's resolution of it, unchanged", () => {
    expect(refusalMessage(refusal(403, "auth.forbidden", null, "Resolved"))).toBe("Resolved");
    expect(refusalMessage(refusal(409, "record.conflict", null))).toBe(
      i18n.t("records.refusal.conflict"),
    );
    expect(refusalMessage(refusal(422, "record.invalid", null, "Resolved"))).toBe("Resolved");
  });

  it("a failure that is no response says the request failed", () => {
    expect(refusalMessage(new TypeError("Failed to fetch"))).toBe(i18n.t("common.requestFailed"));
  });
});

/** The form rules restate the server's judgement of text, so they read it the
 *  way the server does: the name and the reason after the request model's
 *  strip, the reason's blankness as `audit_log.amended` judges it. */
describe("the name and reason rules", () => {
  const name = (value: string) => nameRules().validate(value);
  const reason = (value: string) => reasonRules(["model_number"]).validate(value);

  it.each([
    ["", false],
    ["   ", false],
    ["\x85\u3000", false],
    ["\uFEFF", true],
    ["\x1c", true],
    ["Sam", true],
    [` ${"a".repeat(200)}\x85`, true],
    ["a".repeat(201), false],
    ["😀".repeat(200), true],
  ])("a name of %j is accepted: %s", (value, accepted) => {
    expect(name(value) === true).toBe(accepted);
  });

  it.each([
    ["", false],
    ["\x85 ", false],
    // The request model keeps U+001C–U+001F; `reason.strip()` then finds the
    // reason blank, so the form refuses it before the server does.
    ["\x1c\x1f", false],
    // A byte-order mark survives both, so the server accepts it as a reason.
    ["\uFEFF", true],
    ["Read off the label wrongly.", true],
  ])("a reason of %j is accepted: %s", (value, accepted) => {
    expect(reason(value) === true).toBe(accepted);
  });

  it("no reason is asked when nothing is corrected", () => {
    expect(reasonRules([]).validate("")).toBe(true);
  });

  it("the reason is sent as the request model would keep it", () => {
    expect(reasonText(" \x85Read wrongly.\u3000")).toBe("Read wrongly.");
    expect(reasonText("\uFEFFRead wrongly.")).toBe("\uFEFFRead wrongly.");
  });
});
