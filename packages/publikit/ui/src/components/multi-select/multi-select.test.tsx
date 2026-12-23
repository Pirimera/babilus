import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MultiSelect } from './multi-select';

afterEach(() => {
  cleanup();
});

describe('MultiSelect', () => {
  it('renders selected values and clears all selections', () => {
    const onValueChange = vi.fn();

    render(
      <MultiSelect
        options={['News', 'Sports', 'Culture']}
        value={['News', 'Sports', 'Culture']}
        onValueChange={onValueChange}
        labels={{ clear: 'Clear all', removeOption: 'Remove option' }}
        maxVisibleValues={2}
      />,
    );

    expect(screen.getByText('News')).toBeInTheDocument();
    expect(screen.getByText('Sports')).toBeInTheDocument();
    expect(screen.getByText('+1')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Clear all' }));

    expect(onValueChange).toHaveBeenCalledWith([]);
  });

  it('toggles options in the list', async () => {
    const onValueChange = vi.fn();

    render(
      <MultiSelect
        options={[
          { value: 'news', label: 'News' },
          { value: 'sports', label: 'Sports' },
        ]}
        value={['news']}
        onValueChange={onValueChange}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Show options' }));
    fireEvent.click(await screen.findByRole('option', { name: 'Sports' }));

    expect(onValueChange).toHaveBeenCalledWith(['news', 'sports']);
  });

  it('filters options as the user types', async () => {
    render(
      <MultiSelect options={['News', 'Sports', 'Culture']} value={[]} onValueChange={vi.fn()} />,
    );

    const input = screen.getByRole('combobox', { name: 'Select items' });
    fireEvent.input(input, { target: { value: 'spo' } });

    expect(await screen.findByRole('option', { name: 'Sports' })).toBeInTheDocument();
    expect(screen.queryByRole('option', { name: 'News' })).not.toBeInTheDocument();
  });

  it('hides checkboxes when showCheckboxes is false', async () => {
    const { baseElement } = render(
      <MultiSelect
        options={['News', 'Sports']}
        value={[]}
        onValueChange={vi.fn()}
        showCheckboxes={false}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Show options' }));

    expect(await screen.findByRole('option', { name: 'News' })).toBeInTheDocument();
    expect(baseElement.querySelector('[data-slot="combobox-item-indicator"]')).toBeNull();
  });

  it('renders a trigger icon and custom option content, still named by the label', async () => {
    const Icon = ({ className }: { className?: string }) => <svg data-testid="field-icon" className={className} />;
    render(
      <MultiSelect
        options={[{ value: 'done', label: 'Done' }]}
        value={[]}
        onValueChange={vi.fn()}
        icon={Icon}
        renderOption={(option) => <span data-testid="custom-row">{`● ${option.label}`}</span>}
      />,
    );

    expect(screen.getByTestId('field-icon').parentElement).toHaveAttribute('aria-hidden', 'true');
    fireEvent.click(screen.getByRole('button', { name: 'Show options' }));
    const option = await screen.findByRole('option', { name: /Done/ });
    expect(option).toContainElement(screen.getByTestId('custom-row'));
  });

  it('renders count display mode', () => {
    render(
      <MultiSelect
        options={['News', 'Sports']}
        value={['News', 'Sports']}
        onValueChange={vi.fn()}
        displayMode="count"
      />,
    );

    expect(screen.getByText('2 selected')).toBeInTheDocument();
  });

  it('removes a selected badge without nested buttons', () => {
    const onValueChange = vi.fn();

    render(
      <MultiSelect
        options={['News', 'Sports']}
        value={['News', 'Sports']}
        onValueChange={onValueChange}
        labels={{ removeOption: 'Remove' }}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Remove News' }));

    expect(onValueChange).toHaveBeenCalledWith(['Sports']);
  });

  it('applies pill variant and secondary badge tone by default', () => {
    const { container } = render(
      <MultiSelect
        options={['News', 'Sports']}
        value={['News']}
        onValueChange={vi.fn()}
        variant="pill"
      />,
    );

    const trigger = container.querySelector('[data-badge-tone]');
    expect(trigger).toHaveAttribute('data-variant', 'pill');
    expect(trigger).toHaveAttribute('data-badge-tone', 'secondary');
    expect(trigger?.className).toContain('rounded-full');
  });

  it('allows overriding badge tone independently of variant', () => {
    const { container } = render(
      <MultiSelect
        options={['News', 'Sports']}
        value={['News']}
        onValueChange={vi.fn()}
        variant="pill"
        badgeTone="muted"
      />,
    );

    const trigger = container.querySelector('[data-badge-tone]');
    expect(trigger).toHaveAttribute('data-badge-tone', 'muted');
  });
});
