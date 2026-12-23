import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { settle } from '@ui-sdk/core/testing';
import { OTPInput, OTPInputGroup, OTPInputSeparator, OTPInputSlot } from './otp-input';

afterEach(() => {
  cleanup();
});

function Code(props: Partial<React.ComponentProps<typeof OTPInput>>) {
  return (
    <OTPInput maxLength={4} aria-label="Doğrulama kodu" {...props}>
      <OTPInputGroup>
        <OTPInputSlot index={0} />
        <OTPInputSlot index={1} />
      </OTPInputGroup>
      <OTPInputSeparator />
      <OTPInputGroup>
        <OTPInputSlot index={2} />
        <OTPInputSlot index={3} />
      </OTPInputGroup>
    </OTPInput>
  );
}

const input = () => screen.getByRole('textbox', { name: 'Doğrulama kodu' }) as HTMLInputElement;
const slots = () => [...document.querySelectorAll('[data-slot="otp-input-slot"]')];

describe('OTPInput', () => {
  it('shows a typed code in its slots and reports it, then commits the full code', async () => {
    const onValueChange = vi.fn();
    const onValueCommit = vi.fn();
    render(<Code pattern="digits" onValueChange={onValueChange} onValueCommit={onValueCommit} />);
    await act(settle);

    fireEvent.input(input(), { target: { value: '48' } });
    await act(settle);
    expect(slots().map((slot) => slot.textContent)).toEqual(['4', '8', '', '']);
    expect(onValueChange.mock.lastCall?.[0]).toBe('48');
    expect(onValueCommit).not.toHaveBeenCalled();

    fireEvent.input(input(), { target: { value: '4821' } });
    await act(settle);
    expect(onValueCommit.mock.lastCall?.[0]).toBe('4821');
  });

  it('turns autofill off by default and on for an authenticator code', async () => {
    const { rerender } = render(<Code />);
    await act(settle);
    expect(input()).toHaveAttribute('autocomplete', 'off');
    expect(input()).toHaveAttribute('name', 'verification-code');

    rerender(<Code passwordManagerPolicy="allow" />);
    await act(settle);
    expect(input()).toHaveAttribute('autocomplete', 'one-time-code');
    expect(input()).toHaveAttribute('name', 'totp-code');
  });

  it('marks the input and its slots when the code is wrong', async () => {
    const { rerender } = render(<Code defaultValue="12" />);
    await act(settle);
    expect(slots()[0]).not.toHaveClass('text-destructive');

    rerender(<Code defaultValue="12" aria-invalid />);
    await act(settle);
    expect(input()).toHaveAttribute('aria-invalid', 'true');
    expect(slots().every((slot) => slot.classList.contains('text-destructive'))).toBe(true);
  });

  it('keeps the slots left to right and renders a separator between groups', async () => {
    render(<Code />);
    await act(settle);
    expect(document.querySelector('[data-slot="otp-input"]')).toHaveClass('[direction:ltr]');
    expect(document.querySelector('[data-slot="otp-input-separator"] svg')).toBeInTheDocument();
  });
});
