import { useEffect, useState } from 'react';
import Modal from '../shared/Modal';
import Select from '../shared/Select';
import Toggle from '../shared/Toggle';
import Input from '../shared/Input';
import Button from '../shared/Button';
import { X } from 'lucide-react';
import type { PIIGuardConfig, PIIStrategy, PIITypeKey } from '../../types/workflow';
import { HOLD_BACK_IMAGES_HELP } from '../../types/workflow';

const ALL_PII_TYPES: { key: PIITypeKey; label: string }[] = [
  { key: 'email', label: 'Email addresses' },
  { key: 'credit_card', label: 'Credit cards' },
  { key: 'phone', label: 'Phone numbers' },
  { key: 'ssn', label: 'SSN' },
  { key: 'ip', label: 'IP addresses' },
  { key: 'api_key', label: 'API keys' },
];

const STRATEGY_OPTIONS = [
  { value: 'redact', label: 'Redact (replace with [REDACTED])' },
  { value: 'mask', label: 'Mask (partially hide)' },
  { value: 'block', label: 'Block (reject message)' },
];

const DEFAULT_CONFIG: PIIGuardConfig = {
  enabled: true,
  strategy: 'redact',
  pii_types: ['email', 'credit_card', 'phone', 'ssn', 'ip', 'api_key'],
  apply_to_input: true,
  hold_back_images: false,
  apply_to_output: false,
  whitelisted_emails: [],
};

interface GuardrailsModalProps {
  open: boolean;
  onClose: () => void;
  onSave: (config: PIIGuardConfig) => Promise<void>;
  currentConfig: PIIGuardConfig | null;
}

export default function GuardrailsModal({
  open,
  onClose,
  onSave,
  currentConfig,
}: GuardrailsModalProps) {
  const [config, setConfig] = useState<PIIGuardConfig>(DEFAULT_CONFIG);
  const [emailInput, setEmailInput] = useState('');
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (open) {
      setConfig(currentConfig ?? DEFAULT_CONFIG);
      setEmailInput('');
    }
  }, [open, currentConfig]);

  const patch = (updates: Partial<PIIGuardConfig>) =>
    setConfig((prev) => ({ ...prev, ...updates }));

  const togglePiiType = (key: PIITypeKey) => {
    const types = config.pii_types.includes(key)
      ? config.pii_types.filter((t) => t !== key)
      : [...config.pii_types, key];
    patch({ pii_types: types });
  };

  const addWhitelistedEmail = () => {
    const email = emailInput.trim().toLowerCase();
    if (!email || !email.includes('@')) return;
    if (config.whitelisted_emails.includes(email)) return;
    patch({ whitelisted_emails: [...config.whitelisted_emails, email] });
    setEmailInput('');
  };

  const removeWhitelistedEmail = (email: string) => {
    patch({
      whitelisted_emails: config.whitelisted_emails.filter((e) => e !== email),
    });
  };

  const handleSave = async () => {
    setLoading(true);
    try {
      await onSave(config);
      onClose();
    } finally {
      setLoading(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title="PII Guardrails" wide>
      <div className="space-y-6">
        <Toggle
          checked={config.enabled}
          onChange={(v) => patch({ enabled: v })}
          label="Enable PII guardrails"
          description="Scan messages for personally identifiable information"
        />

        {config.enabled && (
          <>
            <div className="border-t border-spotify-gray pt-4">
              <Select
                label="Strategy"
                options={STRATEGY_OPTIONS}
                value={config.strategy}
                onChange={(e) =>
                  patch({ strategy: e.target.value as PIIStrategy })
                }
              />
            </div>

            <div className="border-t border-spotify-gray pt-4">
              <p className="text-sm text-spotify-silver font-medium mb-3">
                PII types to detect
              </p>
              <div className="grid grid-cols-2 gap-2">
                {ALL_PII_TYPES.map(({ key, label }) => (
                  <Toggle
                    key={key}
                    checked={config.pii_types.includes(key)}
                    onChange={() => togglePiiType(key)}
                    label={label}
                  />
                ))}
              </div>
            </div>

            <div className="border-t border-spotify-gray pt-4 space-y-2">
              <p className="text-sm text-spotify-silver font-medium mb-3">
                Scan direction
              </p>
              <Toggle
                checked={config.apply_to_input}
                onChange={(v) => patch({ apply_to_input: v })}
                label="Scan user input"
                description="Check messages sent to the LLM"
              />
              <Toggle
                checked={config.apply_to_input && !!config.hold_back_images}
                onChange={(v) => patch({ hold_back_images: v })}
                label="Hold back images"
                description={HOLD_BACK_IMAGES_HELP}
                disabled={!config.apply_to_input}
              />
              <Toggle
                checked={config.apply_to_output}
                onChange={(v) => patch({ apply_to_output: v })}
                label="Scan LLM output"
                description="Check messages returned by the LLM"
              />
            </div>

            <div className="border-t border-spotify-gray pt-4">
              <p className="text-sm text-spotify-silver font-medium mb-3">
                Whitelisted emails
              </p>
              <p className="text-xs text-spotify-silver mb-2">
                Emails that should not be flagged as PII
              </p>
              <div className="flex gap-2">
                <Input
                  placeholder="user@example.com"
                  value={emailInput}
                  onChange={(e) => setEmailInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      addWhitelistedEmail();
                    }
                  }}
                  className="flex-1"
                />
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={addWhitelistedEmail}
                  disabled={!emailInput.trim()}
                >
                  Add
                </Button>
              </div>
              {config.whitelisted_emails.length > 0 && (
                <div className="flex flex-wrap gap-2 mt-3">
                  {config.whitelisted_emails.map((email) => (
                    <span
                      key={email}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full
                        bg-spotify-gray text-spotify-white text-xs"
                    >
                      {email}
                      <button
                        onClick={() => removeWhitelistedEmail(email)}
                        className="text-spotify-silver hover:text-spotify-white transition-colors"
                      >
                        <X size={12} />
                      </button>
                    </span>
                  ))}
                </div>
              )}
            </div>
          </>
        )}

        <div className="flex justify-end gap-3 pt-2 border-t border-spotify-gray">
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={handleSave} disabled={loading}>
            {loading ? 'Saving...' : 'Save'}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
