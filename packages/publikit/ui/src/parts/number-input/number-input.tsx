import * as React from "react";
import { Minus, Plus } from "lucide-react";
import {
  NumberInput as NumberInputPrimitive,
  NumberInputControl,
  NumberInputDecrement,
  NumberInputGroup,
  NumberInputIncrement,
  type NumberInputOptions,
} from "@ui-sdk/react/number-input";

import { cn } from "@publikit/utils";
import { controlGroupStateClassName } from "../../internal/form-control-class-names";
import { useUiLabels } from "../../labels/ui-labels-context";

export interface NumberInputLabels {
  /** Accessible name of the increment button. Default: `UiLabels.increment`. */
  increment?: string;
  /** Accessible name of the decrement button. Default: `UiLabels.decrement`. */
  decrement?: string;
}

type NumberInputControlProps = Omit<
  React.ComponentProps<typeof NumberInputControl>,
  "className" | keyof NumberInputOptions
>;

export type NumberInputProps = NumberInputOptions &
  NumberInputControlProps & {
    /** Classes for the field box (border, size, font). */
    className?: string;
    /** Classes for the text input inside the box (e.g. text alignment). */
    inputClassName?: string;
    /** Shows decrement / increment buttons around the input. */
    stepper?: boolean;
    labels?: NumberInputLabels;
  };

const stepButtonClassName =
  "inline-flex h-full shrink-0 items-center justify-center px-2 text-muted-foreground transition-colors hover:text-foreground data-[disabled]:pointer-events-none data-[disabled]:opacity-50 [&_svg]:size-3.5";

/** Numeric field with a `number | null` value; formats and parses for the page locale. */
function NumberInput({
  value,
  defaultValue,
  onValueChange,
  onValueCommit,
  min,
  max,
  step,
  largeStep,
  smallStep,
  format,
  locale,
  wheel,
  disabled,
  readOnly,
  required,
  name,
  form,
  controller,
  debug,
  className,
  inputClassName,
  stepper = false,
  labels,
  ...controlProps
}: NumberInputProps) {
  const baseLabels = useUiLabels();
  return (
    <NumberInputPrimitive
      value={value}
      defaultValue={defaultValue}
      onValueChange={onValueChange}
      onValueCommit={onValueCommit}
      min={min}
      max={max}
      step={step}
      largeStep={largeStep}
      smallStep={smallStep}
      format={format}
      locale={locale}
      wheel={wheel}
      disabled={disabled}
      readOnly={readOnly}
      required={required}
      name={name}
      form={form}
      controller={controller}
      debug={debug}
    >
      <NumberInputGroup
        className={cn(
          "flex h-10 w-full items-center overflow-hidden rounded-md border border-input bg-background text-base ring-offset-background focus-within:ring-2 focus-within:ring-ring focus-within:ring-offset-2 md:text-sm",
          controlGroupStateClassName,
          className,
        )}
      >
        {stepper ? (
          <NumberInputDecrement aria-label={labels?.decrement ?? baseLabels.decrement} className={stepButtonClassName}>
            <Minus aria-hidden="true" />
          </NumberInputDecrement>
        ) : null}
        <NumberInputControl
          className={cn(
            "h-full min-w-0 flex-1 bg-transparent px-3 py-2 tabular-nums outline-none placeholder:text-muted-foreground disabled:cursor-not-allowed",
            stepper && "px-1 text-center",
            inputClassName,
          )}
          {...controlProps}
        />
        {stepper ? (
          <NumberInputIncrement aria-label={labels?.increment ?? baseLabels.increment} className={stepButtonClassName}>
            <Plus aria-hidden="true" />
          </NumberInputIncrement>
        ) : null}
      </NumberInputGroup>
    </NumberInputPrimitive>
  );
}

export { NumberInput };
