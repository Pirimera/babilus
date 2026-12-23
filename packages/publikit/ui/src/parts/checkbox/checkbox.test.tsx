import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Checkbox } from './checkbox';

describe('Checkbox', () => {
  it('announces an indeterminate checkbox as mixed', () => {
    render(<Checkbox aria-label="Select all" checked="indeterminate" />);

    expect(screen.getByRole('checkbox', { name: 'Select all' })).toHaveAttribute('aria-checked', 'mixed');
  });
});
