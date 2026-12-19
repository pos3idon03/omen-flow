import { useRef, useEffect, useCallback, useLayoutEffect, type ReactNode } from 'react';
import { Loader2 } from 'lucide-react';
import { useChatStore } from '../../stores/chatStore';
import { isRunningHere, openProposalIn, openQuestionIn } from '../../stores/runTurn';
import { isAboutTool } from '../../utils/actionReview';
import MessageBubble from './MessageBubble';
import CompletionSummary from './CompletionSummary';
import RunningDialog from './RunningDialog';

interface MessageListProps {
  /** Comes after the last message, for example the buttons that answer it. */
  children?: ReactNode;
}

export default function MessageList({ children }: MessageListProps) {
  const messages = useChatStore((s) => s.getActiveMessages());
  const running = useChatStore(isRunningHere);
  const loadingHistory = useChatStore((s) => s.loadingHistory);
  const activeId = useChatStore((s) => s.activeConversationId);
  const hasMore = useChatStore((s) => activeId ? s.hasMore[activeId] ?? false : false);
  const loadMoreMessages = useChatStore((s) => s.loadMoreMessages);
  const hasPlan = useChatStore((s) => isRunningHere(s) && s.activePlans.length > 0);
  const completionData = useChatStore((s) => s.completionData);

  const bottomRef = useRef<HTMLDivElement>(null);
  const sentinelRef = useRef<HTMLDivElement>(null);
  const scrollContainerRef = useRef<HTMLDivElement>(null);

  const open = openQuestionIn(messages);
  const proposal = openProposalIn(messages);
  const lastId = messages[messages.length - 1]?.id;
  // Before the effects of a card that comes with the same change: it scrolls its own top into view.
  useLayoutEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [lastId, completionData]);
  // The dialog comes after the message that began the run.
  useLayoutEffect(() => {
    if (running) bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [running]);
  // It grows with its plan. Whoever reads further up stays there.
  useLayoutEffect(() => {
    const box = scrollContainerRef.current;
    if (hasPlan && box && box.scrollHeight - box.scrollTop - box.clientHeight < 240) {
      bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
    }
  }, [hasPlan]);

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

  if (messages.length === 0 && !running && !loadingHistory) {
    return <div className="flex-1" />;
  }

  return (
    <div ref={scrollContainerRef} className="flex-1 overflow-y-auto px-4 py-6 space-y-4">
      <div ref={sentinelRef} className="h-1" />

      {loadingHistory && (
        <div className="flex justify-center py-2" data-testid="history-loader">
          <Loader2 size={20} className="text-spotify-green animate-spin motion-reduce:animate-none" />
        </div>
      )}

      {messages.map((msg) => {
        // A card shows them instead.
        if (msg === proposal || (msg === open && isAboutTool(msg.question?.metadata))) return null;
        if (!msg.closedReason && msg.notificationChannel && msg.notificationChannel !== 'chat') return null;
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

      {children}

      <div ref={bottomRef} />
    </div>
  );
}
