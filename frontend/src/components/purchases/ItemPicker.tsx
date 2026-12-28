import { useId, useLayoutEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError, items } from "../../api/client";
import { unfundable } from "../../lib/acquisitions";
import { stored } from "../../lib/records";
import { Button, Field, Input } from "../ui";
import { itemText } from "./text";

/** An item already recorded, named by its asset tag or its ID and read back
 *  before anything is saved, so the person sees which item it is. The lookup
 *  is one call (`GET /items/{reference}`): searching by name waits for the item
 *  lists and search (#262), and that can replace the lookup here without
 *  changing what the form receives, the item's id and a label.
 *
 *  A change is one call carrying both the text and what it resolves to, so a
 *  parent that rebuilds its draft from the value it rendered never loses one
 *  to the other. A lookup's answer goes to the newest `onChange` and only
 *  while the text is still the one looked up: typing during the lookup keeps
 *  what was typed and attaches nothing found for older text. */
export type PickerChange = { reference: string; resolved: { id: string; label: string } | null };

export function ItemPicker({
  value,
  resolved,
  onChange,
  current = null,
  error,
  label,
}: {
  value: string;
  resolved: { id: string; label: string } | null;
  onChange: (change: PickerChange) => void;
  /** The item a share pays for now, which it may keep. */
  current?: string | null;
  error?: string;
  label?: string;
}) {
  const { t } = useTranslation();
  const hint = useId();
  const [pending, setPending] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const latest = useRef({ value, onChange });
  useLayoutEffect(() => {
    latest.current = { value, onChange };
  });
  const find = async () => {
    const typed = value;
    const reference = stored(typed);
    if (resolved) onChange({ reference: typed, resolved: null });
    setProblem(null);
    if (reference === null) return;
    setPending(true);
    const stillTyped = () => latest.current.value === typed;
    try {
      const item = await items.get(reference);
      if (!stillTyped()) return;
      const why = unfundable(item, current);
      if (why) setProblem(t(`purchases.picker.${why}`));
      else latest.current.onChange({ reference: typed, resolved: { id: item.id, label: itemText(item) } });
    } catch (err) {
      if (!stillTyped()) return;
      setProblem(
        err instanceof ApiError && err.status === 404 ? t("purchases.picker.missing") : t("purchases.picker.failed"),
      );
    } finally {
      setPending(false);
    }
  };
  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-end gap-2">
        <Field
          label={label ?? t("purchases.picker.label")}
          hint={t("purchases.picker.hint")}
          error={problem ?? error}
          className="min-w-0 flex-[1_1_14rem]"
        >
          <Input
            value={value}
            autoComplete="off"
            spellCheck={false}
            className="font-mono"
            aria-describedby={hint}
            onChange={(event) => {
              onChange({ reference: event.target.value, resolved: null });
              setProblem(null);
            }}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                void find();
              }
            }}
          />
        </Field>
        <Button type="button" variant="secondary" pending={pending} onClick={() => void find()}>
          {t("purchases.picker.find")}
        </Button>
      </div>
      <p id={hint} aria-live="polite" className="text-xs text-muted">
        {resolved ? t("purchases.picker.found", { item: resolved.label }) : ""}
      </p>
    </div>
  );
}
