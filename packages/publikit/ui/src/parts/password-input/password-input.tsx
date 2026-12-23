import * as React from "react";
import { Eye, EyeOff } from "lucide-react";
import {
  PasswordInput as PasswordInputPrimitive,
  PasswordInputControl,
  PasswordInputToggle,
  type PasswordInputOptions,
} from "@ui-sdk/react/password-input";

import { cn } from "@publikit/utils";
import { controlGroupStateClassName } from "../../internal/form-control-class-names";
import { useUiLabels } from "../../labels/ui-labels-context";

export interface PasswordInputLabels {
  /** Accessible name of the show / hide toggle (a pressed-state button). Default: `UiLabels.showPassword`. */
  toggle?: string;
}

type PasswordInputControlProps = Omit<
  React.ComponentProps<typeof PasswordInputControl>,
  "className" | keyof PasswordInputOptions
>;

export type PasswordInputProps = PasswordInputOptions &
  PasswordInputControlProps & {
    /** Classes for the field box (border, size). */
    className?: string;
    /** Classes for the text input inside the box. */
    inputClassName?: string;
    labels?: PasswordInputLabels;
  };

/** Password field with a show / hide toggle; hides the value again on form submit and page hide. */
function PasswordInput({
  value,
  defaultValue,
  onValueChange,
  visible,
  defaultVisible,
  onVisibleChange,
  autoComplete,
  name,
  form,
  required,
  disabled,
  readOnly,
  controller,
  debug,
  className,
  inputClassName,
  labels,
  ...controlProps
}: PasswordInputProps) {
  const baseLabels = useUiLabels();
  return (
    <PasswordInputPrimitive
      value={value}
      defaultValue={defaultValue}
      onValueChange={onValueChange}
      visible={visible}
      defaultVisible={defaultVisible}
      onVisibleChange={onVisibleChange}
      autoComplete={autoComplete}
      name={name}
      form={form}
      required={required}
      disabled={disabled}
      readOnly={readOnly}
      controller={controller}
      debug={debug}
      className={cn(
        "flex h-10 w-full items-center overflow-hidden rounded-md border border-input bg-background text-base ring-offset-background focus-within:ring-2 focus-within:ring-ring focus-within:ring-offset-2 md:text-sm",
        controlGroupStateClassName,
        className,
      )}
    >
      <PasswordInputControl
        className={cn(
          "h-full min-w-0 flex-1 bg-transparent px-3 py-2 outline-none placeholder:text-muted-foreground disabled:cursor-not-allowed",
          inputClassName,
        )}
        {...controlProps}
      />
      <PasswordInputToggle
        aria-label={labels?.toggle ?? baseLabels.showPassword}
        className="inline-flex h-full shrink-0 items-center justify-center px-3 text-muted-foreground transition-colors hover:text-foreground focus-visible:text-foreground focus-visible:outline-none data-[disabled]:pointer-events-none data-[disabled]:opacity-50 [&_svg]:size-4"
      >
        {(state) => (state.visible ? <EyeOff aria-hidden="true" /> : <Eye aria-hidden="true" />)}
      </PasswordInputToggle>
    </PasswordInputPrimitive>
  );
}

export { PasswordInput };
