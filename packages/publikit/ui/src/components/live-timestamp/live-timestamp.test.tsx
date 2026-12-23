import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { tr } from 'date-fns/locale';
import { LiveTimestamp } from './live-timestamp';

vi.mock('@publikit/hooks', () => ({
  useLiveTimestamp: vi.fn(),
}));

describe('LiveTimestamp', () => {
  it('formats LiveTimestamp with a locale and falls back on invalid dates', () => {
    const date = new Date(Date.now() - 2 * 60 * 60 * 1000);
    const { rerender } = render(<LiveTimestamp date={date} locale={tr} />);
    expect(screen.getByText(/saat önce/)).toBeTruthy();
    rerender(<LiveTimestamp date="not a date" fallback="Unknown time" />);
    expect(screen.getByText('Unknown time', { selector: '[data-slot="live-timestamp-text"]' })).toBeTruthy();
  });
});
