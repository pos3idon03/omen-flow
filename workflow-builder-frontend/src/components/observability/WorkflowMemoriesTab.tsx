import { useCallback, useEffect, useState } from 'react';
import { useCanBuild } from '../../hooks/useRole';
import { Brain, Loader2, Trash2, Pin, PinOff, Pencil, Plus, X, Check } from 'lucide-react';
import SortableHeader from '../shared/SortableHeader';
import { useTableSort } from '../../hooks/useTableSort';
import { useUIStore } from '../../stores/uiStore';
import {
  listWorkflowMemories,
  deleteWorkflowMemory,
  updateWorkflowMemory,
  createWorkflowMemory,
} from '../../api/workflows';
import type { WorkflowMemory } from '../../types/memory';

const MEMORY_TYPES = ['lesson', 'tool_pattern', 'plan_outcome', 'domain_insight'] as const;
const CONSOLIDATION_THRESHOLD = 50;

const TYPE_LABELS: Record<string, string> = {
  lesson: 'Lesson',
  tool_pattern: 'Tool Pattern',
  plan_outcome: 'Plan Outcome',
  domain_insight: 'Domain Insight',
};

const TYPE_COLORS: Record<string, string> = {
  lesson: 'bg-blue-500/20 text-blue-400 border-blue-500/30',
  tool_pattern: 'bg-purple-500/20 text-purple-400 border-purple-500/30',
  plan_outcome: 'bg-green-500/20 text-green-400 border-green-500/30',
  domain_insight: 'bg-amber-500/20 text-amber-400 border-amber-500/30',
};

const SCOPE_COLORS: Record<string, string> = {
  workflow: 'bg-spotify-gray text-spotify-silver',
  org: 'bg-spotify-green/20 text-spotify-green',
};

const SOURCE_COLORS: Record<string, string> = {
  auto: 'bg-cyan-500/20 text-cyan-400 border-cyan-500/30',
  human: 'bg-rose-500/20 text-rose-400 border-rose-500/30',
};

interface Props {
  workflowId: string;
}

interface EditModalState {
  open: boolean;
  memory: WorkflowMemory | null;
  content: string;
  memoryType: WorkflowMemory['memory_type'];
}

interface CreateModalState {
  open: boolean;
  content: string;
  memoryType: WorkflowMemory['memory_type'];
  scope: 'workflow' | 'org';
  pinned: boolean;
}

export default function WorkflowMemoriesTab({ workflowId }: Props) {
  const canBuild = useCanBuild();
  const [memories, setMemories] = useState<WorkflowMemory[]>([]);
  const [loading, setLoading] = useState(true);
  const [activeFilter, setActiveFilter] = useState<string | null>(null);
  const addToast = useUIStore((s) => s.addToast);

  const [editModal, setEditModal] = useState<EditModalState>({
    open: false, memory: null, content: '', memoryType: 'lesson',
  });
  const [createModal, setCreateModal] = useState<CreateModalState>({
    open: false, content: '', memoryType: 'lesson', scope: 'workflow', pinned: true,
  });
  const [saving, setSaving] = useState(false);

  const fetchMemories = useCallback(async () => {
    setLoading(true);
    try {
      const data = await listWorkflowMemories(
        workflowId,
        activeFilter ?? undefined,
      );
      setMemories(data);
    } catch (err) {
      addToast(`Failed to load memories: ${(err as Error).message}`, 'error');
    } finally {
      setLoading(false);
    }
  }, [workflowId, activeFilter, addToast]);

  useEffect(() => {
    fetchMemories();
  }, [fetchMemories]);

  const handleDelete = async (memoryId: string) => {
    if (!window.confirm('Delete this memory? This cannot be undone.')) return;
    try {
      await deleteWorkflowMemory(workflowId, memoryId);
      setMemories((prev) => prev.filter((m) => m.id !== memoryId));
      addToast('Memory deleted', 'success');
    } catch (err) {
      addToast(`Failed to delete memory: ${(err as Error).message}`, 'error');
    }
  };

  const handleTogglePin = async (memory: WorkflowMemory) => {
    try {
      const updated = await updateWorkflowMemory(workflowId, memory.id, {
        pinned: !memory.pinned,
      });
      setMemories((prev) =>
        prev.map((m) => (m.id === memory.id ? updated : m)),
      );
      addToast(updated.pinned ? 'Memory pinned' : 'Memory unpinned', 'success');
    } catch (err) {
      addToast(`Failed to toggle pin: ${(err as Error).message}`, 'error');
    }
  };

  const openEditModal = (memory: WorkflowMemory) => {
    setEditModal({
      open: true,
      memory,
      content: memory.content,
      memoryType: memory.memory_type,
    });
  };

  const handleEditSave = async () => {
    if (!editModal.memory) return;
    setSaving(true);
    try {
      const updated = await updateWorkflowMemory(workflowId, editModal.memory.id, {
        content: editModal.content,
        memory_type: editModal.memoryType,
      });
      setMemories((prev) =>
        prev.map((m) => (m.id === updated.id ? updated : m)),
      );
      setEditModal({ open: false, memory: null, content: '', memoryType: 'lesson' });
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
      const created = await createWorkflowMemory(workflowId, {
        content: createModal.content,
        memory_type: createModal.memoryType,
        scope: createModal.scope,
        pinned: createModal.pinned,
      });
      setMemories((prev) => [created, ...prev]);
      setCreateModal({ open: false, content: '', memoryType: 'lesson', scope: 'workflow', pinned: true });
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

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <Loader2 className="animate-spin text-spotify-green" size={32} />
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Brain size={18} className="text-spotify-green" />
          <span className="text-sm font-semibold text-spotify-white">
            Workflow Memories
          </span>
          <span
            className={`text-xs px-2 py-0.5 rounded-full font-medium ${
              memories.length >= CONSOLIDATION_THRESHOLD
                ? 'bg-yellow-500/20 text-yellow-400'
                : 'bg-spotify-gray text-spotify-silver'
            }`}
          >
            {memories.length}
          </span>
          {memories.length >= CONSOLIDATION_THRESHOLD && (
            <span className="text-[10px] text-yellow-400">
              Approaching consolidation threshold
            </span>
          )}
        </div>
        {canBuild && (
          <button
            type="button"
            onClick={() =>
              setCreateModal({ open: true, content: '', memoryType: 'lesson', scope: 'workflow', pinned: true })
            }
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-spotify-green text-spotify-black text-xs font-semibold hover:bg-spotify-green/90 transition-colors"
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
          className={`px-3 py-1 rounded-full text-xs font-medium transition-colors ${
            activeFilter === null
              ? 'bg-spotify-green text-spotify-black'
              : 'bg-spotify-gray text-spotify-silver hover:text-spotify-white'
          }`}
        >
          All
        </button>
        {MEMORY_TYPES.map((type) => (
          <button
            key={type}
            type="button"
            onClick={() => setActiveFilter(activeFilter === type ? null : type)}
            className={`px-3 py-1 rounded-full text-xs font-medium transition-colors ${
              activeFilter === type
                ? 'bg-spotify-green text-spotify-black'
                : 'bg-spotify-gray text-spotify-silver hover:text-spotify-white'
            }`}
          >
            {TYPE_LABELS[type]}
          </button>
        ))}
      </div>

      {/* Empty state */}
      {sortedItems.length === 0 && (
        <div className="flex flex-col items-center justify-center py-16 text-center gap-3">
          <Brain size={40} className="text-spotify-gray" />
          <p className="text-spotify-silver text-sm">
            {activeFilter
              ? `No ${TYPE_LABELS[activeFilter]?.toLowerCase()} memories found.`
              : 'No memories yet. This workflow will start learning from its runs.'}
          </p>
        </div>
      )}

      {/* Table */}
      {sortedItems.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm text-left">
            <thead>
              <tr className="border-b border-spotify-gray text-spotify-lightgray text-[10px] uppercase tracking-wider">
                <th className="py-3 px-3 w-8"></th>
                <SortableHeader
                  label="Type"
                  sortKey="memory_type"
                  activeSortKey={sortKey}
                  direction={sortDirection}
                  onSort={onSort}
                />
                <th className="py-3 px-4">Content</th>
                <th className="py-3 px-4">Scope</th>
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
                  className={`border-b border-spotify-gray/50 hover:bg-spotify-gray/30 transition-colors ${
                    memory.pinned ? 'bg-spotify-green/5' : ''
                  }`}
                >
                  {/* Pin indicator */}
                  <td className="py-3 px-3">
                    <button
                      type="button"
                      onClick={() => handleTogglePin(memory)}
                      disabled={!canBuild}
                      className={`p-1 rounded transition-colors ${
                        memory.pinned
                          ? 'text-spotify-green hover:text-spotify-green/70'
                          : 'text-spotify-lightgray hover:text-spotify-silver'
                      }`}
                      title={memory.pinned ? 'Unpin memory' : 'Pin memory (always injected)'}
                    >
                      {memory.pinned ? <Pin size={14} /> : <PinOff size={14} />}
                    </button>
                  </td>
                  <td className="py-3 px-4">
                    <span
                      className={`inline-block text-[10px] px-2 py-0.5 rounded border font-medium whitespace-nowrap ${
                        TYPE_COLORS[memory.memory_type] ?? 'bg-spotify-gray text-spotify-silver'
                      }`}
                    >
                      {TYPE_LABELS[memory.memory_type] ?? memory.memory_type}
                    </span>
                  </td>
                  <td className="py-3 px-4 text-xs text-spotify-silver max-w-md">
                    <p className="line-clamp-3">{memory.content}</p>
                  </td>
                  <td className="py-3 px-4">
                    <span
                      className={`inline-block text-[10px] px-2 py-0.5 rounded font-medium ${
                        SCOPE_COLORS[memory.scope] ?? 'bg-spotify-gray text-spotify-silver'
                      }`}
                    >
                      {memory.scope}
                    </span>
                  </td>
                  <td className="py-3 px-4">
                    <span
                      className={`inline-block text-[10px] px-2 py-0.5 rounded border font-medium ${
                        SOURCE_COLORS[memory.source] ?? 'bg-spotify-gray text-spotify-silver'
                      }`}
                    >
                      {memory.source === 'human' ? 'Human' : 'Auto'}
                    </span>
                  </td>
                  <td className="py-3 px-4 text-xs text-spotify-silver text-center">
                    {memory.access_count}
                  </td>
                  <td className="py-3 px-4 text-[10px] text-spotify-lightgray font-mono">
                    {memory.source_thread_id
                      ? memory.source_thread_id.slice(0, 8) + '...'
                      : '-'}
                  </td>
                  <td className="py-3 px-4 text-xs text-spotify-lightgray whitespace-nowrap">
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
                          onClick={() => openEditModal(memory)}
                          className="p-1.5 rounded text-spotify-lightgray hover:text-spotify-green hover:bg-spotify-green/10 transition-colors"
                          title="Edit memory"
                        >
                          <Pencil size={14} />
                        </button>
                        <button
                          type="button"
                          onClick={() => handleDelete(memory.id)}
                          className="p-1.5 rounded text-spotify-lightgray hover:text-red-400 hover:bg-red-500/10 transition-colors"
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

      {/* Edit Modal */}
      {editModal.open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60">
          <div className="bg-spotify-darkgray rounded-xl border border-spotify-gray w-full max-w-lg p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-spotify-white">Edit Memory</h3>
              <button
                type="button"
                onClick={() => setEditModal({ open: false, memory: null, content: '', memoryType: 'lesson' })}
                className="p-1 rounded hover:bg-spotify-gray transition-colors text-spotify-lightgray"
              >
                <X size={16} />
              </button>
            </div>

            <div className="space-y-3">
              <div>
                <label className="block text-[10px] uppercase tracking-wider text-spotify-lightgray mb-1">
                  Type
                </label>
                <select
                  value={editModal.memoryType}
                  onChange={(e) =>
                    setEditModal((prev) => ({
                      ...prev,
                      memoryType: e.target.value as WorkflowMemory['memory_type'],
                    }))
                  }
                  className="w-full bg-spotify-gray text-spotify-white text-sm rounded-lg px-3 py-2 border border-spotify-gray focus:border-spotify-green outline-none"
                >
                  {MEMORY_TYPES.map((t) => (
                    <option key={t} value={t}>
                      {TYPE_LABELS[t]}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-[10px] uppercase tracking-wider text-spotify-lightgray mb-1">
                  Content
                </label>
                <textarea
                  value={editModal.content}
                  onChange={(e) =>
                    setEditModal((prev) => ({ ...prev, content: e.target.value }))
                  }
                  maxLength={500}
                  rows={4}
                  className="w-full bg-spotify-gray text-spotify-white text-sm rounded-lg px-3 py-2 border border-spotify-gray focus:border-spotify-green outline-none resize-none"
                />
                <p className="text-[10px] text-spotify-lightgray mt-1 text-right">
                  {editModal.content.length}/500
                </p>
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setEditModal({ open: false, memory: null, content: '', memoryType: 'lesson' })}
                className="px-4 py-2 text-xs text-spotify-silver hover:text-spotify-white transition-colors"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleEditSave}
                disabled={saving || !editModal.content.trim()}
                className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-spotify-green text-spotify-black text-xs font-semibold hover:bg-spotify-green/90 transition-colors disabled:opacity-50"
              >
                {saving ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />}
                Save
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Create Modal */}
      {createModal.open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60">
          <div className="bg-spotify-darkgray rounded-xl border border-spotify-gray w-full max-w-lg p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-spotify-white">Add Memory</h3>
              <button
                type="button"
                onClick={() => setCreateModal({ open: false, content: '', memoryType: 'lesson', scope: 'workflow', pinned: true })}
                className="p-1 rounded hover:bg-spotify-gray transition-colors text-spotify-lightgray"
              >
                <X size={16} />
              </button>
            </div>

            <div className="space-y-3">
              <div>
                <label className="block text-[10px] uppercase tracking-wider text-spotify-lightgray mb-1">
                  Type
                </label>
                <select
                  value={createModal.memoryType}
                  onChange={(e) =>
                    setCreateModal((prev) => ({
                      ...prev,
                      memoryType: e.target.value as WorkflowMemory['memory_type'],
                    }))
                  }
                  className="w-full bg-spotify-gray text-spotify-white text-sm rounded-lg px-3 py-2 border border-spotify-gray focus:border-spotify-green outline-none"
                >
                  {MEMORY_TYPES.map((t) => (
                    <option key={t} value={t}>
                      {TYPE_LABELS[t]}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-[10px] uppercase tracking-wider text-spotify-lightgray mb-1">
                  Content
                </label>
                <textarea
                  value={createModal.content}
                  onChange={(e) =>
                    setCreateModal((prev) => ({ ...prev, content: e.target.value }))
                  }
                  placeholder="Describe the knowledge or correction this workflow should always remember..."
                  maxLength={500}
                  rows={4}
                  className="w-full bg-spotify-gray text-spotify-white text-sm rounded-lg px-3 py-2 border border-spotify-gray focus:border-spotify-green outline-none resize-none placeholder:text-spotify-lightgray/50"
                />
                <p className="text-[10px] text-spotify-lightgray mt-1 text-right">
                  {createModal.content.length}/500
                </p>
              </div>
              <div className="flex items-center gap-4">
                <div className="flex-1">
                  <label className="block text-[10px] uppercase tracking-wider text-spotify-lightgray mb-1">
                    Scope
                  </label>
                  <select
                    value={createModal.scope}
                    onChange={(e) =>
                      setCreateModal((prev) => ({
                        ...prev,
                        scope: e.target.value as 'workflow' | 'org',
                      }))
                    }
                    className="w-full bg-spotify-gray text-spotify-white text-sm rounded-lg px-3 py-2 border border-spotify-gray focus:border-spotify-green outline-none"
                  >
                    <option value="workflow">Workflow</option>
                    <option value="org">Organization</option>
                  </select>
                </div>
                <div className="flex items-center gap-2 pt-4">
                  <label className="relative inline-flex items-center cursor-pointer">
                    <input
                      type="checkbox"
                      checked={createModal.pinned}
                      onChange={(e) =>
                        setCreateModal((prev) => ({ ...prev, pinned: e.target.checked }))
                      }
                      className="sr-only peer"
                    />
                    <div className="w-9 h-5 bg-spotify-gray rounded-full peer peer-checked:bg-spotify-green transition-colors after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:after:translate-x-full" />
                  </label>
                  <span className="text-xs text-spotify-silver">Pinned</span>
                </div>
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setCreateModal({ open: false, content: '', memoryType: 'lesson', scope: 'workflow', pinned: true })}
                className="px-4 py-2 text-xs text-spotify-silver hover:text-spotify-white transition-colors"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleCreateSave}
                disabled={saving || !createModal.content.trim()}
                className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-spotify-green text-spotify-black text-xs font-semibold hover:bg-spotify-green/90 transition-colors disabled:opacity-50"
              >
                {saving ? <Loader2 size={14} className="animate-spin" /> : <Plus size={14} />}
                Create
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
