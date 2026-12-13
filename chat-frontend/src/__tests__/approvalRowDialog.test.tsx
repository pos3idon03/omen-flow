import { beforeEach, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { listApprovals } from '../api/approvals';
import ApprovalColumn from '../components/approvals/ApprovalColumn';
import { useApprovalStore } from '../stores/approvalStore';
import { useAuthStore } from '../stores/authStore';
import { approvalRow } from './approvalRow';

vi.mock('../api/approvals', () => ({ listApprovals: vi.fn(), resolveApproval: vi.fn() }));
const open = { to_give: [approvalRow()], to_receive: [], done: [] };
const Column = () => <ApprovalColumn title="To give" approvals={useApprovalStore((s) => s.toGive)} showActions maxPageSize={4} />;

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} });
  useApprovalStore.getState().reset();
});

it.each([
  ['closed', approvalRow({ status: 'superseded', metadata: { ...approvalRow().metadata, closed_by: 'plan_stopped' } }), 'The run was stopped.'],
  ['approved', approvalRow({ status: 'approved' }), 'This was approved.'],
  ['rejected', approvalRow({ status: 'rejected' }), 'This was rejected.'],
])('the open dialog offers no answer any more when its row was %s elsewhere, and says it', async (_how, row, says) => {
  vi.mocked(listApprovals).mockResolvedValue(open);
  await useApprovalStore.getState().fetchApprovals();
  render(<MemoryRouter><Column /></MemoryRouter>);
  await userEvent.click(screen.getByRole('button', { name: /open|review|view/i }));
  const dialog = screen.getByRole('dialog');
  expect(dialog).toHaveTextContent('Approve');
  vi.mocked(listApprovals).mockResolvedValue({ to_give: [], to_receive: [], done: [row] });
  await act(() => useApprovalStore.getState().fetchApprovals());
  expect(screen.getByRole('dialog')).toHaveTextContent(says);
  expect(screen.queryByRole('button', { name: /^(approve|reject)/i })).not.toBeInTheDocument();
});

it('a list that arrives after signing out is not shown to the next person', async () => {
  let reply!: (lists: typeof open) => void;
  vi.mocked(listApprovals).mockReturnValue(new Promise((r) => { reply = r; }));
  const fetched = useApprovalStore.getState().fetchApprovals();
  useAuthStore.getState().clearSession();
  reply(open);
  await fetched;
  expect(useApprovalStore.getState().toGive).toEqual([]);
});
