import { useEffect, useMemo, useState } from 'react';
import { useCanBuild } from '../hooks/useRole';
import { useNavigate } from 'react-router-dom';
import { useWorkflowStore } from '../stores/workflowStore';
import { useUIStore } from '../stores/uiStore';
import type { WorkflowSummary, PIIGuardConfig } from '../types/workflow';
import type { UpsertScheduleRequest, WorkflowSchedule } from '../types/schedule';
import * as workflowApi from '../api/workflows';
import * as scheduleApi from '../api/schedules';
import TopBar from '../components/layout/TopBar';
import CreateWorkflowModal from '../components/dashboard/CreateWorkflowModal';
import RenameWorkflowModal from '../components/dashboard/RenameWorkflowModal';
import GuardrailsModal from '../components/dashboard/GuardrailsModal';
import ScheduleModal from '../components/dashboard/ScheduleModal';
import ImportPreviewModal from '../components/exchange/ImportPreviewModal';
import ImportReportModal from '../components/exchange/ImportReportModal';
import Button from '../components/shared/Button';
import SearchInput from '../components/shared/SearchInput';
import RoutingLogsTable from '../components/dashboard/RoutingLogsTable';
import { useExchange } from '../hooks/useExchange';
import { Plus, Loader2, PenLine, ExternalLink, Trash2, Shield, Clock, Hash, Send, MessageSquare, Download, Upload, Sparkles } from 'lucide-react';
import { askFirst } from '../components/shared/askFirst';

const TRIGGER_SERVICE_META: Record<string, { icon: React.ReactNode; label: string }> = {
  chat: { icon: <MessageSquare size={14} />, label: 'Chat' },
  telegram: { icon: <Send size={14} />, label: 'Telegram' },
  slack: { icon: <Hash size={14} />, label: 'Slack' },
};

export default function DashboardPage() {
  const navigate = useNavigate();
  const workflows = useWorkflowStore((s) => s.workflows);
  const loading = useWorkflowStore((s) => s.loading);
  const error = useWorkflowStore((s) => s.error);
  const fetchWorkflows = useWorkflowStore((s) => s.fetchWorkflows);
  const createWorkflow = useWorkflowStore((s) => s.createWorkflow);
  const updateWorkflow = useWorkflowStore((s) => s.updateWorkflow);
  const deleteWorkflow = useWorkflowStore((s) => s.deleteWorkflow);
  const addToast = useUIStore((s) => s.addToast);

  const [search, setSearch] = useState('');
  const canBuild = useCanBuild();
  const [createOpen, setCreateOpen] = useState(false);
  const [renameTarget, setRenameTarget] = useState<WorkflowSummary | null>(null);
  const [guardrailTarget, setGuardrailTarget] = useState<WorkflowSummary | null>(null);
  const [scheduleTarget, setScheduleTarget] = useState<WorkflowSummary | null>(null);
  const [scheduleForTarget, setScheduleForTarget] = useState<WorkflowSchedule | null>(null);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());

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
    if (selectedIds.size === filteredWorkflows.length) {
      setSelectedIds(new Set());
    } else {
      setSelectedIds(new Set(filteredWorkflows.map((wf) => wf.id)));
    }
  };

  const handleExportSelected = async () => {
    await handleExport({ workflow_ids: Array.from(selectedIds), agent_ids: [] });
    setSelectedIds(new Set());
  };

  const handleImportDone = () => {
    closeReport();
    fetchWorkflows();
  };

  const filteredWorkflows = useMemo(() => {
    const q = search.toLowerCase().trim();
    if (!q) return workflows;
    return workflows.filter((wf) =>
      wf.name.toLowerCase().includes(q) ||
      (wf.description ?? '').toLowerCase().includes(q)
    );
  }, [workflows, search]);

  useEffect(() => {
    fetchWorkflows();
  }, [fetchWorkflows]);

  const handleCreate = async (name: string, description: string) => {
    try {
      await createWorkflow(name, description);
      addToast('Workflow created successfully', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  };

  const handleRename = async (name: string, description: string) => {
    if (!renameTarget) return;
    try {
      await updateWorkflow(renameTarget.id, name, description);
      addToast('Workflow renamed successfully', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  };

  const handleGuardrailsSave = async (config: PIIGuardConfig) => {
    if (!guardrailTarget) return;
    try {
      await workflowApi.updateGuardrails(guardrailTarget.id, config);
      await fetchWorkflows();
      addToast('Guardrails updated', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  };

  const handleDelete = async (id: string) => {
    if (!await askFirst({ title: 'Delete this workflow?', text: 'This cannot be undone.', action: 'Delete', danger: true })) return;
    try {
      await deleteWorkflow(id);
      addToast('Workflow deleted', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  };

  const openScheduleModal = async (wf: WorkflowSummary) => {
    setScheduleTarget(wf);
    try {
      const sched = await scheduleApi.getSchedule(wf.id);
      setScheduleForTarget(sched);
    } catch {
      setScheduleForTarget(null);
    }
  };

  const handleScheduleSave = async (data: UpsertScheduleRequest) => {
    if (!scheduleTarget) return;
    try {
      setScheduleForTarget(await scheduleApi.upsertSchedule(scheduleTarget.id, data));
      await fetchWorkflows();
      addToast('Schedule saved', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  };

  const handleScheduleDelete = async () => {
    if (!scheduleTarget) return;
    try {
      await scheduleApi.deleteSchedule(scheduleTarget.id);
      await fetchWorkflows();
      addToast('Schedule removed', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  };

  return (
    <>
      <TopBar title="Workflows">
        <div className="flex flex-wrap items-center gap-2">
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
              <Button variant="secondary" onClick={() => navigate('/workflows/planner')}>
                <Sparkles size={14} /> Plan with AI
              </Button>
              <Button onClick={() => setCreateOpen(true)}>
                <Plus size={16} /> New Workflow
              </Button>
            </>
          )}
        </div>
      </TopBar>

      <div className="flex-1 overflow-y-auto p-4 md:p-6">
        <div className="mb-4">
          <SearchInput value={search} onChange={setSearch} placeholder="Search workflows..." />
        </div>

        {loading && workflows.length === 0 && (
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
                <th className="py-3 px-2 w-8">
                  <input
                    type="checkbox"
                    checked={filteredWorkflows.length > 0 && selectedIds.size === filteredWorkflows.length}
                    onChange={toggleAll}
                    className="accent-accent"
                  />
                </th>
                <th className="py-3 px-4">Name</th>
                <th className="py-3 px-4">Description</th>
                <th className="py-3 px-4">Triggers</th>
                <th className="py-3 px-4">Nodes</th>
                <th className="py-3 px-4">Edges</th>
                <th className="py-3 px-4">Date Created</th>
                <th className="py-3 px-4">Actions</th>
              </tr>
            </thead>
            <tbody>
              {filteredWorkflows.map((wf) => (
                <tr key={wf.id} className="border-b border-line hover:bg-surface-sunken/60 transition-colors">
                  <td className="py-3 px-2 w-8">
                    <input
                      type="checkbox"
                      checked={selectedIds.has(wf.id)}
                      onChange={() => toggleSelected(wf.id)}
                      className="accent-accent"
                    />
                  </td>
                  <td className="py-3 px-4 text-ink font-medium">
                    <button
                      className="hover:text-accent-ink transition-colors text-left"
                      onClick={() => navigate(`/workflows/${wf.id}`)}
                    >
                      {wf.name}
                    </button>
                  </td>
                  <td className="py-3 px-4 text-ink-muted max-w-[300px] truncate">
                    {wf.description || 'No description'}
                  </td>
                  <td className="py-3 px-4">
                    {wf.triggers.length > 0 ? (
                      <div className="flex flex-col gap-1">
                        {wf.triggers.map((t, i) => {
                          const meta = TRIGGER_SERVICE_META[t.trigger_service];
                          return (
                            <span key={i} className="flex items-center gap-1.5 text-warning text-xs">
                              {meta?.icon ?? null}
                              <span>{meta?.label ?? t.trigger_service}</span>
                            </span>
                          );
                        })}
                      </div>
                    ) : (
                      <span className="text-ink-muted text-xs">None</span>
                    )}
                  </td>
                  <td className="py-3 px-4 text-ink-muted">{wf.node_count}</td>
                  <td className="py-3 px-4 text-ink-muted">{wf.edge_count}</td>
                  <td className="py-3 px-4 text-ink-muted">
                    {new Date(wf.created_at).toLocaleDateString()}
                  </td>
                  <td className="py-3 px-4">
                    <div className="flex gap-2">
                      {canBuild && (
                        <>
                          <Button size="sm" variant="ghost" onClick={() => setRenameTarget(wf)} title="Rename workflow">
                            <PenLine size={12} />
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => setGuardrailTarget(wf)}
                            title="PII Guardrails"
                            className={wf.pii_guard_config?.enabled ? 'text-success' : ''}
                          >
                            <Shield size={12} />
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => openScheduleModal(wf)}
                            title="Schedule"
                            className={wf.schedule_config?.enabled ? 'text-success' : ''}
                          >
                            <Clock size={12} />
                          </Button>
                        </>
                      )}
                      <Button size="sm" variant="ghost" onClick={() => navigate(`/workflows/${wf.id}`)} title="Open workflow">
                        <ExternalLink size={12} />
                      </Button>
                      {canBuild && (
                        <Button size="sm" variant="ghost" onClick={() => handleDelete(wf.id)} title="Delete workflow">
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

        {!loading && workflows.length === 0 && !error && (
          <div className="flex flex-col items-center justify-center h-64 text-center">
            <p className="text-ink-muted mb-4">No workflows yet. Create your first one.</p>
            {canBuild && (
              <Button onClick={() => setCreateOpen(true)}>
                <Plus size={16} /> Create Workflow
              </Button>
            )}
          </div>
        )}

        {canBuild && <RoutingLogsTable />}
      </div>

      <CreateWorkflowModal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreate={handleCreate}
      />

      <RenameWorkflowModal
        open={renameTarget !== null}
        onClose={() => setRenameTarget(null)}
        onRename={handleRename}
        initialName={renameTarget?.name ?? ''}
        initialDescription={renameTarget?.description ?? ''}
      />

      <GuardrailsModal
        open={guardrailTarget !== null}
        onClose={() => setGuardrailTarget(null)}
        onSave={handleGuardrailsSave}
        currentConfig={guardrailTarget?.pii_guard_config ?? null}
      />

      <ScheduleModal
        open={scheduleTarget !== null}
        onClose={() => {
          setScheduleTarget(null);
          setScheduleForTarget(null);
        }}
        onSave={handleScheduleSave}
        onDelete={handleScheduleDelete}
        currentSchedule={scheduleForTarget}
      />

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
