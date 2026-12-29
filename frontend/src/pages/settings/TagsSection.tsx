import { useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { itemKeys, tagSettings } from "../../api/client";
import type { TagSettings, TagSettingsEdit } from "../../api/types";
import { Button, Card, ErrorBanner, Field, Input } from "../../components/ui";
import { nextTag } from "../../lib/items";
import { answerLost, itemRefusal, useTagSettings } from "../devices/data";
import { OutcomeUnknown } from "../devices/shared";
import { SectionHeader } from "./SectionHeader";

/** The tag settings (`docs/design.md` → *Asset tags*, #259's
 *  `/asset-tag-settings`): auto-increment, the prefix, the number's length and
 *  the next number, and which kinds of item use tags. Switching a kind on
 *  fills nothing in. A change is sent only for what was changed. The section
 *  and category overrides are the categories' and sections' own, and have no
 *  screen yet. */

const KINDS = ["asset_tags_systems", "asset_tags_parts", "asset_tags_accessories", "asset_tags_expansions"] as const;

export function TagsSection() {
  const { t } = useTranslation();
  const settings = useTagSettings();
  return (
    <div className="space-y-5">
      <SectionHeader title={t("settings.sections.tags")} description={t("tagSettings.description")} />
      {settings.data ? (
        <TagsForm saved={settings.data} />
      ) : settings.error ? (
        <ErrorBanner message={itemRefusal(settings.error)} />
      ) : (
        <p className="text-sm text-muted">{t("common.loading")}</p>
      )}
    </div>
  );
}

function TagsForm({ saved }: { saved: TagSettings }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState({
    asset_tag_auto: saved.asset_tag_auto,
    asset_tag_prefix: saved.asset_tag_prefix,
    asset_tag_digits: String(saved.asset_tag_digits),
    asset_tag_next: String(saved.asset_tag_next),
    asset_tags_systems: saved.asset_tags_systems,
    asset_tags_parts: saved.asset_tags_parts,
    asset_tags_accessories: saved.asset_tags_accessories,
    asset_tags_expansions: saved.asset_tags_expansions,
  });
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [unknown, setUnknown] = useState(false);
  const digits = Number(draft.asset_tag_digits);
  const next = Number(draft.asset_tag_next);
  const digitsBad = !/^\d+$/.test(draft.asset_tag_digits) || digits < 1 || digits > 12;
  const nextBad = !/^\d+$/.test(draft.asset_tag_next) || next < 1 || !Number.isSafeInteger(next);
  const update = (patch: Partial<typeof draft>) => {
    setDraft((current) => ({ ...current, ...patch }));
    setDone(false);
  };
  const body = (): TagSettingsEdit => {
    const out: TagSettingsEdit = {};
    if (draft.asset_tag_auto !== saved.asset_tag_auto) out.asset_tag_auto = draft.asset_tag_auto;
    if (draft.asset_tag_prefix !== saved.asset_tag_prefix) out.asset_tag_prefix = draft.asset_tag_prefix;
    if (digits !== saved.asset_tag_digits) out.asset_tag_digits = digits;
    if (next !== saved.asset_tag_next) out.asset_tag_next = next;
    for (const kind of KINDS) if (draft[kind] !== saved[kind]) out[kind] = draft[kind];
    return out;
  };
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (pending || unknown || digitsBad || nextBad) return;
    const changes = body();
    if (Object.keys(changes).length === 0) return;
    setPending(true);
    setFailure(null);
    try {
      const result = await tagSettings.update(changes);
      queryClient.setQueryData(itemKeys.tagSettings(), result);
      setDone(true);
    } catch (error) {
      if (answerLost(error)) setUnknown(true);
      else setFailure(itemRefusal(error));
    } finally {
      setPending(false);
    }
  };
  return (
    <form onSubmit={(event) => void submit(event)} className="space-y-5" noValidate data-testid="tag-settings">
      <Card title={t("tagSettings.numberingTitle")} description={t("tagSettings.numberingDescription")}>
        <div className="space-y-4">
          <label className="flex items-center gap-2 text-sm text-text">
            <input
              type="checkbox"
              className="size-4"
              checked={draft.asset_tag_auto}
              onChange={(event) => update({ asset_tag_auto: event.target.checked })}
            />
            {t("tagSettings.auto")}
          </label>
          <div className="flex flex-wrap gap-3">
            <Field label={t("tagSettings.prefix")} className="min-w-0 flex-[1_1_10rem]">
              <Input
                value={draft.asset_tag_prefix}
                autoComplete="off"
                spellCheck={false}
                className="font-mono"
                onChange={(event) => update({ asset_tag_prefix: event.target.value })}
              />
            </Field>
            <Field
              label={t("tagSettings.digits")}
              error={digitsBad ? t("tagSettings.digitsRule") : undefined}
              className="min-w-0 flex-[1_1_8rem]"
            >
              <Input
                type="number"
                min={1}
                max={12}
                inputMode="numeric"
                value={draft.asset_tag_digits}
                onChange={(event) => update({ asset_tag_digits: event.target.value })}
              />
            </Field>
            <Field
              label={t("tagSettings.next")}
              error={nextBad ? t("tagSettings.nextRule") : undefined}
              className="min-w-0 flex-[1_1_10rem]"
            >
              <Input
                type="number"
                min={1}
                inputMode="numeric"
                value={draft.asset_tag_next}
                onChange={(event) => update({ asset_tag_next: event.target.value })}
              />
            </Field>
          </div>
          {!digitsBad && !nextBad && (
            <p className="text-sm text-muted">
              {t("tagSettings.preview")}{" "}
              <span className="font-mono text-text" data-testid="next-tag">
                {nextTag({ asset_tag_prefix: draft.asset_tag_prefix, asset_tag_digits: digits, asset_tag_next: next })}
              </span>
            </p>
          )}
        </div>
      </Card>
      <Card title={t("tagSettings.kindsTitle")} description={t("tagSettings.kindsDescription")}>
        <div className="space-y-2">
          {KINDS.map((kind) => (
            <label key={kind} className="flex items-center gap-2 text-sm text-text">
              <input
                type="checkbox"
                className="size-4"
                checked={draft[kind]}
                onChange={(event) => update({ [kind]: event.target.checked })}
              />
              {t(`tagSettings.kinds.${kind}`)}
            </label>
          ))}
        </div>
      </Card>
      {unknown && <OutcomeUnknown message={t("tagSettings.uncertain")} to="/settings/tags" linkText={t("devices.openNewTab")} />}
      <ErrorBanner message={failure} />
      {done && (
        <p role="status" className="text-sm text-success">
          {t("tagSettings.saved")}
        </p>
      )}
      {!unknown && (
        <Button type="submit" pending={pending}>
          {pending ? t("records.saving") : t("common.save")}
        </Button>
      )}
    </form>
  );
}
