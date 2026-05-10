import { create } from 'zustand';
import {
  type Node,
  type Edge,
  type OnNodesChange,
  type OnEdgesChange,
  type Connection,
  applyNodeChanges,
  applyEdgeChanges,
} from '@xyflow/react';
import type { NodeResponse } from '../types/node';
import type { EdgeResponse } from '../types/edge';
import * as nodeApi from '../api/nodes';
import * as edgeApi from '../api/edges';
import { apiNodesToFlow, apiEdgesToFlow, getAutoLayout } from '../utils/flowHelpers';

interface FlowStore {
  nodes: Node[];
  edges: Edge[];
  selectedNodeId: string | null;
  workflowId: string | null;
  pendingConnection: Connection | null;

  setWorkflowId: (id: string) => void;
  loadFromApi: (nodes: NodeResponse[], edges: EdgeResponse[]) => void;
  onNodesChange: OnNodesChange;
  onEdgesChange: OnEdgesChange;
  onConnect: (connection: Connection) => void;
  confirmConnection: (condition: string | undefined) => Promise<void>;
  cancelConnection: () => void;
  addNodeFromApi: (node: NodeResponse) => void;
  removeNode: (nodeId: string) => Promise<void>;
  removeEdge: (edgeId: string) => Promise<void>;
  selectNode: (nodeId: string | null) => void;
  getSelectedNode: () => NodeResponse | null;
  refreshFromApi: () => Promise<void>;
}

export const useFlowStore = create<FlowStore>((set, get) => ({
  nodes: [],
  edges: [],
  selectedNodeId: null,
  workflowId: null,
  pendingConnection: null,

  setWorkflowId: (id) => set({ workflowId: id }),

  loadFromApi: (apiNodes, apiEdges) => {
    let nodes = apiNodesToFlow(apiNodes);
    const nodeTypeMap = new Map(apiNodes.map((n) => [n.id, n.node_type]));
    const edges = apiEdgesToFlow(apiEdges, nodeTypeMap);

    const needsLayout = nodes.some(
      (n) => !(n.data as Record<string, unknown>).hasPosition,
    );
    if (needsLayout) {
      nodes = getAutoLayout(nodes, edges);
    }

    set({ nodes, edges });
  },

  onNodesChange: (changes) => {
    const updatedNodes = applyNodeChanges(changes, get().nodes);
    set({ nodes: updatedNodes });

    const wfId = get().workflowId;
    if (!wfId) return;

    for (const change of changes) {
      if (
        change.type === 'position' &&
        !change.dragging &&
        change.position
      ) {
        nodeApi
          .updateNodePosition(wfId, change.id, change.position)
          .catch((err) =>
            console.error('Failed to persist node position:', err),
          );
      }
    }
  },

  onEdgesChange: (changes) => {
    const wfId = get().workflowId;
    if (wfId) {
      for (const change of changes) {
        if (change.type === 'remove') {
          edgeApi.deleteEdge(wfId, change.id).catch((err) => {
            console.error('Failed to delete edge from backend:', err);
          });
        }
      }
    }
    set({ edges: applyEdgeChanges(changes, get().edges) });
  },

  onConnect: (connection) => {
    if (!connection.source || !connection.target) return;
    set({ pendingConnection: connection });
  },

  confirmConnection: async (condition) => {
    const { pendingConnection, workflowId } = get();
    if (!workflowId || !pendingConnection?.source || !pendingConnection?.target) {
      set({ pendingConnection: null });
      return;
    }

    let sourceId = pendingConnection.source;
    let targetId = pendingConnection.target;
    let sourceHandle = pendingConnection.sourceHandle ?? undefined;
    let targetHandle = pendingConnection.targetHandle ?? undefined;

    if (condition === 'next_nodes') {
      const sourceNode = get().nodes.find((n) => n.id === sourceId);
      const targetNode = get().nodes.find((n) => n.id === targetId);
      const sourceType = (sourceNode?.data as Record<string, unknown>)?.nodeType as string | undefined;
      const targetType = (targetNode?.data as Record<string, unknown>)?.nodeType as string | undefined;
      const PEER_TYPES = new Set(['agent', 'human']);

      if (PEER_TYPES.has(sourceType ?? '') && PEER_TYPES.has(targetType ?? '')) {
        const sourceY = sourceNode?.position.y ?? 0;
        const targetY = targetNode?.position.y ?? 0;
        if (sourceY > targetY) {
          [sourceId, targetId] = [targetId, sourceId];
          [sourceHandle, targetHandle] = [targetHandle, sourceHandle];
        }
      }
    }

    try {
      const result = await edgeApi.createEdge(workflowId, {
        source_id: sourceId,
        target_id: targetId,
        condition,
        source_handle: sourceHandle,
        target_handle: targetHandle,
      });

      const hasAutoCreated =
        result.auto_created_nodes.length > 0 ||
        result.auto_created_edges.length > 0;

      if (hasAutoCreated) {
        await get().refreshFromApi();
      } else {
        const apiEdge = result.primary_edge;
        const nodeTypeMap = new Map(
          get().nodes.map((n) => [n.id, n.type ?? '']),
        );
        const newEdge: Edge = apiEdgesToFlow([apiEdge], nodeTypeMap)[0];
        set({ edges: [...get().edges, newEdge] });
      }
    } catch (err: unknown) {
      const message =
        err instanceof Error ? err.message : 'Edge creation failed';
      console.error('Edge creation failed:', message);
      alert(message);
    } finally {
      set({ pendingConnection: null });
    }
  },

  cancelConnection: () => set({ pendingConnection: null }),

  addNodeFromApi: (node) => {
    const flowNodes = apiNodesToFlow([node]);
    set({ nodes: [...get().nodes, ...flowNodes] });
  },

  removeNode: async (nodeId) => {
    const wfId = get().workflowId;
    if (!wfId) return;
    await nodeApi.deleteNode(wfId, nodeId);
    set({
      nodes: get().nodes.filter((n) => n.id !== nodeId),
      edges: get().edges.filter(
        (e) => e.source !== nodeId && e.target !== nodeId
      ),
      selectedNodeId:
        get().selectedNodeId === nodeId ? null : get().selectedNodeId,
    });
  },

  removeEdge: async (edgeId) => {
    const wfId = get().workflowId;
    if (!wfId) return;
    await edgeApi.deleteEdge(wfId, edgeId);
    set({ edges: get().edges.filter((e) => e.id !== edgeId) });
  },

  selectNode: (nodeId) => set({ selectedNodeId: nodeId }),

  getSelectedNode: () => {
    const { selectedNodeId, nodes } = get();
    if (!selectedNodeId) return null;
    const node = nodes.find((n) => n.id === selectedNodeId);
    return (node?.data as { apiData?: NodeResponse })?.apiData || null;
  },

  refreshFromApi: async () => {
    const wfId = get().workflowId;
    if (!wfId) return;
    const [nodesResp, edgesResp] = await Promise.all([
      nodeApi.listNodes(wfId),
      edgeApi.listEdges(wfId),
    ]);
    get().loadFromApi(nodesResp.nodes, edgesResp.edges);
  },
}));
