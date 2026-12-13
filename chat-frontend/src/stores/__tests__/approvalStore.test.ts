import { vi } from 'vitest';
import { useApprovalStore } from '../approvalStore';

const { mockFetchApprovalsCategorised, mockResolveApproval } = vi.hoisted(() => ({
  mockFetchApprovalsCategorised: vi.fn().mockResolvedValue({
    to_give: [
      {
        id: 'a1',
        workflow_id: 'wf-1',
        workflow_name: 'Invoice',
        thread_id: 't1',
        node_name: 'agent',
        title: 'Approve Invoice',
        description: 'Review invoice #42',
        status: 'pending',
        created_at: '2026-03-10T09:00:00Z',
      },
    ],
    to_receive: [
      {
        id: 'a2',
        workflow_id: 'wf-2',
        workflow_name: 'Hiring',
        thread_id: 't2',
        node_name: 'supervisor',
        title: 'Hire Request',
        description: '',
        status: 'pending',
        created_at: '2026-03-11T10:00:00Z',
      },
    ],
    done: [
      {
        id: 'a3',
        workflow_id: 'wf-1',
        workflow_name: 'Invoice',
        thread_id: 't3',
        node_name: 'agent',
        title: 'Past Approval',
        description: '',
        status: 'approved',
        resolved_at: '2026-03-09T08:00:00Z',
        created_at: '2026-03-08T08:00:00Z',
      },
    ],
  }),
  mockResolveApproval: vi.fn().mockResolvedValue({
    id: 'a1',
    status: 'approved',
  }),
}));

vi.mock('../../api/approvals', () => ({
  listApprovals: mockFetchApprovalsCategorised,
  resolveApproval: mockResolveApproval,
}));

describe('approvalStore', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useApprovalStore.setState({
      toGive: [],
      toReceive: [],
      done: [],
      loading: false,
      error: null,
    });
  });

  it('starts with empty arrays', () => {
    const state = useApprovalStore.getState();
    expect(state.toGive).toEqual([]);
    expect(state.toReceive).toEqual([]);
    expect(state.done).toEqual([]);
  });

  it('fetchApprovals populates all categories', async () => {
    await useApprovalStore.getState().fetchApprovals();
    const state = useApprovalStore.getState();
    expect(state.toGive.length).toBe(1);
    expect(state.toReceive.length).toBe(1);
    expect(state.done.length).toBe(1);
  });

  it('getToGive with limit returns at most N items', async () => {
    await useApprovalStore.getState().fetchApprovals();
    const limited = useApprovalStore.getState().getToGive(1);
    expect(limited.length).toBeLessThanOrEqual(1);
  });

  it('getToReceive returns all items without limit', async () => {
    await useApprovalStore.getState().fetchApprovals();
    const items = useApprovalStore.getState().getToReceive();
    expect(items.length).toBe(1);
  });

  it('getDonePreview limits results', async () => {
    await useApprovalStore.getState().fetchApprovals();
    const preview = useApprovalStore.getState().getDonePreview(1);
    expect(preview.length).toBeLessThanOrEqual(1);
  });

  it('resolveApproval refetches approvals after successful resolve', async () => {
    await useApprovalStore.getState().fetchApprovals();
    expect(mockFetchApprovalsCategorised).toHaveBeenCalledTimes(1);
    expect(useApprovalStore.getState().toGive.length).toBe(1);

    await useApprovalStore.getState().resolveApproval('a1', 'approved');

    const state = useApprovalStore.getState();
    expect(mockResolveApproval).toHaveBeenCalledWith('a1', 'approved', undefined);
    expect(mockFetchApprovalsCategorised).toHaveBeenCalledTimes(2);
    expect(state.toGive.length).toBe(1);
    expect(state.done.length).toBe(1);
  });

  it('resolveApproval passes feedback to the API', async () => {
    await useApprovalStore.getState().fetchApprovals();

    await useApprovalStore.getState().resolveApproval('a1', 'rejected', 'needs changes');

    expect(mockResolveApproval).toHaveBeenCalledWith('a1', 'rejected', 'needs changes');
    expect(mockFetchApprovalsCategorised).toHaveBeenCalledTimes(2);
  });

  it('does not bring an answered one back with a list that was asked for before the answer', async () => {
    const waits = { to_give: [{ id: 'a1', status: 'pending' }], to_receive: [], done: [] };
    let late!: (lists: typeof waits) => void;
    mockFetchApprovalsCategorised
      .mockReturnValueOnce(new Promise((r) => { late = r; }))
      .mockResolvedValueOnce({ to_give: [], to_receive: [], done: [{ id: 'a1', status: 'approved' }] });
    const before = useApprovalStore.getState().fetchApprovals();
    await useApprovalStore.getState().resolveApproval('a1', 'approved');
    late(waits);
    await before;
    expect(useApprovalStore.getState()).toMatchObject({ toGive: [], done: [{ id: 'a1', status: 'approved' }], loading: false });
  });
});
