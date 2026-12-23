import * as React from "react";
import {
  Dialog as DialogPrimitive,
  DialogBackdrop,
  DialogClose as DialogClosePrimitive,
  DialogContent as DialogContentPrimitive,
  DialogDescription as DialogDescriptionPrimitive,
  DialogTitle as DialogTitlePrimitive,
  DialogTrigger as DialogTriggerPrimitive,
} from "@ui-sdk/react/dialog";
import { X } from "lucide-react";

import { cn } from "@publikit/utils";
import { useUiLabels } from "../../labels/ui-labels-context";
import type { WithNodeChildren } from "../../internal/node-children";
import {
  dialogBackdropClassName,
  dialogBodyClassName,
  dialogCloseButtonClassName,
  dialogSurfaceClassName,
} from "../../internal/dialog-class-names";

export type DialogProps = React.ComponentProps<typeof DialogPrimitive>;
export type DialogTriggerProps = React.ComponentProps<typeof DialogTriggerPrimitive>;
export type DialogCloseProps = React.ComponentProps<typeof DialogClosePrimitive>;
export type DialogContentProps = WithNodeChildren<React.ComponentProps<typeof DialogContentPrimitive>> & {
  showCloseButton?: boolean;
  closeButtonLabel?: string;
  /** Render the dimming backdrop. Turn it off for an `inline`, non-blocking dialog. Default: `true`. */
  showOverlay?: boolean;
};
export type DialogBodyProps = React.ComponentProps<"div">;
export type DialogHeaderProps = React.ComponentProps<"div">;
export type DialogFooterProps = React.ComponentProps<"div">;
export type DialogOverlayProps = React.ComponentProps<typeof DialogBackdrop>;
export type DialogTitleProps = React.ComponentProps<typeof DialogTitlePrimitive>;
export type DialogDescriptionProps = React.ComponentProps<typeof DialogDescriptionPrimitive>;

const Dialog = DialogPrimitive;

function DialogTrigger(props: DialogTriggerProps) {
  return <DialogTriggerPrimitive {...props} />;
}

function DialogClose(props: DialogCloseProps) {
  return <DialogClosePrimitive {...props} />;
}

function DialogOverlay({ className, ...props }: DialogOverlayProps) {
  return <DialogBackdrop data-slot="dialog-overlay" className={cn(dialogBackdropClassName, className)} {...props} />;
}

function DialogContent({
  className,
  children,
  showCloseButton = true,
  closeButtonLabel,
  showOverlay = true,
  ...props
}: DialogContentProps) {
  const labels = useUiLabels();
  return (
    <>
      {showOverlay ? <DialogOverlay /> : null}
      <DialogContentPrimitive className={cn(dialogSurfaceClassName, className)} {...props}>
        {children}
        {showCloseButton ? (
          <DialogClosePrimitive
            data-slot="dialog-close"
            className={dialogCloseButtonClassName}
          >
            <X className="h-4 w-4" aria-hidden />
            <span className="sr-only">{closeButtonLabel ?? labels.close}</span>
          </DialogClosePrimitive>
        ) : null}
      </DialogContentPrimitive>
    </>
  );
}

function DialogHeader({ className, ...props }: DialogHeaderProps) {
  return (
    <div
      data-slot="dialog-header"
      className={cn("flex shrink-0 flex-col gap-1.5 text-center sm:text-start", className)}
      {...props}
    />
  );
}

function DialogBody({ className, ...props }: DialogBodyProps) {
  return <div data-slot="dialog-body" className={cn(dialogBodyClassName, className)} {...props} />;
}

function DialogFooter({ className, ...props }: DialogFooterProps) {
  return (
    <div
      data-slot="dialog-footer"
      className={cn("flex shrink-0 flex-col-reverse gap-2 sm:flex-row sm:justify-end", className)}
      {...props}
    />
  );
}

function DialogTitle({ className, ...props }: DialogTitleProps) {
  return (
    <DialogTitlePrimitive className={cn("text-lg font-semibold leading-tight tracking-tight", className)} {...props} />
  );
}

function DialogDescription({ className, ...props }: DialogDescriptionProps) {
  return <DialogDescriptionPrimitive className={cn("text-sm text-muted-foreground", className)} {...props} />;
}

export {
  Dialog,
  DialogOverlay,
  DialogClose,
  DialogTrigger,
  DialogContent,
  DialogHeader,
  DialogBody,
  DialogFooter,
  DialogTitle,
  DialogDescription,
};
