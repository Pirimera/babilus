import { afterEach, describe, expect, it } from 'vitest';
import { act, cleanup, render, screen } from '@testing-library/react';
import { UiLabelsProvider } from '../../labels/ui-labels';
import {
  ImageCropper,
  ImageCropperHandle,
  ImageCropperImage,
  ImageCropperSelection,
  ImageCropperViewport,
} from './image-cropper';

afterEach(() => {
  cleanup();
});

const HANDLE_NAMES = { nw: 'Sol üst köşe', se: 'Sağ alt köşe' } as const;

async function renderCropper(selectionLabel?: string) {
  render(
    <UiLabelsProvider
      labels={{
        cropArea: 'Kırpma alanı',
        cropHandle: (position) => (position === 'nw' || position === 'se' ? HANDLE_NAMES[position] : position),
      }}
    >
      <ImageCropper aria-label="Fotoğraf" src="data:image/png;base64,AAAA" aspectRatio={1}>
        <ImageCropperViewport>
          <ImageCropperImage alt="Fotoğraf" />
          <ImageCropperSelection aria-label={selectionLabel} />
          <ImageCropperHandle position="nw" />
          <ImageCropperHandle position="se" />
        </ImageCropperViewport>
      </ImageCropper>
    </UiLabelsProvider>,
  );
  const image = screen.getByAltText('Fotoğraf') as HTMLImageElement;
  Object.defineProperty(image, 'naturalWidth', { configurable: true, value: 400 });
  Object.defineProperty(image, 'naturalHeight', { configurable: true, value: 300 });
  await act(async () => {
    image.dispatchEvent(new Event('load'));
    await Promise.resolve();
  });
}

describe('ImageCropper', () => {
  it('names the selection and each handle from the base labels', async () => {
    await renderCropper();

    expect(screen.getByRole('group', { name: 'Fotoğraf' })).not.toHaveAttribute('data-loading');
    expect(screen.getByRole('slider', { name: 'Kırpma alanı' })).toBeInTheDocument();
    expect(screen.getByRole('slider', { name: 'Sol üst köşe' })).toHaveAttribute('data-position', 'nw');
    expect(screen.getByRole('slider', { name: 'Sağ alt köşe' })).toHaveAttribute('data-position', 'se');
  });

  it('lets a caller name the selection itself', async () => {
    await renderCropper('Kapak kırpması');

    expect(screen.getByRole('slider', { name: 'Kapak kırpması' })).toBeInTheDocument();
  });
});
