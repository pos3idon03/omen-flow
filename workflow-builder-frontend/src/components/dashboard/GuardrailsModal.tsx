import { useEffect, useId, useState } from 'react';
import Modal from '../shared/Modal';
import Select from '../shared/Select';
import Input from '../shared/Input';
import Button from '../shared/Button';
import { X } from 'lucide-react';
import type { PIIGuardConfig, PIIStrategy, PIITypeKey } from '../../types/workflow';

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

function Toggle({
  checked,
  onChange,
  label,
  description,
  disabled,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label: string;
  description?: string;
  disabled?: boolean;
}) {
  const id = useId();
  return (
    <label className={`flex items-center justify-between gap-3 group ${disabled ? 'cursor-not-allowed' : 'cursor-pointer'}`}>
      <div className="flex-1 min-w-0">
        <span id={`${id}-label`} className="text-sm text-spotify-white font-medium">{label}</span>
        {description && (
          <p id={`${id}-help`} className="text-xs text-spotify-silver mt-0.5">{description}</p>
        )}
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-labelledby={`${id}-label`}
        aria-describedby={description ? `${id}-help` : undefined}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={`relative inline-flex h-5 w-9 shrink-0 rounded-full transition-colors duration-200
          disabled:opacity-50 disabled:cursor-not-allowed
          ${checked ? 'bg-spotify-green' : 'bg-spotify-gray'}`}
      >
        <span
          className={`pointer-events-none inline-block h-4 w-4 rounded-full bg-white shadow
            transform transition-transform duration-200 mt-0.5
            ${checked ? 'translate-x-4 ml-0.5' : 'translate-x-0.5'}`}
        />
      </button>
    </label>
  );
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
                description="Images can't be checked for personal data. When on, they are not sent to the model, and scans are read only on this server, which can be less accurate."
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
