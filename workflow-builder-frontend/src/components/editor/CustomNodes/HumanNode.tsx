import { User } from 'lucide-react';
import type { NodeProps } from '@xyflow/react';
import BaseNode from './BaseNode';

export default function HumanNode({ data, selected }: NodeProps) {
  const d = data as Record<string, unknown>;

  return (
    <BaseNode
      nodeType="human"
      icon={<User size={14} />}
      label={String(d.label || '')}
      description={String(d.description || '')}
      selected={selected}
      badges={['clarifier']}
    />
  );
}
