import { useMemo, type ReactNode } from 'react';
import { UiLabelsContext, resolveUiLabels, type UiLabelsInput } from './ui-labels-context';

/**
 * Host apps provide translated defaults once at the root; a component's own
 * `labels` / `aria-label` props still win. Pass a stable `labels` object
 * (memoise it): a new object re-renders every labelled component.
 */
export function UiLabelsProvider({ labels, children }: { labels: UiLabelsInput; children: ReactNode }) {
  const value = useMemo(() => resolveUiLabels(labels), [labels]);
  return <UiLabelsContext.Provider value={value}>{children}</UiLabelsContext.Provider>;
}
