import Dagre from '@dagrejs/dagre';
import { type Node, type Edge, MarkerType } from '@xyflow/react';
import type { NodeResponse } from '../types/node';
import type { EdgeResponse } from '../types/edge';
import { NODE_TYPE_COLORS } from '../types/node';

const NODE_WIDTH = 250;
const NODE_HEIGHT = 120;

export const EDGE_COLOR_NORMAL = '#22C55E';
export const EDGE_COLOR_CONDITIONAL = '#EF4444';

function getSavedPosition(
  config: Record<string, unknown>,
): { x: number; y: number } | null {
  const pos = config?.position as { x?: number; y?: number } | undefined;
  if (pos && typeof pos.x === 'number' && typeof pos.y === 'number') {
    return { x: pos.x, y: pos.y };
  }
  return null;
}

export function getAutoLayout(nodes: Node[], edges: Edge[]): Node[] {
  const g = new Dagre.graphlib.Graph().setDefaultEdgeLabel(() => ({}));
  g.setGraph({ rankdir: 'TB', nodesep: 80, ranksep: 120 });

  for (const node of nodes) {
    g.setNode(node.id, { width: NODE_WIDTH, height: NODE_HEIGHT });
  }
  for (const edge of edges) {
    g.setEdge(edge.source, edge.target);
  }

  Dagre.layout(g);

  return nodes.map((node) => {
    const dagreNode = g.node(node.id);
    return {
      ...node,
      position: {
        x: dagreNode.x - NODE_WIDTH / 2,
        y: dagreNode.y - NODE_HEIGHT / 2,
      },
    };
  });
}

export function apiNodesToFlow(apiNodes: NodeResponse[]): Node[] {
  return apiNodes.map((n) => {
    const saved = getSavedPosition(n.config as Record<string, unknown>);

    return {
      id: n.id,
      type: n.node_type,
      position: saved ?? { x: 0, y: 0 },
      data: {
        label: n.name,
        description: n.description,
        nodeType: n.node_type,
        config: n.config,
        apiData: n,
        hasPosition: saved !== null,
      },
      style: {
        borderColor: NODE_TYPE_COLORS[n.node_type] || '#1DB954',
      },
    };
  });
}

export function apiEdgesToFlow(
  apiEdges: EdgeResponse[],
  nodeTypeMap: Map<string, string> = new Map(),
): Edge[] {
  return apiEdges.map((e) => {
    const isConditional = !!e.condition;
    const color = isConditional ? EDGE_COLOR_CONDITIONAL : EDGE_COLOR_NORMAL;

    const sourceType = nodeTypeMap.get(e.source_id);
    const targetType = nodeTypeMap.get(e.target_id);

    const BOTTOM_SOURCE_TYPES = new Set(['start', 'supervisor', 'trigger', 'document_ingestion']);
    const TOP_SOURCE_TYPES = new Set(['agent', 'human']);
    const TOP_TARGET_TYPES = new Set(['end', 'agent', 'human', 'start', 'document_ingestion']);
    const INTERMEDIATE_TYPES = new Set(['rag', 'router']);
    const PEER_TYPES = new Set(['agent', 'human']);

    const isPeerToPeer =
      PEER_TYPES.has(sourceType ?? '') && PEER_TYPES.has(targetType ?? '');

    let sourceHandle: string;
    if (isPeerToPeer) {
      sourceHandle = 'source-right';
    } else if (BOTTOM_SOURCE_TYPES.has(sourceType ?? '')) {
      sourceHandle = 'source-bottom';
    } else if (INTERMEDIATE_TYPES.has(sourceType ?? '') && TOP_SOURCE_TYPES.has(targetType ?? '')) {
      sourceHandle = 'source-bottom';
    } else if (TOP_SOURCE_TYPES.has(sourceType ?? '') && INTERMEDIATE_TYPES.has(targetType ?? '')) {
      sourceHandle = 'source-top';
    } else if (TOP_SOURCE_TYPES.has(sourceType ?? '')) {
      sourceHandle = 'source-top';
    } else {
      sourceHandle = isConditional ? 'source-right' : 'source-left';
    }

    let targetHandle: string;
    if (isPeerToPeer) {
      targetHandle = 'target-left';
    } else if (TOP_SOURCE_TYPES.has(targetType ?? '') && INTERMEDIATE_TYPES.has(sourceType ?? '')) {
      targetHandle = 'target-top';
    } else if (INTERMEDIATE_TYPES.has(targetType ?? '') && TOP_SOURCE_TYPES.has(sourceType ?? '')) {
      targetHandle = 'target-bottom';
    } else if (INTERMEDIATE_TYPES.has(targetType ?? '') && BOTTOM_SOURCE_TYPES.has(sourceType ?? '')) {
      targetHandle = 'target-top';
    } else if (TOP_TARGET_TYPES.has(targetType ?? '')) {
      targetHandle = 'target-top';
    } else if (targetType === 'supervisor') {
      targetHandle = sourceType === 'start' ? 'target-top' : 'target-bottom';
    } else {
      targetHandle = isConditional ? 'target-right' : 'target-left';
    }

    if (e.source_handle) sourceHandle = e.source_handle;
    if (e.target_handle) targetHandle = e.target_handle;

    const edge: Edge = {
      id: e.id,
      source: e.source_id,
      target: e.target_id,
      sourceHandle,
      targetHandle,
      label: e.condition || undefined,
      type: 'default',
      animated: isConditional,
      style: { stroke: color, strokeWidth: 2 },
      markerEnd: {
        type: MarkerType.ArrowClosed,
        color,
        width: 20,
        height: 20,
      },
    };

    return edge;
  });
}
