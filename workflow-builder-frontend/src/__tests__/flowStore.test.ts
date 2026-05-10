import { describe, it, expect, vi, beforeEach } from 'vitest';
import { useFlowStore } from '../stores/flowStore';
import * as edgeApi from '../api/edges';

vi.mock('../api/edges');
vi.mock('../api/nodes');

describe('flowStore – edge connection flow', () => {
  beforeEach(() => {
    useFlowStore.setState({
      nodes: [],
      edges: [],
      selectedNodeId: null,
      workflowId: 'wf-test',
      pendingConnection: null,
    });
    vi.clearAllMocks();
  });

  it('onConnect sets pendingConnection instead of creating edge immediately', () => {
    const connection = { source: 'n1', target: 'n2', sourceHandle: null, targetHandle: null };

    useFlowStore.getState().onConnect(connection);

    const state = useFlowStore.getState();
    expect(state.pendingConnection).toEqual(connection);
    expect(edgeApi.createEdge).not.toHaveBeenCalled();
  });

  it('onConnect ignores connection with missing source', () => {
    useFlowStore.getState().onConnect({ source: '', target: 'n2', sourceHandle: null, targetHandle: null });

    expect(useFlowStore.getState().pendingConnection).toBeNull();
  });

  it('cancelConnection clears pendingConnection', () => {
    useFlowStore.setState({
      pendingConnection: { source: 'n1', target: 'n2', sourceHandle: null, targetHandle: null },
    });

    useFlowStore.getState().cancelConnection();

    expect(useFlowStore.getState().pendingConnection).toBeNull();
  });

  it('confirmConnection creates edge with condition and clears pending', async () => {
    useFlowStore.setState({
      nodes: [
        { id: 'n1', type: 'supervisor', position: { x: 0, y: 0 }, data: {} },
        { id: 'n2', type: 'agent', position: { x: 0, y: 100 }, data: {} },
      ],
      pendingConnection: { source: 'n1', target: 'n2', sourceHandle: null, targetHandle: null },
    });

    vi.mocked(edgeApi.createEdge).mockResolvedValue({
      primary_edge: {
        id: 'e1',
        workflow_id: 'wf-test',
        source_id: 'n1',
        target_id: 'n2',
        condition: 'next_nodes',
      },
      auto_created_nodes: [],
      auto_created_edges: [],
    });

    await useFlowStore.getState().confirmConnection('next_nodes');

    expect(edgeApi.createEdge).toHaveBeenCalledWith('wf-test', {
      source_id: 'n1',
      target_id: 'n2',
      condition: 'next_nodes',
    });
    expect(useFlowStore.getState().pendingConnection).toBeNull();
    expect(useFlowStore.getState().edges).toHaveLength(1);
  });

  it('confirmConnection swaps source/target when conditional peer edge is drawn upward', async () => {
    useFlowStore.setState({
      nodes: [
        { id: 'a1', type: 'agent', position: { x: 0, y: 0 }, data: { nodeType: 'agent' } },
        { id: 'a2', type: 'agent', position: { x: 0, y: 200 }, data: { nodeType: 'agent' } },
      ],
      pendingConnection: { source: 'a2', target: 'a1', sourceHandle: 'source-top', targetHandle: 'target-bottom' },
    });

    vi.mocked(edgeApi.createEdge).mockResolvedValue({
      primary_edge: {
        id: 'e-swapped',
        workflow_id: 'wf-test',
        source_id: 'a1',
        target_id: 'a2',
        condition: 'next_nodes',
      },
      auto_created_nodes: [],
      auto_created_edges: [],
    });

    await useFlowStore.getState().confirmConnection('next_nodes');

    expect(edgeApi.createEdge).toHaveBeenCalledWith('wf-test', expect.objectContaining({
      source_id: 'a1',
      target_id: 'a2',
      condition: 'next_nodes',
    }));
    expect(useFlowStore.getState().pendingConnection).toBeNull();
  });

  it('confirmConnection does NOT swap for non-conditional peer edges drawn upward', async () => {
    useFlowStore.setState({
      nodes: [
        { id: 'a1', type: 'agent', position: { x: 0, y: 0 }, data: { nodeType: 'agent' } },
        { id: 'a2', type: 'agent', position: { x: 0, y: 200 }, data: { nodeType: 'agent' } },
      ],
      pendingConnection: { source: 'a2', target: 'a1', sourceHandle: null, targetHandle: null },
    });

    vi.mocked(edgeApi.createEdge).mockResolvedValue({
      primary_edge: {
        id: 'e-normal',
        workflow_id: 'wf-test',
        source_id: 'a2',
        target_id: 'a1',
        condition: null,
      },
      auto_created_nodes: [],
      auto_created_edges: [],
    });

    await useFlowStore.getState().confirmConnection(undefined);

    expect(edgeApi.createEdge).toHaveBeenCalledWith('wf-test', expect.objectContaining({
      source_id: 'a2',
      target_id: 'a1',
      condition: undefined,
    }));
  });

  it('confirmConnection does NOT swap conditional edges for non-peer nodes', async () => {
    useFlowStore.setState({
      nodes: [
        { id: 'sup1', type: 'supervisor', position: { x: 0, y: 200 }, data: { nodeType: 'supervisor' } },
        { id: 'a1', type: 'agent', position: { x: 0, y: 0 }, data: { nodeType: 'agent' } },
      ],
      pendingConnection: { source: 'sup1', target: 'a1', sourceHandle: null, targetHandle: null },
    });

    vi.mocked(edgeApi.createEdge).mockResolvedValue({
      primary_edge: {
        id: 'e-sup',
        workflow_id: 'wf-test',
        source_id: 'sup1',
        target_id: 'a1',
        condition: 'next_nodes',
      },
      auto_created_nodes: [],
      auto_created_edges: [],
    });

    await useFlowStore.getState().confirmConnection('next_nodes');

    expect(edgeApi.createEdge).toHaveBeenCalledWith('wf-test', expect.objectContaining({
      source_id: 'sup1',
      target_id: 'a1',
      condition: 'next_nodes',
    }));
  });

  it('confirmConnection does NOT swap when peer conditional edge flows downward', async () => {
    useFlowStore.setState({
      nodes: [
        { id: 'a1', type: 'agent', position: { x: 0, y: 0 }, data: { nodeType: 'agent' } },
        { id: 'a2', type: 'agent', position: { x: 0, y: 200 }, data: { nodeType: 'agent' } },
      ],
      pendingConnection: { source: 'a1', target: 'a2', sourceHandle: 'source-right', targetHandle: 'target-left' },
    });

    vi.mocked(edgeApi.createEdge).mockResolvedValue({
      primary_edge: {
        id: 'e-ok',
        workflow_id: 'wf-test',
        source_id: 'a1',
        target_id: 'a2',
        condition: 'next_nodes',
      },
      auto_created_nodes: [],
      auto_created_edges: [],
    });

    await useFlowStore.getState().confirmConnection('next_nodes');

    expect(edgeApi.createEdge).toHaveBeenCalledWith('wf-test', expect.objectContaining({
      source_id: 'a1',
      target_id: 'a2',
      condition: 'next_nodes',
    }));
  });

  it('confirmConnection creates edge without condition for normal edges', async () => {
    useFlowStore.setState({
      nodes: [
        { id: 'a', type: 'agent', position: { x: 0, y: 0 }, data: {} },
        { id: 'b', type: 'supervisor', position: { x: 0, y: 100 }, data: {} },
      ],
      pendingConnection: { source: 'a', target: 'b', sourceHandle: null, targetHandle: null },
    });

    vi.mocked(edgeApi.createEdge).mockResolvedValue({
      primary_edge: {
        id: 'e2',
        workflow_id: 'wf-test',
        source_id: 'a',
        target_id: 'b',
        condition: null,
      },
      auto_created_nodes: [],
      auto_created_edges: [],
    });

    await useFlowStore.getState().confirmConnection(undefined);

    expect(edgeApi.createEdge).toHaveBeenCalledWith('wf-test', {
      source_id: 'a',
      target_id: 'b',
      condition: undefined,
    });
    expect(useFlowStore.getState().pendingConnection).toBeNull();
  });
});
