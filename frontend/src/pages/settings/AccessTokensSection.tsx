import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";

import { api, ApiError, tokensQuery } from "../../api/client";
import type { AccessToken, AccessTokenMinted, TokenScope } from "../../api/types";
import { Button, Card, EmptyState, ErrorBanner, Field, Input, Select } from "../../components/ui";
import i18n from "../../i18n";
import { formatDateTime } from "../../lib/format";
import { counted } from "../../lib/labels";
import { usePresentationVersion } from "../../lib/presentation";
import { judgeTokenName, MAX_TOKEN_NAME_LENGTH } from "../../lib/tokenName";
import { SectionHeader } from "./SectionHeader";

/** Settings → Access tokens: mint, list and revoke the signed-in principal's
 *  personal access tokens. The secret is shown exactly once, in the mint
 *  response, and never again; the list carries the public prefix so a row can
 *  be matched to whichever client holds it. */
export function AccessTokensSection() {
  // Re-render when the instance's presentation settings arrive or change: the
  // list's dates and the expiry choices read them per call, and a Settings
  // section is behind an Outlet that a re-render above it cannot reach.
  usePresentationVersion();
  const { t } = useTranslation();
  const [minted, setMinted] = useState<AccessTokenMinted | null>(null);

  return (
    <div className="space-y-6">
      <SectionHeader
        title={t("settings.sections.tokens")}
        description={t("settings.tokens.description")}
      />
      {minted ? (
        <MintedCard minted={minted} onDone={() => setMinted(null)} />
      ) : (
        <CreateCard onMinted={setMinted} />
      )}
      <TokenList />
    </div>
  );
}

type Access = "read" | "write";

/** What the form's choices mint. `read` is always granted; `admin` is never
 *  offered (the server refuses it). */
function scopesFor(access: Access, sensitive: boolean): TokenScope[] {
  const scopes: TokenScope[] = access === "write" ? ["read", "write"] : ["read"];
  return sensitive ? [...scopes, "sensitive"] : scopes;
}

/** Expiry choices, in days; "" is never. The instant is computed at submit
 *  time so the server receives an offset-bearing ISO 8601 value. */
const EXPIRY_DAYS = [30, 90, 365] as const;

function CreateCard({ onMinted }: { onMinted: (minted: AccessTokenMinted) => void }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<{ name: string; access: Access; sensitive: boolean; expiry: string }>({
    defaultValues: { name: "", access: "read", sensitive: false, expiry: "" },
  });

  const onSubmit = handleSubmit(async (values) => {
    setError(null);
    try {
      const days = values.expiry ? Number(values.expiry) : null;
      // The name the check judged, as the service will store it. The check
      // passed, so `stored` is set; the raw value is only a type-level fallback.
      const minted = await api.createToken({
        name: judgeTokenName(values.name).stored ?? values.name,
        scopes: scopesFor(values.access, values.sensitive),
        ...(days ? { expires_at: new Date(Date.now() + days * 86_400_000).toISOString() } : {}),
      });
      await queryClient.invalidateQueries({ queryKey: tokensQuery.queryKey });
      reset();
      onMinted(minted);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("common.requestFailed"));
    }
  });

  return (
    <Card title={t("settings.tokens.createTitle")} description={t("settings.tokens.createDescription")}>
      <form onSubmit={onSubmit} className="space-y-3">
        <Field label={t("settings.tokens.nameLabel")} required error={errors.name?.message}>
          <Input
            // No `maxLength`: it would cut a pasted name at 100 UTF-16 units
            // before the trim, and the limit is 100 characters of the trimmed name.
            placeholder={t("settings.tokens.namePlaceholder")}
            autoComplete="off"
            {...register("name", {
              required: t("validation.nameRequired"),
              validate: (value) => {
                const { code } = judgeTokenName(value);
                if (code === "name.blank") return t("validation.nameRequired");
                if (code === "value.out_of_range") {
                  return t("validation.nameTooLong", { max: MAX_TOKEN_NAME_LENGTH });
                }
                return true;
              },
            })}
          />
        </Field>
        <Field label={t("settings.tokens.scopeLabel")} required>
          <Select {...register("access")}>
            <option value="read">{t("settings.tokens.scopeRead")}</option>
            <option value="write">{t("settings.tokens.scopeWrite")}</option>
          </Select>
        </Field>
        <label className="flex items-start gap-2 text-sm text-text">
          <input type="checkbox" className="mt-0.5 size-4 shrink-0" {...register("sensitive")} />
          <span>
            {t("settings.tokens.sensitiveLabel")}
            <span className="block text-xs text-muted">{t("settings.tokens.sensitiveHint")}</span>
          </span>
        </label>
        <p className="text-xs text-muted">{t("settings.tokens.scopeNote")}</p>
        <Field label={t("settings.tokens.expiryLabel")} className="md:max-w-48">
          <Select {...register("expiry")}>
            <option value="">{t("settings.tokens.expiryNever")}</option>
            {EXPIRY_DAYS.map((days) => (
              <option key={days} value={String(days)}>
                {t("settings.tokens.expiryDays", counted({}, days))}
              </option>
            ))}
          </Select>
        </Field>
        <ErrorBanner message={error} />
        <Button type="submit" pending={isSubmitting}>
          {isSubmitting ? t("settings.tokens.creating") : t("settings.tokens.createButton")}
        </Button>
      </form>
    </Card>
  );
}

/** The one-time secret, as an inline panel in the form's place. */
function MintedCard({ minted, onDone }: { minted: AccessTokenMinted; onDone: () => void }) {
  const { t } = useTranslation();
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(minted.token);
      setCopied(true);
    } catch {
      // No clipboard (insecure context, permissions): the token is selectable
      // below, so the fallback is a manual copy.
      setCopied(false);
    }
  }

  return (
    <Card title={t("settings.tokens.mintedTitle")} description={t("settings.tokens.mintedDescription")}>
      <div className="space-y-3">
        <p className="text-sm text-text wrap-anywhere">{minted.name}</p>
        <div className="flex flex-wrap items-start gap-2">
          <code
            data-testid="minted-token"
            className="min-w-0 flex-[1_1_12rem] select-all break-all rounded-sm border border-border bg-surface-alt px-2.5 py-1.5 font-mono text-sm"
          >
            {minted.token}
          </code>
          <Button type="button" variant="secondary" onClick={copy}>
            {copied ? t("settings.tokens.copied") : t("settings.tokens.copy")}
          </Button>
        </div>
        <p className="text-xs text-muted">{t("settings.tokens.usageHint")}</p>
        <Button type="button" autoFocus onClick={onDone}>
          {t("settings.tokens.done")}
        </Button>
      </div>
    </Card>
  );
}

function TokenList() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { data: tokens, error } = useQuery(tokensQuery);
  const [actionError, setActionError] = useState<string | null>(null);
  const revoke = useMutation({
    mutationFn: (token: AccessToken) => api.revokeToken(token.id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: tokensQuery.queryKey }),
    onError: (err) => setActionError(err instanceof ApiError ? err.message : t("common.requestFailed")),
  });

  function onRevoke(token: AccessToken) {
    setActionError(null);
    if (!window.confirm(t("settings.tokens.confirmRevoke", { name: token.name }))) return;
    revoke.mutate(token);
  }

  const loadError = error ? (error instanceof ApiError ? error.message : t("common.requestFailed")) : null;

  return (
    <Card title={t("settings.tokens.listTitle")} description={t("settings.tokens.listDescription")}>
      <div className="space-y-3">
        <ErrorBanner message={actionError ?? loadError} />
        {tokens === undefined ? (
          loadError ? null : <p className="text-sm text-muted">{t("common.loading")}</p>
        ) : tokens.length === 0 ? (
          <EmptyState>{t("settings.tokens.empty")}</EmptyState>
        ) : (
          <ul className="divide-y divide-rule rounded-md border border-border">
            {tokens.map((token) => (
              <TokenRow
                key={token.id}
                token={token}
                busy={revoke.isPending && revoke.variables?.id === token.id}
                onRevoke={() => onRevoke(token)}
              />
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}

function tokenState(token: AccessToken) {
  const revoked = token.revoked_at !== null;
  const expired =
    !revoked && token.expires_at !== null && new Date(token.expires_at).getTime() <= Date.now();
  return { revoked, expired, inactive: revoked || expired };
}

/** What a token's scopes grant, in words. `i18n.t`, not a `t` parameter:
 *  typing a parameter as `useTranslation`'s `t` instantiates the whole
 *  catalogue's key type, which outgrew TypeScript's depth limit (#264). */
function accessLabel(scopes: TokenScope[]): string {
  const t = i18n.t;
  const level = scopes.includes("write") ? t("settings.tokens.accessWrite") : t("settings.tokens.accessRead");
  return scopes.includes("sensitive")
    ? `${level}${t("common.dotSeparator")}${t("settings.tokens.accessSensitive")}`
    : level;
}

/** One token: its name, its public prefix and grant, its dates, and Revoke.
 *  The facts keep 10rem beside Revoke, and Revoke takes the next line when
 *  they cannot. */
function TokenRow({
  token,
  busy,
  onRevoke,
}: {
  token: AccessToken;
  busy: boolean;
  onRevoke: () => void;
}) {
  const { t } = useTranslation();
  const { revoked, expired, inactive } = tokenState(token);
  const fact = (label: string, value: string) => t("common.labelled", { label, value });
  return (
    <li
      data-testid="token-row"
      className={`flex flex-wrap items-start gap-x-3 gap-y-2 px-3.5 py-3 ${inactive ? "text-faint" : ""}`}
    >
      <div className={`min-w-0 flex-[1_1_10rem] space-y-1 text-xs ${inactive ? "" : "text-muted"}`}>
        <div className={`text-sm font-medium wrap-anywhere ${inactive ? "" : "text-text"}`}>
          {token.name}
        </div>
        <div>
          <span className="font-mono">ptk_{token.token_prefix}_…</span>
          {t("common.dotSeparator")}
          {accessLabel(token.scopes)}
        </div>
        <div>{fact(t("settings.tokens.colCreated"), formatDateTime(token.created_at))}</div>
        <div>
          {fact(
            t("settings.tokens.colLastUsed"),
            token.last_used_at ? formatDateTime(token.last_used_at) : t("settings.tokens.neverUsed"),
          )}
        </div>
        <div>
          {fact(
            t("settings.tokens.colExpires"),
            expired
              ? t("settings.tokens.expired")
              : token.expires_at
                ? formatDateTime(token.expires_at)
                : t("settings.tokens.noExpiry"),
          )}
        </div>
        {revoked && (
          <div>{t("settings.tokens.revoked", { when: formatDateTime(token.revoked_at as string) })}</div>
        )}
      </div>
      {!revoked && (
        <Button type="button" variant="danger" className="shrink-0" pending={busy} onClick={onRevoke}>
          {busy ? t("settings.tokens.revoking") : t("settings.tokens.revoke")}
        </Button>
      )}
    </li>
  );
}
