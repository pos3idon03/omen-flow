import { Network } from 'lucide-react';
import type { NodeProps } from '@xyflow/react';
import BaseNode from './BaseNode';

export default function RAGNode({ data, selected }: NodeProps) {
  const d = data as Record<string, unknown>;
  const config = d.config as Record<string, unknown> | undefined;
  const badges: string[] = [];
  if (config?.rag_store_id) badges.push('Connected');
  if (config?.use_graph !== false) badges.push('Graph');
  if (config?.use_vector !== false) badges.push('Vector');

  return (
    <BaseNode
      nodeType="rag"
      icon={<Network size={14} />}
      label={String(d.label || '')}
      description={String(d.description || '')}
      selected={selected}
      badges={badges}
    />
  );
}
