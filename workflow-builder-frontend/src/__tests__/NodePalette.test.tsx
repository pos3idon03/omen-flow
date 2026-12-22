import { beforeEach, describe, it, expect, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import NodePalette from '../components/editor/NodePalette';
import { useFlowStore } from '../stores/flowStore';

const names = (group: string) =>
  within(screen.getByRole('region', { name: group })).getAllByRole('button').map((b) => b.querySelector('p')!.textContent);

describe('NodePalette', () => {
  beforeEach(() => useFlowStore.setState({ nodes: [] }));

  it('offers the steps in three groups', () => {
    render(<NodePalette onAddNode={vi.fn()} />);
    expect(names('Start with')).toEqual(['Chat', 'Telegram', 'Slack', 'Start', 'End']);
    expect(names('Do the work')).toEqual(['Agent', 'Code step']);
    expect(names('Steer the flow')).toEqual(['Decision', 'Approval']);
  });

  it('leaves out Start and End when the workflow has them', () => {
    useFlowStore.setState({
      nodes: [{ id: 's', type: 'start', position: { x: 0, y: 0 }, data: {} }, { id: 'e', type: 'end', position: { x: 0, y: 0 }, data: {} }],
    });
    render(<NodePalette onAddNode={vi.fn()} />);
    expect(names('Start with')).toEqual(['Chat', 'Telegram', 'Slack']);
  });

  it('adds a trigger with its service, and another step by its type', async () => {
    const user = userEvent.setup();
    const onAddNode = vi.fn();
    render(<NodePalette onAddNode={onAddNode} />);

    for (const name of [/^Chat/, /^Telegram/, /^Slack/, /^Approval/]) await user.click(screen.getByRole('button', { name }));

    expect(onAddNode.mock.calls).toEqual([
      ['trigger', { trigger_service: 'chat' }],
      ['trigger', { trigger_service: 'telegram' }],
      ['trigger', { trigger_service: 'slack' }],
      ['human'],
    ]);
  });
});
