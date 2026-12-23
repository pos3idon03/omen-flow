import { Play } from 'lucide-react';
import { Handle, Position } from '@xyflow/react';
import type { NodeProps } from '@xyflow/react';

export default function StartNode({ selected }: NodeProps) {
  return (
    <>
      <Handle
        type="target"
        position={Position.Top}
        id="target-top"
        className="!w-3 !h-3 !border-2 !border-success !bg-surface"
      />
      <div
        className={`flex items-center gap-2 px-5 py-3 rounded-full border-2
          bg-surface shadow-card transition-shadow
          ${selected ? 'ring-2 ring-focus' : ''}`}
        style={{ borderColor: 'rgb(var(--success))' }}
      >
        <Play size={16} className="text-success fill-success" />
        <span className="text-sm font-semibold text-success">
          Start
        </span>
      </div>
      <Handle
        type="source"
        position={Position.Bottom}
        id="source-bottom"
        className="!w-3 !h-3 !border-2 !border-success !bg-surface"
      />
    </>
  );
}
