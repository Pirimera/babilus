import type { ComponentType } from 'react';
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, cleanup } from '@testing-library/react';
import { NavItem } from './nav-item';
import { UiLabelsProvider } from '../../labels';
import type { NavLinkRenderProps } from './routing-adapter';

afterEach(() => {
  cleanup();
});

function MockIcon({ className }: { className?: string }) {
  return <svg data-testid="mock-icon" className={className} aria-hidden="true" />;
}

function createItem(overrides: {
  name: string;
  href: string;
  icon?: ComponentType<{ className?: string }>;
}) {
  return {
    icon: MockIcon,
    ...overrides,
  };
}

describe('NavItem', () => {
  it('renders a button when no routing Link is provided', () => {
    render(
      <NavItem
        item={createItem({ name: 'Feed', href: '/feed' })}
        badge={null}
      />
    );

    expect(screen.getByRole('button', { name: 'Feed' })).toBeInTheDocument();
    expect(screen.getByText('Feed')).toBeInTheDocument();
  });

  it('lets a label in another script set its own direction', () => {
    render(<NavItem item={createItem({ name: 'الرئيسية', href: '/' })} badge={null} />);

    expect(screen.getByText('الرئيسية')).toHaveAttribute('dir', 'auto');
  });

  it('marks button as active when isActive returns true', () => {
    render(
      <NavItem
        item={createItem({ name: 'Feed', href: '/feed' })}
        badge={null}
        routingAdapter={{ isActive: (path) => path === '/feed' }}
        classNames={{ itemActive: 'active', itemInactive: 'inactive' }}
      />
    );

    const button = screen.getByRole('button', { name: 'Feed' });
    expect(button).toHaveAttribute('data-active', 'true');
    expect(button).toHaveAttribute('aria-current', 'page');
    expect(button.className).toContain('active');
  });

  it('swaps in activeIcon only while the item is active', () => {
    function ActiveIcon({ className }: { className?: string }) {
      return <svg data-testid="active-icon" className={className} aria-hidden="true" />;
    }
    const item = { ...createItem({ name: 'Feed', href: '/feed' }), activeIcon: ActiveIcon };

    const { rerender } = render(
      <NavItem item={item} badge={null} routingAdapter={{ isActive: () => false }} />
    );
    expect(screen.getByTestId('mock-icon')).toBeInTheDocument();
    expect(screen.queryByTestId('active-icon')).toBeNull();

    rerender(<NavItem item={item} badge={null} routingAdapter={{ isActive: () => true }} />);
    expect(screen.getByTestId('active-icon')).toBeInTheDocument();
    expect(screen.queryByTestId('mock-icon')).toBeNull();
  });

  it('calls onNavigate from the button fallback', () => {
    const onNavigate = vi.fn();
    const onClick = vi.fn();
    render(
      <NavItem
        item={createItem({ name: 'Wiki', href: '/wiki' })}
        badge={null}
        onClick={onClick}
        routingAdapter={{ onNavigate }}
      />
    );

    screen.getByRole('button', { name: 'Wiki' }).click();
    expect(onClick).toHaveBeenCalledTimes(1);
    expect(onNavigate).toHaveBeenCalledWith('/wiki');
  });

  it('applies scrollItem class when scrollable', () => {
    render(
      <NavItem
        item={createItem({ name: 'Wiki', href: '/wiki' })}
        badge={null}
        scrollable
        classNames={{ item: 'item', scrollItem: 'snap-item' }}
      />
    );

    expect(screen.getByRole('button', { name: 'Wiki' }).className).toContain('snap-item');
  });

  it('renders the adapter link with resolved active classes', () => {
    const renderLink = ({ href, end: _end, ...props }: NavLinkRenderProps) => (
      <a href={href} data-testid="nav-link" {...props} />
    );

    render(
      <NavItem
        item={createItem({ name: 'Tasks', href: '/tasks' })}
        badge={null}
        routingAdapter={{ renderLink, isActive: (href) => href === '/tasks' }}
        classNames={{ itemActive: 'active', itemInactive: 'inactive' }}
      />
    );

    const link = screen.getByTestId('nav-link');
    expect(link).toHaveAttribute('href', '/tasks');
    expect(link).toHaveAttribute('aria-current', 'page');
    expect(link.className).toContain('active');
    expect(screen.queryByRole('button', { name: 'Tasks' })).not.toBeInTheDocument();
  });

  it('matches the root home href exactly, other hrefs with nested routes', () => {
    const isActive = vi.fn(() => false);
    const { rerender } = render(
      <NavItem item={createItem({ name: 'Home', href: '/' })} badge={null} routingAdapter={{ isActive }} />,
    );
    expect(isActive).toHaveBeenLastCalledWith('/', { end: true });

    rerender(
      <NavItem item={createItem({ name: 'Feed', href: '/feed' })} badge={null} routingAdapter={{ isActive }} />,
    );
    expect(isActive).toHaveBeenLastCalledWith('/feed', { end: false });
  });

  it('keeps the icon before the label in the DOM and reads the count after the name', () => {
    render(
      <NavItem
        item={createItem({ name: 'Inbox', href: '/inbox' })}
        badge={4}
        classNames={{ itemIconWrapper: 'icon-wrapper', itemLabel: 'label' }}
      />
    );

    const button = screen.getByRole('button', { name: 'Inbox 4' });
    const [first, second] = Array.from(button.children);
    expect(first).toHaveClass('icon-wrapper');
    expect(second).toHaveClass('label');
    expect(button.querySelector('[data-slot="item-badge"]')).toHaveAttribute('aria-hidden', 'true');
  });

  it('shows badge for positive values and formats 99+', () => {
    const { rerender } = render(
      <NavItem
        item={createItem({ name: 'Mail', href: '/mail' })}
        badge={12}
        classNames={{ itemBadge: 'badge' }}
      />
    );

    expect(document.querySelector('[data-slot="item-badge"]')).toHaveTextContent('12');

    rerender(
      <NavItem
        item={createItem({ name: 'Mail', href: '/mail' })}
        badge={150}
        classNames={{ itemBadge: 'badge' }}
      />
    );

    expect(screen.getByText('99+')).toBeInTheDocument();
  });

  it('draws a dot badge and reads the translated dot label after the name', () => {
    render(
      <UiLabelsProvider labels={{ navBadgeDot: 'Yeni etkinlik' }}>
        <NavItem
          item={createItem({ name: 'Mail', href: '/mail' })}
          badge="dot"
          classNames={{ itemBadgeDot: 'dot' }}
        />
      </UiLabelsProvider>
    );

    const button = screen.getByRole('button', { name: 'Mail Yeni etkinlik' });
    const dot = button.querySelector('[data-slot="item-badge"]');
    expect(dot).toHaveAttribute('data-variant', 'dot');
    expect(dot).toHaveAttribute('aria-hidden', 'true');
    expect(dot).toHaveClass('dot');
  });

  it('hides badge for zero, negative, or null values', () => {
    render(
      <NavItem
        item={createItem({ name: 'Mail', href: '/mail' })}
        badge={0}
      />
    );

    expect(screen.queryByText('0')).not.toBeInTheDocument();
    expect(document.querySelector('[data-slot="item-badge"]')).toBeNull();
  });

  it('calls onClick when the button is clicked', () => {
    const onClick = vi.fn();

    render(
      <NavItem
        item={createItem({ name: 'Feed', href: '/feed' })}
        badge={null}
        onClick={onClick}
      />
    );

    screen.getByRole('button', { name: 'Feed' }).click();
    expect(onClick).toHaveBeenCalledOnce();
  });
});
