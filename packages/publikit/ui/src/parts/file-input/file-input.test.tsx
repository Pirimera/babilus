import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import {
  FileInput,
  FileInputItem,
  FileInputItemRemove,
  FileInputList,
  FileInputTrigger,
  FilePicker,
  FileTrigger,
} from './file-input';
import { createFileInputController } from '@ui-sdk/react/file-input';

const file = (name: string, type = 'text/plain') => new File(['x'], name, { type });

function pick(files: File[]) {
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  Object.defineProperty(input, 'files', { value: files, configurable: true });
  fireEvent.change(input);
}

describe('FileInput', () => {
  it('lists picked files and names each remove button', () => {
    render(
      <FileInput multiple>
        <FileInputTrigger>Browse</FileInputTrigger>
        <FileInputList aria-label="Files">
          <FileInputItem>
            {({ file: item }) => (
              <>
                <span>{item.name}</span>
                <FileInputItemRemove />
              </>
            )}
          </FileInputItem>
        </FileInputList>
      </FileInput>,
    );
    pick([file('notes.txt')]);
    expect(screen.getByText('notes.txt')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Remove notes.txt' }));
    expect(screen.queryByText('notes.txt')).toBeNull();
  });
});

describe('FileTrigger', () => {
  it('hands over accepted files, keeps nothing and reports rejected ones', () => {
    const onSelect = vi.fn();
    const onReject = vi.fn();
    render(
      <FileTrigger accept="image/*" multiple onSelect={onSelect} onReject={onReject}>
        Attach
      </FileTrigger>,
    );
    expect(screen.getByRole('button', { name: 'Attach' })).toBeTruthy();
    const image = file('a.png', 'image/png');
    pick([image, file('b.txt')]);
    expect(onSelect).toHaveBeenCalledWith([image]);
    expect(onReject).toHaveBeenCalled();
    pick([image]);
    expect(onSelect).toHaveBeenCalledTimes(2);
  });
});

describe('FilePicker', () => {
  it('opens from a controller and hands over the picked files', () => {
    const onSelect = vi.fn();
    const controller = createFileInputController();
    render(<FilePicker controller={controller} accept=".csv" onSelect={onSelect} />);
    expect(controller.open()).toBe(true);
    pick([file('people.csv', 'text/csv')]);
    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(onSelect.mock.calls[0][0].map((picked: File) => picked.name)).toEqual(['people.csv']);
    pick([file('notes.txt')]);
    expect(onSelect).toHaveBeenCalledTimes(1);
  });
});
