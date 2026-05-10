import { useWorkflowStore } from '../../stores/workflowStore';
import { useChatStore } from '../../stores/chatStore';

export default function WorkflowSelector() {
  const workflows = useWorkflowStore((s) => s.workflows);
  const selectedWorkflowId = useChatStore((s) => s.selectedWorkflowId);
  const setSelectedWorkflowId = useChatStore((s) => s.setSelectedWorkflowId);

  return (
    <div className="space-y-1">
      <label className="text-xs text-spotify-silver font-medium">Workflow</label>
      <select
        value={selectedWorkflowId ?? ''}
        onChange={(e) => setSelectedWorkflowId(e.target.value || null)}
        className="spotify-input w-full text-sm"
      >
        <option value="">Select a workflow...</option>
        {workflows.map((wf) => (
          <option key={wf.id} value={wf.id}>
            {wf.name}
          </option>
        ))}
      </select>
      {selectedWorkflowId && (
        <p className="text-[11px] text-spotify-lightgray">
          {workflows.find((w) => w.id === selectedWorkflowId)?.description}
        </p>
      )}
    </div>
  );
}
