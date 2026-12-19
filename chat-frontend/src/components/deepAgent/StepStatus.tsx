import { useState } from 'react';
import { Bot, ChevronDown, ChevronUp } from 'lucide-react';
import type { ActiveStep } from '../../stores/deepAgentStore';
import RunStatus from '../shared/RunStatus';

interface StepStatusProps {
  active: ActiveStep;
  /** How many steps the plan has. 0 when that is not known. */
  total: number;
}

/** The step of a plan that is at work: which one, what it is for and what happens now. */
export default function StepStatus({ active, total }: StepStatusProps) {
  const { step, agentName, description, label, startedAt } = active;
  const [expanded, setExpanded] = useState(false);
  const Chevron = expanded ? ChevronUp : ChevronDown;
  return (
    <div data-testid="step-status" className="flex items-start gap-3">
      <div className="shrink-0 w-7 h-7 rounded-full bg-spotify-green/20 flex items-center justify-center">
        <Bot size={14} aria-hidden className="text-spotify-green" />
      </div>
      <div className="min-w-0 w-full max-w-[85%] md:max-w-md rounded-xl px-3 py-2 bg-spotify-darkgray border border-spotify-gray">
        <p className="text-sm font-medium text-spotify-white [overflow-wrap:anywhere]">
          Step {step}{total >= step && ` of ${total}`}{agentName && ` · ${agentName}`}
        </p>
        {description && (
          <button
            type="button"
            aria-expanded={expanded}
            onClick={() => setExpanded(!expanded)}
            className="w-full min-h-[44px] md:min-h-0 my-1 flex items-center justify-between gap-2 rounded text-left text-sm
              text-spotify-silver hover:text-spotify-white transition-colors
              focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green"
          >
            <span className={`min-w-0 [overflow-wrap:anywhere] ${expanded ? 'whitespace-pre-wrap' : 'line-clamp-2'}`}>{description}</span>
            <Chevron size={14} aria-hidden className="shrink-0" />
          </button>
        )}
        <RunStatus top="-top-3" label={label} startedAt={startedAt} />
      </div>
    </div>
  );
}
