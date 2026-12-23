import * as React from "react";
import { bindPersistentLayer } from "@ui-sdk/core";

export type PersistentLayerProps = React.ComponentProps<"div">;

/**
 * A fixed surface that stays above and usable over every popup and modal, like a call
 * window or an update prompt. It joins the top layer as a manual popover; the stylesheet
 * resets the browser's popover box under the utilities, so position it with `fixed` classes.
 */
export function PersistentLayer({ ref, ...props }: PersistentLayerProps) {
  const localRef = React.useRef<HTMLDivElement>(null);
  React.useImperativeHandle(ref, () => localRef.current as HTMLDivElement, []);

  React.useLayoutEffect(() => {
    const el = localRef.current;
    if (!el) return;
    el.showPopover();
    return bindPersistentLayer(el);
  }, []);

  return <div ref={localRef} popover="manual" data-slot="persistent-layer" {...props} />;
}
