/**
 * Drives a `ScrollArea` or `MessageScroller` from outside: scroll to either end, and read
 * whether the view is there. Create one per scroller (`useState(createScrollAreaController)`)
 * and pass it as `controller`.
 */
export { createScrollAreaController, type ScrollAreaController } from "@ui-sdk/react/scroll-area";
