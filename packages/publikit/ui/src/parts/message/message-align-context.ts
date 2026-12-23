import { createContext, useContext } from "react"

/** The side of the thread a message sits on: `end` for the reader's own. */
export type MessageAlign = "start" | "end"

/** Set by `Message`, so the bubbles inside it follow its side without repeating `align`. */
export const MessageAlignContext = createContext<MessageAlign | null>(null)

/** The explicit `align`, else the side of the `Message` around it, else `start`. */
export function useMessageAlign(align: MessageAlign | undefined): MessageAlign {
  const inherited = useContext(MessageAlignContext)
  return align ?? inherited ?? "start"
}
