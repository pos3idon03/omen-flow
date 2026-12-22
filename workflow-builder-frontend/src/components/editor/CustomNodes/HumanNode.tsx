import { useEffect } from 'react';
import { User } from 'lucide-react';
import { Position } from '@xyflow/react';
import type { NodeProps } from '@xyflow/react';
import { useRolesStore } from '../../../stores/rolesStore';
import type { HumanConfig } from '../../../types/node';
import BaseNode, { type SourceHandle } from './BaseNode';

const ANSWERS: SourceHandle[] = [
  { position: Position.Bottom, id: 'approved', label: 'Arrow when approved', style: { left: 32 }, className: '!border-green-600' },
  { position: Position.Right, id: 'rejected', label: 'Arrow when rejected', style: { top: 'calc(100% - 18px)' }, className: '!border-red-600' },
  // Only holds arrows that are followed after either answer; new ones are drawn from the two above.
  { position: Position.Bottom, id: 'source-bottom', className: '!opacity-0 !pointer-events-none', connectable: false },
];

export default function HumanNode({ data, selected }: NodeProps) {
  const d = data as Record<string, unknown>;
  const config = (d.config ?? {}) as HumanConfig;
  const roleId = config.operational_role_id;
  const role = useRolesStore((s) => s.operationalRoles.find((r) => r.id === roleId));
  const fetchRoles = useRolesStore((s) => s.fetchOperationalRoles);

  useEffect(() => {
    // Without the names the node says "Chosen role".
    if (roleId && !role) fetchRoles().catch(() => {});
  }, [roleId, role, fetchRoles]);

  const who = roleId ? role?.name ?? 'Chosen role' : 'Any builder';

  return (
    <BaseNode
      nodeType="human"
      icon={<User size={14} />}
      label={String(d.label || '')}
      description={String(d.description || '')}
      selected={selected}
      badges={[`Approver: ${who}`, ...(config.notification_channel === 'slack' ? ['Slack'] : [])]}
      sources={ANSWERS}
    >
      <div className="flex justify-between border-t border-spotify-line/40 px-3 py-2 text-[11px] font-semibold">
        <span className="text-green-600">Approved</span>
        <span className="text-red-500">Rejected</span>
      </div>
    </BaseNode>
  );
}
