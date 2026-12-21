import { useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { CheckCircle2, Loader2, XCircle } from 'lucide-react';
import { finishOAuth } from '../api/toolAccounts';

type Result = { name: string } | { error: string } | null;

/** Where the OAuth provider sends the browser back. Its state works once, so the page sends it once. */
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
    const code = query.get('code');
    const state = query.get('state');
    const error = query.get('error');
    if (!state || !(code || error)) {
      setResult({ error: 'There is nothing to finish here. Connect your account from Settings.' });
      return;
    }
    finishOAuth(code ? { code, state } : { error: error!, state })
      .then((r) => setResult({ name: r.tool_name }), (err) => setResult({ error: (err as Error).message }));
  }, [query, navigate]);

  return (
    <div className="h-full overflow-y-auto p-4 md:p-6">
      <div className="max-w-md mx-auto mt-8 md:mt-12 flex flex-col items-center text-center gap-4">
        {!result ? (
          <p role="status" className="flex items-center gap-2 text-spotify-silver">
            <Loader2 size={18} className="animate-spin text-spotify-green" aria-hidden /> Connecting your account...
          </p>
        ) : 'name' in result ? (
          <>
            <CheckCircle2 size={32} className="text-spotify-green" aria-hidden />
            <h1 className="text-lg font-semibold text-spotify-white">Connected to {result.name}</h1>
            <p className="text-sm text-spotify-silver">Agents can now use this tool with your account.</p>
            <Link to="/settings" state={{ section: 'accounts' }} className="inline-flex min-h-[44px] items-center text-sm text-spotify-green hover:underline">Back to Settings</Link>
          </>
        ) : (
          <>
            <XCircle size={32} className="text-spotify-red" aria-hidden />
            <h1 className="text-lg font-semibold text-spotify-white">Could not connect</h1>
            <p role="alert" className="text-sm text-spotify-silver break-words">{result.error}</p>
            <Link to="/settings" state={{ section: 'accounts' }} className="inline-flex min-h-[44px] items-center text-sm text-spotify-green hover:underline">Try again from Settings</Link>
          </>
        )}
      </div>
    </div>
  );
}
