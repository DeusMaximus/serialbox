import { describe, expect, it } from "vitest";

import { ApiError } from "../../api/client";
import i18n from "../../i18n";
import { refusalMessage } from "./data";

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
