import { useEffect } from 'react';
import Input from './Input';
import Select from './Select';
import type { NotificationChannel, SkillApprovalConfig } from '../../types/node';
import { useChannelStore } from '../../stores/channelStore';
import { useRolesStore } from '../../stores/rolesStore';

interface ApprovalChannelConfigProps {
  value: Partial<SkillApprovalConfig>;
  onChange: (updates: Partial<SkillApprovalConfig>) => void;
  /** Whether the person in the chat may answer. */
  offersChat?: boolean;
}

export default function ApprovalChannelConfig({ value, onChange, offersChat }: ApprovalChannelConfigProps) {
  const channels = useChannelStore((s) => s.channels);
  const channelsLoading = useChannelStore((s) => s.loading);
  const channelsError = useChannelStore((s) => s.error);
  const fetchChannels = useChannelStore((s) => s.fetchChannels);
  const operationalRoles = useRolesStore((s) => s.operationalRoles);
  const fetchRoles = useRolesStore((s) => s.fetchOperationalRoles);

  useEffect(() => {
    if (operationalRoles.length === 0) fetchRoles().catch(() => {});
  }, [operationalRoles.length, fetchRoles]);

  useEffect(() => {
    fetchChannels();
  }, [fetchChannels]);

  const channel = value.notification_channel || 'approvals_page';
  const bots = channels.filter((c) => c.channel_type === 'slack' && c.is_shared && c.is_active);
  const chosen = value.slack_bot_id || '';
  const chosenIsGone = !!chosen && !bots.some((b) => b.id === chosen);

  const botField = () => {
    if (bots.length === 0 && !chosen) {
      if (channelsLoading) {
        return <p role="status" className="text-sm text-ink-muted">Loading Slack bots...</p>;
      }
      if (channelsError) {
        return (
          <p role="alert" className="text-sm text-danger">
            The Slack bots could not be loaded: {channelsError}
          </p>
        );
      }
      return (
        <p className="text-sm text-ink-muted">Add a shared Slack bot under Channels first.</p>
      );
    }
    return (
      <Select
        label="Slack Bot"
        value={chosen}
        onChange={(e) => onChange({ slack_bot_id: e.target.value || undefined })}
        options={[
          { value: '', label: 'Select a Slack bot...' },
          ...bots.map((b) => ({ value: b.id, label: b.name })),
          ...(chosenIsGone
            ? [{
                value: chosen,
                label: `${channels.find((c) => c.id === chosen)?.name ?? 'Unknown bot'} (not available)`,
              }]
            : []),
        ]}
      />
    );
  };

  return (
    <div className="space-y-3">
      <Select
        label="Notification Channel"
        value={channel}
        onChange={(e) => {
          const next = e.target.value as NotificationChannel;
          // A bot that is left behind would be checked on every save.
          onChange(
            next === 'slack'
              ? { notification_channel: next }
              : {
                  notification_channel: next, slack_bot_id: undefined, slack_channel_id: undefined,
                  ...(next === 'chat' ? { operational_role_id: undefined } : {}),
                },
          );
        }}
        options={[
          ...(offersChat ? [{ value: 'chat', label: 'The person in the chat (default)' }] : []),
          { value: 'approvals_page', label: offersChat ? 'Approvals Page' : 'Approvals Page (default)' },
          { value: 'slack', label: 'Slack' },
        ]}
      />
      {channel !== 'chat' && <div className="space-y-3 pl-2 border-l-2 border-accent/40">
        {channel === 'slack' && (
          <>
            <p className="text-sm text-ink-muted">Anyone in this Slack channel can approve.</p>
            {botField()}
            <Input
              label="Slack Channel ID"
              placeholder="e.g. C0123456789"
              value={String(value.slack_channel_id || '')}
              onChange={(e) => onChange({ slack_channel_id: e.target.value })}
            />
          </>
        )}
        <Select
          label="Approver Operational Role"
          value={String(value.operational_role_id || '')}
          onChange={(e) => onChange({ operational_role_id: e.target.value || undefined })}
          options={[
            { value: '', label: 'Select an operational role...' },
            ...operationalRoles.map((r) => ({ value: r.id, label: r.name })),
          ]}
        />
        {channel === 'slack' && (
          <p className="text-xs text-ink-muted">They can also approve in the app.</p>
        )}
      </div>}
    </div>
  );
}
