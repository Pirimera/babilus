import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { Cascader } from './cascader';

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

const tree = [
  {
    value: 'news',
    label: 'News',
    children: [{ value: 'sports', label: 'Sports' }],
  },
];

describe('Cascader', () => {
  it('renders the committed path in the trigger', () => {
    render(<Cascader options={tree} value="sports" onValueChange={vi.fn()} />);
    expect(screen.getByRole('button', { name: 'News > Sports' })).toBeInTheDocument();
  });

  it('falls back to the placeholder', () => {
    render(<Cascader options={tree} onValueChange={vi.fn()} labels={{ placeholder: 'Pick' }} />);
    expect(screen.getByRole('button', { name: 'Pick' })).toBeInTheDocument();
  });

  it('commits a leaf chosen from a submenu', async () => {
    const onValueChange = vi.fn();
    render(<Cascader options={tree} onValueChange={onValueChange} labels={{ placeholder: 'Pick' }} />);

    fireEvent.click(screen.getByRole('button', { name: 'Pick' }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'News' }));
    fireEvent.click(await screen.findByRole('menuitemradio', { name: 'Sports' }));

    expect(onValueChange).toHaveBeenCalledWith('sports');
  });
});
