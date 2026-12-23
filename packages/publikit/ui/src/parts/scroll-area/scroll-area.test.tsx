import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, render } from '@testing-library/react';
import { createRef } from 'react';
import {
  SCROLL_AREA_SCROLLBAR_SLOT,
  SCROLL_AREA_VIEWPORT_SLOT,
  ScrollArea,
} from './scroll-area';

afterEach(() => {
  cleanup();
});

describe('ScrollArea', () => {
  it('exposes a stable viewport slot and viewportRef', () => {
    const viewportRef = createRef<HTMLDivElement>();
    render(
      <ScrollArea className="h-24" viewportRef={viewportRef}>
        <div>content</div>
      </ScrollArea>,
    );

    const viewport = document.querySelector(`[data-slot="${SCROLL_AREA_VIEWPORT_SLOT}"]`);
    expect(viewport).toBeInstanceOf(HTMLElement);
    expect(viewportRef.current).toBe(viewport);
  });

  it('mounts a scrollbar when visibility is always', () => {
    render(
      <ScrollArea className="h-24" scrollbar="always">
        <div style={{ height: 400 }}>tall</div>
      </ScrollArea>,
    );

    expect(document.querySelector(`[data-slot="${SCROLL_AREA_SCROLLBAR_SLOT}"]`)).not.toBeNull();
  });

  it('does not mount a scrollbar thumb when scrollbar is hidden', () => {
    render(
      <ScrollArea className="h-24" scrollbar="hidden">
        <div style={{ height: 400 }}>tall</div>
      </ScrollArea>,
    );

    expect(document.querySelector(`[data-slot="${SCROLL_AREA_SCROLLBAR_SLOT}"]`)).toBeNull();
  });

  it('mounts only a vertical scrollbar by default', () => {
    render(
      <ScrollArea className="h-24" scrollbar="always">
        <div style={{ height: 400 }}>tall</div>
      </ScrollArea>,
    );

    const bars = document.querySelectorAll(`[data-slot="${SCROLL_AREA_SCROLLBAR_SLOT}"]`);
    expect(bars).toHaveLength(1);
  });

  it('mounts a horizontal scrollbar when orientation is horizontal', () => {
    render(
      <ScrollArea className="h-24 w-24" orientation="horizontal" scrollbar="always">
        <div style={{ width: 400 }}>wide</div>
      </ScrollArea>,
    );

    const bars = document.querySelectorAll(`[data-slot="${SCROLL_AREA_SCROLLBAR_SLOT}"]`);
    expect(bars).toHaveLength(1);
  });

  it('mounts both overlay axes when orientation is both', () => {
    render(
      <ScrollArea className="h-24 w-24" orientation="both" scrollbar="always">
        <div style={{ width: 400, height: 400 }}>both</div>
      </ScrollArea>,
    );

    expect(document.querySelectorAll(`[data-slot="${SCROLL_AREA_SCROLLBAR_SLOT}"]`)).toHaveLength(2);
  });

  it('applies scroll-fade on the viewport by default', () => {
    render(
      <ScrollArea className="h-24">
        <div>content</div>
      </ScrollArea>,
    );

    const viewport = document.querySelector(`[data-slot="${SCROLL_AREA_VIEWPORT_SLOT}"]`);
    expect(viewport?.className.split(/\s+/)).toContain('scroll-fade');
  });

  it('hides the native OS scrollbar on the viewport', () => {
    render(
      <ScrollArea className="h-24">
        <div style={{ height: 400 }}>tall</div>
      </ScrollArea>,
    );

    const viewport = document.querySelector(`[data-slot="${SCROLL_AREA_VIEWPORT_SLOT}"]`);
    expect(viewport?.className).toContain('no-scrollbar');
    // Vertical-only: clip the unused X axis so it never paints an OS bar or pans.
    expect((viewport as HTMLElement | null)?.style.overflowX).toBe('hidden');
  });

  it('omits scroll-fade when fade is false', () => {
    render(
      <ScrollArea className="h-24" fade={false}>
        <div>content</div>
      </ScrollArea>,
    );

    const viewport = document.querySelector(`[data-slot="${SCROLL_AREA_VIEWPORT_SLOT}"]`);
    expect(viewport?.className).not.toContain('scroll-fade');
  });

  it('applies scroll-fade-x when orientation is horizontal', () => {
    render(
      <ScrollArea className="h-24 w-24" orientation="horizontal">
        <div>wide</div>
      </ScrollArea>,
    );

    const viewport = document.querySelector(`[data-slot="${SCROLL_AREA_VIEWPORT_SLOT}"]`);
    expect(viewport?.className.split(/\s+/)).toContain('scroll-fade-x');
  });
});
