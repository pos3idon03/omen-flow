import { useCanBuild } from '../../hooks/useRole';
import { useFlowStore } from '../../stores/flowStore';
import { useUIStore } from '../../stores/uiStore';
import { NODE_TYPE_COLORS, NODE_TYPE_LABELS, NODE_TYPES_WITH_LLM } from '../../types/node';
import type { InlineLLMConfig, NodeResponse } from '../../types/node';
import { TRIGGER_SERVICE_LABELS } from '../../utils/nodeDefaults';
import Button from '../shared/Button';
import ModelSummary from '../shared/ModelSummary';
import { Settings, Trash2, X } from 'lucide-react';

const NON_EDITABLE_TYPES: ReadonlySet<string> = new Set(['start', 'end']);

interface NodeConfigPanelProps {
  onEditNode: (node: NodeResponse) => void;
}

export default function NodeConfigPanel({ onEditNode }: NodeConfigPanelProps) {
  const canBuild = useCanBuild();
  const addToast = useUIStore((s) => s.addToast);
  const selectedNodeId = useFlowStore((s) => s.selectedNodeId);
  const getSelectedNode = useFlowStore((s) => s.getSelectedNode);
  const selectNode = useFlowStore((s) => s.selectNode);
  const removeNode = useFlowStore((s) => s.removeNode);

  const node = getSelectedNode();

  if (!selectedNodeId || !node) {
    return (
      <div className="w-64 max-md:hidden bg-spotify-darkgray border-l border-spotify-gray h-full flex items-center justify-center">
        <p className="text-sm text-spotify-lightgray text-center px-4">
          Select a node to view its configuration
        </p>
      </div>
    );
  }

  const color = NODE_TYPE_COLORS[node.node_type];
  const config = node.config as Record<string, unknown>;
  const prompt = node.node_type === 'agent' ? (config?.prompt as Record<string, string> | undefined) : undefined;
  const llmConfig = config?.llm_config as InlineLLMConfig | undefined;

  return (
    <div className="w-64 bg-spotify-darkgray border-l border-spotify-gray h-full overflow-y-auto max-md:absolute max-md:inset-x-0 max-md:bottom-0 max-md:z-20 max-md:w-full max-md:h-[55%] max-md:border-l-0 max-md:border-t max-md:rounded-t-xl max-md:shadow-2xl">
      <div className="flex items-center justify-between px-4 py-3 border-b border-spotify-gray">
        <span className="text-sm font-bold" style={{ color }}>
          {NODE_TYPE_LABELS[node.node_type]}
        </span>
        <button
          onClick={() => selectNode(null)}
          aria-label="Close"
          className="text-spotify-lightgray hover:text-spotify-white"
        >
          <X size={16} />
        </button>
      </div>

      <div className="p-4 space-y-4">
        <div>
          <p className="text-xs text-spotify-lightgray uppercase tracking-wider mb-1">Name</p>
          <p className="text-sm text-spotify-white font-medium">{node.name}</p>
        </div>

        {node.description && (
          <div>
            <p className="text-xs text-spotify-lightgray uppercase tracking-wider mb-1">{node.node_type === 'human' ? 'Question for the reviewer' : 'Description'}</p>
            <p className="text-xs text-spotify-silver">{node.description}</p>
          </div>
        )}

        {(llmConfig || NODE_TYPES_WITH_LLM.includes(node.node_type)) && (
          <div>
            <p className="text-xs text-spotify-lightgray uppercase tracking-wider mb-1">LLM</p>
            <div className="text-xs text-spotify-silver"><ModelSummary config={llmConfig} /></div>
          </div>
        )}

        {prompt?.role && (
          <div>
            <p className="text-xs text-spotify-lightgray uppercase tracking-wider mb-1">Prompt Role</p>
            <p className="text-xs text-spotify-silver">{prompt.role}</p>
          </div>
        )}

        {prompt?.task && (
          <div>
            <p className="text-xs text-spotify-lightgray uppercase tracking-wider mb-1">Task</p>
            <p className="text-xs text-spotify-silver line-clamp-3">{prompt.task}</p>
          </div>
        )}

        {node.node_type === 'trigger' && (
          <>
            <div>
              <p className="text-xs text-spotify-lightgray uppercase tracking-wider mb-1">Service</p>
              <p className="text-sm text-spotify-white font-medium">
                {TRIGGER_SERVICE_LABELS[config?.trigger_service as string] ?? String(config?.trigger_service ?? 'Unknown')}
              </p>
            </div>
            <div>
              <p className="text-xs text-spotify-lightgray uppercase tracking-wider mb-1">Status</p>
              <span
                className={`inline-flex items-center gap-1.5 text-xs font-medium ${config?.is_active ? 'text-green-400' : 'text-spotify-lightgray'}`}
              >
                <span className={`w-2 h-2 rounded-full ${config?.is_active ? 'bg-green-500' : 'bg-gray-500'}`} />
                {config?.is_active ? 'Active' : 'Inactive'}
              </span>
            </div>
          </>
        )}

        <div className="flex gap-2 pt-2 border-t border-spotify-gray">
          {!NON_EDITABLE_TYPES.has(node.node_type) && (
            <Button size="sm" variant="secondary" onClick={() => onEditNode(node)}>
              <Settings size={12} /> {canBuild ? 'Edit' : 'View'}
            </Button>
          )}
          {canBuild && (
            <Button
              size="sm"
              variant="danger"
              onClick={() => removeNode(node.id).catch((err: Error) => addToast(err.message, 'error'))}
            >
              <Trash2 size={12} /> Delete
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}
