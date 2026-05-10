import { describe, it, expect } from 'vitest';
import { MarkerType } from '@xyflow/react';
import { apiEdgesToFlow, EDGE_COLOR_NORMAL, EDGE_COLOR_CONDITIONAL } from '../utils/flowHelpers';
import type { EdgeResponse } from '../types/edge';

describe('apiEdgesToFlow', () => {
  it('routes agent->supervisor normal edges via top->bottom handles', () => {
    const nodeTypeMap = new Map([
      ['agent1', 'agent'],
      ['sup1', 'supervisor'],
    ]);
    const apiEdge: EdgeResponse = {
      id: 'e1',
      workflow_id: 'wf1',
      source_id: 'agent1',
      target_id: 'sup1',
      condition: null,
    };

    const [edge] = apiEdgesToFlow([apiEdge], nodeTypeMap);

    expect(edge.id).toBe('e1');
    expect(edge.source).toBe('agent1');
    expect(edge.target).toBe('sup1');
    expect(edge.sourceHandle).toBe('source-top');
    expect(edge.targetHandle).toBe('target-bottom');
    expect(edge.animated).toBe(false);
    expect(edge.style).toEqual({ stroke: EDGE_COLOR_NORMAL, strokeWidth: 2 });
    expect(edge.markerEnd).toEqual({
      type: MarkerType.ArrowClosed,
      color: EDGE_COLOR_NORMAL,
      width: 20,
      height: 20,
    });
  });

  it('routes supervisor->agent conditional edges via bottom->top handles', () => {
    const nodeTypeMap = new Map([
      ['sup1', 'supervisor'],
      ['agent1', 'agent'],
    ]);
    const apiEdge: EdgeResponse = {
      id: 'e2',
      workflow_id: 'wf1',
      source_id: 'sup1',
      target_id: 'agent1',
      condition: 'next_nodes',
    };

    const [edge] = apiEdgesToFlow([apiEdge], nodeTypeMap);

    expect(edge.sourceHandle).toBe('source-bottom');
    expect(edge.targetHandle).toBe('target-top');
    expect(edge.animated).toBe(true);
    expect(edge.label).toBe('next_nodes');
    expect(edge.style).toEqual({ stroke: EDGE_COLOR_CONDITIONAL, strokeWidth: 2 });
    expect(edge.markerEnd).toEqual({
      type: MarkerType.ArrowClosed,
      color: EDGE_COLOR_CONDITIONAL,
      width: 20,
      height: 20,
    });
    expect(edge.markerStart).toBeUndefined();
  });

  it('routes start/end edges via correct handles', () => {
    const nodeTypeMap = new Map([
      ['s1', 'start'],
      ['sup1', 'supervisor'],
      ['e1', 'end'],
    ]);
    const edges: EdgeResponse[] = [
      { id: 'e-start', workflow_id: 'wf1', source_id: 's1', target_id: 'sup1', condition: null },
      { id: 'e-end', workflow_id: 'wf1', source_id: 'sup1', target_id: 'e1', condition: null },
    ];

    const result = apiEdgesToFlow(edges, nodeTypeMap);

    expect(result[0].sourceHandle).toBe('source-bottom');
    expect(result[0].targetHandle).toBe('target-top');
    expect(result[1].sourceHandle).toBe('source-bottom');
    expect(result[1].targetHandle).toBe('target-top');
  });

  it('handles a mix of normal, conditional, and start/end edges', () => {
    const nodeTypeMap = new Map([
      ['s1', 'start'],
      ['sup1', 'supervisor'],
      ['agent1', 'agent'],
      ['e1', 'end'],
    ]);
    const edges: EdgeResponse[] = [
      { id: 'e1', workflow_id: 'wf1', source_id: 's1', target_id: 'sup1', condition: null },
      { id: 'e2', workflow_id: 'wf1', source_id: 'sup1', target_id: 'agent1', condition: 'next_nodes' },
      { id: 'e3', workflow_id: 'wf1', source_id: 'agent1', target_id: 'sup1', condition: null },
      { id: 'e4', workflow_id: 'wf1', source_id: 'sup1', target_id: 'e1', condition: null },
    ];

    const result = apiEdgesToFlow(edges, nodeTypeMap);

    expect(result).toHaveLength(4);
    expect(result[0].sourceHandle).toBe('source-bottom');
    expect(result[0].targetHandle).toBe('target-top');
    expect(result[1].sourceHandle).toBe('source-bottom');
    expect(result[1].targetHandle).toBe('target-top');
    expect(result[2].sourceHandle).toBe('source-top');
    expect(result[2].targetHandle).toBe('target-bottom');
    expect(result[3].sourceHandle).toBe('source-bottom');
    expect(result[3].targetHandle).toBe('target-top');
  });

  it('routes trigger->start edges via bottom->top handles', () => {
    const nodeTypeMap = new Map([
      ['trig1', 'trigger'],
      ['s1', 'start'],
    ]);
    const apiEdge: EdgeResponse = {
      id: 'e-trig',
      workflow_id: 'wf1',
      source_id: 'trig1',
      target_id: 's1',
      condition: null,
    };

    const [edge] = apiEdgesToFlow([apiEdge], nodeTypeMap);

    expect(edge.sourceHandle).toBe('source-bottom');
    expect(edge.targetHandle).toBe('target-top');
    expect(edge.animated).toBe(false);
    expect(edge.style).toEqual({ stroke: EDGE_COLOR_NORMAL, strokeWidth: 2 });
  });

  it('routes agent->agent peer edges via right->left handles (must exist on AgentNode)', () => {
    const nodeTypeMap = new Map([
      ['a1', 'agent'],
      ['a2', 'agent'],
    ]);
    const apiEdge: EdgeResponse = {
      id: 'e-peer',
      workflow_id: 'wf1',
      source_id: 'a1',
      target_id: 'a2',
      condition: null,
    };

    const [edge] = apiEdgesToFlow([apiEdge], nodeTypeMap);

    expect(edge.sourceHandle).toBe('source-right');
    expect(edge.targetHandle).toBe('target-left');
  });

  it('routes human node edges via top handles', () => {
    const nodeTypeMap = new Map([
      ['sup1', 'supervisor'],
      ['human1', 'human'],
    ]);
    const edges: EdgeResponse[] = [
      { id: 'e1', workflow_id: 'wf1', source_id: 'sup1', target_id: 'human1', condition: 'next_nodes' },
      { id: 'e2', workflow_id: 'wf1', source_id: 'human1', target_id: 'sup1', condition: null },
    ];

    const result = apiEdgesToFlow(edges, nodeTypeMap);

    expect(result[0].sourceHandle).toBe('source-bottom');
    expect(result[0].targetHandle).toBe('target-top');
    expect(result[1].sourceHandle).toBe('source-top');
    expect(result[1].targetHandle).toBe('target-bottom');
  });

  it('routes rag->agent edges via rag-bottom to agent-top handles', () => {
    const nodeTypeMap = new Map([
      ['rag1', 'rag'],
      ['agent1', 'agent'],
    ]);
    const apiEdge: EdgeResponse = {
      id: 'e-rag-agent',
      workflow_id: 'wf1',
      source_id: 'rag1',
      target_id: 'agent1',
      condition: null,
    };

    const [edge] = apiEdgesToFlow([apiEdge], nodeTypeMap);

    expect(edge.sourceHandle).toBe('source-bottom');
    expect(edge.targetHandle).toBe('target-top');
    expect(edge.animated).toBe(false);
    expect(edge.style).toEqual({ stroke: EDGE_COLOR_NORMAL, strokeWidth: 2 });
  });

  it('routes agent->rag edges via agent-top to rag-bottom handles', () => {
    const nodeTypeMap = new Map([
      ['agent1', 'agent'],
      ['rag1', 'rag'],
    ]);
    const apiEdge: EdgeResponse = {
      id: 'e-agent-rag',
      workflow_id: 'wf1',
      source_id: 'agent1',
      target_id: 'rag1',
      condition: null,
    };

    const [edge] = apiEdgesToFlow([apiEdge], nodeTypeMap);

    expect(edge.sourceHandle).toBe('source-top');
    expect(edge.targetHandle).toBe('target-bottom');
    expect(edge.animated).toBe(false);
    expect(edge.style).toEqual({ stroke: EDGE_COLOR_NORMAL, strokeWidth: 2 });
  });

  it('routes bidirectional rag-agent edges through bottom of rag and top of agent', () => {
    const nodeTypeMap = new Map([
      ['agent1', 'agent'],
      ['rag1', 'rag'],
    ]);
    const edges: EdgeResponse[] = [
      { id: 'e1', workflow_id: 'wf1', source_id: 'rag1', target_id: 'agent1', condition: null },
      { id: 'e2', workflow_id: 'wf1', source_id: 'agent1', target_id: 'rag1', condition: null },
    ];

    const result = apiEdgesToFlow(edges, nodeTypeMap);

    expect(result[0].sourceHandle).toBe('source-bottom');
    expect(result[0].targetHandle).toBe('target-top');
    expect(result[1].sourceHandle).toBe('source-top');
    expect(result[1].targetHandle).toBe('target-bottom');
  });

  it('routes supervisor->router edges via bottom->top handles', () => {
    const nodeTypeMap = new Map([
      ['sup1', 'supervisor'],
      ['router1', 'router'],
    ]);
    const apiEdge: EdgeResponse = {
      id: 'e-sup-router',
      workflow_id: 'wf1',
      source_id: 'sup1',
      target_id: 'router1',
      condition: null,
    };

    const [edge] = apiEdgesToFlow([apiEdge], nodeTypeMap);

    expect(edge.sourceHandle).toBe('source-bottom');
    expect(edge.targetHandle).toBe('target-top');
  });

  it('routes router->agent edges via bottom->top handles', () => {
    const nodeTypeMap = new Map([
      ['router1', 'router'],
      ['agent1', 'agent'],
    ]);
    const apiEdge: EdgeResponse = {
      id: 'e-router-agent',
      workflow_id: 'wf1',
      source_id: 'router1',
      target_id: 'agent1',
      condition: null,
    };

    const [edge] = apiEdgesToFlow([apiEdge], nodeTypeMap);

    expect(edge.sourceHandle).toBe('source-bottom');
    expect(edge.targetHandle).toBe('target-top');
  });

  it('uses stored source_handle and target_handle when present', () => {
    const nodeTypeMap = new Map([
      ['a1', 'agent'],
      ['a2', 'agent'],
    ]);
    const apiEdge: EdgeResponse = {
      id: 'e-stored',
      workflow_id: 'wf1',
      source_id: 'a1',
      target_id: 'a2',
      condition: null,
      source_handle: 'source-bottom',
      target_handle: 'target-top',
    };

    const [edge] = apiEdgesToFlow([apiEdge], nodeTypeMap);

    expect(edge.sourceHandle).toBe('source-bottom');
    expect(edge.targetHandle).toBe('target-top');
  });

  it('falls back to computed handles when stored handles are null', () => {
    const nodeTypeMap = new Map([
      ['a1', 'agent'],
      ['a2', 'agent'],
    ]);
    const apiEdge: EdgeResponse = {
      id: 'e-fallback',
      workflow_id: 'wf1',
      source_id: 'a1',
      target_id: 'a2',
      condition: null,
      source_handle: null,
      target_handle: null,
    };

    const [edge] = apiEdgesToFlow([apiEdge], nodeTypeMap);

    expect(edge.sourceHandle).toBe('source-right');
    expect(edge.targetHandle).toBe('target-left');
  });
});
