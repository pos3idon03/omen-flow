import { useEffect, useState, useCallback } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { useWorkflowStore } from '../stores/workflowStore';
import { useUIStore } from '../stores/uiStore';
import { useCanBuild } from '../hooks/useRole';
import { updateNode } from '../api/nodes';
import { getSupervisorDefaultPrompt } from '../utils/nodeDefaults';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import WorkflowNodeConfigTabs from '../components/editor/WorkflowNodeConfigTabs';
import NodeTestPanel from '../components/modals/NodeTestPanel';
import type { NodeResponse, PromptConfig } from '../types/node';
import type { PdfOcrMode } from '../api/execution';
import { NODE_TYPE_LABELS } from '../types/node';
import { ArrowLeft, Loader2, GripHorizontal } from 'lucide-react';

export default function WorkflowNodeEditorPage() {
  const { workflowId, nodeId } = useParams<{ workflowId: string; nodeId: string }>();
  const navigate = useNavigate();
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
    if (found.node_type === 'supervisor' && currentWorkflow.nodes) {
      const freshTopology = getSupervisorDefaultPrompt(currentWorkflow.name || '', currentWorkflow.nodes);
      const prompt = cfg.prompt as PromptConfig | undefined;
      if (prompt) {
        cfg.prompt = { ...prompt, role: freshTopology.role };
      }
    }
    setConfig(cfg);
  }, [currentWorkflow, nodeId, workflowId, navigate, addToast]);

  const handleSave = useCallback(async () => {
    if (!workflowId || !nodeId || !name.trim()) return;
    setSaving(true);
    setSaveError('');
    try {
      await updateNode(workflowId, nodeId, {
        name: name.trim(),
        description: description.trim(),
        config,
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
            <p role="alert" className="text-spotify-silver">{error}</p>
          ) : (
            <Loader2 className="animate-spin text-spotify-green" size={32} />
          )}
        </div>
      </>
    );
  }

  const isAgent = node.node_type === 'agent';
  const pdfOcrMode: PdfOcrMode =
    isAgent && (config.pdf_ocr_mode === 'pymupdf' || config.pdf_ocr_mode === 'markitdown' || config.pdf_ocr_mode === 'llm_ocr')
      ? config.pdf_ocr_mode
      : 'paddleocr';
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
                className="overflow-y-auto p-6"
                style={{ height: `${splitPercent}%` }}
              >
                <WorkflowNodeConfigTabs
                  mode="edit"
                  nodeType={node.node_type}
                  name={name}
                  description={description}
                  config={config}
                  departmentId={departmentId}
                  workflowName={currentWorkflow?.name}
                  workflowNodes={currentWorkflow?.nodes}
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
                  ${dragging ? 'bg-spotify-green/30' : 'bg-spotify-gray hover:bg-spotify-gray/80'}`}
              >
                <GripHorizontal size={14} className="text-spotify-lightgray" />
              </div>

              <div
                className="overflow-y-auto p-4 pt-2"
                style={{ height: `${100 - splitPercent}%` }}
              >
                <NodeTestPanel
                  nodeId={nodeId!}
                  workflowId={workflowId!}
                  pdfOcrMode={pdfOcrMode}
                />
              </div>
            </>
          ) : (
            <div className="flex-1 overflow-y-auto p-6">
              <WorkflowNodeConfigTabs
                mode="edit"
                nodeType={node.node_type}
                name={name}
                description={description}
                config={config}
                departmentId={departmentId}
                workflowName={currentWorkflow?.name}
                workflowNodes={currentWorkflow?.nodes}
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
