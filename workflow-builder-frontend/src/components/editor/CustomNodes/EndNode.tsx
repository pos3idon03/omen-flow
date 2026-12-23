import { Square } from 'lucide-react';
import { Handle, Position } from '@xyflow/react';
import type { NodeProps } from '@xyflow/react';

export default function EndNode({ selected }: NodeProps) {
  return (
    <>
      <Handle
        type="target"
        position={Position.Top}
        id="target-top"
        className="!w-3 !h-3 !border-2 !border-danger !bg-surface"
      />
      <div
        className={`flex items-center gap-2 px-5 py-3 rounded-full border-2
          bg-surface shadow-card transition-shadow
          ${selected ? 'ring-2 ring-focus' : ''}`}
        style={{ borderColor: 'rgb(var(--danger))' }}
      >
        <Square size={14} className="text-danger fill-danger" />
        <span className="text-sm font-semibold text-danger">
          End
        </span>
      </div>
    </>
  );
}
