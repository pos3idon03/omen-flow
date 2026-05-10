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
        className="!w-3 !h-3 !border-2 !border-red-500 !bg-spotify-node-bg"
      />
      <div
        className={`flex items-center gap-2 px-5 py-3 rounded-full border-2
          bg-spotify-node-bg shadow-sm transition-shadow duration-150
          ${selected ? 'shadow-lg shadow-red-500/30' : ''}`}
        style={{ borderColor: '#EF4444' }}
      >
        <Square size={14} className="text-red-500 fill-red-500" />
        <span className="text-sm font-bold text-red-500 uppercase tracking-wider">
          End
        </span>
      </div>
    </>
  );
}
