import { useEffect, useState } from 'react';
import { useChannelStore } from '../../stores/channelStore';
import { useUIStore } from '../../stores/uiStore';
import { Mail, Inbox, Send, Plus, Trash2, Loader2, MessageCircle, Calendar } from 'lucide-react';
import type { TriggerChannel } from '../../types/channel';
import AddChannelModal from '../modals/AddChannelModal';

const CHANNEL_ICONS: Record<string, React.ReactNode> = {
  gmail: <Mail size={20} />,
  outlook: <Inbox size={20} />,
  telegram: <Send size={20} />,
  whatsapp: <MessageCircle size={20} />,
  google_calendar: <Calendar size={20} />,
};

const CHANNEL_COLORS: Record<string, string> = {
  gmail: 'text-red-400',
  outlook: 'text-blue-400',
  telegram: 'text-sky-400',
  whatsapp: 'text-green-400',
  google_calendar: 'text-yellow-400',
};

interface ChannelsSidebarProps {
  collapsed: boolean;
}

export default function ChannelsSidebar({ collapsed }: ChannelsSidebarProps) {
  const channels = useChannelStore((s) => s.channels);
  const fetchChannels = useChannelStore((s) => s.fetchChannels);
  const activateChannel = useChannelStore((s) => s.activateChannel);
  const deactivateChannel = useChannelStore((s) => s.deactivateChannel);
  const deleteChannel = useChannelStore((s) => s.deleteChannel);
  const addToast = useUIStore((s) => s.addToast);

  const [addModalOpen, setAddModalOpen] = useState(false);
  const [editChannel, setEditChannel] = useState<TriggerChannel | null>(null);
  const [togglingId, setTogglingId] = useState<string | null>(null);

  useEffect(() => {
    fetchChannels();
  }, [fetchChannels]);

  const handleToggle = async (ch: TriggerChannel) => {
    setTogglingId(ch.id);
    try {
      if (ch.is_active) {
        await deactivateChannel(ch.id);
        addToast(`${ch.name} deactivated`, 'success');
      } else {
        await activateChannel(ch.id);
        addToast(`${ch.name} activated`, 'success');
      }
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setTogglingId(null);
    }
  };

  const handleDelete = async (ch: TriggerChannel) => {
    if (!confirm(`Delete channel "${ch.name}"?`)) return;
    try {
      await deleteChannel(ch.id);
      addToast('Channel deleted', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  };

  return (
    <>
      <div className="py-3 border-t border-spotify-gray">
        <div className="flex items-center gap-3 px-4 py-2.5 mx-2">
          {!collapsed && (
            <span className="flex-1 text-sm font-medium text-spotify-silver">
              Channels
            </span>
          )}
          <button
            onClick={() => {
              setEditChannel(null);
              setAddModalOpen(true);
            }}
            className={`p-1 rounded hover:bg-spotify-gray/50 text-spotify-silver hover:text-spotify-green transition-colors ${
              collapsed ? 'mx-auto' : ''
            }`}
            title="Add Channel"
          >
            <Plus size={18} />
          </button>
        </div>

        {channels.length === 0 && !collapsed && (
          <p className="text-xs text-spotify-lightgray px-6">No channels</p>
        )}

        <div className="flex flex-col gap-0.5">
          {channels.map((ch) => (
            <div
              key={ch.id}
              className={`group relative flex items-center gap-3 px-4 py-2.5 mx-2 rounded-md hover:bg-spotify-gray/40 transition-colors ${
                collapsed ? 'justify-center' : ''
              }`}
            >
              <span className={`shrink-0 ${CHANNEL_COLORS[ch.channel_type] || 'text-spotify-silver'}`}>
                {CHANNEL_ICONS[ch.channel_type] ?? <Mail size={20} />}
              </span>

              {!collapsed && (
                <>
                  <button
                    className="flex-1 min-w-0 text-left"
                    onClick={() => {
                      setEditChannel(ch);
                      setAddModalOpen(true);
                    }}
                  >
                    <p className="text-sm text-spotify-white truncate">{ch.name}</p>
                  </button>

                  <button
                    onClick={() => handleToggle(ch)}
                    disabled={togglingId === ch.id}
                    className={`relative inline-flex h-4 w-7 shrink-0 items-center rounded-full transition-colors ${
                      ch.is_active ? 'bg-spotify-green' : 'bg-spotify-lightgray/40'
                    }`}
                    title={ch.is_active ? 'Deactivate' : 'Activate'}
                  >
                    <span
                      className={`inline-block h-3 w-3 rounded-full bg-white transition-transform ${
                        ch.is_active ? 'translate-x-3.5' : 'translate-x-0.5'
                      }`}
                    />
                    {togglingId === ch.id && (
                      <Loader2 size={10} className="absolute inset-0 m-auto animate-spin text-white" />
                    )}
                  </button>

                  <button
                    onClick={() => handleDelete(ch)}
                    className="p-0.5 rounded text-spotify-lightgray hover:text-red-400 transition-colors shrink-0"
                    title="Delete"
                  >
                    <Trash2 size={14} />
                  </button>
                </>
              )}

              {collapsed && (
                <span
                  className={`absolute right-2 top-1/2 -translate-y-1/2 w-1.5 h-1.5 rounded-full ${
                    ch.is_active ? 'bg-spotify-green' : 'bg-spotify-lightgray'
                  }`}
                />
              )}
            </div>
          ))}
        </div>
      </div>

      <AddChannelModal
        open={addModalOpen}
        onClose={() => {
          setAddModalOpen(false);
          setEditChannel(null);
        }}
        existingChannel={editChannel}
      />
    </>
  );
}
