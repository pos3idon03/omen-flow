import { useRef, useState } from 'react';
import { CheckCircle, X, Send, Workflow, MessageCircleQuestion } from 'lucide-react';
import { useChatStore } from '../../stores/chatStore';
import { isRunningHere } from '../../stores/runTurn';
import type { Proposal } from '../../types/chat';

/** The size that a finger needs on a phone. */
const TOUCH = 'min-h-[44px] md:min-h-0';

/** As a `ref`: what takes the place of the pressed button gets the focus that went with it. */
const takeFocus = (element: HTMLElement | null) => element?.focus();

interface WorkflowConfirmationProps {
  proposal: Proposal;
}

export default function WorkflowConfirmation({ proposal: { matchedWorkflow, alternatives } }: WorkflowConfirmationProps) {
  const [rejected, setRejected] = useState(false);
  const [rejectionReason, setRejectionReason] = useState('');
  const [reasonSubmitted, setReasonSubmitted] = useState(false);
  const [clarifyOpen, setClarifyOpen] = useState(false);
  const [clarifyText, setClarifyText] = useState('');
  const cameBack = useRef(false);

  const running = useChatStore(isRunningHere);
  const chooseWorkflow = useChatStore((s) => s.chooseWorkflow);
  const clarifyProposal = useChatStore((s) => s.clarifyProposal);
  const dismissProposal = useChatStore((s) => s.dismissProposal);

  if (rejected && !reasonSubmitted) {
    return (
      <div className="mx-2 my-3 rounded-lg border border-warning/40 bg-warning-soft p-4">
        <p className="mb-3 text-sm font-medium text-warning">
          Why did you reject this workflow?
        </p>
        <div className="flex flex-col gap-2 sm:flex-row">
          <input
            ref={takeFocus}
            type="text"
            value={rejectionReason}
            onChange={(e) => setRejectionReason(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && rejectionReason.trim()) {
                setReasonSubmitted(true);
              }
            }}
            aria-label="Why did you reject this workflow?"
            placeholder="Describe why..."
            className="field flex-1 text-sm py-2"
          />
          <button
            type="button"
            onClick={() => {
              if (rejectionReason.trim()) {
                setReasonSubmitted(true);
              }
            }}
            disabled={!rejectionReason.trim()}
            className={`${TOUCH} btn btn-primary btn-md shrink-0`}
          >
            <Send size={14} aria-hidden />
            Submit
          </button>
        </div>
        <button
          type="button"
          onClick={dismissProposal}
          className={`${TOUCH} focus:outline-none focus-visible:ring-2 focus-visible:ring-focus mt-2 text-xs text-warning hover:underline transition-colors`}
        >
          Cancel
        </button>
      </div>
    );
  }

  if (rejected && reasonSubmitted) {
    const hasAlternatives = alternatives.length > 0;

    return (
      <div className="mx-2 my-3 rounded-lg border border-line bg-surface p-4">
        {hasAlternatives ? (
          <>
            <p ref={takeFocus} tabIndex={-1} className="mb-3 text-sm font-medium text-ink focus:outline-none">
              Here are the most relevant workflows for your request:
            </p>
            <div className="space-y-2">
              {alternatives.map((wf) => (
                <div
                  key={wf.id}
                  className="flex items-center justify-between rounded-lg border border-line
                    bg-canvas p-3"
                >
                  <div className="flex-1 min-w-0 mr-3">
                    <p className="text-sm font-medium text-ink truncate">{wf.name}</p>
                    <p className="text-xs text-ink-subtle mt-0.5 line-clamp-2">
                      {wf.description || 'No description'}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => void chooseWorkflow(wf)}
                    className={`${TOUCH} btn btn-primary btn-sm shrink-0`}
                  >
                    Select
                  </button>
                </div>
              ))}
            </div>
          </>
        ) : (
          <>
            <p ref={takeFocus} tabIndex={-1} className="text-sm text-ink font-medium mb-1 focus:outline-none">
              No alternative workflows found
            </p>
            <p className="text-sm text-ink-muted">
              None of the available workflows match your request either.
              Try rephrasing your message or starting a new conversation.
            </p>
          </>
        )}
        <button
          type="button"
          onClick={dismissProposal}
          className={`${TOUCH} focus:outline-none focus-visible:ring-2 focus-visible:ring-focus mt-3 rounded-md bg-surface-sunken px-4 py-2 text-sm font-medium
            text-ink-muted hover:text-ink active:scale-[0.98] transition-all duration-150`}
        >
          Dismiss
        </button>
      </div>
    );
  }

  if (clarifyOpen) {
    return (
      <div className="mx-2 my-3 rounded-lg border border-info/40 bg-info-soft p-4">
        <div className="flex items-center gap-2 mb-2">
          <MessageCircleQuestion size={16} className="text-info" />
          <p className="text-sm font-medium text-info">Ask for clarification</p>
        </div>
        <p className="text-xs text-ink-subtle mb-2">
          Describe what you need; we will suggest workflows again using this context.
        </p>
        <textarea
          ref={takeFocus}
          value={clarifyText}
          onChange={(e) => setClarifyText(e.target.value)}
          rows={3}
          aria-label="What you need"
          disabled={running}
          placeholder="e.g. I need to process invoices, not customer support..."
          className="field w-full resize-y min-h-[72px] text-sm mb-2"
        />
        <div className="flex flex-wrap gap-2">
          <button
           type="button"
            onClick={() => {
              if (clarifyText.trim()) {
                void clarifyProposal(clarifyText.trim());
                setClarifyOpen(false);
                setClarifyText('');
              }
            }}
            disabled={!clarifyText.trim() || running}
            className={`${TOUCH} btn btn-primary btn-md`}
          >
            {running ? '…' : 'Re-suggest workflows'}
          </button>
          <button
           type="button"
            onClick={() => {
              cameBack.current = true;
              setClarifyOpen(false);
              setClarifyText('');
            }}
            className={`${TOUCH} btn btn-secondary btn-md`}
          >
            Back
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="mx-2 my-3 card p-4">
      <div className="flex items-center gap-2 mb-2">
        <Workflow size={16} className="text-accent-ink" />
        <p className="text-sm font-medium text-accent-ink">
          Suggested Workflow
        </p>
      </div>

      <div className="rounded-md bg-surface-sunken p-3 mb-3">
        <p className="text-sm font-semibold text-ink">
          {matchedWorkflow.name}
        </p>
        <p className="text-xs text-ink-subtle mt-1">
          {matchedWorkflow.description || 'No description available'}
        </p>
      </div>

      <p className="mb-3 text-xs text-ink-muted">
        Would you like to run this workflow?
      </p>

      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => void chooseWorkflow(matchedWorkflow)}
          className={`${TOUCH} btn btn-primary btn-md`}
        >
          <CheckCircle size={14} aria-hidden />
          Yes
        </button>
        <button
          type="button"
          onClick={() => setRejected(true)}
          className={`${TOUCH} btn btn-secondary btn-md`}
        >
          <X size={14} aria-hidden />
          Reject
        </button>
        <button
          ref={cameBack.current ? takeFocus : undefined}
          type="button"
          onClick={() => setClarifyOpen(true)}
          className={`${TOUCH} btn btn-ghost btn-md`}
        >
          <MessageCircleQuestion size={14} aria-hidden />
          Clarify
        </button>
      </div>
    </div>
  );
}
