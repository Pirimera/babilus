import { render, screen } from '@testing-library/react';
import { Users } from 'lucide-react';
import { describe, expect, it } from 'vitest';
import { StatCard } from './stat-card';

describe('StatCard', () => {
  it('shows the label, the value and the description', () => {
    render(<StatCard label="Active users" value="1,284" description="Last 30 days" />);
    expect(screen.getByText('Active users')).toBeInTheDocument();
    expect(screen.getByText('1,284')).toBeInTheDocument();
    expect(screen.getByText('Last 30 days')).toBeInTheDocument();
  });

  it('tints the icon tile by tone and hides it from assistive tech', () => {
    const { container } = render(<StatCard label="Users" value="3" icon={Users} tone="success" />);
    const tile = container.querySelector('svg')?.parentElement;
    expect(tile).toHaveAttribute('aria-hidden');
    expect(tile).toHaveClass('bg-success/10', 'text-success');
  });

  it('reads the trend as words and colours it by sentiment', () => {
    render(
      <StatCard label="Failed" value="7" trend={{ value: '3', direction: 'up', sentiment: 'negative' }} />,
    );
    const spoken = screen.getByText('Up 3');
    expect(spoken).toHaveClass('sr-only');
    expect(spoken.parentElement).toHaveClass('text-destructive');
  });

  it('treats a falling trend as bad news unless told otherwise', () => {
    render(<StatCard label="Visits" value="90" trend={{ value: '5%', direction: 'down' }} />);
    expect(screen.getByText('Down 5%').parentElement).toHaveClass('text-destructive');
  });
});
