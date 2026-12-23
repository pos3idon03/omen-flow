import { useCallback, useEffect, useState } from 'react';
import { useCanBuild } from '../../hooks/useRole';
import {
  Brain, Loader2, Trash2, Pin, PinOff, Pencil, Plus, Check,
} from 'lucide-react';
import Modal from '../shared/Modal';
import SortableHeader from '../shared/SortableHeader';
import { useTableSort } from '../../hooks/useTableSort';
import { useUIStore } from '../../stores/uiStore';
import {
  listToolMemories,
  createToolMemory,
  updateToolMemory,
  deleteToolMemory,
} from '../../api/tools';
import type { WorkflowMemory } from '../../types/memory';
import { askFirst } from '../shared/askFirst';

const MEMORY_TYPES = ['lesson', 'tool_pattern', 'plan_outcome', 'domain_insight'] as const;
const CONSOLIDATION_THRESHOLD = 50;

const TYPE_LABELS: Record<string, string> = {
  lesson: 'Lesson',
  tool_pattern: 'Tool Pattern',
  plan_outcome: 'Plan Outcome',
  domain_insight: 'Domain Insight',
};

const TYPE_COLORS: Record<string, string> = {
  lesson: 'bg-info-soft text-info border-info/40',
  tool_pattern: 'bg-accent-soft text-accent-ink border-accent/40',
  plan_outcome: 'bg-success-soft text-success border-success/40',
  domain_insight: 'bg-warning-soft text-warning border-warning/40',
};

const SOURCE_COLORS: Record<string, string> = {
  auto: 'bg-info-soft text-info border-info/40',
  human: 'bg-danger-soft text-danger border-danger/40',
};

interface Props {
  open: boolean;
  onClose: () => void;
  toolId: string;
  toolName: string;
}

interface EditState {
  open: boolean;
  memory: WorkflowMemory | null;
  content: string;
  memoryType: WorkflowMemory['memory_type'];
}

interface CreateState {
  open: boolean;
  content: string;
  memoryType: WorkflowMemory['memory_type'];
  pinned: boolean;
}

export default function ToolMemoriesModal({ open, onClose, toolId, toolName }: Props) {
  const canBuild = useCanBuild();
  const [memories, setMemories] = useState<WorkflowMemory[]>([]);
  const [loading, setLoading] = useState(true);
  const [activeFilter, setActiveFilter] = useState<string | null>(null);
  const addToast = useUIStore((s) => s.addToast);

  const [editState, setEditState] = useState<EditState>({
    open: false, memory: null, content: '', memoryType: 'lesson',
  });
  const [createState, setCreateState] = useState<CreateState>({
    open: false, content: '', memoryType: 'lesson', pinned: true,
  });
  const [saving, setSaving] = useState(false);

  const fetchMemories = useCallback(async () => {
    if (!toolId) return;
    setLoading(true);
    try {
      const data = await listToolMemories(toolId, activeFilter ?? undefined);
      setMemories(data);
    } catch (err) {
      addToast(`Failed to load memories: ${(err as Error).message}`, 'error');
    } finally {
      setLoading(false);
    }
  }, [toolId, activeFilter, addToast]);

  useEffect(() => {
    if (open) fetchMemories();
  }, [open, fetchMemories]);

  const handleDelete = async (memoryId: string) => {
    if (!await askFirst({ title: 'Delete this memory?', text: 'This cannot be undone.', action: 'Delete', danger: true })) return;
    try {
      await deleteToolMemory(toolId, memoryId);
      setMemories((prev) => prev.filter((m) => m.id !== memoryId));
      addToast('Memory deleted', 'success');
    } catch (err) {
      addToast(`Failed to delete memory: ${(err as Error).message}`, 'error');
    }
  };

  const handleTogglePin = async (memory: WorkflowMemory) => {
    try {
      const updated = await updateToolMemory(toolId, memory.id, {
        pinned: !memory.pinned,
      });
      setMemories((prev) => prev.map((m) => (m.id === memory.id ? updated : m)));
      addToast(updated.pinned ? 'Memory pinned' : 'Memory unpinned', 'success');
    } catch (err) {
      addToast(`Failed to toggle pin: ${(err as Error).message}`, 'error');
    }
  };

  const openEdit = (memory: WorkflowMemory) => {
    setEditState({ open: true, memory, content: memory.content, memoryType: memory.memory_type });
  };

  const handleEditSave = async () => {
    if (!editState.memory) return;
    setSaving(true);
    try {
      const updated = await updateToolMemory(toolId, editState.memory.id, {
        content: editState.content,
        memory_type: editState.memoryType,
      });
      setMemories((prev) => prev.map((m) => (m.id === updated.id ? updated : m)));
      setEditState({ open: false, memory: null, content: '', memoryType: 'lesson' });
      addToast('Memory updated', 'success');
    } catch (err) {
      addToast(`Failed to update: ${(err as Error).message}`, 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleCreateSave = async () => {
    setSaving(true);
    try {
      const created = await createToolMemory(toolId, {
        content: createState.content,
        memory_type: createState.memoryType,
        scope: 'tool',
        pinned: createState.pinned,
        tool_id: toolId,
      });
      setMemories((prev) => [created, ...prev]);
      setCreateState({ open: false, content: '', memoryType: 'lesson', pinned: true });
      addToast('Memory created', 'success');
    } catch (err) {
      addToast(`Failed to create: ${(err as Error).message}`, 'error');
    } finally {
      setSaving(false);
    }
  };

  const { sortedItems, sortKey, sortDirection, onSort } = useTableSort<WorkflowMemory>({
    items: memories,
    defaultSortKey: 'created_at',
    defaultDirection: 'desc',
  });

  return (
    <Modal open={open} onClose={onClose} title={`Tool Memories — ${toolName}`} size="large">
      <div className="space-y-4">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Brain size={18} className="text-accent-ink" />
            <span className="text-sm font-semibold text-ink">Memories</span>
            <span
              className={`text-xs px-2 py-0.5 rounded-full font-medium ${
                memories.length >= CONSOLIDATION_THRESHOLD
                  ? 'bg-warning-soft text-warning'
                  : 'bg-surface-sunken text-ink-muted'
              }`}
            >
              {memories.length}
            </span>
            {memories.length >= CONSOLIDATION_THRESHOLD && (
              <span className="text-xs text-warning">
                Approaching consolidation threshold
              </span>
            )}
          </div>
          {canBuild && (
            <button
              type="button"
              onClick={() =>
                setCreateState({ open: true, content: '', memoryType: 'lesson', pinned: true })
              }
              className="btn btn-primary btn-sm"
            >
              <Plus size={14} />
              Add Memory
            </button>
          )}
        </div>

        {/* Filter pills */}
        <div className="flex items-center gap-2 flex-wrap">
          <button
            type="button"
            onClick={() => setActiveFilter(null)}
            className={`px-3 py-1 rounded-md text-xs font-medium transition-colors ${
              activeFilter === null
                ? 'bg-accent-soft text-accent-ink'
                : 'text-ink-muted hover:bg-surface-sunken hover:text-ink'
            }`}
          >
            All
          </button>
          {MEMORY_TYPES.map((type) => (
            <button
              key={type}
              type="button"
              onClick={() => setActiveFilter(activeFilter === type ? null : type)}
              className={`px-3 py-1 rounded-md text-xs font-medium transition-colors ${
                activeFilter === type
                  ? 'bg-accent-soft text-accent-ink'
                  : 'text-ink-muted hover:bg-surface-sunken hover:text-ink'
              }`}
            >
              {TYPE_LABELS[type]}
            </button>
          ))}
        </div>

        {/* Loading */}
        {loading && (
          <div className="flex items-center justify-center h-40">
            <Loader2 className="animate-spin text-accent-ink" size={32} />
          </div>
        )}

        {/* Empty state */}
        {!loading && sortedItems.length === 0 && (
          <div className="flex flex-col items-center justify-center py-16 text-center gap-3">
            <Brain size={40} className="text-line-strong" />
            <p className="text-ink-muted text-sm">
              {activeFilter
                ? `No ${TYPE_LABELS[activeFilter]?.toLowerCase()} memories found.`
                : 'No memories yet. This tool will start learning from workflow runs.'}
            </p>
          </div>
        )}

        {/* Table */}
        {!loading && sortedItems.length > 0 && (
          <div className="overflow-x-auto">
            <table className="table-cards w-full text-sm text-left">
              <thead>
                <tr className="border-b border-line text-ink-subtle text-xs">
                  <th className="py-3 px-3 w-8"></th>
                  <SortableHeader
                    label="Type"
                    sortKey="memory_type"
                    activeSortKey={sortKey}
                    direction={sortDirection}
                    onSort={onSort}
                  />
                  <th className="py-3 px-4">Content</th>
                  <th className="py-3 px-4">Source</th>
                  <SortableHeader
                    label="Access Count"
                    sortKey="access_count"
                    activeSortKey={sortKey}
                    direction={sortDirection}
                    onSort={onSort}
                  />
                  <th className="py-3 px-4">Thread</th>
                  <SortableHeader
                    label="Created"
                    sortKey="created_at"
                    activeSortKey={sortKey}
                    direction={sortDirection}
                    onSort={onSort}
                  />
                  <th className="py-3 px-4">Actions</th>
                </tr>
              </thead>
              <tbody>
                {sortedItems.map((memory) => (
                  <tr
                    key={memory.id}
                    className={`border-b border-line hover:bg-surface-sunken/60 transition-colors ${
                      memory.pinned ? 'bg-accent-soft' : ''
                    }`}
                  >
                    <td className="py-3 px-3">
                      <button
                        type="button"
                        onClick={() => handleTogglePin(memory)}
                        disabled={!canBuild}
                        className={`p-1 rounded-md transition-colors ${
                          memory.pinned
                            ? 'text-accent-ink hover:text-accent-ink'
                            : 'text-ink-subtle hover:text-ink-muted'
                        }`}
                        title={memory.pinned ? 'Unpin memory' : 'Pin memory (always injected)'}
                      >
                        {memory.pinned ? <Pin size={14} /> : <PinOff size={14} />}
                      </button>
                    </td>
                    <td className="py-3 px-4">
                      <span
                        className={`inline-block text-xs px-2 py-0.5 rounded border font-medium whitespace-nowrap ${
                          TYPE_COLORS[memory.memory_type] ?? 'bg-surface-sunken text-ink-muted'
                        }`}
                      >
                        {TYPE_LABELS[memory.memory_type] ?? memory.memory_type}
                      </span>
                    </td>
                    <td className="py-3 px-4 text-xs text-ink-muted max-w-md">
                      <p className="line-clamp-3">{memory.content}</p>
                    </td>
                    <td className="py-3 px-4">
                      <span
                        className={`inline-block text-xs px-2 py-0.5 rounded border font-medium ${
                          SOURCE_COLORS[memory.source] ?? 'bg-surface-sunken text-ink-muted'
                        }`}
                      >
                        {memory.source === 'human' ? 'Human' : 'Auto'}
                      </span>
                    </td>
                    <td className="py-3 px-4 text-xs text-ink-muted text-center">
                      {memory.access_count}
                    </td>
                    <td className="py-3 px-4 text-xs text-ink-subtle font-mono">
                      {memory.source_thread_id
                        ? memory.source_thread_id.slice(0, 8) + '...'
                        : '-'}
                    </td>
                    <td className="py-3 px-4 text-xs text-ink-subtle whitespace-nowrap">
                      {new Date(memory.created_at).toLocaleDateString('en-US', {
                        month: 'short',
                        day: 'numeric',
                        year: 'numeric',
                      })}
                    </td>
                    <td className="py-3 px-4">
                      {canBuild && (
                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            onClick={() => openEdit(memory)}
                            className="p-1.5 rounded-md text-ink-subtle hover:text-accent-ink hover:bg-accent-soft transition-colors"
                            title="Edit memory"
                          >
                            <Pencil size={14} />
                          </button>
                          <button
                            type="button"
                            onClick={() => handleDelete(memory.id)}
                            className="p-1.5 rounded-md text-ink-subtle hover:text-danger hover:bg-danger-soft transition-colors"
                            title="Delete memory"
                          >
                            <Trash2 size={14} />
                          </button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Inline Edit Modal */}
      {editState.open && (
        <Modal
          open
          onClose={() => setEditState({ open: false, memory: null, content: '', memoryType: 'lesson' })}
          title="Edit Memory"
          hasUnsavedInput={editState.content !== editState.memory?.content}
        >
          <div className="space-y-4">
            <div className="space-y-3">
              <div>
                <label className="block text-xs text-ink-subtle mb-1">Type</label>
                <select
                  value={editState.memoryType}
                  onChange={(e) =>
                    setEditState((prev) => ({ ...prev, memoryType: e.target.value as WorkflowMemory['memory_type'] }))
                  }
                  className="w-full bg-surface text-ink text-sm rounded-md px-3 py-2 border border-line-strong focus:border-focus outline-none"
                >
                  {MEMORY_TYPES.map((t) => (
                    <option key={t} value={t}>{TYPE_LABELS[t]}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs text-ink-subtle mb-1">Content</label>
                <textarea
                  value={editState.content}
                  onChange={(e) => setEditState((prev) => ({ ...prev, content: e.target.value }))}
                  maxLength={500}
                  rows={4}
                  className="w-full bg-surface text-ink text-sm rounded-md px-3 py-2 border border-line-strong focus:border-focus outline-none resize-none"
                />
                <p className="text-xs text-ink-subtle mt-1 text-right">
                  {editState.content.length}/500
                </p>
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setEditState({ open: false, memory: null, content: '', memoryType: 'lesson' })}
                className="px-4 py-2 text-xs text-ink-muted hover:text-ink transition-colors"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleEditSave}
                disabled={saving || !editState.content.trim()}
                className="btn btn-primary btn-md"
              >
                {saving ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />}
                Save
              </button>
            </div>
          </div>
        </Modal>
      )}

      {/* Inline Create Modal */}
      {createState.open && (
        <Modal
          open
          onClose={() => setCreateState({ open: false, content: '', memoryType: 'lesson', pinned: true })}
          title="Add Memory"
          hasUnsavedInput={!!createState.content.trim()}
        >
          <div className="space-y-4">
            <div className="space-y-3">
              <div>
                <label className="block text-xs text-ink-subtle mb-1">Type</label>
                <select
                  value={createState.memoryType}
                  onChange={(e) =>
                    setCreateState((prev) => ({ ...prev, memoryType: e.target.value as WorkflowMemory['memory_type'] }))
                  }
                  className="w-full bg-surface text-ink text-sm rounded-md px-3 py-2 border border-line-strong focus:border-focus outline-none"
                >
                  {MEMORY_TYPES.map((t) => (
                    <option key={t} value={t}>{TYPE_LABELS[t]}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs text-ink-subtle mb-1">Content</label>
                <textarea
                  value={createState.content}
                  onChange={(e) => setCreateState((prev) => ({ ...prev, content: e.target.value }))}
                  placeholder="Describe the knowledge or correction this tool should always remember..."
                  maxLength={500}
                  rows={4}
                  className="w-full bg-surface text-ink text-sm rounded-md px-3 py-2 border border-line-strong focus:border-focus outline-none resize-none placeholder:text-ink-subtle"
                />
                <p className="text-xs text-ink-subtle mt-1 text-right">
                  {createState.content.length}/500
                </p>
              </div>
              <div className="flex items-center gap-2">
                <label className="relative inline-flex items-center cursor-pointer">
                  <input
                    type="checkbox"
                    checked={createState.pinned}
                    onChange={(e) => setCreateState((prev) => ({ ...prev, pinned: e.target.checked }))}
                    className="sr-only peer"
                  />
                  <div className="w-9 h-5 bg-surface-sunken rounded-full peer peer-checked:bg-accent transition-colors after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-surface after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:after:translate-x-full" />
                </label>
                <span className="text-xs text-ink-muted">Pinned</span>
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setCreateState({ open: false, content: '', memoryType: 'lesson', pinned: true })}
                className="px-4 py-2 text-xs text-ink-muted hover:text-ink transition-colors"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleCreateSave}
                disabled={saving || !createState.content.trim()}
                className="btn btn-primary btn-md"
              >
                {saving ? <Loader2 size={14} className="animate-spin" /> : <Plus size={14} />}
                Create
              </button>
            </div>
          </div>
        </Modal>
      )}
    </Modal>
  );
}
