import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import {
  Pagination,
  PaginationEllipsis,
  PaginationItem,
  PaginationLink,
  PaginationList,
  PaginationNext,
  PaginationPrevious,
} from './pagination';

function Pages() {
  return (
    <PaginationList>
      {({ items }) => (
        <>
          <PaginationItem>
            <PaginationPrevious />
          </PaginationItem>
          {items.map((item) => (
            <PaginationItem key={item}>
              {typeof item === 'number' ? <PaginationLink page={item} /> : <PaginationEllipsis />}
            </PaginationItem>
          ))}
          <PaginationItem>
            <PaginationNext />
          </PaginationItem>
        </>
      )}
    </PaginationList>
  );
}

describe('Pagination', () => {
  it('names the landmark and steps, marks the current page and reports changes', () => {
    const onPageChange = vi.fn();
    render(
      <Pagination pageCount={10} page={1} onPageChange={onPageChange}>
        <Pages />
      </Pagination>,
    );
    expect(screen.getByRole('navigation', { name: 'Pagination' })).toBeTruthy();
    expect(screen.getByRole('button', { name: '1' })).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('button', { name: 'Go to previous page' })).toHaveAttribute('aria-disabled', 'true');
    fireEvent.click(screen.getByRole('button', { name: 'Go to next page' }));
    expect(onPageChange).toHaveBeenCalledWith(2, expect.anything());
  });

  it('renders links with getHref', () => {
    render(
      <Pagination pageCount={3} defaultPage={2} getHref={(page) => `/posts?page=${page}`}>
        <Pages />
      </Pagination>,
    );
    expect(screen.getByRole('link', { name: '3' })).toHaveAttribute('href', '/posts?page=3');
  });
});
