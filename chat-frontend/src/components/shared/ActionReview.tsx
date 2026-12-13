import { useEffect, useId, useState, type ReactNode } from 'react';
import { AlertTriangle, Check, RotateCcw, ShieldAlert, X } from 'lucide-react';
import ActionArguments, { VisibleText } from './ActionArguments';
import Button from './Button';
import Input from './Input';
import { useFocusIfLost } from '../../hooks/useFocusIfLost';
import { isToolFailure, whyNotApproved } from '../../utils/actionReview';
import type { ApprovalDecision, ApprovalMetadata } from '../../types/approval';

type Answer = (decision: ApprovalDecision, feedback?: string) => void | Promise<void>;

interface AnswerFormProps {
  metadata: ApprovalMetadata | null;
  onAnswer: Answer;
}

function AnswerForm({ metadata, onAnswer }: AnswerFormProps) {
  const id = useId();
  const [feedback, setFeedback] = useState('');
  const [sending, setSending] = useState(false);
  const failure = isToolFailure(metadata);
  const refused = whyNotApproved(metadata);

  const answer = async (decision: ApprovalDecision) => {
    setSending(true);
    await onAnswer(decision, feedback.trim() || undefined);
    setSending(false);
  };

  return (
    <div className="space-y-3">
      {refused && <p id={`${id}-refused`} className="text-sm font-medium text-spotify-white">{refused}</p>}
      {failure && (
        <div className="space-y-1 text-sm text-spotify-white">
          <p id={`${id}-again`}>
            <span className="font-semibold">Try again:</span> the agent is told that it may try the tool again. If
            the tool needs approval, a reviewer is asked again.
          </p>
          <p id={`${id}-without`}>
            <span className="font-semibold">Go on without it:</span> the agent is told to find another way.
          </p>
        </div>
      )}
      <div className="space-y-1">
        <Input
          id={`${id}-comment`}
          label="Comment (optional)"
          value={feedback}
          onChange={(e) => setFeedback(e.target.value)}
          disabled={sending}
          aria-describedby={failure ? `${id}-hint` : undefined}
        />
        {failure && (
          <p id={`${id}-hint`} className="text-xs text-spotify-silver">
            Used only with "Go on without it". The agent then gets only your comment, and is not told to find another
            way.
          </p>
        )}
      </div>
      <div className="flex flex-wrap gap-2">
        {failure ? (
          <>
            <Button size="sm" onClick={() => answer('approved')} disabled={sending} aria-describedby={`${id}-again`}>
              <RotateCcw size={14} aria-hidden /> Try again
            </Button>
            <Button
              size="sm"
              variant="secondary"
              onClick={() => answer('rejected')}
              disabled={sending}
              aria-describedby={`${id}-without`}
            >
              Go on without it
            </Button>
          </>
        ) : (
          <>
            <Button
              size="sm"
              onClick={() => answer('approved')}
              disabled={sending || !!refused}
              aria-describedby={refused ? `${id}-refused` : undefined}
            >
              <Check size={14} aria-hidden /> Approve
            </Button>
            <Button size="sm" variant="danger" onClick={() => answer('rejected')} disabled={sending}>
              <X size={14} aria-hidden /> Reject
            </Button>
          </>
        )}
      </div>
    </div>
  );
}

interface ActionReviewProps {
  metadata: ApprovalMetadata | null;
  /** What to show of a question that is not about a tool, or of an action without its arguments. */
  fallback?: ReactNode;
  /** Set when the person here decides. Without it, long values are shortened. */
  onAnswer?: Answer;
}

/** What somebody is asked about an agent's work, and the buttons that answer it: the same in every place. */
export default function ActionReview({ metadata, fallback, onAnswer }: ActionReviewProps) {
  const name = metadata?.tool_name ?? '';
  const shownName = metadata?.tool_display_name || name || 'a tool';
  const tool = <span className="font-semibold"><VisibleText text={shownName} /></span>;
  const args = metadata?.content_preview?.args;

  let request = fallback;
  if (isToolFailure(metadata)) {
    request = (
      <>
        <p className="text-sm text-spotify-white">
          The tool {tool} keeps failing. Should the agent try it again, or go on without it?
        </p>
        {metadata?.failure && (
          <p className="whitespace-pre-wrap break-words rounded-lg border border-spotify-gray bg-spotify-black p-3 font-mono text-xs text-spotify-white">
            <VisibleText text={metadata.failure} />
          </p>
        )}
      </>
    );
  } else if (metadata?.action_type === 'guard') {
    request = (
      <>
        <p className="text-sm text-spotify-white break-words">
          <VisibleText text={metadata.agent_name || 'The agent'} /> wants to use {tool}
          {name && name !== shownName && <> (<code className="font-mono text-xs"><VisibleText text={name} /></code>)</>}
        </p>
        {args ? <ActionArguments args={args} preview={!onAnswer} /> : fallback}
      </>
    );
  }

  return (
    <div className="space-y-3">
      {metadata?.note && (
        <div
          role="note"
          aria-label="Warning"
          className="flex items-start gap-2 rounded-lg border border-amber-500/50 bg-amber-500/10 p-3 text-sm text-spotify-white"
        >
          <AlertTriangle size={16} className="mt-0.5 shrink-0 text-amber-600" aria-hidden />
          <p className="min-w-0 whitespace-pre-wrap break-words">
            <span className="font-semibold">Warning: </span>
            <span><VisibleText text={metadata.note} /></span>
          </p>
        </div>
      )}
      {request && <div className="space-y-2">{request}</div>}
      {onAnswer && <AnswerForm metadata={metadata} onAnswer={onAnswer} />}
    </div>
  );
}

/** The review in a chat, where it takes the place of the message box. */
export function ActionReviewCard(props: ActionReviewProps) {
  const ref = useFocusIfLost<HTMLDivElement>();
  const titleId = useId();

  // Focus alone can leave only the buttons in sight, below what they are about.
  useEffect(() => {
    ref.current?.scrollIntoView?.({ block: 'start' });
  }, [ref]);

  return (
    <div
      ref={ref}
      role="group"
      aria-labelledby={titleId}
      tabIndex={-1}
      className="rounded-lg border border-amber-500/30 bg-amber-500/5 p-3 space-y-3 focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green"
    >
      <p className="flex items-center gap-2 text-sm font-medium text-spotify-white">
        <ShieldAlert size={14} className="shrink-0 text-amber-600" aria-hidden />
        <span id={titleId}>{isToolFailure(props.metadata) ? 'A Tool Keeps Failing' : 'Tool Approval Required'}</span>
      </p>
      <ActionReview {...props} />
    </div>
  );
}
