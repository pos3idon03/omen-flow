import { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2 } from 'lucide-react';
import { connectApp, disconnectApp, listAppAccounts, type AppAccount, type AppAccounts as Found } from '../../api/connectedApps';
import { isLost } from '../../utils/failedRequest';
import Button from '../shared/Button';

const messageOf = (err: unknown) => (isLost(err) ? 'The server could not be reached.' : (err as Error).message);

/** The apps that an admin has turned on, each with the person's own account. Without any there is nothing to see. */
export default function AppAccounts() {
  const [found, setFound] = useState<Found | null>(null);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setError('');
    try {
      setFound(await listAppAccounts());
    } catch (err) {
      setError(messageOf(err));
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  if (!error && !found?.accounts.length) return null;
  return (
    <section aria-labelledby="app-accounts" className="space-y-3">
      <h2 id="app-accounts" className="text-base font-semibold text-ink">Apps</h2>
      {error ? (
        <div className="space-y-3">
          <p role="alert" className="text-sm text-danger">{error}</p>
          <Button variant="secondary" onClick={() => void load()}>Try again</Button>
        </div>
      ) : found && (
        <>
          <p className="text-sm text-ink-muted">
            Agents use your account only when they work for you, and ask before they send anything: you, or a reviewer that was
            chosen for the agent, who then sees the content. Requests go through Composio ({found.region.toUpperCase()}){found.logs === 'kept' && ', which also keeps a log of what agents read and write there'}.
          </p>
          {!found.can_connect && (
            <p className="text-sm text-ink-muted">You cannot connect an account yet: an admin has to connect the first one.</p>
          )}
          <ul className="space-y-2">
            {found.accounts.map((app) => <AppRow key={app.toolkit} app={app} canConnect={found.can_connect} onChanged={load} />)}
          </ul>
        </>
      )}
    </section>
  );
}

function AppRow({ app, canConnect, onChanged }: { app: AppAccount; canConnect: boolean; onChanged: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const nameId = `app-account-${app.toolkit}`;

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setError('');
    try {
      await action();
    } catch (err) {
      setError(messageOf(err));
      setBusy(false);
    }
  };
  // Stays busy until the page goes to the sign-in.
  const connect = () => run(async () => window.location.assign(await connectApp(app.toolkit)));
  const disconnect = () => run(async () => {
    await disconnectApp(app.toolkit);
    await onChanged();
    setBusy(false);
  });

  return (
    <li aria-labelledby={nameId} className="rounded-lg border border-line p-3 md:p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0 flex-1 basis-48">
          <p id={nameId} className="font-medium text-ink break-words">{app.name}</p>
          {app.status === 'active' ? (
            <p className="flex items-center gap-1 text-sm text-accent-ink">
              <CheckCircle2 size={14} className="shrink-0" aria-hidden />
              <span className="min-w-0 break-words">Connected{app.label && ` as ${app.label}`}</span>
            </p>
          ) : app.status === 'expired' ? (
            <p className="flex items-center gap-1 text-sm text-warning">
              <AlertTriangle size={14} className="shrink-0" aria-hidden /> The access has ended
            </p>
          ) : (
            <p className="text-sm text-ink-muted">Not connected</p>
          )}
        </div>
        <div className="flex gap-2">
          {app.status !== 'active' && canConnect && (
            <Button size="sm" onClick={connect} disabled={busy} aria-label={`Connect ${app.name}`}>
              {app.status === 'expired' ? 'Connect again' : 'Connect'}
            </Button>
          )}
          {app.status !== 'none' && (
            <Button variant="secondary" size="sm" onClick={disconnect} disabled={busy} aria-label={`Disconnect ${app.name}`}>Disconnect</Button>
          )}
        </div>
      </div>
      <details className="mt-2 text-sm text-ink-muted">
        <summary className="cursor-pointer">What agents may do</summary>
        <ul className="mt-1 list-disc pl-5">{app.actions.map((action) => <li key={action}>{action}</li>)}</ul>
      </details>
      {error && <p role="alert" className="mt-2 text-sm text-danger break-words">{error}</p>}
    </li>
  );
}
