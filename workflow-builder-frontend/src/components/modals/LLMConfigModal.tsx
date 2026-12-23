import { useState, useEffect } from 'react';
import Modal from '../shared/Modal';
import Input from '../shared/Input';
import Select from '../shared/Select';
import Button from '../shared/Button';
import { useLLMStore } from '../../stores/llmStore';
import { useLLMVendorsStore } from '../../stores/llmVendorsStore';
import type { LLMConfigResponse, LLMStatus, LLMType } from '../../types/llm';
import { LLM_STATUS_OPTIONS, LLM_TYPE_OPTIONS } from '../../types/llm';
import type { InlineLLMConfig } from '../../types/node';
import type { LLMVendorResponse } from '../../types/llmVendors';
import TextArea from '../shared/TextArea';
import { Zap } from 'lucide-react';
import { useCanBuild } from '../../hooks/useRole';
import { isLost, LOST_REQUEST } from '../../utils/failedRequest';
import { keyOptions } from '../../utils/savedKey';

const SYSTEM_DEFAULT = 'system-default';

interface LLMConfigModalProps {
  open: boolean;
  onClose: () => void;
  current?: InlineLLMConfig;
  /** Without a model: the system default is to be used. */
  onSelect: (config?: InlineLLMConfig) => void;
}

export default function LLMConfigModal({
  open,
  onClose,
  current,
  onSelect,
}: LLMConfigModalProps) {
  const canBuild = useCanBuild();
  const configs = useLLMStore((s) => s.configs);
  const fetchConfigs = useLLMStore((s) => s.fetchConfigs);
  const createConfig = useLLMStore((s) => s.createConfig);
  const vendorCatalog = useLLMVendorsStore((s) => s.vendors);
  const fetchVendors = useLLMVendorsStore((s) => s.fetchVendors);
  const vendorCatalogError = useLLMVendorsStore((s) => s.error);

  const [mode, setMode] = useState<'select' | 'create'>('select');
  const [selectedId, setSelectedId] = useState('');
  const [vendorName, setVendorName] = useState('');
  const [modelName, setModelName] = useState('');
  const [maxTokens, setMaxTokens] = useState(current?.max_tokens || 4096);
  const [temperature, setTemperature] = useState(current?.temperature || 0);
  const [apiKey, setApiKey] = useState('');
  const [baseUrl, setBaseUrl] = useState(current?.base_url || '');
  const [llmType, setLlmType] = useState<LLMType>('read_only');
  const [llmStatus, setLlmStatus] = useState<LLMStatus>('production');
  const [notes, setNotes] = useState('');
  const [chosenSourceId, setChosenSourceId] = useState('');
  const [loading, setLoading] = useState(false);
  const [saveError, setSaveError] = useState('');

  const keySources = keyOptions(configs, vendorName, baseUrl);
  // A source that was chosen for another vendor or address does not count any more.
  const copyFromConfigId = keySources.some((s) => s.value === chosenSourceId) ? chosenSourceId : '';

  useEffect(() => {
    if (open) {
      fetchConfigs();
      fetchVendors();
    }
  }, [open, fetchConfigs, fetchVendors]);

  useEffect(() => {
    if (!open) {
      return;
    }

    setSelectedId('');
    setMode('select');
    setMaxTokens(current?.max_tokens || 4096);
    setTemperature(current?.temperature || 0);
    setApiKey('');
    setBaseUrl(current?.base_url || '');
    setLlmType('read_only');
    setLlmStatus('production');
    setNotes('');
    setChosenSourceId('');
    setSaveError('');

    setVendorName(current?.llm?.vendor_name ?? '');
    setModelName(current?.llm?.name ?? '');
  }, [open, current]);

  // On its own, because the list can arrive after something was chosen.
  useEffect(() => {
    if (open) setVendorName((chosen) => chosen || (getVendorNames(vendorCatalog)[0] ?? ''));
  }, [open, current, vendorCatalog]);

  useEffect(() => {
    if (!open || !vendorName) {
      return;
    }

    const fallbackModel = current?.llm?.vendor_name === vendorName
      ? current.llm.name
      : undefined;
    const availableModels = getModelNames(vendorCatalog, vendorName, fallbackModel);
    if (!availableModels.includes(modelName)) {
      setModelName(availableModels[0] ?? '');
    }
  }, [open, vendorName, modelName, vendorCatalog, current]);

  const handleSelectExisting = () => {
    if (selectedId === SYSTEM_DEFAULT) {
      onSelect(undefined);
      onClose();
      return;
    }
    const cfg = configs.find((c) => c.id === selectedId);
    if (!cfg) return;
    onSelect({
      llm: { vendor_name: cfg.vendor_name, name: cfg.name },
      max_tokens: cfg.max_tokens,
      temperature: cfg.temperature,
      ...(cfg.base_url ? { base_url: cfg.base_url } : {}),
      config_id: cfg.id,
    });
    onClose();
  };

  const handleCreate = async () => {
    setLoading(true);
    setSaveError('');
    try {
      const credentialPayload = copyFromConfigId
        ? { copy_credentials_from_config_id: copyFromConfigId }
        : { api_key: apiKey.trim() || null };
      const created = await createConfig({
        vendor_name: vendorName,
        name: modelName,
        type: llmType,
        status: llmStatus,
        ...credentialPayload,
        base_url: baseUrl || null,
        notes: notes.trim() || null,
        max_tokens: maxTokens,
        temperature,
      });
      onSelect({
        llm: { vendor_name: created.vendor_name, name: created.name },
        max_tokens: created.max_tokens,
        temperature: created.temperature,
        ...(created.base_url ? { base_url: created.base_url } : {}),
        config_id: created.id,
      });
      onClose();
    } catch (err) {
      setSaveError(isLost(err) ? LOST_REQUEST : (err as Error).message);
    } finally {
      setLoading(false);
    }
  };

  const configToLabel = (c: LLMConfigResponse) => {
    const parts = [
      `${c.vendor_name}/${c.name}`,
      `[${c.type}]`,
      `[${c.status}]`,
    ];
    const n = c.notes?.trim();
    if (n) {
      const snip = n.length > 60 ? `${n.slice(0, 60)}…` : n;
      parts.push(snip);
    }
    parts.push(`temp:${c.temperature}, tokens:${c.max_tokens}`);
    return parts.join(' ');
  };
  const vendorOptions = getVendorNames(
    vendorCatalog,
    current?.llm?.vendor_name,
  ).map((vendor) => ({ value: vendor, label: vendor }));
  const modelOptions = getModelNames(
    vendorCatalog,
    vendorName,
    current?.llm?.vendor_name === vendorName ? current?.llm?.name : undefined,
  ).map((model) => ({ value: model, label: model }));
  const hasVendorCatalog = vendorOptions.length > 0;

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="LLM Configuration"
      hasUnsavedInput={mode === 'create' && (!!apiKey || !!notes.trim())}
    >
      <div className="flex gap-2 mb-4">
        <button
          type="button"
          onClick={() => setMode('select')}
          className={`px-3 py-1.5 rounded-md text-sm font-medium transition-colors
            ${mode === 'select' ? 'bg-accent-soft text-accent-ink' : 'text-ink-muted hover:bg-surface-sunken hover:text-ink'}`}
        >
          Select Existing
        </button>
        {canBuild && (
          <button
            type="button"
            onClick={() => {
              setMode('create');
              setLlmType('read_only');
              setLlmStatus('production');
              setNotes('');
            }}
            className={`px-3 py-1.5 rounded-md text-sm font-medium transition-colors
              ${mode === 'create' ? 'bg-accent-soft text-accent-ink' : 'text-ink-muted hover:bg-surface-sunken hover:text-ink'}`}
          >
            Create New
          </button>
        )}
      </div>

      {mode === 'select' ? (
        <div className="space-y-4">
          {configs.length === 0 && (
            <p className="text-sm text-ink-subtle">
              No LLM configs found.{canBuild ? ' Create one first.' : ''}
            </p>
          )}
          <Select
            label="LLM Configuration"
            value={selectedId}
            onChange={(e) => setSelectedId(e.target.value)}
            options={[
              { value: '', label: '-- Select --' },
              { value: SYSTEM_DEFAULT, label: 'System default model' },
              ...configs.map((c) => ({ value: c.id, label: configToLabel(c) })),
            ]}
          />
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" onClick={onClose}>Cancel</Button>
            <Button onClick={handleSelectExisting} disabled={!selectedId}>
              <Zap size={14} /> Use Config
            </Button>
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          {!hasVendorCatalog && (
            <div className="rounded-lg border border-line bg-surface-sunken/60 p-4">
              <p className="text-sm text-ink-muted">
                Add at least one entry in `LLM Vendors` before creating a new LLM config.
              </p>
            </div>
          )}
          {vendorCatalogError && (
            <div className="rounded-lg border border-danger/40 bg-danger-soft p-4">
              <p className="text-sm text-danger">{vendorCatalogError}</p>
            </div>
          )}
          <Select
            label="Vendor Name"
            value={vendorName}
            onChange={(e) => setVendorName(e.target.value)}
            options={hasVendorCatalog ? vendorOptions : [{ value: '', label: 'No vendors available' }]}
            disabled={!hasVendorCatalog}
          />
          <Select
            label="Model Name"
            value={modelName}
            onChange={(e) => setModelName(e.target.value)}
            options={modelOptions.length > 0 ? modelOptions : [{ value: '', label: 'No models available' }]}
            disabled={!vendorName || modelOptions.length === 0}
          />
          <div className="grid grid-cols-2 gap-3">
            <Select
              label="Type"
              value={llmType}
              onChange={(e) => setLlmType(e.target.value as LLMType)}
              options={LLM_TYPE_OPTIONS.map((o) => ({ value: o.value, label: o.label }))}
            />
            <Select
              label="Status"
              value={llmStatus}
              onChange={(e) => setLlmStatus(e.target.value as LLMStatus)}
              options={LLM_STATUS_OPTIONS.map((o) => ({ value: o.value, label: o.label }))}
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Input
              label="Max Tokens"
              type="number"
              value={maxTokens}
              onChange={(e) => setMaxTokens(Number(e.target.value))}
            />
            <Input
              label="Temperature"
              type="number"
              step="0.1"
              min="0"
              max="2"
              value={temperature}
              onChange={(e) => setTemperature(Number(e.target.value))}
            />
          </div>
          <TextArea
            label="Notes (optional)"
            placeholder="Shown in this list to tell configs apart"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            maxLength={2000}
            rows={2}
          />
          {(vendorName.toLowerCase() === 'ollama' || baseUrl) && (
            <Input
              label="Base URL (optional)"
              placeholder="http://ollama:11434"
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
            />
          )}
          {keySources.length > 0 && (
            <Select
              label="Copy credentials from existing config"
              value={copyFromConfigId}
              onChange={(e) => {
                setChosenSourceId(e.target.value);
                if (e.target.value) setApiKey('');
              }}
              options={[{ value: '', label: '-- Enter manually --' }, ...keySources]}
            />
          )}
          <Input
            label="API Key (optional)"
            type="password"
            autoComplete="off"
            placeholder={copyFromConfigId ? 'Using credentials from selected config' : 'Uses default if empty'}
            value={apiKey}
            onChange={(e) => setApiKey(e.target.value)}
            disabled={!!copyFromConfigId}
            aria-describedby="llm-create-error"
          />
          {saveError && (
            <p id="llm-create-error" role="alert" className="text-sm text-danger break-words">{saveError}</p>
          )}
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" onClick={onClose}>Cancel</Button>
            <Button onClick={handleCreate} disabled={!vendorName || !modelName || !hasVendorCatalog || loading}>
              {loading ? 'Creating...' : 'Create & Use'}
            </Button>
          </div>
        </div>
      )}
    </Modal>
  );
}

function getVendorNames(
  catalog: LLMVendorResponse[],
  fallbackVendor?: string,
): string[] {
  const vendorNames = new Set(catalog.map((entry) => entry.vendor_name));
  if (fallbackVendor) {
    vendorNames.add(fallbackVendor);
  }
  return Array.from(vendorNames).sort((a, b) => a.localeCompare(b));
}

function getModelNames(
  catalog: LLMVendorResponse[],
  vendorName: string,
  fallbackModel?: string,
): string[] {
  const modelNames = new Set(
    catalog
      .filter((entry) => entry.vendor_name === vendorName)
      .map((entry) => entry.model_name),
  );
  if (fallbackModel) {
    modelNames.add(fallbackModel);
  }
  return Array.from(modelNames).sort((a, b) => a.localeCompare(b));
}
