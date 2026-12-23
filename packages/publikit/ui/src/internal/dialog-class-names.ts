/** Classes shared by Dialog, AlertDialog and Drawer. Internal: not exported from the package. */

export const dialogBackdropClassName =
  "fixed inset-0 bg-black/10 select-none supports-backdrop-filter:backdrop-blur-sm transition-opacity duration-200 data-[starting-style]:opacity-0 data-[ending-style]:opacity-0 motion-reduce:transition-none";

/**
 * Centered surface shared by Dialog and AlertDialog. Content is a top-layer popover whose
 * runtime reset sets `inset: auto`, so centering needs `inset-0` + `h-fit` + `m-auto`.
 * It never grows past the viewport. Its children stack in a column: put long content in
 * a `DialogBody`, which shrinks and scrolls (no OS scrollbar) while the header, the
 * footer and the close button stay in view. Content that is not in a body makes the
 * whole surface scroll instead, close button included.
 */
export const dialogSurfaceClassName =
  "fixed inset-0 m-auto h-fit flex w-full max-w-lg max-h-[calc(100dvh-2rem)] flex-col gap-4 overflow-y-auto overscroll-contain no-scrollbar border bg-background p-6 text-foreground shadow-lg outline-none transition-[opacity,scale] duration-200 data-[starting-style]:scale-95 data-[starting-style]:opacity-0 data-[ending-style]:scale-95 data-[ending-style]:opacity-0 motion-reduce:transition-none sm:rounded-lg";

/** Scrolling middle of a dialog. The 4px bleed keeps focus rings of fields at its edges visible. */
export const dialogBodyClassName =
  "-m-1 min-h-0 flex-1 overflow-y-auto overscroll-contain scroll-fade no-scrollbar p-1";

/** Icon-only close in the inline-end corner, shared by Dialog and Drawer. */
export const dialogCloseButtonClassName =
  "absolute end-4 top-4 rounded-sm opacity-70 ring-offset-background transition-opacity hover:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 data-[disabled]:pointer-events-none";
