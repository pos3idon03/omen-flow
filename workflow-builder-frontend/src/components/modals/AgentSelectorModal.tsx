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
  onSelectExisting: (agent: StandaloneAgent, isLinked: boolean) => void;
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
  const [isLinked, setIsLinked] = useState(true);

  useEffect(() => {
    if (open) {
      fetchAgents();
      setSelectedAgentId('');
      setIsLinked(true);
    }
  }, [open, fetchAgents]);

  const selectedAgent = agents.find((a) => a.id === selectedAgentId);

  const handleAddNode = () => {
    if (selectedAgent) {
      onSelectExisting(selectedAgent, isLinked);
    }
  };

  const agentOptions = [
    { value: '', label: '-- Select an Agent --' },
    ...agents.map((a) => ({ value: a.id, label: a.name })),
  ];

  return (
    <Modal open={open} onClose={onClose} title="Add Agent Node">
      <div className="flex flex-col gap-6 flex-1">
        <p className="text-sm text-ink-muted">
          Choose an existing agent, or create a new one from scratch.
        </p>

        {loading ? (
          <div className="flex items-center justify-center py-8">
            <Loader2 className="animate-spin text-accent-ink" size={24} />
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
          <div className="rounded-lg border border-line bg-canvas p-4">
            <p className="text-xs text-ink-muted mb-1">Description</p>
            <p className="text-sm text-ink">
              {selectedAgent.description || 'No description'}
            </p>
          </div>
        )}

        {selectedAgent && (
          <fieldset className="space-y-3">
            <legend className="mb-2 text-sm font-medium text-ink-muted">How should this step use it?</legend>
            {([
              [true, 'Share the agent (recommended)', 'When the agent is improved, this step is too. You can also keep it on one version.'],
              [false, 'Make a copy', 'The step gets settings of its own, and later changes of the agent do not reach it.'],
            ] as const).map(([value, label, text]) => (
              <label key={label} className="flex cursor-pointer items-start gap-2">
                <input type="radio" name="use-agent" checked={isLinked === value} onChange={() => setIsLinked(value)} className="mt-1 accent-accent" />
                <span className="text-sm text-ink">{label}<span className="block text-xs text-ink-muted">{text}</span></span>
              </label>
            ))}
          </fieldset>
        )}

        <div className="flex-1" />

        <div className="flex justify-end gap-3 pt-4 border-t border-line">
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
