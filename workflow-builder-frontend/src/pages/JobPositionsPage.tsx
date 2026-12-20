import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useCanBuild } from '../hooks/useRole';
import { useJobPositionStore } from '../stores/jobPositionStore';
import { useDepartmentStore } from '../stores/departmentStore';
import { useUIStore } from '../stores/uiStore';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import SearchInput from '../components/shared/SearchInput';
import SortableHeader from '../components/shared/SortableHeader';
import Modal from '../components/shared/Modal';
import Input from '../components/shared/Input';
import TextArea from '../components/shared/TextArea';
import Select from '../components/shared/Select';
import SaveError from '../components/shared/SaveError';
import { Plus, Loader2, ExternalLink, Trash2, Briefcase } from 'lucide-react';
import IconPicker, { getJobIcon } from '../components/shared/IconPicker';
import { useTableSort } from '../hooks/useTableSort';
import type { JobPosition } from '../types/jobPosition';

export default function JobPositionsPage() {
  const navigate = useNavigate();
  const canBuild = useCanBuild();
  const jobPositions = useJobPositionStore((s) => s.jobPositions);
  const loading = useJobPositionStore((s) => s.loading);
  const error = useJobPositionStore((s) => s.error);
  const fetchJobPositions = useJobPositionStore((s) => s.fetchJobPositions);
  const createJobPosition = useJobPositionStore((s) => s.createJobPosition);
  const deleteJobPosition = useJobPositionStore((s) => s.deleteJobPosition);
  const departments = useDepartmentStore((s) => s.departments);
  const fetchDepartments = useDepartmentStore((s) => s.fetchDepartments);
  const addToast = useUIStore((s) => s.addToast);

  const [search, setSearch] = useState('');
  const [createOpen, setCreateOpen] = useState(false);
  const [newName, setNewName] = useState('');
  const [newDesc, setNewDesc] = useState('');
  const [newDeptId, setNewDeptId] = useState('');
  const [newIcon, setNewIcon] = useState('Briefcase');
  const [newIconColor, setNewIconColor] = useState('bg-slate-500');
  const [creating, setCreating] = useState(false);
  const [saveError, setSaveError] = useState('');

  const filtered = useMemo(() => {
    const q = search.toLowerCase().trim();
    if (!q) return jobPositions;
    return jobPositions.filter(
      (jp) =>
        jp.name.toLowerCase().includes(q) ||
        jp.description.toLowerCase().includes(q) ||
        (jp.department_name ?? '').toLowerCase().includes(q),
    );
  }, [jobPositions, search]);

  const sortAccessors = useMemo<Record<string, (jp: JobPosition) => number>>(
    () => ({
      workflows: (jp) => jp.workflows.length,
      agents: (jp) => jp.agents.length,
    }),
    [],
  );

  const { sortedItems, sortKey, sortDirection, onSort } = useTableSort<JobPosition>({
    items: filtered,
    defaultSortKey: 'created_at',
    defaultDirection: 'desc',
    accessors: sortAccessors,
  });

  useEffect(() => {
    fetchJobPositions();
    fetchDepartments();
  }, [fetchJobPositions, fetchDepartments]);

  const openCreate = () => {
    setSaveError('');
    setCreateOpen(true);
  };

  const handleCreate = async () => {
    if (!newName.trim()) return;
    setCreating(true);
    setSaveError('');
    try {
      const jp = await createJobPosition({
        name: newName.trim(),
        description: newDesc.trim(),
        department_id: newDeptId || null,
        icon: newIcon,
        icon_color: newIconColor,
      });
      addToast('Job position created', 'success');
      setCreateOpen(false);
      setNewName('');
      setNewDesc('');
      setNewDeptId('');
      setNewIcon('Briefcase');
      setNewIconColor('bg-slate-500');
      navigate(`/job-positions/${jp.id}`);
    } catch (err) {
      setSaveError((err as Error).message);
    } finally {
      setCreating(false);
    }
  };

  const handleDelete = async (id: string) => {
    if (!confirm('Delete this job position? This cannot be undone.')) return;
    try {
      await deleteJobPosition(id);
      addToast('Job position deleted', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  };

  return (
    <>
      <TopBar title="Job Positions">
        {canBuild && (
          <Button onClick={openCreate}>
            <Plus size={16} /> Create Job Position
          </Button>
        )}
      </TopBar>

      <div className="flex-1 overflow-y-auto p-4 md:p-6">
        <div className="mb-4">
          <SearchInput
            value={search}
            onChange={setSearch}
            placeholder="Search job positions..."
          />
        </div>

        {loading && jobPositions.length === 0 && (
          <div className="flex items-center justify-center h-64">
            <Loader2 className="animate-spin text-spotify-green" size={32} />
          </div>
        )}

        {error && (
          <div className="bg-spotify-red/10 border border-spotify-red/30 rounded-lg p-4 mb-4">
            <p className="text-sm text-spotify-red">{error}</p>
          </div>
        )}

        {!loading && jobPositions.length > 0 && (
          <div className="overflow-x-auto">
            <table className="table-cards w-full text-sm text-left">
              <thead>
                <tr className="border-b border-spotify-gray text-spotify-lightgray text-xs uppercase tracking-wider">
                  <SortableHeader label="Name" sortKey="name" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                  <SortableHeader label="Description" sortKey="description" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                  <SortableHeader label="Department" sortKey="department_name" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                  <SortableHeader label="Workflows" sortKey="workflows" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                  <SortableHeader label="Agents" sortKey="agents" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                  <SortableHeader label="Created" sortKey="created_at" activeSortKey={sortKey} direction={sortDirection} onSort={onSort} />
                  <th className="py-3 px-4">Actions</th>
                </tr>
              </thead>
              <tbody>
                {sortedItems.map((jp) => (
                  <tr
                    key={jp.id}
                    className="border-b border-spotify-gray/50 hover:bg-spotify-gray/30 transition-colors"
                  >
                    <td className="py-3 px-4 text-spotify-white font-medium">
                      {(() => {
                        const RowIcon = getJobIcon(jp.icon);
                        return (
                          <button
                            className="hover:text-spotify-green transition-colors text-left flex items-center gap-3"
                            onClick={() => navigate(`/job-positions/${jp.id}`)}
                          >
                            <div className={`w-8 h-8 rounded-full ${jp.icon_color || 'bg-slate-500'} flex items-center justify-center shrink-0`}>
                              <RowIcon size={14} className="text-white" />
                            </div>
                            {jp.name}
                          </button>
                        );
                      })()}
                    </td>
                    <td className="py-3 px-4 text-spotify-silver max-w-[300px] truncate">
                      {jp.description || 'No description'}
                    </td>
                    <td className="py-3 px-4 text-spotify-silver">
                      {jp.department_name || '—'}
                    </td>
                    <td className="py-3 px-4">
                      <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-spotify-green/15 text-spotify-green border border-spotify-green/30">
                        {jp.workflows.length}
                      </span>
                    </td>
                    <td className="py-3 px-4">
                      <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-blue-500/15 text-blue-400 border border-blue-500/30">
                        {jp.agents.length}
                      </span>
                    </td>
                    <td className="py-3 px-4 text-spotify-silver">
                      {jp.created_at
                        ? new Date(jp.created_at).toLocaleDateString()
                        : '—'}
                    </td>
                    <td className="py-3 px-4">
                      <div className="flex gap-2">
                        <Button
                          size="sm"
                          variant="ghost"
                          aria-label={`Open ${jp.name}`}
                          onClick={() => navigate(`/job-positions/${jp.id}`)}
                        >
                          <ExternalLink size={12} />
                        </Button>
                        {canBuild && (
                          <Button
                            size="sm"
                            variant="ghost"
                            aria-label={`Delete ${jp.name}`}
                            onClick={() => handleDelete(jp.id)}
                          >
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
        )}

        {!loading && jobPositions.length === 0 && !error && (
          <div className="flex flex-col items-center justify-center h-64 text-center">
            <Briefcase size={48} className="text-spotify-gray mb-4" />
            <p className="text-spotify-silver mb-4">
              No job positions yet.{canBuild && ' Create your first job position.'}
            </p>
            {canBuild && (
              <Button onClick={openCreate}>
                <Plus size={16} /> Create Job Position
              </Button>
            )}
          </div>
        )}
      </div>

      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="Create Job Position"
      >
        <div className="flex flex-col gap-4">
          <IconPicker
            label="Icon"
            value={newIcon}
            color={newIconColor}
            onChange={(newIconVal, newColorVal) => {
              setNewIcon(newIconVal);
              setNewIconColor(newColorVal);
            }}
          />
          <Input
            label="Name"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            placeholder="e.g. Senior Developer"
            autoFocus
          />
          <TextArea
            label="Description"
            value={newDesc}
            onChange={(e) => setNewDesc(e.target.value)}
            placeholder="Responsibilities and scope..."
            rows={3}
          />
          <Select
            label="Department"
            value={newDeptId}
            onChange={(e) => setNewDeptId(e.target.value)}
            options={[
              { value: '', label: '-- No Department --' },
              ...departments.map((d) => ({ value: d.id, label: d.name })),
            ]}
          />
          <SaveError text={saveError} />
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="secondary" onClick={() => setCreateOpen(false)}>
              Cancel
            </Button>
            <Button
              onClick={handleCreate}
              disabled={!newName.trim() || creating}
            >
              {creating ? (
                <Loader2 size={14} className="animate-spin" />
              ) : (
                <Plus size={14} />
              )}
              Create
            </Button>
          </div>
        </div>
      </Modal>
    </>
  );
}
