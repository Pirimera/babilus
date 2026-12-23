import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { WorkItemCard, WorkItemCardStat } from './index';

function Icon({ className }: { className?: string }) {
  return <svg data-testid="stat-icon" className={className} />;
}

describe('WorkItemCard', () => {
  it('turns the title into the select button and reports the selection', () => {
    const onSelect = vi.fn();
    render(<WorkItemCard title="Fix login" titleLabel="TASK-2: Fix login" selected onSelect={onSelect} />);
    const button = screen.getByRole('button', { name: 'TASK-2: Fix login' });
    expect(button).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(button);
    expect(onSelect).toHaveBeenCalledOnce();
    expect(button.closest('[data-slot="work-item-card"]')).toHaveAttribute('data-selected');
    expect(button).toHaveAttribute('data-slot', 'work-item-card-control');
  });

  it('is plain text without onSelect', () => {
    render(<WorkItemCard title="Read only" />);
    expect(screen.queryByRole('button')).toBeNull();
    expect(screen.getByText('Read only')).toBeInTheDocument();
  });

  it('passes the view control props to the select button', () => {
    render(<WorkItemCard title="Card" onSelect={() => undefined} controlProps={{ 'aria-keyshortcuts': 'Shift+ArrowLeft' }} />);
    expect(screen.getByRole('button', { name: 'Card' })).toHaveAttribute('aria-keyshortcuts', 'Shift+ArrowLeft');
  });

  it('puts the select control before meta in the header, in the flow and above the select button', () => {
    const onSelect = vi.fn();
    render(
      <WorkItemCard
        title="Card"
        onSelect={onSelect}
        select={<input type="checkbox" aria-label="Select card" />}
        meta={<span>TASK-2</span>}
      />,
    );
    const checkbox = screen.getByRole('checkbox', { name: 'Select card' });
    const meta = screen.getByText('TASK-2');
    expect(checkbox.compareDocumentPosition(meta) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(checkbox.parentElement?.className).toContain('z-10');
    expect(checkbox.parentElement?.className).not.toContain('absolute');
    fireEvent.click(checkbox);
    expect(onSelect).not.toHaveBeenCalled();
  });

  it('renders actions in their own slot', () => {
    render(<WorkItemCard title="Card" onSelect={() => undefined} indicator={<span>P1</span>} actions={<button type="button">More</button>} />);
    expect(screen.getByRole('button', { name: 'More' }).closest('[data-slot="work-item-card-actions"]')).not.toBeNull();
  });

  it('leaves out the header and footer when their slots are empty', () => {
    const { container } = render(<WorkItemCard title="Card" />);
    expect(container.querySelector('.border-t')).toBeNull();
    expect(container.querySelector('.mb-2')).toBeNull();
  });

  it('drops body and stats when compact', () => {
    render(
      <WorkItemCard title="Row" density="compact" stats={<span>3 comments</span>} people={<span>AY</span>}>
        <p>Body</p>
      </WorkItemCard>,
    );
    expect(screen.queryByText('Body')).toBeNull();
    expect(screen.queryByText('3 comments')).toBeNull();
    expect(screen.getByText('AY')).toBeInTheDocument();
    expect(screen.getByText('Row').closest('[data-slot="work-item-card"]')).toHaveAttribute('data-density', 'compact');
  });
});

describe('WorkItemCardStat', () => {
  it('hides the icon and names the value for screen readers', () => {
    render(
      <WorkItemCardStat icon={Icon} label="Comments">
        4
      </WorkItemCardStat>,
    );
    expect(screen.getByTestId('stat-icon').parentElement).toHaveAttribute('aria-hidden');
    expect(screen.getByText('Comments:', { exact: false })).toHaveClass('sr-only');
  });
});
