import { useState, useEffect, useCallback } from 'react';
import Modal from '../shared/Modal';
import Input from '../shared/Input';
import Select from '../shared/Select';
import Button from '../shared/Button';
import SlackSetup from '../channels/SlackSetup';
import { useChannelStore } from '../../stores/channelStore';
import { isChatType } from '../../types/llm';
import { useLLMStore } from '../../stores/llmStore';
import { useUIStore } from '../../stores/uiStore';
import type { TriggerChannel, ChannelType } from '../../types/channel';

interface AddChannelModalProps {
  open: boolean;
  onClose: () => void;
  existingChannel?: TriggerChannel | null;
}

const CHANNEL_TYPES: { value: ChannelType; label: string }[] = [
  { value: 'telegram', label: 'Telegram' },
  { value: 'slack', label: 'Slack' },
];

interface SecretField {
  key: string;
  label: string;
  placeholder: string;
  hint: string;
}

const SECRETS: Record<ChannelType, SecretField[]> = {
  telegram: [
    {
      key: 'bot_token',
      label: 'Bot token',
      placeholder: '123456:ABC-DEF1234ghIkl-zyx57W2v...',
      hint: 'In Telegram, ask @BotFather for a new bot. It answers with the token.',
    },
  ],
  slack: [
    {
      key: 'bot_token',
      label: 'Bot token',
      placeholder: 'xoxb-...',
      hint: 'In your Slack app: OAuth & Permissions, Bot User OAuth Token.',
    },
    {
      key: 'signing_secret',
      label: 'Signing secret',
      placeholder: 'Enter the signing secret',
      hint: 'In your Slack app: Basic Information, App Credentials.',
    },
  ],
};

export default function AddChannelModal({
  open,
  onClose,
  existingChannel,
}: AddChannelModalProps) {
  const createChannel = useChannelStore((s) => s.createChannel);
  const updateChannel = useChannelStore((s) => s.updateChannel);
  const activateChannel = useChannelStore((s) => s.activateChannel);
  const llmConfigs = useLLMStore((s) => s.configs);
  const fetchLLMConfigs = useLLMStore((s) => s.fetchConfigs);
  const addToast = useUIStore((s) => s.addToast);

  const [channelType, setChannelType] = useState<ChannelType>('telegram');
  const [name, setName] = useState('');
  const [secrets, setSecrets] = useState<Record<string, string>>({});
  const [llmConfigId, setLlmConfigId] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  // Created here but refused by the service: the next try uses the same channel.
  const [createdId, setCreatedId] = useState<string | null>(null);
  const [connected, setConnected] = useState<TriggerChannel | null>(null);

  const isEdit = !!existingChannel;

  useEffect(() => {
    if (!open) return;
    fetchLLMConfigs();
    setChannelType(existingChannel?.channel_type ?? 'telegram');
    setName(existingChannel?.name ?? '');
    setLlmConfigId(existingChannel?.llm_config_id ?? '');
    setSecrets({});
    setError('');
    setCreatedId(null);
    setConnected(null);
  }, [open, existingChannel, fetchLLMConfigs]);

  // The page keeps this component: what was typed must not stay in it.
  const close = useCallback(() => {
    setSecrets({});
    onClose();
  }, [onClose]);

  const fields = SECRETS[channelType];
  const typed = Object.fromEntries(
    fields.map((f) => [f.key, (secrets[f.key] ?? '').trim()]).filter(([, value]) => value),
  );
  const ready = !!name.trim() && (isEdit || fields.every((f) => typed[f.key]));

  const changes = () => ({
    name: name.trim(),
    ...(Object.keys(typed).length > 0 ? { config: typed } : {}),
    ...(llmConfigId ? { llm_config_id: llmConfigId } : {}),
  });

  const connect = async () => {
    let id = createdId;
    if (id) {
      await updateChannel(id, changes());
    } else {
      const created = await createChannel({
        channel_type: channelType,
        name: name.trim(),
        config: typed,
        llm_config_id: llmConfigId || null,
      });
      id = created.id;
      setCreatedId(id);
    }
    const channel = await activateChannel(id);
    setSecrets({});
    addToast(`${name.trim()} is connected`, 'success');
    if (channel?.channel_type === 'slack') setConnected(channel);
    else close();
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!ready || saving) return;
    setSaving(true);
    setError('');
    try {
      if (existingChannel) {
        await updateChannel(existingChannel.id, changes());
        addToast('Channel updated', 'success');
        close();
      } else {
        await connect();
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  if (connected) {
    return (
      <Modal open={open} onClose={close} title={connected.name}>
        <SlackSetup channel={connected} />
        <div className="flex justify-end pt-4 border-t border-line mt-4">
          <Button onClick={close}>Done</Button>
        </div>
      </Modal>
    );
  }

  const submitLabel = isEdit ? 'Save Changes' : createdId ? 'Try again' : 'Add Channel';

  return (
    <Modal
      open={open}
      onClose={close}
      title={isEdit ? 'Edit Channel' : 'Add Channel'}
      hasUnsavedInput={name !== (existingChannel?.name ?? '') || Object.keys(typed).length > 0}
    >
      <form onSubmit={handleSubmit}>
        <div className="space-y-4">
          {isEdit ? (
            <div>
              <p className="text-xs text-ink-subtle mb-1">Type</p>
              <span className="inline-flex items-center gap-2 text-sm text-ink font-medium bg-surface-sunken px-3 py-1 rounded-full capitalize">
                {existingChannel?.channel_type}
              </span>
            </div>
          ) : (
            <Select
              label="Channel Type"
              value={channelType}
              disabled={!!createdId}
              onChange={(e) => {
                setChannelType(e.target.value as ChannelType);
                setSecrets({});
              }}
              options={CHANNEL_TYPES}
            />
          )}

          <p className="text-sm text-ink-muted">
            A shared bot answers everybody who can write to it, and runs workflows for them.
          </p>

          {existingChannel?.channel_type === 'slack' && <SlackSetup channel={existingChannel} />}

          <Input
            label="Name"
            placeholder="e.g. Support Bot"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />

          {fields.map((field) => (
            <div key={field.key} className="space-y-1.5">
              <Input
                label={field.label}
                type="password"
                autoComplete="new-password"
                placeholder={
                  existingChannel?.config[`${field.key}_set`]
                    ? 'Saved. Leave blank to keep it.'
                    : field.placeholder
                }
                value={secrets[field.key] ?? ''}
                onChange={(e) => setSecrets((prev) => ({ ...prev, [field.key]: e.target.value }))}
              />
              <p className="text-xs text-ink-muted">{field.hint}</p>
            </div>
          ))}

          <div className="space-y-1.5">
            <Select
              label="Routing Agent LLM"
              value={llmConfigId}
              onChange={(e) => setLlmConfigId(e.target.value)}
              options={[
                // The server keeps a stored model when none is sent, so it cannot be cleared.
                ...(existingChannel?.llm_config_id ? [] : [{ value: '', label: 'Select LLM config...' }]),
                // A stored model that cannot chat stays in sight until it is replaced.
                ...llmConfigs.filter((c) => isChatType(c.type) || c.id === llmConfigId).map((c) => ({
                  value: c.id,
                  label: `${c.vendor_name}/${c.name} (${c.type})`,
                })),
              ]}
            />
            <p className="text-xs text-ink-muted">
              The LLM used by the routing agent to decide which workflow(s) to trigger.
            </p>
          </div>

          {error && (
            <div role="alert" className="rounded-lg border border-danger/40 bg-danger-soft p-3 text-sm text-danger">
              <p>{error}</p>
              {createdId && (
                <p className="mt-1">The channel is saved but not connected. Correct the details and try again.</p>
              )}
            </div>
          )}
        </div>

        <div className="flex justify-end gap-3 pt-4 border-t border-line mt-4">
          <Button type="button" variant="secondary" onClick={close}>
            Cancel
          </Button>
          <Button type="submit" disabled={!ready || saving}>
            {saving ? (isEdit ? 'Saving...' : 'Connecting...') : submitLabel}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
