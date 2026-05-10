import { useEffect, useState } from 'react';
import Modal from '../shared/Modal';
import Input from '../shared/Input';
import TextArea from '../shared/TextArea';
import Button from '../shared/Button';

interface RenameWorkflowModalProps {
  open: boolean;
  onClose: () => void;
  onRename: (name: string, description: string) => Promise<void>;
  initialName: string;
  initialDescription: string;
}

export default function RenameWorkflowModal({
  open,
  onClose,
  onRename,
  initialName,
  initialDescription,
}: RenameWorkflowModalProps) {
  const [name, setName] = useState(initialName);
  const [description, setDescription] = useState(initialDescription);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    setName(initialName);
    setDescription(initialDescription);
  }, [initialName, initialDescription]);

  const handleSubmit = async () => {
    if (!name.trim()) return;
    setLoading(true);
    try {
      await onRename(name.trim(), description.trim());
      onClose();
    } finally {
      setLoading(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title="Rename Workflow">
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
            {loading ? 'Saving...' : 'Save Changes'}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
