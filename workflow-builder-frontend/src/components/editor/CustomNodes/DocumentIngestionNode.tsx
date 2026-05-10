import { FileSearch } from 'lucide-react';
import type { NodeProps } from '@xyflow/react';
import BaseNode from './BaseNode';

export default function DocumentIngestionNode({ data, selected }: NodeProps) {
  const d = data as Record<string, unknown>;
  const config = d.config as Record<string, unknown> | undefined;
  const badges: string[] = [];
  if (config?.chunking_strategy) badges.push(String(config.chunking_strategy));
  if (config?.chunk_size) badges.push(`${config.chunk_size} chars`);

  return (
    <BaseNode
      nodeType="document_ingestion"
      icon={<FileSearch size={14} />}
      label={String(d.label || '')}
      description={String(d.description || '')}
      selected={selected}
      badges={badges}
    />
  );
}
