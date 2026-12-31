import { Button } from "@publikit/ui";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Component, lazy, Suspense, useEffect, useState, type ReactNode, type RefObject } from "react";
import { signOut, type Session } from "./api";
import { Ask } from "./Ask";
import { explain, FormError } from "./auth-form";
import type { Unsaved } from "./Glossary";
import { Overview } from "./Overview";
import { available, Shell } from "./Shell";

const CloudRouteSummary = lazy(() => import("./Catalog").then(({ CloudRouteSummary }) => ({ default: CloudRouteSummary })));
const Management = lazy(() => import("./Management").then(({ Management }) => ({ default: Management })));
const Applications = lazy(() => import("./Applications").then(({ Applications }) => ({ default: Applications })));
const Evaluate = lazy(() => import("./Evaluate").then(({ Evaluate }) => ({ default: Evaluate })));
const Glossary = lazy(() => import("./Glossary").then(({ Glossary }) => ({ default: Glossary })));
const Studio = lazy(() => import("./Studio").then(({ Studio }) => ({ default: Studio })));

/** Leave navigation, sign-out and other open tools usable if one panel fails. */
class PageBoundary extends Component<{ children: ReactNode }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <FormError>
        This page could not be displayed.
        <Button variant="outline" onClick={() => this.setState({ failed: false })}>Try again</Button>
      </FormError>
    );
  }
}

/** The page name in the fragment. It never holds what someone typed. */
const currentPage = () => window.location.hash.slice(1).split("/")[0] ?? "overview";

export default function Console({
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
  const page = available(session.user.role).find((item) => item.id === hash)?.id ?? "overview";
  const leave = useMutation({
    networkMode: "always",
    gcTime: 0,
    retry: false,
    mutationFn: () => signOut(session.csrf_token),
    onSuccess: onSignedOut,
  });

  // The next person on this browser must not see data loaded for this one.
  useEffect(() => () => client.removeQueries({ predicate: (query) => query.queryKey[0] !== "session" }), [client]);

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

  const visited = (name: string) => page === name || opened.includes(name);
  return (
    <Shell
      user={session.user}
      page={page}
      disabled={leave.isPending}
      signOut={() => (unsaved.current?.changed ? setAsking(true) : leave.mutate())}
    >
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
      {leave.isError && <FormError>You are still signed in. {explain(leave.error)}</FormError>}
      {!["overview", "applications", "evaluate", "resources", "studio"].includes(page) && (
        <Suspense fallback={<p role="status">Loading page…</p>}>
          <PageBoundary key={page}>
            <Management page={page} session={session} />
          </PageBoundary>
        </Suspense>
      )}
      {/* Unmount on navigation to discard any key shown once. */}
      {page === "applications" && admin && (
        <Suspense fallback={<p role="status">Loading applications…</p>}>
          <PageBoundary><Applications session={session} /></PageBoundary>
        </Suspense>
      )}
      {page === "overview" && (
        <div className="flex flex-col gap-6">
          <PageBoundary>
            {admin && <Suspense fallback={null}><CloudRouteSummary /></Suspense>}
            <Overview />
          </PageBoundary>
        </div>
      )}
      {/* Stays mounted, because a look at the overview must not discard a text or its marks. */}
      {evaluates && visited("evaluate") && (
        <div className={page === "evaluate" ? "flex flex-col gap-6" : "hidden"}>
          <Suspense fallback={<p role="status">Loading Evaluate…</p>}>
            <PageBoundary><Evaluate session={session} /></PageBoundary>
          </Suspense>
        </div>
      )}
      {/* Leaving Studio cancels the handoff and discards its sources. */}
      {page === "studio" && evaluates && (
        <Suspense fallback={<p role="status">Loading Studio…</p>}>
          <PageBoundary><Studio csrf={session.csrf_token} /></PageBoundary>
        </Suspense>
      )}
      {/* Stays mounted too, so an unsaved draft survives a look at another page. */}
      {visited("resources") && (
        <div className={page === "resources" ? "flex flex-col gap-6" : "hidden"}>
          <Suspense fallback={<p role="status">Loading resources…</p>}>
            <PageBoundary><Glossary session={session} unsaved={unsaved} /></PageBoundary>
          </Suspense>
        </div>
      )}
    </Shell>
  );
}
