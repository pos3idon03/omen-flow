import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import ExecuteModal from '../components/modals/ExecuteModal';
import ApprovalsPage from '../pages/ApprovalsPage';
import { listApprovals, resolveApproval } from '../api/approvals';
import { followRun, resumeRun, startRun } from '../api/runs';

vi.mock('../api/execution', () => ({ uploadAttachment: vi.fn(), terminateThread: vi.fn() }));
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn(), resolveApproval: vi.fn() }));
vi.mock('../api/runs', () => ({
  startRun: vi.fn(), resumeRun: vi.fn(), followRun: vi.fn(), terminateRun: vi.fn(), getRunStatus: vi.fn(),
  getLatestRun: vi.fn().mockResolvedValue(null),
}));

const inPage = (page: JSX.Element) => render(<MemoryRouter>{page}</MemoryRouter>);

describe('fields that an older server does not send', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(listApprovals).mockResolvedValue({ to_give: [], to_receive: [], done: [] });
  });

  it('are not needed to read and reject an approval', async () => {
    const row = { id: 'a1', title: 'Memo requires approval', description: 'Send the memo', status: 'pending', workflow_name: 'Memo', thread_id: 't', workflow_id: 'w', node_name: 'Writer' };
    vi.mocked(listApprovals).mockResolvedValue({ to_give: [row], to_receive: [], done: [{ ...row, id: 'a2', status: 'superseded' }] } as never);
    vi.mocked(resolveApproval).mockResolvedValue({ ...row, status: 'rejected' } as never);
    const { container } = inPage(<ApprovalsPage />);
    await userEvent.click(await screen.findByRole('button', { name: /^Open/ }));
    expect(screen.getByRole('dialog')).toHaveTextContent('Send the memo');
    expect(screen.getByRole('dialog')).toHaveTextContent('FromUnknown senderToAnyone with the Builder role');
    expect(container).not.toHaveTextContent(/undefined|null|Invalid Date|NaN/);
    await userEvent.click(screen.getByRole('button', { name: 'Reject' }));
    expect(resolveApproval).toHaveBeenCalledWith('a1', 'rejected', undefined);
  });

  it('are not needed to ask a question of a workflow and to answer it', async () => {
    let send!: (event: never) => void;
    vi.mocked(startRun).mockResolvedValue({ run_id: 'r1', thread_id: 't1', status: 'queued' });
    vi.mocked(resumeRun).mockReturnValue(new Promise(() => {}));
    vi.mocked(followRun).mockImplementation((_id, onEvent) => {
      send = onEvent as never;
      return new AbortController();
    });
    inPage(<ExecuteModal open workflowId="wf" onClose={vi.fn()} />);
    await userEvent.type(screen.getByLabelText('Message'), 'Go{Enter}');
    await act(async () => send({ type: 'interrupt', interrupt_prompt: 'Which year?' } as never));
    await userEvent.type(screen.getByLabelText('Your answer'), '2026{Enter}');
    expect(vi.mocked(resumeRun).mock.calls[0].slice(0, 3)).toEqual(['wf', 't1', '2026']);
  });
});
