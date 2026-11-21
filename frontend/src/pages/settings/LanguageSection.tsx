import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";

import { api, ApiError, settingsQuery } from "../../api/client";
import type { DateStyle, HourCycle, InstanceSettings } from "../../api/types";
import { DATE_STYLES, HOUR_CYCLES } from "../../api/types";
import { Button, Card, ErrorBanner, Field, Select } from "../../components/ui";
import { formatDateTimeWith, formatNumberWith } from "../../lib/format";
import { enabledLanguages, preferencesFor, resolveLanguage } from "../../lib/presentation";
import { SectionHeader } from "./SectionHeader";

/** The instance-wide language and formatting controls. Values are canonical
 *  identifiers (BCP 47 tags, Intl vocabulary) and travel untranslated; only
 *  their labels come from the catalogue. Validation is the server's, so the
 *  form stays a thin editor over PATCH /settings. */
export function LanguageSection() {
  const { t } = useTranslation();
  const { data: settings, error } = useQuery(settingsQuery);

  return (
    <div className="space-y-6">
      <SectionHeader
        title={t("settings.sections.language")}
        description={t("settings.language.description")}
      />
      {error ? (
        <ErrorBanner message={error instanceof ApiError ? error.message : t("common.requestFailed")} />
      ) : settings ? (
        <RegionCard settings={settings} />
      ) : (
        <p className="text-sm text-muted">{t("common.loading")}</p>
      )}
    </div>
  );
}

interface RegionForm {
  interface_language: string;
  date_style: DateStyle;
  hour_cycle: HourCycle;
}

/** Mounted only once settings exist: `useForm` snapshots `defaultValues` on
 *  first render, so the form must not mount before the row it hydrates from. */
function RegionCard({ settings }: { settings: InstanceSettings }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  const resolved = resolveLanguage(settings.interface_language);
  const languages = enabledLanguages();

  const {
    register,
    handleSubmit,
    reset,
    watch,
    formState: { isSubmitting, isDirty },
  } = useForm<RegionForm>({
    defaultValues: {
      interface_language: settings.interface_language,
      date_style: settings.date_style,
      hour_cycle: settings.hour_cycle,
    },
  });

  const draft = watch();

  const onSubmit = handleSubmit(async (values) => {
    setError(null);
    setSaved(false);
    try {
      const updated = await api.updateSettings(values);
      // Write-through: the Layout effect re-applies language, lang/dir and the
      // formatting preferences from this same cache entry, and every page that
      // formats re-renders through its presentation subscription.
      queryClient.setQueryData(settingsQuery.queryKey, updated);
      reset({
        interface_language: updated.interface_language,
        date_style: updated.date_style,
        hour_cycle: updated.hour_cycle,
      });
      setSaved(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("common.requestFailed"));
    }
  });

  // The draft, rendered through the same helpers every page uses, in this
  // browser's zone: what saving will make of a timestamp and a count.
  const previewPrefs = preferencesFor(draft);

  return (
    <Card
      title={t("settings.language.currentTitle")}
      description={t("settings.language.currentDescription")}
    >
      {/* The saved language isn't in this build (removed or disabled after it
          was set): the UI is on the en-AU fallback, visibly and recoverably;
          the selector below offers what this build can actually serve. */}
      {resolved.fallback && (
        <div role="alert" className="mb-3 rounded-sm border border-warning px-3 py-2 text-sm text-warning">
          {t("settings.language.fallbackWarning", { tag: settings.interface_language })}
        </div>
      )}
      <form onSubmit={onSubmit} className="space-y-3">
        <Field label={t("settings.language.interfaceLanguage")} required className="md:max-w-72">
          <Select {...register("interface_language")}>
            {resolved.fallback && (
              <option value={settings.interface_language}>
                {t("settings.language.unavailableOption", { tag: settings.interface_language })}
              </option>
            )}
            {languages.map((entry) => (
              <option key={entry.tag} value={entry.tag}>
                {entry.nativeName}
              </option>
            ))}
          </Select>
        </Field>
        <div className="flex flex-wrap gap-3">
          <Field label={t("settings.language.dateStyle")} required className="min-w-0 flex-[1_1_9rem] md:max-w-44">
            <Select {...register("date_style")}>
              {DATE_STYLES.map((style) => (
                <option key={style} value={style}>
                  {t(`dateStyle.${style}`)}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={t("settings.language.hourCycle")} required className="min-w-0 flex-[1_1_9rem] md:max-w-44">
            <Select {...register("hour_cycle")}>
              {HOUR_CYCLES.map((cycle) => (
                <option key={cycle} value={cycle}>
                  {t(`hourCycle.${cycle}`)}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        <p className="text-xs text-muted">{t("settings.language.timeZoneNote")}</p>
        <p data-testid="format-preview" className="text-xs text-muted">
          {t("settings.language.preview")}{" "}
          <span className="text-text">
            {formatDateTimeWith(previewPrefs, "2026-03-14T04:00:00+00:00")}
            {t("common.dotSeparator")}
            {formatNumberWith(previewPrefs.locale, 1234567)}
          </span>
        </p>
        <ErrorBanner message={error} />
        <div className="flex items-center gap-3">
          <Button type="submit" disabled={!isDirty} pending={isSubmitting}>
            {isSubmitting ? t("settings.language.saving") : t("common.save")}
          </Button>
          {/* isDirty gates the confirmation so editing again retires it. */}
          {saved && !isDirty && (
            <span role="status" className="text-sm text-success">
              {t("settings.language.saved")}
            </span>
          )}
        </div>
      </form>
    </Card>
  );
}
