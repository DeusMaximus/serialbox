import { Plus } from "lucide-react";
import { useEffect, useId, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router-dom";

import { PARTS_FILTERS, type DeviceEntry, type ItemListQuery, type ItemRow, type PartsFilter } from "../../api/types";
import { formLabel } from "../../components/purchases/text";
import { rowName, stageText, whereText } from "./labels";
import { Button, ButtonLink, Chip, EmptyState, ErrorBanner, Input, PageTitle } from "../../components/ui";
import { usePresentationVersion } from "../../lib/presentation";
import { useItemPages, itemRefusal } from "./data";
import { AssetTag } from "./shared";

/** The Devices lists (#264) and search, on #262's reads. Each entry is a view
 *  of one table (`docs/design.md` → *Shell and navigation*); the rows are read
 *  from the server a page at a time, and the filter box asks the server too,
 *  with the same literal match as search, within the entry. A row is one link:
 *  the record's page holds the actions (principle 2).
 *
 *  There is no "Show archived" toggle yet: nothing in M1a can archive an item
 *  (retiring and disposing are M1c's), so it would reveal nothing. */

function ItemRows({ rows, showForm }: { rows: ItemRow[]; showForm?: boolean }) {
  const { t } = useTranslation();
  return (
    <ul data-testid="item-list" className="divide-y divide-rule overflow-hidden rounded-md border border-border bg-surface">
      {rows.map((row) => {
        const where = whereText(row);
        const facts: ReactNode[] = [];
        if (showForm) facts.push(formLabel(row.form));
        // The product names the row when the item has no name of its own.
        if (row.product_name && row.name) facts.push(row.product_name);
        if (row.serial) facts.push(<span className="font-mono">{row.serial}</span>);
        if (where) facts.push(where);
        return (
          <li key={row.id}>
            <Link
              to={`/items/${row.id}`}
              className="flex flex-wrap items-start gap-x-3 gap-y-1 px-3.5 py-3 hover:bg-chip focus-visible:bg-chip"
            >
              <span className="min-w-0 flex-[1_1_12rem]">
                <span className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-medium wrap-anywhere text-text">{rowName(row)}</span>
                  {row.asset_tag && (row.name || row.product_name) && <AssetTag tag={row.asset_tag} />}
                </span>
                {facts.length > 0 && (
                  <span className="mt-0.5 block text-xs wrap-anywhere text-muted">
                    {facts.map((fact, index) => (
                      <span key={index}>
                        {index > 0 && t("common.dotSeparator")}
                        {fact}
                      </span>
                    ))}
                  </span>
                )}
              </span>
              {row.stage !== "in_service" && (
                <span className="flex flex-wrap gap-1.5">
                  <Chip>{stageText(row.stage)}</Chip>
                </span>
              )}
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

/** The rows of one query, a page at a time, with what the list says when it
 *  has none. */
function PagedRows({
  query,
  empty,
  noMatch,
  showForm,
}: {
  query: ItemListQuery;
  empty: string;
  noMatch?: string;
  showForm?: boolean;
}) {
  const { t } = useTranslation();
  const pages = useItemPages(query);
  const rows = pages.data?.pages.flatMap((page) => page.items);
  if (pages.error && !rows) return <ErrorBanner message={itemRefusal(pages.error)} />;
  if (!rows) return <p className="text-sm text-muted">{t("common.loading")}</p>;
  if (rows.length === 0) return <EmptyState>{query.q ? (noMatch ?? t("devices.list.noMatch")) : empty}</EmptyState>;
  return (
    <div className="space-y-3">
      <ItemRows rows={rows} showForm={showForm} />
      {pages.error && <ErrorBanner message={itemRefusal(pages.error)} />}
      {pages.hasNextPage && (
        <Button type="button" variant="secondary" pending={pages.isFetchingNextPage} onClick={() => void pages.fetchNextPage()}>
          {t("devices.list.more")}
        </Button>
      )}
    </div>
  );
}

/** A filter box whose text is sent to the server once the person pauses. */
function useServerFilter(): [string, (value: string) => void, string] {
  const [text, setText] = useState("");
  const [sent, setSent] = useState("");
  useEffect(() => {
    const timer = window.setTimeout(() => setSent(text.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [text]);
  return [text, setText, sent];
}

const ADD_FORM: Record<DeviceEntry, string> = {
  systems: "device",
  phones_tablets: "device",
  parts: "part",
  accessories: "accessory",
  expansions: "expansion",
};

export function DeviceListPage({ entry }: { entry: DeviceEntry }) {
  usePresentationVersion();
  const { t } = useTranslation();
  const filterId = useId();
  const [text, setText, sent] = useServerFilter();
  const [parts, setParts] = useState<PartsFilter>("spare");
  const query: ItemListQuery = { entry, ...(entry === "parts" ? { parts } : {}), ...(sent ? { q: sent } : {}) };
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-[1_1_16rem]">
          <PageTitle>{t(`deviceLists.${entry}.title`)}</PageTitle>
          <p className="mt-1 text-sm text-muted">{t(`deviceLists.${entry}.description`)}</p>
        </div>
        <ButtonLink to={`/items/new?form=${ADD_FORM[entry]}`} className="shrink-0">
          <Plus aria-hidden className="size-4" />
          {t("devices.add")}
        </ButtonLink>
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className="min-w-0 flex-[1_1_14rem] sm:max-w-sm">
          <label htmlFor={filterId} className="sr-only">
            {t("devices.list.filterLabel")}
          </label>
          <Input
            id={filterId}
            type="search"
            value={text}
            placeholder={t("devices.list.filterPlaceholder")}
            autoComplete="off"
            spellCheck={false}
            onChange={(event) => setText(event.target.value)}
          />
        </div>
        {entry === "parts" && (
          <fieldset className="flex flex-wrap gap-3">
            <legend className="sr-only">{t("devices.parts.legend")}</legend>
            {PARTS_FILTERS.map((option) => (
              <label key={option} className="flex items-center gap-1.5 text-sm text-text">
                <input
                  type="radio"
                  name="parts"
                  className="size-4"
                  checked={parts === option}
                  onChange={() => setParts(option)}
                />
                {t(`devices.parts.${option}`)}
              </label>
            ))}
          </fieldset>
        )}
      </div>
      <PagedRows query={query} empty={t(`deviceLists.${entry}.empty`)} />
    </div>
  );
}

/** Search (#262): a literal match, ignoring case, in an item's name, its serial
 *  or any tag it has had, in the Devices section unless "All sections" is
 *  ticked. Nothing is searched until something is typed. */
export function SearchPage() {
  usePresentationVersion();
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const q = (params.get("q") ?? "").trim();
  const allSections = params.get("all_sections") === "true";
  return (
    <div className="space-y-5">
      <div>
        <PageTitle>{t("devices.search.title")}</PageTitle>
        <p className="mt-1 text-sm text-muted">{t("devices.search.description")}</p>
      </div>
      <label className="flex items-center gap-2 text-sm text-text">
        <input
          type="checkbox"
          className="size-4"
          checked={allSections}
          onChange={(event) => {
            const next = new URLSearchParams(params);
            if (event.target.checked) next.set("all_sections", "true");
            else next.delete("all_sections");
            setParams(next, { replace: true });
          }}
        />
        {t("devices.search.allSections")}
      </label>
      {q === "" ? (
        <EmptyState>{t("devices.search.prompt")}</EmptyState>
      ) : (
        <PagedRows
          query={{ q, ...(allSections ? { all_sections: true } : {}) }}
          empty={t("devices.search.prompt")}
          noMatch={t("devices.search.none", { q })}
          showForm
        />
      )}
    </div>
  );
}
