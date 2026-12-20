import { useEffect, useMemo, useState } from 'react';
import { Loader2, Plus } from 'lucide-react';
import { useCanBuild } from '../hooks/useRole';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import SearchInput from '../components/shared/SearchInput';
import LLMVendorModal from '../components/llm-vendors/LLMVendorModal';
import LLMVendorsTable from '../components/llm-vendors/LLMVendorsTable';
import { useLLMVendorsStore } from '../stores/llmVendorsStore';
import { useUIStore } from '../stores/uiStore';
import { useTableSort } from '../hooks/useTableSort';
import type { CreateLLMVendorRequest, LLMVendorResponse } from '../types/llmVendors';

export default function LLMVendorsPage() {
  const vendors = useLLMVendorsStore((s) => s.vendors);
  const loading = useLLMVendorsStore((s) => s.loading);
  const error = useLLMVendorsStore((s) => s.error);
  const fetchVendors = useLLMVendorsStore((s) => s.fetchVendors);
  const createVendor = useLLMVendorsStore((s) => s.createVendor);
  const updateVendor = useLLMVendorsStore((s) => s.updateVendor);
  const deleteVendor = useLLMVendorsStore((s) => s.deleteVendor);
  const addToast = useUIStore((s) => s.addToast);

  const canBuild = useCanBuild();

  const [search, setSearch] = useState('');
  const [modalOpen, setModalOpen] = useState(false);
  const [editingVendor, setEditingVendor] = useState<LLMVendorResponse | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState('');

  const filteredVendors = useMemo(() => {
    const q = search.toLowerCase().trim();
    if (!q) return vendors;
    return vendors.filter((v) =>
      v.vendor_name.toLowerCase().includes(q) ||
      v.model_name.toLowerCase().includes(q)
    );
  }, [vendors, search]);

  const { sortedItems, sortKey, sortDirection, onSort } = useTableSort<LLMVendorResponse>({
    items: filteredVendors,
    defaultSortKey: 'vendor_name',
    defaultDirection: 'asc',
  });

  useEffect(() => {
    fetchVendors();
  }, [fetchVendors]);

  const openCreate = () => {
    setEditingVendor(null);
    setSaveError('');
    setModalOpen(true);
  };

  const openEdit = (vendor: LLMVendorResponse) => {
    setEditingVendor(vendor);
    setSaveError('');
    setModalOpen(true);
  };

  const handleSave = async (request: CreateLLMVendorRequest) => {
    setSaving(true);
    setSaveError('');
    try {
      if (editingVendor) {
        await updateVendor(editingVendor.id, request);
        addToast('LLM vendor updated', 'success');
      } else {
        await createVendor(request);
        addToast('LLM vendor created', 'success');
      }
      setModalOpen(false);
    } catch (err) {
      setSaveError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (vendor: LLMVendorResponse) => {
    const confirmed = window.confirm(
      `Delete ${vendor.vendor_name} / ${vendor.model_name}?`,
    );
    if (!confirmed) {
      return;
    }

    try {
      await deleteVendor(vendor.id);
      addToast('LLM vendor deleted', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  };

  return (
    <>
      <TopBar title="LLM Vendors">
        {canBuild && (
          <Button onClick={openCreate}>
            <Plus size={16} />
            New Vendor
          </Button>
        )}
      </TopBar>

      <div className="flex-1 overflow-y-auto p-4 md:p-6">
        <div className="mb-4">
          <SearchInput value={search} onChange={setSearch} placeholder="Search vendors..." />
        </div>

        {loading && vendors.length === 0 && (
          <div className="flex items-center justify-center h-64">
            <Loader2 className="animate-spin text-spotify-green" size={32} />
          </div>
        )}

        {error && (
          <div className="bg-spotify-red/10 border border-spotify-red/30 rounded-lg p-4 mb-6">
            <p className="text-sm text-spotify-red">{error}</p>
          </div>
        )}

        {!loading && filteredVendors.length > 0 && (
          <LLMVendorsTable
            vendors={sortedItems}
            onEdit={openEdit}
            onDelete={handleDelete}
            sortKey={sortKey}
            sortDirection={sortDirection}
            onSort={onSort}
          />
        )}

        {!loading && vendors.length === 0 && !error && (
          <div className="flex flex-col items-center justify-center h-64">
            <p className="text-spotify-silver mb-4">No LLM vendors configured yet.</p>
            {canBuild && (
              <Button onClick={openCreate}>
                <Plus size={16} />
                Add Vendor
              </Button>
            )}
          </div>
        )}
      </div>

      <LLMVendorModal
        open={modalOpen}
        vendor={editingVendor}
        saving={saving}
        saveError={saveError}
        onClose={() => setModalOpen(false)}
        onSave={handleSave}
      />
    </>
  );
}
