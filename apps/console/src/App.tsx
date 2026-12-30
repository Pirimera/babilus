import { Badge, Button } from "@publikit/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LogOut } from "lucide-react";
import { lazy, Suspense, useEffect, useRef, useState, type RefObject } from "react";

import { getSession, signOut, type Session } from "./api";
import { Ask } from "./Ask";
import { AuthPage, explain, FormError } from "./auth-form";
import type { Unsaved } from "./Glossary";
import { Overview } from "./Overview";
import { Setup } from "./Setup";
import { SignIn } from "./SignIn";

const SESSION = ["session"];
const Applications = lazy(() => import("./Applications").then(({ Applications }) => ({ default: Applications })));
const Evaluate = lazy(() => import("./Evaluate").then(({ Evaluate }) => ({ default: Evaluate })));
const Glossary = lazy(() => import("./Glossary").then(({ Glossary }) => ({ default: Glossary })));
const Studio = lazy(() => import("./Studio").then(({ Studio }) => ({ default: Studio })));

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
    return (
      <Console
        key={session.data.user.id}
        session={session.data}
        unsaved={unsaved}
        onSignedOut={() => {
          unsaved.current = undefined;
          return change(null);
        }}
      />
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
  return (
    <main className="p-6">
      <p role="status">Checking your session…</p>
    </main>
  );
}

/** The page name in the fragment. It never holds what someone typed. */
const currentPage = () => window.location.hash.match(/^#(evaluate|studio|resources|applications)(?:\/|$)/)?.[1] ?? "overview";

const WIDTH: Record<string, string> = {
  evaluate: "max-w-7xl", studio: "max-w-6xl", resources: "max-w-5xl", applications: "max-w-5xl",
};

function Console({
  session,
  unsaved,
  onSignedOut,
}: {
  session: Session;
  unsaved: RefObject<Unsaved | undefined>;
  onSignedOut: () => Promise<void>;
}) {
  const client = useQueryClient();
  const [hash, setHash] = useState(currentPage);
  const [opened, setOpened] = useState<string[]>([]);
  const [asking, setAsking] = useState(false);
  // The gateway refuses a viewer too. This only keeps a dead end out of the navigation.
  const evaluates = session.user.role !== "viewer";
  const admin = session.user.role === "admin";
  const restricted = ((hash === "evaluate" || hash === "studio") && !evaluates) || (hash === "applications" && !admin);
  const page = restricted ? "overview" : hash;
  const leave = useMutation({
    mutationFn: () => signOut(session.csrf_token),
    onSuccess: onSignedOut,
  });

  // The next person on this browser must not see data loaded for this one.
  useEffect(
    () => () => client.removeQueries({ predicate: (query) => query.queryKey[0] !== SESSION[0] }),
    [client],
  );

  // Nobody else may see the draft that an expired session left behind.
  useEffect(() => {
    if (unsaved.current?.user !== session.user.id) unsaved.current = undefined;
  }, [session.user.id, unsaved]);

  useEffect(() => {
    const follow = () => setHash(currentPage());
    window.addEventListener("hashchange", follow);
    return () => window.removeEventListener("hashchange", follow);
  }, []);

  useEffect(() => {
    setOpened((all) => (all.includes(page) ? all : [...all, page]));
  }, [page]);

  const pages = [
    { name: "overview", label: "Overview" },
    ...(evaluates ? [{ name: "evaluate", label: "Evaluate" }, { name: "studio", label: "Studio" }] : []),
    { name: "resources", label: "Resources" },
    ...(admin ? [{ name: "applications", label: "Applications" }] : []),
  ];
  const visited = (name: string) => page === name || opened.includes(name);
  return (
    <div className={`mx-auto flex flex-col gap-6 p-4 sm:p-6 ${WIDTH[page] ?? "max-w-3xl"}`}>
      <header className="flex flex-wrap items-center justify-between gap-4">
        <h1 className="text-2xl font-semibold">Babilus console</h1>
        <div className="flex items-center gap-3">
          <span className="text-sm">{session.user.username}</span>
          <Badge variant="outline">{session.user.role}</Badge>
          <Button
            variant="outline"
            disabled={leave.isPending}
            onClick={() => (unsaved.current?.changed ? setAsking(true) : leave.mutate())}
          >
            <LogOut aria-hidden /> Sign out
          </Button>
        </div>
      </header>
      {asking && (
        <Ask
          title="Sign out without saving the glossary draft?"
          action="Sign out and lose the changes"
          destructive
          pending={leave.isPending}
          onAction={() => leave.mutate()}
          onCancel={() => setAsking(false)}
        >
          Your changes to the glossary are not saved. Signing out removes them.
        </Ask>
      )}
      <nav aria-label="Console" className="flex flex-wrap gap-1 border-b">
        {pages.map(({ name, label }) => (
          <a
            key={name}
            href={`#${name}`}
            aria-current={page === name ? "page" : undefined}
            className="-mb-px rounded-t-md border-b-2 border-transparent px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-ring aria-[current=page]:border-primary aria-[current=page]:font-semibold"
          >
            {label}
          </a>
        ))}
      </nav>
      {leave.isError && <FormError>You are still signed in. {explain(leave.error)}</FormError>}
      <main>
        {/* Unmount on navigation to discard any key shown once. */}
        {page === "applications" && admin && (
          <Suspense fallback={<p role="status">Loading applications…</p>}>
            <Applications session={session} />
          </Suspense>
        )}
        {page === "overview" && (
          <div className="flex flex-col gap-6">
            <Overview />
          </div>
        )}
        {/* Stays mounted, because a look at the overview must not discard a text or its marks. */}
        {evaluates && visited("evaluate") && (
          <div className={page === "evaluate" ? "flex flex-col gap-6" : "hidden"}>
            <Suspense fallback={<p role="status">Loading Evaluate…</p>}>
              <Evaluate session={session} />
            </Suspense>
          </div>
        )}
        {/* Leaving Studio cancels the handoff and discards its sources. */}
        {page === "studio" && evaluates && (
          <Suspense fallback={<p role="status">Loading Studio…</p>}>
            <Studio csrf={session.csrf_token} />
          </Suspense>
        )}
        {/* Stays mounted too, so an unsaved draft survives a look at another page. */}
        {visited("resources") && (
          <div className={page === "resources" ? "flex flex-col gap-6" : "hidden"}>
            <Suspense fallback={<p role="status">Loading resources…</p>}>
              <Glossary session={session} unsaved={unsaved} />
            </Suspense>
          </div>
        )}
      </main>
    </div>
  );
}
