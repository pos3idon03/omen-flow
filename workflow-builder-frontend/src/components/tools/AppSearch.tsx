import { useId } from 'react';
import { listAvailableApps, type AvailableApp } from '../../api/connectedApps';
import Button from '../shared/Button';
import AskedState from './AskedState';
import { useAsked } from './useAsked';

/** Long enough to type on without a request per letter. */
const TYPING_PAUSE_MS = 300;
/** The server names no more than this. */
const MOST_APPS = 50;

interface AppSearchProps {
  text: string;
  onText: (text: string) => void;
  onPick: (app: AvailableApp) => void;
}

/** The apps of Composio that can be added. */
export default function AppSearch({ text, onText, onPick }: AppSearchProps) {
  const id = useId();
  const term = text.trim();
  const { answer: apps, error, loading, again } = useAsked(
    (signal) => listAvailableApps(term, signal), term, term ? TYPING_PAUSE_MS : 0,
  );

  let count = '';
  if (apps) {
    if (apps.length >= MOST_APPS) count = `The first ${MOST_APPS} apps are shown. Type a name to find others.`;
    else if (apps.length) count = `${apps.length} ${apps.length === 1 ? 'app' : 'apps'} found.`;
    else count = term ? `No app found for "${term}".` : 'There is no app to add.';
  }

  return (
    <div className="space-y-4">
      <div className="space-y-1.5">
        <label htmlFor={id} className="text-sm font-medium text-ink-muted">Search for an app</label>
        <input
          id={id} type="search" className="field w-full" autoFocus autoComplete="off" maxLength={100}
          value={text} onChange={(e) => onText(e.target.value)} aria-describedby={`${id}-hint`}
        />
        <p id={`${id}-hint`} className="text-xs text-ink-muted">
          Only apps with a sign-in that Composio runs are here. Apps that are on already are not.
        </p>
      </div>
      <AskedState loading={loading && 'Searching...'} done={count} showDone error={error} onAgain={again} />
      {!!apps?.length && (
        <ul className="divide-y divide-line" aria-label="Apps to add" aria-busy={loading}>
          {apps.map((app) => (
            <li key={app.toolkit} className="flex items-center justify-between gap-3 py-3">
              <div className="min-w-0 flex-1">
                <p className="break-words font-medium text-ink">{app.name}</p>
                <p className="break-words text-xs text-ink-muted">{app.description}</p>
                <p className="mt-1 text-xs text-ink-muted">{app.actions_count} {app.actions_count === 1 ? 'action' : 'actions'}</p>
              </div>
              <Button type="button" size="sm" variant="secondary" onClick={() => onPick(app)} aria-label={`Choose ${app.name}`}>Choose</Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
