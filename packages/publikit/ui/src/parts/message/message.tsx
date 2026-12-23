import * as React from "react"
import { mergeProps, renderElement, type PartProps } from "@ui-sdk/react/primitive"

import { cn } from "@publikit/utils"
import { MessageAlignContext, type MessageAlign } from "./message-align-context"

function MessageGroup({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="message-group"
      className={cn("flex min-w-0 flex-col gap-2", className)}
      {...props}
    />
  )
}

/**
 * One row of a thread: avatar, then header, bubbles and footer. `align="end"` is the reader's
 * own side, and the bubbles inside follow it. `highlighted` marks the row a jump landed on.
 * Give it `tabIndex={-1}` when it holds `BubbleActions`, so a tap reveals them on touch.
 */
function Message({
  className,
  align = "start",
  highlighted = false,
  render,
  ...props
}: PartProps<"div"> & { align?: MessageAlign; highlighted?: boolean }) {
  return (
    <MessageAlignContext.Provider value={align}>
      {renderElement(
        "div",
        mergeProps(
          {
            "data-slot": "message",
            "data-align": align,
            "data-highlighted": highlighted ? "" : undefined,
            className: cn(
              "group/message relative flex w-full min-w-0 gap-2 rounded-lg text-sm outline-none transition-[background-color,box-shadow] duration-500 data-[align=end]:flex-row-reverse data-[highlighted]:bg-primary/10 data-[highlighted]:ring-2 data-[highlighted]:ring-primary/30",
              className
            ),
          },
          props
        ),
        render
      )}
    </MessageAlignContext.Provider>
  )
}

/**
 * Sits at the bottom of the last bubble and keeps its width when empty, so a run of messages
 * from one sender lines up under a single avatar. With a footer, it rises by the footer's line
 * (`leading-4`) plus the content gap (`gap-1`), so both stay in step.
 */
function MessageAvatar({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="message-avatar"
      className={cn(
        "flex w-8 shrink-0 items-center justify-center self-end group-has-data-[slot=message-footer]/message:mb-[calc(--spacing(4)+--spacing(1))]",
        className
      )}
      {...props}
    />
  )
}

function MessageContent({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="message-content"
      className={cn(
        "flex w-full min-w-0 flex-col gap-1 wrap-break-word group-data-[align=end]/message:items-end",
        className
      )}
      {...props}
    />
  )
}

/** Header and footer indent a little (`px-1`) so their text sits inside the bubble's rounded corner. */
function MessageHeader({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="message-header"
      className={cn(
        "flex max-w-full min-w-0 items-center gap-2 px-1 text-xs font-medium text-muted-foreground group-has-data-[variant=ghost]/message:px-0",
        className
      )}
      {...props}
    />
  )
}

function MessageFooter({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="message-footer"
      className={cn(
        "flex max-w-full min-w-0 items-center gap-1.5 px-1 text-xs leading-4 text-muted-foreground group-has-data-[variant=ghost]/message:px-0 group-data-[align=end]/message:justify-end",
        className
      )}
      {...props}
    />
  )
}

export {
  MessageGroup,
  Message,
  MessageAvatar,
  MessageContent,
  MessageFooter,
  MessageHeader,
}

export type { MessageAlign }
export type MessageGroupProps = React.ComponentProps<typeof MessageGroup>;
export type MessageProps = React.ComponentProps<typeof Message>;
export type MessageAvatarProps = React.ComponentProps<typeof MessageAvatar>;
export type MessageContentProps = React.ComponentProps<typeof MessageContent>;
export type MessageFooterProps = React.ComponentProps<typeof MessageFooter>;
export type MessageHeaderProps = React.ComponentProps<typeof MessageHeader>;
