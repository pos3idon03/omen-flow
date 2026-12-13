import { useState } from 'react';
import { CheckCircle, X, Send, Workflow, MessageCircleQuestion } from 'lucide-react';
import { useChatStore } from '../../stores/chatStore';
import { isRunningHere } from '../../stores/runTurn';
import type { PendingRouteMatch } from '../../types/chat';

interface WorkflowConfirmationProps {
  pending: PendingRouteMatch;
}

export default function WorkflowConfirmation({ pending }: WorkflowConfirmationProps) {
  const [rejectionReason, setRejectionReason] = useState('');
  const [reasonSubmitted, setReasonSubmitted] = useState(false);
  const [clarifyOpen, setClarifyOpen] = useState(false);
  const [clarifyText, setClarifyText] = useState('');

  const confirmWorkflow = useChatStore((s) => s.confirmWorkflow);
  const rejectWorkflow = useChatStore((s) => s.rejectWorkflow);
  const submitRoutingClarification = useChatStore((s) => s.submitRoutingClarification);
  const running = useChatStore(isRunningHere);
  const selectAlternative = useChatStore((s) => s.selectAlternative);
  const cancelRouteMatch = useChatStore((s) => s.cancelRouteMatch);

  const { matchedWorkflow, alternatives, rejected } = pending;

  if (!matchedWorkflow && !rejected) {
    return (
      <div className="mx-2 my-3 rounded-xl border border-spotify-gray bg-spotify-darkgray p-4">
        <p className="text-sm text-spotify-white font-medium mb-1">
          No matching workflow found
        </p>
        <p className="text-sm text-spotify-silver">
          I couldn&apos;t find a workflow that matches your request.
          Try rephrasing your message or check the available workflows to see what I can help with.
        </p>
        <button
          onClick={cancelRouteMatch}
          className="mt-3 rounded-lg bg-spotify-gray px-4 py-2 text-sm font-medium
            text-spotify-silver hover:text-spotify-white active:scale-95 transition-all duration-150"
        >
          Dismiss
        </button>
      </div>
    );
  }

  if (rejected && !reasonSubmitted) {
    return (
      <div className="mx-2 my-3 rounded-xl border border-amber-300 bg-amber-50 p-4">
        <p className="mb-3 text-sm font-medium text-amber-800">
          Why did you reject this workflow?
        </p>
        <div className="flex flex-col gap-2 sm:flex-row">
          <input
            type="text"
            value={rejectionReason}
            onChange={(e) => setRejectionReason(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && rejectionReason.trim()) {
                rejectWorkflow(rejectionReason.trim());
                setReasonSubmitted(true);
              }
            }}
            placeholder="Describe why..."
            className="spotify-input flex-1 text-sm py-2"
          />
          <button
            onClick={() => {
              if (rejectionReason.trim()) {
                rejectWorkflow(rejectionReason.trim());
                setReasonSubmitted(true);
              }
            }}
            disabled={!rejectionReason.trim()}
            className="shrink-0 flex items-center justify-center gap-1.5 rounded-lg bg-amber-500 px-4 py-2 text-sm
              font-medium text-white hover:brightness-110 active:scale-95
              disabled:opacity-50 disabled:pointer-events-none transition-all duration-150"
          >
            <Send size={14} />
            Submit
          </button>
        </div>
        <button
          onClick={cancelRouteMatch}
          className="mt-2 text-xs text-amber-600 hover:text-amber-800 transition-colors"
        >
          Cancel
        </button>
      </div>
    );
  }

  if (rejected && reasonSubmitted) {
    const hasAlternatives = alternatives.length > 0;

    return (
      <div className="mx-2 my-3 rounded-xl border border-spotify-gray bg-spotify-darkgray p-4">
        {hasAlternatives ? (
          <>
            <p className="mb-3 text-sm font-medium text-spotify-white">
              Here are the most relevant workflows for your request:
            </p>
            <div className="space-y-2">
              {alternatives.map((wf) => (
                <div
                  key={wf.id}
                  className="flex items-center justify-between rounded-lg border border-spotify-gray
                    bg-spotify-black p-3"
                >
                  <div className="flex-1 min-w-0 mr-3">
                    <p className="text-sm font-medium text-spotify-white truncate">{wf.name}</p>
                    <p className="text-xs text-spotify-lightgray mt-0.5 line-clamp-2">
                      {wf.description || 'No description'}
                    </p>
                  </div>
                  <button
                    onClick={() => selectAlternative(wf.id)}
                    className="shrink-0 rounded-lg bg-spotify-green px-3 py-1.5 text-xs font-medium
                      text-white hover:brightness-110 active:scale-95 transition-all duration-150"
                  >
                    Select
                  </button>
                </div>
              ))}
            </div>
          </>
        ) : (
          <>
            <p className="text-sm text-spotify-white font-medium mb-1">
              No alternative workflows found
            </p>
            <p className="text-sm text-spotify-silver">
              None of the available workflows match your request either.
              Try rephrasing your message or starting a new conversation.
            </p>
          </>
        )}
        <button
          onClick={cancelRouteMatch}
          className="mt-3 rounded-lg bg-spotify-gray px-4 py-2 text-sm font-medium
            text-spotify-silver hover:text-spotify-white active:scale-95 transition-all duration-150"
        >
          Dismiss
        </button>
      </div>
    );
  }

  if (clarifyOpen) {
    return (
      <div className="mx-2 my-3 rounded-xl border border-cyan-500/40 bg-cyan-950/20 p-4">
        <div className="flex items-center gap-2 mb-2">
          <MessageCircleQuestion size={16} className="text-cyan-400" />
          <p className="text-sm font-medium text-cyan-200">Ask for clarification</p>
        </div>
        <p className="text-xs text-spotify-lightgray mb-2">
          Describe what you need; we will suggest workflows again using this context.
        </p>
        <textarea
          value={clarifyText}
          onChange={(e) => setClarifyText(e.target.value)}
          rows={3}
          disabled={running}
          placeholder="e.g. I need to process invoices, not customer support..."
          className="spotify-input w-full resize-y min-h-[72px] text-sm mb-2"
        />
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => {
              if (clarifyText.trim()) {
                void submitRoutingClarification(clarifyText.trim());
                setClarifyOpen(false);
                setClarifyText('');
              }
            }}
            disabled={!clarifyText.trim() || running}
            className="rounded-lg bg-cyan-600 px-4 py-2 text-sm font-medium text-white
              hover:brightness-110 disabled:opacity-50 disabled:pointer-events-none"
          >
            {running ? '…' : 'Re-suggest workflows'}
          </button>
          <button
            type="button"
            onClick={() => {
              setClarifyOpen(false);
              setClarifyText('');
            }}
            className="rounded-lg bg-spotify-gray px-4 py-2 text-sm text-spotify-silver"
          >
            Back
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="mx-2 my-3 rounded-xl border border-purple-500/40 bg-purple-500/5 p-4">
      <div className="flex items-center gap-2 mb-2">
        <Workflow size={16} className="text-purple-400" />
        <p className="text-sm font-medium text-purple-300">
          Suggested Workflow
        </p>
      </div>

      <div className="rounded-lg border border-purple-500/20 bg-spotify-black p-3 mb-3">
        <p className="text-sm font-semibold text-spotify-white">
          {matchedWorkflow!.name}
        </p>
        <p className="text-xs text-spotify-lightgray mt-1">
          {matchedWorkflow!.description || 'No description available'}
        </p>
      </div>

      <p className="mb-3 text-xs text-purple-300/70">
        Would you like to run this workflow?
      </p>

      <div className="flex flex-wrap gap-2">
        <button
          onClick={confirmWorkflow}
          className="flex items-center gap-1.5 rounded-lg bg-spotify-green px-4 py-2 text-sm font-medium
            text-white hover:brightness-110 active:scale-95 transition-all duration-150"
        >
          <CheckCircle size={14} />
          Yes
        </button>
        <button
          onClick={() => {
            rejectWorkflow('');
          }}
          className="flex items-center gap-1.5 rounded-lg bg-spotify-red/80 px-4 py-2 text-sm font-medium
            text-white hover:bg-spotify-red active:scale-95 transition-all duration-150"
        >
          <X size={14} />
          Reject
        </button>
        <button
          type="button"
          onClick={() => setClarifyOpen(true)}
          className="flex items-center gap-1.5 rounded-lg border border-purple-500/50 px-4 py-2 text-sm font-medium
            text-purple-200 hover:bg-purple-500/10 active:scale-95 transition-all duration-150"
        >
          <MessageCircleQuestion size={14} />
          Clarify
        </button>
      </div>
    </div>
  );
}
