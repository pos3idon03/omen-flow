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
import { useUIStore } from './uiStore';
import { apiNodesToFlow, apiEdgesToFlow, getAutoLayout } from '../utils/flowHelpers';

interface FlowStore {
  nodes: Node[];
  edges: Edge[];
  selectedNodeId: string | null;
  workflowId: string | null;

  setWorkflowId: (id: string) => void;
  loadFromApi: (nodes: NodeResponse[], edges: EdgeResponse[]) => void;
  onNodesChange: OnNodesChange;
  onEdgesChange: OnEdgesChange;
  onConnect: (connection: Connection) => Promise<void>;
  addNodeFromApi: (node: NodeResponse) => void;
  removeNode: (nodeId: string) => Promise<void>;
  removeEdge: (edgeId: string) => Promise<void>;
  selectNode: (nodeId: string | null) => void;
  getSelectedNode: () => NodeResponse | null;
}

export const useFlowStore = create<FlowStore>((set, get) => ({
  nodes: [],
  edges: [],
  selectedNodeId: null,
  workflowId: null,

  setWorkflowId: (id) => set({ workflowId: id }),

  loadFromApi: (apiNodes, apiEdges) => {
    let nodes = apiNodesToFlow(apiNodes);
    const edges = apiEdgesToFlow(apiEdges);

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

  onConnect: async (connection) => {
    const { workflowId, nodes } = get();
    if (!workflowId || !connection.source || !connection.target) return;
    // The handles of an Approval are named after its answers.
    const isApproval = nodes.find((n) => n.id === connection.source)?.type === 'human';
    try {
      const { primary_edge } = await edgeApi.createEdge(workflowId, {
        source_id: connection.source,
        target_id: connection.target,
        condition: isApproval ? connection.sourceHandle ?? undefined : undefined,
        source_handle: connection.sourceHandle ?? undefined,
        target_handle: connection.targetHandle ?? undefined,
      });
      set({ edges: [...get().edges, ...apiEdgesToFlow([primary_edge])] });
    } catch (err) {
      useUIStore.getState().addToast((err as Error).message, 'error');
    }
  },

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
}));
