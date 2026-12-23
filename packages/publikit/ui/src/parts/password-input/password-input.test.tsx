import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { PasswordInput } from './password-input';

describe('PasswordInput', () => {
  it('reports typed values and reveals the value through the named toggle', () => {
    const onValueChange = vi.fn();
    render(
      <>
        <label htmlFor="secret">Secret</label>
        <PasswordInput id="secret" defaultValue="" onValueChange={onValueChange} />
      </>,
    );

    const input = screen.getByLabelText('Secret');
    expect(input).toHaveAttribute('type', 'password');

    fireEvent.input(input, { target: { value: 'hunter2' } });
    expect(onValueChange).toHaveBeenLastCalledWith('hunter2', expect.anything());

    const toggle = screen.getByRole('button', { name: 'Show password' });
    expect(toggle).toHaveAttribute('aria-pressed', 'false');
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-pressed', 'true');
    expect(input).toHaveAttribute('type', 'text');
  });

  it('uses the toggle label override', () => {
    render(<PasswordInput aria-label="Token" labels={{ toggle: 'Reveal token' }} />);
    expect(screen.getByRole('button', { name: 'Reveal token' })).toBeInTheDocument();
  });
});
