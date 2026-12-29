import { useEffect, useId, useState } from "react";
import { useTranslation } from "react-i18next";

import type { ItemListQuery, ItemRow } from "../../api/types";
import { formLabel } from "../../components/purchases/text";
import { Button, Field, Input } from "../../components/ui";
import { useItemPages } from "./data";
import { rowName, whereText } from "./labels";

/** Picks an item by what search finds (#262): a name, a tag or a serial,
 *  matched by the server. The choice is shown by name before anything is sent,
 *  and nothing is chosen for the person. */
export function ItemSearchPicker({
  label,
  hint,
  query,
  chosen,
  onChoose,
  exclude,
  error,
}: {
  label: string;
  hint?: string;
  /** What to search among: an entry, the spare parts. */
  query: Omit<ItemListQuery, "q">;
  chosen: ItemRow | null;
  onChoose: (row: ItemRow | null) => void;
  /** Ids never offered, such as the item itself. */
  exclude?: ReadonlySet<string>;
  error?: string;
}) {
  const { t } = useTranslation();
  const listId = useId();
  const [text, setText] = useState("");
  const [sent, setSent] = useState("");
  useEffect(() => {
    const timer = window.setTimeout(() => setSent(text.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [text]);
  const pages = useItemPages({ ...query, q: sent }, sent !== "" && !chosen);
  // Every page read so far, with a way to read the next: a match past the
  // first page must still be choosable.
  const found = (pages.data?.pages ?? []).flatMap((page) => page.items).filter((row) => !exclude?.has(row.id));

  if (chosen) {
    return (
      <div className="space-y-1">
        <span className="block text-xs font-medium text-muted">{label}</span>
        <div className="flex flex-wrap items-center gap-2 rounded-sm border border-border px-2.5 py-1.5 text-sm">
          <span className="min-w-0 flex-1 text-text" data-testid="picked">
            {rowName(chosen)}
            <span className="ms-2 text-xs text-muted">{formLabel(chosen.form)}</span>
          </span>
          <Button type="button" variant="secondary" onClick={() => onChoose(null)}>
            {t("devices.picker.change")}
          </Button>
        </div>
        {error && <span className="block text-xs text-danger">{error}</span>}
      </div>
    );
  }
  return (
    <div className="space-y-1.5">
      <Field label={label} hint={hint ?? t("devices.picker.hint")} error={error}>
        <Input
          type="search"
          value={text}
          autoComplete="off"
          spellCheck={false}
          aria-controls={listId}
          onChange={(event) => setText(event.target.value)}
        />
      </Field>
      <div id={listId} aria-live="polite">
        {sent !== "" &&
          (pages.isLoading ? (
            <p className="text-xs text-muted">{t("common.loading")}</p>
          ) : pages.error && !pages.data ? (
            // The first page failed: there is nothing to show beside it.
            <p className="text-xs text-danger">{t("devices.picker.failed")}</p>
          ) : found.length === 0 && !pages.hasNextPage && !pages.isFetchNextPageError ? (
            <p className="text-xs text-muted">{t("devices.picker.none")}</p>
          ) : (
            <div className="space-y-1.5">
              <ul className="divide-y divide-rule rounded-sm border border-border bg-surface">
                {found.map((row) => {
                  const where = whereText(row);
                  return (
                    <li key={row.id}>
                      <button
                        type="button"
                        onClick={() => {
                          onChoose(row);
                          setText("");
                        }}
                        className="block w-full px-2.5 py-1.5 text-start text-sm hover:bg-chip focus-visible:bg-chip"
                      >
                        <span className="text-text">{rowName(row)}</span>
                        <span className="ms-2 text-xs text-muted">
                          {[formLabel(row.form), row.serial, where].filter(Boolean).join(t("common.dotSeparator"))}
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
              {/* A later page that failed is said beside what was read, and
                  "Show more" stays to try it again. */}
              {pages.isFetchNextPageError && <p className="text-xs text-danger">{t("devices.picker.failed")}</p>}
              {pages.hasNextPage && (
                <Button type="button" variant="secondary" pending={pages.isFetchingNextPage} onClick={() => void pages.fetchNextPage()}>
                  {t("devices.list.more")}
                </Button>
              )}
            </div>
          ))}
      </div>
    </div>
  );
}
