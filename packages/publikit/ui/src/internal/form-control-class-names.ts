/**
 * State styling shared by every form primitive, so invalid, disabled and read-only look
 * the same everywhere. One selector form per state:
 * - invalid: `aria-invalid:` on the element that carries `aria-invalid` (a `Field`, a form
 *   library or the caller sets it); `has-aria-invalid:` on a box that wraps such a control.
 * - disabled / read-only: the UI SDK's `data-disabled` / `data-readonly`.
 */

/** Text-entry boxes and triggers: input, textarea, select trigger. */
export const controlStateClassName =
  "aria-invalid:border-destructive aria-invalid:focus-visible:ring-destructive/50 data-[disabled]:cursor-not-allowed data-[disabled]:opacity-50";

/** A box that wraps the actual control (number and password input). */
export const controlGroupStateClassName =
  "has-aria-invalid:border-destructive has-aria-invalid:focus-within:ring-destructive/50 data-[disabled]:cursor-not-allowed data-[disabled]:opacity-50";

/**
 * Checkbox, radio and switch. Invalid rings the control; read-only keeps full contrast but
 * drops the primary fill and the pointer, so it reads as a value, not an input.
 */
export const choiceStateClassName =
  "aria-invalid:border-destructive aria-invalid:ring-2 aria-invalid:ring-destructive/30 data-[disabled]:cursor-not-allowed data-[disabled]:opacity-50 data-[readonly]:cursor-default data-[readonly]:border-muted-foreground data-[readonly]:data-[checked]:bg-muted-foreground data-[readonly]:data-[indeterminate]:bg-muted-foreground";
