import { useEffect, useRef, useState } from 'react';
import { Check, X, MessageSquare, Send, Bot, ChevronDown, ChevronUp } from 'lucide-react';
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

/** A tool or skill without a name is shown too: it is approved with the plan. */
function namesOf(items: unknown): string {
  if (!Array.isArray(items)) return '';
  return items.map((t) => safeString(t?.name || t?.id || t)).filter(Boolean).join(', ');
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

  const changesRef = useRef<HTMLButtonElement>(null);

  const isActive = isNewest && planStatus === 'awaiting_approval';

  const returned = useDeepAgentStore((s) => s.returned);
  const takeReturned = useDeepAgentStore((s) => s.takeReturned);
  // The server did not take the changes that were asked for.
  useEffect(() => {
    if (!isActive || !returned) return;
    setFeedback(returned.text);
    setShowFeedback(true);
    takeReturned();
  }, [isActive, returned, takeReturned]);

  const handleReject = () => {
    if (feedback.trim()) {
      rejectPlan(feedback.trim());
      setFeedback('');
      setShowFeedback(false);
    }
  };

  /** What was typed stays, for when it is opened again. */
  const closeFeedback = () => {
    setShowFeedback(false);
    changesRef.current?.focus();
  };

  return (
    <div className="rounded-xl border border-spotify-gray bg-spotify-darkgray overflow-hidden">
      <button
        type="button"
        aria-expanded={expanded}
        onClick={() => setExpanded(!expanded)}
        className="w-full min-h-[44px] flex items-center justify-between px-4 py-3 rounded-xl
          focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-spotify-green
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
                  {namesOf(step.tools) && (
                    <p className="text-xs text-spotify-silver mt-1 break-words">
                      <span className="font-medium">Extra tools:</span> {namesOf(step.tools)}
                    </p>
                  )}
                  {namesOf(step.skills) && (
                    <p className="text-xs text-spotify-silver mt-1 break-words">
                      <span className="font-medium">Extra skills:</span> {namesOf(step.skills)}
                    </p>
                  )}
                </div>
              </div>
            ))}
          </div>

          {isActive && (
            <div className="space-y-2 pt-2 border-t border-spotify-gray/50">
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={approvePlan}
                  className="flex min-h-[44px] md:min-h-0 items-center gap-1.5 px-4 py-2 rounded-lg
                    focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green focus-visible:ring-offset-2
                    bg-spotify-green text-white text-xs font-medium
                    hover:bg-spotify-green-light active:scale-[0.98]
                    transition-all duration-150"
                >
                  <Check size={14} aria-hidden />
                  Approve Plan
                </button>
                <button
                  ref={changesRef}
                  type="button"
                  aria-expanded={showFeedback}
                  onClick={() => setShowFeedback(!showFeedback)}
                  className="flex min-h-[44px] md:min-h-0 items-center
                    focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green gap-1.5 px-4 py-2 rounded-lg
                    border border-spotify-gray text-spotify-silver text-xs font-medium
                    hover:bg-spotify-gray/30 active:scale-[0.98]
                    transition-all duration-150"
                >
                  <MessageSquare size={14} aria-hidden />
                  Request Changes
                </button>
              </div>

              {showFeedback && (
                <div className="space-y-2">
                  <textarea
                    autoFocus
                    aria-label="What should be changed?"
                    value={feedback}
                    onChange={(e) => setFeedback(e.target.value)}
                    placeholder="What should be changed?"
                    rows={2}
                    className="w-full resize-none rounded-lg border border-spotify-gray
                      bg-spotify-black px-3 py-2 text-xs text-spotify-white
                      placeholder-spotify-lightgray focus:outline-none
                      focus:border-spotify-green focus:ring-1 focus:ring-spotify-green"
                  />
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={handleReject}
                      disabled={!feedback.trim()}
                      className="flex min-h-[44px] md:min-h-0 items-center gap-1.5 px-4 py-2 rounded-lg
                        bg-spotify-green text-white text-xs font-medium
                        hover:bg-spotify-green-light active:scale-[0.98]
                        disabled:opacity-40 disabled:pointer-events-none
                        focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green focus-visible:ring-offset-2
                        transition-all duration-150"
                    >
                      <Send size={14} aria-hidden />
                      Send changes
                    </button>
                    <button
                      type="button"
                      aria-label="Close"
                      onClick={closeFeedback}
                      className="flex h-11 w-11 md:h-8 md:w-8 items-center justify-center rounded-lg
                        text-spotify-silver hover:bg-spotify-gray/30
                        focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green
                        transition-colors duration-150"
                    >
                      <X size={14} aria-hidden />
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
