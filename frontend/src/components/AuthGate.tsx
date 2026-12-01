import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";

import { ApiError, api, authSessionQuery, setCsrfToken } from "../api/client";
import { providerName } from "../lib/labels";
import { canonicalLoginName, submittedLoginName } from "../lib/loginName";
import { MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH, passwordRefusal } from "../lib/password";
import { Button, Card, ErrorBanner, Field, Input } from "./ui";

/** The authentication boundary. Every render of the app passes through here:
 *  an unclaimed instance shows the setup screen, an anonymous browser the
 *  sign-in screen, and only a signed-in principal reaches the app. It keeps
 *  `setCsrfToken` in step with the session so cookie-borne writes carry the
 *  token, and clears the React Query cache on sign-in so nothing from before
 *  it is shown. */
export function AuthGate({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { data: session, isPending, refetch } = useQuery(authSessionQuery);

  useEffect(() => {
    setCsrfToken(session?.csrf_token ?? null);
  }, [session?.csrf_token]);

  const onAuthed = async () => {
    // A fresh identity: drop every cached query so nothing from before the
    // sign-in is shown, then re-read the session.
    queryClient.clear();
    await refetch();
  };

  if (isPending) {
    return <Centered>{t("auth.checking")}</Centered>;
  }
  if (session?.auth_mode === "oidc") {
    // OIDC mode: no password anywhere. `unclaimed` is also an administrator
    // with no provider binding yet, which the same screen handles: the setup
    // token plus a sign-in at the provider binds whoever completes it.
    if (session.state === "unclaimed") {
      return <OidcSetupScreen issuer={session.oidc_issuer} />;
    }
    if (session.state !== "signed_in") {
      return <OidcLoginScreen issuer={session.oidc_issuer} />;
    }
    return <>{children}</>;
  }
  if (session?.state === "unclaimed") {
    return <SetupScreen onDone={onAuthed} />;
  }
  if (session?.state !== "signed_in") {
    return <LoginScreen onDone={onAuthed} />;
  }
  return <>{children}</>;
}

/** The `auth_error` code the OIDC callback sends the browser back with, read
 *  once from the query string and then removed from the address bar so a
 *  reload does not show it again. */
function useOidcCallbackError(): string | null {
  const [code] = useState<string | null>(() => {
    const params = new URLSearchParams(window.location.search);
    const value = params.get("auth_error");
    if (value !== null) {
      params.delete("auth_error");
      const query = params.toString();
      window.history.replaceState(
        null,
        "",
        `${window.location.pathname}${query ? `?${query}` : ""}${window.location.hash}`,
      );
    }
    return value;
  });
  return code;
}

const OIDC_ERROR_KEYS = {
  oidc_denied: "auth.oidcError_denied",
  oidc_expired: "auth.oidcError_expired",
  oidc_failed: "auth.oidcError_failed",
  oidc_setup_required: "auth.oidcError_setupRequired",
  oidc_identity_refused: "auth.oidcError_identityRefused",
} as const;
type OidcErrorKey = (typeof OIDC_ERROR_KEYS)[keyof typeof OIDC_ERROR_KEYS];

/** The catalogue key for a callback error code; an unknown code (a newer API)
 *  reads as the generic failure rather than as nothing. */
function oidcErrorKey(code: string): OidcErrorKey {
  return (OIDC_ERROR_KEYS as Record<string, OidcErrorKey | undefined>)[code] ?? "auth.oidcError_failed";
}

/** Ask the API for the provider's authorization URL and go there. The response
 *  sets the login-binding cookie, so the navigation happens in this tab; the
 *  callback brings the browser back to `/` with the session cookie, or with
 *  `?auth_error=…`. */
async function startOidcLogin(setupToken?: string): Promise<void> {
  const { authorization_url } = await api.oidcStart(setupToken);
  window.location.assign(authorization_url);
}

function OidcSetupScreen({ issuer }: { issuer: string | null }) {
  const { t } = useTranslation();
  const callbackError = useOidcCallbackError();
  const [error, setError] = useState<string | null>(
    callbackError ? t(oidcErrorKey(callbackError)) : null,
  );
  const [redirecting, setRedirecting] = useState(false);
  const {
    register,
    handleSubmit,
    watch,
    formState: { errors, isSubmitting },
  } = useForm<{ token: string }>();
  const provider = providerName(issuer);

  const onSubmit = handleSubmit(async (values) => {
    setError(null);
    try {
      setRedirecting(true);
      await startOidcLogin(values.token.trim());
    } catch (err) {
      setRedirecting(false);
      setError(messageFor(err, t("common.requestFailed")));
    }
  });

  return (
    <Centered>
      <Wordmark />
      <Card level={2} title={t("auth.setupTitle")} description={t("auth.oidcSetupIntro")}>
        <form onSubmit={onSubmit} className="space-y-3">
          <ErrorBanner message={error} />
          <Field
            label={t("auth.setupTokenLabel")}
            hint={t("auth.setupTokenHint")}
            required
            error={errors.token?.message}
          >
            <Input autoFocus autoComplete="off" {...register("token", { required: true })} />
          </Field>
          <Button
            type="submit"
            disabled={!watch("token")}
            pending={isSubmitting || redirecting}
            className="w-full"
          >
            {redirecting
              ? t("auth.redirecting", { provider })
              : t("auth.continueWithProvider", { provider })}
          </Button>
        </form>
      </Card>
    </Centered>
  );
}

function OidcLoginScreen({ issuer }: { issuer: string | null }) {
  const { t } = useTranslation();
  const callbackError = useOidcCallbackError();
  const [error, setError] = useState<string | null>(
    callbackError ? t(oidcErrorKey(callbackError)) : null,
  );
  const [redirecting, setRedirecting] = useState(false);
  const provider = providerName(issuer);

  const onClick = async () => {
    setError(null);
    try {
      setRedirecting(true);
      await startOidcLogin();
    } catch (err) {
      setRedirecting(false);
      setError(messageFor(err, t("common.requestFailed")));
    }
  };

  return (
    <Centered>
      <Wordmark />
      <Card level={2} title={t("auth.loginTitle")} description={t("auth.oidcLoginIntro")}>
        <div className="space-y-3">
          <ErrorBanner message={error} />
          <Button type="button" onClick={onClick} pending={redirecting} className="w-full">
            {redirecting
              ? t("auth.redirecting", { provider })
              : t("auth.continueWithProvider", { provider })}
          </Button>
        </div>
      </Card>
    </Centered>
  );
}

function Centered({ children }: { children: ReactNode }) {
  return (
    // `dvh`, not `vh`: on iOS 100vh is the large viewport, so a vh-high column
    // centres its card partly under Safari's toolbar.
    <div className="flex min-h-dvh items-center justify-center bg-bg p-4 break-words">
      <div className="w-full max-w-sm min-w-0">{children}</div>
    </div>
  );
}

/** The product name above the sign-in card. A name, not copy: it stays
 *  untranslated. Not the page's heading: the card's title is. */
function Wordmark() {
  return (
    <p className="mb-6 text-center text-2xl font-semibold text-text" translate="no">
      Serialbox
    </p>
  );
}

function messageFor(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

function SetupScreen({ onDone }: { onDone: () => void }) {
  const { t } = useTranslation();
  const [error, setError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    watch,
    formState: { errors, isSubmitting },
  } = useForm<{ token: string; loginName: string; password: string; confirm: string }>();

  const onSubmit = handleSubmit(async (values) => {
    setError(null);
    if (values.password !== values.confirm) {
      setError(t("auth.passwordMismatch"));
      return;
    }
    try {
      // The name the check judged, in the form the service stores: what the
      // service then judges is exactly what the browser did. The password goes
      // as typed: the service never trims one.
      await api.setup(values.token.trim(), submittedLoginName(values.loginName), values.password);
      await onDone();
    } catch (err) {
      setError(messageFor(err, t("common.requestFailed")));
    }
  });

  return (
    <Centered>
      <Wordmark />
      <Card level={2} title={t("auth.setupTitle")} description={t("auth.setupIntro")}>
        <form onSubmit={onSubmit} className="space-y-3">
          <Field
            label={t("auth.setupTokenLabel")}
            hint={t("auth.setupTokenHint")}
            required
            error={errors.token?.message}
          >
            <Input autoFocus autoComplete="off" {...register("token", { required: true })} />
          </Field>
          <Field
            label={t("auth.loginNameLabel")}
            hint={t("auth.loginNameHint")}
            required
            error={errors.loginName?.message}
          >
            <Input
              autoComplete="username"
              autoCapitalize="none"
              spellCheck={false}
              // No `maxLength`: it would cut a pasted name at 64 before the
              // trim, and the 64-character limit is on the trimmed name.
              {...register("loginName", {
                required: t("validation.loginNameInvalid"),
                validate: (value) =>
                  canonicalLoginName(value) !== null || t("validation.loginNameInvalid"),
              })}
            />
          </Field>
          <Field
            label={t("auth.passwordLabel")}
            hint={t("auth.passwordHint")}
            required
            error={errors.password?.message}
          >
            <Input
              type="password"
              autoComplete="new-password"
              // Not `minLength` or `maxLength`: they count UTF-16 units, and the
              // service counts characters, so six emoji would pass a 12 floor.
              {...register("password", {
                required: t("api.auth.password_too_short", { min: MIN_PASSWORD_LENGTH }),
                validate: (value) => {
                  const refusal = passwordRefusal(value);
                  if (refusal === "auth.password_too_short") {
                    return t("api.auth.password_too_short", { min: MIN_PASSWORD_LENGTH });
                  }
                  if (refusal === "auth.password_too_long") {
                    return t("api.auth.password_too_long", { max: MAX_PASSWORD_LENGTH });
                  }
                  return true;
                },
              })}
            />
          </Field>
          <Field label={t("auth.confirmPasswordLabel")} required error={errors.confirm?.message}>
            <Input
              type="password"
              autoComplete="new-password"
              {...register("confirm", { required: true })}
            />
          </Field>
          {/* Beside the button that failed, not at the form's head. */}
          <ErrorBanner message={error} />
          <Button type="submit" disabled={!watch("token")} pending={isSubmitting} className="w-full">
            {t("auth.createButton")}
          </Button>
        </form>
      </Card>
    </Centered>
  );
}

function LoginScreen({ onDone }: { onDone: () => void }) {
  const { t } = useTranslation();
  const [error, setError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<{ loginName: string; password: string }>();

  const onSubmit = handleSubmit(async (values) => {
    setError(null);
    try {
      // Not `trim()`: JavaScript's set is not the service's (it removes a
      // byte-order mark the service keeps), so the name goes as the service
      // would read it.
      await api.login(submittedLoginName(values.loginName), values.password);
      await onDone();
    } catch (err) {
      setError(messageFor(err, t("common.requestFailed")));
    }
  });

  return (
    <Centered>
      <Wordmark />
      <Card level={2} title={t("auth.loginTitle")} description={t("auth.loginIntro")}>
        <form onSubmit={onSubmit} className="space-y-3">
          <Field label={t("auth.loginNameLabel")} required error={errors.loginName?.message}>
            <Input
              autoFocus
              autoComplete="username"
              autoCapitalize="none"
              spellCheck={false}
              // No `maxLength`: it would cut a pasted name at 64 before the
              // trim, and the 64-character limit is on the trimmed name.
              {...register("loginName", { required: true })}
            />
          </Field>
          <Field label={t("auth.passwordLabel")} required error={errors.password?.message}>
            <Input
              type="password"
              autoComplete="current-password"
              {...register("password", { required: true })}
            />
          </Field>
          <ErrorBanner message={error} />
          {/* Waiting keeps the keyboard, so a refused sign-in leaves it on Sign
              in, beside the error. */}
          <Button type="submit" pending={isSubmitting} className="w-full">
            {t("auth.signInButton")}
          </Button>
        </form>
      </Card>
    </Centered>
  );
}
