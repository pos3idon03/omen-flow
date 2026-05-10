import { useFlowStore } from '../../stores/flowStore';
import { NODE_TYPE_COLORS, NODE_TYPE_LABELS } from '../../types/node';
import type { NodeResponse } from '../../types/node';
import { TRIGGER_SERVICE_LABELS } from '../../utils/nodeDefaults';
import Button from '../shared/Button';
import { Settings, Trash2, X } from 'lucide-react';

const NON_EDITABLE_TYPES: ReadonlySet<string> = new Set(['start', 'end']);

interface NodeConfigPanelProps {
  onEditNode: (node: NodeResponse) => void;
}

export default function NodeConfigPanel({ onEditNode }: NodeConfigPanelProps) {
  const selectedNodeId = useFlowStore((s) => s.selectedNodeId);
  const getSelectedNode = useFlowStore((s) => s.getSelectedNode);
  const selectNode = useFlowStore((s) => s.selectNode);
  const removeNode = useFlowStore((s) => s.removeNode);

  const node = getSelectedNode();

  if (!selectedNodeId || !node) {
    return (
      <div className="w-64 bg-spotify-darkgray border-l border-spotify-gray h-full flex items-center justify-center">
        <p className="text-sm text-spotify-lightgray text-center px-4">
          Select a node to view its configuration
        </p>
      </div>
    );
  }

  const color = NODE_TYPE_COLORS[node.node_type];
  const config = node.config as Record<string, unknown>;
  const prompt = config?.prompt as Record<string, string> | undefined;
  const llmConfig = config?.llm_config as Record<string, unknown> | undefined;

  return (
    <div className="w-64 bg-spotify-darkgray border-l border-spotify-gray h-full overflow-y-auto">
      <div className="flex items-center justify-between px-4 py-3 border-b border-spotify-gray">
        <span className="text-sm font-bold" style={{ color }}>
          {NODE_TYPE_LABELS[node.node_type]}
        </span>
        <button
          onClick={() => selectNode(null)}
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
            <p className="text-xs text-spotify-lightgray uppercase tracking-wider mb-1">Description</p>
            <p className="text-xs text-spotify-silver">{node.description}</p>
          </div>
        )}

        {llmConfig && (
          <div>
            <p className="text-xs text-spotify-lightgray uppercase tracking-wider mb-1">LLM</p>
            <p className="text-xs text-spotify-silver">
              {String((llmConfig.llm as Record<string, string>)?.vendor_name || '')}/
              {String((llmConfig.llm as Record<string, string>)?.name || '')}
            </p>
            <p className="text-xs text-spotify-lightgray mt-0.5">
              temp: {String(llmConfig.temperature)}, tokens: {String(llmConfig.max_tokens)}
            </p>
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
                className={`inline-flex items-center gap-1.5 text-xs font-medium ${config?.is_active ? 'text-green-400' : 'text-gray-400'}`}
              >
                <span className={`w-2 h-2 rounded-full ${config?.is_active ? 'bg-green-500' : 'bg-gray-500'}`} />
                {config?.is_active ? 'Active' : 'Inactive'}
              </span>
            </div>
            {config?.tool_id && (
              <div>
                <p className="text-xs text-spotify-lightgray uppercase tracking-wider mb-1">Tool ID</p>
                <p className="text-[10px] text-spotify-silver font-mono truncate">{String(config.tool_id)}</p>
              </div>
            )}
          </>
        )}

        <div className="flex gap-2 pt-2 border-t border-spotify-gray">
          {!NON_EDITABLE_TYPES.has(node.node_type) && (
            <Button size="sm" variant="secondary" onClick={() => onEditNode(node)}>
              <Settings size={12} /> Edit
            </Button>
          )}
          <Button
            size="sm"
            variant="danger"
            onClick={() => removeNode(node.id)}
          >
            <Trash2 size={12} /> Delete
          </Button>
        </div>
      </div>
    </div>
  );
}
