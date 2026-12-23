import { describe, it, expect, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { CatalogCard, CatalogGrid } from './catalog-card';

describe('CatalogCard', () => {
  it('renders the shared catalog slots', () => {
    render(
      <CatalogCard
        logo={<span>L</span>}
        title="Facebook"
        subtitle="social"
        description="Collect page metrics"
        badge={<span>Active</span>}
        footer="facebook"
        onClick={vi.fn()}
      />,
    );

    expect(screen.getByRole('heading', { name: 'Facebook' })).toBeTruthy();
    expect(screen.getByText('social')).toBeTruthy();
    expect(screen.getByText('Collect page metrics')).toBeTruthy();
    expect(screen.getByText('Active')).toBeTruthy();
    expect(screen.getByText('facebook')).toBeTruthy();
  });

  it('opens from the title button but not from its actions', () => {
    const onClick = vi.fn();
    const onAction = vi.fn();
    render(
      <CatalogCard
        logo={<span>L</span>}
        title="Facebook"
        onClick={onClick}
        actions={<button type="button" onClick={onAction}>Sync</button>}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Sync' }));
    expect(onAction).toHaveBeenCalledTimes(1);
    expect(onClick).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Facebook' }));
    expect(onClick).toHaveBeenCalledTimes(1);
  });

  it('lets the logo fill the logo cell', () => {
    const { container } = render(
      <CatalogCard logo={<img alt="Facebook" src="/fb.jpg" />} title="Facebook" />,
    );

    const cell = container.querySelector('.h-12.w-12');
    expect(cell?.className).toContain('[&_img]:size-full');
    expect(cell?.className).not.toContain('p-2.5');
  });

  it('keeps icons inset inside the logo cell', () => {
    const { container } = render(
      <CatalogCard logo={<svg data-testid="icon" />} logoFit="icon" title="Slack" />,
    );

    const cell = container.querySelector('.h-12.w-12');
    expect(cell?.className).toContain('p-2.5');
    expect(cell?.className).toContain('[&_svg]:size-7');
    expect(cell?.className).not.toContain('[&_img]:size-full');
  });

  it('uses the 1/2/3/4 column grid', () => {
    const { container } = render(
      <CatalogGrid>
        <div>one</div>
      </CatalogGrid>,
    );

    expect(container.firstElementChild?.className).toContain('md:grid-cols-2');
    expect(container.firstElementChild?.className).toContain('lg:grid-cols-3');
    expect(container.firstElementChild?.className).toContain('xl:grid-cols-4');
  });
});
