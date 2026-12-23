import { useId, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { Clock, ExternalLink, Square } from 'lucide-react';
import Button from './Button';
import { useFocusIfLost } from '../../hooks/useFocusIfLost';
import type { ReviewState } from '../../api/waitForReviewer';

interface WaitingForReviewerProps {
  /** What the reviewer decides about. */
  children?: ReactNode;
  /** False when the rest of the run cannot be shown here. */
  goesOnHere: boolean;
  /** What is known about the question, once it was asked for. */
  state?: ReviewState;
  /** Offers Leave also while everything is as it should be. */
  canLeave?: boolean;
  stopping: boolean;
  onStop: () => void;
  /** Goes on here without the answer. The question stays open. */
  onLeave: () => void;
}

function titleOf(state?: ReviewState): string {
  if (state === 'timed_out') return 'No answer in time';
  return state === 'expired' ? 'No longer waiting for a reviewer' : 'Waiting for a reviewer';
}

function whatNow(goesOnHere: boolean, state?: ReviewState): string {
  if (!goesOnHere) return 'The rest cannot be shown here. Ask again after the answer.';
  if (state === 'answered') return 'The reviewer has answered. The rest appears here soon.';
  if (state === 'timed_out') return 'This counts as rejected. The rest appears here soon.';
  if (state === 'expired') return 'The rest cannot be shown here any more. Leave this to go on.';
  if (state === 'missing') {
    return 'This question is not in your list of approvals. You can keep waiting, or leave it and go on here.';
  }
  return 'The rest appears here after the answer. You can close this page: the run goes on without it.';
}

export default function WaitingForReviewer({
  children, goesOnHere, state, canLeave, stopping, onStop, onLeave,
}: WaitingForReviewerProps) {
  const cardRef = useFocusIfLost<HTMLDivElement>();
  const titleId = useId();
  const isExpired = state === 'expired';

  return (
    <div
      ref={cardRef}
      role="group"
      aria-labelledby={titleId}
      tabIndex={-1}
      className="rounded-lg border border-warning/40 bg-warning-soft p-3 space-y-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-focus"
    >
      <p role="status" className="flex items-center gap-2 text-sm font-medium text-ink">
        <Clock size={14} className="shrink-0 text-warning" />
        <span id={titleId}>{titleOf(state)}</span>
      </p>
      {children}
      <p role="status" className="text-xs text-ink-muted">{whatNow(goesOnHere, state)}</p>
      <div className="flex items-center gap-4">
        {/* A new tab: this page could not go back to waiting. */}
        <Link
          to="/approvals"
          target="_blank"
          aria-label="Open approvals (new tab)"
          className="inline-flex items-center gap-1.5 [@media(pointer:coarse)]:min-h-[44px] text-sm font-medium text-accent-ink hover:underline"
        >
          Open approvals <ExternalLink size={12} aria-hidden />
        </Link>
        {!isExpired && (
          <Button size="sm" variant="secondary" onClick={onStop} disabled={stopping}>
            <Square size={12} /> {stopping ? 'Stopping...' : 'Stop'}
          </Button>
        )}
        {(canLeave || !goesOnHere || isExpired || state === 'missing') && (
          <Button size="sm" variant="ghost" onClick={onLeave}>Leave</Button>
        )}
      </div>
    </div>
  );
}
