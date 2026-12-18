import type { ReactNode } from 'react';
import { Loader2 } from 'lucide-react';
import { useSteady } from '../../hooks/useSteady';
import type { AgentPlan } from '../../utils/runProgress';
import PlanProgress from './PlanProgress';
import RunTimer from './RunTimer';

interface RunStatusProps {
  /** What happens now. */
  label: string;
  /** Something beside it says already what happens now. */
  isSaid?: boolean;
  /** Nobody sees it, so it is not read aloud. */
  isHidden?: boolean;
  startedAt: number | null;
  plan?: AgentPlan;
  /** Whether other agents work too, so that the plan needs a name. */
  hasOthers?: boolean;
  /** The line stays at the top of what scrolls: this takes back the padding there. */
  top: '-top-3' | '-top-6';
  /** Stands before the time. */
  children?: ReactNode;
}

/** One line about what an agent does now, and how far its plan is. */
export default function RunStatus({ label, isSaid, isHidden, startedAt, plan, hasOthers, top, children }: RunStatusProps) {
  const status = useSteady(label);
  const finished = plan?.steps.filter((s) => s.status === 'done' || s.status === 'failed').length ?? 0;

  return (
    <>
      {/* In sight while the plan below it scrolls, with the background of what it stands in. */}
      <div className={`sticky ${top} bg-inherit py-0.5 flex flex-wrap items-start justify-between gap-x-3 gap-y-1`} data-testid="thinking-indicator">
        {!isSaid && (
          <div className="flex flex-1 basis-36 items-start gap-1.5 min-w-0 text-xs font-medium text-spotify-green">
            <Loader2 size={14} aria-hidden className="mt-px shrink-0 animate-spin motion-reduce:animate-none" />
            <span role={isHidden ? undefined : 'status'} data-testid="run-status" className="min-w-0 [overflow-wrap:anywhere]">{status}</span>
          </div>
        )}
        <div className="flex items-center gap-2 text-[10px] leading-4 text-spotify-lightgray whitespace-nowrap">
          {plan && <span>Step {Math.min(finished + 1, plan.steps.length)} of {plan.steps.length}</span>}
          {children}
          {startedAt && <RunTimer startedAt={startedAt} />}
        </div>
      </div>
      {plan && <PlanProgress steps={plan.steps} agent={hasOthers ? plan.agent : undefined} />}
    </>
  );
}
