import { GitBranch } from 'lucide-react';
import type { NodeProps } from '@xyflow/react';
import BaseNode from './BaseNode';

export default function RouterNode({ data, selected }: NodeProps) {
  const d = data as Record<string, unknown>;
  const config = d.config as Record<string, unknown> | undefined;
  const badges = [config?.router_type === 'decision' ? 'By decision model' : 'By rule'];

  return (
    <BaseNode
      nodeType="router"
      icon={<GitBranch size={14} />}
      label={String(d.label || '')}
      description={String(d.description || '')}
      selected={selected}
      badges={badges}
    />
  );
}
