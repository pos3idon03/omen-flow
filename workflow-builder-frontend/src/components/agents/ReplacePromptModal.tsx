import Button from '../shared/Button';
import Modal from '../shared/Modal';

interface ReplacePromptModalProps {
  open: boolean;
  onCancel: () => void;
  onReplace: () => void;
}

export default function ReplacePromptModal({ open, onCancel, onReplace }: ReplacePromptModalProps) {
  return (
    <Modal open={open} onClose={onCancel} title="Replace the prompt?">
      <div className="space-y-4">
        <p className="text-sm text-spotify-silver">
          The Prompt tab already holds text of your own. This answer takes its place in the form. Nothing is saved yet.
        </p>
        <div className="flex justify-end gap-3 pt-2">
          <Button variant="secondary" onClick={onCancel}>Cancel</Button>
          <Button onClick={onReplace}>Replace</Button>
        </div>
      </div>
    </Modal>
  );
}
