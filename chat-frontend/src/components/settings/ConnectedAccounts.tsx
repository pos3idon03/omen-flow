import { useCallback, useEffect, useRef, useState } from 'react';
import { Loader2 } from 'lucide-react';
import {
  activateTrigger, deactivateTrigger, deleteTrigger, getTriggerStatus,
  type BotSecrets, type BotService, type UserTriggerStatusItem,
} from '../../api/userTriggers';
import Button from '../shared/Button';
import BotCard from './BotCard';

const SERVICES: BotService[] = ['telegram', 'slack'];

const withoutBot = (service: BotService): UserTriggerStatusItem => ({
  service, is_active: false, channel_id: null, connected: false, bot_name: null, team_name: null, setup_urls: null,
});

export default function ConnectedAccounts() {
  const [bots, setBots] = useState<UserTriggerStatusItem[] | null>(null);
  const [error, setError] = useState('');
  /** Raised by each request, so that a list that was asked for before a change is not shown after it. */
  const latest = useRef(0);

  const load = useCallback(async () => {
    const mine = ++latest.current;
    try {
      const { triggers } = await getTriggerStatus();
      if (mine !== latest.current) return;
      setBots(triggers);
      setError('');
    } catch (err) {
      if (mine === latest.current) setError((err as Error).message);
    }
  }, []);

  useEffect(() => {
    void load();
    // Slack is set up in another tab, and the person comes back from there.
    const onFocus = () => void load();
    window.addEventListener('focus', onFocus);
    return () => window.removeEventListener('focus', onFocus);
  }, [load]);

  const change = async (service: BotService, request: () => Promise<Partial<UserTriggerStatusItem>>) => {
    latest.current += 1;
    try {
      const changed = await request();
      setBots((prev) => (prev ?? []).map((bot) => (bot.service === service ? { ...bot, ...changed } : bot)));
    } finally {
      latest.current += 1;
    }
  };

  if (!bots) {
    return error ? (
      <div className="space-y-3">
        <p role="alert" className="text-sm text-spotify-red">{error}</p>
        <Button variant="secondary" className="min-h-[44px]" onClick={() => { setError(''); void load(); }}>
          Try again
        </Button>
      </div>
    ) : (
      <p role="status" className="flex items-center gap-2 py-8 text-sm text-spotify-silver">
        <Loader2 size={18} className="animate-spin text-spotify-green" aria-hidden /> Loading your bots...
      </p>
    );
  }

  return (
    <div className="space-y-4">
      {error && (
        <p role="alert" className="text-sm text-spotify-red">This list may be out of date: {error}</p>
      )}
      {SERVICES.map((service) => (
        <BotCard
          key={service}
          service={service}
          bot={bots.find((b) => b.service === service) ?? withoutBot(service)}
          onActivate={(secrets: BotSecrets) => change(service, () => activateTrigger(service, secrets))}
          onDeactivate={() => change(service, () => deactivateTrigger(service))}
          onDisconnect={() => change(service, async () => {
            await deleteTrigger(service);
            return withoutBot(service);
          })}
        />
      ))}
    </div>
  );
}
