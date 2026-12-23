import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { AvatarGroup } from './avatar-group';
import { Avatar, AvatarFallback } from '../../parts/avatar';
import { UiLabelsProvider } from '../../labels/ui-labels';

afterEach(() => {
  cleanup();
});

const avatars = (count: number) =>
  Array.from({ length: count }, (_, index) => (
    <Avatar key={index}>
      <AvatarFallback>P{index + 1}</AvatarFallback>
    </Avatar>
  ));

describe('AvatarGroup', () => {
  it('shows every avatar up to max, without an overflow avatar', () => {
    render(<AvatarGroup>{avatars(3)}</AvatarGroup>);
    expect(screen.getByText('P3')).toBeInTheDocument();
    expect(screen.queryByRole('img')).toBeNull();
  });

  it('folds the rest into a named "+N" avatar', () => {
    render(<AvatarGroup max={2}>{avatars(5)}</AvatarGroup>);
    expect(screen.queryByText('P3')).toBeNull();
    expect(screen.getByRole('img', { name: '3 more people' })).toHaveTextContent('+3');
  });

  it('takes the label from moreLabel, then from the base labels', () => {
    const { unmount } = render(
      <AvatarGroup max={1} moreLabel={(count) => `${count} more reviewers`}>
        {avatars(3)}
      </AvatarGroup>,
    );
    expect(screen.getByRole('img', { name: '2 more reviewers' })).toBeInTheDocument();
    unmount();
    render(
      <UiLabelsProvider labels={{ avatarGroupMore: (count: number) => `+${count} kişi` }}>
        <AvatarGroup max={1}>{avatars(2)}</AvatarGroup>
      </UiLabelsProvider>,
    );
    expect(screen.getByRole('img', { name: '+1 kişi' })).toBeInTheDocument();
  });

  it('rings each avatar with the surface colour', () => {
    const { container } = render(<AvatarGroup ringClassName="ring-card">{avatars(2)}</AvatarGroup>);
    expect(container.querySelectorAll('.ring-card')).toHaveLength(2);
  });
});
