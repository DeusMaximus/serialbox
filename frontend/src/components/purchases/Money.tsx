import { useTranslation } from "react-i18next";

import type { Money as MoneyValue } from "../../api/types";
import { formatMoney } from "../../lib/money";
import { usePresentationVersion } from "../../lib/presentation";

/** An amount in the currency stored with it, in monospace (`docs/design.md` →
 *  *Principles*, 3 and 10). The text is the server's; nothing here computes. */
export function MoneyText({ currency, amount }: { currency: string; amount: string }) {
  usePresentationVersion();
  return <span className="font-mono whitespace-nowrap">{formatMoney(currency, amount)}</span>;
}

/** A line's conversion, said as what it is: a snapshot taken when the amount was
 *  entered, in its own currency, never recalculated (rule 7). */
export function SnapshotText({ snapshot }: { snapshot: MoneyValue }) {
  const { t } = useTranslation();
  return (
    <span className="text-xs text-muted">
      {t("orders.snapshotAt")} <MoneyText currency={snapshot.currency} amount={snapshot.amount} />
    </span>
  );
}

/** An amount nobody recorded: said as unknown, with why (rule 6), never 0 and
 *  never a blank. */
export function UnknownAmount({ why }: { why: string }) {
  const { t } = useTranslation();
  return (
    <span className="text-sm">
      <span className="font-medium text-text">{t("orders.unknown")}</span>
      <span className="block text-xs text-muted">{why}</span>
    </span>
  );
}
