import { useState, useEffect, useRef } from 'react';
import Modal from '../shared/Modal';
import WorkflowNodeConfigTabs from '../editor/WorkflowNodeConfigTabs';
import type { NodeType, NodeResponse } from '../../types/node';
import { getDefaultConfig } from '../../utils/nodeDefaults';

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

  useEffect(() => {
    if (!open) return;
    setSaveError('');
    if (mode === 'edit' && existingNode) {
      setNodeType(existingNode.node_type);
      setName(existingNode.name);
      setDescription(existingNode.description);
      setDepartmentId(existingNode.department_id || '');
      const cfg = { ...existingNode.config };
      setConfig(cfg);
      baseline.current = snapshot(existingNode.name, existingNode.description, existingNode.department_id || '', cfg);
    } else {
      const type = initialType || 'agent';
      setNodeType(type);
      setName(preFill?.name || '');
      setDescription(preFill?.description || '');
      setDepartmentId('');
      const cfg = preFill?.config && Object.keys(preFill.config).length > 0 ? { ...preFill.config } : getDefaultConfig(type);
      setConfig(cfg);
      baseline.current = snapshot(preFill?.name || '', preFill?.description || '', '', cfg);
    }
  }, [open, mode, existingNode, initialType, preFill]);

  const handleSave = async (latest = config) => {
    if (!name.trim()) return;
    setSaving(true);
    setSaveError('');
    try {
      await onSave({
        node_type: nodeType,
        name: name.trim(),
        description: description.trim(),
        config: latest,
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
        workflowNodes={workflowNodes}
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
