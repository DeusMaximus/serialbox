import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { ApiError, metaQuery } from "../../api/client";
import { Card, ErrorBanner } from "../../components/ui";
import { SectionHeader } from "./SectionHeader";

export function AboutSection() {
  const { t } = useTranslation();
  const { data: meta, error } = useQuery(metaQuery);

  return (
    <div className="space-y-6">
      <SectionHeader
        title={t("settings.sections.about")}
        description={t("settings.about.description")}
      />
      {error ? (
        <ErrorBanner message={error instanceof ApiError ? error.message : t("common.requestFailed")} />
      ) : meta ? (
        // The product name is a name, not copy: it stays untranslated.
        <Card title="Serialbox" description={t("layout.description")}>
          <dl>
            <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
              <dt className="text-sm text-muted">{t("settings.about.version")}</dt>
              <dd className="text-sm">
                <code className="rounded-sm bg-chip px-1.5 py-0.5 font-mono text-xs text-text">
                  {meta.version}
                </code>
              </dd>
            </div>
          </dl>
        </Card>
      ) : (
        <p className="text-sm text-muted">{t("common.loading")}</p>
      )}
    </div>
  );
}
