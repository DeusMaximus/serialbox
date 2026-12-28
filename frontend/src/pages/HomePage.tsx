import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";

import { PageTitle } from "../components/ui";
import { authSessionQuery } from "../api/client";
import { menuFor } from "../lib/menu";

/** The start page. What needs attention is M1d's (`docs/design.md` → *Home*);
 *  until then Home is a placeholder that says so and links to the lists there
 *  are, the same entries the menu holds. */
export function HomePage() {
  const { t } = useTranslation();
  const { data: session } = useQuery(authSessionQuery);
  return (
    <div className="space-y-6">
      <div>
        <PageTitle>{t("home.title")}</PageTitle>
        <p className="mt-1 text-sm text-muted">{t("home.placeholder")}</p>
      </div>
      {menuFor(session?.role ?? null).map((group) => (
        <section key={group.id} className="space-y-2">
          <h2 className="text-sm font-semibold text-text">{t(group.label)}</h2>
          <ul className="divide-y divide-rule overflow-hidden rounded-md border border-border bg-surface">
            {group.entries.map((entry) => (
              <li key={entry.to}>
                <Link to={entry.to} className="block px-3.5 py-3 hover:bg-chip focus-visible:bg-chip">
                  <span className="block text-sm font-medium text-text">{t(entry.label)}</span>
                  <span className="mt-0.5 block text-xs text-muted">{t(entry.summary)}</span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}
