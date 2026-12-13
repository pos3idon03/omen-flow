import { useState } from 'react';
import { Check, X, MessageSquare, Bot, ChevronDown, ChevronUp } from 'lucide-react';
import type { DeepAgentPlan } from '../../api/deepAgent';
import { useDeepAgentStore } from '../../stores/deepAgentStore';

function safeString(value: unknown): string {
  if (value == null) return '';
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

interface PlanCardProps {
  plan: DeepAgentPlan;
  /** Only the newest plan can be approved or changed. */
  isNewest: boolean;
  /** Its place in the conversation. 0 when it is the only plan. */
  number?: number;
}

export default function PlanCard({ plan, isNewest, number = 0 }: PlanCardProps) {
  const [showFeedback, setShowFeedback] = useState(false);
  const [feedback, setFeedback] = useState('');
  const [expanded, setExpanded] = useState(true);
  const approvePlan = useDeepAgentStore((s) => s.approvePlan);
  const rejectPlan = useDeepAgentStore((s) => s.rejectPlan);
  const planStatus = useDeepAgentStore((s) => s.planStatus);

  const isActive = isNewest && planStatus === 'awaiting_approval';

  const handleReject = () => {
    if (feedback.trim()) {
      rejectPlan(feedback.trim());
      setFeedback('');
      setShowFeedback(false);
    }
  };

  return (
    <div className="rounded-xl border border-spotify-gray bg-spotify-darkgray overflow-hidden">
      <button
        onClick={() => setExpanded(!expanded)}
        className="w-full flex items-center justify-between px-4 py-3
          text-left hover:bg-spotify-gray/30 transition-colors"
      >
        <div className="flex items-center gap-2">
          <Bot size={16} className="text-spotify-green" />
          <span className="text-sm font-medium text-spotify-white">
            {number > 0 ? `Execution Plan ${number}` : 'Execution Plan'}
          </span>
          <span className="text-xs text-spotify-lightgray">
            ({plan.steps.length} step{plan.steps.length !== 1 ? 's' : ''})
          </span>
        </div>
        {expanded ? (
          <ChevronUp size={16} className="text-spotify-lightgray" />
        ) : (
          <ChevronDown size={16} className="text-spotify-lightgray" />
        )}
      </button>

      {expanded && (
        <div className="px-4 pb-4 space-y-3">
          {plan.reasoning && (
            <p className="text-xs text-spotify-silver leading-relaxed">
              {safeString(plan.reasoning)}
            </p>
          )}

          <div className="space-y-2">
            {plan.steps.map((step) => (
              <div
                key={step.step_number}
                className="flex items-start gap-3 p-3 rounded-lg bg-spotify-black/40"
              >
                <div className="shrink-0 w-6 h-6 rounded-full bg-spotify-green/20
                  flex items-center justify-center text-xs font-bold text-spotify-green">
                  {step.step_number}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-medium text-spotify-green">
                      {step.agent_name}
                    </span>
                  </div>
                  <p className="text-xs text-spotify-silver mt-0.5">
                    {safeString(step.description)}
                  </p>
                  {step.expected_input && (
                    <p className="text-[11px] text-spotify-lightgray mt-1 italic">
                      Input: {safeString(step.expected_input)}
                    </p>
                  )}
                </div>
              </div>
            ))}
          </div>

          {isActive && (
            <div className="space-y-2 pt-2 border-t border-spotify-gray/50">
              <div className="flex items-center gap-2">
                <button
                  onClick={approvePlan}
                  className="flex items-center gap-1.5 px-4 py-2 rounded-lg
                    bg-spotify-green text-white text-xs font-medium
                    hover:bg-spotify-green-light active:scale-[0.98]
                    transition-all duration-150"
                >
                  <Check size={14} />
                  Approve Plan
                </button>
                <button
                  onClick={() => setShowFeedback(!showFeedback)}
                  className="flex items-center gap-1.5 px-4 py-2 rounded-lg
                    border border-spotify-gray text-spotify-silver text-xs font-medium
                    hover:bg-spotify-gray/30 active:scale-[0.98]
                    transition-all duration-150"
                >
                  <MessageSquare size={14} />
                  Request Changes
                </button>
              </div>

              {showFeedback && (
                <div className="flex items-end gap-2">
                  <textarea
                    value={feedback}
                    onChange={(e) => setFeedback(e.target.value)}
                    placeholder="What should be changed?"
                    rows={2}
                    className="flex-1 resize-none rounded-lg border border-spotify-gray
                      bg-spotify-black px-3 py-2 text-xs text-spotify-white
                      placeholder-spotify-lightgray focus:outline-none
                      focus:border-spotify-green/50"
                  />
                  <button
                    onClick={handleReject}
                    disabled={!feedback.trim()}
                    className="shrink-0 px-3 py-2 rounded-lg
                      bg-spotify-red/80 text-white text-xs font-medium
                      hover:bg-spotify-red active:scale-[0.98]
                      disabled:opacity-40 disabled:pointer-events-none
                      transition-all duration-150"
                  >
                    <X size={14} />
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
