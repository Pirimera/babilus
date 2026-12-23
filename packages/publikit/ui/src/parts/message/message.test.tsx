import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { Bubble, BubbleActions, BubbleContent, BubbleMeta, BubbleQuote } from './bubble';
import { Message, MessageAvatar, MessageContent } from './message';
import { MessageScroller, MessageScrollerButton } from './message-scroller';
import { UiLabelsProvider } from '../../labels/ui-labels';

afterEach(() => {
  cleanup();
});

describe('Bubble', () => {
  it('takes its side from the message around it', () => {
    render(
      <Message align="end">
        <MessageContent>
          <Bubble data-testid="bubble">
            <BubbleContent>Mine</BubbleContent>
          </Bubble>
        </MessageContent>
      </Message>,
    );

    expect(screen.getByTestId('bubble').getAttribute('data-align')).toBe('end');
  });

  it('lets its own align win, and defaults to start on its own', () => {
    render(
      <>
        <Message align="end">
          <Bubble align="start" data-testid="explicit">
            <BubbleContent>Quoted</BubbleContent>
          </Bubble>
        </Message>
        <Bubble data-testid="alone">
          <BubbleContent>Alone</BubbleContent>
        </Bubble>
      </>,
    );

    expect(screen.getByTestId('explicit').getAttribute('data-align')).toBe('start');
    expect(screen.getByTestId('alone').getAttribute('data-align')).toBe('start');
  });

  it('marks the tail only when asked', () => {
    render(
      <>
        <Bubble data-testid="plain">
          <BubbleContent>One</BubbleContent>
        </Bubble>
        <Bubble tail data-testid="tailed">
          <BubbleContent>Two</BubbleContent>
        </Bubble>
      </>,
    );

    expect(screen.getByTestId('plain').hasAttribute('data-tail')).toBe(false);
    expect(screen.getByTestId('tailed').hasAttribute('data-tail')).toBe(true);
  });

  it('renders the content as another element', () => {
    render(
      <Bubble>
        <BubbleContent render={<button type="button" />}>Open</BubbleContent>
      </Bubble>,
    );

    const button = screen.getByRole('button', { name: 'Open' });
    expect(button.getAttribute('data-slot')).toBe('bubble-content');
  });

  it('exposes meta, quote and a named group of actions', () => {
    render(
      <Bubble>
        <BubbleContent>
          <BubbleMeta>Pinned</BubbleMeta>
          <BubbleQuote>
            <span>Mira</span>
            <p>Earlier text</p>
          </BubbleQuote>
          Reply
        </BubbleContent>
        <BubbleActions aria-label="Message actions">
          <button type="button">Reply</button>
        </BubbleActions>
      </Bubble>,
    );

    expect(document.querySelector('[data-slot="bubble-meta"]')?.textContent).toBe('Pinned');
    expect(document.querySelector('[data-slot="bubble-quote"]')?.textContent).toContain('Earlier text');
    expect(screen.getByRole('group', { name: 'Message actions' })).toBeTruthy();
  });
});

describe('Message', () => {
  it('marks the highlighted row', () => {
    const { rerender } = render(<Message data-testid="row">Text</Message>);
    expect(screen.getByTestId('row').hasAttribute('data-highlighted')).toBe(false);

    rerender(
      <Message data-testid="row" highlighted>
        Text
      </Message>,
    );
    expect(screen.getByTestId('row').hasAttribute('data-highlighted')).toBe(true);
  });

  it('renders as another element and keeps the avatar column when empty', () => {
    render(
      <ol>
        <Message render={<li />} data-testid="row">
          <MessageAvatar />
          <MessageContent>Text</MessageContent>
        </Message>
      </ol>,
    );

    expect(screen.getByTestId('row').tagName).toBe('LI');
    expect(document.querySelector('[data-slot="message-avatar"]')).not.toBeNull();
  });
});

describe('MessageScroller', () => {
  it('follows the end and names its button from the base labels', () => {
    render(
      <UiLabelsProvider labels={{ scrollToLatest: 'En yeniye git' }}>
        <MessageScroller className="h-24">
          <div role="log" aria-label="Chat">
            message
          </div>
        </MessageScroller>
      </UiLabelsProvider>,
    );

    const root = document.querySelector('[data-slot="scroll-area"]');
    expect(root?.hasAttribute('data-sticking')).toBe(true);
    const button = document.querySelector('button[aria-label="En yeniye git"]');
    expect(button).not.toBeNull();
    // At the end there is nothing to jump to, so the button is out of reach.
    expect(button?.hasAttribute('inert')).toBe(true);
    expect(screen.getByRole('log', { name: 'Chat' })).toBeTruthy();
  });

  it('renders no button when turned off, and a custom one when given', () => {
    const { rerender } = render(
      <MessageScroller className="h-24" scrollToEnd={false}>
        <div>message</div>
      </MessageScroller>,
    );
    expect(document.querySelector('button')).toBeNull();

    rerender(
      <MessageScroller className="h-24" scrollToEnd={<MessageScrollerButton aria-label="Latest">Latest</MessageScrollerButton>}>
        <div>message</div>
      </MessageScroller>,
    );
    expect(document.querySelector('button')?.getAttribute('aria-label')).toBe('Latest');
  });
});
