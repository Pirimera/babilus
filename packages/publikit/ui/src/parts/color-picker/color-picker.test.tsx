import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import {
  ColorPicker,
  ColorPickerArea,
  ColorPickerAreaThumb,
  ColorPickerChannelInput,
  ColorPickerEyeDropper,
  ColorPickerInput,
  ColorPickerSlider,
  ColorPickerSliderThumb,
  ColorPickerSwatch,
  ColorPickerSwatches,
  ColorPickerSwatchItem,
} from './color-picker';
import { UiLabelsProvider } from '../../labels/ui-labels';

function Picker({ onValueChange }: { onValueChange?: (value: string) => void }) {
  return (
    <ColorPicker aria-label="Brand color" defaultValue="#3b82f6" onValueChange={onValueChange}>
      <ColorPickerArea>
        <ColorPickerAreaThumb />
      </ColorPickerArea>
      <ColorPickerSlider channel="hue">
        <ColorPickerSliderThumb />
      </ColorPickerSlider>
      <ColorPickerSlider channel="alpha">
        <ColorPickerSliderThumb />
      </ColorPickerSlider>
      <ColorPickerSwatch />
      <ColorPickerInput aria-label="Hex" />
      <ColorPickerChannelInput channel="hue" aria-label="Hue" />
      <ColorPickerEyeDropper />
      <ColorPickerSwatches aria-label="Presets">
        <ColorPickerSwatchItem value="#ef4444" />
        <ColorPickerSwatchItem value="#3b82f6" />
      </ColorPickerSwatches>
    </ColorPicker>
  );
}

describe('ColorPicker parts', () => {
  it('renders the SDK roles with their styling', () => {
    render(<Picker />);
    expect(screen.getByRole('group', { name: 'Brand color' })).toBeInTheDocument();
    expect(screen.getAllByRole('slider')).toHaveLength(3);
    const alpha = document.querySelector('[data-slot="color-picker-slider"][data-channel="alpha"]');
    expect(alpha?.className).toContain('data-[channel=alpha]:bg-[length:auto,8px_8px]');
    expect(screen.getByRole('listbox', { name: 'Presets' })).toBeInTheDocument();
    expect(screen.getByRole('option', { selected: true })).toHaveAttribute('data-selected');
  });

  it('commits the text input on Enter, not per keystroke', () => {
    const onValueChange = vi.fn();
    render(<Picker onValueChange={onValueChange} />);
    const input = screen.getByRole('textbox', { name: 'Hex' });
    fireEvent.change(input, { target: { value: '#22c5' } });
    expect(onValueChange).not.toHaveBeenCalled();
    fireEvent.change(input, { target: { value: '#22c55e' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(onValueChange).toHaveBeenLastCalledWith('#22c55e', expect.anything());
  });

  it('picks a preset swatch', () => {
    const onValueChange = vi.fn();
    render(<Picker onValueChange={onValueChange} />);
    fireEvent.click(screen.getAllByRole('option')[0]);
    expect(onValueChange).toHaveBeenLastCalledWith('#ef4444', expect.anything());
  });

  it('names the eyedropper from UiLabels and hides it without browser support', () => {
    render(
      <UiLabelsProvider labels={{ eyeDropper: 'Ekrandan renk seç' }}>
        <Picker />
      </UiLabelsProvider>,
    );
    const button = screen.getByRole('button', { name: 'Ekrandan renk seç', hidden: true });
    expect(button).toHaveAttribute('data-unsupported');
    expect(button.className).toContain('data-[unsupported]:hidden');
  });
});
