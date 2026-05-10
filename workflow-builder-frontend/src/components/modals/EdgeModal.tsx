import { useState } from 'react';
import Modal from '../shared/Modal';
import Select from '../shared/Select';
import Button from '../shared/Button';

type EdgeType = 'normal' | 'conditional';

interface EdgeModalProps {
  open: boolean;
  onClose: () => void;
  onSave: (condition: string | undefined) => void | Promise<void>;
  sourceName?: string;
  targetName?: string;
}

export default function EdgeModal({
  open,
  onClose,
  onSave,
  sourceName,
  targetName,
}: EdgeModalProps) {
  const [edgeType, setEdgeType] = useState<EdgeType>('normal');

  const handleSave = async () => {
    const condition = edgeType === 'conditional' ? 'next_nodes' : undefined;
    try {
      await onSave(condition);
    } finally {
      setEdgeType('normal');
      onClose();
    }
  };

  const handleCancel = () => {
    setEdgeType('normal');
    onClose();
  };

  return (
    <Modal open={open} onClose={handleCancel} title="Create Edge">
      <div className="space-y-4">
        <p className="text-sm text-spotify-silver">
          Connect{' '}
          <strong className="text-spotify-white">{sourceName || '?'}</strong>
          {' to '}
          <strong className="text-spotify-white">{targetName || '?'}</strong>
        </p>

        <Select
          label="Edge Type"
          value={edgeType}
          onChange={(e) => setEdgeType(e.target.value as EdgeType)}
          options={[
            { value: 'normal', label: 'Normal — always follows (green)' },
            { value: 'conditional', label: 'Conditional — dynamic routing via next_nodes (red)' },
          ]}
        />

        <p className="text-xs text-spotify-silver/70 leading-relaxed">
          <strong className="text-spotify-silver">Normal:</strong> Best for
          sequential agent chains. Includes automatic quality evaluation and
          retry between agents.
          <br />
          <strong className="text-spotify-silver">Conditional:</strong> Use in
          orchestrator / supervisor patterns where a supervisor dynamically
          selects the next agent.
        </p>

        <div className="flex justify-end gap-3 pt-2">
          <Button variant="secondary" onClick={handleCancel}>Cancel</Button>
          <Button onClick={() => void handleSave()}>Create Edge</Button>
        </div>
      </div>
    </Modal>
  );
}
