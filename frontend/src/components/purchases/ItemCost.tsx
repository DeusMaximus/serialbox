import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";

import type { Item } from "../../api/types";
import { costState } from "../../lib/acquisitions";
import { MoneyText, SnapshotText } from "./Money";

/** An item's own cost with its basis (rule 9; `docs/schema.md` → *Where an
 *  item's cost comes from*): its share of the receipt line that paid for it,
 *  linked to the order, or unknown with why. Built by #265 to be mounted on the
 *  item page (#264): whichever merges second mounts it.
 *
 *  Nothing is drawn when the item read carries no `cost`: the service masks it
 *  for a principal who may not see costs, and this renders that answer as
 *  given (`docs/design.md` → *Principles*, 11). No total: an item's own share
 *  is the only figure M1a has. */
export function ItemCost({ item }: { item: Pick<Item, "cost" | "form"> }) {
  const { t } = useTranslation();
  const state = costState(item.cost);
  if (!state.shown) return null;
  return (
    <section aria-labelledby="item-cost" className="rounded-md bg-text px-4 py-3 text-bg" data-testid="item-cost">
      <h2 id="item-cost" className="text-xs font-medium">
        {t("purchases.ownCost")}
      </h2>
      {state.known ? (
        <>
          <p className="mt-1 text-lg font-semibold">
            <MoneyText currency={state.currency} amount={state.amount} />
          </p>
          <p className="mt-1 text-xs">
            {t("purchases.basis.share")}{" "}
            <Link to={`/orders/${state.acquisitionId}`} className="underline">
              {t("purchases.basis.order")}
            </Link>
          </p>
          {state.snapshot && (
            <p className="mt-0.5 [&_span]:text-bg">
              <SnapshotText snapshot={state.snapshot} />
            </p>
          )}
        </>
      ) : (
        <>
          <p className="mt-1 text-lg font-semibold">
            {state.why === "assembly" ? t("purchases.noneOfItsOwn") : t("orders.unknown")}
          </p>
          <p className="mt-1 text-xs">
            {t(`purchases.why.${state.why}`)}
            {state.acquisitionId && (
              <>
                {" "}
                <Link to={`/orders/${state.acquisitionId}`} className="underline">
                  {t("purchases.basis.order")}
                </Link>
              </>
            )}
          </p>
        </>
      )}
    </section>
  );
}
