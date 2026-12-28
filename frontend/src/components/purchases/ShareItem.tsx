import type { UseQueryResult } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import type { Item } from "../../api/types";
import { itemText } from "./text";

/** The item a share pays for, as its read stands: its name, that it is still
 *  being read, or that it couldn't be read, with a way to read it again. A
 *  failed read never looks like one that hasn't finished. */
export function ShareItem({ query, className = "" }: { query: UseQueryResult<Item> | undefined; className?: string }) {
  const { t } = useTranslation();
  if (query?.data) return <span className={`text-text ${className}`}>{itemText(query.data)}</span>;
  if (query?.isError) {
    return (
      <span className={`text-muted ${className}`}>
        {t("orders.itemUnreadable")}{" "}
        <button
          type="button"
          className="text-accent hover:underline"
          disabled={query.isFetching}
          onClick={() => void query.refetch()}
        >
          {t("orders.readAgain")}
        </button>
      </span>
    );
  }
  return <span className={`text-muted ${className}`}>{t("orders.itemLoading")}</span>;
}
