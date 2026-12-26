import { useEffect, useState, useCallback } from 'react';
import { useParams, useNavigate, useSearchParams } from 'react-router-dom';
import { useWorkflowStore } from '../stores/workflowStore';
import { useUIStore } from '../stores/uiStore';
import { useCanBuild } from '../hooks/useRole';
import { updateNode } from '../api/nodes';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import WorkflowNodeConfigTabs from '../components/editor/WorkflowNodeConfigTabs';
import NodeTestPanel from '../components/modals/NodeTestPanel';
import type { NodeResponse } from '../types/node';
import { NODE_TYPE_LABELS } from '../types/node';
import { ArrowLeft, Loader2, GripHorizontal } from 'lucide-react';

export default function WorkflowNodeEditorPage() {
  const { workflowId, nodeId } = useParams<{ workflowId: string; nodeId: string }>();
  const navigate = useNavigate();
  const [search] = useSearchParams();
  const addToast = useUIStore((s) => s.addToast);
  const canBuild = useCanBuild();

  const currentWorkflow = useWorkflowStore((s) => s.currentWorkflow);
  const fetchWorkflow = useWorkflowStore((s) => s.fetchWorkflow);
  const error = useWorkflowStore((s) => s.error);

  const [node, setNode] = useState<NodeResponse | null>(null);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [config, setConfig] = useState<Record<string, unknown>>({});
  const [departmentId, setDepartmentId] = useState('');
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState('');

  const [splitPercent, setSplitPercent] = useState(66);
  const [dragging, setDragging] = useState(false);

  useEffect(() => {
    if (!workflowId) return;
    if (useWorkflowStore.getState().currentWorkflow?.id !== workflowId) fetchWorkflow(workflowId);
  }, [workflowId, fetchWorkflow]);

  useEffect(() => {
    if (!currentWorkflow || currentWorkflow.id !== workflowId || !nodeId) return;
    const found = currentWorkflow.nodes.find((n) => n.id === nodeId);
    if (!found) {
      addToast('Node not found', 'error');
      navigate(`/workflows/${workflowId}`);
      return;
    }
    setNode(found);
    setName(found.name);
    setDescription(found.description);
    setDepartmentId(found.department_id || '');

    const cfg: Record<string, unknown> = { ...found.config };
    // Never had an effect and has no settings any more: the next save drops it.
    delete cfg.gate_config;
    // The server saves no other kind of Decision any more, and the form shows an old one as "By rule".
    if (found.node_type === 'router' && cfg.router_type !== 'decision') cfg.router_type = 'rule';
    setConfig(cfg);
  }, [currentWorkflow, nodeId, workflowId, navigate, addToast]);

  const handleSave = useCallback(async (latest: Record<string, unknown> = config) => {
    if (!workflowId || !nodeId || !name.trim()) return;
    setSaving(true);
    setSaveError('');
    try {
      await updateNode(workflowId, nodeId, {
        name: name.trim(),
        description: description.trim(),
        config: latest,
        department_id: departmentId || null,
      });
      await fetchWorkflow(workflowId);
      addToast(`Node "${name.trim()}" updated`, 'success');
    } catch (err) {
      setSaveError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }, [workflowId, nodeId, name, description, config, departmentId, fetchWorkflow, addToast]);

  const handleMouseDown = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    setDragging(true);
  }, []);

  useEffect(() => {
    if (!dragging) return;
    const handleMouseMove = (e: MouseEvent) => {
      const container = document.getElementById('node-editor-container');
      if (!container) return;
      const rect = container.getBoundingClientRect();
      const pct = ((e.clientY - rect.top) / rect.height) * 100;
      setSplitPercent(Math.min(85, Math.max(30, pct)));
    };
    const handleMouseUp = () => setDragging(false);
    document.addEventListener('mousemove', handleMouseMove);
    document.addEventListener('mouseup', handleMouseUp);
    return () => {
      document.removeEventListener('mousemove', handleMouseMove);
      document.removeEventListener('mouseup', handleMouseUp);
    };
  }, [dragging]);

  if (!currentWorkflow || !node) {
    return (
      <>
        <TopBar title="Node Editor" />
        <div className="flex items-center justify-center h-64">
          {error ? (
            <p role="alert" className="text-ink-muted">{error}</p>
          ) : (
            <Loader2 className="animate-spin text-accent-ink" size={32} />
          )}
        </div>
      </>
    );
  }

  const isAgent = node.node_type === 'agent';
  const steps = new Set(currentWorkflow.nodes.filter((n) => n.node_type !== 'end').map((n) => n.id));
  const hasPlainArrow = currentWorkflow.edges.some(
    (e) => e.source_id === node.id && steps.has(e.target_id) && e.condition !== 'approved' && e.condition !== 'rejected',
  );
  const typeLabel = NODE_TYPE_LABELS[node.node_type] || node.node_type;

  return (
    <>
      <TopBar title={`${name || typeLabel} — ${currentWorkflow?.name || 'Workflow'}`}>
        <Button variant="ghost" size="sm" onClick={() => navigate(`/workflows/${workflowId}`)}>
          <ArrowLeft size={14} /> Back to Workflow
        </Button>
      </TopBar>

      <div className="flex-1 flex overflow-hidden">
        <div
          id="node-editor-container"
          className="flex-1 flex flex-col overflow-hidden"
          style={{ userSelect: dragging ? 'none' : 'auto' }}
        >
          {isAgent && canBuild ? (
            <>
              <div
                className="overflow-y-auto p-4 md:p-6"
                style={{ height: `${splitPercent}%` }}
              >
                <WorkflowNodeConfigTabs
                  mode="edit"
                  initialTab={search.get('tab')}
                  initialField={search.get('field')}
                  nodeType={node.node_type}
                  name={name}
                  description={description}
                  config={config}
                  departmentId={departmentId}
                  workflowNodes={currentWorkflow.nodes.filter((n) => n.id !== node.id)}
                  connectedIds={currentWorkflow.edges.filter((e) => e.source_id === node.id).map((e) => e.target_id)}
                  onNameChange={setName}
                  onDescriptionChange={setDescription}
                  onConfigChange={setConfig}
                  onDepartmentChange={setDepartmentId}
                  onSave={handleSave}
                  saving={saving}
                  saveError={saveError}
                />
              </div>

              <div
                onMouseDown={handleMouseDown}
                className={`h-2 flex items-center justify-center cursor-row-resize shrink-0 transition-colors
                  ${dragging ? 'bg-accent-soft' : 'bg-surface-sunken hover:bg-surface-sunken'}`}
              >
                <GripHorizontal size={14} className="text-ink-subtle" />
              </div>

              <div
                className="overflow-y-auto p-4 pt-2"
                style={{ height: `${100 - splitPercent}%` }}
              >
                <NodeTestPanel
                  nodeId={nodeId!}
                  workflowId={workflowId!}
                />
              </div>
            </>
          ) : (
            <div className="flex-1 overflow-y-auto p-4 md:p-6">
              <WorkflowNodeConfigTabs
                mode="edit"
                initialTab={search.get('tab')}
                initialField={search.get('field')}
                nodeType={node.node_type}
                name={name}
                description={description}
                config={config}
                departmentId={departmentId}
                workflowNodes={currentWorkflow.nodes.filter((n) => n.id !== node.id)}
                connectedIds={currentWorkflow.edges.filter((e) => e.source_id === node.id).map((e) => e.target_id)}
                hasPlainArrow={hasPlainArrow}
                onNameChange={setName}
                onDescriptionChange={setDescription}
                onConfigChange={setConfig}
                onDepartmentChange={setDepartmentId}
                onSave={handleSave}
                saving={saving}
                saveError={saveError}
              />
            </div>
          )}
        </div>
      </div>
    </>
  );
}
