import * as React from "react";

import { cn } from "@publikit/utils";

import { ScrollArea } from "../scroll-area";

export type TableProps = React.ComponentProps<"table"> & {
  /** Classes for the scroll box around the table (`className` styles the `<table>`). */
  containerClassName?: string;
};
export type TableHeaderProps = React.ComponentProps<"thead">;
export type TableBodyProps = React.ComponentProps<"tbody">;
export type TableFooterProps = React.ComponentProps<"tfoot">;
export type TableRowProps = React.ComponentProps<"tr"> & {
  /** Marks the row as selected (`data-selected`) and highlights it. */
  selected?: boolean;
};
export type TableHeadProps = React.ComponentProps<"th">;
export type TableCellProps = React.ComponentProps<"td">;
export type TableCaptionProps = React.ComponentProps<"caption">;

/** A table in a sideways-scrolling box (no OS scrollbar) that grows with its rows. */
function Table({ className, containerClassName, ...props }: TableProps) {
  return (
    <ScrollArea
      orientation="both"
      constrainContentWidth={false}
      fade="x"
      className={cn("w-full", containerClassName)}
      // Content-sized height: grow with rows; only overflow axes get overlay thumbs.
      viewportClassName="h-auto"
    >
      <table data-slot="table" className={cn("w-full caption-bottom text-sm", className)} {...props} />
    </ScrollArea>
  );
}

function TableHeader({ className, ...props }: TableHeaderProps) {
  return <thead data-slot="table-header" className={cn("[&_tr]:border-b", className)} {...props} />;
}

function TableBody({ className, ...props }: TableBodyProps) {
  return <tbody data-slot="table-body" className={cn("[&_tr:last-child]:border-0", className)} {...props} />;
}

function TableFooter({ className, ...props }: TableFooterProps) {
  return (
    <tfoot
      data-slot="table-footer"
      className={cn("border-t bg-muted/50 font-medium [&>tr]:last:border-b-0", className)}
      {...props}
    />
  );
}

function TableRow({ className, selected, ...props }: TableRowProps) {
  return (
    <tr
      data-slot="table-row"
      data-selected={selected || undefined}
      className={cn("border-b transition-colors hover:bg-muted/50 data-[selected]:bg-muted", className)}
      {...props}
    />
  );
}

function TableHead({ className, ...props }: TableHeadProps) {
  return (
    <th
      data-slot="table-head"
      className={cn(
        "h-12 px-4 text-start align-middle font-medium text-muted-foreground [&:has([role=checkbox])]:pe-0",
        className,
      )}
      {...props}
    />
  );
}

function TableCell({ className, ...props }: TableCellProps) {
  return (
    <td data-slot="table-cell" className={cn("p-4 align-middle [&:has([role=checkbox])]:pe-0", className)} {...props} />
  );
}

function TableCaption({ className, ...props }: TableCaptionProps) {
  return (
    <caption data-slot="table-caption" className={cn("mt-4 text-sm text-muted-foreground", className)} {...props} />
  );
}

export { Table, TableHeader, TableBody, TableFooter, TableHead, TableRow, TableCell, TableCaption };
