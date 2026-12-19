import { WifiOff } from 'lucide-react';
import type { Connection } from '../../api/sse';

/** `unsent`: nobody knows yet whether the request for the run has arrived, or the server failed with it. */
export type RunConnection = Connection | 'unsent';

interface LostConnectionProps {
  connection: RunConnection;
  /** What goes on without this page, as a sentence. */
  goesOn: string;
  /** Nobody sees it, so it is not read aloud. */
  isHidden?: boolean;
}

/** Why the progress stands still. The run itself goes on, so this is no error. Show it as long as the run is followed. */
export default function LostConnection({ connection, goesOn, isHidden }: LostConnectionProps) {
  return (
    // Always there, so that a change in it is read aloud.
    <div role={isHidden ? undefined : 'status'} aria-live={isHidden ? undefined : 'polite'}>
      {connection !== 'open' && (
        <p className="mt-2 flex items-start gap-1.5 font-sans text-xs text-spotify-silver">
          <WifiOff size={14} aria-hidden className="mt-px shrink-0" />
          <span className="min-w-0">
            {connection === 'unsent'
              ? 'No answer from the server. Checking whether your message has arrived…'
              : `${connection === 'offline' ? 'You are offline.' : 'Reconnecting…'} ${goesOn}`}
          </span>
        </p>
      )}
    </div>
  );
}
