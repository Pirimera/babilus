import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { ProgressRing } from './progress-ring';

describe('ProgressRing', () => {
  it('announces a clamped value and an indeterminate state', () => {
    const { rerender } = render(<ProgressRing value={140} label="Upload" />);
    expect(screen.getByRole('progressbar', { name: 'Upload' })).toHaveAttribute('aria-valuenow', '100');
    rerender(<ProgressRing value={null} label="Upload" />);
    expect(screen.getByRole('progressbar', { name: 'Upload' })).not.toHaveAttribute('aria-valuenow');
  });
});
