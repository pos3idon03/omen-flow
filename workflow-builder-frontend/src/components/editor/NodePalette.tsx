import { Bot, Code2, GitBranch, Hash, MessageSquare, Play, Send, Square, User } from 'lucide-react';
import type { NodeType, TriggerService } from '../../types/node';
import { NODE_TYPE_COLORS, NODE_TYPE_LABELS } from '../../types/node';
import { NODE_TYPE_DESCRIPTIONS, TRIGGER_SERVICE_LABELS, TRIGGER_SERVICE_DESCRIPTIONS } from '../../utils/nodeDefaults';
import { useFlowStore } from '../../stores/flowStore';

type PaletteItem = { type: NodeType; service?: TriggerService; icon: React.ReactNode };

const GROUPS: { title: string; items: PaletteItem[] }[] = [
  {
    title: 'Start with',
    items: [
      { type: 'trigger', service: 'chat', icon: <MessageSquare size={16} /> },
      { type: 'trigger', service: 'telegram', icon: <Send size={16} /> },
      { type: 'trigger', service: 'slack', icon: <Hash size={16} /> },
      { type: 'start', icon: <Play size={16} /> },
      { type: 'end', icon: <Square size={16} /> },
    ],
  },
  {
    title: 'Do the work',
    items: [
      { type: 'agent', icon: <Bot size={16} /> },
      { type: 'transformer', icon: <Code2 size={16} /> },
    ],
  },
  {
    title: 'Steer the flow',
    items: [
      { type: 'router', icon: <GitBranch size={16} /> },
      { type: 'human', icon: <User size={16} /> },
    ],
  },
];

interface NodePaletteProps {
  onAddNode: (type: NodeType, initialConfig?: Record<string, unknown>) => void;
}

export default function NodePalette({ onAddNode }: NodePaletteProps) {
  const hasStart = useFlowStore((s) => s.nodes.some((n) => n.type === 'start'));
  const hasEnd = useFlowStore((s) => s.nodes.some((n) => n.type === 'end'));
  const isThere = (type: NodeType) => (type === 'start' && hasStart) || (type === 'end' && hasEnd);

  return (
    <div className="w-56 bg-spotify-darkgray border-r border-spotify-gray h-full overflow-y-auto p-3 space-y-4">
      {GROUPS.map((group) => (
        <section key={group.title} aria-label={group.title}>
          <h3 className="text-xs font-bold text-spotify-silver mb-2 px-1">{group.title}</h3>
          <div className="flex flex-col gap-1">
            {group.items.filter((item) => !isThere(item.type)).map(({ type, service, icon }) => (
              <button
                key={service ?? type}
                type="button"
                onClick={() => (service ? onAddNode(type, { trigger_service: service }) : onAddNode(type))}
                className="flex items-start gap-2.5 p-2.5 rounded-lg hover:bg-spotify-gray/60
                  transition-colors text-left group"
              >
                <span className="mt-0.5 shrink-0" style={{ color: NODE_TYPE_COLORS[type] }}>
                  {icon}
                </span>
                <div className="min-w-0">
                  <p className="text-sm font-medium text-spotify-white group-hover:text-spotify-green transition-colors">
                    {service ? TRIGGER_SERVICE_LABELS[service] : NODE_TYPE_LABELS[type]}
                  </p>
                  <p className="text-[11px] text-spotify-lightgray leading-tight mt-0.5">
                    {service ? TRIGGER_SERVICE_DESCRIPTIONS[service] : NODE_TYPE_DESCRIPTIONS[type]}
                  </p>
                </div>
              </button>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}
