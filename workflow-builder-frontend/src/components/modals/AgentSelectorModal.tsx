import { useState, useEffect } from 'react';
import Modal from '../shared/Modal';
import Select from '../shared/Select';
import Button from '../shared/Button';
import { useAgentStore } from '../../stores/agentStore';
import { Plus, Loader2 } from 'lucide-react';
import type { StandaloneAgent } from '../../types/agent';

interface AgentSelectorModalProps {
  open: boolean;
  onClose: () => void;
  onSelectExisting: (agent: StandaloneAgent) => void;
  onCreateNew: () => void;
}

export default function AgentSelectorModal({
  open,
  onClose,
  onSelectExisting,
  onCreateNew,
}: AgentSelectorModalProps) {
  const agents = useAgentStore((s) => s.agents);
  const loading = useAgentStore((s) => s.loading);
  const fetchAgents = useAgentStore((s) => s.fetchAgents);

  const [selectedAgentId, setSelectedAgentId] = useState('');

  useEffect(() => {
    if (open) {
      fetchAgents();
      setSelectedAgentId('');
    }
  }, [open, fetchAgents]);

  const selectedAgent = agents.find((a) => a.id === selectedAgentId);

  const handleAddNode = () => {
    if (selectedAgent) {
      onSelectExisting(selectedAgent);
    }
  };

  const agentOptions = [
    { value: '', label: '-- Select an Agent --' },
    ...agents.map((a) => ({ value: a.id, label: a.name })),
  ];

  return (
    <Modal open={open} onClose={onClose} title="Add Agent Node">
      <div className="flex flex-col gap-6 flex-1">
        <p className="text-sm text-spotify-silver">
          Choose an existing agent to pre-fill the node configuration, or create a new one from scratch.
        </p>

        {loading ? (
          <div className="flex items-center justify-center py-8">
            <Loader2 className="animate-spin text-spotify-green" size={24} />
          </div>
        ) : (
          <div className="flex items-end gap-3">
            <div className="flex-1">
              <Select
                label="Agent"
                options={agentOptions}
                value={selectedAgentId}
                onChange={(e) => setSelectedAgentId(e.target.value)}
              />
            </div>
            <Button variant="secondary" size="md" onClick={onCreateNew}>
              <Plus size={16} />
              Create New
            </Button>
          </div>
        )}

        {selectedAgent && (
          <div className="rounded-lg border border-spotify-gray bg-spotify-black/30 p-4">
            <p className="text-xs text-spotify-silver mb-1">Description</p>
            <p className="text-sm text-spotify-white">
              {selectedAgent.description || 'No description'}
            </p>
          </div>
        )}

        <div className="flex-1" />

        <div className="flex justify-end gap-3 pt-4 border-t border-spotify-gray">
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            onClick={handleAddNode}
            disabled={!selectedAgent}
          >
            Add Node
          </Button>
        </div>
      </div>
    </Modal>
  );
}
