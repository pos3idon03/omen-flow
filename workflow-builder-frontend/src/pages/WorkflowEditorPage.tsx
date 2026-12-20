import { useEffect, useState, useCallback, useMemo } from 'react';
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
import EdgeModal from '../components/modals/EdgeModal';
import ExecuteModal from '../components/modals/ExecuteModal';
import Button from '../components/shared/Button';
import { compileWorkflow } from '../api/execution';
import { createNode } from '../api/nodes';
import { getDefaultConfig } from '../utils/nodeDefaults';
import type { NodeType, NodeResponse } from '../types/node';
import type { StandaloneAgent } from '../types/agent';
import { CONTROL_FLOW_TYPES } from '../types/node';
import { Loader2, Play, Hammer, CheckCircle, Plus, X } from 'lucide-react';

export default function WorkflowEditorPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const currentWorkflow = useWorkflowStore((s) => s.currentWorkflow);
  const fetchWorkflow = useWorkflowStore((s) => s.fetchWorkflow);
  const error = useWorkflowStore((s) => s.error);
  const addToast = useUIStore((s) => s.addToast);
  const canBuild = useCanBuild();

  const setWorkflowId = useFlowStore((s) => s.setWorkflowId);
  const loadFromApi = useFlowStore((s) => s.loadFromApi);
  const addNodeFromApi = useFlowStore((s) => s.addNodeFromApi);
  const pendingConnection = useFlowStore((s) => s.pendingConnection);
  const confirmConnection = useFlowStore((s) => s.confirmConnection);
  const cancelConnection = useFlowStore((s) => s.cancelConnection);
  const flowNodes = useFlowStore((s) => s.nodes);

  const [agentSelectorOpen, setAgentSelectorOpen] = useState(false);
  const [nodeModalOpen, setNodeModalOpen] = useState(false);
  const [nodeModalType, setNodeModalType] = useState<NodeType>('agent');
  const [nodeModalPreFill, setNodeModalPreFill] = useState<NodeModalPreFill | undefined>(undefined);
  const [executeOpen, setExecuteOpen] = useState(false);
  // On a phone the palette lies over the canvas and is pulled out when wanted.
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [compiled, setCompiled] = useState(false);
  const [compiling, setCompiling] = useState(false);

  const edgeModalOpen = !!pendingConnection;

  const { edgeSourceName, edgeTargetName } = useMemo(() => {
    if (!pendingConnection)
      return { edgeSourceName: '', edgeTargetName: '' };
    const src = flowNodes.find((n) => n.id === pendingConnection.source);
    const tgt = flowNodes.find((n) => n.id === pendingConnection.target);
    return {
      edgeSourceName: (src?.data as Record<string, unknown>)?.label as string || '?',
      edgeTargetName: (tgt?.data as Record<string, unknown>)?.label as string || '?',
    };
  }, [pendingConnection, flowNodes]);

  useEffect(() => {
    if (!id) return;
    setWorkflowId(id);
    fetchWorkflow(id);
  }, [id, setWorkflowId, fetchWorkflow]);

  useEffect(() => {
    if (currentWorkflow) {
      loadFromApi(currentWorkflow.nodes, currentWorkflow.edges);
      setCompiled(false);
    }
  }, [currentWorkflow, loadFromApi]);

  const createControlFlowNode = useCallback(async (type: NodeType, initialConfig?: Record<string, unknown>) => {
    if (!id) return;
    try {
      const isTrigger = type === 'trigger';
      const service = initialConfig?.trigger_service as string | undefined;
      const label = isTrigger
        ? `${(service || 'trigger').charAt(0).toUpperCase() + (service || 'trigger').slice(1)} Trigger`
        : 'Start';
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

  const handleAgentSelected = useCallback((agent: StandaloneAgent) => {
    setAgentSelectorOpen(false);
    setNodeModalType('agent');
    setNodeModalPreFill({
      name: agent.name,
      description: agent.description,
      config: { ...agent.config },
    });
    setNodeModalOpen(true);
  }, []);

  const handleCreateNewAgent = useCallback(() => {
    setAgentSelectorOpen(false);
    setNodeModalType('agent');
    setNodeModalPreFill(undefined);
    setNodeModalOpen(true);
  }, []);

  const handleEditNode = useCallback((node: NodeResponse) => {
    navigate(`/workflows/${id}/nodes/${node.id}`);
  }, [id, navigate]);

  const handleNodeDoubleClick = useCallback(
    (nodeId: string) => {
      const node = currentWorkflow?.nodes.find((n) => n.id === nodeId);
      const nonEditable: ReadonlySet<string> = new Set(['start', 'end']);
      if (node && !nonEditable.has(node.node_type)) {
        handleEditNode(node);
      }
    },
    [currentWorkflow, handleEditNode],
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

  const handleEdgeSave = useCallback(async (condition: string | undefined) => {
    await confirmConnection(condition);
    setCompiled(false);
  }, [confirmConnection]);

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

  if (!currentWorkflow) {
    return error ? (
      <div role="alert" className="flex items-center justify-center h-full text-spotify-silver">{error}</div>
    ) : (
      <div className="flex items-center justify-center h-full">
        <Loader2 className="animate-spin text-spotify-green" size={32} />
      </div>
    );
  }

  return (
    <ReactFlowProvider>
      <TopBar title={currentWorkflow.name || 'Workflow Editor'}>
        <div className="flex items-center gap-2">
          {compiled && (
            <span className="flex items-center gap-1 text-xs text-spotify-green">
              <CheckCircle size={14} /> Compiled
            </span>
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
              paletteOpen ? 'max-md:absolute max-md:inset-y-0 max-md:left-0 max-md:z-30 max-md:shadow-2xl' : 'max-md:hidden'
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
                className="md:hidden absolute top-3 left-3 z-40 flex items-center gap-1.5 rounded-full bg-spotify-green px-3 py-1.5 text-xs font-semibold text-white shadow-lg"
              >
                {paletteOpen ? <X size={14} /> : <Plus size={14} />}
                {paletteOpen ? 'Close' : 'Add node'}
              </button>
            )}
            <FlowCanvas onNodeDoubleClick={handleNodeDoubleClick} />
          </div>
        </div>
        <NodeConfigPanel onEditNode={handleEditNode} />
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
        workflowName={currentWorkflow.name}
        workflowNodes={currentWorkflow.nodes}
        preFill={nodeModalPreFill}
        onSave={handleNodeSave}
      />

      <EdgeModal
        open={edgeModalOpen}
        onClose={cancelConnection}
        onSave={handleEdgeSave}
        sourceName={edgeSourceName}
        targetName={edgeTargetName}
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
