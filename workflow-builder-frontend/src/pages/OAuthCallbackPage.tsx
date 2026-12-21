import { useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { CheckCircle2, Loader2, XCircle } from 'lucide-react';
import TopBar from '../components/layout/TopBar';
import { finishOAuth } from '../api/tools';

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
      setResult({ error: 'There is nothing to finish here. Connect your account from Tools.' });
      return;
    }
    finishOAuth(code ? { code, state } : { error: error!, state })
      .then((r) => setResult({ name: r.tool_name }), (err) => setResult({ error: (err as Error).message }));
  }, [query, navigate]);

  return (
    <>
      <TopBar title="Connect account" />
      <div className="flex-1 overflow-y-auto p-4 md:p-6">
        <div className="max-w-md mx-auto mt-12 flex flex-col items-center text-center gap-4">
          {!result ? (
            <p role="status" className="flex items-center gap-2 text-spotify-silver">
              <Loader2 size={18} className="animate-spin text-spotify-green" aria-hidden /> Connecting your account...
            </p>
          ) : 'name' in result ? (
            <>
              <CheckCircle2 size={32} className="text-spotify-green" aria-hidden />
              <h2 className="text-lg font-semibold text-spotify-white">Connected to {result.name}</h2>
              <p className="text-sm text-spotify-silver">Agents can now use this tool with your account.</p>
              <Link to="/tools" className="text-sm text-spotify-green hover:underline">Back to Tools</Link>
            </>
          ) : (
            <>
              <XCircle size={32} className="text-spotify-red" aria-hidden />
              <h2 className="text-lg font-semibold text-spotify-white">Could not connect</h2>
              <p role="alert" className="text-sm text-spotify-silver break-words">{result.error}</p>
              <Link to="/tools" className="text-sm text-spotify-green hover:underline">Try again from Tools</Link>
            </>
          )}
        </div>
      </div>
    </>
  );
}
