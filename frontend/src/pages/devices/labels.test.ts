import { describe, expect, it } from "vitest";

import type { ItemRow } from "../../api/types";
import "../../i18n";
import { whereText } from "./labels";

/** Where a row says an item is (#264). A slot is its parent's own (rule 1). */

const row = (path: ItemRow["path"], place: string | null = null): ItemRow => ({
  id: "drive",
  section_id: "devices",
  form: "part",
  role: null,
  name: "Drive",
  serial: null,
  product_id: null,
  product_name: null,
  stage: "in_service",
  disposition: null,
  path,
  root_id: path ? (path[path.length - 1]?.item_id ?? null) : null,
  place_id: place ? "shelf" : null,
  place_name: place,
  position: null,
});

const step = (item_id: string, name: string | null, slot: string | null = null) => ({ item_id, name, slot_id: slot ? `${item_id}-slot` : null, slot });

describe("where a row says an item is", () => {
  it("names a nested slot under the part that owns it, with the system beside it", () => {
    const path = [step("board", "Board", "M.2 slot 2"), step("case", "Case"), step("atlas", "ATLAS")];
    expect(whereText(row(path))).toBe("M.2 slot 2 of Board, in ATLAS");
  });

  it("names a slot of the system itself without repeating it", () => {
    expect(whereText(row([step("atlas", "ATLAS", "Bay 1")]))).toBe("Bay 1 of ATLAS");
  });

  it("names the parent and the system for a part in no slot", () => {
    expect(whereText(row([step("case", "Case"), step("atlas", "ATLAS")]))).toBe("In Case, in ATLAS");
  });

  it("names the place of a loose item, and nothing when nothing is known", () => {
    expect(whereText(row([], "Shelf"))).toBe("Shelf");
    expect(whereText(row(null))).toBeNull();
  });
});
