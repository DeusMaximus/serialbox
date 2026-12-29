import { useId, useRef, type KeyboardEvent, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";

/** Pieces the item pages, the tree and the forms share (#264). */

/** An asset tag: a bordered monospace label beside the record's name, drawn
 *  only when the record has one (`docs/design.md` → *Shape*). */
export function AssetTag({ tag }: { tag: string }) {
  return (
    <span
      className="inline-flex shrink-0 items-center rounded-sm border border-border-strong px-1.5 py-0.5 font-mono text-xs text-text"
      data-testid="asset-tag"
    >
      {tag}
    </span>
  );
}

/** Said after a write whose answer never came: the outcome is unknown, nothing
 *  is concluded and nothing is sent again. The record opens in a new tab, so
 *  what was entered stays where it is while the person looks (the owner's
 *  decision on #265). */
export function OutcomeUnknown({ message, to, linkText }: { message: string; to: string; linkText: string }) {
  return (
    <div role="alert" className="rounded-sm border border-warning px-3 py-2 text-sm text-text">
      {message}{" "}
      <Link to={to} target="_blank" rel="noopener" className="text-accent hover:underline">
        {linkText}
      </Link>
    </div>
  );
}

export interface TabSpec {
  id: string;
  label: string;
  count?: number | null;
}

/** Labelled tabs with their counts (principle 1: never icon-only). Arrow keys
 *  move between them, as a tab list's do. */
export function Tabs({
  tabs,
  current,
  onChange,
  children,
}: {
  tabs: readonly TabSpec[];
  current: string;
  onChange: (id: string) => void;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  const base = useId();
  const refs = useRef(new Map<string, HTMLButtonElement>());
  const onKey = (event: KeyboardEvent) => {
    const index = tabs.findIndex((tab) => tab.id === current);
    const step = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
    if (!step) return;
    event.preventDefault();
    const next = tabs[(index + step + tabs.length) % tabs.length];
    onChange(next.id);
    refs.current.get(next.id)?.focus();
  };
  return (
    <div className="space-y-4">
      <div role="tablist" className="flex gap-1 overflow-x-auto border-b border-border" onKeyDown={onKey}>
        {tabs.map((tab) => {
          const selected = tab.id === current;
          return (
            <button
              key={tab.id}
              ref={(element) => {
                if (element) refs.current.set(tab.id, element);
              }}
              type="button"
              role="tab"
              id={`${base}-${tab.id}`}
              aria-selected={selected}
              aria-controls={`${base}-panel`}
              tabIndex={selected ? 0 : -1}
              onClick={() => onChange(tab.id)}
              className={`shrink-0 border-b-2 px-3 py-2 text-sm font-medium whitespace-nowrap ${
                selected ? "border-text text-text" : "border-transparent text-muted hover:text-text"
              }`}
            >
              {tab.label}
              {tab.count !== undefined && <span className="sr-only">{t("common.dotSeparator")}</span>}
              {tab.count !== undefined && (
                <span className="ms-1.5 font-mono text-xs text-muted">
                  {tab.count === null ? t("devices.tabs.countUnknown") : tab.count}
                </span>
              )}
            </button>
          );
        })}
      </div>
      <div role="tabpanel" id={`${base}-panel`} aria-labelledby={`${base}-${current}`}>
        {children}
      </div>
    </div>
  );
}
