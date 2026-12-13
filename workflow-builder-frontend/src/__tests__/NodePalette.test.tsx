import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import NodePalette from '../components/editor/NodePalette';

describe('NodePalette', () => {
  it('offers exactly Chat, Telegram and Slack as triggers', async () => {
    const user = userEvent.setup();
    const onAddNode = vi.fn();
    render(<NodePalette onAddNode={onAddNode} />);

    const triggers = screen.getByRole('heading', { name: 'Triggers' }).nextElementSibling!;
    for (const button of Array.from(triggers.querySelectorAll('button'))) await user.click(button);

    expect(onAddNode.mock.calls).toEqual([
      ['trigger', { trigger_service: 'chat' }],
      ['trigger', { trigger_service: 'telegram' }],
      ['trigger', { trigger_service: 'slack' }],
    ]);
    expect(screen.getByText('Slack')).toBeInTheDocument();
  });
});
