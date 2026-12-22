import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { ReactFlowProvider, type NodeProps } from '@xyflow/react';
import TransformerNode from '../components/editor/CustomNodes/TransformerNode';

describe('a Code step on the canvas', () => {
  it.each([
    [{ transform_type: 'code' }, true],
    [{ transform_type: 'code', approved_code_hash: 'h' }, false],
    [{ transform_type: 'json' }, false],
    [{}, false],
  ])('says whether its code waits for approval: %j', (config, waits) => {
    render(
      <ReactFlowProvider>
        <TransformerNode {...({ id: 'n', data: { label: 'Sum', config } } as unknown as NodeProps)} />
      </ReactFlowProvider>,
    );
    expect(screen.queryAllByText('Code needs approval')).toHaveLength(waits ? 1 : 0);
  });
});
