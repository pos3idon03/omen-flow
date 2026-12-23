import Modal from '../shared/Modal';
import Button from '../shared/Button';
import ApprovalChannelConfig from '../shared/ApprovalChannelConfig';
import type { SkillApprovalConfig } from '../../types/node';

interface SkillApprovalModalProps {
  open: boolean;
  onClose: () => void;
  toolName: string;
  value: SkillApprovalConfig;
  onChange: (updated: SkillApprovalConfig) => void;
}

const DEFAULT_CONFIG: SkillApprovalConfig = {
  enabled: false,
  notification_channel: 'approvals_page',
};

export default function SkillApprovalModal({
  open,
  onClose,
  toolName,
  value,
  onChange,
}: SkillApprovalModalProps) {
  const cfg = { ...DEFAULT_CONFIG, ...value };

  const update = (partial: Partial<SkillApprovalConfig>) => {
    onChange({ ...cfg, ...partial });
  };

  return (
    <Modal open={open} onClose={onClose} title={`Guard Config: ${toolName}`}>
      <div className="space-y-4">
        <label className="flex items-center gap-3 p-2 rounded-lg hover:bg-surface-sunken/60 cursor-pointer">
          <input
            type="checkbox"
            checked={cfg.enabled}
            onChange={(e) => update({ enabled: e.target.checked })}
            className="accent-accent"
          />
          <div>
            <span className="text-sm text-ink font-medium">
              Require approval
            </span>
            <p className="text-xs text-ink-muted mt-0.5">
              Every use of these tools waits for a reviewer. A few tools of this app that only read, such as web search, run without asking.
            </p>
          </div>
        </label>

        {cfg.enabled && (
          <div className="pt-2 border-t border-line">
            <p className="text-xs text-ink-muted mb-3">
              Approval Channel
            </p>
            <ApprovalChannelConfig
              value={cfg}
              onChange={(updates) => update(updates)}
            />
          </div>
        )}
      </div>

      <div className="flex justify-end gap-3 pt-4 border-t border-line mt-4">
        <Button variant="secondary" onClick={onClose}>Done</Button>
      </div>
    </Modal>
  );
}
