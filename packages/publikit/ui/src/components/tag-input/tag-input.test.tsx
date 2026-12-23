import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { TagInput } from './tag-input';

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe('TagInput', () => {
  it('commits on Enter and ignores duplicates', () => {
    const onValueChange = vi.fn();
    render(<TagInput value={['a']} onValueChange={onValueChange} />);
    const input = screen.getByRole('textbox');

    fireEvent.change(input, { target: { value: 'b' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(onValueChange).toHaveBeenLastCalledWith(['a', 'b']);

    onValueChange.mockClear();
    fireEvent.change(input, { target: { value: 'a' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(onValueChange).not.toHaveBeenCalled();
  });

  it('splits pasted text on the separator and removes tags', () => {
    const onValueChange = vi.fn();
    render(<TagInput value={['x']} onValueChange={onValueChange} />);

    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'y, z,' } });
    expect(onValueChange).toHaveBeenLastCalledWith(['x', 'y', 'z']);

    fireEvent.click(screen.getByRole('button', { name: 'Remove x' }));
    expect(onValueChange).toHaveBeenLastCalledWith([]);
  });
});

describe('TagInput as it is typed into', () => {
  it('leaves Enter to an input method that is composing', () => {
    const onValueChange = vi.fn();
    render(<TagInput value={[]} onValueChange={onValueChange} />);
    const input = screen.getByRole('textbox');

    fireEvent.change(input, { target: { value: 'にほん' } });
    fireEvent.keyDown(input, { key: 'Enter', isComposing: true });
    expect(onValueChange).not.toHaveBeenCalled();
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(onValueChange).toHaveBeenLastCalledWith(['にほん']);
  });

  it('splits pasted lines and keeps what was already typed', () => {
    const onValueChange = vi.fn();
    render(<TagInput value={['x']} onValueChange={onValueChange} />);
    const input = screen.getByRole('textbox');

    fireEvent.change(input, { target: { value: 'draft' } });
    fireEvent.paste(input, { clipboardData: { getData: () => 'y\r\nz,w' } });
    expect(onValueChange).toHaveBeenLastCalledWith(['x', 'draft', 'y', 'z', 'w']);
  });

  it('commits what is typed when the field is left', () => {
    const onValueChange = vi.fn();
    render(<TagInput value={[]} onValueChange={onValueChange} />);
    const input = screen.getByRole('textbox');

    fireEvent.blur(input);
    expect(onValueChange).not.toHaveBeenCalled();
    fireEvent.change(input, { target: { value: ' Breaking ' } });
    fireEvent.blur(input);
    expect(onValueChange).toHaveBeenLastCalledWith(['Breaking']);
  });

  it('takes another remove icon', () => {
    render(
      <TagInput
        value={['a']}
        onValueChange={vi.fn()}
        removeIcon={(props) => <svg data-testid="own-icon" {...props} />}
        classNames={{ removeIcon: 'size-2' }}
      />,
    );
    expect(screen.getByTestId('own-icon')).toHaveClass('size-2');
  });
});
