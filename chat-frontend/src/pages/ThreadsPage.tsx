import { useEffect, useState, useMemo, useCallback, useRef } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { Search, ArrowLeft, Bot, Loader2 } from 'lucide-react';
import Button from '../components/shared/Button';
import ChatView from '../components/chat/ChatView';
import DeepAgentChat from '../components/deepAgent/DeepAgentChat';
import NewThreadButton from '../components/threads/NewThreadButton';
import ThreadsTable from '../components/threads/ThreadsTable';
import ThreadsFilters, {
  getEmptyFilters,
  type ThreadFilters,
} from '../components/threads/ThreadsFilters';
import { useChatStore, setChatNavigate, clearChatNavigate } from '../stores/chatStore';
import { useDeepAgentStore } from '../stores/deepAgentStore';
import { useWorkflowStore } from '../stores/workflowStore';
import { useAuthStore } from '../stores/authStore';
import { useUIStore } from '../stores/uiStore';
import { listThreads, type UnifiedThreadRecord, type ThreadsFilterParams } from '../api/history';
import { deleteDeepAgentConversation, listRunningPlans } from '../api/deepAgent';
import { endOfDay, startOfDay } from '../utils/dateFilters';
import { TYPE_LABELS } from '../constants/threadTypes';

const PAGE_SIZE = 20;
const SEARCH_DEBOUNCE_MS = 300;

const TYPE_LABEL_TO_VALUE: Record<string, string> = Object.fromEntries(
  Object.entries(TYPE_LABELS).map(([k, v]) => [v, k]),
);

function useDebounce<T>(value: T, delayMs: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delayMs);
    return () => clearTimeout(timer);
  }, [value, delayMs]);
  return debounced;
}

export default function ThreadsPage() {
  const { conversationId } = useParams<{ conversationId?: string }>();
  const navigate = useNavigate();
  const fetchLLMConfigs = useWorkflowStore((s) => s.fetchLLMConfigs);
  const hydrate = useChatStore((s) => s.hydrate);
  const setMode = useChatStore((s) => s.setMode);
  const switchConversation = useChatStore((s) => s.switchConversation);
  const deleteConversation = useChatStore((s) => s.deleteConversation);
  const activeConversationId = useChatStore((s) => s.activeConversationId);
  const conversations = useChatStore((s) => s.conversations);
  const runningIds = useChatStore((s) => s.runningConversationIds);
  const loadDeepConv = useDeepAgentStore((s) => s.loadConversation);
  const user = useAuthStore((s) => s.user);
  const addToast = useUIStore((s) => s.addToast);

  const [hydrated, setHydrated] = useState(false);
  const [allThreads, setAllThreads] = useState<UnifiedThreadRecord[]>([]);
  const [search, setSearch] = useState('');
  const [filters, setFilters] = useState<ThreadFilters>(getEmptyFilters);
  const [activeDeepAgentId, setActiveDeepAgentId] = useState<string | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [loading, setLoading] = useState(false);
  const [totalThreads, setTotalThreads] = useState(0);
  const [failed, setFailed] = useState(false);
  const [runningPlans, setRunningPlans] = useState(new Map<string, string>());
  const offsetRef = useRef(0);
  /** The latest search. The answer to an older one can come after it, and is not shown. */
  const latestRef = useRef(0);

  const debouncedSearch = useDebounce(search, SEARCH_DEBOUNCE_MS);

  useEffect(() => {
    setChatNavigate(navigate);
    return () => clearChatNavigate();
  }, [navigate]);

  useEffect(() => {
    setMode('auto');
  }, [setMode]);

  const buildServerParams = useCallback((): ThreadsFilterParams => {
    const params: ThreadsFilterParams = { limit: PAGE_SIZE, offset: 0 };
    if (debouncedSearch.trim()) params.search = debouncedSearch.trim();
    if (filters.types.length === 1) {
      const typeValue = TYPE_LABEL_TO_VALUE[filters.types[0]];
      if (typeValue) params.conversation_type = typeValue;
    }
    if (filters.dateFrom) params.date_from = startOfDay(filters.dateFrom).toISOString();
    if (filters.dateTo) params.date_to = endOfDay(filters.dateTo).toISOString();
    return params;
  }, [debouncedSearch, filters.types, filters.dateFrom, filters.dateTo]);

  const fetchThreads = useCallback(async (params: ThreadsFilterParams) => {
    latestRef.current += 1;
    const mine = latestRef.current;
    setLoading(true);
    setFailed(false);
    try {
      const res = await listThreads(params);
      if (mine !== latestRef.current) return;
      setAllThreads(res.threads);
      setHasMore(res.has_more);
      setTotalThreads(res.total);
      offsetRef.current = res.threads.length;
    } catch {
      if (mine === latestRef.current) setFailed(true);
    } finally {
      if (mine === latestRef.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!user?.platform_role) return;
    fetchLLMConfigs();
    hydrate().finally(() => setHydrated(true));
  }, [fetchLLMConfigs, hydrate, user?.platform_role]);

  useEffect(() => {
    if (!user?.platform_role) return;
    const params = buildServerParams();
    fetchThreads(params);
  }, [user?.platform_role, buildServerParams, fetchThreads]);

  const loadMore = useCallback(async () => {
    if (loadingMore || !hasMore) return;
    setLoadingMore(true);
    const mine = latestRef.current;
    try {
      const params = buildServerParams();
      params.offset = offsetRef.current;
      const res = await listThreads(params);
      if (mine !== latestRef.current) return;
      setAllThreads((prev) => [...prev, ...res.threads]);
      setHasMore(res.has_more);
      setTotalThreads(res.total);
      offsetRef.current += res.threads.length;
    } catch {
      /* non-critical */
    } finally {
      setLoadingMore(false);
    }
  }, [loadingMore, hasMore, buildServerParams]);

  const deepAgentIds = useMemo(
    () => new Set(allThreads.filter((t) => t.kind === 'deep_agent').map((t) => t.id)),
    [allThreads],
  );

  // Read with the list, and again when the person comes back from a plan.
  useEffect(() => {
    if (activeDeepAgentId || deepAgentIds.size === 0) return;
    let isWanted = true;
    const read = async () => {
      const plans = await listRunningPlans();
      if (isWanted) setRunningPlans(plans);
    };
    read().catch(() => {}); // the list is right without the marks, too
    return () => { isWanted = false; };
  }, [deepAgentIds, activeDeepAgentId]);

  /** The store knows sooner than this list when a run begins or ends. */
  const threads = useMemo(() => {
    const known = new Map<string, string | undefined>(conversations.map((c) => [c.id, runningIds.has(c.id) ? c.id : c.runningRunId]));
    deepAgentIds.forEach((id) => known.set(id, runningPlans.get(id)));
    return allThreads.map((t) => (known.has(t.id) ? { ...t, running_run_id: known.get(t.id) } : t));
  }, [allThreads, conversations, runningIds, deepAgentIds, runningPlans]);

  const filteredThreads = useMemo(() => {
    let result = threads;

    if (filters.jobRoles.length > 0) {
      result = result.filter((t) => {
        const role = t.job_role_name || '—';
        return filters.jobRoles.includes(role);
      });
    }

    if (filters.types.length > 1) {
      result = result.filter((t) => {
        const label = TYPE_LABELS[t.conversation_type] || t.conversation_type;
        return filters.types.includes(label);
      });
    }

    if (filters.titles.length > 0) {
      result = result.filter((t) => filters.titles.includes(t.entity_name || 'Not Defined'));
    }

    return result;
  }, [threads, filters.jobRoles, filters.types, filters.titles]);

  useEffect(() => {
    if (!hydrated) return;
    if (!conversationId) return;

    if (deepAgentIds.has(conversationId)) {
      setActiveDeepAgentId(conversationId);
      // This runs with every message of any conversation: a plan that is here already goes on.
      if (useDeepAgentStore.getState().conversationId !== conversationId) loadDeepConv(conversationId);
      return;
    }

    if (conversationId !== activeConversationId) {
      const exists = conversations.some((c) => c.id === conversationId);
      if (exists) {
        setActiveDeepAgentId(null);
        switchConversation(conversationId);
      } else if (allThreads.length > 0) {
        navigate('/threads', { replace: true });
      }
    }
  }, [conversationId, activeConversationId, conversations, deepAgentIds, switchConversation, loadDeepConv, navigate, hydrated, allThreads.length]);

  const handleSelect = useCallback(
    (t: UnifiedThreadRecord) => {
      navigate(`/threads/${t.id}`);
    },
    [navigate],
  );

  const handleDelete = useCallback(
    async (t: UnifiedThreadRecord) => {
      try {
        if (t.kind === 'deep_agent') {
          await deleteDeepAgentConversation(t.id);
          if (activeDeepAgentId === t.id) {
            setActiveDeepAgentId(null);
            navigate('/threads', { replace: true });
          }
        } else {
          await deleteConversation(t.id);
        }
        setAllThreads((prev) => prev.filter((d) => d.id !== t.id));
      } catch {
        addToast(`The thread "${t.entity_name || t.title || 'Not Defined'}" could not be deleted. It is still in the list; try again.`, 'error');
      }
    },
    [deleteConversation, activeDeepAgentId, navigate, addToast],
  );

  const isDeepAgentDetail = !!conversationId && activeDeepAgentId === conversationId;
  const isChatDetail =
    !!conversationId && !isDeepAgentDetail && conversations.some((c) => c.id === conversationId);
  const hasDetail = isDeepAgentDetail || isChatDetail;
  const activeTitle = hasDetail
    ? allThreads.find((t) => t.id === conversationId)?.title
    : undefined;

  if (hasDetail) {
    return (
      <div className="flex h-full flex-col overflow-hidden">
        <div className="flex items-center gap-3 px-4 py-3 low:py-0.5 border-b border-spotify-gray bg-white shrink-0">
          <button
            type="button"
            aria-label="Back to the threads"
            onClick={() => {
              setActiveDeepAgentId(null);
              navigate('/threads');
            }}
            className="flex items-center justify-center p-1.5 rounded-lg text-spotify-silver hover:text-spotify-white
              hover:bg-spotify-gray/50 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green"
          >
            <ArrowLeft size={18} aria-hidden />
          </button>
          {isDeepAgentDetail && <Bot size={16} className="text-spotify-green shrink-0" />}
          {activeTitle && (
            <h2 className="text-sm font-semibold text-spotify-white truncate">{activeTitle}</h2>
          )}
          <NewThreadButton compact />
        </div>
        <div className="flex-1 flex flex-col overflow-hidden">
          {isDeepAgentDetail ? <DeepAgentChat /> : <ChatView />}
        </div>
      </div>
    );
  }

  return (
    <div className="h-full flex flex-col bg-white overflow-hidden">
      <div className="px-4 py-3 border-b border-spotify-gray shrink-0 space-y-3 low:space-y-2">
        <div className="flex items-center gap-3">
          <h1 className="text-lg font-bold text-spotify-white">Threads</h1>
          <NewThreadButton />
        </div>
        <div className="relative">
          <Search
            size={16}
            className="absolute left-3 top-1/2 -translate-y-1/2 text-spotify-lightgray"
          />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            aria-label="Search the threads"
            placeholder="Search across all columns..."
            className="spotify-input w-full pl-9 text-sm"
          />
        </div>
        <ThreadsFilters threads={allThreads} filters={filters} onChange={setFilters} />
      </div>

      <div className="flex-1 overflow-y-auto">
        {loading && allThreads.length === 0 ? (
          <div className="flex items-center justify-center py-12">
            <Loader2 size={24} className="animate-spin text-spotify-green" />
          </div>
        ) : (
          <>
            {failed && (
              <div role="alert" className="flex flex-wrap items-center gap-3 px-4 py-3 text-sm text-spotify-white">
                <p>The threads could not be loaded.</p>
                <Button size="sm" variant="secondary" onClick={() => fetchThreads(buildServerParams())}>Try again</Button>
              </div>
            )}
            {!(failed && allThreads.length === 0) && <ThreadsTable
              threads={filteredThreads}
              onSelect={handleSelect}
              onDelete={handleDelete}
            />}
            {hasMore && (
              <div className="flex items-center justify-center py-4 border-t border-spotify-gray/50">
                <button
                  onClick={loadMore}
                  disabled={loadingMore}
                  className="flex items-center gap-2 px-4 py-2 text-xs font-medium text-spotify-green
                    hover:bg-spotify-lavender rounded-lg transition-colors disabled:opacity-50"
                >
                  {loadingMore ? (
                    <>
                      <Loader2 size={14} className="animate-spin" />
                      Loading...
                    </>
                  ) : (
                    `Load more (${allThreads.length} of ${totalThreads})`
                  )}
                </button>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
