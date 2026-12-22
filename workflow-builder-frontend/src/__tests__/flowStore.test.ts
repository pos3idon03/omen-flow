import { describe, it, expect, vi, beforeEach } from 'vitest';
import { useFlowStore } from '../stores/flowStore';
import { useUIStore } from '../stores/uiStore';
import * as edgeApi from '../api/edges';

vi.mock('../api/edges');
vi.mock('../api/nodes');

const connect = (source: string, target: string, sourceHandle: string | null = null) =>
  useFlowStore.getState().onConnect({ source, target, sourceHandle, targetHandle: null });

describe('drawing an arrow', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useUIStore.setState({ toasts: [] });
    useFlowStore.setState({
      nodes: [
        { id: 'read', type: 'agent', position: { x: 0, y: 0 }, data: {} },
        { id: 'ask', type: 'human', position: { x: 0, y: 200 }, data: {} },
      ],
      edges: [],
      workflowId: 'wf',
    });
    vi.mocked(edgeApi.createEdge).mockImplementation(async (workflow_id, req) => ({
      primary_edge: { ...req, id: 'e', workflow_id, condition: req.condition ?? null },
    }));
  });

  it('saves it at once, without a condition', async () => {
    await connect('read', 'ask', 'source-bottom');

    expect(edgeApi.createEdge).toHaveBeenCalledWith('wf', {
      source_id: 'read', target_id: 'ask', condition: undefined, source_handle: 'source-bottom', target_handle: undefined,
    });
    expect(useFlowStore.getState().edges).toMatchObject([{ id: 'e', source: 'read', target: 'ask' }]);
  });

  it('from an answer of an Approval saves that answer, and a loop back keeps its direction', async () => {
    await connect('ask', 'read', 'rejected');

    expect(edgeApi.createEdge).toHaveBeenCalledWith('wf', expect.objectContaining({
      source_id: 'ask', target_id: 'read', condition: 'rejected',
    }));
  });

  it('that the server refuses is not drawn, and the reason is told', async () => {
    vi.mocked(edgeApi.createEdge).mockRejectedValue(new Error('An agent has one arrow out.'));

    await connect('read', 'ask');

    expect(useFlowStore.getState().edges).toEqual([]);
    expect(useUIStore.getState().toasts).toMatchObject([{ message: 'An agent has one arrow out.', type: 'error' }]);
  });
});
