import { afterEach, describe, expect, it } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { settle } from '@ui-sdk/core/testing';
import { UiLabelsProvider } from '../../labels/ui-labels';
import { Tree, TreeItem, TreeItemLabel } from './tree';

afterEach(() => {
  cleanup();
});

function renderTree(loadChildren: () => Promise<void>) {
  render(
    <UiLabelsProvider
      labels={{
        treeLoading: (label) => `${label} yükleniyor`,
        treeLoadFailed: (label) => `${label} yüklenemedi`,
      }}
    >
      <Tree aria-label="Klasörler" loadChildren={loadChildren}>
        <TreeItem value="raporlar" branch>
          <TreeItemLabel>Raporlar</TreeItemLabel>
        </TreeItem>
      </Tree>
    </UiLabelsProvider>,
  );
}

describe('Tree', () => {
  it('announces loading and failure with the base labels', async () => {
    renderTree(() => Promise.reject(new Error('offline')));
    await act(settle);

    const item = screen.getByRole('treeitem', { name: 'Raporlar' });
    act(() => item.focus());
    fireEvent.keyDown(item, { key: 'ArrowRight' });
    await act(settle);

    expect(item).toHaveAttribute('data-failed');
    await waitFor(() =>
      expect(document.querySelector('[data-ui-sdk-announcer=""]')).toHaveTextContent('Raporlar yüklenemedi'),
    );
  });
});
