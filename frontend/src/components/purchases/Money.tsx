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

/** A conversion typed under a reference currency that has since changed: set
 *  aside, said in the currency it was typed under, and never sent (rule 7). */
export function StaleSnapshotNote({
  stale,
  to,
}: {
  stale: { currency: string; amount: string } | null;
  to: { offered: true; currency: string } | { offered: false };
}) {
  const { t } = useTranslation();
  if (!stale) return null;
  return (
    <p role="status" className="text-xs text-text" data-testid="stale-snapshot">
      {t("orders.snapshotStale", { currency: stale.currency })} <MoneyText currency={stale.currency} amount={stale.amount} />.{" "}
      {to.offered ? t("orders.snapshotStaleAgain", { currency: to.currency }) : t("orders.snapshotStaleNone")}
    </p>
  );
}
