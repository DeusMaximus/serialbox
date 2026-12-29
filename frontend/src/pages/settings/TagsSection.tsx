import { useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { itemKeys, tagSettings } from "../../api/client";
import type { TagSettings } from "../../api/types";
import { Button, Card, ErrorBanner, Field, Input } from "../../components/ui";
import {
  NO_TAG_DRAFT,
  nextTag,
  TAG_KINDS,
  tagDraftAnswered,
  tagDraftEdited,
  tagDraftRead,
  tagDraftRefused,
  tagDraftSent,
  tagSettingsShown,
  type TagDraft,
  type TagSettingsDraft,
} from "../../lib/items";
import { answerLost, itemRefusal, useTagSettings } from "../devices/data";
import { OutcomeUnknown } from "../devices/shared";
import { SectionHeader } from "./SectionHeader";

/** The tag settings (`docs/design.md` → *Asset tags*, #259's
 *  `/asset-tag-settings`): auto-increment, the prefix, the number's length and
 *  the next number, and which kinds of item use tags. Switching a kind on
 *  fills nothing in. A change is sent only for the controls edited. The section
 *  and category overrides are the categories' and sections' own, and have no
 *  screen yet. */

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
  // The draft, and each step it takes, is `TagDraft`'s (src/lib/items.ts):
  // each control whose entered value differs from what is saved. Every other
  // control shows the settings as last read, so a refetch is adopted.
  const [state, setState] = useState<TagDraft>(NO_TAG_DRAFT);
  const [read, setRead] = useState(saved);
  if (read !== saved) {
    // A refetch, or a save's answer put in the cache: the rule is applied once
    // per new read, while rendering, so no edit equal to it outlives it.
    setRead(saved);
    setState((current) => tagDraftRead(current, saved));
  }
  const draft: TagSettingsDraft = { ...tagSettingsShown(saved), ...state.edits };
  const unsaved = Object.keys(state.edits).length > 0;
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [unknown, setUnknown] = useState(false);
  const digits = Number(draft.asset_tag_digits);
  const next = Number(draft.asset_tag_next);
  const digitsBad = !/^\d+$/.test(draft.asset_tag_digits) || digits < 1 || digits > 12;
  const nextBad = !/^\d+$/.test(draft.asset_tag_next) || next < 1 || !Number.isSafeInteger(next);
  const update = (patch: Partial<TagSettingsDraft>) => {
    setState((current) => tagDraftEdited(current, saved, patch));
    setDone(false);
  };
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (pending || unknown || digitsBad || nextBad) return;
    const sent = tagDraftSent(state, saved);
    if (Object.keys(sent.body).length === 0) return;
    setState(sent.draft);
    setPending(true);
    setFailure(null);
    try {
      const result = await tagSettings.update(sent.body);
      queryClient.setQueryData(itemKeys.tagSettings(), result);
      // Only what was sent is settled; an edit made while it was on its way
      // stays, and the status then says so rather than "Saved.".
      setState((current) => tagDraftAnswered(current, result));
      setDone(true);
    } catch (error) {
      if (answerLost(error)) setUnknown(true);
      else {
        setState((current) => tagDraftRefused(current, saved));
        setFailure(itemRefusal(error));
      }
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
          {TAG_KINDS.map((kind) => (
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
        <p role="status" className={unsaved ? "text-sm text-text" : "text-sm text-success"}>
          {unsaved ? t("tagSettings.savedSince") : t("tagSettings.saved")}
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
