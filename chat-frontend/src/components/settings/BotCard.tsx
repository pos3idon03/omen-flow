import { useEffect, useId, useRef, useState } from 'react';
import { CheckCircle2, CircleDashed, Loader2 } from 'lucide-react';
import type { BotSecrets, BotService, UserTriggerStatusItem } from '../../api/userTriggers';
import { waitsForOwner } from '../../stores/botStore';
import BrandIcon from '../shared/BrandIcon';
import Button from '../shared/Button';
import CopyField from '../shared/CopyField';
import Input from '../shared/Input';
import PairOwner from './PairOwner';

interface SecretField {
  key: keyof BotSecrets;
  label: string;
  placeholder: string;
  hint: string;
}

const SERVICES: Record<BotService, { label: string; about: string; secrets: SecretField[] }> = {
  telegram: {
    label: 'Telegram',
    about: 'Send your bot a message, and it starts the workflow that fits.',
    secrets: [
      {
        key: 'bot_token',
        label: 'Bot token',
        placeholder: '123456:ABC-DEF...',
        hint: 'In Telegram, ask @BotFather for a new bot. It answers with the token.',
      },
    ],
  },
  slack: {
    label: 'Slack',
    about: 'Write to your bot or mention it in a channel, and it starts the workflow that fits.',
    secrets: [
      {
        key: 'bot_token',
        label: 'Bot token',
        placeholder: 'xoxb-...',
        hint: 'In your Slack app: OAuth & Permissions, Bot User OAuth Token.',
      },
      {
        key: 'signing_secret',
        label: 'Signing secret',
        placeholder: '',
        hint: 'In your Slack app: Basic Information, App Credentials.',
      },
    ],
  },
};

const TOUCH = 'min-h-[44px]';

interface BotCardProps {
  service: BotService;
  bot: UserTriggerStatusItem;
  /** Each rejects with the server's sentence. */
  onActivate: (secrets: BotSecrets) => Promise<void>;
  onDeactivate: () => Promise<void>;
  onDisconnect: () => Promise<void>;
  onNewCode: () => Promise<void>;
}

function Status({ bot }: { bot: UserTriggerStatusItem }) {
  const who = bot.bot_name && bot.team_name ? ` as @${bot.bot_name} in ${bot.team_name}` : '';
  if (!bot.connected) return <>Not connected</>;
  if (!bot.is_active) return <>{who ? `Switched off. It was connected${who}.` : 'Switched off'}</>;
  if (waitsForOwner(bot)) {
    return (
      <>
        <CircleDashed size={16} className="shrink-0" aria-hidden />
        <span className="font-medium text-spotify-white">One step left</span>
      </>
    );
  }
  return (
    <>
      <CheckCircle2 size={16} className="shrink-0 text-spotify-green" aria-hidden />
      <span className="min-w-0 break-words font-medium text-spotify-white">Connected{who}</span>
    </>
  );
}

/** One service with the person's own bot: what it is, and the form or the buttons that change it. */
export default function BotCard({ service, bot, onActivate, onDeactivate, onDisconnect, onNewCode }: BotCardProps) {
  const { label, about, secrets } = SERVICES[service];
  const id = useId();
  const [view, setView] = useState<'bot' | 'form' | 'disconnect'>('bot');
  const [typed, setTyped] = useState<BotSecrets>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const cardRef = useRef<HTMLElement>(null);
  const leftView = useRef(false);

  // The button that had the focus is gone with its view. The first one is the switch, or Connect.
  useEffect(() => {
    if (view === 'bot' && leftView.current) cardRef.current?.querySelector('button')?.focus();
    leftView.current = view !== 'bot';
  }, [view]);

  const close = () => {
    setTyped({});
    setError('');
    setView('bot');
  };

  const run = async (request: () => Promise<void>) => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await request();
      close();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const sent: BotSecrets = Object.fromEntries(
    secrets.map(({ key }) => [key, (typed[key] ?? '').trim()]).filter(([, value]) => value),
  );
  const ready = bot.connected ? Object.keys(sent).length > 0 : secrets.every(({ key }) => sent[key]);

  return (
    <section
      ref={cardRef}
      aria-labelledby={`${id}-title`}
      className="space-y-4 rounded-xl border border-spotify-gray p-4"
    >
      <div className="flex items-start gap-3">
        <BrandIcon name={service} size={20} className="mt-0.5 shrink-0 text-spotify-silver" />
        <div className="min-w-0 flex-1 space-y-1">
          <h2 id={`${id}-title`} className="text-base font-semibold text-spotify-white">{label}</h2>
          <p role="status" className="flex items-center gap-1.5 text-sm text-spotify-silver">
            <Status bot={bot} />
          </p>
        </div>
        {bot.connected && view === 'bot' && (
          <button
            type="button"
            role="switch"
            aria-checked={bot.is_active}
            aria-label={`${label} bot`}
            aria-busy={busy}
            onClick={() => run(bot.is_active ? onDeactivate : () => onActivate({}))}
            className="-my-2 flex h-11 w-11 shrink-0 items-center justify-center rounded-lg"
          >
            <span
              className={`inline-flex h-6 w-11 items-center rounded-full transition-colors duration-150 ${
                bot.is_active ? 'bg-spotify-green' : 'bg-spotify-silver'
              }`}
            >
              <span
                className={`flex h-5 w-5 items-center justify-center rounded-full bg-white transition-transform duration-150 ${
                  bot.is_active ? 'translate-x-[22px]' : 'translate-x-0.5'
                }`}
              >
                {busy && <Loader2 size={12} className="animate-spin text-spotify-silver" aria-hidden />}
              </span>
            </span>
          </button>
        )}
      </div>

      <div className="space-y-1 text-sm text-spotify-silver">
        <p>{about}</p>
        {service === 'slack' && <p>Personal bots can&apos;t send approvals.</p>}
      </div>

      {bot.setup_urls && (
        <div className="space-y-3">
          <p className="text-sm text-spotify-silver">
            Paste these two addresses into your Slack app at api.slack.com/apps. One Slack app can serve only one
            connection.
          </p>
          <CopyField
            label="Event Subscriptions URL"
            value={bot.setup_urls.events}
            hint="In the Slack app: Event Subscriptions, Request URL."
          />
          <CopyField
            label="Interactivity URL"
            value={bot.setup_urls.interactivity}
            hint="In the Slack app: Interactivity & Shortcuts, Request URL."
          />
        </div>
      )}

      {bot.connected && bot.is_active && view === 'bot' && <PairOwner bot={bot} label={label} onNewCode={onNewCode} />}

      {view === 'form' && (
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (ready) void run(() => onActivate(sent));
          }}
        >
          {secrets.map((field, i) => (
            <div key={field.key} className="space-y-1.5">
              <Input
                id={`${id}-${field.key}`}
                label={field.label}
                type="password"
                autoComplete="new-password"
                autoFocus={i === 0}
                placeholder={field.placeholder}
                value={typed[field.key] ?? ''}
                onChange={(e) => setTyped((prev) => ({ ...prev, [field.key]: e.target.value }))}
                aria-describedby={`${id}-${field.key}-hint`}
              />
              <p id={`${id}-${field.key}-hint`} className="text-xs text-spotify-silver">
                {field.hint}
                {bot.connected && field.key === 'signing_secret'
                  && ' Leave it empty to keep the saved one. Another bot needs its own.'}
              </p>
            </div>
          ))}
          {error && <p role="alert" className="text-sm text-spotify-red">{error}</p>}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" className={TOUCH} disabled={!ready || busy}>
              {busy ? 'Connecting...' : bot.connected ? 'Save' : 'Connect'}
            </Button>
            <Button type="button" variant="secondary" className={TOUCH} disabled={busy} onClick={close}>
              Cancel
            </Button>
          </div>
        </form>
      )}

      {view === 'disconnect' && (
        <div className="space-y-3">
          <p className="text-sm text-spotify-white">
            Disconnect this bot? Its saved token is deleted.
            {service === 'slack' && ' If you connect it again, your Slack app needs new addresses.'}
          </p>
          {error && <p role="alert" className="text-sm text-spotify-red">{error}</p>}
          <div className="flex flex-wrap gap-2">
            <Button variant="danger" className={TOUCH} disabled={busy} onClick={() => run(onDisconnect)}>
              {busy ? 'Disconnecting...' : 'Yes, disconnect'}
            </Button>
            <Button variant="secondary" className={TOUCH} disabled={busy} autoFocus onClick={close}>Keep it</Button>
          </div>
        </div>
      )}

      {view === 'bot' && (
        <>
          {error && <p role="alert" className="text-sm text-spotify-red">{error}</p>}
          <div className="flex flex-wrap gap-2">
            {bot.connected ? (
              <>
                <Button variant="secondary" className={TOUCH} disabled={busy} onClick={() => { setError(''); setView('form'); }}>
                  Replace token
                </Button>
                <Button variant="secondary" className={TOUCH} disabled={busy} onClick={() => { setError(''); setView('disconnect'); }}>
                  Disconnect
                </Button>
              </>
            ) : (
              <Button className={TOUCH} onClick={() => setView('form')}>Connect</Button>
            )}
          </div>
        </>
      )}
    </section>
  );
}
