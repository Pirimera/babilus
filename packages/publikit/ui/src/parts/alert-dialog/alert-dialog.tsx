import * as React from "react";
import {
  AlertDialog as AlertDialogPrimitive,
  AlertDialogBackdrop,
  AlertDialogClose,
  AlertDialogContent as AlertDialogContentPrimitive,
  AlertDialogDescription as AlertDialogDescriptionPrimitive,
  AlertDialogTitle as AlertDialogTitlePrimitive,
  AlertDialogTrigger as AlertDialogTriggerPrimitive,
} from "@ui-sdk/react/alert-dialog";

import { cn } from "@publikit/utils";
import { buttonVariants } from "../button";
import { dialogBackdropClassName, dialogBodyClassName, dialogSurfaceClassName } from "../../internal/dialog-class-names";

export type AlertDialogProps = React.ComponentProps<typeof AlertDialogPrimitive>;
export type AlertDialogTriggerProps = React.ComponentProps<typeof AlertDialogTriggerPrimitive>;
export type AlertDialogContentProps = React.ComponentProps<typeof AlertDialogContentPrimitive> & {
  /** Render the dimming backdrop. Turn it off to supply your own `AlertDialogOverlay`. Default: `true`. */
  showOverlay?: boolean;
};
export type AlertDialogOverlayProps = React.ComponentProps<typeof AlertDialogBackdrop>;
export type AlertDialogHeaderProps = React.ComponentProps<"div">;
export type AlertDialogBodyProps = React.ComponentProps<"div">;
export type AlertDialogFooterProps = React.ComponentProps<"div">;
export type AlertDialogTitleProps = React.ComponentProps<typeof AlertDialogTitlePrimitive>;
export type AlertDialogDescriptionProps = React.ComponentProps<typeof AlertDialogDescriptionPrimitive>;
export type AlertDialogActionProps = React.ComponentProps<typeof AlertDialogClose> & {
  /** Button look; `destructive` for a confirm that deletes. Default `default`. */
  variant?: "default" | "destructive";
};

const AlertDialog = AlertDialogPrimitive;

function AlertDialogTrigger(props: AlertDialogTriggerProps) {
  return <AlertDialogTriggerPrimitive {...props} />;
}

function AlertDialogOverlay({ className, ...props }: AlertDialogOverlayProps) {
  return <AlertDialogBackdrop data-slot="alert-dialog-overlay" className={cn(dialogBackdropClassName, className)} {...props} />;
}

function AlertDialogContent({ className, showOverlay = true, ...props }: AlertDialogContentProps) {
  return (
    <>
      {showOverlay ? <AlertDialogOverlay /> : null}
      <AlertDialogContentPrimitive className={cn(dialogSurfaceClassName, className)} {...props} />
    </>
  );
}

function AlertDialogHeader({ className, ...props }: AlertDialogHeaderProps) {
  return (
    <div
      data-slot="alert-dialog-header"
      className={cn("flex shrink-0 flex-col gap-2 text-center sm:text-start", className)}
      {...props}
    />
  );
}

function AlertDialogBody({ className, ...props }: AlertDialogBodyProps) {
  return <div data-slot="alert-dialog-body" className={cn(dialogBodyClassName, className)} {...props} />;
}

function AlertDialogFooter({ className, ...props }: AlertDialogFooterProps) {
  return (
    <div
      data-slot="alert-dialog-footer"
      className={cn("flex shrink-0 flex-col-reverse gap-2 sm:flex-row sm:justify-end", className)}
      {...props}
    />
  );
}

function AlertDialogTitle({ className, ...props }: AlertDialogTitleProps) {
  return <AlertDialogTitlePrimitive className={cn("text-lg font-semibold", className)} {...props} />;
}

function AlertDialogDescription({ className, ...props }: AlertDialogDescriptionProps) {
  return <AlertDialogDescriptionPrimitive className={cn("text-sm text-muted-foreground", className)} {...props} />;
}

function AlertDialogAction({ className, variant = "default", ...props }: AlertDialogActionProps) {
  return <AlertDialogClose value="confirm" className={cn(buttonVariants({ variant }), className)} {...props} />;
}

function AlertDialogCancel({ className, ...props }: React.ComponentProps<typeof AlertDialogClose>) {
  return (
    <AlertDialogClose
      value="cancel"
      className={cn(buttonVariants({ variant: "outline" }), className)}
      {...props}
    />
  );
}

export {
  AlertDialog,
  AlertDialogOverlay,
  AlertDialogTrigger,
  AlertDialogContent,
  AlertDialogHeader,
  AlertDialogBody,
  AlertDialogFooter,
  AlertDialogTitle,
  AlertDialogDescription,
  AlertDialogAction,
  AlertDialogCancel,
};
