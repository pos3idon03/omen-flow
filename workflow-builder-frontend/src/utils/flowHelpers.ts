import Dagre from '@dagrejs/dagre';
import { type Node, type Edge, MarkerType } from '@xyflow/react';
import type { NodeResponse, RouterConfig, RuleCondition, RuleOperator } from '../types/node';
import type { EdgeResponse } from '../types/edge';
import { NODE_TYPE_COLORS } from '../types/node';

const NODE_WIDTH = 250;
const NODE_HEIGHT = 120;
const LABEL_LENGTH = 28;

export const EDGE_COLOR_NORMAL = 'rgb(var(--line-strong))';
export const EDGE_COLOR_APPROVED = 'rgb(var(--success))';
export const EDGE_COLOR_REJECTED = 'rgb(var(--danger))';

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

export function apiNodesToFlow(apiNodes: Omit<NodeResponse, 'workflow_id'>[]): Node[] {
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
        borderColor: NODE_TYPE_COLORS[n.node_type] || 'rgb(var(--accent))',
      },
    };
  });
}

export function apiEdgesToFlow(apiEdges: Omit<EdgeResponse, 'workflow_id'>[]): Edge[] {
  return apiEdges.map((e) => ({
    id: e.id,
    source: e.source_id,
    target: e.target_id,
    sourceHandle: e.source_handle,
    targetHandle: e.target_handle,
    data: { condition: e.condition },
  }));
}

const OPERATOR_SIGNS: Record<RuleOperator, string> = {
  contains: 'contains',
  equals: '=',
  greater_than: '>',
  less_than: '<',
};

/** The rules of a Decision. The API and an import may have stored something else in their place. */
export function rulesOf(config: RouterConfig): RuleCondition[] {
  return Array.isArray(config.conditions) ? config.conditions.filter((c) => c && typeof c === 'object') : [];
}

/** What to change in the value of a rule. The server refuses a workflow with such a value. */
export function valueProblem({ operator, value }: RuleCondition): string {
  const text = String(value ?? '').trim();
  if (operator === 'contains' && !text) return 'Write the text to look for.';
  if ((operator === 'greater_than' || operator === 'less_than') && !/^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i.test(text)) {
    return 'Write the number without a separator, for example 1000.';
  }
  return '';
}

/** One rule in words. */
export const conditionText = (c: RuleCondition) => `${c.field || 'text'} ${OPERATOR_SIGNS[c.operator]} ${c.value ?? ''}`;

/** When a Decision by rule takes the arrow to this step. Empty for one by decision model. */
export function ruleText(config: RouterConfig, targetId: string): string {
  if (config.router_type === 'decision') return '';
  const reasons = rulesOf(config)
    .filter((c) => c.target === targetId)
    .map(conditionText);
  if (config.otherwise_route === targetId) reasons.push('Otherwise');
  return reasons.join(' or ');
}

function ruleLabel(config: RouterConfig, targetId: string): string | undefined {
  const label = ruleText(config, targetId);
  return label.length > LABEL_LENGTH ? `${label.slice(0, LABEL_LENGTH - 1)}…` : label || undefined;
}

const CONDITION_LOOK: Record<string, { label: string; color: string }> = {
  approved: { label: 'Approved', color: EDGE_COLOR_APPROVED },
  rejected: { label: 'Rejected', color: EDGE_COLOR_REJECTED },
};

function sourceHandleOf(source: Node | undefined, edge: Edge, goesBack: boolean): string {
  // Always one of the handles of ApprovalNode: older arrows were stored with others.
  if (source?.type === 'human') {
    const condition = String(edge.data?.condition);
    return condition in CONDITION_LOOK ? condition : 'source-bottom';
  }
  if (source?.type === 'start' || source?.type === 'trigger') return 'source-bottom';
  if (goesBack) return 'source-right';
  return edge.sourceHandle === 'source-right' ? 'source-right' : 'source-bottom';
}

function targetHandleOf(target: Node | undefined, edge: Edge, goesBack: boolean): string {
  if (target?.type === 'start' || target?.type === 'end') return 'target-top';
  if (goesBack) return 'target-right';
  return ['target-left', 'target-right'].includes(edge.targetHandle ?? '') ? edge.targetHandle! : 'target-top';
}

/** The arrows as they are drawn: where they begin and end, colour and label follow from the steps they connect. */
export function drawArrows(nodes: Node[], edges: Edge[]): Edge[] {
  const byId = new Map(nodes.map((n) => [n.id, n]));

  return edges.map((edge) => {
    const source = byId.get(edge.source);
    const target = byId.get(edge.target);
    const goesBack = !!source && !!target && target.position.y < source.position.y - NODE_HEIGHT / 2;
    const look = CONDITION_LOOK[edge.data?.condition as string];
    const color = look?.color ?? EDGE_COLOR_NORMAL;

    return {
      ...edge,
      sourceHandle: sourceHandleOf(source, edge, goesBack),
      targetHandle: targetHandleOf(target, edge, goesBack),
      label: look?.label ?? (source?.type === 'router' ? ruleLabel(source.data.config as RouterConfig, edge.target) : undefined),
      labelStyle: { fill: 'rgb(var(--ink))', fontSize: 12, fontWeight: 600 },
      labelBgStyle: { fill: 'rgb(var(--surface))' },
      labelBgPadding: [6, 3],
      labelBgBorderRadius: 4,
      // An arrow back runs beside the steps, not behind them.
      ...(goesBack ? { type: 'smoothstep', pathOptions: { offset: 40, borderRadius: 16 } } : { type: 'default' }),
      style: { stroke: color, strokeWidth: 2 },
      markerEnd: { type: MarkerType.ArrowClosed, color, width: 20, height: 20 },
    } as Edge;
  });
}
