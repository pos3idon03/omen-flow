import { useEffect, useRef, useState } from 'react';
import { ExternalLink, Loader2 } from 'lucide-react';
import type { UserTriggerStatusItem } from '../../api/userTriggers';
import { isLost } from '../../utils/failedRequest';
import Button from '../shared/Button';
import CopyField from '../shared/CopyField';

interface PairOwnerProps {
  bot: UserTriggerStatusItem;
  label: string;
  /** Rejects with the server's sentence. */
  onNewCode: () => Promise<void>;
}

const timeOf = (iso: string) => new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });

/** What a screen reader hears when the state changes by itself. */
function changeOf(before: UserTriggerStatusItem, now: UserTriggerStatusItem, label: string): string | null {
  if (before.needs_pairing && !now.needs_pairing) return `Your ${label} bot is connected to you now. It answers nobody else.`;
  if (before.pairing_code && !now.pairing_code) return `The code for your ${label} bot does not work any more.`;
  return null;
}

/** How the owner shows a personal bot who they are: they send it a one-time code. */
export default function PairOwner({ bot, label, onNewCode }: PairOwnerProps) {
  const { needs_pairing: needsOwner, pairing_code: code, pairing_expires_at: until, pairing_url: url } = bot;
  const isTelegram = bot.service === 'telegram';
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [change, setChange] = useState('');
  const before = useRef(bot);
  const panelRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const said = changeOf(before.current, bot, label);
    before.current = bot;
    if (said === null) return;
    setChange(said);
    // The link or the field that had the focus is gone.
    if (document.activeElement === document.body) panelRef.current?.focus({ preventScroll: true });
  }, [bot, label]);

  const getCode = async () => {
    if (busy) return;
    setBusy(true);
    setError('');
    setChange('');
    try {
      await onNewCode();
    } catch (err) {
      setError(isLost(err) ? 'The server could not be reached. Please try again.' : (err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const ask = isTelegram
    ? `${url ? 'Or send' : 'Send'} this to your bot, in a private chat:`
    : `Send this to ${bot.bot_name ? `@${bot.bot_name}` : 'your bot'}, in a direct message:`;

  return (
    <div
      ref={panelRef}
      tabIndex={-1}
      className={`space-y-3 text-sm text-spotify-silver focus:outline-none ${
        needsOwner || code ? 'rounded-lg border border-spotify-gray bg-spotify-darkgray p-4' : ''
      }`}
    >
      {needsOwner ? (
        <div className="space-y-1">
          <h3 className="text-sm font-semibold text-spotify-white">Show your bot that you are its owner</h3>
          <p>
            It answers only its owner, so it answers nobody until you have sent it a code. This is so also if you
            connected it earlier.
          </p>
        </div>
      ) : (
        <p>
          {code
            ? `Send this code from your other ${label} account. Whoever sends it takes over the bot.`
            : `This bot answers only you: the ${label} account that sent the last code.`}
        </p>
      )}

      {code && (
        <>
          {url && (
            <a
              href={url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-full bg-spotify-green px-5 py-2
                text-sm font-semibold text-white transition-colors duration-150 hover:bg-spotify-green-light
                focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-spotify-green"
            >
              Open your bot in Telegram <ExternalLink size={14} aria-hidden />
              <span className="sr-only">(opens a new tab)</span>
            </a>
          )}
          <p>{ask}</p>
          <CopyField label="Message to send" value={`${isTelegram ? '/start' : 'connect'} ${code}`} />
          <p>
            The code works once{until && `, until ${timeOf(until)}`}. This page notices by itself when your bot has it.
          </p>
        </>
      )}

      {error && <p role="alert" className="text-spotify-red">{error}</p>}

      <div className="space-y-1">
        <Button
          variant={needsOwner && !code ? 'primary' : 'secondary'}
          className="min-h-[44px] md:min-h-[44px]"
          aria-busy={busy}
          onClick={getCode}
        >
          {busy && <Loader2 size={14} className="animate-spin" aria-hidden />}
          {needsOwner || code ? 'Get a new code' : `Use another ${label} account`}
        </Button>
        {!needsOwner && !code && <p className="text-xs">You get a new code. Whoever sends the new code next takes over the bot.</p>}
      </div>

      <p role="status" className="sr-only">{change}</p>
    </div>
  );
}
