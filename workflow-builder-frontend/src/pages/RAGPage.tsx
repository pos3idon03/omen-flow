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

const STATUS_COLORS: Record<string, string> = {
  draft: 'text-spotify-silver',
  processing: 'text-spotify-yellow animate-pulse',
  ready: 'text-spotify-green',
  error: 'text-spotify-red',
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
    if (!confirm('Delete this knowledge graph? All data will be permanently removed.')) return;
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
            <Loader2 className="animate-spin text-spotify-green" size={32} />
          </div>
        )}

        {error && (
          <div className="bg-spotify-red/10 border border-spotify-red/30 rounded-lg p-4 mb-4">
            <p className="text-sm text-spotify-red">{error}</p>
          </div>
        )}

        <div className="overflow-x-auto">
          <table className="table-cards w-full text-sm text-left">
            <thead>
              <tr className="border-b border-spotify-gray text-spotify-lightgray text-xs uppercase tracking-wider">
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
                  className="border-b border-spotify-gray/50 hover:bg-spotify-gray/30 transition-colors"
                >
                  <td className="py-3 px-4 text-spotify-white font-medium">
                    <button
                      className="hover:text-spotify-green transition-colors text-left flex items-center gap-2"
                      onClick={() => navigate(`/rag/${store.id}`)}
                    >
                      {store.mode === 'vector'
                        ? <Database size={14} className="text-blue-400" />
                        : <Network size={14} className="text-spotify-green" />
                      }
                      {store.name}
                    </button>
                  </td>
                  <td className="py-3 px-4">
                    <span className={`text-xs font-medium capitalize px-2 py-0.5 rounded-full ${
                      store.mode === 'vector'
                        ? 'bg-blue-500/20 text-blue-300'
                        : 'bg-spotify-green/20 text-spotify-green'
                    }`}>
                      {store.mode === 'vector' ? 'Vector' : 'Graph'}
                    </span>
                  </td>
                  <td className="py-3 px-4 text-spotify-silver max-w-[300px] truncate">
                    {store.description || 'No description'}
                  </td>
                  <td className="py-3 px-4">
                    <span className={`text-xs font-medium capitalize ${STATUS_COLORS[store.status] || 'text-spotify-silver'}`}>
                      {store.status}
                    </span>
                  </td>
                  <td className="py-3 px-4 text-spotify-silver">{store.document_count}</td>
                  <td className="py-3 px-4 text-spotify-silver">{store.triple_count}</td>
                  <td className="py-3 px-4 text-spotify-silver">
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
            <Network size={48} className="text-spotify-lightgray mb-4" />
            <p className="text-spotify-silver mb-4">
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
            <label className="text-sm text-spotify-silver font-medium mb-2 block">Mode</label>
            <div className="grid grid-cols-2 gap-3">
              <button
                type="button"
                onClick={() => setMode('vector')}
                className={`flex flex-col items-center gap-2 p-4 rounded-lg border-2 transition-all text-left ${
                  mode === 'vector'
                    ? 'border-blue-400 bg-blue-500/10'
                    : 'border-spotify-gray hover:border-spotify-line'
                }`}
              >
                <Database size={24} className={mode === 'vector' ? 'text-blue-400' : 'text-spotify-lightgray'} />
                <span className="text-sm font-semibold text-spotify-white">Vector RAG</span>
                <span className="text-[11px] text-spotify-lightgray text-center leading-tight">
                  Semantic search over document chunks. Fast to set up.
                </span>
              </button>
              <button
                type="button"
                onClick={() => setMode('graph')}
                className={`flex flex-col items-center gap-2 p-4 rounded-lg border-2 transition-all text-left ${
                  mode === 'graph'
                    ? 'border-spotify-green bg-spotify-green/10'
                    : 'border-spotify-gray hover:border-spotify-line'
                }`}
              >
                <GitBranch size={24} className={mode === 'graph' ? 'text-spotify-green' : 'text-spotify-lightgray'} />
                <span className="text-sm font-semibold text-spotify-white">Graph RAG</span>
                <span className="text-[11px] text-spotify-lightgray text-center leading-tight">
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
