import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { Clock, ExternalLink, Square } from 'lucide-react';
import Button from './Button';

interface WaitingForReviewerProps {
  /** What the reviewer decides about. */
  children?: ReactNode;
  /** False when the rest of the run cannot be shown here. */
  goesOnHere: boolean;
  stopping: boolean;
  onStop: () => void;
}

export default function WaitingForReviewer({ children, goesOnHere, stopping, onStop }: WaitingForReviewerProps) {
  return (
    <div className="rounded-lg border border-amber-500/30 bg-amber-500/5 p-3 space-y-2">
      <p role="status" className="flex items-center gap-2 text-sm font-medium text-spotify-white">
        <Clock size={14} className="shrink-0 text-amber-500" />
        <span>Waiting for a reviewer</span>
      </p>
      {children}
      <p className="text-xs text-spotify-silver">
        {goesOnHere
          ? 'The rest appears here after the answer. Keep this page open.'
          : 'The rest cannot be shown here. Ask again after the answer.'}
      </p>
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
      </div>
    </div>
  );
}
