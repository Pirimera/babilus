"use client";

import { createContext, useContext, type ComponentProps } from "react";
import {
  OTPInput as OTPInputPrimitive,
  OTPInputGroup as OTPInputGroupPrimitive,
  OTPInputSeparator as OTPInputSeparatorPrimitive,
  OTPInputSlot as OTPInputSlotPrimitive,
} from "@ui-sdk/react/otp-input";
import { Minus } from "lucide-react";

import { cn } from "@publikit/utils";

/** Whether password managers may offer to fill the code. */
export type OTPInputPasswordManagerPolicy = "block" | "allow";

const OTPInputInvalidContext = createContext(false);

type ClassName = string | undefined;
export type OTPInputProps = Omit<ComponentProps<typeof OTPInputPrimitive>, "className"> & {
  className?: ClassName;
  /**
   * `block` (default): a code from an email, with autofill off.
   * `allow`: an authenticator code, with `one-time-code` autofill.
   */
  passwordManagerPolicy?: OTPInputPasswordManagerPolicy;
};
export type OTPInputGroupProps = Omit<ComponentProps<typeof OTPInputGroupPrimitive>, "className"> & {
  className?: ClassName;
};
export type OTPInputSlotProps = Omit<ComponentProps<typeof OTPInputSlotPrimitive>, "className"> & {
  className?: ClassName;
};
export type OTPInputSeparatorProps = Omit<
  ComponentProps<typeof OTPInputSeparatorPrimitive>,
  "className"
> & { className?: ClassName };

/** Pass `aria-invalid` (as on every other control) to mark the code wrong; the slots turn red. */
function OTPInput({
  className,
  passwordManagerPolicy = "block",
  autoComplete,
  name,
  "aria-invalid": ariaInvalid,
  ...props
}: OTPInputProps) {
  const invalid = ariaInvalid === true || ariaInvalid === "true";
  const allowPasswordManager = passwordManagerPolicy === "allow";

  // `block` cannot yet set the attributes that hide password manager widgets
  // (`data-1p-ignore`, `data-lpignore`, `data-bwignore`, `data-form-type`):
  // UI SDK does not pass them to its input (vercel-labs/ui#1777).
  return (
    <OTPInputInvalidContext.Provider value={invalid}>
      <OTPInputPrimitive
        aria-invalid={ariaInvalid}
        autoComplete={autoComplete ?? (allowPasswordManager ? "one-time-code" : "off")}
        name={name ?? (allowPasswordManager ? "totp-code" : "verification-code")}
        // A code reads left to right in every locale: slot 0 stays on the
        // left in RTL too, so the slots' physical borders are intended.
        className={cn("flex items-center gap-2 [direction:ltr] data-[disabled]:opacity-50", className)}
        {...props}
      />
    </OTPInputInvalidContext.Provider>
  );
}

function OTPInputGroup({ className, ...props }: OTPInputGroupProps) {
  return <OTPInputGroupPrimitive className={cn("flex items-center", className)} {...props} />;
}

/** A code reads left to right in every locale, so slot borders are physical on purpose. */
function OTPInputSlot({ className, ...props }: OTPInputSlotProps) {
  const invalid = useContext(OTPInputInvalidContext);

  return (
    <OTPInputSlotPrimitive
      className={cn(
        "relative flex h-10 w-10 items-center justify-center border-y border-r border-input bg-background text-sm font-medium text-foreground transition-all first:rounded-l-md first:border-l last:rounded-r-md",
        "data-[active]:z-10 data-[active]:ring-2 data-[active]:ring-ring",
        "data-[fake-caret]:after:h-4 data-[fake-caret]:after:w-px data-[fake-caret]:after:animate-pulse data-[fake-caret]:after:bg-foreground data-[fake-caret]:after:content-[''] motion-reduce:after:animate-none",
        invalid &&
          "border-destructive/60 bg-destructive/5 text-destructive data-[active]:ring-destructive/50",
        className,
      )}
      {...props}
    />
  );
}

function OTPInputSeparator({ className, children, ...props }: OTPInputSeparatorProps) {
  return (
    <OTPInputSeparatorPrimitive
      className={cn("flex items-center [&_svg:not([class*='size-'])]:size-4", className)}
      {...props}
    >
      {children ?? <Minus aria-hidden="true" />}
    </OTPInputSeparatorPrimitive>
  );
}

export { OTPInput, OTPInputGroup, OTPInputSlot, OTPInputSeparator };
