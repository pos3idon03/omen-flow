import { beforeEach, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { listApprovals, resolveApproval } from '../api/approvals';
import ApprovalColumn from '../components/approvals/ApprovalColumn';
import { useApprovalStore } from '../stores/approvalStore';
import { useAuthStore } from '../stores/authStore';
import { formatApiErrorMessage } from '../utils/formatApiErrorMessage';
import { approvalRow, FAILURE, TIMED_OUT } from './approvalRow';

vi.mock('../api/approvals', () => ({ listApprovals: vi.fn(), resolveApproval: vi.fn() }));
const open = { to_give: [approvalRow()], to_receive: [], done: [] };
const Column = () => <ApprovalColumn title="To give" approvals={useApprovalStore((s) => s.toGive)} showActions maxPageSize={4} />;

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} });
  useApprovalStore.getState().reset();
});

it.each([
  ['closed', approvalRow({ status: 'superseded', metadata: { ...approvalRow().metadata, closed_by: 'plan_stopped' } }), 'The run was stopped.'],
  ['timed out', approvalRow(TIMED_OUT), 'No answer in time.'],
  ['approved', approvalRow({ status: 'approved' }), 'This was approved.'],
  ['rejected', approvalRow({ status: 'rejected' }), 'This was rejected.'],
  ['answered', approvalRow({ status: 'rejected', metadata: FAILURE }), 'This was answered.'],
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

it('says why an answer was refused while a step has code that nobody approved, and can be answered later', async () => {
  const detail = "'Check Totals' has code that nobody has approved yet. Open the step in the workflow editor, press Test on sample, then Approve, and save.";
  vi.mocked(listApprovals).mockResolvedValue(open);
  vi.mocked(resolveApproval).mockRejectedValue(new Error(formatApiErrorMessage({ detail })!));
  await useApprovalStore.getState().fetchApprovals();
  render(<MemoryRouter><Column /></MemoryRouter>);
  await userEvent.click(screen.getByRole('button', { name: 'Open Board memo requires approval' }));
  await userEvent.click(screen.getByRole('button', { name: 'Approve' }));
  expect(await screen.findByRole('alert')).toHaveTextContent(detail);
  expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled();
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
