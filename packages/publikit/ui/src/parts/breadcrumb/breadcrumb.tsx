import * as React from "react";
import { renderElement, type PartProps } from "@ui-sdk/react/primitive";
import { ChevronRight, MoreHorizontal } from "lucide-react";

import { cn } from "@publikit/utils";
import { useUiLabels } from "../../labels/ui-labels-context";

function Breadcrumb({ className, ...props }: React.ComponentProps<"nav">) {
  const { breadcrumb } = useUiLabels();
  return <nav aria-label={breadcrumb} data-slot="breadcrumb" className={cn(className)} {...props} />;
}

function BreadcrumbList({ className, ...props }: React.ComponentProps<"ol">) {
  return (
    <ol
      data-slot="breadcrumb-list"
      className={cn(
        "flex flex-wrap items-center gap-1.5 text-sm wrap-break-word text-muted-foreground",
        className,
      )}
      {...props}
    />
  );
}

function BreadcrumbItem({ className, ...props }: React.ComponentProps<"li">) {
  return (
    <li data-slot="breadcrumb-item" className={cn("inline-flex items-center gap-1", className)} {...props} />
  );
}

export type BreadcrumbLinkProps = Omit<PartProps<"a">, "className"> & { className?: string };

function BreadcrumbLink({ className, render, ...props }: BreadcrumbLinkProps) {
  return renderElement(
    "a",
    {
      ...props,
      "data-slot": "breadcrumb-link",
      className: cn("transition-colors hover:text-foreground", className),
    },
    render,
  );
}

function BreadcrumbPage({ className, ...props }: React.ComponentProps<"span">) {
  return (
    <span
      data-slot="breadcrumb-page"
      aria-current="page"
      className={cn("font-normal text-foreground", className)}
      {...props}
    />
  );
}

function BreadcrumbSeparator({ children, className, ...props }: React.ComponentProps<"li">) {
  return (
    <li
      data-slot="breadcrumb-separator"
      role="presentation"
      aria-hidden="true"
      className={cn("[&>svg]:size-3.5", className)}
      {...props}
    >
      {children ?? <ChevronRight className="rtl:rotate-180" />}
    </li>
  );
}

function BreadcrumbEllipsis({ className, ...props }: React.ComponentProps<"span">) {
  return (
    <span
      data-slot="breadcrumb-ellipsis"
      role="presentation"
      aria-hidden="true"
      className={cn("flex size-5 items-center justify-center [&>svg]:size-4", className)}
      {...props}
    >
      <MoreHorizontal />
    </span>
  );
}

export {
  Breadcrumb,
  BreadcrumbList,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbPage,
  BreadcrumbSeparator,
  BreadcrumbEllipsis,
};

export type BreadcrumbProps = React.ComponentProps<typeof Breadcrumb>;
export type BreadcrumbListProps = React.ComponentProps<typeof BreadcrumbList>;
export type BreadcrumbItemProps = React.ComponentProps<typeof BreadcrumbItem>;
export type BreadcrumbPageProps = React.ComponentProps<typeof BreadcrumbPage>;
export type BreadcrumbSeparatorProps = React.ComponentProps<typeof BreadcrumbSeparator>;
export type BreadcrumbEllipsisProps = React.ComponentProps<typeof BreadcrumbEllipsis>;
