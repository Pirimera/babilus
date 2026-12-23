import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('@publikit/hooks', () => ({
  useIsMobile: () => false,
  useLiveTimestamp: vi.fn(),
}));

import {
  Badge,
  LiveTimestamp,
  PullToRefreshIndicator,
} from '../src/index';

describe('custom atoms', () => {
  it('renders Badge slot classNames and aria label', () => {
    render(
      <Badge
        value={105}
        variant="count"
        aria-label="Unread notifications"
        classNames={{ root: 'badge-root', content: 'badge-content' }}
      />,
    );

    const badge = screen.getByLabelText('Unread notifications');
    expect(badge.dataset.slot).toBe('badge');
    expect(badge.className).toContain('badge-root');
    expect(screen.getByText('99+').className).toContain('badge-content');
  });

  it('renders PullToRefreshIndicator with replacement icon and labels', () => {
    const Icon = ({ className }: { className?: string }) => (
      <span className={className} data-testid="refresh-icon" />
    );

    render(
      <PullToRefreshIndicator
        pullDistance={80}
        pullProgress={1}
        isRefreshing={false}
        isPulling
        labels={{ ready: 'Release now' }}
        slots={{ refreshIcon: Icon }}
        classNames={{ root: 'ptr-root', bubble: 'ptr-bubble', icon: 'ptr-icon' }}
      />,
    );

    const indicator = screen.getByRole('status');
    expect(indicator).toHaveTextContent('Release now');
    expect(indicator.dataset.slot).toBe('pull-to-refresh-indicator');
    expect(indicator.className).toContain('ptr-root');
    expect(screen.getByTestId('refresh-icon').className).toContain('ptr-icon');
  });

  it('renders LiveTimestamp with custom formatters and icon slot', () => {
    const Icon = ({ className }: { className?: string }) => (
      <span className={className} data-testid="time-icon" />
    );

    render(
      <LiveTimestamp
        date={new Date('2026-06-16T12:00:00Z')}
        showIcon
        slots={{ icon: Icon }}
        formatRelative={() => 'just now'}
        formatAbsolute={() => 'June 16, 2026'}
        classNames={{ root: 'time-root', text: 'time-text', icon: 'time-icon' }}
      />,
    );

    expect(screen.getByText('just now').dataset.slot).toBe('live-timestamp-text');
    expect(screen.getByText('just now').className).toContain('time-text');
    expect(screen.getByTestId('time-icon').className).toContain('time-icon');
  });
});
