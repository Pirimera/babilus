import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen } from '@testing-library/react';
import { settle } from '@ui-sdk/core/testing';
import { UiLabelsProvider } from '../../labels/ui-labels';
import { resizableStorageKey } from '@ui-sdk/react/resizable';
import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from './resizable';

beforeAll(() => {
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe = () => undefined;
      unobserve = () => undefined;
      disconnect = () => undefined;
    },
  );
});

afterEach(() => {
  cleanup();
});

function renderGroup(autoSaveId?: string) {
  render(
    <UiLabelsProvider labels={{ resizePanels: 'Panelleri yeniden boyutlandır' }}>
      <ResizablePanelGroup autoSaveId={autoSaveId}>
        <ResizablePanel id="list" defaultSize={40} minSize={20}>
          <div data-testid="left" style={{ width: 2000 }}>
            wide
          </div>
        </ResizablePanel>
        <ResizableHandle />
        <ResizablePanel id="detail" defaultSize={60}>
          <div>right</div>
        </ResizablePanel>
      </ResizablePanelGroup>
    </UiLabelsProvider>,
  );
}

describe('ResizablePanel', () => {
  it('clips panel overflow so wide content does not paint scrollbars', () => {
    renderGroup();
    expect(screen.getByTestId('left').parentElement).toHaveClass('overflow-hidden');
  });

  it('lets callers override overflow through className', () => {
    render(
      <ResizablePanelGroup>
        <ResizablePanel defaultSize={100} className="overflow-visible">
          <div data-testid="child">child</div>
        </ResizablePanel>
      </ResizablePanelGroup>,
    );
    const panel = screen.getByTestId('child').parentElement;
    expect(panel).toHaveClass('overflow-visible');
    expect(panel).not.toHaveClass('overflow-hidden');
  });

  it('names the handle from host labels', async () => {
    renderGroup();
    await act(settle);
    expect(screen.getByRole('separator', { name: 'Panelleri yeniden boyutlandır' })).toHaveAttribute(
      'aria-orientation',
      'vertical',
    );
  });

  it('restores a saved layout from autoSaveId', async () => {
    localStorage.setItem(resizableStorageKey('inbox-split'), JSON.stringify({ 'list,detail': [25, 75] }));
    renderGroup('inbox-split');
    await act(settle);
    expect(document.getElementById('list')?.style.getPropertyValue('--resizable-panel-size')).toBe('25%');
    localStorage.clear();
  });
});
