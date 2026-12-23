import * as React from "react";
import {
  ScrollArea as ScrollAreaPrimitive,
  ScrollAreaContent,
  ScrollAreaCorner,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
  type ScrollAreaType,
} from "@ui-sdk/react/scroll-area";

import { cn } from "@publikit/utils";

/** `data-slot` of the scrollable viewport, for app scroll helpers. */
export const SCROLL_AREA_VIEWPORT_SLOT = "scroll-area-viewport";

/** `data-slot` of each overlay scrollbar. */
export const SCROLL_AREA_SCROLLBAR_SLOT = "scroll-area-scrollbar";


export type ScrollAreaScrollbarVisibility = "overlay" | "hidden" | "always";

export type ScrollAreaOrientation = "vertical" | "horizontal" | "both";

/**
 * `scroll-fade` utility on the viewport. `true` follows `orientation`; with `both` it fades the
 * vertical edges (a mask fades one axis), so pass `"x"` for a sideways-first pane.
 */
export type ScrollAreaFade = boolean | "x" | "y" | "t" | "b" | "s" | "e";

function scrollFadeClassName(
  fade: ScrollAreaFade | undefined,
  orientation: ScrollAreaOrientation,
): string | undefined {
  if (fade === undefined || fade === false) {
    return undefined;
  }
  if (fade === true) {
    switch (orientation) {
      case "horizontal":
        return "scroll-fade-x";
      case "vertical":
      case "both":
        return "scroll-fade";
      default: {
        const exhaustive: never = orientation;
        return exhaustive;
      }
    }
  }
  switch (fade) {
    case "x":
      return "scroll-fade-x";
    case "y":
      return "scroll-fade-y";
    case "t":
      return "scroll-fade-t";
    case "b":
      return "scroll-fade-b";
    case "s":
      return "scroll-fade-s";
    case "e":
      return "scroll-fade-e";
    default: {
      const exhaustive: never = fade;
      return exhaustive;
    }
  }
}

type ScrollAreaProps = Omit<React.ComponentProps<typeof ScrollAreaPrimitive>, "type" | "children"> & {
  children?: React.ReactNode;
  /**
   * Keeps the content from growing to its widest child, so narrow side panes
   * (properties / layers) wrap instead of being clipped by the root.
   * Set `false` when horizontal overflow scrolling of intrinsic-width content is desired.
   * @default true
   */
  constrainContentWidth?: boolean;
  /**
   * Overlay: thumb on hover/scroll (default). Hidden: no thumb, still scrollable.
   * Always: thumb stays visible while the viewport overflows.
   */
  scrollbar?: ScrollAreaScrollbarVisibility;
  /**
   * Which axes scroll and get an overlay scrollbar. Vertical panes stay `vertical`.
   * Boards that pan sideways use `horizontal` or `both`.
   * @default "vertical"
   */
  orientation?: ScrollAreaOrientation;
  /**
   * Apply the `scroll-fade` utility on the viewport (the overflow node).
   * Default on. `true` maps to `scroll-fade-x` for `horizontal`, else `scroll-fade`.
   * Pass `false` for canvas / timeline / map pan, or sticky chrome still inside the scroller.
   */
  fade?: ScrollAreaFade;
  /** Ref to the scrollable viewport node (scrollTop / restoration / virtualizers). */
  viewportRef?: React.Ref<HTMLDivElement>;
  viewportClassName?: string;
  contentClassName?: string;
  /**
   * Rendered over the viewport, outside the scrolling content: a jump-to-latest button, a
   * floating toolbar. It stays put while the content scrolls under it.
   */
  overlay?: React.ReactNode;
};

/** Clips the axis the pane does not scroll, so it never shows an OS bar or pans by accident. */
function viewportOverflowStyle(orientation: ScrollAreaOrientation): React.CSSProperties | undefined {
  switch (orientation) {
    case "vertical":
      return { overflowX: "hidden" };
    case "horizontal":
      return { overflowY: "hidden" };
    case "both":
      return undefined;
    default: {
      const exhaustive: never = orientation;
      return exhaustive;
    }
  }
}

function scrollAreaType(visibility: Exclude<ScrollAreaScrollbarVisibility, "hidden">): ScrollAreaType {
  switch (visibility) {
    case "overlay":
      return "hover";
    case "always":
      return "auto";
    default: {
      const exhaustive: never = visibility;
      return exhaustive;
    }
  }
}

function ScrollArea({
  className,
  children,
  constrainContentWidth = true,
  scrollbar = "overlay",
  orientation = "vertical",
  fade = true,
  viewportRef,
  viewportClassName,
  contentClassName,
  overlay,
  ...props
}: ScrollAreaProps) {
  return (
    <ScrollAreaPrimitive
      type={scrollbar === "hidden" ? undefined : scrollAreaType(scrollbar)}
      className={cn("relative min-w-0 overflow-hidden", className)}
      {...props}
    >
      <ScrollAreaViewport
        ref={viewportRef}
        style={viewportOverflowStyle(orientation)}
        className={cn(
          "h-full w-full min-w-0 rounded-[inherit]",
          'no-scrollbar',
          scrollFadeClassName(fade, orientation),
          viewportClassName,
        )}
      >
        <ScrollAreaContent className={cn("w-full", constrainContentWidth ? "min-w-0" : "min-w-full", contentClassName)}>
          {children}
        </ScrollAreaContent>
      </ScrollAreaViewport>
      {scrollbar !== "hidden" ? (
        <>
          {orientation !== "horizontal" ? <ScrollBar orientation="vertical" /> : null}
          {orientation !== "vertical" ? <ScrollBar orientation="horizontal" /> : null}
          {orientation === "both" ? <ScrollAreaCorner /> : null}
        </>
      ) : null}
      {overlay}
    </ScrollAreaPrimitive>
  );
}

type ScrollBarProps = React.ComponentProps<typeof ScrollAreaScrollbar>;

function ScrollBar({ className, orientation = "vertical", ...props }: ScrollBarProps) {
  return (
    <ScrollAreaScrollbar
      orientation={orientation}
      className={cn(
        "flex touch-none select-none opacity-0 transition-opacity data-[visible]:opacity-100 data-[scrolling]:duration-0",
        orientation === "vertical" && "h-full w-2.5 px-[3px] py-px",
        orientation === "horizontal" && "h-2.5 flex-col px-px py-[3px]",
        className,
      )}
      {...props}
    >
      <ScrollAreaThumb className="relative flex-1 rounded-full bg-border" />
    </ScrollAreaScrollbar>
  );
}

export { ScrollArea };
export type { ScrollAreaProps };
