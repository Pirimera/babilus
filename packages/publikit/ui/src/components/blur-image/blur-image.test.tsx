import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { BlurImage } from './blur-image';

describe('BlurImage', () => {
  it('renders BlurImage with LQIP, srcSet, and a fallback', () => {
    const { rerender } = render(
      <BlurImage
        src="https://cdn/full.jpg"
        lqipSrc="https://cdn/tiny.jpg"
        srcSet="https://cdn/full.jpg 400w"
        sizes="50vw"
        alt="Coast"
      />,
    );
    expect(screen.getByAltText('Coast')).toHaveAttribute('src', 'https://cdn/full.jpg');
    expect(screen.getByAltText('Coast')).toHaveAttribute('srcset', 'https://cdn/full.jpg 400w');
    expect(document.querySelector('[data-slot="blur-image-placeholder"]')).toHaveAttribute(
      'src',
      'https://cdn/tiny.jpg',
    );

    rerender(<BlurImage alt="Coast" fallback={<span>missing</span>} />);
    expect(screen.getByText('missing')).toBeTruthy();
    expect(screen.queryByAltText('Coast')).toBeNull();
  });
});
