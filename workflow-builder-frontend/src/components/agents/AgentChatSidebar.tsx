import { useEffect, useState, useCallback } from 'react';
import { MessageSquare, Plus, Trash2, Loader2 } from 'lucide-react';
import { listChatThreads, deleteChatThread } from '../../api/agents';
import { useUIStore } from '../../stores/uiStore';
import type { AgentThreadSummary } from '../../types/agent';

interface AgentChatSidebarProps {
  agentId: string;
  activeThreadId: string | null;
  onSelect: (threadId: string) => void;
  onNewChat: () => void;
  refreshKey?: number;
}

export default function AgentChatSidebar({
  agentId,
  activeThreadId,
  onSelect,
  onNewChat,
  refreshKey,
}: AgentChatSidebarProps) {
  const [threads, setThreads] = useState<AgentThreadSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const addToast = useUIStore((s) => s.addToast);

  const load = useCallback(async () => {
    try {
      const result = await listChatThreads(agentId);
      setThreads(result);
    } catch {
      /* best effort */
    } finally {
      setLoading(false);
    }
  }, [agentId]);

  useEffect(() => {
    load();
  }, [load, refreshKey]);

  const handleDelete = async (threadId: string, e: React.MouseEvent) => {
    e.stopPropagation();
    try {
      await deleteChatThread(agentId, threadId);
      setThreads((prev) => prev.filter((t) => t.thread_id !== threadId));
      if (activeThreadId === threadId) {
        onNewChat();
      }
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  };

  return (
    <div className="w-56 shrink-0 flex flex-col h-full border-r border-spotify-gray bg-spotify-black/50">
      <div className="p-3 border-b border-spotify-gray">
        <button
          onClick={onNewChat}
          className="w-full flex items-center gap-2 px-3 py-2 rounded-md text-sm
            text-spotify-white bg-spotify-green/20 hover:bg-spotify-green/30 transition-colors"
        >
          <Plus size={14} />
          New Chat
        </button>
      </div>

      <nav className="flex-1 overflow-y-auto py-2">
        {loading && (
          <div className="flex justify-center py-4">
            <Loader2 size={16} className="animate-spin text-spotify-lightgray" />
          </div>
        )}
        {threads.map((t) => (
          <div
            key={t.thread_id}
            onClick={() => onSelect(t.thread_id)}
            className={`group flex items-center gap-2 px-3 py-2.5 mx-2 rounded-md cursor-pointer
              transition-colors text-sm
              ${t.thread_id === activeThreadId
                ? 'bg-spotify-gray text-spotify-white'
                : 'text-spotify-silver hover:text-spotify-white hover:bg-spotify-gray/50'
              }`}
          >
            <MessageSquare size={14} className="shrink-0" />
            <span className="flex-1 truncate">{t.last_message}</span>
            <button
              type="button"
              aria-label={`Delete conversation: ${t.last_message}`}
              onClick={(e) => handleDelete(t.thread_id, e)}
              className="opacity-0 group-hover:opacity-100 focus-visible:opacity-100 text-spotify-lightgray
                hover:text-spotify-red transition-opacity"
            >
              <Trash2 size={12} />
            </button>
          </div>
        ))}
        {!loading && threads.length === 0 && (
          <p className="px-3 py-4 text-xs text-spotify-lightgray text-center">
            No threads yet
          </p>
        )}
      </nav>
    </div>
  );
}
