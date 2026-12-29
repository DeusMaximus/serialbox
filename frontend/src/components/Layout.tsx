import { useQuery } from "@tanstack/react-query";
import { ChevronDown, Menu, Search, X } from "lucide-react";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link, NavLink, Outlet, useLocation, useNavigate, useSearchParams } from "react-router-dom";

import { authSessionQuery, itemKeys, items, settingsQuery } from "../api/client";
import { formatNumber } from "../lib/format";
import { menuEntries } from "../lib/items";
import { menuFor, useCollapsedGroup, type MenuEntry, type MenuGroup } from "../lib/menu";
import { applyInstanceSettings } from "../lib/presentation";
import { useSignOut } from "../lib/signOut";
import { ThemeSwitch } from "./ThemeSwitch";
import { ErrorBanner } from "./ui";

/** The shell (`docs/design.md` → *Shell and navigation*): a left menu with the
 *  wordmark at the top, Home, the groups, and Settings, the theme switch and
 *  the signed-in user at the bottom. From 768 px up the menu is a column beside
 *  the page. Below that it is one bar across the top, with a button that opens
 *  the same menu over the page's top, so a phone gets every entry and no
 *  sideways scroll. One menu in the document either way, never two copies.
 *
 *  Search sits at the top of every page (#264): a name, a tag or a serial,
 *  answered on the search page by the server's literal match. */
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

  const { t } = useTranslation();
  const { data: session } = useQuery(authSessionQuery);
  const menuId = useId();
  const [open, setOpen] = useState(false);
  const location = useLocation();
  const menuButton = useRef<HTMLButtonElement>(null);
  // A phone's menu closes once it has taken you somewhere.
  useEffect(() => setOpen(false), [location.pathname]);

  return (
    <div className="min-h-dvh md:flex">
      <div className="flex items-center justify-between gap-3 border-b border-border bg-surface px-4 py-2 md:hidden">
        <Wordmark />
        <button
          ref={menuButton}
          type="button"
          aria-expanded={open}
          aria-controls={menuId}
          onClick={() => setOpen((value) => !value)}
          onKeyDown={(event) => {
            if (event.key === "Escape") setOpen(false);
          }}
          className="inline-flex items-center gap-1.5 rounded-sm px-2.5 py-1.5 text-sm font-medium text-text hover:bg-chip"
        >
          {open ? <X aria-hidden className="size-4" /> : <Menu aria-hidden className="size-4" />}
          {t("nav.menu")}
        </button>
      </div>
      <aside
        id={menuId}
        onKeyDown={(event) => {
          // Escape closes a phone's menu and hands focus back to the button that
          // opened it: what had focus is now hidden. At a desktop's width the
          // menu stays and the button is hidden, so focus stays where it is.
          if (event.key === "Escape") {
            setOpen(false);
            menuButton.current?.focus();
          }
        }}
        className={`${open ? "flex" : "hidden"} flex-col gap-4 border-b border-border bg-surface px-3 py-4 md:sticky md:top-0 md:flex md:h-dvh md:w-60 md:shrink-0 md:overflow-y-auto md:border-e md:border-b-0`}
      >
        <div className="hidden px-2 md:block">
          <Wordmark />
        </div>
        <nav aria-label={t("nav.main")} className="space-y-4">
          <ul className="space-y-0.5">
            <li>
              {/* No `end`: React Router treats `/` as a whole segment, so Home
                  reads as current only at `/`. */}
              <NavLink to="/" className={entryClass}>
                {t("nav.home")}
              </NavLink>
            </li>
          </ul>
          {menuFor(session?.role ?? null).map((group) => (
            <MenuGroupSection key={group.id} group={group} />
          ))}
        </nav>
        <Footer />
      </aside>
      <main className="min-w-0 flex-1 px-4 py-6 break-words md:px-8">
        <div className="mx-auto max-w-5xl space-y-6">
          <SearchBox />
          <Outlet />
        </div>
      </main>
    </div>
  );
}

function entryClass({ isActive }: { isActive: boolean }): string {
  return `block rounded-sm px-2 py-1.5 text-sm font-medium ${
    isActive ? "bg-chip text-text" : "text-muted hover:bg-chip hover:text-text"
  }`;
}

/** **serial**box. A name, not copy: it stays untranslated. Not a heading: each
 *  page has its own h1. */
function Wordmark() {
  return (
    <Link to="/" className="text-base text-text" translate="no">
      <span className="font-semibold">serial</span>box
    </Link>
  );
}

/** One group: its name is the button that collapses it, and the choice is
 *  remembered in this browser. */
function MenuGroupSection({ group }: { group: MenuGroup }) {
  const { t } = useTranslation();
  const listId = useId();
  const [collapsed, toggle] = useCollapsedGroup(group.id);
  return (
    <div>
      <button
        type="button"
        aria-expanded={!collapsed}
        aria-controls={listId}
        onClick={toggle}
        className="flex w-full items-center justify-between rounded-sm px-2 py-1 text-xs font-semibold text-muted hover:bg-chip hover:text-text"
      >
        {t(group.label)}
        <ChevronDown
          aria-hidden
          className={`size-3.5 transition-transform ${collapsed ? "-rotate-90" : ""}`}
        />
      </button>
      <div id={listId} hidden={collapsed}>
        {group.id === "devices" ? (
          <DeviceEntries entries={group.entries} />
        ) : (
          <ul className="mt-0.5 space-y-0.5">
            {group.entries.map((entry) => (
              <li key={entry.to}>
                <NavLink to={entry.to} className={entryClass}>
                  {t(entry.label)}
                </NavLink>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

/** The Devices entries with their counts (#262's `GET /item-counts`). An entry
 *  that would list nothing is left out, except the three every inventory uses,
 *  and the group ends with a link that reveals the hidden ones in a muted style
 *  (`docs/design.md` → *Empty entries*). Archived items are not counted, so an
 *  entry holding only archived items is empty. Until the counts are read every
 *  entry shows: an unknown count is not zero. */
function DeviceEntries({ entries }: { entries: readonly MenuEntry[] }) {
  const { t } = useTranslation();
  const location = useLocation();
  const [reveal, setReveal] = useState(false);
  const { data: counts } = useQuery({ queryKey: itemKeys.counts(), queryFn: items.counts });
  const { hidden } = menuEntries(counts, location.pathname);
  const hiddenPaths = new Set(hidden.map((entry) => entry.to));
  const shown = entries.filter((entry) => reveal || !hiddenPaths.has(entry.to));
  return (
    <ul className="mt-0.5 space-y-0.5" data-testid="devices-menu">
      {shown.map((entry) => {
        const count = counts && entry.entry ? counts[entry.entry] : undefined;
        const muted = hiddenPaths.has(entry.to);
        return (
          <li key={entry.to}>
            <NavLink
              to={entry.to}
              className={(state) => `${entryClass(state)} flex items-center justify-between gap-2 ${muted ? "opacity-70" : ""}`}
            >
              <span>
                {t(entry.label)}
                {muted && <span className="sr-only"> {t("devices.menu.emptyEntry")}</span>}
              </span>
              {count !== undefined && (
                <span className="font-mono text-xs text-muted" aria-label={t("devices.menu.count", { count })}>
                  {formatNumber(count)}
                </span>
              )}
            </NavLink>
          </li>
        );
      })}
      {hidden.length > 0 && (
        <li>
          <button
            type="button"
            aria-expanded={reveal}
            onClick={() => setReveal((value) => !value)}
            className="w-full rounded-sm px-2 py-1 text-start text-xs text-muted hover:bg-chip hover:text-text"
          >
            {reveal ? t("devices.menu.hideEmpty") : t("devices.menu.showEmpty", { count: hidden.length })}
          </button>
        </li>
      )}
    </ul>
  );
}

/** Search at the top of every page: a name, a tag or a serial. It goes to the
 *  search page, which asks the server; nothing is matched in the browser. */
function SearchBox() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const location = useLocation();
  const [params] = useSearchParams();
  const onSearch = location.pathname === "/search";
  const [text, setText] = useState(onSearch ? (params.get("q") ?? "") : "");
  const inputId = useId();
  useEffect(() => {
    if (onSearch) setText(params.get("q") ?? "");
  }, [onSearch, params]);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const next = new URLSearchParams(onSearch ? params : undefined);
    next.set("q", text);
    void navigate(`/search?${next.toString()}`);
  };
  return (
    <form role="search" onSubmit={submit} className="flex max-w-xl items-center gap-2">
      <label htmlFor={inputId} className="sr-only">
        {t("devices.search.label")}
      </label>
      <div className="relative min-w-0 flex-1">
        <Search aria-hidden className="pointer-events-none absolute start-2.5 top-1/2 size-4 -translate-y-1/2 text-muted" />
        <input
          id={inputId}
          type="search"
          value={text}
          autoComplete="off"
          spellCheck={false}
          placeholder={t("devices.search.placeholder")}
          onChange={(event) => setText(event.target.value)}
          className="w-full rounded-sm border border-border-strong bg-surface py-1.5 ps-8 pe-2.5 text-sm text-text placeholder:text-muted focus:border-accent focus:ring-1 focus:ring-accent focus:outline-none max-md:text-base"
        />
      </div>
      <button
        type="submit"
        className="shrink-0 rounded-sm border border-border-strong px-3 py-1.5 text-sm font-medium text-text hover:bg-chip"
      >
        {t("devices.search.submit")}
      </button>
    </form>
  );
}

/** Settings, the theme switch, and who is signed in, with Sign out. */
function Footer() {
  const { t } = useTranslation();
  const { data: session } = useQuery(authSessionQuery);
  const { signOut, pending, message } = useSignOut();
  const failure = useId();
  // Who is signed in: the provider's display name where there is one, else the
  // sign-in name.
  const identity = session?.display_name ?? session?.login_name ?? null;
  return (
    <div className="space-y-3 border-t border-rule pt-3 md:mt-auto">
      <NavLink to="/settings" className={entryClass}>
        {t("nav.settings")}
      </NavLink>
      <div className="flex px-2">
        <ThemeSwitch />
      </div>
      <div className="flex min-w-0 items-center justify-between gap-2 px-2">
        {identity && (
          <span
            data-testid="identity"
            title={identity}
            className="min-w-0 truncate text-sm text-muted"
          >
            {identity}
          </span>
        )}
        <button
          type="button"
          onClick={() => void signOut()}
          aria-disabled={pending || undefined}
          aria-describedby={message ? failure : undefined}
          className="ms-auto shrink-0 rounded-sm px-2 py-1 text-sm font-medium text-muted hover:bg-chip hover:text-text aria-disabled:cursor-not-allowed"
        >
          {t("auth.signOut")}
        </button>
      </div>
      {message && <ErrorBanner id={failure} message={message} />}
    </div>
  );
}
