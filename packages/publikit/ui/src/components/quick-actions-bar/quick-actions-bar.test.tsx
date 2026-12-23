import { describe, expect, it } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { Plus } from 'lucide-react';
import { QuickActionsBar } from './quick-actions-bar';

describe('QuickActionsBar', () => {
  it('renders the host links inside a named toolbar', () => {
    render(
      <>
        <QuickActionsBar
          actions={[{ label: 'New story', href: '/stories/new', icon: Plus }]}
          renderLink={({ href, className, children, ariaLabel }) => (
            <a href={href} className={className} aria-label={ariaLabel}>
              {children}
            </a>
          )}
        />
      </>,
    );
    const toolbar = screen.getByRole('toolbar', { name: 'Quick actions' });
    expect(within(toolbar).getByRole('link', { name: 'New story' })).toHaveAttribute('href', '/stories/new');
  });
});
