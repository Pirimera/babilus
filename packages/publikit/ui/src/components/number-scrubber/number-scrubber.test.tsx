import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { settle } from '@ui-sdk/core/testing';
import { describe, expect, it, vi } from 'vitest';
import { UiLabelsProvider } from '../../labels/ui-labels';
import { NumberScrubber } from './number-scrubber';

describe('NumberScrubber', () => {
  it('steps with arrow keys, ten steps with Shift, and clamps to the bounds', async () => {
    const onChange = vi.fn();
    render(<NumberScrubber aria-label="Width" value={95} min={0} max={100} step={1} onChange={onChange} />);
    await act(settle);
    const field = screen.getByRole('textbox', { name: 'Width' });

    await userEvent.type(field, '{ArrowUp}');
    expect(onChange).toHaveBeenLastCalledWith(96);

    await userEvent.type(field, '{Shift>}{ArrowUp}{/Shift}');
    expect(onChange).toHaveBeenLastCalledWith(100);
  });

  it('shows at most two decimals without grouping', async () => {
    render(<NumberScrubber aria-label="X" value={12345.678} onChange={vi.fn()} />);
    await act(settle);
    expect(screen.getByRole('textbox', { name: 'X' })).toHaveValue('12345.68');
  });

  it('names the spinners from host labels', async () => {
    const onChange = vi.fn();
    render(
      <UiLabelsProvider labels={{ increment: 'Artır', decrement: 'Azalt' }}>
        <NumberScrubber aria-label="Y" value={2} onChange={onChange} />
      </UiLabelsProvider>,
    );
    await act(settle);
    await userEvent.click(screen.getByRole('button', { name: 'Azalt' }));
    expect(onChange).toHaveBeenLastCalledWith(1);
    expect(screen.getByRole('button', { name: 'Artır' })).toBeInTheDocument();
  });
});
