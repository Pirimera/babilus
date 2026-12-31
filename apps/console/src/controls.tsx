import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Textarea,
} from "@publikit/ui";
import { useMutation, useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { Inbox, LoaderCircle, RefreshCw, Search } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";

import { ApiError, request, type Session } from "./api";
import { Ask } from "./Ask";
import { explain, FormError } from "./auth-form";

export const admin = "/v1/admin/";
export function segment(value: string) {
  if (!value || value === "." || value === ".." || /[\\/]/.test(value)) throw new Error("Invalid path segment");
  return encodeURIComponent(value);
}
export function params(data: Record<string, string>) {
  return new URLSearchParams(Object.entries(data).filter(([, value]) => value !== "")).toString();
}

export async function read<T>(path: string, signal: AbortSignal): Promise<T> {
  return (await request("GET", path, { signal })).json();
}
export function useData<T>(path: string, interval?: number, enabled = true) {
  return useQuery<T>({
    queryKey: ["console", path],
    queryFn: ({ signal }) => read<T>(path, signal),
    enabled,
    refetchInterval: interval || false,
    gcTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
  });
}

/** Bring newly opened details into view even when the list extends past the fold. */
export function DetailsArea({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    ref.current?.focus({ preventScroll: true });
    ref.current?.scrollIntoView?.({ block: "start" });
  }, []);
  return (
    <div ref={ref} tabIndex={-1} className="grid gap-4 scroll-mt-4 outline-none">
      {children}
    </div>
  );
}

export function Panel({
  title,
  action,
  children,
  className = "",
}: {
  title: ReactNode;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <Card className={className}>
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-3">
        <CardTitle>{title}</CardTitle>
        {action}
      </CardHeader>
      <CardContent className="grid gap-4">{children}</CardContent>
    </Card>
  );
}

export function Readout<T>({ query, children }: { query: UseQueryResult<T>; children: (data: T) => ReactNode }) {
  if (query.isPending)
    return (
      <p role="status" className="subtle flex items-center gap-2">
        <LoaderCircle size={16} className="animate-spin" /> Loading…
      </p>
    );
  if (query.isError)
    return (
      <div className="flex flex-wrap items-center gap-2">
        <FormError>{explain(query.error)}</FormError>
        <Button size="sm" variant="outline" onClick={() => void query.refetch()}>
          Try again
        </Button>
      </div>
    );
  return children(query.data);
}

export function Refresh({
  query,
  label = "Refresh",
}: {
  query: Pick<UseQueryResult, "isFetching" | "refetch">;
  label?: string;
}) {
  return (
    <Button size="sm" variant="outline" disabled={query.isFetching} onClick={() => void query.refetch()}>
      <RefreshCw aria-hidden className={query.isFetching ? "animate-spin" : ""} />
      {label}
    </Button>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return (
    <div className="subtle grid justify-items-center gap-2 rounded-lg border border-dashed px-4 py-8 text-center">
      <Inbox size={22} aria-hidden />
      {children}
    </div>
  );
}

export function Status({ value }: { value: string }) {
  const tone =
    /^(ok|ready|completed|healthy|active|enabled|running|installed|configured|synced|compatible|drained)$/i.test(value)
      ? "good"
      : /^(error|failed|down|missing|offline|blocked|unavailable|incompatible)$/i.test(value)
        ? "bad"
        : /^(pending|queued|waiting|setup_pending|starting|draining|partial)$/i.test(value)
          ? "warn"
          : "neutral";
  return (
    <Badge className={"condition " + tone} variant="outline">
      {value.replaceAll("_", " ")}
    </Badge>
  );
}

export function List({
  label,
  columns,
  rows,
  empty = "No results.",
}: {
  label: string;
  columns: string[];
  rows: { id: string; cells: ReactNode[] }[];
  empty?: string;
}) {
  if (!rows.length) return <Empty>{empty}</Empty>;
  return (
    <div className="data-scroll" tabIndex={0}>
      <table className="data-table" aria-label={label}>
        <thead>
          <tr>
            {columns.map((title) => (
              <th key={title} scope="col">
                {title}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map(({ id, cells }) => (
            <tr key={id}>
              {cells.map((node, i) => (
                <td key={columns[i]} data-column={columns[i]}>
                  <div className="cell-content">{node ?? "—"}</div>
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function resultCount(visible: number, total: number, noun: string) {
  const count = visible === total ? String(total) : visible + " of " + total;
  return count + " " + noun + (total === 1 ? "" : "s");
}

export function Filter({ label, value, set }: { label: string; value: string; set: (s: string) => void }) {
  return (
    <div className="relative w-full sm:max-w-64">
      <Search aria-hidden className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
      <Input
        type="search"
        aria-label={label}
        placeholder={label}
        value={value}
        className="ps-9"
        onChange={(e) => set(e.target.value)}
      />
    </div>
  );
}

export function Choice({
  label,
  value,
  values,
  onChange,
  disabled,
}: {
  label: string;
  value: string;
  values: readonly string[];
  onChange: (value: string) => void;
  disabled?: boolean;
}) {
  return (
    <Select
      value={value || null}
      disabled={!values.length || disabled}
      onValueChange={(x) => {
        if (typeof x === "string") onChange(x);
      }}
    >
      <SelectTrigger aria-label={label} className="min-w-32 max-w-full">
        <SelectValue placeholder={label}>{value || undefined}</SelectValue>
      </SelectTrigger>
      <SelectContent>
        {values.map((v) => (
          <SelectItem key={v} value={v}>
            {v}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

export function json(value: unknown) {
  return JSON.stringify(value, null, 2);
}
export function Code({ value }: { value: unknown }) {
  return <pre className="code-view">{typeof value === "string" ? value : json(value)}</pre>;
}
export function Inspect({ value, label = "Details" }: { value: unknown; label?: string }) {
  return (
    <details className="inspect">
      <summary>{label}</summary>
      <Code value={value} />
    </details>
  );
}

export type Operation = {
  path: string;
  method: "PUT" | "PATCH" | "DELETE" | "POST";
  body?: unknown;
  match?: string;
  title: string;
  action: string;
  note: ReactNode;
  destructive?: boolean;
  beforeSend?: () => Promise<void>;
};
export async function send<T>(
  session: Session,
  { method, path, body, match }: Pick<Operation, "path" | "method" | "body" | "match">,
): Promise<T | undefined> {
  const response = await request(method, path, { csrf: session.csrf_token, body, match });
  const text = await response.text();
  return text ? JSON.parse(text) : undefined;
}

export function useAction(session: Session, refresh: () => void, done?: (data: unknown) => void) {
  const client = useQueryClient();
  const [op, setOp] = useState<Operation>();
  const save = useMutation({
    mutationFn: async (action: Operation) => {
      await action.beforeSend?.();
      const result = await send<unknown>(session, action);
      done?.(result);
    },
    retry: false,
    networkMode: "always", // Never defer a confirmed operation until the browser reconnects.
    gcTime: 0,
    onSuccess: async () => {
      setOp(undefined);
      refresh();
      await client.invalidateQueries({ queryKey: ["console", admin + "health/detail"] });
    },
  });
  const error = save.error;
  const conflict = error instanceof ApiError && (error.status === 412 || error.code?.endsWith("REVISION_CONFLICT"));
  const message = conflict
    ? "A newer revision is available. Reload it and review your changes before saving again."
    : error && explain(error);
  const confirm = op ? (
    <Ask
      title={op.title}
      action={op.action}
      destructive={op.destructive}
      pending={save.isPending}
      blocked={conflict}
      onCancel={() => {
        setOp(undefined);
        save.reset();
      }}
      onAction={() => save.mutate(op)}
    >
      {op.note}
      {message && <FormError>{message}</FormError>}
    </Ask>
  ) : save.isSuccess ? (
    <p role="status" className="text-sm text-emerald-600 dark:text-emerald-300">
      Request completed.
    </p>
  ) : null;
  return {
    ask: (action: Operation) => {
      save.reset();
      setOp(action);
    },
    busy: !!op || save.isPending,
    confirm,
  };
}

export function DocumentField({ label, value, set }: { label: string; value: string; set: (v: string) => void }) {
  return (
    <label className="grid gap-2 text-sm font-medium">
      {label}
      <Textarea
        rows={12}
        spellCheck={false}
        className="font-mono text-xs"
        value={value}
        onChange={(e) => set(e.target.value)}
      />
    </label>
  );
}
export function parseObject(input: string): Record<string, unknown> | null {
  try {
    const obj = JSON.parse(input);
    return obj && !Array.isArray(obj) && typeof obj === "object" ? obj : null;
  } catch {
    return null;
  }
}
