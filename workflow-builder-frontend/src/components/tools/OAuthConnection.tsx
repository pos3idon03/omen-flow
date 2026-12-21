import { useState } from 'react';
import { CheckCircle2 } from 'lucide-react';
import Button from '../shared/Button';
import { disconnectOAuth, startOAuth } from '../../api/tools';
import { useUIStore } from '../../stores/uiStore';
import type { ToolResponse } from '../../types/tool';

/** Whether the person who is signed in has connected their own account to this OAuth tool. */
export default function OAuthConnection({ tool, onChanged }: { tool: ToolResponse; onChanged: () => void }) {
  const addToast = useUIStore((s) => s.addToast);
  const [busy, setBusy] = useState(false);

  const connect = async () => {
    setBusy(true);
    try {
      // The page goes to the provider, so it stays busy.
      window.location.assign(await startOAuth(tool.id));
    } catch (err) {
      addToast((err as Error).message, 'error');
      setBusy(false);
    }
  };

  const disconnect = async () => {
    setBusy(true);
    try {
      await disconnectOAuth(tool.id);
      addToast(`Disconnected from ${tool.name}`, 'success');
      onChanged();
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setBusy(false);
    }
  };

  if (!tool.oauth_connected) {
    return (
      <Button size="sm" variant="secondary" onClick={connect} disabled={busy} aria-label={`Connect ${tool.name}`}>
        {busy ? 'Connecting...' : 'Connect'}
      </Button>
    );
  }
  return (
    <span className="flex flex-wrap items-center gap-2">
      <span className="inline-flex items-center gap-1 text-xs text-spotify-green">
        <CheckCircle2 size={12} aria-hidden /> Connected
      </span>
      <Button size="sm" variant="ghost" onClick={disconnect} disabled={busy} aria-label={`Disconnect ${tool.name}`}>
        {busy ? 'Disconnecting...' : 'Disconnect'}
      </Button>
    </span>
  );
}
