import { Shield } from 'lucide-react';
import { LIBRARY_SOURCES, type ToolResponse } from '../../types/tool';

interface GuardButtonProps {
  tool: ToolResponse;
  guarded: boolean;
  onConfigure: () => void;
  onTurnOff: () => void;
}

/** Tools that run at Google cannot wait for a reviewer, so a guard saved on one can only be turned off. */
export default function GuardButton({ tool, guarded, onConfigure, onTurnOff }: GuardButtonProps) {
  const atGoogle = LIBRARY_SOURCES.has(tool.source_tool);
  if (atGoogle && !guarded) return null;
  const label = atGoogle ? `Turn off the guard of ${tool.name}` : `Guard settings of ${tool.name}`;
  return (
    <button
      type="button"
      onClick={(e) => {
        e.preventDefault();
        e.stopPropagation();
        if (atGoogle) onTurnOff();
        else onConfigure();
      }}
      className={`p-1 rounded transition-colors shrink-0 ${guarded ? 'text-amber-400 hover:text-amber-300' : 'text-spotify-silver hover:text-spotify-white'}`}
      title={label}
      aria-label={label}
    >
      <Shield size={13} />
    </button>
  );
}
