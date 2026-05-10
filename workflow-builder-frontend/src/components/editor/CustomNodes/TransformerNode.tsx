import { Shuffle } from 'lucide-react';
import type { NodeProps } from '@xyflow/react';
import BaseNode from './BaseNode';

export default function TransformerNode({ data, selected }: NodeProps) {
  const d = data as Record<string, unknown>;
  const config = d.config as Record<string, unknown> | undefined;
  const badges = config?.transform_type ? [String(config.transform_type)] : [];

  return (
    <BaseNode
      nodeType="transformer"
      icon={<Shuffle size={14} />}
      label={String(d.label || '')}
      description={String(d.description || '')}
      selected={selected}
      badges={badges}
    />
  );
}
