import { Shield } from 'lucide-react';
import type { ToolResponse } from '../../types/tool';

interface GuardButtonProps {
  tool: ToolResponse;
  guarded: boolean;
  onConfigure: () => void;
}

export default function GuardButton({ tool, guarded, onConfigure }: GuardButtonProps) {
  const label = `Guard settings of ${tool.name}`;
  return (
    <button
      type="button"
      onClick={(e) => {
        e.preventDefault();
        e.stopPropagation();
        onConfigure();
      }}
      className={`p-1 rounded transition-colors shrink-0 ${guarded ? 'text-amber-400 hover:text-amber-300' : 'text-spotify-silver hover:text-spotify-white'}`}
      title={label}
      aria-label={label}
    >
      <Shield size={13} />
    </button>
  );
}
