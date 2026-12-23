import { cva } from "class-variance-authority";

/**
 * A static label. Hover and focus styles apply only when `render` makes it a link or a
 * button. Icons size to the text; wrap long text in `<span className="truncate">`.
 */
export const pillVariants = cva(
  "inline-flex max-w-full min-w-0 items-center gap-1 whitespace-nowrap rounded-full border px-2.5 py-0.5 text-xs font-semibold transition-colors [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-3 [&:is(a,button)]:outline-none [&:is(a,button)]:focus-visible:ring-2 [&:is(a,button)]:focus-visible:ring-ring [&:is(a,button)]:focus-visible:ring-offset-2",
  {
    variants: {
      variant: {
        default: "border-transparent bg-primary text-primary-foreground [&:is(a,button)]:hover:bg-primary/80",
        secondary: "border-transparent bg-secondary text-secondary-foreground [&:is(a,button)]:hover:bg-secondary/80",
        destructive: "border-transparent bg-destructive text-destructive-foreground [&:is(a,button)]:hover:bg-destructive/80",
        outline: "text-foreground [&:is(a,button)]:hover:bg-muted",
      },
    },
    defaultVariants: {
      variant: "default",
    },
  },
);
