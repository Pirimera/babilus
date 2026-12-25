import { Button } from "@publikit/ui";
import { useEffect, useId, useRef, type ReactNode } from "react";

/** Asks for a confirmation in the page and moves the keyboard there. */
export function Ask({
  title,
  action,
  destructive,
  pending,
  blocked,
  children,
  onAction,
  onCancel,
}: {
  title: string;
  action: string;
  destructive?: boolean;
  pending?: boolean;
  /** Shown but not possible yet. */
  blocked?: boolean;
  children: ReactNode;
  onAction: () => void;
  onCancel: () => void;
}) {
  const id = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  return (
    <section aria-labelledby={id} className="grid min-w-0 gap-3 rounded-md border bg-background p-4">
      <h4 id={id} ref={heading} tabIndex={-1} className="wrap-anywhere font-semibold outline-none">
        {title}
      </h4>
      <div className="grid min-w-0 gap-3 text-sm">{children}</div>
      <div className="flex flex-wrap gap-3">
        <Button variant={destructive ? "destructive" : "default"} disabled={pending || blocked} onClick={onAction}>
          {action}
        </Button>
        <Button variant="outline" disabled={pending} onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </section>
  );
}
