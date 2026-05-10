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
        className="!w-3 !h-3 !border-2 !border-green-500 !bg-spotify-node-bg"
      />
      <div
        className={`flex items-center gap-2 px-5 py-3 rounded-full border-2
          bg-spotify-node-bg shadow-sm transition-shadow duration-150
          ${selected ? 'shadow-lg shadow-green-500/30' : ''}`}
        style={{ borderColor: '#22C55E' }}
      >
        <Play size={16} className="text-green-500 fill-green-500" />
        <span className="text-sm font-bold text-green-500 uppercase tracking-wider">
          Start
        </span>
      </div>
      <Handle
        type="source"
        position={Position.Bottom}
        id="source-bottom"
        className="!w-3 !h-3 !border-2 !border-green-500 !bg-spotify-node-bg"
      />
    </>
  );
}
