import { useEffect, useState, useCallback } from 'react';
import { MessageSquare, Plus, Trash2, Loader2 } from 'lucide-react';
import {
  listPlannerConversations,
  deletePlannerConversation,
} from '../../api/agents';
import type { PlannerConversation } from '../../types/agent';

interface AgentPlannerSidebarProps {
  activeConversationId: string | null;
  onSelect: (id: string) => void;
  onNewChat: () => void;
  refreshKey?: number;
}

export default function AgentPlannerSidebar({
  activeConversationId,
  onSelect,
  onNewChat,
  refreshKey,
}: AgentPlannerSidebarProps) {
  const [conversations, setConversations] = useState<PlannerConversation[]>([]);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      const res = await listPlannerConversations();
      setConversations(res.conversations);
    } catch {
      /* best effort */
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load, refreshKey]);

  const handleDelete = async (id: string, e: React.MouseEvent) => {
    e.stopPropagation();
    try {
      await deletePlannerConversation(id);
      setConversations((prev) => prev.filter((c) => c.id !== id));
      if (activeConversationId === id) {
        onNewChat();
      }
    } catch {
      /* best effort */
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
        {conversations.map((conv) => (
          <div
            key={conv.id}
            onClick={() => onSelect(conv.id)}
            className={`group flex items-center gap-2 px-3 py-2.5 mx-2 rounded-md cursor-pointer
              transition-colors text-sm
              ${conv.id === activeConversationId
                ? 'bg-spotify-gray text-spotify-white'
                : 'text-spotify-silver hover:text-spotify-white hover:bg-spotify-gray/50'
              }`}
          >
            <MessageSquare size={14} className="shrink-0" />
            <span className="flex-1 truncate">{conv.title}</span>
            <button
              onClick={(e) => handleDelete(conv.id, e)}
              className="opacity-0 group-hover:opacity-100 text-spotify-lightgray
                hover:text-spotify-red transition-opacity"
            >
              <Trash2 size={12} />
            </button>
          </div>
        ))}
        {!loading && conversations.length === 0 && (
          <p className="px-3 py-4 text-xs text-spotify-lightgray text-center">
            No conversations yet
          </p>
        )}
      </nav>
    </div>
  );
}
