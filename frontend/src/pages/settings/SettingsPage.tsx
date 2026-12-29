import { useTranslation } from "react-i18next";
import { NavLink, Outlet } from "react-router-dom";

import { PageTitle } from "../../components/ui";

/** Section slugs are route segments (App.tsx nests them under /settings) and
 *  stay canonical and untranslated; only the labels go through the catalogue. */
const SECTIONS = [
  { to: "language", label: "settings.sections.language" },
  { to: "tags", label: "settings.sections.tags" },
  { to: "tokens", label: "settings.sections.tokens" },
  { to: "about", label: "settings.sections.about" },
] as const;

function sectionLinkClass({ isActive }: { isActive: boolean }): string {
  return `rounded-sm px-2.5 py-1.5 text-sm font-medium ${
    isActive ? "bg-chip text-text" : "text-muted hover:bg-chip hover:text-text"
  }`;
}

/** Settings: the section links, and the open section. A column of links beside
 *  the section from 768 px up; a wrapping row of them above it below that.
 *  `/settings` itself opens the first section. */
export function SettingsPage() {
  const { t } = useTranslation();
  return (
    <div className="space-y-6">
      <div>
        <PageTitle>{t("settings.title")}</PageTitle>
        <p className="mt-1 text-sm text-muted">{t("settings.subtitle")}</p>
      </div>
      <div className="flex flex-col gap-6 md:flex-row md:gap-8">
        <nav
          aria-label={t("settings.title")}
          className="flex flex-wrap gap-1 md:w-44 md:shrink-0 md:flex-col md:self-start"
        >
          {SECTIONS.map((section) => (
            <NavLink key={section.to} to={section.to} className={sectionLinkClass}>
              {t(section.label)}
            </NavLink>
          ))}
        </nav>
        <div className="min-w-0 flex-1">
          <Outlet />
        </div>
      </div>
    </div>
  );
}
