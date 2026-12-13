import { useState, useEffect, useRef } from 'react';
import Modal from '../shared/Modal';
import WorkflowNodeConfigTabs from '../editor/WorkflowNodeConfigTabs';
import type { NodeType, NodeResponse, PromptConfig } from '../../types/node';
import { getDefaultConfig, getSupervisorDefaultPrompt } from '../../utils/nodeDefaults';

export interface NodeModalPreFill {
  name?: string;
  description?: string;
  config?: Record<string, unknown>;
}

interface NodeModalProps {
  open: boolean;
  onClose: () => void;
  mode: 'create' | 'edit';
  nodeType?: NodeType;
  existingNode?: NodeResponse;
  workflowName?: string;
  workflowNodes?: NodeResponse[];
  preFill?: NodeModalPreFill;
  onSave: (data: {
    node_type: NodeType;
    name: string;
    description: string;
    config: Record<string, unknown>;
    department_id?: string | null;
  }) => Promise<void>;
}

export default function NodeModal({
  open,
  onClose,
  mode,
  nodeType: initialType,
  existingNode,
  workflowName,
  workflowNodes,
  preFill,
  onSave,
}: NodeModalProps) {
  const [nodeType, setNodeType] = useState<NodeType>(initialType || 'agent');
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [config, setConfig] = useState<Record<string, unknown>>({});
  const [departmentId, setDepartmentId] = useState('');
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState('');
  /** The form as it was filled when it opened: what differs from it was typed or chosen by the person. */
  const baseline = useRef('');
  const snapshot = (n: string, d: string, dept: string, cfg: Record<string, unknown>) => JSON.stringify([n, d, dept, cfg]);
  const dirty = open && snapshot(name, description, departmentId, config) !== baseline.current;

  const applySupervisorDefaults = (cfg: Record<string, unknown>) => {
    if (!cfg.prompt || !(cfg.prompt as PromptConfig).role) {
      const supervisorPrompt = getSupervisorDefaultPrompt(
        workflowName || '',
        workflowNodes || [],
      );
      return { ...cfg, prompt: supervisorPrompt };
    }
    return cfg;
  };

  useEffect(() => {
    if (!open) return;
    setSaveError('');
    if (mode === 'edit' && existingNode) {
      setNodeType(existingNode.node_type);
      setName(existingNode.name);
      setDescription(existingNode.description);
      setDepartmentId(existingNode.department_id || '');
      const cfg = { ...existingNode.config };
      if (existingNode.node_type === 'supervisor' && workflowNodes) {
        const freshTopology = getSupervisorDefaultPrompt(workflowName || '', workflowNodes);
        const prompt = cfg.prompt as PromptConfig | undefined;
        if (prompt) {
          cfg.prompt = { ...prompt, role: freshTopology.role };
        }
      }
      setConfig(cfg);
      baseline.current = snapshot(existingNode.name, existingNode.description, existingNode.department_id || '', cfg);
    } else {
      const type = initialType || 'agent';
      setNodeType(type);
      setName(preFill?.name || '');
      setDescription(preFill?.description || '');
      setDepartmentId('');
      if (preFill?.config && Object.keys(preFill.config).length > 0) {
        let cfg = { ...preFill.config };
        if (type === 'supervisor') {
          cfg = applySupervisorDefaults(cfg);
        }
        setConfig(cfg);
        baseline.current = snapshot(preFill.name || '', preFill.description || '', '', cfg);
      } else {
        let defaultCfg = getDefaultConfig(type);
        if (type === 'supervisor') {
          defaultCfg = applySupervisorDefaults(defaultCfg);
        }
        setConfig(defaultCfg);
        baseline.current = snapshot(preFill?.name || '', preFill?.description || '', '', defaultCfg);
      }
    }
  }, [open, mode, existingNode, initialType, preFill, workflowName, workflowNodes]);

  const handleNodeTypeChange = (nt: NodeType) => {
    setNodeType(nt);
    let defaultCfg = getDefaultConfig(nt);
    if (nt === 'supervisor') {
      defaultCfg = applySupervisorDefaults(defaultCfg);
    }
    // Choosing the type only fills the defaults of that type: it is not typing.
    if (!dirty) baseline.current = snapshot(name, description, departmentId, defaultCfg);
    setConfig(defaultCfg);
  };

  const handleSave = async () => {
    if (!name.trim()) return;
    setSaving(true);
    setSaveError('');
    try {
      await onSave({
        node_type: nodeType,
        name: name.trim(),
        description: description.trim(),
        config,
      });
      onClose();
    } catch (err) {
      setSaveError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={mode === 'create' ? 'Add Node' : 'Edit Node'}
      size="large"
      hasUnsavedInput={dirty}
    >
      <WorkflowNodeConfigTabs
        mode={mode}
        nodeType={nodeType}
        name={name}
        description={description}
        config={config}
        workflowName={workflowName}
        workflowNodes={workflowNodes}
        onNodeTypeChange={mode === 'create' ? handleNodeTypeChange : undefined}
        onNameChange={setName}
        onDescriptionChange={setDescription}
        onConfigChange={setConfig}
        onSave={handleSave}
        onCancel={onClose}
        saving={saving}
        saveError={saveError}
      />
    </Modal>
  );
}
