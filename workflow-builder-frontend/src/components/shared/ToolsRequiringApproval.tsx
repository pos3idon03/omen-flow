import { useId } from 'react';
import type { ToolResponse } from '../../types/tool';

interface ToolsRequiringApprovalProps {
  tools: ToolResponse[];
  /** Ids of the tools the agent uses. */
  skills: string[];
  /** Ids of the tools that wait for a reviewer. */
  selected: string[];
  onChange: (selected: string[]) => void;
}

export default function ToolsRequiringApproval({ tools, skills, selected, onChange }: ToolsRequiringApprovalProps) {
  const titleId = useId();
  const byId = new Map(tools.map((t) => [t.id, t]));
  // What is stored stays visible, so that it can be taken off.
  const ids = [...new Set([...skills, ...selected])];
  if (ids.length === 0) return null;

  return (
    <div role="group" aria-labelledby={titleId}>
      <p id={titleId} className="text-sm font-medium text-ink mb-1">Tools Requiring Approval</p>
      <p className="text-xs text-ink-muted mb-2">Every use of the selected tools waits for a reviewer.</p>
      <div className="flex flex-wrap gap-1.5">
        {ids.map((id) => {
          const on = selected.includes(id);
          return (
            <button
              key={id}
              type="button"
              aria-pressed={on}
              onClick={() => onChange(on ? selected.filter((s) => s !== id) : [...selected, id])}
              className={`px-2 py-0.5 rounded-md text-xs border transition-colors ${
                on
                  ? 'bg-accent-soft border-accent text-accent-ink'
                  : 'bg-transparent border-line-strong text-ink-muted hover:border-accent/40'
              }`}
            >
              {byId.get(id)?.name ?? id}
            </button>
          );
        })}
      </div>
    </div>
  );
}
