"use client";

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type CSSProperties, type ReactNode } from "react";
import type { GridCell } from "@ui-sdk/core";
import { createParts } from "@ui-sdk/react/primitive";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import { cn } from "@publikit/utils";
import { Checkbox } from "../checkbox";
import { ScrollArea } from "../scroll-area";
import { createDataTableController, dataTable } from "./data-table-primitive";
import { createVirtualWindow, emptyVirtualWindow } from "../virtual-window";

const parts = createParts(dataTable, { root: "div", row: "div", columnheader: "div", cell: "div" });

const SELECT_COLUMN = "__select";

export interface DataTableColumn<T> {
  id: string;
  header: ReactNode;
  cell: (row: T) => ReactNode;
  width?: number;
  minWidth?: number;
  sortable?: boolean;
  pin?: "start" | "end";
}

export interface DataTableSort {
  id: string;
  direction: "asc" | "desc";
}

export interface DataTableLabels {
  table: string;
  selectAll: string;
  selectRow: string;
  density: string;
  densityCompact: string;
  densityRegular: string;
}

// Defaults sit with the component; hosts spread a translation over them.
// eslint-disable-next-line react-refresh/only-export-components -- constant, not a second component
export const DEFAULT_DATA_TABLE_LABELS: DataTableLabels = {
  table: "Table",
  selectAll: "Select all rows",
  selectRow: "Select row",
  density: "Density",
  densityCompact: "Compact",
  densityRegular: "Regular",
};

export type DataTableDensity = "compact" | "regular";

export interface DataTableProps<T extends { id: string }> {
  rows: readonly T[];
  columns: readonly DataTableColumn<T>[];
  sort?: readonly DataTableSort[];
  onSortChange?: (sort: DataTableSort[]) => void;
  columnOrder?: readonly string[];
  onColumnOrderChange?: (ids: string[]) => void;
  columnWidths?: Readonly<Record<string, number>>;
  onColumnWidthsChange?: (widths: Record<string, number>) => void;
  density?: DataTableDensity;
  selectedId?: string | null;
  onRowSelect?: (row: T) => void;
  selectedIds?: readonly string[];
  onSelectionChange?: (ids: string[]) => void;
  /** The element that scrolls. Without it the table scrolls itself. */
  viewport?: HTMLElement | null;
  labels?: Partial<DataTableLabels>;
  className?: string;
  getRowLabel?: (row: T) => string;
}

function arrange<T>(order: readonly string[], columns: readonly DataTableColumn<T>[], selectable: boolean): string[] {
  const pin = new Map(columns.map((column) => [column.id, column.pin]));
  const known = new Set(columns.map((column) => column.id));
  const ids = order.filter((id) => known.has(id) && id !== SELECT_COLUMN);
  for (const column of columns) {
    if (!ids.includes(column.id)) ids.push(column.id);
  }
  const start = ids.filter((id) => pin.get(id) === "start");
  const end = ids.filter((id) => pin.get(id) === "end");
  const middle = ids.filter((id) => pin.get(id) == null);
  return selectable ? [SELECT_COLUMN, ...start, ...middle, ...end] : [...start, ...middle, ...end];
}

function widthOf<T>(column: DataTableColumn<T> | undefined, widths: Readonly<Record<string, number>>): number {
  if (!column) return 40;
  return widths[column.id] ?? column.width ?? 160;
}

function offsetWithin(element: HTMLElement, ancestor: HTMLElement): number {
  let top = 0;
  let node: HTMLElement | null = element;
  while (node && node !== ancestor) {
    top += node.offsetTop;
    node = node.offsetParent as HTMLElement | null;
  }
  return top;
}

export function DataTable<T extends { id: string }>({
  rows,
  columns,
  sort = [],
  onSortChange,
  columnOrder,
  onColumnOrderChange,
  columnWidths,
  onColumnWidthsChange,
  density = "regular",
  selectedId,
  onRowSelect,
  selectedIds,
  onSelectionChange,
  viewport,
  labels: labelsProp,
  className,
  getRowLabel,
}: DataTableProps<T>) {
  const labels = labelsProp ? { ...DEFAULT_DATA_TABLE_LABELS, ...labelsProp } : DEFAULT_DATA_TABLE_LABELS;
  const selectable = onSelectionChange !== undefined;
  const [controller] = useState(createDataTableController);
  const [ownViewport, setOwnViewport] = useState<HTMLElement | null>(null);
  const scroller = viewport ?? ownViewport;
  const [fallbackOrder, setFallbackOrder] = useState<string[]>(() => columns.map((column) => column.id));
  const [fallbackWidths, setFallbackWidths] = useState<Record<string, number>>({});
  const order = arrange(columnOrder ?? fallbackOrder, columns, selectable);
  const widths = columnWidths ?? fallbackWidths;
  const byId = useMemo(() => new Map(columns.map((column) => [column.id, column])), [columns]);
  const rowHeight = density === "compact" ? 36 : 48;
  const boxRef = useRef<HTMLDivElement>(null);
  const [scrollMargin, setScrollMargin] = useState(0);
  const revealRef = useRef<(cell: GridCell) => void>(() => undefined);

  const commitOrder = useCallback((next: string[]) => {
    const arranged = arrange(next, columns, selectable);
    onColumnOrderChange?.(arranged.filter((id) => id !== SELECT_COLUMN));
    if (!columnOrder) setFallbackOrder(arranged.filter((id) => id !== SELECT_COLUMN));
  }, [columnOrder, columns, onColumnOrderChange, selectable]);

  const commitWidth = useCallback((id: string, width: number) => {
    const next = { ...widths, [id]: width };
    onColumnWidthsChange?.(next);
    if (!columnWidths) setFallbackWidths(next);
  }, [columnWidths, onColumnWidthsChange, widths]);

  const gridColumns = order.map((id) => `${id === SELECT_COLUMN ? 40 : widthOf(byId.get(id), widths)}px`).join(" ");

  const windowState = {
    count: rows.length,
    estimate: () => rowHeight,
    key: (index: number) => rows[index]?.id ?? String(index),
    keep: () => {
      const index = selectedId ? rows.findIndex((row) => row.id === selectedId) : -1;
      return index >= 0 ? [index] : [];
    },
    scrollMargin,
  };
  const [{ virtualizer, snapshot, subscribe, update }] = useState(() => createVirtualWindow(windowState, 8));
  useLayoutEffect(() => {
    update({
      count: rows.length,
      estimate: () => rowHeight,
      key: (index) => rows[index]?.id ?? String(index),
      keep: () => {
        const index = selectedId ? rows.findIndex((row) => row.id === selectedId) : -1;
        return index >= 0 ? [index] : [];
      },
      scrollMargin,
    });
  }, [update, rows, rowHeight, scrollMargin, selectedId]);
  useLayoutEffect(() => {
    if (!scroller) return undefined;
    return virtualizer.connect(scroller);
  }, [scroller, virtualizer]);
  useLayoutEffect(() => {
    const box = boxRef.current;
    if (!box || !scroller) return undefined;
    const publish = () => {
      const next = offsetWithin(box, scroller);
      setScrollMargin((current) => (current === next ? current : next));
    };
    publish();
    const observer = new ResizeObserver(publish);
    observer.observe(box);
    return () => observer.disconnect();
  }, [scroller, rows.length, density]);
  useEffect(() => {
    revealRef.current = (cell) => {
      if (!scroller || typeof scroller.scrollTo !== "function") return;
      virtualizer.scrollToIndex(Math.max(0, cell.row - 1));
    };
  }, [scroller, virtualizer]);
  const { items, size } = useSyncExternalStore(subscribe, snapshot, emptyVirtualWindow);

  const toggleSort = (id: string, shift: boolean) => {
    if (!onSortChange) return;
    const existing = sort.find((entry) => entry.id === id);
    if (!shift) {
      onSortChange([{ id, direction: existing?.direction === "asc" ? "desc" : "asc" }]);
      return;
    }
    if (!existing) {
      onSortChange([...sort, { id, direction: "asc" }]);
      return;
    }
    onSortChange(sort.map((entry) => (entry.id === id ? { ...entry, direction: entry.direction === "asc" ? "desc" : "asc" } : entry)));
  };

  const pinStyle = (id: string, index: number): CSSProperties | undefined => {
    const column = byId.get(id);
    if (id !== SELECT_COLUMN && column?.pin == null) return undefined;
    if (id === SELECT_COLUMN || column?.pin === "start") {
      const before = order.slice(0, index).reduce((sum, key) => sum + (key === SELECT_COLUMN ? 40 : widthOf(byId.get(key), widths)), 0);
      return { position: "sticky", insetInlineStart: before, zIndex: 2 };
    }
    const after = order.slice(index + 1).reduce((sum, key) => sum + widthOf(byId.get(key), widths), 0);
    return { position: "sticky", insetInlineEnd: after, zIndex: 2 };
  };

  const selected = selectedIds ?? [];
  const allSelected = selectable && rows.length > 0 && rows.every((row) => selected.includes(row.id));
  const someSelected = selectable && !allSelected && rows.some((row) => selected.includes(row.id));

  const table = (
    <parts.Root
      className={cn("w-full text-sm", className)}
      controller={controller}
      label={labels.table}
      selectedRow={selectedId ? rows.findIndex((row) => row.id === selectedId) + 1 || undefined : undefined}
      rowIds={rows.map((row) => row.id)}
      columnCount={order.length}
      order={order}
      onOrderChange={(next) => commitOrder(next)}
      value={selectable ? [...selected] : undefined}
      onValueChange={selectable ? (next) => onSelectionChange?.([...next]) : undefined}
      onActivate={(index) => {
        const row = rows[index];
        if (row) onRowSelect?.(row);
      }}
      reveal={(cell) => revealRef.current(cell)}
      columnLabel={(id) => {
        const column = byId.get(id);
        return typeof column?.header === "string" ? column.header : id;
      }}
    >
      <div className="sticky top-0 z-10 grid border-b border-border bg-card" style={{ gridTemplateColumns: gridColumns }} role="presentation">
        <parts.Row value="header" current={false} className="contents">
          {order.map((id, index) => {
            const column = byId.get(id);
            const active = sort.find((entry) => entry.id === id);
            return (
              <parts.Columnheader
                key={id}
                value={id}
                col={index}
                className="relative flex h-11 items-center bg-card px-3 text-start text-xs font-medium text-muted-foreground"
                style={pinStyle(id, index)}
                aria-sort={column?.sortable ? (active ? (active.direction === "asc" ? "ascending" : "descending") : "none") : undefined}
              >
                {id === SELECT_COLUMN ? (
                  <Checkbox
                    checked={allSelected ? true : someSelected ? "indeterminate" : false}
                    aria-label={labels.selectAll}
                    onClick={(event) => event.stopPropagation()}
                    onCheckedChange={() => controller.toggleAll()}
                  />
                ) : (
                  <>
                    {column?.sortable && onSortChange ? (
                      <button type="button" className="inline-flex items-center gap-1 hover:text-foreground" onClick={(event) => toggleSort(id, event.shiftKey)}>
                        {column.header}
                        {active ? (active.direction === "asc" ? <ArrowUp className="h-3.5 w-3.5" aria-hidden /> : <ArrowDown className="h-3.5 w-3.5" aria-hidden />) : <ArrowUpDown className="h-3.5 w-3.5 opacity-40" aria-hidden />}
                      </button>
                    ) : (
                      column?.header
                    )}
                    <span
                      aria-hidden
                      className="absolute inset-y-0 end-0 w-1 cursor-col-resize"
                      onPointerDown={(event) => {
                        event.stopPropagation();
                        event.preventDefault();
                        const handle = event.currentTarget;
                        const startX = event.clientX;
                        const start = widthOf(column, widths);
                        const rtl = handle.closest("[dir]")?.getAttribute("dir") === "rtl";
                        const min = column?.minWidth ?? 80;
                        handle.setPointerCapture(event.pointerId);
                        const move = (pointer: PointerEvent) => {
                          const delta = pointer.clientX - startX;
                          commitWidth(id, Math.max(min, Math.round(start + (rtl ? -delta : delta))));
                        };
                        const end = (pointer: PointerEvent) => {
                          move(pointer);
                          handle.removeEventListener("pointermove", move);
                          handle.removeEventListener("pointerup", end);
                        };
                        handle.addEventListener("pointermove", move);
                        handle.addEventListener("pointerup", end);
                      }}
                    />
                  </>
                )}
              </parts.Columnheader>
            );
          })}
        </parts.Row>
      </div>
      <div ref={boxRef} className="relative w-full" style={{ height: `${size}px` }}>
        {items.filter((item) => item.index < rows.length).map((item) => {
          const row = rows[item.index];
          if (!row) return null;
          return (
            <div
              key={row.id}
              data-index={item.index}
              className="absolute inset-x-0 top-0"
              style={{ transform: `translateY(${item.start}px)` }}
              ref={(element) => virtualizer.measure(item.index, element)}
            >
              <parts.Row
                value={row.id}
                current={selectedId === row.id}
                className={cn(
                  "grid border-b border-border",
                  onRowSelect && "cursor-pointer hover:bg-muted/50",
                  selectedId === row.id && "bg-primary/10",
                )}
                style={{ gridTemplateColumns: gridColumns, height: rowHeight }}
                data-view-item={row.id}
              >
                {order.map((id, index) => (
                  <parts.Cell
                    key={`${row.id}:${id}`}
                    value={`${row.id}:${id}`}
                    row={item.index + 1}
                    col={index}
                    className="flex items-center truncate px-3"
                    style={pinStyle(id, index)}
                  >
                    {id === SELECT_COLUMN ? (
                      <Checkbox
                        checked={selected.includes(row.id)}
                        aria-label={getRowLabel?.(row) ?? labels.selectRow}
                        onClick={(event) => event.stopPropagation()}
                        onCheckedChange={() => controller.toggle(row.id)}
                      />
                    ) : (
                      byId.get(id)?.cell(row)
                    )}
                  </parts.Cell>
                ))}
              </parts.Row>
            </div>
          );
        })}
      </div>
    </parts.Root>
  );

  if (viewport) return table;
  return (
    <ScrollArea viewportRef={setOwnViewport} className="h-full min-h-0" viewportClassName="h-full">
      {table}
    </ScrollArea>
  );
}

