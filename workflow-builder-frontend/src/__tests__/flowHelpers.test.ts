import { describe, it, expect } from 'vitest';
import {
  apiEdgesToFlow, apiNodesToFlow, drawArrows, EDGE_COLOR_APPROVED, EDGE_COLOR_NORMAL, EDGE_COLOR_REJECTED,
} from '../utils/flowHelpers';
import type { EdgeResponse } from '../types/edge';
import type { NodeType } from '../types/node';

const node = (id: string, node_type: NodeType, y: number, config: object = {}) => ({
  id, workflow_id: 'wf', node_type, name: id, description: '', config: { ...config, position: { x: 0, y } },
});
const NODES = [
  node('trigger', 'trigger', 0),
  node('start', 'start', 100),
  node('read', 'agent', 200),
  node('check', 'transformer', 400),
  node('decide', 'router', 600, {
    router_type: 'rule',
    conditions: [{ field: 'status', operator: 'equals', value: 'ok', target: 'end' }],
    otherwise_route: 'ask',
  }),
  node('ask', 'human', 800),
  node('end', 'end', 1000),
];

function arrow(source_id: string, target_id: string, more: Partial<EdgeResponse> = {}, nodes = NODES) {
  const edge = { id: 'e', workflow_id: 'wf', source_id, target_id, condition: null, ...more };
  return drawArrows(apiNodesToFlow(nodes), apiEdgesToFlow([edge]))[0];
}

describe('the arrows on the canvas', () => {
  it.each([['trigger', 'start'], ['start', 'read'], ['read', 'check'], ['check', 'decide'], ['decide', 'end']])(
    'go down from %s to %s', (from, to) => {
      expect(arrow(from, to)).toMatchObject({
        sourceHandle: 'source-bottom', targetHandle: 'target-top', type: 'default', style: { stroke: EDGE_COLOR_NORMAL },
      });
    },
  );

  it('stay at the side where the person drew them', () => {
    expect(arrow('read', 'check', { source_handle: 'source-right', target_handle: 'target-left' }))
      .toMatchObject({ sourceHandle: 'source-right', targetHandle: 'target-left' });
  });

  it('are drawn also when they were stored with a handle that is gone', () => {
    expect(arrow('read', 'check', { source_handle: 'source-top', target_handle: 'target-bottom' }))
      .toMatchObject({ sourceHandle: 'source-bottom', targetHandle: 'target-top' });
  });

  it('of an Approval carry its answers', () => {
    expect(arrow('ask', 'end', { condition: 'approved' }))
      .toMatchObject({ sourceHandle: 'approved', label: 'Approved', style: { stroke: EDGE_COLOR_APPROVED } });
    expect(arrow('ask', 'end', { condition: 'rejected' }))
      .toMatchObject({ sourceHandle: 'rejected', label: 'Rejected', style: { stroke: EDGE_COLOR_REJECTED } });
    expect(arrow('ask', 'end')).toMatchObject({ sourceHandle: 'source-bottom', label: undefined });
  });

  it('to an earlier step run beside the steps, and keep their direction', () => {
    expect(arrow('ask', 'read', { condition: 'rejected' }))
      .toMatchObject({ source: 'ask', target: 'read', sourceHandle: 'rejected', targetHandle: 'target-right', type: 'smoothstep' });
    expect(arrow('decide', 'read')).toMatchObject({ sourceHandle: 'source-right', targetHandle: 'target-right', type: 'smoothstep' });
  });

  it('of a Decision by rule say when they are taken', () => {
    expect(arrow('decide', 'end').label).toBe('status = ok');
    expect(arrow('decide', 'ask').label).toBe('Otherwise');
    expect(arrow('decide', 'read').label).toBeUndefined();
  });

  it('shorten a long rule, and join two that lead to the same step', () => {
    const decide = (conditions: object[], otherwise_route?: string) =>
      [node('decide', 'router', 0, { router_type: 'rule', conditions, otherwise_route }), node('end', 'end', 200)];
    const rule = (field: string, operator: string, value: string) => ({ field, operator, value, target: 'end' });

    expect(arrow('decide', 'end', {}, decide([rule('total', 'greater_than', '1000')], 'end')).label).toBe('total > 1000 or Otherwise');
    expect(arrow('decide', 'end', {}, decide([rule('', 'contains', 'a very long sentence to look for')])).label)
      .toBe('text contains a very long s…');
  });

  it.each([['a text', 'text'], ['nothing', null], ['holes', [null, { field: 'total', operator: 'less_than', value: 5, target: 'end' }]]])(
    'are drawn when %s stands in place of the rules', (_, conditions) => {
      const nodes = [node('decide', 'router', 0, { router_type: 'rule', conditions }), node('end', 'end', 200)];
      expect(arrow('decide', 'end', {}, nodes).label).toBe(Array.isArray(conditions) ? 'total < 5' : undefined);
    },
  );
});
