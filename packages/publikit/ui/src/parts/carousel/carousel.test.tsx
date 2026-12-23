import { act, fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { settle } from '@ui-sdk/core/testing';
import { createCarouselController } from '@ui-sdk/react/carousel';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { UiLabelsProvider } from '../../labels/ui-labels';
import {
  Carousel,
  CarouselContent,
  CarouselCounter,
  CarouselDots,
  CarouselItem,
  CarouselNext,
  CarouselPrevious,
} from './carousel';

const turkishLabels = {
  previousSlide: 'Önceki slayt',
  nextSlide: 'Sonraki slayt',
  slidePosition: (position: number, count: number) => `${position} / ${count}`,
  goToSlide: (position: number) => `${position}. slayta git`,
};

const SLIDE_WIDTH = 100;

function slideIndex(el: HTMLElement): number {
  return el.dataset.slot === 'carousel-item' && el.parentElement
    ? Array.from(el.parentElement.children).indexOf(el)
    : 0;
}

/** jsdom has no layout; lay three slides out in a one-slide viewport, on either axis. */
function fakeLayout() {
  const viewportSize = function (this: HTMLElement) {
    return this.dataset.slot === 'carousel-viewport' ? SLIDE_WIDTH : 0;
  };
  const scrollSize = function (this: HTMLElement) {
    return this.dataset.slot === 'carousel-viewport' ? SLIDE_WIDTH * 3 : 0;
  };
  const slideOffset = function (this: HTMLElement) {
    return slideIndex(this) * SLIDE_WIDTH;
  };
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(viewportSize);
  vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockImplementation(viewportSize);
  vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockImplementation(scrollSize);
  vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockImplementation(scrollSize);
  vi.spyOn(HTMLElement.prototype, 'offsetLeft', 'get').mockImplementation(slideOffset);
  vi.spyOn(HTMLElement.prototype, 'offsetTop', 'get').mockImplementation(slideOffset);
}

beforeEach(fakeLayout);
afterEach(() => vi.restoreAllMocks());

function renderCarousel(
  onPageChange = vi.fn(),
  props: { hoverStep?: boolean; orientation?: 'horizontal' | 'vertical'; dir?: 'rtl' | 'ltr'; page?: number } = {},
) {
  const { hoverStep, orientation, dir, page = 1 } = props;
  render(
    <UiLabelsProvider labels={turkishLabels}>
      <Carousel
        aria-label="Galeri"
        page={page}
        onPageChange={onPageChange}
        hoverStep={hoverStep}
        orientation={orientation}
        dir={dir}
      >
        <CarouselContent>
          {['A', 'B', 'C'].map((name) => (
            <CarouselItem key={name} style={{ width: SLIDE_WIDTH }}>
              {name}
            </CarouselItem>
          ))}
        </CarouselContent>
        <CarouselPrevious />
        <CarouselNext />
        <CarouselDots count={3} />
      </Carousel>
    </UiLabelsProvider>,
  );
  return onPageChange;
}

describe('Carousel', () => {
  it('names slides and controls from host labels', async () => {
    renderCarousel();
    await act(settle);

    expect(screen.getByText('A').closest('[aria-label]')).toHaveAttribute('aria-label', '1 / 3');
    expect(screen.getByText('C').closest('[aria-label]')).toHaveAttribute('aria-label', '3 / 3');
    const previous = screen.getByRole('button', { name: 'Önceki slayt' });
    const next = screen.getByRole('button', { name: 'Sonraki slayt' });
    expect(previous).toHaveAttribute('data-disabled');
    expect(previous.className).toContain('data-[disabled]:hidden');
    expect(next).not.toHaveAttribute('data-disabled');
    expect(next.className).toContain('data-[disabled]:hidden');
    expect(screen.getAllByRole('tab').map((tab) => tab.getAttribute('aria-label'))).toEqual([
      '1. slayta git',
      '2. slayta git',
      '3. slayta git',
    ]);
  });

  it('hides the arrow that has nowhere to go', async () => {
    const { unmount } = render(
      <UiLabelsProvider labels={turkishLabels}>
        <Carousel aria-label="Galeri" page={3} onPageChange={vi.fn()}>
          <CarouselContent>
            {['A', 'B', 'C'].map((name) => (
              <CarouselItem key={name} style={{ width: SLIDE_WIDTH }}>
                {name}
              </CarouselItem>
            ))}
          </CarouselContent>
          <CarouselPrevious />
          <CarouselNext />
        </Carousel>
      </UiLabelsProvider>,
    );
    await act(settle);
    expect(screen.getByRole('button', { name: 'Önceki slayt' })).not.toHaveAttribute('data-disabled');
    expect(screen.getByRole('button', { name: 'Sonraki slayt' })).toHaveAttribute('data-disabled');
    unmount();

    render(
      <UiLabelsProvider labels={turkishLabels}>
        <Carousel aria-label="Galeri" loop>
          <CarouselContent>
            {['A', 'B', 'C'].map((name) => (
              <CarouselItem key={name} style={{ width: SLIDE_WIDTH }}>
                {name}
              </CarouselItem>
            ))}
          </CarouselContent>
          <CarouselPrevious />
          <CarouselNext />
        </Carousel>
      </UiLabelsProvider>,
    );
    await act(settle);
    expect(screen.getByRole('button', { name: 'Önceki slayt' })).not.toHaveAttribute('data-disabled');
    expect(screen.getByRole('button', { name: 'Sonraki slayt' })).not.toHaveAttribute('data-disabled');
  });

  it('shows a page count and follows the page', async () => {
    const view = render(
      <UiLabelsProvider labels={turkishLabels}>
        <Carousel aria-label="Galeri" page={1} onPageChange={vi.fn()}>
          <CarouselContent>
            {['A', 'B', 'C'].map((name) => (
              <CarouselItem key={name} style={{ width: SLIDE_WIDTH }}>
                {name}
              </CarouselItem>
            ))}
          </CarouselContent>
          <CarouselCounter />
        </Carousel>
      </UiLabelsProvider>,
    );
    await act(settle);
    expect(screen.getByText('1 / 3')).toBeInTheDocument();

    view.rerender(
      <UiLabelsProvider labels={turkishLabels}>
        <Carousel aria-label="Galeri" page={2} onPageChange={vi.fn()}>
          <CarouselContent>
            {['A', 'B', 'C'].map((name) => (
              <CarouselItem key={name} style={{ width: SLIDE_WIDTH }}>
                {name}
              </CarouselItem>
            ))}
          </CarouselContent>
          <CarouselCounter />
        </Carousel>
      </UiLabelsProvider>,
    );
    await act(settle);
    expect(screen.getByText('2 / 3')).toBeInTheDocument();
  });

  it('reports the page chosen from a dot', async () => {
    const onPageChange = renderCarousel();
    await act(settle);

    await userEvent.click(screen.getByRole('tab', { name: '3. slayta git' }));
    await act(settle);

    expect(onPageChange).toHaveBeenCalledWith(3, expect.anything());
  });

  it('steps along the pointer when hoverStep is on', async () => {
    const onPageChange = renderCarousel(vi.fn(), { hoverStep: true, page: 2 });
    await act(settle);
    const gallery = screen.getByRole('region', { name: 'Galeri' });

    fireEvent.mouseMove(gallery, { clientX: 0, clientY: 10 });
    fireEvent.mouseMove(gallery, { clientX: 20, clientY: 10 });
    expect(onPageChange).not.toHaveBeenCalled();

    fireEvent.mouseMove(gallery, { clientX: 50, clientY: 10 });
    await act(settle);
    expect(onPageChange).toHaveBeenCalledWith(3, expect.anything());

    onPageChange.mockClear();
    fireEvent.mouseMove(gallery, { clientX: 10, clientY: 10 });
    await act(settle);
    expect(onPageChange).not.toHaveBeenCalled();
  });

  it('does not step from pointer travel unless hoverStep is on', async () => {
    const onPageChange = renderCarousel();
    await act(settle);
    const gallery = screen.getByRole('region', { name: 'Galeri' });

    fireEvent.mouseMove(gallery, { clientX: 0, clientY: 0 });
    fireEvent.mouseMove(gallery, { clientX: 80, clientY: 0 });
    await act(settle);

    expect(onPageChange).not.toHaveBeenCalled();
  });

  it('steps down for a vertical carousel and toward the inline end in rtl', async () => {
    let now = 1_000_000;
    vi.spyOn(Date, 'now').mockImplementation(() => now);
    const vertical = renderCarousel(vi.fn(), { hoverStep: true, orientation: 'vertical', page: 2 });
    await act(settle);
    const down = screen.getByRole('region', { name: 'Galeri' });
    fireEvent.mouseMove(down, { clientX: 0, clientY: 0 });
    fireEvent.mouseMove(down, { clientX: 0, clientY: 40 });
    await act(settle);
    expect(vertical).toHaveBeenCalledWith(3, expect.anything());

    now += 500;
    vertical.mockClear();
    fireEvent.mouseMove(down, { clientX: 0, clientY: 0 });
    await act(settle);
    expect(vertical).toHaveBeenCalledWith(1, expect.anything());
  });

  it('steps toward the inline end when the page is right to left', async () => {
    let now = 1_000_000;
    vi.spyOn(Date, 'now').mockImplementation(() => now);
    const raw = createCarouselController();
    const next = vi.fn(() => raw.next());
    const previous = vi.fn(() => raw.previous());
    const controller = new Proxy(raw, {
      get(target, key) {
        if (key === 'next') return next;
        if (key === 'previous') return previous;
        const value = Reflect.get(target, key, target);
        return typeof value === 'function' ? value.bind(target) : value;
      },
    });
    render(
      <UiLabelsProvider labels={turkishLabels}>
        <Carousel aria-label="Galeri" hoverStep dir="rtl" controller={controller}>
          <CarouselContent>
            {['A', 'B', 'C'].map((name) => (
              <CarouselItem key={name} style={{ width: SLIDE_WIDTH }}>
                {name}
              </CarouselItem>
            ))}
          </CarouselContent>
        </Carousel>
      </UiLabelsProvider>,
    );
    await act(settle);
    const gallery = screen.getByRole('region', { name: 'Galeri' });

    fireEvent.mouseMove(gallery, { clientX: 80, clientY: 0 });
    fireEvent.mouseMove(gallery, { clientX: 40, clientY: 0 });
    expect(next).toHaveBeenCalledOnce();
    expect(previous).not.toHaveBeenCalled();

    now += 500;
    fireEvent.mouseMove(gallery, { clientX: 80, clientY: 0 });
    expect(previous).toHaveBeenCalledOnce();
  });

  it('leaves a press and the step buttons to their own gesture', async () => {
    const onPageChange = renderCarousel(vi.fn(), { hoverStep: true });
    await act(settle);
    const gallery = screen.getByRole('region', { name: 'Galeri' });

    fireEvent.mouseMove(gallery, { clientX: 0, clientY: 0, buttons: 1 });
    fireEvent.mouseMove(gallery, { clientX: 80, clientY: 0, buttons: 1 });
    fireEvent.mouseMove(screen.getByRole('button', { name: 'Sonraki slayt' }), { clientX: 0, clientY: 0 });
    fireEvent.mouseMove(screen.getByRole('button', { name: 'Sonraki slayt' }), { clientX: 80, clientY: 0 });
    await act(settle);

    expect(onPageChange).not.toHaveBeenCalled();
  });
});
