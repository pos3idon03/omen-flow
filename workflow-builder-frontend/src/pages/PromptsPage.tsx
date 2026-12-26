import { useEffect, useMemo, useState } from 'react';
import { useCanBuild } from '../hooks/useRole';
import { useOnce } from '../hooks/useOnce';
import { usePromptStore } from '../stores/promptStore';
import { useUIStore } from '../stores/uiStore';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import SearchInput from '../components/shared/SearchInput';
import SortableHeader from '../components/shared/SortableHeader';
import Modal from '../components/shared/Modal';
import Input from '../components/shared/Input';
import TextArea from '../components/shared/TextArea';
import { Plus, Edit2, Trash2, Loader2, History, Copy, Network } from 'lucide-react';
import { usesOfPrompt } from '../api/prompts';
import UsedByModal from '../components/shared/UsedByModal';
import { namesOf, NOT_CHECKED, usedBy } from '../utils/usedBy';
import VersionHistoryPanel from '../components/versioning/VersionHistoryPanel';
import { useTableSort } from '../hooks/useTableSort';
import type { PromptResponse } from '../types/prompt';
import { askFirst } from '../components/shared/askFirst';

export default function PromptsPage() {
  const prompts = usePromptStore((s) => s.prompts);
  const loading = usePromptStore((s) => s.loading);
  const fetchPrompts = usePromptStore((s) => s.fetchPrompts);
  const createPrompt = usePromptStore((s) => s.createPrompt);
  const { once, busy } = useOnce();
  const updatePrompt = usePromptStore((s) => s.updatePrompt);
  const deletePrompt = usePromptStore((s) => s.deletePrompt);
  const addToast = useUIStore((s) => s.addToast);

  const canBuild = useCanBuild();
  const [search, setSearch] = useState('');
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<PromptResponse | null>(null);
  const [name, setName] = useState('');
  const [role, setRole] = useState('');
  const [task, setTask] = useState('');
  const [constraints, setConstraints] = useState('');
  const [structure, setStructure] = useState('');
  const [saving, setSaving] = useState(false);
  const [changeSummary, setChangeSummary] = useState('');
  const [historyPrompt, setHistoryPrompt] = useState<PromptResponse | null>(null);

  const [usesOpen, setUsesOpen] = useState<PromptResponse | null>(null);

  const filteredPrompts = useMemo(() => {
    const q = search.toLowerCase().trim();
    if (!q) return prompts;
    return prompts.filter((p) =>
      p.name.toLowerCase().includes(q) ||
      (p.role ?? '').toLowerCase().includes(q) ||
      (p.task ?? '').toLowerCase().includes(q)
    );
  }, [prompts, search]);

  const { sortedItems, sortKey, sortDirection, onSort } = useTableSort<PromptResponse>({
    items: filteredPrompts,
    defaultSortKey: 'name',
    defaultDirection: 'asc',
  });

  useEffect(() => {
    fetchPrompts();
  }, [fetchPrompts]);

  const resetForm = () => {
    setName('');
    setRole('');
    setTask('');
    setConstraints('');
    setStructure('');
    setChangeSummary('');
  };

  const openCreate = () => {
    setEditing(null);
    resetForm();
    setModalOpen(true);
  };

  const openEdit = (p: PromptResponse) => {
    setEditing(p);
    setName(p.name);
    setRole(p.role);
    setTask(p.task);
    setConstraints(p.constraints);
    setStructure(p.structure);
    setModalOpen(true);
  };

  const handleSave = async () => {
    if (!name.trim()) return;
    setSaving(true);
    try {
      const payload = { name, role, task, constraints, structure };
      if (editing) {
        await updatePrompt(editing.id, {
          ...payload,
          ...(changeSummary ? { change_summary: changeSummary } : {}),
        });
        addToast('Prompt updated', 'success');
      } else {
        await createPrompt(payload);
        addToast('Prompt created', 'success');
      }
      setModalOpen(false);
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleDuplicate = (p: PromptResponse) =>
    once(`copy-${p.id}`, async () => {
      try {
        await createPrompt({
          name: `${p.name}-copy`,
          role: p.role,
          task: p.task,
          constraints: p.constraints,
          structure: p.structure,
          examples: p.examples,
        });
        addToast('Prompt duplicated', 'success');
      } catch (err) {
        addToast((err as Error).message, 'error');
      }
    });

  const handleDelete = async (id: string) => {
    const text = await usesOfPrompt(id).then((uses) => usedBy(namesOf(uses), 'They keep their text.'), () => NOT_CHECKED);
    if (!await askFirst({ title: 'Delete this prompt?', text, action: 'Delete', danger: true })) return;
    try {
      await deletePrompt(id);
      addToast('Prompt deleted', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  };

  return (
    <>
      <TopBar title="Prompts">
        {canBuild && <Button onClick={openCreate}><Plus size={16} /> New Prompt</Button>}
      </TopBar>

      <div className="flex-1 overflow-y-auto p-4 md:p-6">
        <div className="mb-4">
          <SearchInput value={search} onChange={setSearch} placeholder="Search prompts..." />
        </div>

        {loading && prompts.length === 0 && (
          <div className="flex items-center justify-center h-64">
            <Loader2 className="animate-spin text-accent-ink" size={32} />
          </div>
        )}

        <div className="overflow-x-auto">
          <table className="table-cards w-full text-sm text-left">
            <thead>
              <tr className="border-b border-line text-ink-subtle text-xs">
                <SortableHeader label="Name" sortKey="name" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                <SortableHeader label="Role" sortKey="role" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                <SortableHeader label="Execution Protocol" sortKey="task" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                <th className="py-3 px-4">Actions</th>
              </tr>
            </thead>
            <tbody>
              {sortedItems.map((p) => (
                <tr key={p.id} className="border-b border-line hover:bg-surface-sunken/60 transition-colors">
                  <td className="py-3 px-4 text-ink font-medium">{p.name}</td>
                  <td className="py-3 px-4 text-ink-muted max-w-[200px] truncate">{p.role}</td>
                  <td className="py-3 px-4 text-ink-muted max-w-[250px] truncate">{p.task}</td>
                  <td className="py-3 px-4">
                    <div className="flex gap-2">
                      <Button size="sm" variant="ghost" onClick={() => setUsesOpen(p)} title="Used by"><Network size={12} /></Button>
                      <Button size="sm" variant="ghost" onClick={() => setHistoryPrompt(p)} title="Version history"><History size={12} /></Button>
                      {canBuild && (
                        <>
                          <Button size="sm" variant="ghost" onClick={() => handleDuplicate(p)} disabled={busy.has(`copy-${p.id}`)} title="Duplicate prompt"><Copy size={12} /></Button>
                          <Button size="sm" variant="ghost" onClick={() => openEdit(p)} title="Edit prompt"><Edit2 size={12} /></Button>
                          <Button size="sm" variant="ghost" onClick={() => handleDelete(p.id)} title="Delete prompt"><Trash2 size={12} /></Button>
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {!loading && prompts.length === 0 && (
          <div className="flex flex-col items-center justify-center h-64">
            <p className="text-ink-muted mb-4">No prompts in the library yet.</p>
            {canBuild && <Button onClick={openCreate}><Plus size={16} /> Create Prompt</Button>}
          </div>
        )}
      </div>

      <Modal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title={editing ? 'Edit Prompt' : 'Create Prompt'}
        hasUnsavedInput={
          name !== (editing?.name ?? '') || role !== (editing?.role ?? '') || task !== (editing?.task ?? '')
          || constraints !== (editing?.constraints ?? '') || structure !== (editing?.structure ?? '')
        }
      >
        <div className="space-y-4">
          <Input
            label="Name"
            placeholder="Prompt name"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <TextArea
            label="Role"
            placeholder="e.g., You are the Research Specialist."
            value={role}
            onChange={(e) => setRole(e.target.value)}
            rows={3}
          />
          <TextArea
            label="Execution Protocol (SOP)"
            placeholder="Step-by-step execution instructions..."
            value={task}
            onChange={(e) => setTask(e.target.value)}
            rows={6}
          />
          <TextArea
            label="Constraints"
            placeholder="Anti-hallucination rules, reporting requirements..."
            value={constraints}
            onChange={(e) => setConstraints(e.target.value)}
            rows={4}
          />
          <TextArea
            label="Output Structure"
            placeholder="How the agent should format its response..."
            value={structure}
            onChange={(e) => setStructure(e.target.value)}
            rows={4}
          />
          {editing && (
            <Input
              label="Change Summary (optional)"
              placeholder="Briefly describe what changed..."
              value={changeSummary}
              onChange={(e) => setChangeSummary(e.target.value)}
            />
          )}
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" onClick={() => setModalOpen(false)}>Cancel</Button>
            <Button onClick={handleSave} disabled={!name.trim() || saving}>
              {saving ? 'Saving...' : editing ? 'Update' : 'Create'}
            </Button>
          </div>
        </div>
      </Modal>

      {usesOpen && (
        <UsedByModal
          name={usesOpen.name}
          load={() => usesOfPrompt(usesOpen.id)}
          note="Each keeps its own text. A change of this prompt reaches it when somebody updates it there."
          onClose={() => setUsesOpen(null)}
        />
      )}

      <VersionHistoryPanel
        open={!!historyPrompt}
        onClose={() => setHistoryPrompt(null)}
        entityType="prompt"
        entityId={historyPrompt?.id ?? ''}
        entityName={historyPrompt?.name ?? ''}
        onReverted={fetchPrompts}
      />
    </>
  );
}
