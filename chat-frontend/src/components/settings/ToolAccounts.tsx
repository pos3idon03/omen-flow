import { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, Loader2 } from 'lucide-react';
import { disconnectOAuth, listToolConnections, startOAuth, type ToolConnection } from '../../api/toolAccounts';
import { isLost } from '../../utils/failedRequest';
import Button from '../shared/Button';

const messageOf = (err: unknown) => (isLost(err) ? 'The server could not be reached.' : (err as Error).message);

/** The OAuth tools, each with the person's own account. Agents use it when this person runs them. */
export default function ToolAccounts() {
  const [tools, setTools] = useState<ToolConnection[] | null>(null);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setError('');
    try {
      setTools(await listToolConnections());
    } catch (err) {
      setError(messageOf(err));
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  return (
    <section aria-labelledby="tool-accounts" className="space-y-3">
      <h2 id="tool-accounts" className="text-base font-semibold text-spotify-white">Tools</h2>
      {tools ? (
        tools.length ? (
          <ul className="space-y-2">
            {tools.map((tool) => (
              <ToolRow
                key={tool.tool_id}
                tool={tool}
                onDisconnected={() => setTools((all) => all!.map((t) => (t.tool_id === tool.tool_id ? { ...t, connected: false } : t)))}
              />
            ))}
          </ul>
        ) : (
          <p className="text-sm text-spotify-silver">
            No tool needs an account of yours yet. When a builder adds one that does, connect it here.
          </p>
        )
      ) : error ? (
        <div className="space-y-3">
          <p role="alert" className="text-sm text-spotify-red">{error}</p>
          <Button variant="secondary" onClick={() => void load()}>Try again</Button>
        </div>
      ) : (
        <p role="status" className="flex items-center gap-2 py-4 text-sm text-spotify-silver">
          <Loader2 size={18} className="animate-spin text-spotify-green" aria-hidden /> Loading your tools...
        </p>
      )}
    </section>
  );
}

function ToolRow({ tool, onDisconnected }: { tool: ToolConnection; onDisconnected: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const nameId = `tool-account-${tool.tool_id}`;

  /** Busy until it fails, or, for Connect, until the page goes to the provider. */
  const run = async (action: () => Promise<void>, staysBusy: boolean) => {
    setBusy(true);
    setError('');
    try {
      await action();
      if (!staysBusy) setBusy(false);
    } catch (err) {
      setError(messageOf(err));
      setBusy(false);
    }
  };
  const connect = () => run(async () => window.location.assign(await startOAuth(tool.tool_id)), true);
  const disconnect = () => run(async () => { await disconnectOAuth(tool.tool_id); onDisconnected(); }, false);

  return (
    <li aria-labelledby={nameId} className="rounded-lg border border-spotify-gray p-3 md:p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <p id={nameId} className="font-medium text-spotify-white break-words">{tool.tool_name}</p>
          {tool.connected ? (
            <p className="flex items-center gap-1 text-sm text-spotify-green">
              <CheckCircle2 size={14} aria-hidden /> Connected
            </p>
          ) : (
            <p className="text-sm text-spotify-silver">Not connected</p>
          )}
        </div>
        {tool.connected ? (
          <Button variant="secondary" size="sm" onClick={disconnect} disabled={busy} aria-label={`Disconnect ${tool.tool_name}`}>
            {busy ? 'Disconnecting...' : 'Disconnect'}
          </Button>
        ) : (
          <Button size="sm" onClick={connect} disabled={busy} aria-label={`Connect ${tool.tool_name}`}>{busy ? 'Connecting...' : 'Connect'}</Button>
        )}
      </div>
      {error && <p role="alert" className="mt-2 text-sm text-spotify-red break-words">{error}</p>}
    </li>
  );
}
