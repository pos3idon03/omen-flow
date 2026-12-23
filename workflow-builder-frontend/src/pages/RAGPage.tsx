import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useCanBuild } from '../hooks/useRole';
import { useRAGStore } from '../stores/ragStore';
import { useUIStore } from '../stores/uiStore';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import SearchInput from '../components/shared/SearchInput';
import SortableHeader from '../components/shared/SortableHeader';
import Modal from '../components/shared/Modal';
import Input from '../components/shared/Input';
import TextArea from '../components/shared/TextArea';
import { Plus, Loader2, ExternalLink, Trash2, Network, Database, GitBranch } from 'lucide-react';
import { useTableSort } from '../hooks/useTableSort';
import type { RAGStore, RAGStoreMode } from '../types/rag';
import { askFirst } from '../components/shared/askFirst';

const STATUS_COLORS: Record<string, string> = {
  draft: 'text-ink-muted',
  processing: 'text-warning animate-pulse',
  ready: 'text-success',
  error: 'text-danger',
};

export default function RAGPage() {
  const navigate = useNavigate();
  const canBuild = useCanBuild();
  const stores = useRAGStore((s) => s.stores);
  const loading = useRAGStore((s) => s.loading);
  const error = useRAGStore((s) => s.error);
  const fetchStores = useRAGStore((s) => s.fetchStores);
  const createStore = useRAGStore((s) => s.createStore);
  const deleteStore = useRAGStore((s) => s.deleteStore);
  const addToast = useUIStore((s) => s.addToast);

  const [search, setSearch] = useState('');
  const [createOpen, setCreateOpen] = useState(false);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [mode, setMode] = useState<RAGStoreMode>('graph');
  const [creating, setCreating] = useState(false);

  const filteredStores = useMemo(() => {
    const q = search.toLowerCase().trim();
    if (!q) return stores;
    return stores.filter((s) =>
      s.name.toLowerCase().includes(q) ||
      (s.description ?? '').toLowerCase().includes(q) ||
      s.status.toLowerCase().includes(q)
    );
  }, [stores, search]);

  const { sortedItems, sortKey, sortDirection, onSort } = useTableSort<RAGStore>({
    items: filteredStores,
    defaultSortKey: 'created_at',
    defaultDirection: 'desc',
  });

  useEffect(() => {
    fetchStores();
  }, [fetchStores]);

  const handleCreate = async () => {
    if (!name.trim() || creating) return;
    setCreating(true);
    try {
      const store = await createStore({ name: name.trim(), description, mode, config: {} });
      addToast(`${mode === 'graph' ? 'Knowledge graph' : 'Vector store'} created`, 'success');
      setCreateOpen(false);
      setName('');
      setDescription('');
      setMode('graph');
      navigate(`/rag/${store.id}`);
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setCreating(false);
    }
  };

  const handleDelete = async (id: string) => {
    if (!await askFirst({ title: 'Delete this knowledge graph?', text: 'All data will be permanently removed.', action: 'Delete', danger: true })) return;
    try {
      await deleteStore(id);
      addToast('Knowledge graph deleted', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  };

  return (
    <>
      <TopBar title="Knowledge Graphs">
        {canBuild && (
          <Button onClick={() => setCreateOpen(true)}>
            <Plus size={16} /> New Knowledge Graph
          </Button>
        )}
      </TopBar>

      <div className="flex-1 overflow-y-auto p-4 md:p-6">
        <div className="mb-4">
          <SearchInput value={search} onChange={setSearch} placeholder="Search knowledge graphs..." />
        </div>

        {loading && stores.length === 0 && (
          <div className="flex items-center justify-center h-64">
            <Loader2 className="animate-spin text-accent-ink" size={32} />
          </div>
        )}

        {error && (
          <div className="bg-danger-soft border border-danger/40 rounded-lg p-4 mb-4">
            <p className="text-sm text-danger">{error}</p>
          </div>
        )}

        <div className="overflow-x-auto">
          <table className="table-cards w-full text-sm text-left">
            <thead>
              <tr className="border-b border-line text-ink-subtle text-xs">
                <SortableHeader label="Name" sortKey="name" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                <SortableHeader label="Mode" sortKey="mode" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                <SortableHeader label="Description" sortKey="description" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                <SortableHeader label="Status" sortKey="status" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                <SortableHeader label="Documents" sortKey="document_count" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                <SortableHeader label="Triples" sortKey="triple_count" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                <SortableHeader label="Created" sortKey="created_at" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                <th className="py-3 px-4">Actions</th>
              </tr>
            </thead>
            <tbody>
              {sortedItems.map((store) => (
                <tr
                  key={store.id}
                  className="border-b border-line hover:bg-surface-sunken/60 transition-colors"
                >
                  <td className="py-3 px-4 text-ink font-medium">
                    <button
                      className="hover:text-accent-ink transition-colors text-left flex items-center gap-2"
                      onClick={() => navigate(`/rag/${store.id}`)}
                    >
                      {store.mode === 'vector'
                        ? <Database size={14} className="text-info" />
                        : <Network size={14} className="text-accent-ink" />
                      }
                      {store.name}
                    </button>
                  </td>
                  <td className="py-3 px-4">
                    <span className={`text-xs font-medium capitalize px-2 py-0.5 rounded-full ${
                      store.mode === 'vector'
                        ? 'bg-info-soft text-info'
                        : 'bg-accent-soft text-accent-ink'
                    }`}>
                      {store.mode === 'vector' ? 'Vector' : 'Graph'}
                    </span>
                  </td>
                  <td className="py-3 px-4 text-ink-muted max-w-[300px] truncate">
                    {store.description || 'No description'}
                  </td>
                  <td className="py-3 px-4">
                    <span className={`text-xs font-medium capitalize ${STATUS_COLORS[store.status] || 'text-ink-muted'}`}>
                      {store.status}
                    </span>
                  </td>
                  <td className="py-3 px-4 text-ink-muted">{store.document_count}</td>
                  <td className="py-3 px-4 text-ink-muted">{store.triple_count}</td>
                  <td className="py-3 px-4 text-ink-muted">
                    {store.created_at ? new Date(store.created_at).toLocaleDateString() : '-'}
                  </td>
                  <td className="py-3 px-4">
                    <div className="flex gap-2">
                      <Button size="sm" variant="ghost" aria-label={`Open ${store.name}`} onClick={() => navigate(`/rag/${store.id}`)}>
                        <ExternalLink size={12} />
                      </Button>
                      {canBuild && (
                        <Button size="sm" variant="ghost" aria-label={`Delete ${store.name}`} onClick={() => handleDelete(store.id)}>
                          <Trash2 size={12} />
                        </Button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {!loading && stores.length === 0 && !error && (
          <div className="flex flex-col items-center justify-center h-64 text-center">
            <Network size={48} className="text-ink-subtle mb-4" />
            <p className="text-ink-muted mb-4">
              No knowledge bases yet.{canBuild && ' Create your first Vector or Graph RAG store.'}
            </p>
            {canBuild && (
              <Button onClick={() => setCreateOpen(true)}>
                <Plus size={16} /> Create Knowledge Graph
              </Button>
            )}
          </div>
        )}
      </div>

      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="Create Knowledge Base"
        hasUnsavedInput={!!(name.trim() || description.trim())}
      >
        <div className="space-y-4">
          {/* Mode selector */}
          <div>
            <label className="text-sm text-ink-muted font-medium mb-2 block">Mode</label>
            <div className="grid grid-cols-2 gap-3">
              <button
                type="button"
                onClick={() => setMode('vector')}
                className={`flex flex-col items-center gap-2 p-4 rounded-md border-2 transition-all text-left ${
                  mode === 'vector'
                    ? 'border-info bg-info-soft'
                    : 'border-line hover:border-line-strong'
                }`}
              >
                <Database size={24} className={mode === 'vector' ? 'text-info' : 'text-ink-subtle'} />
                <span className="text-sm font-semibold text-ink">Vector RAG</span>
                <span className="text-xs text-ink-subtle text-center leading-tight">
                  Semantic search over document chunks. Fast to set up.
                </span>
              </button>
              <button
                type="button"
                onClick={() => setMode('graph')}
                className={`flex flex-col items-center gap-2 p-4 rounded-md border-2 transition-all text-left ${
                  mode === 'graph'
                    ? 'border-accent bg-accent-soft'
                    : 'border-line hover:border-line-strong'
                }`}
              >
                <GitBranch size={24} className={mode === 'graph' ? 'text-accent-ink' : 'text-ink-subtle'} />
                <span className="text-sm font-semibold text-ink">Graph RAG</span>
                <span className="text-xs text-ink-subtle text-center leading-tight">
                  Knowledge graph with entities and relationships for structured reasoning.
                </span>
              </button>
            </div>
          </div>

          <Input
            label="Name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g. Company Knowledge Base"
          />
          <TextArea
            label="Description"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="What kind of knowledge will this store contain?"
            rows={3}
          />
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" onClick={() => setCreateOpen(false)}>
              Cancel
            </Button>
            <Button onClick={handleCreate} disabled={!name.trim() || creating}>
              {creating ? 'Creating...' : 'Create'}
            </Button>
          </div>
        </div>
      </Modal>
    </>
  );
}
