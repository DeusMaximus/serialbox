import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";

import type { HistoryEvent, ItemLink } from "../../api/types";
import { Button, EmptyState, ErrorBanner } from "../../components/ui";
import { formatDateTime } from "../../lib/format";
import { usePresentationVersion } from "../../lib/presentation";
import { itemRefusal, useEvents } from "./data";
import { dayText, eventText, itemName } from "./labels";

/** The History tab (#264): what happened, newest first, from
 *  `GET /items/{id}/events`. Each row says when it happened, as it was
 *  recorded (a day, a range, or not recorded: rule 5), and when it was entered.
 *  A system's history includes what happened to its parts while they were in
 *  it, each naming the part. A record the reader cannot see is said to be
 *  hidden, never left blank (rule 11). Correcting an event is M1c's. */

function SubjectLink({ link }: { link: ItemLink }) {
  const { t } = useTranslation();
  if (!link.item_id) return <span>{t("history.hidden")}</span>;
  return (
    <Link to={`/items/${link.item_id}`} className="text-accent hover:underline">
      {itemName(link)}
    </Link>
  );
}

export function HistoryList({ events, subject }: { events: HistoryEvent[]; subject: string }) {
  const { t } = useTranslation();
  return (
    <ol data-testid="history" className="divide-y divide-rule overflow-hidden rounded-md border border-border bg-surface">
      {events.map((event) => {
        const when = dayText(event.occurred_at, event.occurred_at_latest, event.occurred_precision);
        return (
          <li key={event.id} data-testid="history-row" className="flex flex-wrap gap-x-4 gap-y-0.5 px-3.5 py-2.5 text-sm">
            <span className={`w-40 shrink-0 font-mono text-xs ${when ? "text-text" : "text-muted"}`}>
              {when ?? t("history.dateNotRecorded")}
            </span>
            <span className="min-w-0 flex-[1_1_14rem]">
              <span className="block text-text">
                {event.item.item_id !== subject && (
                  <>
                    <SubjectLink link={event.item} />
                    {t("history.subjectSeparator")}
                  </>
                )}
                {eventText(event)}
              </span>
              <span className="block text-xs text-muted">
                {t("history.recorded", { when: formatDateTime(event.recorded_at) })}
              </span>
            </span>
          </li>
        );
      })}
    </ol>
  );
}

export function HistoryTab({ item }: { item: string }) {
  usePresentationVersion();
  const { t } = useTranslation();
  const pages = useEvents(item);
  const events = pages.data?.pages.flatMap((page) => page.items);
  if (pages.error && !events) return <ErrorBanner message={itemRefusal(pages.error)} />;
  if (!events) return <p className="text-sm text-muted">{t("common.loading")}</p>;
  if (events.length === 0) return <EmptyState>{t("history.none")}</EmptyState>;
  return (
    <div className="space-y-3">
      <HistoryList events={events} subject={item} />
      {pages.error && <ErrorBanner message={itemRefusal(pages.error)} />}
      {pages.hasNextPage && (
        <Button type="button" variant="secondary" pending={pages.isFetchingNextPage} onClick={() => void pages.fetchNextPage()}>
          {t("devices.list.more")}
        </Button>
      )}
    </div>
  );
}
