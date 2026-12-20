import { useEffect, useMemo, useState } from 'react';
import { useCanBuild } from '../hooks/useRole';
import { useLLMStore } from '../stores/llmStore';
import { useLLMVendorsStore } from '../stores/llmVendorsStore';
import { useUIStore } from '../stores/uiStore';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import SearchInput from '../components/shared/SearchInput';
import SortableHeader from '../components/shared/SortableHeader';
import Modal from '../components/shared/Modal';
import Input from '../components/shared/Input';
import Select from '../components/shared/Select';
import { Plus, Zap, Loader2, Edit2, Trash2 } from 'lucide-react';
import TextArea from '../components/shared/TextArea';
import BrandIcon from '../components/shared/BrandIcon';
import { useTableSort } from '../hooks/useTableSort';
import {
  LLM_STATUS_OPTIONS,
  LLM_TYPE_OPTIONS,
  type CreateLLMConfigRequest,
  type LLMConfigResponse,
} from '../types/llm';
import type { LLMVendorResponse } from '../types/llmVendors';
import { isLost, LOST_REQUEST } from '../utils/failedRequest';
import { keyFits, keyOptions } from '../utils/savedKey';

/** Its configs answer decisions at the System One API (Settings → Decision Models). */
const TYPESAFE = 'typesafe';

export default function LLMConfigsPage() {
  const canBuild = useCanBuild();
  const configs = useLLMStore((s) => s.configs);
  const loading = useLLMStore((s) => s.loading);
  const fetchConfigs = useLLMStore((s) => s.fetchConfigs);
  const createConfig = useLLMStore((s) => s.createConfig);
  const updateConfig = useLLMStore((s) => s.updateConfig);
  const deleteConfig = useLLMStore((s) => s.deleteConfig);
  const testConnection = useLLMStore((s) => s.testConnection);
  const vendorCatalog = useLLMVendorsStore((s) => s.vendors);
  const fetchVendors = useLLMVendorsStore((s) => s.fetchVendors);
  const vendorCatalogError = useLLMVendorsStore((s) => s.error);
  const addToast = useUIStore((s) => s.addToast);

  const [search, setSearch] = useState('');
  const [modalOpen, setModalOpen] = useState(false);
  const [editingConfig, setEditingConfig] = useState<LLMConfigResponse | null>(null);
  const [testing, setTesting] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [confirmDeleteConfig, setConfirmDeleteConfig] = useState<LLMConfigResponse | null>(null);

  const filteredConfigs = useMemo(() => {
    const q = search.toLowerCase().trim();
    if (!q) return configs;
    return configs.filter((c) =>
      c.vendor_name.toLowerCase().includes(q) ||
      c.name.toLowerCase().includes(q) ||
      c.type.toLowerCase().includes(q) ||
      c.status.toLowerCase().includes(q) ||
      (c.notes && c.notes.toLowerCase().includes(q))
    );
  }, [configs, search]);

  const { sortedItems, sortKey, sortDirection, onSort } = useTableSort<LLMConfigResponse>({
    items: filteredConfigs,
    defaultSortKey: 'vendor_name',
    defaultDirection: 'asc',
  });

  const [vendorName, setVendorName] = useState('');
  const [modelName, setModelName] = useState('');
  const [type, setType] = useState('read_only');
  const [status, setStatus] = useState('production');
  const [maxTokens, setMaxTokens] = useState(4096);
  const [temperature, setTemperature] = useState(0);
  const [apiKey, setApiKey] = useState('');
  const [baseUrl, setBaseUrl] = useState('');
  const [notes, setNotes] = useState('');
  const [saving, setSaving] = useState(false);
  const [chosenSourceId, setChosenSourceId] = useState('');
  const [removeKey, setRemoveKey] = useState(false);
  const [saveError, setSaveError] = useState('');

  const keySources = keyOptions(configs.filter((c) => c.id !== editingConfig?.id), vendorName, baseUrl);
  // A source that was chosen for another vendor or address does not count any more.
  const copyFromConfigId = keySources.some((s) => s.value === chosenSourceId) ? chosenSourceId : '';
  const hasSavedKey = !!editingConfig?.has_api_key;
  const needsKey = hasSavedKey && !keyFits(editingConfig, vendorName, baseUrl)
    && !copyFromConfigId && !removeKey && !apiKey.trim();

  useEffect(() => {
    fetchConfigs();
    fetchVendors();
  }, [fetchConfigs, fetchVendors]);

  const resetKeyChoice = () => {
    setChosenSourceId('');
    setRemoveKey(false);
    setSaveError('');
  };

  const openCreate = () => {
    setEditingConfig(null);
    setVendorName('');
    setModelName('');
    setType('read_only');
    setStatus('production');
    setMaxTokens(4096);
    setTemperature(0);
    setApiKey('');
    setBaseUrl('');
    setNotes('');
    resetKeyChoice();
    setModalOpen(true);
  };

  const openEdit = (c: LLMConfigResponse) => {
    setEditingConfig(c);
    setVendorName(c.vendor_name);
    setModelName(c.name);
    setType(c.type);
    setStatus(c.status);
    setMaxTokens(c.max_tokens);
    setTemperature(c.temperature);
    setApiKey('');
    setBaseUrl(c.base_url || '');
    setNotes(c.notes || '');
    resetKeyChoice();
    setModalOpen(true);
  };

  const handleSave = async () => {
    setSaving(true);
    setSaveError('');
    try {
      // Without a word about the key, the server keeps the saved one. An empty one removes it.
      const credentialPayload = copyFromConfigId
        ? { copy_credentials_from_config_id: copyFromConfigId }
        : removeKey ? { api_key: '' } : apiKey.trim() ? { api_key: apiKey.trim() } : {};

      if (editingConfig) {
        await updateConfig(editingConfig.id, {
          vendor_name: vendorName, name: modelName,
          type: type as CreateLLMConfigRequest['type'],
          status: status as CreateLLMConfigRequest['status'],
          max_tokens: maxTokens, temperature,
          ...credentialPayload,
          base_url: baseUrl || null,
          notes: notes.trim() || null,
        });
        addToast('LLM config updated', 'success');
      } else {
        await createConfig({
          vendor_name: vendorName, name: modelName,
          type: type as CreateLLMConfigRequest['type'],
          status: status as CreateLLMConfigRequest['status'],
          max_tokens: maxTokens, temperature,
          ...credentialPayload,
          base_url: baseUrl || null,
          notes: notes.trim() || null,
        });
        addToast('LLM config created', 'success');
      }
      setModalOpen(false);
    } catch (err) {
      setSaveError(isLost(err) ? LOST_REQUEST : (err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  useEffect(() => {
    if (!modalOpen) {
      return;
    }

    if (editingConfig) {
      setVendorName(editingConfig.vendor_name);
      setModelName(editingConfig.name);
      return;
    }

    const availableVendors = getVendorNames(vendorCatalog);
    const nextVendor = availableVendors[0] ?? '';
    const nextModel = getModelNames(vendorCatalog, nextVendor)[0] ?? '';
    setVendorName(nextVendor);
    setModelName(nextModel);
  }, [modalOpen, editingConfig, vendorCatalog]);

  useEffect(() => {
    if (!modalOpen || !vendorName) {
      return;
    }

    const fallbackModel = editingConfig?.vendor_name === vendorName
      ? editingConfig.name
      : undefined;
    const availableModels = getModelNames(vendorCatalog, vendorName, fallbackModel);
    if (!availableModels.includes(modelName)) {
      setModelName(availableModels[0] ?? '');
    }
  }, [modalOpen, vendorName, modelName, vendorCatalog, editingConfig]);

  const vendorOptions = getVendorNames(
    vendorCatalog,
    editingConfig?.vendor_name,
  ).map((vendor) => ({ value: vendor, label: vendor }));
  const modelOptions = getModelNames(
    vendorCatalog,
    vendorName,
    editingConfig?.vendor_name === vendorName ? editingConfig?.name : undefined,
  ).map((model) => ({ value: model, label: model }));
  const hasVendorCatalog = vendorOptions.length > 0;

  const handleTest = async (id: string) => {
    setTesting(id);
    try {
      const result = await testConnection(id);
      addToast(`${result.status}: ${result.message} (${result.latency_ms}ms)`,
        result.status === 'ok' ? 'success' : 'error');
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setTesting(null);
    }
  };

  const handleDelete = async () => {
    if (!confirmDeleteConfig) return;
    setDeletingId(confirmDeleteConfig.id);
    try {
      await deleteConfig(confirmDeleteConfig.id);
      addToast('LLM config deleted', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setDeletingId(null);
      setConfirmDeleteConfig(null);
    }
  };

  return (
    <>
      <TopBar title="LLM Configurations">
        {canBuild && <Button onClick={openCreate}><Plus size={16} /> New Config</Button>}
      </TopBar>

      <div className="flex-1 overflow-y-auto p-4 md:p-6">
        <div className="mb-4">
          <SearchInput value={search} onChange={setSearch} placeholder="Search configs..." />
        </div>

        {loading && configs.length === 0 && (
          <div className="flex items-center justify-center h-64">
            <Loader2 className="animate-spin text-spotify-green" size={32} />
          </div>
        )}

        <div className="overflow-x-auto">
          <table className="table-cards w-full text-sm text-left">
            <thead>
              <tr className="border-b border-spotify-gray text-spotify-lightgray text-xs uppercase tracking-wider">
                <SortableHeader label="Vendor" sortKey="vendor_name" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                <SortableHeader label="Model" sortKey="name" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                <SortableHeader label="Type" sortKey="type" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                <SortableHeader label="Status" sortKey="status" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                <SortableHeader label="Temp" sortKey="temperature" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                <SortableHeader label="Max Tokens" sortKey="max_tokens" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                <th className="py-3 px-4">API Key</th>
                <th className="py-3 px-4">Base URL</th>
                <th className="py-3 px-4">Notes</th>
                {canBuild && <th className="py-3 px-4">Actions</th>}
              </tr>
            </thead>
            <tbody>
              {sortedItems.map((c) => (
                <tr key={c.id} className="border-b border-spotify-gray/50 hover:bg-spotify-gray/30 transition-colors">
                  <td className="py-3 px-4 text-spotify-white font-medium">
                    <span className="flex items-center gap-2">
                      <BrandIcon vendor={c.vendor_name} size={16} className="shrink-0 opacity-80" />
                      {c.vendor_name}
                    </span>
                  </td>
                  <td className="py-3 px-4 text-spotify-silver">{c.name}</td>
                  <td className="py-3 px-4">
                    <span className="px-2 py-0.5 rounded-full text-xs bg-spotify-gray text-spotify-silver">{c.type}</span>
                  </td>
                  <td className="py-3 px-4">
                    <span className={`px-2 py-0.5 rounded-full text-xs ${c.status === 'production' ? 'bg-spotify-green/20 text-spotify-green' : 'bg-spotify-gray text-spotify-silver'}`}>
                      {c.status}
                    </span>
                  </td>
                  <td className="py-3 px-4 text-spotify-silver">{c.temperature}</td>
                  <td className="py-3 px-4 text-spotify-silver">{c.max_tokens}</td>
                  <td className="py-3 px-4">
                    <span className={`text-xs ${c.has_api_key ? 'text-spotify-green' : 'text-spotify-lightgray'}`}>
                      {c.has_api_key ? 'Set' : 'Default'}
                    </span>
                  </td>
                  <td className="py-3 px-4 text-spotify-silver text-xs truncate max-w-[200px]" title={c.base_url || ''}>
                    {c.base_url || '—'}
                  </td>
                  <td className="py-3 px-4 text-spotify-silver text-xs truncate max-w-[220px]" title={c.notes || ''}>
                    {c.notes?.trim() ? c.notes : '—'}
                  </td>
                  {canBuild && (
                    <td className="py-3 px-4">
                      <div className="flex gap-2">
                        <Button size="sm" variant="ghost" aria-label={`Edit ${c.vendor_name} / ${c.name}`} onClick={() => openEdit(c)}>
                          <Edit2 size={12} />
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => handleTest(c.id)}
                          disabled={testing === c.id}
                        >
                          {testing === c.id ? <Loader2 size={12} className="animate-spin" /> : <Zap size={12} />}
                          Test
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          aria-label={`Delete ${c.vendor_name} / ${c.name}`}
                          onClick={() => setConfirmDeleteConfig(c)}
                          disabled={deletingId === c.id}
                        >
                          {deletingId === c.id
                            ? <Loader2 size={12} className="animate-spin" />
                            : <Trash2 size={12} className="text-red-400" />}
                        </Button>
                      </div>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {!loading && configs.length === 0 && (
          <div className="flex flex-col items-center justify-center h-64">
            <p className="text-spotify-silver mb-4">No LLM configurations yet.</p>
            {canBuild && <Button onClick={openCreate}><Plus size={16} /> Create Config</Button>}
          </div>
        )}
      </div>

      <Modal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title={editingConfig ? 'Edit LLM Config' : 'Create LLM Config'}
        hasUnsavedInput={
          !!apiKey || modelName !== (editingConfig?.name ?? '') || baseUrl !== (editingConfig?.base_url ?? '')
          || notes !== (editingConfig?.notes ?? '')
        }
      >
        <div className="space-y-4">
          {!hasVendorCatalog && (
            <div className="rounded-lg border border-spotify-gray bg-spotify-gray/30 p-4">
              <p className="text-sm text-spotify-silver">
                Add at least one entry in `LLM Vendors` before creating an LLM config.
              </p>
            </div>
          )}
          {vendorCatalogError && (
            <div className="rounded-lg border border-spotify-red/30 bg-spotify-red/10 p-4">
              <p className="text-sm text-spotify-red">{vendorCatalogError}</p>
            </div>
          )}
          <Select
            label="Vendor Name"
            value={vendorName}
            onChange={(e) => {
              setVendorName(e.target.value);
              if (e.target.value === TYPESAFE) setType('decision'); // it cannot chat
            }}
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
              value={type}
              onChange={(e) => setType(e.target.value)}
              options={LLM_TYPE_OPTIONS.map((o) => ({ value: o.value, label: o.label }))}
            />
            <Select
              label="Status"
              value={status}
              onChange={(e) => setStatus(e.target.value)}
              options={LLM_STATUS_OPTIONS.map((o) => ({ value: o.value, label: o.label }))}
            />
          </div>
          <TextArea
            label="Notes (optional)"
            placeholder="e.g. use for agents that need image input"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            maxLength={2000}
            rows={3}
          />
          <div className="grid grid-cols-2 gap-3">
            <Input label="Max Tokens" type="number" value={maxTokens} onChange={(e) => setMaxTokens(Number(e.target.value))} />
            <Input label="Temperature" type="number" step="0.1" min="0" max="2" value={temperature} onChange={(e) => setTemperature(Number(e.target.value))} />
          </div>
          {vendorName.toLowerCase() === TYPESAFE ? (
            <div className="space-y-1.5">
              <Input label="Base URL" placeholder="Empty for api.typesafe.ai" value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} />
              <p className="text-xs text-spotify-lightgray">
                Empty asks TypeSafe. Enter the address of another host of the System One API, such as Azure AI Foundry, to
                ask it there; it then needs its own API key. Choose this config in Settings → Decision Models.
              </p>
            </div>
          ) : (vendorName.toLowerCase() === 'ollama' || baseUrl || editingConfig?.base_url) && (
            <Input label="Base URL" placeholder="http://ollama:11434" value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} />
          )}
          {keySources.length > 0 && (
            <Select
              label="Copy credentials from existing config"
              value={copyFromConfigId}
              onChange={(e) => {
                setChosenSourceId(e.target.value);
                if (e.target.value) {
                  setApiKey('');
                  setRemoveKey(false);
                }
              }}
              options={[{ value: '', label: '-- Enter manually --' }, ...keySources]}
            />
          )}
          <div className="space-y-2">
            <Input
              id="llm-api-key"
              label={needsKey ? 'API Key' : 'API Key (optional)'}
              type="password"
              autoComplete="off"
              placeholder={
                copyFromConfigId ? 'Using credentials from selected config'
                  : needsKey ? 'Enter the API key again'
                    : hasSavedKey ? 'Leave empty to keep the saved key' : 'Leave empty to use default'
              }
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              disabled={!!copyFromConfigId || removeKey}
              aria-describedby="llm-key-reason llm-save-error"
            />
            {needsKey && (
              <p id="llm-key-reason" className="text-sm text-spotify-silver break-words">
                The saved key belongs to {editingConfig.vendor_name}
                {editingConfig.base_url ? ` at ${editingConfig.base_url}` : ''}, so it is not sent to another vendor or
                address. Enter the key for the new one, or remove the saved key.
              </p>
            )}
            {hasSavedKey && !copyFromConfigId && (
              <label className="flex items-center gap-2 text-sm text-spotify-silver cursor-pointer">
                <input
                  type="checkbox"
                  className="accent-spotify-green"
                  checked={removeKey}
                  onChange={(e) => {
                    setRemoveKey(e.target.checked);
                    if (e.target.checked) setApiKey('');
                  }}
                />
                Remove the saved key
              </label>
            )}
            {saveError && (
              <p id="llm-save-error" role="alert" className="text-sm text-spotify-red break-words">{saveError}</p>
            )}
          </div>
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" onClick={() => setModalOpen(false)}>Cancel</Button>
            <Button onClick={handleSave} disabled={!vendorName || !modelName || !hasVendorCatalog || saving || needsKey}>
              {saving ? 'Saving...' : editingConfig ? 'Update' : 'Create'}
            </Button>
          </div>
        </div>
      </Modal>

      <Modal open={!!confirmDeleteConfig} onClose={() => setConfirmDeleteConfig(null)} title="Delete LLM Config">
        <div className="space-y-4">
          <p className="text-sm text-spotify-silver">
            Are you sure you want to delete <span className="text-spotify-white font-medium">{confirmDeleteConfig?.vendor_name} / {confirmDeleteConfig?.name}</span>? This action cannot be undone.
          </p>
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" onClick={() => setConfirmDeleteConfig(null)}>Cancel</Button>
            <Button variant="danger" onClick={handleDelete} disabled={deletingId === confirmDeleteConfig?.id}>
              {deletingId === confirmDeleteConfig?.id ? 'Deleting...' : 'Delete'}
            </Button>
          </div>
        </div>
      </Modal>
    </>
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
