import { Badge, Button } from "@publikit/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LogOut } from "lucide-react";
import { useEffect, useState } from "react";

import { getSession, signOut, type Session } from "./api";
import { AuthPage, explain, FormError } from "./auth-form";
import { Overview } from "./Overview";
import { Setup } from "./Setup";
import { SignIn } from "./SignIn";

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
  const client = useQueryClient();
  const [setup, setSetup] = useState(setupToken);
  const [ready, setReady] = useState<string>();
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

  async function change(next: Session | null) {
    // An older answer must not replace the new state.
    await client.cancelQueries({ queryKey: SESSION });
    client.setQueryData(SESSION, next);
  }

  if (setup !== null) {
    return (
      <Setup
        token={setup}
        onToken={setSetup}
        onDone={(username) => {
          setReady(username);
          setSetup(null);
          window.history.replaceState(null, "", window.location.pathname);
        }}
      />
    );
  }
  if (session.data) {
    return <Console key={session.data.user.id} session={session.data} onSignedOut={() => change(null)} />;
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
  return (
    <main className="p-6">
      <p role="status">Checking your session…</p>
    </main>
  );
}

function Console({ session, onSignedOut }: { session: Session; onSignedOut: () => Promise<void> }) {
  const client = useQueryClient();
  const leave = useMutation({
    mutationFn: () => signOut(session.csrf_token),
    onSuccess: onSignedOut,
  });

  // The next person on this browser must not see data loaded for this one.
  useEffect(
    () => () => client.removeQueries({ predicate: (query) => query.queryKey[0] !== SESSION[0] }),
    [client],
  );

  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-6 p-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <h1 className="text-2xl font-semibold">Babilus console</h1>
        <div className="flex items-center gap-3">
          <span className="text-sm">{session.user.username}</span>
          <Badge variant="outline">{session.user.role}</Badge>
          <Button variant="outline" disabled={leave.isPending} onClick={() => leave.mutate()}>
            <LogOut aria-hidden /> Sign out
          </Button>
        </div>
      </header>
      {leave.isError && <FormError>You are still signed in. {explain(leave.error)}</FormError>}
      <main className="flex flex-col gap-6">
        <Overview />
      </main>
    </div>
  );
}
