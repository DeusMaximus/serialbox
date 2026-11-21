/** Ending this browser's session.
 *
 *  The attempt is the tab's, not a control's: it lives here, in the module, so
 *  a control drawn while one waits shows it waiting and refuses to send a
 *  second, and the failure it ends in is said by whichever control is drawn
 *  then. */

import { useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useCallback, useSyncExternalStore } from "react";
import { useTranslation } from "react-i18next";

import { api, authSessionQuery, csrfTokenInUse, setCsrfToken } from "../api/client";
import type { AuthSession } from "../api/types";

export interface SignOut {
  /** Never rejects: a sign-out that did not end the session says so through
   *  `message`, beside the control that was pressed. */
  signOut: () => Promise<void>;
  /** Waiting on the request: the control keeps the keyboard and refuses a
   *  second press (`aria-disabled`), so two presses are one request. */
  pending: boolean;
  /** What the last attempt ended in, when it did not sign out, for the session
   *  it was made in: refused (still signed in), or unconfirmed, when nothing
   *  answered to say either way. Null otherwise. */
  message: string | null;
  dismiss: () => void;
}

type Failure = "refused" | "unconfirmed";

interface Attempt {
  pending: boolean;
  /** How a sign-out failed, and the CSRF token (one per session) of the
   *  session it was made in. Keyed so that a failure never outlives its
   *  session: signed out from another tab and in again, this tab says nothing. */
  failure: { kind: Failure; in: string } | null;
}

let attempt: Attempt = { pending: false, failure: null };
let running: Promise<void> | null = null;
const listeners = new Set<() => void>();

function update(next: Partial<Attempt>) {
  attempt = { ...attempt, ...next };
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

async function run(queryClient: QueryClient): Promise<void> {
  update({ pending: true, failure: null });
  // The session this press was made in, by the token the logout carries. A
  // re-read that finds another says nothing about this one's logout.
  const startedIn = csrfTokenInUse();
  let ended = false;
  try {
    await api.logout();
    ended = true;
  } catch {
    // A 500 or a dropped connection says nothing about the session: the server
    // may have ended it before the answer was lost. The re-read below decides.
  }
  // Re-read the session. The order matters: the session query has to still
  // exist to be refetched (a cleared cache has nothing to invalidate, and the
  // gate would keep rendering the app from its last result). A refetch that
  // fails does not reject; it leaves the query in `error` with its last data.
  await queryClient.invalidateQueries({ queryKey: authSessionQuery.queryKey });
  const read = queryClient.getQueryState<AuthSession>(authSessionQuery.queryKey);
  const session = read?.status === "success" ? read.data : undefined;
  if (session?.state === "signed_in") {
    // Still signed in, so the page carries on, and its writes owe the
    // session's CSRF token. It is never cleared before this point: the gate
    // sets it only when the token *changes*, and a refused logout leaves the
    // same one, so a token cleared here would stay cleared.
    setCsrfToken(session.csrf_token);
    const refused = !ended && startedIn !== null;
    update({ pending: false, failure: refused ? { kind: "refused", in: startedIn } : null });
    return;
  }
  if (!session && !ended) {
    // Neither the logout nor the re-read answered: the server may have ended
    // the session and lost both answers. Saying "still signed in" would be a
    // guess, so the page says it could not tell, and a second press settles it.
    update({ pending: false, failure: startedIn ? { kind: "unconfirmed", in: startedIn } : null });
    return;
  }
  // Signed out: the gate is swapping to the sign-in screen and every page
  // unmounts. Forget the CSRF token and drop everything else so nothing from
  // this session lingers for the next one.
  setCsrfToken(null);
  queryClient.removeQueries({
    predicate: (query) => query.queryKey[0] !== authSessionQuery.queryKey[0],
  });
  update({ pending: false });
}

export function useSignOut(): SignOut {
  const queryClient = useQueryClient();
  const { data: session } = useQuery(authSessionQuery);
  const { t } = useTranslation();
  const { pending, failure } = useSyncExternalStore(subscribe, () => attempt);

  const signOut = useCallback(() => {
    // The guard itself: state reaches a control a render after the press, and
    // a press in that render would otherwise send a second request.
    running ??= run(queryClient).finally(() => {
      running = null;
    });
    return running;
  }, [queryClient]);

  const dismiss = useCallback(() => update({ failure: null }), []);
  const message =
    failure === null || failure.in !== session?.csrf_token
      ? null
      : t(failure.kind === "refused" ? "auth.signOutFailed" : "auth.signOutUnconfirmed");
  return { signOut, pending, message, dismiss };
}
