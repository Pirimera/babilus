import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { TemplateGallery, type TemplateGallerySection } from './template-gallery';

const labels = { apply: 'Use template', cancel: 'Cancel', expand: 'Expand', collapse: 'Collapse', close: 'Close' };

const sections: TemplateGallerySection[] = [
  {
    id: 'builtin',
    title: 'Built-in',
    items: [
      { id: 'news', title: 'News basic', description: 'Draft to published', icon: <span /> },
      { id: 'ops', title: 'Tasks ops', icon: <span /> },
    ],
  },
  { id: 'office', title: 'Office', items: [], emptyLabel: 'No office templates' },
  { id: 'hidden', title: 'Hidden', items: [] },
];

beforeAll(() => {
  // useIsMobile reads matchMedia, which jsdom lacks; report a desktop viewport.
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: false,
    media: query,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
});

afterEach(() => {
  cleanup();
});

describe('TemplateGallery', () => {
  it('applies the selected template only after a selection', () => {
    const onApply = vi.fn();
    render(
      <TemplateGallery
        open
        onOpenChange={vi.fn()}
        title="Templates"
        storageKey="test-template-gallery"
        sections={sections}
        onApply={onApply}
        labels={labels}
      />,
    );

    const apply = screen.getByRole('button', { name: 'Use template' });
    expect((apply as HTMLButtonElement).disabled).toBe(true);

    const card = screen.getByRole('button', { name: /News basic/ });
    fireEvent.click(card);
    expect(card.getAttribute('aria-pressed')).toBe('true');

    fireEvent.click(apply);
    expect(onApply).toHaveBeenCalledWith(expect.objectContaining({ id: 'news' }));
  });

  it('shows the empty label for empty sections that have one and hides the others', () => {
    render(
      <TemplateGallery
        open
        onOpenChange={vi.fn()}
        title="Templates"
        storageKey="test-template-gallery"
        sections={sections}
        onApply={vi.fn()}
        labels={labels}
      />,
    );

    expect(screen.getByText('No office templates')).toBeTruthy();
    expect(screen.queryByText('Hidden')).toBeNull();
  });
});
