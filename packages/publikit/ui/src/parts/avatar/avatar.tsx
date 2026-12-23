import * as React from "react";
import {
  Avatar as AvatarPrimitive,
  AvatarFallback as AvatarFallbackPrimitive,
  AvatarImage as AvatarImagePrimitive,
} from "@ui-sdk/react/avatar";

import { cn } from "@publikit/utils";

export type AvatarSize = "sm" | "default" | "lg";
export type AvatarProps = React.ComponentProps<typeof AvatarPrimitive> & {
  /** `sm` 32px, `default` 40px, `lg` 48px; the fallback text scales with it. */
  size?: AvatarSize;
};
export type AvatarImageProps = React.ComponentProps<typeof AvatarImagePrimitive>;
export type AvatarFallbackProps = React.ComponentProps<typeof AvatarFallbackPrimitive>;

const avatarSizeClassName: Record<AvatarSize, string> = {
  sm: "h-8 w-8 text-xs",
  default: "h-10 w-10 text-sm",
  lg: "h-12 w-12 text-base",
};

function Avatar({ className, size = "default", ...props }: AvatarProps) {
  return (
    <AvatarPrimitive
      data-size={size}
      className={cn("relative flex shrink-0 overflow-hidden rounded-full", avatarSizeClassName[size], className)}
      {...props}
    />
  );
}

function AvatarImage({ className, ...props }: AvatarImageProps) {
  return <AvatarImagePrimitive className={cn("aspect-square h-full w-full", className)} {...props} />;
}

function AvatarFallback({ className, ...props }: AvatarFallbackProps) {
  return (
    <AvatarFallbackPrimitive
      className={cn("flex h-full w-full items-center justify-center rounded-full bg-muted", className)}
      {...props}
    />
  );
}

export { Avatar, AvatarImage, AvatarFallback };
