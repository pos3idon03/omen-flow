import { useEffect } from 'react';
import Input from './Input';
import Select from './Select';
import type { NotificationChannel, SkillApprovalConfig } from '../../types/node';
import { useToolStore } from '../../stores/toolStore';
import { useRolesStore } from '../../stores/rolesStore';

interface ApprovalChannelConfigProps {
  value: Partial<SkillApprovalConfig>;
  onChange: (updates: Partial<SkillApprovalConfig>) => void;
}

export default function ApprovalChannelConfig({ value, onChange }: ApprovalChannelConfigProps) {
  const tools = useToolStore((s) => s.tools);
  const operationalRoles = useRolesStore((s) => s.operationalRoles);
  const fetchRoles = useRolesStore((s) => s.fetchOperationalRoles);

  useEffect(() => {
    if (operationalRoles.length === 0) fetchRoles();
  }, [operationalRoles.length, fetchRoles]);

  const channel = value.notification_channel || 'approvals_page';

  return (
    <div className="space-y-3">
      <Select
        label="Notification Channel"
        value={channel}
        onChange={(e) => onChange({ notification_channel: e.target.value as NotificationChannel })}
        options={[
          { value: 'approvals_page', label: 'Approvals Page (default)' },
          { value: 'slack', label: 'Slack' },
        ]}
      />
      {channel === 'approvals_page' && (
        <div className="space-y-3 pl-2 border-l-2 border-spotify-green/30">
          <Select
            label="Approver Operational Role"
            value={String(value.operational_role_id || '')}
            onChange={(e) => onChange({ operational_role_id: e.target.value || undefined })}
            options={[
              { value: '', label: 'Select an operational role...' },
              ...operationalRoles.map((r) => ({ value: r.id, label: r.name })),
            ]}
          />
        </div>
      )}
      {channel === 'slack' && (
        <div className="space-y-3 pl-2 border-l-2 border-spotify-green/30">
          <Select
            label="Slack Tool"
            value={String(value.slack_tool_id || '')}
            onChange={(e) => onChange({ slack_tool_id: e.target.value })}
            options={[
              { value: '', label: 'Select a Slack tool...' },
              ...tools
                .filter((t) => t.source_tool === 'nango_slack_toolkit')
                .map((t) => ({ value: t.id, label: t.name })),
            ]}
          />
          <Input
            label="Slack Channel ID"
            placeholder="e.g. C0123456789"
            value={String(value.slack_channel_id || '')}
            onChange={(e) => onChange({ slack_channel_id: e.target.value })}
          />
        </div>
      )}
    </div>
  );
}
