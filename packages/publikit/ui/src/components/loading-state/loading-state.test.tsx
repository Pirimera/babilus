import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { LoadingState } from './loading-state';

describe('LoadingState', () => {
  it('labels LoadingState for assistive tech and shows spinner text', () => {
    const { rerender } = render(<LoadingState variant="list" label="Loading items" />);
    expect(screen.getByRole('status', { name: 'Loading items' })).toBeTruthy();
    rerender(<LoadingState variant="spinner" label="Loading items" />);
    expect(screen.getByText('Loading items')).toBeTruthy();
  });
});
