import { useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { CheckCircle2, Loader2, XCircle } from 'lucide-react';
import { finishApp } from '../api/connectedApps';
import { finishOAuth } from '../api/toolAccounts';

type Result = { name: string } | { error: string } | null;

/** Whether Composio sent the browser back, and not the provider of a tool: that always gives the state that it got. */
const isFromComposio = (query: URLSearchParams) => (
  !query.get('state') && ['session_uri', 'status', 'connected_account_id', 'connectedAccountId'].some((name) => query.has(name))
);

/** Where a provider or Composio sends the browser back. What it brings works once, so the page sends it once. */
export default function OAuthCallbackPage() {
  const { search } = useLocation();
  const navigate = useNavigate();
  const [query] = useState(() => new URLSearchParams(search));
  const [result, setResult] = useState<Result>(null);
  const sent = useRef(false);

  useEffect(() => {
    if (sent.current) return;
    sent.current = true;
    navigate('/oauth/callback', { replace: true });
    const done = (name: string) => setResult({ name });
    const refused = (err: unknown) => setResult({ error: (err as Error).message });
    if (isFromComposio(query)) {
      const failed = !['', 'success', 'active'].includes((query.get('status') ?? '').toLowerCase());
      finishApp({ session_uri: query.get('session_uri') ?? '', failed }).then((r) => done(r.label ? `${r.name} as ${r.label}` : r.name), refused);
      return;
    }
    const code = query.get('code');
    const state = query.get('state');
    const error = query.get('error');
    if (!state || !(code || error)) {
      setResult({ error: 'There is nothing to finish here. Connect your account from Settings.' });
      return;
    }
    finishOAuth(code ? { code, state } : { error: error!, state })
      .then((r) => done(r.tool_name), refused);
  }, [query, navigate]);

  return (
    <div className="h-full overflow-y-auto p-4 md:p-6">
      <div className="max-w-md mx-auto mt-8 md:mt-12 flex flex-col items-center text-center gap-4">
        {!result ? (
          <p role="status" className="flex items-center gap-2 text-ink-muted">
            <Loader2 size={18} className="animate-spin text-accent-ink" aria-hidden /> Connecting your account...
          </p>
        ) : 'name' in result ? (
          <>
            <CheckCircle2 size={32} className="text-success" aria-hidden />
            <h1 className="text-lg font-semibold text-ink">Connected to {result.name}</h1>
            <p className="text-sm text-ink-muted">Agents can now use this with your account.</p>
            <Link to="/settings" state={{ section: 'accounts' }} className="inline-flex min-h-[44px] items-center text-sm text-accent-ink hover:underline">Back to Settings</Link>
          </>
        ) : (
          <>
            <XCircle size={32} className="text-danger" aria-hidden />
            <h1 className="text-lg font-semibold text-ink">Could not connect</h1>
            <p role="alert" className="text-sm text-ink-muted break-words">{result.error}</p>
            <Link to="/settings" state={{ section: 'accounts' }} className="inline-flex min-h-[44px] items-center text-sm text-accent-ink hover:underline">Try again from Settings</Link>
          </>
        )}
      </div>
    </div>
  );
}
