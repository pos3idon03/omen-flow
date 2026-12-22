import { beforeEach, describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { ReactFlowProvider, type NodeProps } from '@xyflow/react';
import HumanNode from '../components/editor/CustomNodes/HumanNode';
import { useRolesStore } from '../stores/rolesStore';

const show = (config: object) => render(
  <ReactFlowProvider><HumanNode {...({ id: 'n', data: { label: 'Check', config } } as unknown as NodeProps)} /></ReactFlowProvider>,
);

describe('an Approval on the canvas', () => {
  beforeEach(() => useRolesStore.setState({
    operationalRoles: [{ id: 'r', name: 'Finance', description: '', members: [] }] as never,
    fetchOperationalRoles: vi.fn().mockResolvedValue(undefined),
  }));

  it.each([
    [{}, 'Approver: Any builder'],
    [{ operational_role_id: 'r' }, 'Approver: Finance'],
    [{ operational_role_id: 'unknown' }, 'Approver: Chosen role'],
  ])('says who answers: %j', (config, text) => {
    show(config);
    expect(screen.getByText(text)).toBeInTheDocument();
  });

  it('has an arrow for each answer', () => {
    show({});
    expect(screen.getByTitle('Arrow when approved')).toHaveAttribute('data-handleid', 'approved');
    expect(screen.getByTitle('Arrow when rejected')).toHaveAttribute('data-handleid', 'rejected');
  });
});
