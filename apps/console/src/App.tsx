import { Button } from "@publikit/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { lazy, Suspense, useEffect, useRef, useState } from "react";

import { getSession, type Session } from "./api";
import { Loading } from "./Appearance";
import { AuthPage, explain, FormError } from "./auth-form";
import type { Unsaved } from "./Glossary";
import { SignIn } from "./SignIn";

const StatusPage = lazy(() => import("./StatusPage"));
const Setup = lazy(() => import("./Setup").then(({ Setup }) => ({ default: Setup })));
const Console = lazy(() => import("./Console"));
const SESSION = ["session"];
/**
 * The setup token in `#setup=<token>`, or null on every other page. Browsers
 * never send the fragment, so the token cannot reach a proxy log.
 */
function setupToken(): string | null {
  const [page, token = ""] = window.location.hash.slice(1).split("=", 2);
  return page === "setup" ? token : null;
}

export function App() {
  if (window.location.pathname === "/status" || window.location.pathname === "/status/") {
    return (
      <Suspense fallback={<Loading label="Checking services…" />}>
        <StatusPage />
      </Suspense>
    );
  }
  return <SessionApp />;
}

function SessionApp() {
  const client = useQueryClient();
  const [setup, setSetup] = useState(setupToken);
  const [ready, setReady] = useState<string>();
  // Glossary changes outlive an expired session, so the same person can sign in again and save them.
  const unsaved = useRef<Unsaved>(undefined);
  const session = useQuery({
    queryKey: SESSION,
    queryFn: ({ signal }) => getSession(signal),
    retry: false,
    // Reading the session does not extend it. This notices expiry and role changes.
    refetchInterval: (query) => (query.state.data ? 60_000 : false),
  });

  useEffect(() => {
    // Keep a used link out of the address bar and history.
    const hide = () => {
      if (setupToken()) window.history.replaceState(null, "", "#setup");
    };
    const follow = () => {
      setSetup(setupToken());
      hide();
    };
    hide();
    window.addEventListener("hashchange", follow);
    return () => window.removeEventListener("hashchange", follow);
  }, []);

  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => {
      if (unsaved.current?.changed) event.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, []);

  async function change(next: Session | null) {
    // An older answer must not replace the new state.
    await client.cancelQueries({ queryKey: SESSION });
    client.setQueryData(SESSION, next);
  }

  if (setup !== null) {
    return (
      <Suspense fallback={<Loading label="Opening setup…" />}>
        <Setup
          token={setup}
          onToken={setSetup}
          onDone={(username) => {
            setReady(username);
            setSetup(null);
            window.history.replaceState(null, "", window.location.pathname);
          }}
        />
      </Suspense>
    );
  }
  if (session.data) {
    return (
      <Suspense fallback={<Loading label="Opening console…" />}>
        <Console
          key={session.data.user.id + ":" + session.data.user.role}
          session={session.data}
          unsaved={unsaved}
          onSignedOut={() => {
            unsaved.current = undefined;
            return change(null);
          }}
        />
      </Suspense>
    );
  }
  if (session.data === null) return <SignIn key={ready} ready={ready} onSignedIn={change} />;
  if (session.isError) {
    return (
      <AuthPage title="Console unavailable" description="Your session could not be checked.">
        <FormError>{explain(session.error)}</FormError>
        <Button variant="outline" disabled={session.isFetching} onClick={() => void session.refetch()}>
          Try again
        </Button>
      </AuthPage>
    );
  }
  return <Loading label="Checking your session…" />;
}
