import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { SearchInput } from './search-input';

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe('SearchInput', () => {
  it('reports immediately without debounce', () => {
    const onValueChange = vi.fn();
    render(<SearchInput value="" onValueChange={onValueChange} />);
    fireEvent.input(screen.getByRole('searchbox'), { target: { value: 'hi' } });
    expect(onValueChange).toHaveBeenCalledWith('hi');
  });

  it('debounces change reporting', () => {
    vi.useFakeTimers();
    const onValueChange = vi.fn();
    render(<SearchInput value="" onValueChange={onValueChange} debounceMs={300} />);

    fireEvent.input(screen.getByRole('searchbox'), { target: { value: 'news' } });
    expect(onValueChange).not.toHaveBeenCalled();
    expect(screen.getByRole('searchbox')).toHaveValue('news');

    act(() => {
      vi.advanceTimersByTime(300);
    });
    expect(onValueChange).toHaveBeenCalledWith('news');
  });

  it('clears at once through the named clear button, bypassing the debounce', () => {
    const onValueChange = vi.fn();
    render(<SearchInput value="news" onValueChange={onValueChange} debounceMs={300} />);

    fireEvent.click(screen.getByRole('button', { name: 'Clear' }));
    expect(onValueChange).toHaveBeenCalledWith('');
  });
});
