import { useEffect, useState, useCallback } from 'react';
import { Plus, Loader2 } from 'lucide-react';
import { listChatThreads, deleteChatThread } from '../../api/agents';
import { useUIStore } from '../../stores/uiStore';
import type { AgentThreadSummary } from '../../types/agent';
import ConversationRow from './ConversationRow';
import ListFailed from './ListFailed';

const LOOK_MS = 15_000;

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
  const [failed, setFailed] = useState(false);
  const addToast = useUIStore((s) => s.addToast);

  const load = useCallback(async () => {
    setFailed(false);
    try {
      const result = await listChatThreads(agentId);
      setThreads(result);
    } catch {
      setFailed(true);
    } finally {
      setLoading(false);
    }
  }, [agentId]);

  useEffect(() => {
    load();
  }, [load, refreshKey]);

  const isAnyWorking = threads.some((t) => t.running_run_id);
  // Their ends are not heard of here. A list that cannot be read now stays as it is.
  useEffect(() => {
    if (!isAnyWorking) return;
    const timer = setInterval(() => {
      if (!document.hidden) listChatThreads(agentId).then(setThreads).catch(() => {});
    }, LOOK_MS);
    return () => clearInterval(timer);
  }, [isAnyWorking, agentId]);

  const handleDelete = async (threadId: string) => {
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
        {threads.map((t) => (
          <ConversationRow
            key={t.thread_id}
            title={t.last_message}
            active={t.thread_id === activeThreadId}
            working={!!t.running_run_id}
            onSelect={() => onSelect(t.thread_id)}
            onDelete={() => handleDelete(t.thread_id)}
          />
        ))}
        {failed && <ListFailed what="threads" onRetry={() => { setLoading(true); void load(); }} />}
        {!loading && !failed && threads.length === 0 && (
          <p className="px-3 py-4 text-xs text-spotify-lightgray text-center">
            No threads yet
          </p>
        )}
      </nav>
    </div>
  );
}
