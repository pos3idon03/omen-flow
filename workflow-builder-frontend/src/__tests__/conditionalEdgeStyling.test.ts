import { describe, it, expect } from 'vitest';
import { MarkerType } from '@xyflow/react';
import { apiEdgesToFlow, EDGE_COLOR_NORMAL, EDGE_COLOR_CONDITIONAL } from '../utils/flowHelpers';
import type { EdgeResponse } from '../types/edge';

describe('conditional edge markers (single-direction arrow)', () => {
  it('conditional edges have only markerEnd (no markerStart)', () => {
    const nodeTypeMap = new Map([
      ['sup1', 'supervisor'],
      ['agent1', 'agent'],
    ]);
    const apiEdge: EdgeResponse = {
      id: 'e1',
      workflow_id: 'wf1',
      source_id: 'sup1',
      target_id: 'agent1',
      condition: 'next_nodes',
    };

    const [edge] = apiEdgesToFlow([apiEdge], nodeTypeMap);

    expect(edge.markerEnd).toEqual({
      type: MarkerType.ArrowClosed,
      color: EDGE_COLOR_CONDITIONAL,
      width: 20,
      height: 20,
    });
    expect(edge.markerStart).toBeUndefined();
    expect(edge.animated).toBe(true);
  });

  it('normal edges do NOT have markerStart', () => {
    const nodeTypeMap = new Map([
      ['agent1', 'agent'],
      ['sup1', 'supervisor'],
    ]);
    const apiEdge: EdgeResponse = {
      id: 'e2',
      workflow_id: 'wf1',
      source_id: 'agent1',
      target_id: 'sup1',
      condition: null,
    };

    const [edge] = apiEdgesToFlow([apiEdge], nodeTypeMap);

    expect(edge.markerStart).toBeUndefined();
    expect(edge.markerEnd).toEqual({
      type: MarkerType.ArrowClosed,
      color: EDGE_COLOR_NORMAL,
      width: 20,
      height: 20,
    });
    expect(edge.animated).toBe(false);
  });

  it('neither normal nor conditional edges have markerStart', () => {
    const nodeTypeMap = new Map([
      ['s1', 'start'],
      ['sup1', 'supervisor'],
      ['agent1', 'agent'],
    ]);
    const edges: EdgeResponse[] = [
      { id: 'e1', workflow_id: 'wf1', source_id: 's1', target_id: 'sup1', condition: null },
      { id: 'e2', workflow_id: 'wf1', source_id: 'sup1', target_id: 'agent1', condition: 'next_nodes' },
    ];

    const result = apiEdgesToFlow(edges, nodeTypeMap);

    expect(result[0].markerStart).toBeUndefined();
    expect(result[1].markerStart).toBeUndefined();
  });
});
