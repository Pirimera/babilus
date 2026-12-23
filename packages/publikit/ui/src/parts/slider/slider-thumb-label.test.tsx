import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Slider } from './slider';

describe('Slider thumbLabel', () => {
  it('names a single thumb', () => {
    render(<Slider defaultValue={40} thumbLabel="Volume" />);
    expect(screen.getByRole('slider', { name: 'Volume' })).toBeInTheDocument();
  });

  it('names each thumb of a range', () => {
    render(
      <Slider aria-label="Price" defaultValue={[10, 90]} thumbLabel={(index) => (index === 0 ? 'Minimum' : 'Maximum')} />,
    );
    expect(screen.getByRole('group', { name: 'Price' })).toBeInTheDocument();
    expect(screen.getByRole('slider', { name: 'Minimum' })).toBeInTheDocument();
    expect(screen.getByRole('slider', { name: 'Maximum' })).toBeInTheDocument();
  });
});
