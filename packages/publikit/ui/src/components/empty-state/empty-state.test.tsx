import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { EmptyState } from './empty-state';

describe('EmptyState', () => {
  it('renders EmptyState message, icon and action', () => {
    render(
      <EmptyState
        message="Nothing here"
        icon={<span data-testid="icon" />}
        action={<button type="button">Create</button>}
      />,
    );
    expect(screen.getByText('Nothing here')).toBeTruthy();
    expect(screen.getByTestId('icon')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Create' })).toBeTruthy();
  });
});
