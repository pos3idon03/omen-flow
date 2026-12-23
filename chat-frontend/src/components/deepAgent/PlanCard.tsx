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
    <div className="rounded-lg border border-line bg-surface overflow-hidden">
      <button
        type="button"
        aria-expanded={expanded}
        onClick={() => setExpanded(!expanded)}
        className="w-full min-h-[44px] flex items-center justify-between px-4 py-3 rounded-md
          focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-focus
          text-left hover:bg-surface-sunken/60 transition-colors"
      >
        <div className="flex items-center gap-2">
          <Bot size={16} className="text-accent-ink" />
          <span className="text-sm font-medium text-ink">
            {number > 0 ? `Execution Plan ${number}` : 'Execution Plan'}
          </span>
          <span className="text-xs text-ink-subtle">
            ({plan.steps.length} step{plan.steps.length !== 1 ? 's' : ''})
          </span>
        </div>
        {expanded ? (
          <ChevronUp size={16} className="text-ink-subtle" />
        ) : (
          <ChevronDown size={16} className="text-ink-subtle" />
        )}
      </button>

      {expanded && (
        <div className="px-4 pb-4 space-y-3">
          {plan.reasoning && (
            <p className="text-xs text-ink-muted leading-relaxed">
              {safeString(plan.reasoning)}
            </p>
          )}

          <div className="space-y-2">
            {plan.steps.map((step) => (
              <div
                key={step.step_number}
                className="flex items-start gap-3 p-3 rounded-lg bg-canvas"
              >
                <div className="shrink-0 w-6 h-6 rounded-full bg-accent-soft
                  flex items-center justify-center text-xs font-semibold text-accent-ink">
                  {step.step_number}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-medium text-accent-ink">
                      {step.agent_name}
                    </span>
                  </div>
                  <p className="text-xs text-ink-muted mt-0.5">
                    {safeString(step.description)}
                  </p>
                  {step.expected_input && (
                    <p className="text-xs text-ink-subtle mt-1 italic">
                      Input: {safeString(step.expected_input)}
                    </p>
                  )}
                  {namesOf(step.tools) && (
                    <p className="text-xs text-ink-muted mt-1 break-words">
                      <span className="font-medium">Extra tools:</span> {namesOf(step.tools)}
                    </p>
                  )}
                  {namesOf(step.skills) && (
                    <p className="text-xs text-ink-muted mt-1 break-words">
                      <span className="font-medium">Extra skills:</span> {namesOf(step.skills)}
                    </p>
                  )}
                </div>
              </div>
            ))}
          </div>

          {isActive && (
            <div className="space-y-2 pt-2 border-t border-line">
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={approvePlan}
                  className="btn btn-primary btn-sm"
                >
                  <Check size={14} aria-hidden />
                  Approve Plan
                </button>
                <button
                  ref={changesRef}
                  type="button"
                  aria-expanded={showFeedback}
                  onClick={() => setShowFeedback(!showFeedback)}
                  className="btn btn-secondary btn-sm"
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
                    className="w-full resize-none rounded-md border border-line-strong
                      bg-surface px-3 py-2 text-xs text-ink
                      placeholder-ink-subtle focus:outline-none
                      focus:border-focus focus:ring-1 focus:ring-focus"
                  />
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={handleReject}
                      disabled={!feedback.trim()}
                      className="btn btn-primary btn-sm"
                    >
                      <Send size={14} aria-hidden />
                      Send changes
                    </button>
                    <button
                      type="button"
                      aria-label="Close"
                      onClick={closeFeedback}
                      className="flex h-11 w-11 md:h-8 md:w-8 items-center justify-center rounded-md
                        text-ink-muted hover:bg-surface-sunken/60
                        focus:outline-none focus-visible:ring-2 focus-visible:ring-focus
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
