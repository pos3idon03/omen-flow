import { useState } from 'react';
import Modal from '../shared/Modal';
import Input from '../shared/Input';
import TextArea from '../shared/TextArea';
import Button from '../shared/Button';

interface CreateWorkflowModalProps {
  open: boolean;
  onClose: () => void;
  onCreate: (name: string, description: string) => Promise<void>;
}

export default function CreateWorkflowModal({
  open,
  onClose,
  onCreate,
}: CreateWorkflowModalProps) {
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [loading, setLoading] = useState(false);

  const handleSubmit = async () => {
    if (!name.trim()) return;
    setLoading(true);
    try {
      await onCreate(name.trim(), description.trim());
      setName('');
      setDescription('');
      onClose();
    } finally {
      setLoading(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title="Create Workflow">
      <div className="space-y-4">
        <Input
          label="Name"
          placeholder="e.g., Customer Support Bot"
          value={name}
          onChange={(e) => setName(e.target.value)}
          autoFocus
        />
        <TextArea
          label="Description"
          placeholder="What does this workflow do?"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          rows={3}
        />
        <div className="flex justify-end gap-3 pt-2">
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={handleSubmit} disabled={!name.trim() || loading}>
            {loading ? 'Creating...' : 'Create Workflow'}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
