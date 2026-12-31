import { Button, Input, ScrollArea } from "@publikit/ui";
import {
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
        <div className="grid max-h-[52dvh] gap-1 overflow-y-auto">
          {options.map(({ id, label, group, icon: Icon }, i) => (
            <a
              href={"#" + id}
              key={id}
              ref={i === index ? active : undefined}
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
  const [compact, setCompact] = useState(false);
  const [finder, setFinder] = useState(false);
  const [mobile, setMobile] = useState(false);
  const allowed = available(user.role);
  const current = allowed.find((item) => item.id === page)!;
  const viewport = useRef<HTMLDivElement>(null);
  const menuButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (viewport.current) viewport.current.scrollTop = 0;
    document.querySelector(".platform-nav a[aria-current]")?.scrollIntoView?.({ block: "nearest" });
    setMobile(false);
  }, [page]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setFinder((state) => !state);
        setMobile(false);
      }
      if (e.key === "Escape" && mobile) {
        setMobile(false);
        menuButton.current?.focus();
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [mobile]);

  return (
    <div className={"console-frame" + (compact ? " compact" : "") + (mobile ? " menu-open" : "")}>
      <header className="platform-bar">
        <div className="flex items-center gap-2">
          <Button
            className="mobile-only"
            size="icon-sm"
            variant="ghost"
            aria-label="Navigation"
            ref={menuButton}
            aria-expanded={mobile}
            onClick={() => setMobile(!mobile)}
          >
            {mobile ? <X /> : <Menu />}
          </Button>
          <a href="#overview" aria-label="Babilus console">
            <Brand />
          </a>
          <span className="brand-label">Console</span>
        </div>
        <Button variant="ghost" className="search-launch" aria-label="Search pages" onClick={() => setFinder(true)}>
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
      {mobile && <button className="nav-shade" aria-label="Dismiss navigation" onClick={() => setMobile(false)} />}
      <nav aria-label="Console" className="platform-nav">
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
                    onClick={() => setMobile(false)}
                  >
                    <Icon aria-hidden />
                    <span>{label}</span>
                  </a>
                ))}
            </section>
          ))}
        </ScrollArea>
        <div className="nav-base">
          <a href="#account" title="Account settings" aria-label="Account settings">
            <Settings2 aria-hidden />
            <span>Settings</span>
          </a>
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label={compact ? "Expand navigation" : "Collapse navigation"}
            onClick={() => setCompact(!compact)}
          >
            {compact ? <PanelLeftOpen /> : <PanelLeftClose />}
          </Button>
        </div>
      </nav>
      <main className="main-panel">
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
          <div className={"page-content page-" + page}>{children}</div>
        </ScrollArea>
      </main>
      <nav aria-label="Quick access" className="bottom-links">
        {allowed
          .filter((item) => ["overview", "evaluate", "jobs", "system"].includes(item.id))
          .map(({ id, icon: Icon, label }) => (
            <a
              key={id}
              href={"#" + id}
              aria-label={"Go to " + label}
              aria-current={id === page ? "page" : undefined}
              onClick={() => setMobile(false)}
            >
              <Icon aria-hidden />
              {label}
            </a>
          ))}
        <button type="button" onClick={() => setMobile(!mobile)}>
          <Menu />
          More
        </button>
      </nav>
      {finder && <Finder allowed={allowed} close={() => setFinder(false)} />}
    </div>
  );
}
