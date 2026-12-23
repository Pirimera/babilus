import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { settle } from '@ui-sdk/core/testing';
import { Rating } from './rating';

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe('Rating', () => {
  it('selects a rating and clears it on second click', async () => {
    const onValueChange = vi.fn();
    const { rerender } = render(<Rating value={undefined} onValueChange={onValueChange} aria-label="Score" />);
    await act(settle);

    expect(screen.getByRole('radiogroup', { name: 'Score' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('radio', { name: 'Rate 3 out of 5' }));
    expect(onValueChange).toHaveBeenLastCalledWith(3);

    rerender(<Rating value={3} onValueChange={onValueChange} aria-label="Score" />);
    await act(settle);
    fireEvent.click(screen.getByRole('radio', { name: 'Rate 3 out of 5' }));
    expect(onValueChange).toHaveBeenLastCalledWith(undefined);
  });

  it('keeps the score when clearing is off', async () => {
    const onValueChange = vi.fn();
    render(<Rating value={3} clearable={false} onValueChange={onValueChange} />);
    await act(settle);
    fireEvent.click(screen.getByRole('radio', { name: 'Rate 3 out of 5' }));
    expect(onValueChange).not.toHaveBeenCalledWith(undefined);
  });

  it('uses the item label template and marks filled stars', async () => {
    render(<Rating value={2} max={3} onValueChange={vi.fn()} labels={{ item: '{value}/{max}' }} />);
    await act(settle);
    expect(screen.getByRole('radio', { name: '2/3' })).toHaveAttribute('aria-checked', 'true');
    const stars = document.querySelectorAll('[data-slot="rating-item"]');
    expect(Array.from(stars, (star) => star.hasAttribute('data-filled'))).toEqual([true, true, false]);
  });
});
