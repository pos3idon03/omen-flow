import { useEffect, useId, useRef, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { Clock, ExternalLink, Square } from 'lucide-react';
import Button from './Button';
import type { ReviewState } from '../../api/waitForReviewer';

interface WaitingForReviewerProps {
  /** What the reviewer decides about. */
  children?: ReactNode;
  /** False when the rest of the run cannot be shown here. */
  goesOnHere: boolean;
  /** What the list of approvals says, once it was read. */
  state?: ReviewState;
  stopping: boolean;
  onStop: () => void;
  /** Goes on here without the answer. The question stays open. */
  onLeave: () => void;
}

function whatNow(goesOnHere: boolean, state?: ReviewState): string {
  if (!goesOnHere) return 'The rest cannot be shown here. Ask again after the answer.';
  if (state === 'answered') return 'The reviewer has answered. The rest appears here soon.';
  if (state === 'missing') {
    return 'This question is not in your list of approvals. You can keep waiting, or leave it and go on here.';
  }
  return 'The rest appears here after the answer. Keep this page open.';
}

export default function WaitingForReviewer({
  children, goesOnHere, state, stopping, onStop, onLeave,
}: WaitingForReviewerProps) {
  const cardRef = useRef<HTMLDivElement>(null);
  const titleId = useId();

  // The message box is gone, and the focus with it. Somebody who works elsewhere stays there.
  useEffect(() => {
    const at = document.activeElement;
    if (!at || at === document.body) cardRef.current?.focus();
  }, []);

  return (
    <div
      ref={cardRef}
      role="group"
      aria-labelledby={titleId}
      tabIndex={-1}
      className="rounded-lg border border-amber-500/30 bg-amber-500/5 p-3 space-y-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green"
    >
      <p role="status" className="flex items-center gap-2 text-sm font-medium text-spotify-white">
        <Clock size={14} className="shrink-0 text-amber-500" />
        <span id={titleId}>Waiting for a reviewer</span>
      </p>
      {children}
      <p role="status" className="text-xs text-spotify-silver">{whatNow(goesOnHere, state)}</p>
      <div className="flex items-center gap-4">
        {/* A new tab: this page could not go back to waiting. */}
        <Link
          to="/approvals"
          target="_blank"
          aria-label="Open approvals (new tab)"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-spotify-green hover:underline"
        >
          Open approvals <ExternalLink size={12} aria-hidden />
        </Link>
        <Button size="sm" variant="secondary" onClick={onStop} disabled={stopping}>
          <Square size={12} /> {stopping ? 'Stopping...' : 'Stop'}
        </Button>
        {(!goesOnHere || state === 'missing') && (
          <Button size="sm" variant="ghost" onClick={onLeave}>Leave</Button>
        )}
      </div>
    </div>
  );
}
