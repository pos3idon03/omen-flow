import { useRef, useEffect, useCallback } from 'react';
import { Loader2 } from 'lucide-react';
import { useChatStore } from '../../stores/chatStore';
import MessageBubble from './MessageBubble';
import CompletionSummary from './CompletionSummary';
import RunningDialog from './RunningDialog';

export default function MessageList() {
  const messages = useChatStore((s) => s.getActiveMessages());
  const running = useChatStore((s) => s.running);
  const loadingHistory = useChatStore((s) => s.loadingHistory);
  const activeId = useChatStore((s) => s.activeConversationId);
  const runningConversationId = useChatStore((s) => s.runningConversationId);
  const hasMore = useChatStore((s) => activeId ? s.hasMore[activeId] ?? false : false);
  const loadMoreMessages = useChatStore((s) => s.loadMoreMessages);
  const completionData = useChatStore((s) => s.completionData);
  const isRunningHere = running && activeId === runningConversationId;

  const bottomRef = useRef<HTMLDivElement>(null);
  const sentinelRef = useRef<HTMLDivElement>(null);
  const scrollContainerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, completionData]);

  const handleIntersect = useCallback(
    (entries: IntersectionObserverEntry[]) => {
      if (entries[0]?.isIntersecting && hasMore && !loadingHistory) {
        const container = scrollContainerRef.current;
        const prevHeight = container?.scrollHeight ?? 0;

        loadMoreMessages().then(() => {
          requestAnimationFrame(() => {
            if (container) {
              const newHeight = container.scrollHeight;
              container.scrollTop += newHeight - prevHeight;
            }
          });
        });
      }
    },
    [hasMore, loadingHistory, loadMoreMessages],
  );

  useEffect(() => {
    const sentinel = sentinelRef.current;
    if (!sentinel) return;

    const observer = new IntersectionObserver(handleIntersect, {
      root: scrollContainerRef.current,
      threshold: 0.1,
    });
    observer.observe(sentinel);
    return () => observer.disconnect();
  }, [handleIntersect]);

  if (messages.length === 0 && !isRunningHere && !loadingHistory) {
    return <div className="flex-1" />;
  }

  return (
    <div ref={scrollContainerRef} className="flex-1 overflow-y-auto px-4 py-6 space-y-4">
      <div ref={sentinelRef} className="h-1" />

      {loadingHistory && (
        <div className="flex justify-center py-2" data-testid="history-loader">
          <Loader2 size={20} className="text-spotify-green animate-spin" />
        </div>
      )}

      {messages.map((msg) => {
        if (msg.role === 'interrupt' && msg.notificationChannel && msg.notificationChannel !== 'chat') return null;
        return <MessageBubble key={msg.id} message={msg} />;
      })}

      {completionData && !running && (
        <CompletionSummary
          actualDuration={completionData.actualDuration}
          stepsCount={completionData.stepsCount}
          expectedDuration={completionData.expectedDuration}
        />
      )}

      <RunningDialog />

      <div ref={bottomRef} />
    </div>
  );
}
