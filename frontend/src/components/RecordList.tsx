import { Plus } from "lucide-react";
import { useId, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";

import { ApiError } from "../api/client";
import type { RecordBase } from "../api/types";
import { formatDate } from "../lib/format";
import { usePresentationVersion } from "../lib/presentation";
import { matchesFilter } from "../lib/records";
import { ButtonLink, Chip, EmptyState, ErrorBanner, Input, PageTitle } from "./ui";

/** The list every menu entry opens (`docs/design.md` → *Lists*). One row per
 *  record, and the whole row is the link that opens it: actions live on the
 *  record's page, never as the row's click target (principle 2). Archived
 *  records are left out, one toggle away, and an archived row says so and
 *  since when (rule 10). A filter narrows the rows already read; it never
 *  sends what is typed anywhere.
 *
 *  A row is a link with its facts inside it, not a table row: a table's columns
 *  do not fit a phone, and a link in every cell would be one stop per cell for
 *  a keyboard. */
/** A row: a reference record, or a record with no archive (a receipt). */
export type ListRow = Pick<RecordBase, "id"> & { archived_at?: string | null };

export interface RecordListProps<T extends ListRow> {
  title: string;
  description: string;
  /** The add action: its label and where it goes. */
  add: { label: string; to: string };
  rows: readonly T[] | undefined;
  error: unknown;
  /** The "Show archived" toggle. Absent for records that are never archived
   *  (a receipt is corrected, never hidden: rule 4). */
  archive?: { includeArchived: boolean; onIncludeArchivedChange: (value: boolean) => void };
  /** Where a row goes. */
  href: (row: T) => string;
  /** The row's name, and the text the filter reads (name, path, model…). */
  name: (row: T) => ReactNode;
  filterText: (row: T) => string;
  /** One muted line under the name. */
  details?: (row: T) => ReactNode;
  /** Chips beside the name: kind, signs in. The archived chip is added here. */
  chips?: (row: T) => ReactNode;
  /** What the list says when there is nothing to show at all. */
  empty: string;
}

export function RecordList<T extends ListRow>(props: RecordListProps<T>) {
  usePresentationVersion();
  const { t } = useTranslation();
  const filterId = useId();
  const [query, setQuery] = useState("");
  const { rows } = props;
  const shown = rows?.filter((row) => matchesFilter(props.filterText(row), query));
  const loadError = props.error
    ? props.error instanceof ApiError
      ? props.error.message
      : t("common.requestFailed")
    : null;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-[1_1_16rem]">
          <PageTitle>{props.title}</PageTitle>
          <p className="mt-1 text-sm text-muted">{props.description}</p>
        </div>
        <ButtonLink to={props.add.to} className="shrink-0">
          <Plus aria-hidden className="size-4" />
          {props.add.label}
        </ButtonLink>
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className="min-w-0 flex-[1_1_14rem] sm:max-w-sm">
          <label htmlFor={filterId} className="sr-only">
            {t("list.filterLabel")}
          </label>
          <Input
            id={filterId}
            type="search"
            value={query}
            placeholder={t("list.filterPlaceholder")}
            autoComplete="off"
            onChange={(event) => setQuery(event.target.value)}
          />
        </div>
        {props.archive && (
          <label className="flex items-center gap-2 text-sm text-text">
            <input
              type="checkbox"
              className="size-4"
              checked={props.archive.includeArchived}
              onChange={(event) => props.archive?.onIncludeArchivedChange(event.target.checked)}
            />
            {t("list.showArchived")}
          </label>
        )}
      </div>
      <ErrorBanner message={loadError} />
      {shown === undefined ? (
        loadError ? null : <p className="text-sm text-muted">{t("common.loading")}</p>
      ) : rows?.length === 0 ? (
        <EmptyState>
          {props.empty}
          {props.archive && !props.archive.includeArchived && <span className="mt-1 block">{t("list.emptyArchivedHint")}</span>}
        </EmptyState>
      ) : shown.length === 0 ? (
        <EmptyState>{t("list.noMatch")}</EmptyState>
      ) : (
        <ul
          data-testid="record-list"
          className="divide-y divide-rule overflow-hidden rounded-md border border-border bg-surface"
        >
          {shown.map((row) => (
            <li key={row.id}>
              <Link
                to={props.href(row)}
                className="flex flex-wrap items-start gap-x-3 gap-y-1 px-3.5 py-3 hover:bg-chip focus-visible:bg-chip"
              >
                <span className="min-w-0 flex-[1_1_12rem]">
                  <span
                    className={`block text-sm font-medium wrap-anywhere ${row.archived_at ? "text-muted" : "text-text"}`}
                  >
                    {props.name(row)}
                  </span>
                  {props.details && (
                    <span className="mt-0.5 block text-xs text-muted wrap-anywhere">
                      {props.details(row)}
                    </span>
                  )}
                  {row.archived_at && (
                    <span className="mt-0.5 block text-xs text-muted">
                      {t("list.archivedOn", { date: formatDate(row.archived_at) })}
                    </span>
                  )}
                </span>
                <span className="flex flex-wrap gap-1.5">
                  {props.chips?.(row)}
                  {row.archived_at && <Chip>{t("list.archived")}</Chip>}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
