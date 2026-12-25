import { Loader2 } from 'lucide-react';
import Button from '../shared/Button';

interface AskedStateProps {
  loading: string | false;
  /** Read out, in the same place, when the answer is there. */
  done: string;
  /** It is shown too. */
  showDone?: boolean;
  error: string;
  onAgain: () => void;
}

/** For a part of a dialog that waits for the server: what it waits for, or why it failed with "Try again". */
export default function AskedState({ loading, done, showDone, error, onAgain }: AskedStateProps) {
  return (
    <>
      <p role="status" className={loading || (showDone && !error) ? 'flex items-center gap-2 text-sm text-ink-muted' : 'sr-only'}>
        {loading
          ? <><Loader2 size={18} className="shrink-0 animate-spin text-accent-ink" aria-hidden /> {loading}</>
          : !error && <span className="min-w-0 break-words">{done}</span>}
      </p>
      {error && (
        <div className="space-y-3">
          <p role="alert" className="break-words text-sm text-danger">{error}</p>
          <Button
            type="button"
            variant="secondary"
            onClick={(e) => {
              // The button goes away: without this the focus would leave the dialog.
              e.currentTarget.closest<HTMLElement>('[role="dialog"]')?.focus();
              onAgain();
            }}
          >
            Try again
          </Button>
        </div>
      )}
    </>
  );
}
