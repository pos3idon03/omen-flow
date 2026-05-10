import { Bot, Crown, GitBranch, User, Play, Mail, Inbox, Send, Network, Shuffle, MessageSquare, FileSearch } from 'lucide-react';
import type { NodeType, TriggerService } from '../../types/node';
import { NODE_TYPE_COLORS, NODE_TYPE_LABELS } from '../../types/node';
import { NODE_TYPE_DESCRIPTIONS, TRIGGER_SERVICE_LABELS, TRIGGER_SERVICE_DESCRIPTIONS } from '../../utils/nodeDefaults';

type PaletteItem = { type: NodeType; icon: React.ReactNode };

type TriggerItem = {
  service: TriggerService;
  icon: React.ReactNode;
};

const CONTROL_FLOW_ITEMS: PaletteItem[] = [
  { type: 'start', icon: <Play size={16} /> },
];

const LOGIC_ITEMS: PaletteItem[] = [
  { type: 'agent', icon: <Bot size={16} /> },
  { type: 'supervisor', icon: <Crown size={16} /> },
  { type: 'router', icon: <GitBranch size={16} /> },
  { type: 'human', icon: <User size={16} /> },
  { type: 'rag', icon: <Network size={16} /> },
  { type: 'document_ingestion', icon: <FileSearch size={16} /> },
  { type: 'transformer', icon: <Shuffle size={16} /> },
];

const TRIGGER_ITEMS: TriggerItem[] = [
  { service: 'chat', icon: <MessageSquare size={16} /> },
  { service: 'gmail', icon: <Mail size={16} /> },
  { service: 'outlook', icon: <Inbox size={16} /> },
  { service: 'telegram', icon: <Send size={16} /> },
];

interface NodePaletteProps {
  onAddNode: (type: NodeType, initialConfig?: Record<string, unknown>) => void;
}

function PaletteButton({
  type,
  icon,
  onAddNode,
}: PaletteItem & { onAddNode: (t: NodeType) => void }) {
  return (
    <button
      onClick={() => onAddNode(type)}
      className="flex items-start gap-2.5 p-2.5 rounded-lg hover:bg-spotify-gray/60
        transition-colors text-left group"
    >
      <span
        className="mt-0.5 shrink-0"
        style={{ color: NODE_TYPE_COLORS[type] }}
      >
        {icon}
      </span>
      <div className="min-w-0">
        <p className="text-sm font-medium text-spotify-white group-hover:text-spotify-green transition-colors">
          {NODE_TYPE_LABELS[type]}
        </p>
        <p className="text-[10px] text-spotify-lightgray leading-tight mt-0.5">
          {NODE_TYPE_DESCRIPTIONS[type]}
        </p>
      </div>
    </button>
  );
}

function TriggerButton({
  service,
  icon,
  onAddNode,
}: TriggerItem & {
  onAddNode: (type: NodeType, initialConfig?: Record<string, unknown>) => void;
}) {
  return (
    <button
      onClick={() => onAddNode('trigger', { trigger_service: service })}
      className="flex items-start gap-2.5 p-2.5 rounded-lg hover:bg-spotify-gray/60
        transition-colors text-left group"
    >
      <span className="mt-0.5 shrink-0" style={{ color: '#F59E0B' }}>
        {icon}
      </span>
      <div className="min-w-0">
        <p className="text-sm font-medium text-spotify-white group-hover:text-amber-400 transition-colors">
          {TRIGGER_SERVICE_LABELS[service]}
        </p>
        <p className="text-[10px] text-spotify-lightgray leading-tight mt-0.5">
          {TRIGGER_SERVICE_DESCRIPTIONS[service]}
        </p>
      </div>
    </button>
  );
}

export default function NodePalette({ onAddNode }: NodePaletteProps) {
  return (
    <div className="w-56 bg-spotify-darkgray border-r border-spotify-gray h-full overflow-y-auto p-3">
      <h3 className="text-xs font-bold uppercase tracking-wider text-spotify-silver mb-3 px-1">
        Control Flow
      </h3>
      <div className="flex flex-col gap-1.5 mb-4">
        {CONTROL_FLOW_ITEMS.map((item) => (
          <PaletteButton key={item.type} {...item} onAddNode={onAddNode} />
        ))}
      </div>

      <h3 className="text-xs font-bold uppercase tracking-wider text-spotify-silver mb-3 px-1">
        Node Types
      </h3>
      <div className="flex flex-col gap-1.5 mb-4">
        {LOGIC_ITEMS.map((item) => (
          <PaletteButton key={item.type} {...item} onAddNode={onAddNode} />
        ))}
      </div>

      <h3 className="text-xs font-bold uppercase tracking-wider text-spotify-silver mb-3 px-1">
        Triggers
      </h3>
      <div className="flex flex-col gap-1.5">
        {TRIGGER_ITEMS.map((item) => (
          <TriggerButton key={item.service} {...item} onAddNode={onAddNode} />
        ))}
      </div>
    </div>
  );
}
