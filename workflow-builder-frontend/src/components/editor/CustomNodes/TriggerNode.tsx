import { Mail, Inbox, Send, Zap, MessageSquare, Phone, Calendar } from 'lucide-react';
import { Handle, Position } from '@xyflow/react';
import type { NodeProps } from '@xyflow/react';
import type { TriggerService } from '../../../types/node';

const SERVICE_ICONS: Record<TriggerService, React.ReactNode> = {
  chat: <MessageSquare size={16} />,
  gmail: <Mail size={16} />,
  outlook: <Inbox size={16} />,
  telegram: <Send size={16} />,
  whatsapp: <Phone size={16} />,
  google_calendar: <Calendar size={16} />,
};

const SERVICE_LABELS: Record<TriggerService, string> = {
  chat: 'Chat',
  gmail: 'Gmail',
  outlook: 'Outlook',
  telegram: 'Telegram',
  whatsapp: 'WhatsApp',
  google_calendar: 'Google Calendar',
};

export default function TriggerNode({ data, selected }: NodeProps) {
  const apiData = (data as { apiData?: { config?: Record<string, unknown> } }).apiData;
  const config = apiData?.config ?? {};
  const service = (config.trigger_service as TriggerService) || 'chat';
  const isActive = config.is_active as boolean | undefined;

  const icon = SERVICE_ICONS[service] ?? <Zap size={16} />;
  const label = SERVICE_LABELS[service] ?? 'Trigger';

  return (
    <>
      <Handle
        type="target"
        position={Position.Top}
        className="!w-3 !h-3 !border-2 !border-amber-500 !bg-spotify-node-bg"
      />
      <div
        className={`flex items-center gap-2 px-5 py-3 rounded-full border-2
          bg-spotify-node-bg shadow-sm transition-shadow duration-150
          ${selected ? 'shadow-lg shadow-amber-500/30' : ''}`}
        style={{ borderColor: '#F59E0B' }}
      >
        <span className="text-amber-500">{icon}</span>
        <span className="text-sm font-bold text-amber-500 uppercase tracking-wider">
          {label}
        </span>
        {isActive !== undefined && (
          <span
            className={`w-2 h-2 rounded-full ${isActive ? 'bg-green-500' : 'bg-gray-500'}`}
            title={isActive ? 'Active' : 'Inactive'}
          />
        )}
      </div>
      <Handle
        type="source"
        position={Position.Bottom}
        id="source-bottom"
        className="!w-3 !h-3 !border-2 !border-amber-500 !bg-spotify-node-bg"
      />
    </>
  );
}
