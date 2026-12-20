import { useEffect, useState, useCallback } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { useCanBuild } from '../hooks/useRole';
import { useUIStore } from '../stores/uiStore';
import { useDepartmentStore } from '../stores/departmentStore';
import { useWorkflowStore } from '../stores/workflowStore';
import { useAgentStore } from '../stores/agentStore';
import * as jobPositionApi from '../api/jobPositions';
import type { JobPosition } from '../types/jobPosition';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import Input from '../components/shared/Input';
import TextArea from '../components/shared/TextArea';
import Select from '../components/shared/Select';
import NeedsBuilderRole from '../components/shared/NeedsBuilderRole';
import SaveError from '../components/shared/SaveError';
import { ArrowLeft, Loader2, Save, Plus, X } from 'lucide-react';
import IconPicker from '../components/shared/IconPicker';

type Tab = 'general' | 'workflows' | 'agents';

export default function JobPositionEditorPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const canBuild = useCanBuild();
  const addToast = useUIStore((s) => s.addToast);
  const departments = useDepartmentStore((s) => s.departments);
  const fetchDepartments = useDepartmentStore((s) => s.fetchDepartments);
  const workflows = useWorkflowStore((s) => s.workflows);
  const fetchWorkflows = useWorkflowStore((s) => s.fetchWorkflows);
  const agents = useAgentStore((s) => s.agents);
  const fetchAgents = useAgentStore((s) => s.fetchAgents);

  const [position, setPosition] = useState<JobPosition | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState('');
  const [tab, setTab] = useState<Tab>('general');

  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [departmentId, setDepartmentId] = useState('');
  const [icon, setIcon] = useState('Briefcase');
  const [iconColor, setIconColor] = useState('bg-slate-500');
  const [allocatedWorkflowIds, setAllocatedWorkflowIds] = useState<string[]>([]);
  const [allocatedAgentIds, setAllocatedAgentIds] = useState<string[]>([]);

  useEffect(() => {
    fetchDepartments();
    fetchWorkflows();
    fetchAgents();
  }, [fetchDepartments, fetchWorkflows, fetchAgents]);

  useEffect(() => {
    if (!id) return;
    let left = false;
    setLoading(true);
    jobPositionApi
      .getJobPosition(id)
      .then((jp) => {
        if (left) return;
        setPosition(jp);
        setName(jp.name);
        setDescription(jp.description);
        setDepartmentId(jp.department_id || '');
        setIcon(jp.icon || 'Briefcase');
        setIconColor(jp.icon_color || 'bg-slate-500');
        setAllocatedWorkflowIds(jp.workflows.map((w) => w.id));
        setAllocatedAgentIds(jp.agents.map((a) => a.id));
      })
      .catch((err) => {
        if (left) return;
        addToast((err as Error).message, 'error');
        navigate('/job-positions');
      })
      .finally(() => { if (!left) setLoading(false); });
    return () => { left = true; };
  }, [id, addToast, navigate]);

  const handleSave = useCallback(async () => {
    if (!id || !name.trim()) return;
    setSaving(true);
    setSaveError('');
    try {
      await jobPositionApi.updateJobPosition(id, {
        name: name.trim(),
        description: description.trim(),
        department_id: departmentId || null,
        icon,
        icon_color: iconColor,
      });
      addToast('Job position saved', 'success');
    } catch (err) {
      setSaveError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }, [id, name, description, departmentId, icon, iconColor, addToast]);

  const handleSaveWorkflows = useCallback(async () => {
    if (!id) return;
    setSaving(true);
    try {
      await jobPositionApi.setPositionWorkflows(id, {
        workflow_ids: allocatedWorkflowIds,
      });
      addToast('Workflows updated', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setSaving(false);
    }
  }, [id, allocatedWorkflowIds, addToast]);

  const handleSaveAgents = useCallback(async () => {
    if (!id) return;
    setSaving(true);
    try {
      await jobPositionApi.setPositionAgents(id, {
        agent_ids: allocatedAgentIds,
      });
      addToast('Agents updated', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setSaving(false);
    }
  }, [id, allocatedAgentIds, addToast]);

  const addWorkflow = (wfId: string) => {
    if (!allocatedWorkflowIds.includes(wfId)) {
      setAllocatedWorkflowIds([...allocatedWorkflowIds, wfId]);
    }
  };

  const removeWorkflow = (wfId: string) => {
    setAllocatedWorkflowIds(allocatedWorkflowIds.filter((id) => id !== wfId));
  };

  const addAgent = (agentId: string) => {
    if (!allocatedAgentIds.includes(agentId)) {
      setAllocatedAgentIds([...allocatedAgentIds, agentId]);
    }
  };

  const removeAgent = (agentId: string) => {
    setAllocatedAgentIds(allocatedAgentIds.filter((id) => id !== agentId));
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center h-full">
        <Loader2 className="animate-spin text-spotify-green" size={32} />
      </div>
    );
  }

  if (!position) return null;

  const tabs: { key: Tab; label: string }[] = [
    { key: 'general', label: 'General' },
    { key: 'workflows', label: 'Workflows' },
    { key: 'agents', label: 'Agents' },
  ];

  const availableWorkflows = workflows.filter(
    (wf) => !allocatedWorkflowIds.includes(wf.id),
  );
  const availableAgents = agents.filter(
    (a) => !allocatedAgentIds.includes(a.id),
  );

  return (
    <>
      <TopBar title={position.name}>
        <Button variant="ghost" onClick={() => navigate('/job-positions')}>
          <ArrowLeft size={16} /> Back
        </Button>
      </TopBar>

      <div className="flex-1 overflow-y-auto p-4 md:p-6">
        <div className="max-w-3xl mx-auto">
          <div className="flex gap-1 border-b border-spotify-gray mb-6">
            {tabs.map((t) => (
              <button
                key={t.key}
                onClick={() => setTab(t.key)}
                className={`px-4 py-2 text-sm font-medium transition-colors border-b-2 -mb-px ${
                  tab === t.key
                    ? 'border-spotify-green text-spotify-white'
                    : 'border-transparent text-spotify-silver hover:text-spotify-white'
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>

          {tab === 'general' && (
            <div className="space-y-4">
              {canBuild && (
                <IconPicker
                  label="Icon"
                  value={icon}
                  color={iconColor}
                  onChange={(newIcon, newColor) => {
                    setIcon(newIcon);
                    setIconColor(newColor);
                  }}
                />
              )}
              <Input
                label="Name"
                placeholder="Job position title"
                value={name}
                onChange={(e) => setName(e.target.value)}
                readOnly={!canBuild}
              />
              <TextArea
                label="Description"
                placeholder="Responsibilities and scope..."
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                readOnly={!canBuild}
                rows={4}
              />
              <Select
                label="Department"
                value={departmentId}
                onChange={(e) => setDepartmentId(e.target.value)}
                disabled={!canBuild}
                options={[
                  { value: '', label: '-- No Department --' },
                  ...departments.map((d) => ({ value: d.id, label: d.name })),
                ]}
              />
              <SaveError text={saveError} />
              <div className="flex justify-end pt-4">
                {canBuild ? (
                  <Button onClick={handleSave} disabled={saving || !name.trim()}>
                    {saving ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />}
                    Save
                  </Button>
                ) : (
                  <NeedsBuilderRole />
                )}
              </div>
            </div>
          )}

          {tab === 'workflows' && (
            <div className="space-y-4">
              {canBuild && (
                <div className="flex items-center gap-2">
                  <select
                    aria-label="Add a workflow"
                    className="flex-1 px-3 py-2 rounded-md bg-spotify-darkgray border border-spotify-gray text-spotify-white text-sm"
                    defaultValue=""
                    onChange={(e) => {
                      if (e.target.value) {
                        addWorkflow(e.target.value);
                        e.target.value = '';
                      }
                    }}
                  >
                    <option value="" disabled>
                      Add a workflow...
                    </option>
                    {availableWorkflows.map((wf) => (
                      <option key={wf.id} value={wf.id}>
                        {wf.name}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {allocatedWorkflowIds.length === 0 ? (
                <p className="text-spotify-silver text-sm py-8 text-center">
                  No workflows allocated.{canBuild && ' Use the dropdown above to add workflows.'}
                </p>
              ) : (
                <div className="space-y-2">
                  {allocatedWorkflowIds.map((wfId) => {
                    const wf = workflows.find((w) => w.id === wfId);
                    return (
                      <div
                        key={wfId}
                        className="flex items-center justify-between px-4 py-3 rounded-lg bg-spotify-darkgray border border-spotify-gray"
                      >
                        <div>
                          <p className="text-sm text-spotify-white font-medium">
                            {wf?.name ?? wfId}
                          </p>
                          {wf?.description && (
                            <p className="text-xs text-spotify-silver mt-0.5 truncate max-w-md">
                              {wf.description}
                            </p>
                          )}
                        </div>
                        {canBuild && (
                          <button
                            aria-label={`Remove ${wf?.name ?? wfId}`}
                            onClick={() => removeWorkflow(wfId)}
                            className="text-spotify-silver hover:text-spotify-red transition-colors"
                          >
                            <X size={16} />
                          </button>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}

              <div className="flex justify-end pt-4">
                {canBuild ? (
                  <Button onClick={handleSaveWorkflows} disabled={saving}>
                    {saving ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />}
                    Save Workflows
                  </Button>
                ) : (
                  <NeedsBuilderRole />
                )}
              </div>
            </div>
          )}

          {tab === 'agents' && (
            <div className="space-y-4">
              {canBuild && (
                <div className="flex items-center gap-2">
                  <select
                    aria-label="Add an agent"
                    className="flex-1 px-3 py-2 rounded-md bg-spotify-darkgray border border-spotify-gray text-spotify-white text-sm"
                    defaultValue=""
                    onChange={(e) => {
                      if (e.target.value) {
                        addAgent(e.target.value);
                        e.target.value = '';
                      }
                    }}
                  >
                    <option value="" disabled>
                      Add an agent...
                    </option>
                    {availableAgents.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.name}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {allocatedAgentIds.length === 0 ? (
                <p className="text-spotify-silver text-sm py-8 text-center">
                  No agents allocated.{canBuild && ' Use the dropdown above to add agents.'}
                </p>
              ) : (
                <div className="space-y-2">
                  {allocatedAgentIds.map((agId) => {
                    const ag = agents.find((a) => a.id === agId);
                    return (
                      <div
                        key={agId}
                        className="flex items-center justify-between px-4 py-3 rounded-lg bg-spotify-darkgray border border-spotify-gray"
                      >
                        <div>
                          <p className="text-sm text-spotify-white font-medium">
                            {ag?.name ?? agId}
                          </p>
                          {ag?.description && (
                            <p className="text-xs text-spotify-silver mt-0.5 truncate max-w-md">
                              {ag.description}
                            </p>
                          )}
                        </div>
                        {canBuild && (
                          <button
                            aria-label={`Remove ${ag?.name ?? agId}`}
                            onClick={() => removeAgent(agId)}
                            className="text-spotify-silver hover:text-spotify-red transition-colors"
                          >
                            <X size={16} />
                          </button>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}

              <div className="flex justify-end pt-4">
                {canBuild ? (
                  <Button onClick={handleSaveAgents} disabled={saving}>
                    {saving ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />}
                    Save Agents
                  </Button>
                ) : (
                  <NeedsBuilderRole />
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </>
  );
}
