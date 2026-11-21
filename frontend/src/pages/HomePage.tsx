import { useTranslation } from "react-i18next";

import { EmptyState, PageTitle } from "../components/ui";

/** The start page, empty until the inventory milestones give it something to
 *  show. */
export function HomePage() {
  const { t } = useTranslation();
  return (
    <div className="space-y-6">
      <PageTitle>{t("home.title")}</PageTitle>
      <EmptyState>{t("home.empty")}</EmptyState>
    </div>
  );
}
