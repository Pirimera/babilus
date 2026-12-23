import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { NumberInput } from './number-input';

function Controlled({ onChange }: { onChange: (value: number | null) => void }) {
  const [value, setValue] = useState<number | null>(5);
  return (
    <>
      <label htmlFor="qty">Quantity</label>
      <NumberInput
        id="qty"
        min={1}
        max={10}
        value={value}
        onValueChange={(next) => {
          setValue(next);
          onChange(next);
        }}
      />
    </>
  );
}

describe('NumberInput', () => {
  it('is named by a native label and reports typed numbers', async () => {
    const onChange = vi.fn();
    render(<Controlled onChange={onChange} />);
    const input = screen.getByLabelText('Quantity');
    expect(input).toHaveValue('5');

    await userEvent.clear(input);
    expect(onChange).toHaveBeenLastCalledWith(null);
    await userEvent.type(input, '7');
    expect(onChange).toHaveBeenLastCalledWith(7);
    expect(input).toHaveValue('7');
  });

  it('steps with the arrow keys and clamps on commit', async () => {
    const onChange = vi.fn();
    render(<Controlled onChange={onChange} />);
    const input = screen.getByLabelText('Quantity');

    input.focus();
    await userEvent.keyboard('{ArrowUp}');
    expect(onChange).toHaveBeenLastCalledWith(6);

    await userEvent.clear(input);
    await userEvent.type(input, '42');
    fireEvent.blur(input);
    expect(onChange).toHaveBeenLastCalledWith(10);
    expect(input).toHaveValue('10');
  });

  it('renders named step buttons when asked', () => {
    render(<NumberInput aria-label="Hours" stepper defaultValue={1} labels={{ increment: 'More', decrement: 'Less' }} />);
    expect(screen.getByRole('button', { name: 'More' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Less' })).toBeInTheDocument();
  });
});
