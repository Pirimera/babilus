import { toast as uiSdkToast } from '@ui-sdk/react/toast';

export type ToastType = 'default' | 'success' | 'error' | 'info' | 'warning' | 'loading';

export type ToastDismissReason = 'timeout' | 'close-press' | 'swipe' | 'escape-key' | 'action' | 'imperative';

/** A button in the toast that does something, like Undo. */
export interface ToastAction {
  label: string;
  /** A returned Promise marks the action pending and dismisses the toast once it resolves. */
  onAction?: () => unknown;
  /** Makes the action a link. */
  href?: string;
  /** Whether pressing it dismisses the toast. Default: `true`. */
  dismiss?: boolean;
}

export interface ToastOptions {
  /** A toast with this id that is still showing is updated in place. */
  id?: string;
  title?: string;
  description?: string;
  type?: ToastType;
  /** Milliseconds; `Infinity` keeps it until dismissed. */
  duration?: number;
  priority?: 'polite' | 'assertive';
  action?: ToastAction;
  /** Whether the user can dismiss it. Default: `true`. */
  dismissible?: boolean;
  /** Custom content: pass `ToastCustomData`. */
  data?: unknown;
  onDismiss?: (details: { reason: ToastDismissReason; cancel: () => void }) => void;
}

type ToastMessage = string | ToastOptions;
type ShowToast = (message: ToastMessage, options?: ToastOptions) => string;
type PromiseMessage<Value> = ToastMessage | ((value: Value) => ToastMessage);

/** Shows a toast from anywhere; every call returns the toast's id. */
export interface ToastApi extends ShowToast {
  success: ShowToast;
  error: ShowToast;
  info: ShowToast;
  warning: ShowToast;
  /** Stays until updated (same `id`) or dismissed. */
  loading: ShowToast;
  promise<Value>(
    promise: Promise<Value> | (() => Promise<Value>),
    messages: { loading: ToastMessage; success?: PromiseMessage<Value>; error?: PromiseMessage<unknown> },
    options?: ToastOptions,
  ): string;
  /** Returns whether the toast was still showing. */
  update: (id: string, options: ToastMessage) => boolean;
  /** Closes one toast by id, or every toast without one. */
  dismiss: (id?: string) => void;
}

// The annotation keeps UI SDK types out of the public API: a swap stays inside this package.
export const toast: ToastApi = uiSdkToast;
