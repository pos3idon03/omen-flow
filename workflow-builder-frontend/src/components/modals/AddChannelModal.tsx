import { useState, useEffect } from 'react';
import Modal from '../shared/Modal';
import Input from '../shared/Input';
import Select from '../shared/Select';
import Button from '../shared/Button';
import { useChannelStore } from '../../stores/channelStore';
import { useLLMStore } from '../../stores/llmStore';
import { useToolStore } from '../../stores/toolStore';
import { useUIStore } from '../../stores/uiStore';
import type { TriggerChannel, ChannelType } from '../../types/channel';

interface AddChannelModalProps {
  open: boolean;
  onClose: () => void;
  existingChannel?: TriggerChannel | null;
}

const CHANNEL_TYPE_OPTIONS = [
  { value: 'telegram', label: 'Telegram Bot' },
  { value: 'gmail', label: 'Gmail' },
  { value: 'outlook', label: 'Outlook' },
  { value: 'whatsapp', label: 'WhatsApp Business' },
  { value: 'google_calendar', label: 'Google Calendar' },
];

export default function AddChannelModal({
  open,
  onClose,
  existingChannel,
}: AddChannelModalProps) {
  const createChannel = useChannelStore((s) => s.createChannel);
  const updateChannel = useChannelStore((s) => s.updateChannel);
  const llmConfigs = useLLMStore((s) => s.configs);
  const fetchLLMConfigs = useLLMStore((s) => s.fetchConfigs);
  const tools = useToolStore((s) => s.tools);
  const fetchTools = useToolStore((s) => s.fetchTools);
  const addToast = useUIStore((s) => s.addToast);

  const [channelType, setChannelType] = useState<ChannelType>('telegram');
  const [name, setName] = useState('');
  const [botToken, setBotToken] = useState('');
  const [toolId, setToolId] = useState('');
  const [llmConfigId, setLlmConfigId] = useState('');
  const [saving, setSaving] = useState(false);

  const isEdit = !!existingChannel;

  useEffect(() => {
    if (!open) return;
    fetchLLMConfigs();
    fetchTools();

    if (existingChannel) {
      setChannelType(existingChannel.channel_type);
      setName(existingChannel.name);
      setBotToken(String(existingChannel.config.bot_token || ''));
      setToolId(String(existingChannel.config.tool_id || ''));
      setLlmConfigId(existingChannel.llm_config_id || '');
    } else {
      setChannelType('telegram');
      setName('');
      setBotToken('');
      setToolId('');
      setLlmConfigId('');
    }
  }, [open, existingChannel, fetchLLMConfigs, fetchTools]);

  const handleSave = async () => {
    if (!name.trim()) return;
    setSaving(true);
    try {
      const config: Record<string, unknown> = {};
      if (channelType === 'telegram') {
        config.bot_token = botToken;
      } else {
        if (toolId) config.tool_id = toolId;
      }

      if (isEdit && existingChannel) {
        await updateChannel(existingChannel.id, {
          name: name.trim(),
          config,
          llm_config_id: llmConfigId || null,
        });
        addToast('Channel updated', 'success');
      } else {
        await createChannel({
          channel_type: channelType,
          name: name.trim(),
          config,
          llm_config_id: llmConfigId || null,
        });
        addToast('Channel created', 'success');
      }
      onClose();
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setSaving(false);
    }
  };

  const SOURCE_TOOL_MAP: Record<string, string> = {
    gmail: 'nango_gmail_toolkit',
    outlook: 'nango_outlook_toolkit',
    whatsapp: 'nango_whatsapp_toolkit',
    google_calendar: 'nango_google_calendar_toolkit',
  };

  const oauthTools = tools.filter((t) => {
    const expected = SOURCE_TOOL_MAP[channelType];
    return expected ? t.source_tool === expected : false;
  });

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={isEdit ? 'Edit Channel' : 'Add Channel'}
    >
      <div className="space-y-4">
        {!isEdit && (
          <Select
            label="Channel Type"
            value={channelType}
            onChange={(e) => setChannelType(e.target.value as ChannelType)}
            options={CHANNEL_TYPE_OPTIONS}
          />
        )}

        {isEdit && (
          <div>
            <p className="text-xs text-spotify-lightgray uppercase tracking-wider mb-1">Type</p>
            <span className="inline-flex items-center gap-2 text-sm text-spotify-white font-medium bg-spotify-gray px-3 py-1 rounded-full capitalize">
              {existingChannel?.channel_type}
            </span>
          </div>
        )}

        <Input
          label="Name"
          placeholder="e.g. Support Bot, Sales Email"
          value={name}
          onChange={(e) => setName(e.target.value)}
        />

        {channelType === 'telegram' && (
          <Input
            label="Bot Token (from @BotFather)"
            type="password"
            placeholder="123456:ABC-DEF1234ghIkl-zyx57W2v..."
            value={botToken}
            onChange={(e) => setBotToken(e.target.value)}
          />
        )}

        {SOURCE_TOOL_MAP[channelType] && (
          <Select
            label="OAuth Tool (credentials)"
            value={toolId}
            onChange={(e) => setToolId(e.target.value)}
            options={[
              { value: '', label: 'Select a tool...' },
              ...oauthTools.map((t) => ({ value: t.id, label: t.name })),
            ]}
          />
        )}

        <Select
          label="Routing Agent LLM"
          value={llmConfigId}
          onChange={(e) => setLlmConfigId(e.target.value)}
          options={[
            { value: '', label: 'Select LLM config...' },
            ...llmConfigs.map((c) => ({
              value: c.id,
              label: `${c.vendor_name}/${c.name} (${c.type})`,
            })),
          ]}
        />
        <p className="text-[10px] text-spotify-lightgray -mt-2 px-1">
          The LLM used by the routing agent to decide which workflow(s) to trigger.
        </p>
      </div>

      <div className="flex justify-end gap-3 pt-4 border-t border-spotify-gray mt-4">
        <Button variant="secondary" onClick={onClose}>
          Cancel
        </Button>
        <Button onClick={handleSave} disabled={!name.trim() || saving}>
          {saving ? 'Saving...' : isEdit ? 'Save Changes' : 'Add Channel'}
        </Button>
      </div>
    </Modal>
  );
}
