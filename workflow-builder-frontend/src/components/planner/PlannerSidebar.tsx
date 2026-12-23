import { useEffect, useState, useCallback } from 'react';
import { Plus, Loader2 } from 'lucide-react';
import type { PlannerEntry } from '../../types/planner';
import { useUIStore } from '../../stores/uiStore';
import ConversationRow from '../agents/ConversationRow';
import ListFailed from '../agents/ListFailed';

export interface PlannerSidebarProps {
  activeConversationId: string | null;
  onSelect: (id: string) => void;
  onNewChat: () => void;
  refreshKey?: number;
}

interface Conversations {
  /** Both stay the same from one render to the next. */
  list: () => Promise<{ conversations: PlannerEntry[] }>;
  remove: (id: string) => Promise<void>;
  /** On top of a column, not beside it. */
  isOnTop?: boolean;
}

/** The conversations with a planner. */
export default function PlannerSidebar({
  activeConversationId,
  onSelect,
  onNewChat,
  refreshKey,
  list,
  remove,
  isOnTop,
}: PlannerSidebarProps & Conversations) {
  const [conversations, setConversations] = useState<PlannerEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const addToast = useUIStore((s) => s.addToast);

  const load = useCallback(async () => {
    setFailed(false);
    try {
      const res = await list();
      setConversations(res.conversations);
    } catch {
      setFailed(true);
    } finally {
      setLoading(false);
    }
  }, [list]);

  useEffect(() => {
    load();
  }, [load, refreshKey]);

  const handleDelete = async (id: string) => {
    try {
      await remove(id);
      setConversations((prev) => prev.filter((c) => c.id !== id));
      if (activeConversationId === id) {
        onNewChat();
      }
    } catch {
      addToast('The conversation could not be deleted. It is still in the list; try again.', 'error');
    }
  };

  return (
    <div
      className={`w-full shrink-0 flex flex-col border-b border-line bg-canvas ${
        isOnTop ? 'max-h-40' : 'md:w-56 md:h-full max-md:max-h-40 md:border-b-0 md:border-r'}`}
    >
      <div className="p-3 border-b border-line">
        <button
          onClick={onNewChat}
          className="w-full flex items-center gap-2 px-3 py-2 rounded-md text-sm
            text-ink bg-accent-soft hover:bg-accent-soft transition-colors"
        >
          <Plus size={14} />
          New Chat
        </button>
      </div>

      <nav className="flex-1 overflow-y-auto py-2">
        {loading && (
          <div className="flex justify-center py-4">
            <Loader2 size={16} className="animate-spin text-ink-subtle" />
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
          <p className="px-3 py-4 text-xs text-ink-subtle text-center">
            No conversations yet
          </p>
        )}
      </nav>
    </div>
  );
}
