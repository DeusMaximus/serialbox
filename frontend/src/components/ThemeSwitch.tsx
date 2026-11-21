import { Monitor, Moon, Sun, type LucideIcon } from "lucide-react";
import { useTranslation } from "react-i18next";

import { THEME_PREFERENCES, useTheme, type ThemePreference } from "../lib/theme";

const THEME_ICONS: Record<ThemePreference, LucideIcon> = {
  light: Sun,
  dark: Moon,
  system: Monitor,
};

/** Light / dark / follow the device, one segmented control of icons. A radio
 *  group: one of three is always chosen, and arrow keys are how a keyboard
 *  moves between them. Each segment is named for assistive tech and the
 *  tooltip. */
export function ThemeSwitch() {
  const { t } = useTranslation();
  const [preference, setPreference] = useTheme();
  return (
    <div
      role="radiogroup"
      aria-label={t("theme.label")}
      className="flex gap-0.5 rounded-sm border border-border bg-surface p-0.5"
      onKeyDown={(event) => {
        const forward = event.key === "ArrowRight" || event.key === "ArrowDown";
        const back = event.key === "ArrowLeft" || event.key === "ArrowUp";
        const edge =
          event.key === "Home" ? 0 : event.key === "End" ? THEME_PREFERENCES.length - 1 : null;
        if (!forward && !back && edge === null) return;
        event.preventDefault();
        // From the focused radio, not the stored preference: another tab can
        // change the preference under a focus that stayed put (the storage
        // handler never moves focus), and the radio pattern moves from where
        // the keyboard is.
        const focused = (event.target as HTMLElement).closest<HTMLElement>("[data-theme-option]")
          ?.dataset.themeOption as ThemePreference | undefined;
        const from = focused ? THEME_PREFERENCES.indexOf(focused) : -1;
        const start = from === -1 ? THEME_PREFERENCES.indexOf(preference) : from;
        const count = THEME_PREFERENCES.length;
        const next =
          edge !== null
            ? THEME_PREFERENCES[edge]
            : THEME_PREFERENCES[(start + (forward ? 1 : -1) + count) % count];
        setPreference(next);
        (event.currentTarget.querySelector(`[data-theme-option="${next}"]`) as HTMLElement | null)?.focus();
      }}
    >
      {THEME_PREFERENCES.map((option) => {
        const Icon = THEME_ICONS[option];
        const checked = option === preference;
        return (
          <button
            key={option}
            type="button"
            role="radio"
            aria-checked={checked}
            aria-label={t(`theme.${option}`)}
            title={t(`theme.${option}`)}
            data-theme-option={option}
            tabIndex={checked ? 0 : -1}
            onClick={() => setPreference(option)}
            className={`flex size-8 items-center justify-center rounded-sm ${
              checked ? "bg-chip text-text" : "text-muted hover:text-text"
            }`}
          >
            <Icon size={16} aria-hidden />
          </button>
        );
      })}
    </div>
  );
}
