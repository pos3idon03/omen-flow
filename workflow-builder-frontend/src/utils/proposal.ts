import Dagre from '@dagrejs/dagre';
import type { Edge, Node } from '@xyflow/react';
import type { ExportBundleResponse } from '../api/exchange';
import { CONTROL_FLOW_TYPES, type NodeType, type RouterConfig } from '../types/node';
import type { Proposal, Step, StepEdge, StepNode } from '../types/workflowPlanner';
import { apiEdgesToFlow, apiNodesToFlow, drawArrows, ruleText } from './flowHelpers';

const STEP_WIDTH = 220;
/** The most that a step of this kind takes on the canvas. */
const HEIGHTS: Partial<Record<NodeType, number>> = { agent: 150, human: 175 };
const HEIGHT = 130;
const PILL = { width: 100, height: 48 };
const LETTER = 7.5;

export interface Point {
  x: number;
  y: number;
}
export interface Drawn {
  nodes: Node[];
  edges: Edge[];
}

const partsOf = ({ bundle }: Proposal) => bundle.workflows[0] as unknown as { nodes: StepNode[]; edges: StepEdge[] };

/** What a person calls a step: not the trigger, the start or the end. */
export function stepsOf(proposal: Proposal): Step[] {
  const planned = new Map(proposal.plan.steps.map((step) => [step.name, step]));
  return partsOf(proposal).nodes
    .filter((node) => !CONTROL_FLOW_TYPES.has(node.node_type))
    .map((node) => {
      const step = planned.get(node.name);
      return {
        ...node, why: step?.why ?? '', needsKnowledge: !!step?.needs_knowledge, templates: step?.templates ?? [], sharedAgent: step?.agent,
      };
    });
}

const sizeOf = (type: NodeType) =>
  (CONTROL_FLOW_TYPES.has(type) ? PILL : { width: STEP_WIDTH, height: HEIGHTS[type] ?? HEIGHT });

/** The arrows that lead to a step which was there before. */
function arrowsBack(first: string, edges: Edge[]): Set<string> {
  const back = new Set<string>();
  const done = new Set<string>();
  const above = new Set<string>();
  const visit = (id: string) => {
    above.add(id);
    for (const edge of edges) {
      if (edge.source !== id) continue;
      if (above.has(edge.target)) back.add(edge.id);
      else if (!done.has(edge.target)) visit(edge.target);
    }
    above.delete(id);
    done.add(id);
  };
  visit(first);
  return back;
}

/** Where an arrow back goes round: right of all steps, and past those that stand beside its two ends. */
export interface WayBack {
  lane: number;
  /** The heights between two rows at which it leaves and comes in. None when nothing is in its way. */
  out?: number;
  into?: number;
}

/**
 * The proposal as the canvas draws it. Closer together than the editor lays out a workflow, and with a way and room for
 * its label for each arrow, so that two arrows to the same step do not lie over each other.
 */
export function drawProposal(proposal: Proposal): Drawn {
  const parts = partsOf(proposal);
  const plain = apiNodesToFlow(parts.nodes);
  const edges = apiEdgesToFlow(parts.edges);
  // The labels do not depend on the places.
  const labels = new Map(drawArrows(plain, edges).map((edge) => [edge.id, edge.label as string | undefined]));
  const back = arrowsBack(plain[0].id, edges);

  const graph = new Dagre.graphlib.Graph({ multigraph: true });
  graph.setGraph({ rankdir: 'TB', nodesep: 40, edgesep: 24, ranksep: 56 });
  for (const node of plain) graph.setNode(node.id, { ...sizeOf(node.type as NodeType) });
  for (const { id, source, target } of edges) {
    if (back.has(id)) continue;
    const label = labels.get(id);
    graph.setEdge(source, target, label ? { width: label.length * LETTER + 12, height: 24, labelpos: 'c' } : {}, id);
  }
  Dagre.layout(graph);

  // An Approval has "Approved" at its left and "Rejected" at its right: turned round when more arrows would cross so.
  const answerTo = (source: string, condition: string) => {
    const edge = edges.find((e) => e.source === source && e.data?.condition === condition && !back.has(e.id));
    return edge && graph.node(edge.target).x;
  };
  const crossed = plain.reduce((sum, { id }) => {
    const [approved, rejected] = [answerTo(id, 'approved'), answerTo(id, 'rejected')];
    return approved === undefined || rejected === undefined ? sum : sum + Math.sign(approved - rejected);
  }, 0);
  const turn = crossed > 0 ? -1 : 1;

  const nodes = plain.map((node) => {
    const { x, y, width, height } = graph.node(node.id);
    return { ...node, position: { x: x * turn - width / 2, y: y - height / 2 }, ...(width === STEP_WIDTH && { width }) };
  });

  const ways = new Map(edges.filter(({ id }) => !back.has(id)).map(({ id, source, target }) => {
    const { points, x = 0, y = 0 } = graph.edge(source, target, id) as { points: Point[]; x?: number; y?: number };
    const turned = points.slice(1, -1).map((point) => ({ x: point.x * turn, y: point.y }));
    return [id, { points: turned, label: { x: x * turn, y } }];
  }));
  // The two answers change their ways when those cross, if both go equally far.
  for (const { id, source, target, data } of edges) {
    if (data?.condition !== 'approved') continue;
    const other = edges.find((edge) => edge.source === source && edge.data?.condition === 'rejected');
    const [mine, its] = [ways.get(id), other && ways.get(other.id)];
    if (!other || !mine || !its || mine.points.length !== its.points.length) continue;
    const isInOrder = graph.node(target).x * turn <= graph.node(other.target).x * turn;
    if (isInOrder && mine.label.x > its.label.x) ways.set(id, its).set(other.id, mine);
  }

  const boxes = plain.map(({ id }) => {
    const { x, y, width, height } = graph.node(id);
    return { id, right: x * turn + width / 2, top: y - height / 2, bottom: y + height / 2 };
  });
  const right = Math.max(...boxes.map((box) => box.right));
  /** The steps at the right of this one in the same row. */
  const beside = (id: string) => {
    const mine = boxes.find((box) => box.id === id)!;
    return boxes.filter((box) => box.right > mine.right && box.top < mine.bottom && box.bottom > mine.top);
  };
  const wayBack = (source: string, target: string, index: number): WayBack => {
    const [last, first] = [beside(source), beside(target)];
    return {
      lane: right + 40 * (index + 1),
      ...(last.length > 0 && { out: Math.max(...last.map(({ bottom }) => bottom)) + 14 }),
      ...(first.length > 0 && { into: Math.min(...first.map(({ top }) => top)) - 14 }),
    };
  };
  const backInOrder = [...back];
  return {
    nodes,
    edges: drawArrows(nodes, edges).map((edge) => ({
      ...edge,
      type: 'routed',
      data: {
        ...edge.data,
        ...(back.has(edge.id) ? { back: wayBack(edge.source, edge.target, backInOrder.indexOf(edge.id)) } : ways.get(edge.id)),
      },
    })),
  };
}

/**
 * A copy of the bundle with the places of the diagram. Without them the editor lays out the whole workflow again after
 * somebody has moved one step.
 */
export function bundleWithPlaces(proposal: Proposal): ExportBundleResponse {
  const places = new Map(drawProposal(proposal).nodes.map((node) => [node.id, node.position]));
  const { bundle } = proposal;
  return {
    ...bundle,
    workflows: bundle.workflows.map((workflow) => ({
      ...workflow,
      nodes: workflow.nodes.map((node) => ({
        ...node, config: { ...(node.config as object), position: places.get(node.id as string) },
      })),
    })),
  };
}

/** The ways out of a step: when each is taken, in full, and where it leads. For people who do not see the arrows. */
export function waysOf(step: StepNode, { nodes, edges }: Drawn): { when: string; to: string }[] {
  const names = new Map(nodes.map((node) => [node.id, node.data.label as string]));
  return edges.filter((edge) => edge.source === step.id).map((edge) => ({
    when: step.node_type === 'router' ? ruleText(step.config as RouterConfig, edge.target) : (edge.label as string | undefined) ?? '',
    to: names.get(edge.target) ?? '',
  }));
}

export const fileNameOf = (name: string) =>
  `${name.trim().replace(/[^\p{L}\p{N}]+/gu, '-').replace(/^-|-$/g, '') || 'workflow'}.json`;
