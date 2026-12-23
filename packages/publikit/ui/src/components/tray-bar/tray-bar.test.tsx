import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, fireEvent, cleanup } from '@testing-library/react';
import { TrayBar, type TrayBarItem } from './tray-bar';

afterEach(() => {
  cleanup();
});

function createTrayItem(overrides: Partial<TrayBarItem> & Pick<TrayBarItem, 'id' | 'title'>): TrayBarItem {
  return {
    status: 'idle',
    ...overrides,
  };
}

const baseProps = {
  isOpen: false,
  onToggleOpen: vi.fn(),
  onRestore: vi.fn(),
  onRemove: vi.fn(),
  onClear: vi.fn(),
};

describe('TrayBar', () => {
  it('returns null when there are no items', () => {
    const { container } = render(<TrayBar {...baseProps} items={[]} />);
    expect(container.firstChild).toBeNull();
  });

  it('renders collapsed tray with count badge and position attributes', () => {
    render(
      <TrayBar
        {...baseProps}
        items={[createTrayItem({ id: '1', title: 'One' }), createTrayItem({ id: '2', title: 'Two' })]}
        position="bottom-end"
        classNames={{ root: 'tray-root', countBadge: 'count-badge' }}
        labels={{ expandTray: 'Expand tray' }}
      />,
    );

    expect(document.querySelector('[data-slot="tray-bar"]')).toHaveAttribute(
      'data-position',
      'bottom-end',
    );
    expect(document.querySelector('[data-slot="tray-bar"]')).toHaveAttribute('data-open', 'false');
    expect(document.querySelector('[data-slot="tray-count-badge"]')).toHaveTextContent('2');
    expect(screen.getByRole('button', { name: 'Expand tray' })).toBeInTheDocument();
  });

  it('renders expanded items and clear button', () => {
    render(
      <TrayBar
        {...baseProps}
        isOpen
        items={[createTrayItem({ id: '1', title: 'Editor' })]}
        labels={{ unpinAll: 'Clear tray', collapseTray: 'Collapse tray' }}
      />,
    );

    expect(screen.getByText('Editor')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Clear tray' })).toBeInTheDocument();
    expect(screen.queryByText('1')).not.toBeInTheDocument();
  });

  it('invokes callbacks for toggle and clear', () => {
    const onToggleOpen = vi.fn();
    const onClear = vi.fn();

    render(
      <TrayBar
        {...baseProps}
        isOpen
        onToggleOpen={onToggleOpen}
        onClear={onClear}
        items={[createTrayItem({ id: '1', title: 'Item' })]}
        labels={{ unpinAll: 'Clear tray', collapseTray: 'Collapse tray' }}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Collapse tray' }));
    fireEvent.click(screen.getByRole('button', { name: 'Clear tray' }));

    expect(onToggleOpen).toHaveBeenCalledOnce();
    expect(onClear).toHaveBeenCalledOnce();
  });

  it('offsets bottom placement for mobile navigation by default', () => {
    render(
      <TrayBar
        {...baseProps}
        items={[createTrayItem({ id: '1', title: 'One' })]}
        position="bottom-end"
      />,
    );

    const root = document.querySelector('[data-slot="tray-bar"]');
    expect(root?.className).toContain('--bottom-navigation-inset');
    expect(root?.className).toContain('pointer-events-none');
    expect(root?.className).toContain('z-[1000]');
  });

  it('uses compact bottom offset when clearBottomNavigation is disabled', () => {
    render(
      <TrayBar
        {...baseProps}
        items={[createTrayItem({ id: '1', title: 'One' })]}
        position="bottom-end"
        features={{ clearBottomNavigation: false }}
      />,
    );

    const root = document.querySelector('[data-slot="tray-bar"]');
    expect(root?.className).not.toContain('--bottom-navigation-inset');
    expect(root?.className).toContain('data-[position=bottom-end]:bottom-4');
  });

  it('hides count badge when feature flag is disabled', () => {
    render(
      <TrayBar
        {...baseProps}
        items={[createTrayItem({ id: '1', title: 'One' })]}
        features={{ countBadge: false }}
      />,
    );

    expect(document.querySelector('[data-slot="tray-count-badge"]')).toBeNull();
  });

  it('shows busy indicator when status is busy', () => {
    render(
      <TrayBar
        {...baseProps}
        isOpen
        items={[createTrayItem({ id: 'a', title: 'Processing', status: 'busy' })]}
        labels={{ open: 'Open item', removeFromTray: 'Remove item', busy: 'Busy' }}
        classNames={{ itemBusyIndicator: 'busy-dot' }}
      />,
    );

    expect(screen.getByLabelText('Busy')).toHaveClass('busy-dot');
  });

  it('invokes restore and remove callbacks for tray items', () => {
    const onRestore = vi.fn();
    const onRemove = vi.fn();

    render(
      <TrayBar
        {...baseProps}
        isOpen
        onRestore={onRestore}
        onRemove={onRemove}
        items={[createTrayItem({ id: 'task-1', title: 'Task' })]}
        labels={{ open: 'Open item', removeFromTray: 'Remove item' }}
        features={{ statusIndicator: false }}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Open item' }));
    fireEvent.click(screen.getByRole('button', { name: 'Remove item' }));

    expect(onRestore).toHaveBeenCalledWith('task-1');
    expect(onRemove).toHaveBeenCalledWith('task-1');
  });

  it('limits visible items when maxVisibleItems is set', () => {
    render(
      <TrayBar
        {...baseProps}
        isOpen
        items={[
          createTrayItem({ id: '1', title: 'First' }),
          createTrayItem({ id: '2', title: 'Second' }),
          createTrayItem({ id: '3', title: 'Third' }),
        ]}
        features={{ maxVisibleItems: 2 }}
      />,
    );

    expect(screen.getByText('First')).toBeInTheDocument();
    expect(screen.getByText('Second')).toBeInTheDocument();
    expect(screen.queryByText('Third')).not.toBeInTheDocument();
  });
});
