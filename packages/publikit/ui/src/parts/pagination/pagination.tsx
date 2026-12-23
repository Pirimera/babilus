import * as React from "react";
import {
  Pagination as PaginationPrimitive,
  PaginationEllipsis as PaginationEllipsisPrimitive,
  PaginationFirst as PaginationFirstPrimitive,
  PaginationItem as PaginationItemPrimitive,
  PaginationLast as PaginationLastPrimitive,
  PaginationLink as PaginationLinkPrimitive,
  PaginationList as PaginationListPrimitive,
  PaginationNext as PaginationNextPrimitive,
  PaginationPrevious as PaginationPreviousPrimitive,
} from "@ui-sdk/react/pagination";
import { ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight, MoreHorizontal } from "lucide-react";
import type { VariantProps } from "class-variance-authority";

import { cn } from "@publikit/utils";
import { useUiLabels } from "../../labels/ui-labels-context";
import { buttonVariants } from "../button";

type ButtonSize = VariantProps<typeof buttonVariants>["size"];

export type PaginationProps = React.ComponentProps<typeof PaginationPrimitive>;
export type PaginationListProps = React.ComponentProps<typeof PaginationListPrimitive>;
export type PaginationItemProps = React.ComponentProps<typeof PaginationItemPrimitive>;
export type PaginationLinkProps = React.ComponentProps<typeof PaginationLinkPrimitive> & { size?: ButtonSize };
export type PaginationStepProps = React.ComponentProps<typeof PaginationPreviousPrimitive> & {
  /** Visible text beside the arrow, from the `sm` breakpoint up. Default: the step's label. */
  text?: string;
};
export type PaginationPreviousProps = PaginationStepProps;
export type PaginationNextProps = PaginationStepProps;
export type PaginationFirstProps = React.ComponentProps<typeof PaginationFirstPrimitive>;
export type PaginationLastProps = React.ComponentProps<typeof PaginationLastPrimitive>;
export type PaginationEllipsisProps = React.ComponentProps<typeof PaginationEllipsisPrimitive>;

const stepClassName = "data-[disabled]:pointer-events-none data-[disabled]:opacity-50";

/**
 * Pages of a list. Give it `pageCount` (or `total` + `pageSize`) and either `page` +
 * `onPageChange` or `getHref`: with `getHref` the parts are links, without it buttons.
 * `PaginationList` hands its children the pages to show (`items`), ellipses included.
 * Named by `UiLabels.pagination.navigation`; pass `aria-label` when a page has two.
 */
function Pagination({ className, ...props }: PaginationProps) {
  const { pagination } = useUiLabels();
  return (
    <PaginationPrimitive
      aria-label={pagination.navigation}
      className={cn("mx-auto flex w-full justify-center", className)}
      {...props}
    />
  );
}

function PaginationList({ className, ...props }: PaginationListProps) {
  return <PaginationListPrimitive className={cn("flex items-center gap-0.5", className)} {...props} />;
}

function PaginationItem(props: PaginationItemProps) {
  return <PaginationItemPrimitive {...props} />;
}

/** One page. The current one is outlined and has `aria-current="page"`. */
function PaginationLink({ className, size = "icon", ...props }: PaginationLinkProps) {
  return (
    <PaginationLinkPrimitive
      className={cn(
        buttonVariants({ variant: "ghost", size }),
        "tabular-nums data-[current]:border-border data-[current]:bg-background data-[current]:shadow-xs",
        className,
      )}
      {...props}
    />
  );
}

function PaginationPrevious({ className, text, children, ...props }: PaginationPreviousProps) {
  const { pagination } = useUiLabels();
  return (
    <PaginationPreviousPrimitive
      aria-label={pagination.goToPrevious}
      className={cn(buttonVariants({ variant: "ghost", size: "default" }), stepClassName, "ps-1.5!", className)}
      {...props}
    >
      {children ?? (
        <>
          <ChevronLeft data-icon="inline-start" className="rtl:rotate-180" aria-hidden="true" />
          <span className="hidden sm:block">{text ?? pagination.previous}</span>
        </>
      )}
    </PaginationPreviousPrimitive>
  );
}

function PaginationNext({ className, text, children, ...props }: PaginationNextProps) {
  const { pagination } = useUiLabels();
  return (
    <PaginationNextPrimitive
      aria-label={pagination.goToNext}
      className={cn(buttonVariants({ variant: "ghost", size: "default" }), stepClassName, "pe-1.5!", className)}
      {...props}
    >
      {children ?? (
        <>
          <span className="hidden sm:block">{text ?? pagination.next}</span>
          <ChevronRight data-icon="inline-end" className="rtl:rotate-180" aria-hidden="true" />
        </>
      )}
    </PaginationNextPrimitive>
  );
}

function PaginationFirst({ className, children, ...props }: PaginationFirstProps) {
  const { pagination } = useUiLabels();
  return (
    <PaginationFirstPrimitive
      aria-label={pagination.goToFirst}
      className={cn(buttonVariants({ variant: "ghost", size: "icon" }), stepClassName, className)}
      {...props}
    >
      {children ?? <ChevronsLeft className="rtl:rotate-180" aria-hidden="true" />}
    </PaginationFirstPrimitive>
  );
}

function PaginationLast({ className, children, ...props }: PaginationLastProps) {
  const { pagination } = useUiLabels();
  return (
    <PaginationLastPrimitive
      aria-label={pagination.goToLast}
      className={cn(buttonVariants({ variant: "ghost", size: "icon" }), stepClassName, className)}
      {...props}
    >
      {children ?? <ChevronsRight className="rtl:rotate-180" aria-hidden="true" />}
    </PaginationLastPrimitive>
  );
}

function PaginationEllipsis({ className, children, ...props }: PaginationEllipsisProps) {
  return (
    <PaginationEllipsisPrimitive
      className={cn("flex size-8 items-center justify-center [&_svg:not([class*='size-'])]:size-4", className)}
      {...props}
    >
      {children ?? <MoreHorizontal />}
    </PaginationEllipsisPrimitive>
  );
}

export {
  Pagination,
  PaginationEllipsis,
  PaginationFirst,
  PaginationItem,
  PaginationLast,
  PaginationLink,
  PaginationList,
  PaginationNext,
  PaginationPrevious,
};
