import { Button, Input, ScrollArea } from "@publikit/ui";
import {
  Activity,
  ArrowUpRight,
  AudioLines,
  Boxes,
  ChevronRight,
  Cloud,
  Cpu,
  FileClock,
  FolderKanban,
  Gauge,
  KeyRound,
  Layers3,
  ListTodo,
  LogOut,
  Menu,
  Network,
  PanelLeftClose,
  PanelLeftOpen,
  PencilRuler,
  Search,
  Settings2,
  Shield,
  SlidersHorizontal,
  Sparkles,
  SquareTerminal,
  TextQuote,
  Users,
  WandSparkles,
  X,
  type LucideIcon,
} from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useHealth } from "./Overview";
import { Appearance, Brand } from "./Appearance";
import type { Role, User } from "./api";

type Page = { id: string; label: string; group: string; icon: LucideIcon; role?: Role; keywords?: string };
const pages: Page[] = [
  { id: "overview", group: "Platform", label: "Overview", icon: Gauge },
  {
    id: "evaluate",
    group: "Platform",
    label: "Evaluate",
    icon: SlidersHorizontal,
    role: "operator",
    keywords: "comparison findings proofreading",
  },
  { id: "studio", group: "Platform", label: "Studio", icon: PencilRuler, role: "operator", keywords: "workflow brief" },
  {
    id: "playground",
    group: "Platform",
    label: "Playground",
    icon: WandSparkles,
    role: "operator",
    keywords: "text image translate generate",
  },
  { id: "models", group: "Intelligence", label: "Models", icon: Boxes, keywords: "catalog" },
  { id: "hub", group: "Intelligence", label: "Model hub", icon: Layers3, keywords: "installs server download" },
  { id: "providers", group: "Intelligence", label: "Providers", icon: Cloud, keywords: "cloud retirements" },
  { id: "routing", group: "Intelligence", label: "Routing", icon: Network },
  { id: "prompts", group: "Intelligence", label: "Prompts", icon: TextQuote },
  { id: "resources", group: "Intelligence", label: "Resources", icon: FolderKanban, keywords: "glossary terms" },
  { id: "voices", group: "Intelligence", label: "Voices", icon: AudioLines },
  { id: "workspaces", group: "Access", label: "Workspaces", icon: Layers3, keywords: "policy quotas usage" },
  {
    id: "applications",
    group: "Access",
    label: "Applications",
    icon: KeyRound,
    role: "admin",
    keywords: "grants keys mcp agents",
  },
  { id: "users", group: "Access", label: "Console users", icon: Users, role: "admin", keywords: "setup roles" },
  { id: "jobs", group: "Operations", label: "Jobs", icon: ListTodo, keywords: "queue failures retry concurrency" },
  { id: "system", group: "Operations", label: "System", icon: Cpu, keywords: "health maintenance workers gpu" },
  { id: "logs", group: "Operations", label: "Service logs", icon: SquareTerminal, role: "operator" },
  { id: "audit", group: "Operations", label: "Audit trail", icon: FileClock, role: "operator", keywords: "export" },
  { id: "account", group: "Settings", label: "My account", icon: Shield, keywords: "password" },
];

export const available = (role: Role) => pages.filter((p) => !p.role || role === "admin" || role === p.role);

function Finder({ allowed, close }: { allowed: Page[]; close: () => void }) {
  const [term, setTerm] = useState("");
  const options = allowed.filter((item) =>
    [item.label, item.group, item.keywords].join(" ").toLowerCase().includes(term.trim().toLowerCase()),
  );
  const [index, setIndex] = useState(0);
  const active = useRef<HTMLAnchorElement>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const surface = dialog.current!;
    if (surface.showModal) surface.showModal();
    else surface.open = true;
    input.current?.focus();
    return () => surface.close?.();
  }, []);
  useEffect(() => {
    active.current?.scrollIntoView?.({ block: "nearest" });
  }, [index, term]);
  return (
    <dialog
      ref={dialog}
      aria-label="Go to a page"
      className="page-finder"
      onCancel={close}
      onClick={(e) => {
        if (e.target === e.currentTarget) close();
      }}
    >
      <div className="grid gap-3 p-4">
        <div className="view-head">
          <strong>Go to a page</strong>
          <Button variant="ghost" aria-label="Close" size="icon-sm" onClick={close}>
            <X />
          </Button>
        </div>
        <Input
          ref={input}
          aria-label="Find a page"
          aria-describedby="finder-feedback"
          placeholder="Search pages and tools"
          value={term}
          onChange={(e) => {
            setTerm(e.target.value);
            setIndex(0);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter") active.current?.click();
            if (options.length && ["ArrowDown", "ArrowUp"].includes(e.key)) {
              e.preventDefault();
              setIndex((index + (e.key === "ArrowDown" ? 1 : -1) + options.length) % options.length);
            }
          }}
        />
        <span className="sr-only" role="status" id="finder-feedback">
          {options.length} results. {options[index]?.label}
        </span>
        <div className="grid max-h-[52dvh] gap-1 overflow-y-auto">
          {options.map(({ id, label, group, icon: Icon }, i) => (
            <a
              href={"#" + id}
              key={id}
              id={"finder-" + id}
              ref={i === index ? active : undefined}
              onFocus={() => setIndex(i)}
              onClick={close}
              className={
                "flex items-center gap-3 rounded-md px-3 py-2 text-sm hover:bg-muted " + (i === index ? "bg-muted" : "")
              }
            >
              <Icon size={17} aria-hidden />
              {label}
              <span className="subtle ms-auto">{group}</span>
            </a>
          ))}
          {!options.length && <p className="subtle p-3">No matching pages.</p>}
        </div>
      </div>
    </dialog>
  );
}

export function Shell({
  user,
  page,
  children,
  disabled,
  signOut,
}: {
  user: User;
  page: string;
  children: ReactNode;
  disabled: boolean;
  signOut: () => void;
}) {
  const [compact, setCompact] = useState(() => {
    try {
      return localStorage.getItem("console.navigation") === "compact";
    } catch {
      return false;
    }
  });
  function toggleCompact() {
    setCompact(!compact);
    try {
      localStorage.setItem("console.navigation", compact ? "expanded" : "compact");
    } catch {
      // Storage can be disabled. Keep the current tab usable.
    }
  }
  const [finder, setFinder] = useState(false);
  const [mobile, setMobile] = useState(false);
  const allowed = available(user.role);
  // Observe the active dashboard query without introducing a second polling timer.
  const snapshot = useHealth(["overview", "system", "jobs"].includes(page) ? undefined : 30000);
  const health = snapshot.isSuccess ? snapshot.data : undefined;
  const down = Object.values(health?.workers ?? {}).filter((v) => v === "down").length;
  const depth = health?.queue_depth ?? 0;
  const current = allowed.find((item) => item.id === page)!;
  const viewport = useRef<HTMLDivElement>(null);
  const mobileOrigin = useRef<HTMLElement | null>(null);
  const nav = useRef<HTMLElement>(null);
  const main = useRef<HTMLElement>(null);
  useEffect(() => {
    document.title = current.label + " · Babilus Console";
    return () => { document.title = "Babilus Console"; };
  }, [current.label]);
  function toggleMenu(button: HTMLElement) {
    if (!mobile) mobileOrigin.current = button;
    setMobile(!mobile);
  }
  function choosePage() {
    if (!mobile) return;
    setMobile(false);
    requestAnimationFrame(() => main.current?.focus({ preventScroll: true }));
  }
  function dismissMenu() {
    setMobile(false);
    requestAnimationFrame(() => mobileOrigin.current?.focus());
  }
  useEffect(() => {
    if (!mobile) return;
    const wide = window.matchMedia?.("(min-width: 861px)");
    const close = () => setMobile(false);
    wide?.addEventListener?.("change", close);
    nav.current?.querySelector<HTMLElement>("a[aria-current]")?.focus();
    return () => wide?.removeEventListener?.("change", close);
  }, [mobile]);
  useEffect(() => {
    if (viewport.current) viewport.current.scrollTop = 0;
    document.querySelector(".platform-nav a[aria-current]")?.scrollIntoView?.({ block: "nearest" });
    setMobile(false);
  }, [page]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.defaultPrevented || (e.target instanceof Element && e.target.closest('[role="combobox"][aria-expanded="true"]'))) return;
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setFinder((state) => !state);
        setMobile(false);
      }
      if (e.key === "Escape" && mobile) {
        dismissMenu();
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [mobile]);

  return (
    <div className={"console-frame" + (compact ? " compact" : "") + (mobile ? " menu-open" : "")}>
      <button className="skip-content" onClick={() => main.current?.focus()} hidden={mobile}>Skip to content</button>
      <header className="platform-bar">
        <div className="brand-slot">
          <Button
            className="mobile-only"
            size="icon-sm"
            variant="ghost"
            aria-label="Navigation"
            aria-expanded={mobile}
            onClick={(event) => toggleMenu(event.currentTarget)} aria-controls="console-navigation"
          >
            {mobile ? <X /> : <Menu />}
          </Button>
          <a href="#overview" aria-label="Babilus console" onClick={choosePage}>
            <Brand />
          </a>
          <span className="brand-label">Console</span>
        </div>
        <Button variant="ghost" className="search-launch" aria-keyshortcuts="Control+k Meta+k" onClick={() => { setMobile(false); setFinder(true); }}>
          <Search aria-hidden />
          <span>Search pages and tools</span>
          <kbd>Ctrl K</kbd>
        </Button>
        <div className="flex items-center justify-end gap-1.5">
          <Appearance />
          <a className="identity" href="#account" title="My account">
            <span className="user-symbol">{user.username.slice(0, 1).toUpperCase()}</span>
            <span className="user-info">
              <strong>{user.username}</strong>
              <span>{user.role}</span>
            </span>
          </a>
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label="Sign out"
            title="Sign out"
            disabled={disabled}
            onClick={signOut}
          >
            <LogOut aria-hidden />
          </Button>
        </div>
      </header>
      {mobile && <button className="nav-shade" aria-label="Dismiss navigation" tabIndex={-1} onClick={dismissMenu} />}
      <nav id="console-navigation" ref={nav} aria-label="Console" className="platform-nav">
        <ScrollArea className="min-h-0 flex-1">
          {["Platform", "Intelligence", "Access", "Operations"].map((group) => (
            <section key={group}>
              <p>{group}</p>
              {allowed
                .filter((item) => item.group === group)
                .map(({ id, label, icon: Icon }) => (
                  <a
                    href={"#" + id}
                    key={id}
                    aria-current={page === id ? "page" : undefined}
                    aria-label={label}
                    title={label}
                    onClick={choosePage}
                  >
                    <Icon aria-hidden />
                    <span>{label}</span>
                    {id === "system" && down > 0 && <span className="nav-count" title="Workers down">{down}</span>}
                    {id === "jobs" && depth > 0 && <span className="nav-count" title="Queued jobs">{depth}</span>}
                  </a>
                ))}
            </section>
          ))}
          <a href="/status" title="System status" aria-label="System status" target="_blank" rel="noopener noreferrer">
            <Activity aria-hidden />
            <span>System status</span>
          </a>
        </ScrollArea>
        <div className="nav-base">
          <a href="#account" aria-current={page === "account" ? "page" : undefined} title="Account settings" onClick={choosePage} aria-label="Account settings">
            <Settings2 aria-hidden />
            <span>Settings</span>
          </a>
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label={compact ? "Expand navigation" : "Collapse navigation"}
            onClick={toggleCompact}
          >
            {compact ? <PanelLeftOpen /> : <PanelLeftClose />}
          </Button>
        </div>
      </nav>
      <main ref={main} tabIndex={-1} id="console-content" className="main-panel" inert={mobile}>
        <div className="context-bar">
          <current.icon size={17} aria-hidden />
          <span>{current.group}</span>
          <ChevronRight size={14} aria-hidden />
          <h1>{current.label}</h1>
          {user.role !== "viewer" && page !== "studio" && (
            <a href="#studio" className="studio-shortcut">
              <Sparkles size={15} />
              Open Studio
              <ArrowUpRight size={14} />
            </a>
          )}
        </div>
        <ScrollArea className="min-h-0 flex-1" viewportRef={viewport}>
          <div className={"page-content page-" + page}>
            {health?.maintenance_mode && page !== "overview" && (
              <div role="status" className="operations-warning">
                Maintenance is on. New requests are paused. <a className="sub-link" href="#system">View system health</a>
              </div>
            )}
            {children}
          </div>
        </ScrollArea>
      </main>
      <nav aria-label="Quick access" className="bottom-links" inert={mobile}>
        {allowed
          .filter((item) => ["overview", "evaluate", "jobs", "system"].includes(item.id))
          .map(({ id, icon: Icon, label }) => (
            <a
              key={id}
              href={"#" + id}
              aria-label={"Go to " + label}
              aria-current={id === page ? "page" : undefined}
              onClick={choosePage}
            >
              <Icon aria-hidden />
              {label}
            </a>
          ))}
        <button type="button" aria-expanded={mobile} onClick={(event) => toggleMenu(event.currentTarget)} aria-controls="console-navigation">
          <Menu />
          More
        </button>
      </nav>
      {finder && <Finder allowed={allowed} close={() => setFinder(false)} />}
    </div>
  );
}
