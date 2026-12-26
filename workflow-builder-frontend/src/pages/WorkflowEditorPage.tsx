import { useEffect, useRef, useState, useCallback, useMemo } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { ReactFlowProvider } from '@xyflow/react';
import { useWorkflowStore } from '../stores/workflowStore';
import { useFlowStore } from '../stores/flowStore';
import { useUIStore } from '../stores/uiStore';
import { useCanBuild } from '../hooks/useRole';
import TopBar from '../components/layout/TopBar';
import FlowCanvas from '../components/editor/FlowCanvas';
import NodePalette from '../components/editor/NodePalette';
import NodeConfigPanel from '../components/editor/NodeConfigPanel';
import NodeModal from '../components/modals/NodeModal';
import type { NodeModalPreFill } from '../components/modals/NodeModal';
import AgentSelectorModal from '../components/modals/AgentSelectorModal';
import ExecuteModal from '../components/modals/ExecuteModal';
import ChangePanel, { keepOpen, wasOpen } from '../components/planner/ChangePanel';
import Button from '../components/shared/Button';
import Toggle from '../components/shared/Toggle';
import { compileWorkflow } from '../api/execution';
import { createNode } from '../api/nodes';
import { getDefaultConfig } from '../utils/nodeDefaults';
import type { NodeType, NodeResponse } from '../types/node';
import { linkedTo } from '../utils/agentLink';
import type { StandaloneAgent } from '../types/agent';
import { CONTROL_FLOW_TYPES, NODE_TYPE_LABELS } from '../types/node';
import { Loader2, Play, Hammer, CheckCircle, Plus, Sparkles, X } from 'lucide-react';

export default function WorkflowEditorPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const currentWorkflow = useWorkflowStore((s) => s.currentWorkflow);
  const fetchWorkflow = useWorkflowStore((s) => s.fetchWorkflow);
  const setUseSoul = useWorkflowStore((s) => s.setUseSoul);
  const loading = useWorkflowStore((s) => s.loading);
  const error = useWorkflowStore((s) => s.error);
  const addToast = useUIStore((s) => s.addToast);
  const canBuild = useCanBuild();

  const setWorkflowId = useFlowStore((s) => s.setWorkflowId);
  const loadFromApi = useFlowStore((s) => s.loadFromApi);
  const addNodeFromApi = useFlowStore((s) => s.addNodeFromApi);
  const flowNodes = useFlowStore((s) => s.nodes);

  const [agentSelectorOpen, setAgentSelectorOpen] = useState(false);
  const [nodeModalOpen, setNodeModalOpen] = useState(false);
  const [nodeModalType, setNodeModalType] = useState<NodeType>('agent');
  const [nodeModalPreFill, setNodeModalPreFill] = useState<NodeModalPreFill | undefined>(undefined);
  const [executeOpen, setExecuteOpen] = useState(false);
  // On a phone the palette lies over the canvas and is pulled out when wanted.
  const [paletteOpen, setPaletteOpen] = useState(false);
  /** The workflow whose "Change with AI" is open. `isNew`: the person has just opened it. */
  const [planning, setPlanning] = useState(() => (id && wasOpen(id) ? { id, isNew: false } : null));
  const isPlanning = canBuild && !!id && planning?.id === id;
  const planButton = useRef<HTMLButtonElement>(null);
  const isStepSelected = useFlowStore((s) => !!s.selectedNodeId);
  const [compiled, setCompiled] = useState(false);
  const [compiling, setCompiling] = useState(false);
  const [savingSoul, setSavingSoul] = useState(false);

  const arrowCount = useFlowStore((s) => s.edges.length);
  const apiNodes = useMemo(() => flowNodes.map((n) => (n.data as { apiData: NodeResponse }).apiData), [flowNodes]);

  useEffect(() => {
    if (!id) return;
    setWorkflowId(id);
    fetchWorkflow(id);
  }, [id, setWorkflowId, fetchWorkflow]);

  // Only a loaded graph fills the canvas, not a change of a setting of the workflow.
  const savedNodes = currentWorkflow?.nodes;
  const savedEdges = currentWorkflow?.edges;
  useEffect(() => {
    if (savedNodes && savedEdges) {
      loadFromApi(savedNodes, savedEdges);
      setCompiled(false);
    }
  }, [savedNodes, savedEdges, loadFromApi]);

  useEffect(() => setCompiled(false), [arrowCount]);

  const createControlFlowNode = useCallback(async (type: NodeType, initialConfig?: Record<string, unknown>) => {
    if (!id) return;
    try {
      const isTrigger = type === 'trigger';
      const service = initialConfig?.trigger_service as string | undefined;
      const label = isTrigger
        ? `${(service || 'trigger').charAt(0).toUpperCase() + (service || 'trigger').slice(1)} Trigger`
        : NODE_TYPE_LABELS[type];
      const result = await createNode(id, {
        node_type: type,
        name: label,
        description: '',
        config: initialConfig || {},
      });
      addNodeFromApi(result.node);
      addToast(`${label} node added`, 'success');
      setCompiled(false);
      return result.node;
    } catch (err) {
      addToast((err as Error).message, 'error');
      return undefined;
    }
  }, [id, addNodeFromApi, addToast]);

  const handleAddNode = useCallback((type: NodeType, initialConfig?: Record<string, unknown>) => {
    if (CONTROL_FLOW_TYPES.has(type)) {
      createControlFlowNode(type, initialConfig);
      return;
    }
    if (type === 'agent') {
      setAgentSelectorOpen(true);
      return;
    }
    setNodeModalType(type);
    setNodeModalPreFill(undefined);
    setNodeModalOpen(true);
  }, [createControlFlowNode]);

  const handleAgentSelected = useCallback((agent: StandaloneAgent, isLinked: boolean) => {
    setAgentSelectorOpen(false);
    setNodeModalType('agent');
    setNodeModalPreFill({
      name: agent.name,
      description: agent.description,
      config: isLinked ? linkedTo({}, agent.id, null) : { ...agent.config },
    });
    setNodeModalOpen(true);
  }, []);

  const handleCreateNewAgent = useCallback(() => {
    setAgentSelectorOpen(false);
    setNodeModalType('agent');
    setNodeModalPreFill(undefined);
    setNodeModalOpen(true);
  }, []);

  const openStep = useCallback(async (nodeId: string, tab?: string | null, field?: string | null) => {
    if (!id) return;
    // The page of a step shows the saved workflow: it must know what was added and connected here.
    await fetchWorkflow(id);
    const place = new URLSearchParams({ ...(tab && { tab }), ...(field && { field }) }).toString();
    navigate(`/workflows/${id}/nodes/${nodeId}${place && `?${place}`}`);
  }, [id, navigate, fetchWorkflow]);
  const handleEditNode = useCallback((node: NodeResponse) => openStep(node.id), [openStep]);

  const showPlanner = (isOpen: boolean) => {
    if (!id) return;
    keepOpen(id, isOpen);
    setPlanning(isOpen ? { id, isNew: true } : null);
    if (!isOpen) planButton.current?.focus();
  };

  const handleNodeDoubleClick = useCallback(
    (nodeId: string) => {
      const node = apiNodes.find((n) => n.id === nodeId);
      const nonEditable: ReadonlySet<string> = new Set(['start', 'end']);
      if (node && !nonEditable.has(node.node_type)) {
        handleEditNode(node);
      }
    },
    [apiNodes, handleEditNode],
  );

  const handleNodeSave = async (data: {
    node_type: NodeType;
    name: string;
    description: string;
    config: Record<string, unknown>;
    department_id?: string | null;
  }) => {
    if (!id) return;
    const result = await createNode(id, {
      node_type: data.node_type,
      name: data.name,
      description: data.description,
      config: data.config || getDefaultConfig(data.node_type),
      department_id: data.department_id,
    });
    addNodeFromApi(result.node);
    addToast(`Node "${result.node.name}" added`, 'success');
    setCompiled(false);
  };

  const handleCompile = async () => {
    if (!id) return;
    setCompiling(true);
    try {
      const result = await compileWorkflow(id);
      setCompiled(true);
      addToast(
        `Compiled: ${result.node_count} nodes, ${result.edge_count} edges`,
        'success'
      );
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setCompiling(false);
    }
  };

  const handleUseSoul = async (isOn: boolean) => {
    if (!id) return;
    setSavingSoul(true);
    try {
      await setUseSoul(id, isOn);
      setCompiled(false);
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setSavingSoul(false);
    }
  };

  if (!currentWorkflow) {
    return error ? (
      <div role="alert" className="flex items-center justify-center h-full text-ink-muted">{error}</div>
    ) : (
      <div className="flex items-center justify-center h-full">
        <Loader2 className="animate-spin text-accent-ink" size={32} />
      </div>
    );
  }

  return (
    <ReactFlowProvider>
      <TopBar title={currentWorkflow.name || 'Workflow Editor'}>
        <div className="flex flex-wrap items-center gap-2">
          {compiled && (
            <span className="flex items-center gap-1 text-xs text-accent-ink">
              <CheckCircle size={14} /> Compiled
            </span>
          )}
          {canBuild && (
            <button
              ref={planButton}
              type="button"
              aria-expanded={isPlanning}
              onClick={() => showPlanner(!isPlanning)}
              className="btn btn-secondary btn-sm"
            >
              <Sparkles size={14} aria-hidden /> Change with AI
            </button>
          )}
          {canBuild && (
            <Toggle
              isCompact
              checked={currentWorkflow.state?.use_soul !== false}
              onChange={handleUseSoul}
              disabled={savingSoul || loading}
              label="Use Soul"
              description="Give all steps of this workflow the company description from the settings, with its rules, such as when to ask a person."
            />
          )}
          <Button
            variant="secondary"
            size="sm"
            onClick={handleCompile}
            disabled={compiling}
          >
            {compiling ? <Loader2 size={14} className="animate-spin" /> : <Hammer size={14} />}
            Compile
          </Button>
          <Button size="sm" onClick={() => setExecuteOpen(true)}>
            <Play size={14} /> Execute
          </Button>
        </div>
      </TopBar>

      <div className="flex-1 flex overflow-hidden relative">
        {canBuild && (
          <div
            className={`h-full shrink-0 ${
              paletteOpen ? 'max-md:absolute max-md:inset-y-0 max-md:left-0 max-md:z-30 max-md:shadow-modal' : 'max-md:hidden'
            }`}
          >
            <NodePalette
              onAddNode={(type, initialConfig) => {
                setPaletteOpen(false);
                handleAddNode(type, initialConfig);
              }}
            />
          </div>
        )}
        <div className="flex-1 flex flex-col min-w-0">
          <div className="flex-1 min-h-0 relative">
            {canBuild && (
              <button
                type="button"
                onClick={() => setPaletteOpen((o) => !o)}
                aria-expanded={paletteOpen}
                className="btn btn-primary btn-sm md:hidden absolute top-3 left-3 z-40"
              >
                {paletteOpen ? <X size={14} /> : <Plus size={14} />}
                {paletteOpen ? 'Close' : 'Add node'}
              </button>
            )}
            <FlowCanvas onNodeDoubleClick={handleNodeDoubleClick} isNarrow={isPlanning} />
            {/* Its place is taken by the planner. A step is still deleted with its button. */}
            {isPlanning && isStepSelected && (
              <div className="absolute inset-y-0 right-0 z-20 shadow-modal"><NodeConfigPanel onEditNode={handleEditNode} /></div>
            )}
          </div>
        </div>
        {isPlanning ? (
          <ChangePanel
            key={id}
            workflowId={id}
            workflowName={currentWorkflow.name}
            hasFocus={planning.isNew}
            onClose={() => showPlanner(false)}
            onOpenStep={(...place) => void openStep(...place)}
          />
        ) : <NodeConfigPanel onEditNode={handleEditNode} />}
      </div>

      <AgentSelectorModal
        open={agentSelectorOpen}
        onClose={() => setAgentSelectorOpen(false)}
        onSelectExisting={handleAgentSelected}
        onCreateNew={handleCreateNewAgent}
      />

      <NodeModal
        open={nodeModalOpen}
        onClose={() => {
          setNodeModalOpen(false);
        }}
        mode="create"
        nodeType={nodeModalType}
        workflowNodes={apiNodes}
        preFill={nodeModalPreFill}
        onSave={handleNodeSave}
      />

      {id && (
        <ExecuteModal
          open={executeOpen}
          onClose={() => setExecuteOpen(false)}
          workflowId={id}
        />
      )}
    </ReactFlowProvider>
  );
}
