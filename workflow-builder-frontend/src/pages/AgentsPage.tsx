import { useCallback, useEffect, useMemo, useState } from 'react';
import { useCanBuild } from '../hooks/useRole';
import { useOnce } from '../hooks/useOnce';
import { Link, useNavigate } from 'react-router-dom';
import { useAgentStore } from '../stores/agentStore';
import { useLLMStore } from '../stores/llmStore';
import { modelOf } from '../utils/savedModel';
import type { InlineLLMConfig } from '../types/node';
import { useUIStore } from '../stores/uiStore';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import SearchInput from '../components/shared/SearchInput';
import SortableHeader from '../components/shared/SortableHeader';
import Modal from '../components/shared/Modal';
import Input from '../components/shared/Input';
import TextArea from '../components/shared/TextArea';
import VersionHistoryPanel from '../components/versioning/VersionHistoryPanel';
import SimilarAgents from '../components/agents/SimilarAgents';
import { useSimilarAgents } from '../hooks/useSimilarAgents';
import UsedByModal from '../components/shared/UsedByModal';
import { usesOfAgent } from '../api/agents';
import ImportPreviewModal from '../components/exchange/ImportPreviewModal';
import ImportReportModal from '../components/exchange/ImportReportModal';
import { Plus, Loader2, ExternalLink, Trash2, Bot, Copy, Download, Upload, Sparkles, History, Network } from 'lucide-react';
import { getDefaultConfig } from '../utils/nodeDefaults';
import { useTableSort } from '../hooks/useTableSort';
import { useExchange } from '../hooks/useExchange';
import type { StandaloneAgent } from '../types/agent';
import { askFirst } from '../components/shared/askFirst';

const DRAFT_BADGES = {
  draft: { label: 'Draft', className: 'bg-surface-sunken text-ink-muted' },
  waiting: { label: 'Waits for approval', className: 'bg-warning-soft text-warning' },
  sent_back: { label: 'Sent back', className: 'bg-danger-soft text-danger' },
};

export default function AgentsPage() {
  const navigate = useNavigate();
  const agents = useAgentStore((s) => s.agents);
  const loading = useAgentStore((s) => s.loading);
  const error = useAgentStore((s) => s.error);
  const fetchAgents = useAgentStore((s) => s.fetchAgents);
  const createAgent = useAgentStore((s) => s.createAgent);
  const { once, busy } = useOnce();
  const deleteAgent = useAgentStore((s) => s.deleteAgent);
  const addToast = useUIStore((s) => s.addToast);

  const configs = useLLMStore((s) => s.configs);
  const loaded = useLLMStore((s) => s.loaded);
  const fetchConfigs = useLLMStore((s) => s.fetchConfigs);
  const canBuild = useCanBuild();
  const [search, setSearch] = useState('');
  const [createOpen, setCreateOpen] = useState(false);
  const [newName, setNewName] = useState('');
  const [newDesc, setNewDesc] = useState('');
  const [plannerIntent, setPlannerIntent] = useState('');
  const [usesOpen, setUsesOpen] = useState<StandaloneAgent | null>(null);
  const [historyOf, setHistoryOf] = useState<StandaloneAgent | null>(null);
  const [creating, setCreating] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());

  const waiting = agents.filter((agent) => agent.draft_state === 'waiting');

  const {
    exporting,
    importing,
    previewBundle,
    importReport,
    importError,
    handleExport,
    openFilePicker,
    confirmImport,
    cancelPreview,
    closeReport,
  } = useExchange();

  const toggleSelected = (id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const toggleAll = () => {
    if (selectedIds.size === sortedItems.length) {
      setSelectedIds(new Set());
    } else {
      setSelectedIds(new Set(sortedItems.map((a) => a.id)));
    }
  };

  const handleExportSelected = async () => {
    await handleExport({ workflow_ids: [], agent_ids: Array.from(selectedIds) });
    setSelectedIds(new Set());
  };

  const handleImportDone = () => {
    closeReport();
    fetchAgents();
  };

  const filtered = useMemo(() => {
    const q = search.toLowerCase().trim();
    if (!q) return agents;
    return agents.filter(
      (a) =>
        a.name.toLowerCase().includes(q) ||
        (a.description ?? '').toLowerCase().includes(q),
    );
  }, [agents, search]);

  const modelLabel = useCallback((config: Record<string, unknown>): string => {
    const model = modelOf(config?.llm_config as InlineLLMConfig | undefined, { configs, loaded });
    if (model === 'default') return 'System default';
    if (model === 'missing') return 'Deleted model';
    if (model === null) return '...';
    return model.name;
  }, [configs, loaded]);

  const sortAccessors = useMemo<Record<string, (a: StandaloneAgent) => string | number | null>>(
    () => ({
      model: (a) => modelLabel(a.config),
      mode: (a) => getModeLabel(a.config),
    }),
    [modelLabel],
  );

  const { sortedItems, sortKey, sortDirection, onSort } = useTableSort({
    items: filtered,
    defaultSortKey: 'created_at',
    defaultDirection: 'desc',
    accessors: sortAccessors,
  });

  useEffect(() => {
    fetchAgents();
    void fetchConfigs();
  }, [fetchAgents, fetchConfigs]);

  const { similar, looking, look, forget } = useSimilarAgents();
  const wish = [newName, newDesc, plannerIntent].map((text) => text.trim()).filter(Boolean).join('\n');
  /** False when the person first has to see what exists, or has closed the window. */
  const mayGoOn = async () => (await look(wish))?.length === 0;

  const closeCreate = () => {
    forget();
    setCreateOpen(false);
  };

  const handleCreate = async () => {
    if (!newName.trim() || !await mayGoOn()) return;
    setCreating(true);
    try {
      const agent = await createAgent({
        name: newName.trim(),
        description: newDesc.trim(),
        config: getDefaultConfig('agent'),
      });
      addToast('Agent created', 'success');
      closeCreate();
      setNewName('');
      setNewDesc('');
      navigate(`/agents/${agent.id}`);
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setCreating(false);
    }
  };

  const handleDelete = async (id: string) => {
    if (!await askFirst({ title: 'Delete this agent?', text: 'This cannot be undone.', action: 'Delete', danger: true })) return;
    try {
      await deleteAgent(id);
      addToast('Agent deleted', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  };

  const handleDuplicate = (agent: (typeof agents)[number]) =>
    once(`copy-${agent.id}`, async () => {
      try {
        await createAgent({
          name: `${agent.name}-copy`,
          description: agent.description,
          config: structuredClone(agent.config),
          department_id: agent.department_id,
        });
        addToast('Agent duplicated', 'success');
      } catch (err) {
        addToast((err as Error).message, 'error');
      }
    });

  const handleGenerate = async () => {
    if (!await mayGoOn()) return;
    const fallbackIntent = [
      newName.trim() ? `Agent name: ${newName.trim()}` : '',
      newDesc.trim() ? `Description: ${newDesc.trim()}` : '',
    ].filter(Boolean).join('\n');

    navigate('/agents/planner', {
      state: {
        initialIntent: plannerIntent.trim() || fallbackIntent,
        initialName: newName.trim(),
        initialDescription: newDesc.trim(),
        hasLooked: true,
      },
    });
    closeCreate();
  };

  const getModeLabel = (config: Record<string, unknown>): string => {
    const mode = config?.execution_mode as string | undefined;
    return mode ?? 'solo';
  };

  return (
    <>
      <TopBar title="Agents">
        <div className="flex items-center gap-2">
          {selectedIds.size > 0 && (
            <Button variant="secondary" onClick={handleExportSelected} disabled={exporting}>
              {exporting ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} />}
              Export ({selectedIds.size})
            </Button>
          )}
          {canBuild && (
            <>
              <Button variant="secondary" onClick={openFilePicker}>
                <Upload size={14} /> Import
              </Button>
              <Button variant="secondary" onClick={() => navigate('/agents/planner')}>
                <Sparkles size={14} /> Plan with AI
              </Button>
              <Button onClick={() => setCreateOpen(true)}>
                <Plus size={16} /> Create Agent
              </Button>
            </>
          )}
        </div>
      </TopBar>

      <div className="flex-1 overflow-y-auto p-4 md:p-6">
        <div className="mb-4">
          <SearchInput
            value={search}
            onChange={setSearch}
            placeholder="Search agents..."
          />
        </div>

        {canBuild && waiting.length > 0 && (
          <p role="status" className="mb-4 rounded-lg bg-warning-soft p-3 text-sm text-warning">
            Waiting for approval by another person:{' '}
            {waiting.map((agent, i) => (
              <span key={agent.id}>{i > 0 && ', '}<Link to={`/agents/${agent.id}`} className="font-semibold underline">{agent.name}</Link></span>
            ))}
          </p>
        )}

        {loading && agents.length === 0 && (
          <div className="flex items-center justify-center h-64">
            <Loader2 className="animate-spin text-accent-ink" size={32} />
          </div>
        )}

        {error && (
          <div className="bg-danger-soft border border-danger/40 rounded-lg p-4 mb-4">
            <p className="text-sm text-danger">{error}</p>
          </div>
        )}

        {!loading && agents.length > 0 && (
          <div className="overflow-x-auto">
            <table className="table-cards w-full text-sm text-left">
              <thead>
                <tr className="border-b border-line text-ink-subtle text-xs">
                  <th className="py-3 px-2 w-8">
                    <input
                      type="checkbox"
                      checked={sortedItems.length > 0 && selectedIds.size === sortedItems.length}
                      onChange={toggleAll}
                      className="accent-accent"
                    />
                  </th>
                  <SortableHeader label="Name" sortKey="name" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                  <SortableHeader label="Description" sortKey="description" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                  <SortableHeader label="Model" sortKey="model" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                  <SortableHeader label="Mode" sortKey="mode" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                  <SortableHeader label="Created" sortKey="created_at" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                  <th className="py-3 px-4">Actions</th>
                </tr>
              </thead>
              <tbody>
                {sortedItems.map((agent) => (
                  <tr
                    key={agent.id}
                    className="border-b border-line hover:bg-surface-sunken/60 transition-colors"
                  >
                    <td className="py-3 px-2 w-8">
                      <input
                        type="checkbox"
                        checked={selectedIds.has(agent.id)}
                        onChange={() => toggleSelected(agent.id)}
                        className="accent-accent"
                      />
                    </td>
                    <td className="py-3 px-4 text-ink font-medium">
                      <button
                        className="hover:text-accent-ink transition-colors text-left flex items-center gap-2"
                        onClick={() => navigate(`/agents/${agent.id}`)}
                      >
                        <Bot size={14} className="text-accent-ink shrink-0" />
                        {agent.name}
                        {agent.draft_state && (
                          <span className={`rounded px-1.5 py-0.5 text-xs font-semibold ${DRAFT_BADGES[agent.draft_state].className}`}>
                            {DRAFT_BADGES[agent.draft_state].label}
                          </span>
                        )}
                      </button>
                    </td>
                    <td className="py-3 px-4 text-ink-muted max-w-[300px] truncate">
                      {agent.description || 'No description'}
                    </td>
                    <td className="py-3 px-4 text-ink-muted text-xs">
                      {modelLabel(agent.config)}
                    </td>
                    <td className="py-3 px-4">
                      <span className="px-2 py-0.5 rounded-full text-xs font-medium bg-accent-soft text-accent-ink border border-accent/40">
                        {getModeLabel(agent.config)}
                      </span>
                    </td>
                    <td className="py-3 px-4 text-ink-muted">
                      {agent.created_at
                        ? new Date(agent.created_at).toLocaleDateString()
                        : '—'}
                    </td>
                    <td className="py-3 px-4">
                      <div className="flex gap-2">
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => navigate(`/agents/${agent.id}`)}
                          title="Open agent"
                        >
                          <ExternalLink size={12} />
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => setUsesOpen(agent)} title="Used by"><Network size={12} /></Button>
                        <Button size="sm" variant="ghost" onClick={() => setHistoryOf(agent)} title="Version history"><History size={12} /></Button>
                        {canBuild && (
                          <>
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => handleDuplicate(agent)}
                              disabled={busy.has(`copy-${agent.id}`)}
                              title="Duplicate agent"
                            >
                              <Copy size={12} />
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => handleDelete(agent.id)}
                              title="Delete agent"
                            >
                              <Trash2 size={12} />
                            </Button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {!loading && agents.length === 0 && !error && (
          <div className="flex flex-col items-center justify-center h-64 text-center">
            <Bot size={48} className="text-line-strong mb-4" />
            <p className="text-ink-muted mb-4">
              No agents yet. Create your first standalone agent.
            </p>
            {canBuild && (
              <Button onClick={() => setCreateOpen(true)}>
                <Plus size={16} /> Create Agent
              </Button>
            )}
          </div>
        )}
      </div>

      {usesOpen && (
        <UsedByModal
          name={usesOpen.name}
          load={() => usesOfAgent(usesOpen.id)}
          note="A change of the agent reaches the steps with 'Always the newest' at once, or when it is published. The others stay on their version."
          onClose={() => setUsesOpen(null)}
        />
      )}

      {historyOf && (
        <VersionHistoryPanel
          open
          onClose={() => setHistoryOf(null)}
          entityType="agent"
          entityId={historyOf.id}
          entityName={historyOf.name}
          onReverted={fetchAgents}
        />
      )}

      <Modal
        open={createOpen}
        onClose={closeCreate}
        title="Create Agent"
        hasUnsavedInput={!!(newName.trim() || newDesc.trim() || plannerIntent.trim())}
      >
        <div className="flex flex-col gap-4">
          <Input
            label="Name"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            placeholder="e.g. Sales Assistant"
            autoFocus
          />
          <TextArea
            label="Description"
            value={newDesc}
            onChange={(e) => setNewDesc(e.target.value)}
            placeholder="What does this agent do?"
            rows={3}
          />
          <TextArea
            label="Planner Input"
            value={plannerIntent}
            onChange={(e) => setPlannerIntent(e.target.value)}
            placeholder="Describe what this agent should do. Use Plan with AI to open the planner page."
            rows={4}
          />
          <SimilarAgents agents={similar} />
          {looking && <p role="status" className="text-sm text-ink-muted">Looking for agents that already do this...</p>}
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="secondary" onClick={closeCreate}>
              Cancel
            </Button>
            <Button
              variant="secondary"
              onClick={handleGenerate}
              disabled={!wish || looking || creating}
            >
              {similar.length > 0 ? 'Plan anyway' : 'Plan with AI'}
            </Button>
            <Button
              onClick={handleCreate}
              disabled={!newName.trim() || looking || creating}
            >
              {creating || looking ? (
                <Loader2 size={14} className="animate-spin" />
              ) : (
                <Plus size={14} />
              )}
              {similar.length > 0 ? 'Create anyway' : 'Create'}
            </Button>
          </div>
        </div>
      </Modal>

      <ImportPreviewModal
        open={previewBundle !== null}
        onClose={cancelPreview}
        bundle={previewBundle}
        onConfirm={confirmImport}
        importing={importing}
        error={importError}
      />

      <ImportReportModal
        open={importReport !== null}
        onClose={handleImportDone}
        report={importReport}
      />
    </>
  );
}
