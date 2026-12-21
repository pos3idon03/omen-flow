import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import Input from '../shared/Input';
import CopyField from '../shared/CopyField';
import { getOAuthRedirectUris } from '../../api/tools';
import type { OAuthRedirectUris } from '../../types/tool';

export interface OAuthValues {
  clientId: string;
  /** Write-only: empty keeps the saved one. */
  secret: string;
  scopes: string;
}

interface Props {
  value: OAuthValues;
  onChange: (value: OAuthValues) => void;
  hasSavedSecret: boolean;
}

/** The OAuth client of a tool, and the addresses to enter at the provider. */
export default function OAuthFields({ value, onChange, hasSavedSecret }: Props) {
  const [uris, setUris] = useState<OAuthRedirectUris | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let live = true;
    getOAuthRedirectUris().then(
      (r) => { if (live) setUris(r); },
      (err) => { if (live) setError((err as Error).message); },
    );
    return () => { live = false; };
  }, []);

  return (
    <fieldset className="shrink-0 space-y-4">
      <legend className="sr-only">OAuth</legend>
      <div className="space-y-1.5">
        <Input
          label="Client ID (optional)"
          value={value.clientId}
          onChange={(e) => onChange({ ...value, clientId: e.target.value })}
          aria-describedby="oauth-client-hint"
          autoComplete="off"
        />
        <p id="oauth-client-hint" className="text-xs text-spotify-silver">
          Leave Client ID empty if the server registers clients itself.
        </p>
      </div>
      <Input
        label="Client secret (optional)"
        type="password"
        placeholder={hasSavedSecret ? 'A secret is saved. Enter a new one to replace it' : 'Enter client secret'}
        value={value.secret}
        onChange={(e) => onChange({ ...value, secret: e.target.value })}
        autoComplete="new-password"
      />
      <Input
        label="Scopes"
        placeholder="Separated by spaces, e.g. read write"
        value={value.scopes}
        onChange={(e) => onChange({ ...value, scopes: e.target.value })}
        autoComplete="off"
      />
      <div className="space-y-3">
        <p className="text-sm text-spotify-silver">Enter both redirect addresses at the provider.</p>
        {uris ? (
          <>
            <CopyField label="Redirect address for the builder" value={uris.builder} />
            <CopyField label="Redirect address for the chat" value={uris.chat} />
          </>
        ) : error ? (
          <p role="alert" className="text-sm text-spotify-red break-words">
            The redirect addresses could not be loaded: {error}. Close and open this form to try again.
          </p>
        ) : (
          <p role="status" className="flex items-center gap-2 text-sm text-spotify-silver">
            <Loader2 size={14} className="animate-spin" aria-hidden /> Loading the redirect addresses...
          </p>
        )}
      </div>
    </fieldset>
  );
}
