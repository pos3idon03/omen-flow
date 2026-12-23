import { CheckCircle } from 'lucide-react';
import type { TriggerChannel } from '../../types/channel';
import CopyField from '../shared/CopyField';

/** Who the Slack bot is, and the two URLs that its Slack app needs. */
export default function SlackSetup({ channel }: { channel: TriggerChannel }) {
  const { bot_name: bot, team_name: team } = channel.config;
  const who = bot && team ? `@${bot} in ${team}` : '';

  return (
    <div className="space-y-4">
      {who && channel.is_active && (
        <p className="flex items-center gap-2 text-sm font-medium text-ink">
          <CheckCircle size={16} className="shrink-0 text-success" />
          <span>Connected as {who}</span>
        </p>
      )}
      {who && !channel.is_active && (
        <p className="text-sm text-ink-muted">Switched off. It was connected as {who}.</p>
      )}
      {channel.setup_urls && (
        <>
          <p className="text-sm text-ink-muted">
            Paste these two addresses into your Slack app at api.slack.com/apps.
          </p>
          <p className="text-sm text-ink-muted">One Slack app can serve only one connection.</p>
          <CopyField
            label="Event Subscriptions URL"
            value={channel.setup_urls.events}
            hint="In the Slack app: Event Subscriptions, Request URL."
          />
          <CopyField
            label="Interactivity URL"
            value={channel.setup_urls.interactivity}
            hint="In the Slack app: Interactivity & Shortcuts, Request URL. The Approve and Reject buttons need it."
          />
        </>
      )}
    </div>
  );
}
