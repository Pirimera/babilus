import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { TreeSelect } from './tree-select';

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

describe('TreeSelect', () => {
  it('shows the selected label in single mode', () => {
    render(<TreeSelect options={tree} value="sports" onValueChange={vi.fn()} />);
    expect(screen.getByRole('button', { name: 'Sports' })).toBeInTheDocument();
  });

  it('selects an item and closes in single mode', async () => {
    const onValueChange = vi.fn();
    render(<TreeSelect options={tree} onValueChange={onValueChange} labels={{ placeholder: 'Pick' }} />);

    fireEvent.click(screen.getByRole('button', { name: 'Pick' }));
    fireEvent.click(await screen.findByRole('treeitem', { name: 'News' }));

    expect(onValueChange).toHaveBeenCalledWith('news');
    expect(screen.queryByRole('tree')).not.toBeInTheDocument();
  });

  it('checks items independently in multiple mode', async () => {
    const onValueChange = vi.fn();
    render(
      <TreeSelect
        selectionMode="multiple"
        options={tree}
        value={[]}
        onValueChange={onValueChange}
        labels={{ placeholder: 'Pick' }}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Pick' }));
    const news = await screen.findByRole('treeitem', { name: 'News' });
    fireEvent.click(news);
    expect(onValueChange).toHaveBeenLastCalledWith(['news']);

    const checkbox = news.querySelector('[data-slot="tree-checkbox"]');
    expect(checkbox).not.toBeNull();
    if (checkbox) fireEvent.click(checkbox);
    expect(onValueChange).toHaveBeenCalledTimes(2);
    expect(onValueChange).toHaveBeenLastCalledWith(['news']);
  });

  it('shows the selected count in multiple mode', () => {
    render(
      <TreeSelect
        selectionMode="multiple"
        options={tree}
        value={['news', 'sports']}
        onValueChange={vi.fn()}
        labels={{ selectedCount: '{count} picked' }}
      />,
    );
    expect(screen.getByRole('button', { name: '2 picked' })).toBeInTheDocument();
  });
});
