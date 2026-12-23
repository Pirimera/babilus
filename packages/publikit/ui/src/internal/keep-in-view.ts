/**
 * Scrolls the focused handle into view once a keyboard move has rendered.
 * UI SDK's reorder behaviors move the item but leave scrolling to the
 * component, so in a list that scrolls a moved item could end up out of view.
 */
export function keepFocusInView(event: Event): void {
  if (!event.defaultPrevented) return;
  const doc = (event.currentTarget as Node | null)?.ownerDocument ?? document;
  doc.defaultView?.requestAnimationFrame(() => {
    doc.activeElement?.scrollIntoView({ block: "nearest", inline: "nearest" });
  });
}
