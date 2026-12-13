import { useCallback, useEffect, useRef, useState } from 'react';
import { Loader2 } from 'lucide-react';
import {
  activateTrigger, deactivateTrigger, deleteTrigger, getTriggerStatus, makePairingCode,
  type BotSecrets, type BotService, type UserTriggerStatusItem,
} from '../../api/userTriggers';
import { useBotStore } from '../../stores/botStore';
import { isLost, isRefused } from '../../utils/failedRequest';
import Button from '../shared/Button';
import BotCard from './BotCard';

const SERVICES: BotService[] = ['telegram', 'slack'];

const withoutBot = (service: BotService): UserTriggerStatusItem => ({
  service, is_active: false, channel_id: null, connected: false, bot_name: null, team_name: null, setup_urls: null,
  needs_pairing: false, pairing_code: null, pairing_expires_at: null, pairing_url: null,
});

const ASK_EVERY = 5_000;

export default function ConnectedAccounts() {
  const [bots, setBots] = useState<UserTriggerStatusItem[] | null>(null);
  const [error, setError] = useState('');
  /** Raised by each request, so that a list that was asked for before a change is not shown after it. */
  const latest = useRef(0);
  const askedAt = useRef(0);
  const isAsking = useRef(false);
  const isRefusing = useRef(false);

  const load = useCallback(async () => {
    const mine = ++latest.current;
    askedAt.current = Date.now();
    isAsking.current = true;
    try {
      const { triggers } = await getTriggerStatus();
      if (mine !== latest.current) return;
      setBots(triggers);
      isRefusing.current = false;
      setError('');
    } catch (err) {
      if (mine !== latest.current) return;
      isRefusing.current = isRefused(err);
      setError(isLost(err) ? 'The server could not be reached.' : (err as Error).message);
    } finally {
      isAsking.current = false;
    }
  }, []);

  useEffect(() => {
    void load();
    // Slack is set up in another tab, and the person comes back from there.
    const onFocus = () => {
      if (!hasCode.current) void load();
    };
    window.addEventListener('focus', onFocus);
    return () => window.removeEventListener('focus', onFocus);
  }, [load]);

  // The owner sends the code in another window, and nobody tells this page. The tick is shorter than the pause
  // between two requests, so that the page asks at once when it is seen again.
  const isWaiting = !!bots?.some((bot) => bot.connected && bot.is_active && bot.pairing_code);
  const hasCode = useRef(false);
  hasCode.current = isWaiting;
  useEffect(() => {
    if (!isWaiting) return;
    const ask = () => {
      const isDue = Date.now() - askedAt.current >= ASK_EVERY && !isAsking.current && !isRefusing.current;
      if (isDue && document.visibilityState === 'visible') void load();
    };
    const timer = setInterval(ask, 1_000);
    window.addEventListener('focus', ask);
    return () => {
      clearInterval(timer);
      window.removeEventListener('focus', ask);
    };
  }, [isWaiting, load]);

  useEffect(() => {
    if (bots) useBotStore.getState().show(bots);
  }, [bots]);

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
        <div className="flex flex-wrap items-center gap-3">
          <p role="alert" className="text-sm text-spotify-red">This list may be out of date: {error}</p>
          <Button variant="secondary" size="sm" onClick={() => void load()}>Try again</Button>
        </div>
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
          onNewCode={() => change(service, () => makePairingCode(service)).catch((err) => {
            if ((err as { status?: number }).status !== 404) throw err;
            return load();  // the bot is gone
          })}
        />
      ))}
    </div>
  );
}
