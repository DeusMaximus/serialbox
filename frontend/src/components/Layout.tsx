import { useQuery } from "@tanstack/react-query";
import { useEffect, useId } from "react";
import { useTranslation } from "react-i18next";
import { NavLink, Outlet } from "react-router-dom";

import { authSessionQuery, settingsQuery } from "../api/client";
import { applyInstanceSettings } from "../lib/presentation";
import { useSignOut } from "../lib/signOut";
import { ThemeSwitch } from "./ThemeSwitch";
import { ErrorBanner } from "./ui";

/** The starter's neutral shell: one top bar and the page under it. Serialbox's
 *  real layout belongs to a later design milestone; this one only has to work
 *  from 320 px up with no sideways page scroll, which plain wrapping gives it.
 *
 *  No `end` on the root link: React Router's match rule treats `/` as a whole
 *  segment, so Home reads as current only at `/`. */
const NAV = [
  { to: "/", label: "nav.home" },
  { to: "/settings", label: "nav.settings" },
] as const;

function navLinkClass({ isActive }: { isActive: boolean }): string {
  return `rounded-sm px-2.5 py-1.5 text-sm font-medium ${
    isActive ? "bg-chip text-text" : "text-muted hover:bg-chip hover:text-text"
  }`;
}

export function Layout() {
  // The one place the persisted settings row becomes this browser's
  // presentation: language, document lang/dir, and the formatting preferences
  // the date and number helpers read. A save (which writes through
  // settingsQuery's cache) re-runs it. The apply notifies
  // `usePresentationVersion` subscribers itself: the render that delivers the
  // settings data happens before this effect applies them, and a re-render
  // scheduled here cannot reach the pages behind Outlet.
  const { data: settings } = useQuery(settingsQuery);
  useEffect(() => {
    if (settings) applyInstanceSettings(settings);
  }, [settings]);

  return (
    <div className="min-h-dvh">
      <TopBar />
      <main className="mx-auto max-w-5xl px-4 py-6 break-words">
        <Outlet />
      </main>
    </div>
  );
}

function TopBar() {
  const { t } = useTranslation();
  const { data: session } = useQuery(authSessionQuery);
  const { signOut, pending, message } = useSignOut();
  const failure = useId();
  // Who is signed in: the provider's display name where there is one, else the
  // sign-in name.
  const identity = session?.display_name ?? session?.login_name ?? null;
  return (
    <header className="border-b border-border bg-surface">
      <div className="mx-auto flex max-w-5xl flex-wrap items-center gap-x-4 gap-y-2 px-4 py-2">
        {/* A name, not copy: it stays untranslated. Not a heading: each page
            has its own h1. */}
        <span className="text-base font-semibold text-text" translate="no">
          Serialbox
        </span>
        <nav aria-label={t("nav.main")} className="flex flex-wrap gap-1">
          {NAV.map((item) => (
            <NavLink key={item.to} to={item.to} className={navLinkClass}>
              {t(item.label)}
            </NavLink>
          ))}
        </nav>
        <div className="ms-auto flex min-w-0 flex-wrap items-center justify-end gap-2">
          {identity && (
            <span
              data-testid="identity"
              title={identity}
              className="max-w-40 min-w-0 truncate text-sm text-muted"
            >
              {identity}
            </span>
          )}
          <ThemeSwitch />
          <button
            type="button"
            onClick={() => void signOut()}
            aria-disabled={pending || undefined}
            aria-describedby={message ? failure : undefined}
            className="rounded-sm px-2.5 py-1.5 text-sm font-medium text-muted hover:bg-chip hover:text-text aria-disabled:cursor-not-allowed"
          >
            {t("auth.signOut")}
          </button>
        </div>
      </div>
      {message && (
        <div className="mx-auto max-w-5xl px-4 pb-2">
          <ErrorBanner id={failure} message={message} />
        </div>
      )}
    </header>
  );
}
