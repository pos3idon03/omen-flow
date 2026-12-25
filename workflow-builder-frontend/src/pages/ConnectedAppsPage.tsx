import { useCallback, useEffect, useRef, useState } from 'react';
import { CheckCircle2, Loader2 } from 'lucide-react';
import {
  listConnectedApps, sayLogs, saveAppScopes, turnOffApp, turnOnApp, type ConnectedApp, type ConnectedApps, type LogsChoice,
} from '../api/connectedApps';
import { useIsAdmin } from '../hooks/useRole';
import TopBar from '../components/layout/TopBar';
import AddedAppModal from '../components/tools/AddedAppModal';
import AppActionsModal from '../components/tools/AppActionsModal';
import AppRightsModal from '../components/tools/AppRightsModal';
import Button from '../components/shared/Button';
import CopyField from '../components/shared/CopyField';
import { askFirst } from '../components/shared/askFirst';
import { useUIStore } from '../stores/uiStore';

const LOGS: { value: LogsChoice; label: string; text: string }[] = [
  {
    value: 'kept', label: 'Composio keeps logs',
    text: 'What agents read and write in these apps is stored at Composio too. Use this only with test accounts, or when everybody agrees.',
  },
  {
    value: 'not_kept', label: 'Composio keeps no logs',
    text: 'Choose this only after you have turned the logs off in your account at Composio, which needs a paid plan there.',
  },
];

/** The open window. `add` has no app yet: it is chosen there. */
type OpenWindow = { on: 'add' } | { on: 'actions' | 'rights'; app: ConnectedApp };

const actionsSaved = (name: string) => `The actions of ${name} are saved. Save the schedules of workflows that use ${name} again.`;

/** Whether these are other actions than the ones that agents have now. The server keeps its own order. */
const areOther = (app: ConnectedApp, actions: string[]) => app.actions.some((a) => a.chosen !== actions.includes(a.slug));

const CARD = 'rounded-lg border border-line bg-surface p-4 space-y-3';

export default function ConnectedAppsPage() {
  const isAdmin = useIsAdmin();
  const [found, setFound] = useState<ConnectedApps | null>(null);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setError('');
    try {
      setFound(await listConnectedApps());
    } catch (err) {
      setError((err as Error).message);
    }
  }, []);

  useEffect(() => { if (isAdmin) void load(); }, [isAdmin, load]);

  return (
    <>
      <TopBar title="Connected apps" />
      <div className="flex-1 overflow-y-auto p-4 md:p-6">
        {/* `gap` and not `space-y`: that one would push an open window down. */}
        <div className="mx-auto flex max-w-3xl flex-col gap-4">
          {!isAdmin ? (
            <p className="text-sm text-ink-muted">Only an admin can turn apps on and off.</p>
          ) : found?.available ? (
            <Setup found={found} onChanged={load} />
          ) : found ? (
            <p className="text-sm text-ink-muted">
              This installation has no key of Composio yet, the service that connects people&apos;s accounts. Whoever runs the
              server sets <code>COMPOSIO_API_KEY</code>. Then the apps are here.
            </p>
          ) : !error && (
            <p role="status" className="flex items-center gap-2 text-sm text-ink-muted">
              <Loader2 size={18} className="animate-spin text-accent-ink" aria-hidden /> Loading the apps...
            </p>
          )}
          {error && (
            <div className="space-y-3">
              <p role="alert" className="text-sm text-danger">{error}</p>
              <Button variant="secondary" onClick={() => void load()}>Try again</Button>
            </div>
          )}
        </div>
      </div>
    </>
  );
}

function Setup({ found, onChanged }: { found: ConnectedApps; onChanged: () => Promise<void> }) {
  const addToast = useUIStore((s) => s.addToast);
  const [open, setOpen] = useState<OpenWindow | null>(null);
  const shown = useRef(open);
  shown.current = open;

  /** The toast says why it failed. */
  const run = async (action: () => Promise<void>) => {
    try {
      await action();
      await onChanged();
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  };
  /** The window says why it failed. When it was closed in the meantime, the toast does. */
  const saveIn = async (from: OpenWindow, action: () => Promise<void>, done?: string) => {
    try {
      await action();
    } catch (err) {
      if (shown.current !== from) addToast((err as Error).message, 'error');
      // A part can be saved all the same: the actions, but not the rights.
      void onChanged();
      throw err;
    }
    setOpen((now) => (now === from ? null : now));
    if (done) addToast(done, 'success');
    await onChanged();
  };
  const turnOff = async (app: ConnectedApp) => {
    const sure = await askFirst({
      title: `Turn off ${app.name}?`,
      text: `Agents can no longer use it, and the access to every account that people have connected ends (${app.connected_people}). ${app.added ? 'It leaves this list, and you can add it again. Then' : 'To use it again,'} each person has to connect again.`,
      action: 'Turn off',
      danger: true,
    });
    if (sure) await run(() => turnOffApp(app.toolkit));
  };

  return (
    <>
      <fieldset className={CARD}>
        <legend className="float-left mb-2 w-full font-semibold text-ink">1. Logs at Composio</legend>
        <p className="clear-both text-sm text-ink-muted">
          Requests go through Composio ({found.region.toUpperCase()}). Say how your account there is set. Nothing is changed at Composio, and people
          see this before they connect an account.
        </p>
        {LOGS.map((option) => (
          <label key={option.value} className="flex cursor-pointer items-start gap-3">
            <input
              type="radio" name="logs" className="mt-1 accent-accent"
              checked={found.logs === option.value} onChange={() => void run(() => sayLogs(option.value))}
            />
            <span>
              <span className="block text-sm font-medium text-ink">{option.label}</span>
              <span className="block text-xs text-ink-muted">{option.text}</span>
            </span>
          </label>
        ))}
        {found.logs && found.logs_at && (
          <p className="text-xs text-ink-muted">Said by {found.logs_by} on {new Date(found.logs_at).toLocaleDateString()}.</p>
        )}
      </fieldset>

      <section aria-labelledby="apps-check" className={CARD}>
        <h2 id="apps-check" className="font-semibold text-ink">2. Check who signs in</h2>
        <CopyField
          label="Address for Composio"
          value={found.verifier_address}
          hint="Enter it at Composio under Settings > General, as the address that checks who signed in. Without it nobody can connect an account."
        />
        {found.checked ? (
          <p className="flex items-center gap-1 text-sm text-success"><CheckCircle2 size={14} aria-hidden /> It works. Everybody can connect their accounts.</p>
        ) : (
          <p className="text-sm text-ink-muted">
            Then turn an app on and connect your own account first, in{' '}
            <a href={new URL('/settings', found.verifier_address).href} target="_blank" rel="noreferrer" className="text-accent-ink underline">
              the chat app, under Settings &gt; Connected accounts
            </a>. After that everybody can.
          </p>
        )}
      </section>

      <section aria-labelledby="apps-list" className={CARD}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 id="apps-list" className="font-semibold text-ink">3. Apps</h2>
          <Button size="sm" variant="secondary" onClick={() => setOpen({ on: 'add' })} disabled={!found.logs}>Add app</Button>
        </div>
        {!found.logs && <p className="text-sm text-ink-muted">Answer the question about the logs first.</p>}
        <ul className="divide-y divide-line">
          {found.apps.map((app) => (
            <li key={app.toolkit} aria-labelledby={`app-${app.toolkit}`} className="flex flex-wrap items-center justify-between gap-3 py-3">
              <div className="min-w-0 flex-1 basis-56">
                <p id={`app-${app.toolkit}`} className="break-words font-medium text-ink">{app.name}</p>
                <p className="break-words text-xs text-ink-muted">{app.description}</p>
                {app.enabled && (
                  <p className="mt-1 text-xs text-accent-ink">
                    On: {app.added
                      ? `${app.actions.length} ${app.actions.length === 1 ? 'action' : 'actions'}`
                      : `${app.actions.filter((a) => a.chosen).length} of ${app.actions.length} actions`}, {app.connected_people} connected
                  </p>
                )}
              </div>
              {app.enabled ? (
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" variant="secondary" onClick={() => setOpen({ on: 'actions', app })} aria-label={`Actions of ${app.name}`}>Actions</Button>
                  <Button size="sm" variant="secondary" onClick={() => setOpen({ on: 'rights', app })} aria-label={`Rights of ${app.name}`}>Rights</Button>
                  <Button size="sm" variant="secondary" onClick={() => void turnOff(app)} aria-label={`Turn off ${app.name}`}>Turn off</Button>
                </div>
              ) : (
                <Button size="sm" onClick={() => setOpen({ on: 'actions', app })} disabled={!found.logs} aria-label={`Turn on ${app.name}`}>Turn on</Button>
              )}
            </li>
          ))}
        </ul>
      </section>

      {open?.on === 'actions' && !open.app.added && (
        <AppActionsModal
          app={open.app}
          onClose={() => setOpen(null)}
          onSave={(actions) => saveIn(
            open, () => turnOnApp(open.app.toolkit, actions),
            open.app.enabled && areOther(open.app, actions) ? actionsSaved(open.app.name) : undefined,
          )}
        />
      )}
      {(open?.on === 'add' || (open?.on === 'actions' && open.app.added)) && (
        <AddedAppModal
          app={open.on === 'actions' ? open.app : undefined}
          onClose={() => setOpen(null)}
          onSave={({ toolkit, name }, actions, scopes) => saveIn(
            open, () => turnOnApp(toolkit, actions, scopes),
            open.on === 'add' ? `${name} is on.` : actionsSaved(name),
          )}
        />
      )}
      {open?.on === 'rights' && (
        <AppRightsModal
          app={open.app}
          onClose={() => setOpen(null)}
          onSave={(scopes) => saveIn(
            open, () => saveAppScopes(open.app.toolkit, scopes), `The rights of ${open.app.name} are saved. They count for new connections.`,
          )}
        />
      )}
    </>
  );
}
