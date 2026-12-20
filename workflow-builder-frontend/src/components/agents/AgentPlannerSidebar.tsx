import { useEffect, useState, useCallback } from 'react';
import { Plus, Loader2 } from 'lucide-react';
import {
  listPlannerConversations,
  deletePlannerConversation,
} from '../../api/agents';
import type { PlannerConversation } from '../../types/agent';
import { useUIStore } from '../../stores/uiStore';
import ConversationRow from './ConversationRow';
import ListFailed from './ListFailed';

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
  const [failed, setFailed] = useState(false);
  const addToast = useUIStore((s) => s.addToast);

  const load = useCallback(async () => {
    setFailed(false);
    try {
      const res = await listPlannerConversations();
      setConversations(res.conversations);
    } catch {
      setFailed(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load, refreshKey]);

  const handleDelete = async (id: string) => {
    try {
      await deletePlannerConversation(id);
      setConversations((prev) => prev.filter((c) => c.id !== id));
      if (activeConversationId === id) {
        onNewChat();
      }
    } catch {
      addToast('The conversation could not be deleted. It is still in the list; try again.', 'error');
    }
  };

  return (
    <div className="w-full md:w-56 shrink-0 flex flex-col md:h-full max-md:max-h-40 border-b md:border-b-0 md:border-r border-spotify-gray bg-spotify-black/50">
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
          <ConversationRow
            key={conv.id}
            title={conv.title}
            active={conv.id === activeConversationId}
            onSelect={() => onSelect(conv.id)}
            onDelete={() => handleDelete(conv.id)}
          />
        ))}
        {failed && <ListFailed what="conversations" onRetry={() => { setLoading(true); void load(); }} />}
        {!loading && !failed && conversations.length === 0 && (
          <p className="px-3 py-4 text-xs text-spotify-lightgray text-center">
            No conversations yet
          </p>
        )}
      </nav>
    </div>
  );
}
