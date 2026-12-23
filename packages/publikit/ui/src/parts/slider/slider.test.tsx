import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Slider } from './slider';

describe('Slider', () => {
  it('renders one thumb per value', () => {
    const { rerender } = render(<Slider aria-label="Volume" defaultValue={40} />);
    expect(screen.getAllByRole('slider')).toHaveLength(1);

    rerender(<Slider aria-label="Range" defaultValue={[20, 80]} />);
    expect(screen.getAllByRole('slider')).toHaveLength(2);
  });
});
