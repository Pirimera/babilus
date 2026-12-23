import type * as React from "react";

/**
 * Narrows a part's `children` to plain nodes for wrappers that add their own
 * chrome (indicators, chevrons) around the children, so a render-state
 * function cannot be passed where it would never be called.
 */
export type WithNodeChildren<Props> = Omit<Props, "children"> & { children?: React.ReactNode };
