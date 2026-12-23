import * as React from "react"
import { ScrollAreaScrollToEnd } from "@ui-sdk/react/scroll-area"
import { ArrowDownIcon } from "lucide-react"

import { cn } from "@publikit/utils"
import { useUiLabels } from "../../labels/ui-labels-context"
import { Button } from "../button"
import { ScrollArea, type ScrollAreaProps } from "../scroll-area"

type MessageScrollerProps = Omit<ScrollAreaProps, "stickToEnd" | "orientation" | "overlay"> & {
  /**
   * The button that returns to the newest message, shown while the reader is away from the
   * end. Pass `false` for none, or your own `MessageScrollerButton`.
   * @default true
   */
  scrollToEnd?: boolean | React.ReactNode
}

/**
 * The scrolling body of a chat: it opens at the newest message and follows the end while
 * messages arrive, images load or a reply streams in. Scrolling up lets go, and returning to
 * the end follows again. Give it a `key` per conversation so each one opens at its end, and a
 * `controller` (`createScrollAreaController()`) to jump to the end from outside.
 *
 * Put the messages in an element with `role="log"` and a label, so new ones are announced.
 */
function MessageScroller({
  className,
  fade = "y",
  scrollToEnd = true,
  children,
  ...props
}: MessageScrollerProps) {
  return (
    <ScrollArea
      stickToEnd
      fade={fade}
      className={cn("min-h-0", className)}
      overlay={scrollToEnd === true ? <MessageScrollerButton /> : scrollToEnd || null}
      {...props}
    >
      {children}
    </ScrollArea>
  )
}

/**
 * "Jump to latest". Inert while the view is at the end or already heading there. Its name
 * comes from `UiLabels.scrollToLatest`; pass `aria-label` to change it.
 */
function MessageScrollerButton({
  className,
  children,
  variant = "outline",
  size = "icon-sm",
  ...props
}: Omit<React.ComponentProps<typeof ScrollAreaScrollToEnd>, "render"> &
  Pick<React.ComponentProps<typeof Button>, "variant" | "size">) {
  const labels = useUiLabels()
  return (
    <ScrollAreaScrollToEnd
      aria-label={labels.scrollToLatest}
      render={<Button variant={variant} size={size} />}
      className={cn(
        "absolute inset-s-1/2 bottom-3 z-10 -translate-x-1/2 translate-y-2 rounded-full opacity-0 shadow-md transition-[translate,opacity] duration-200 data-[visible]:translate-y-0 data-[visible]:opacity-100 rtl:translate-x-1/2",
        className
      )}
      {...props}
    >
      {children ?? <ArrowDownIcon aria-hidden="true" />}
    </ScrollAreaScrollToEnd>
  )
}

export { MessageScroller, MessageScrollerButton }
export type { MessageScrollerProps }
export type MessageScrollerButtonProps = React.ComponentProps<typeof MessageScrollerButton>;
