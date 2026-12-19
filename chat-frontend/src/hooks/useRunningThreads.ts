import { useEffect, useRef } from 'react';
import { onReturn } from '../api/sse';
import { useChatStore } from '../stores/chatStore';

const LOOK_EVERY_MS = 30_000;

/** Keeps up which conversations have a run at work, also those that were started on another device. */
export function useRunningThreads(): void {
  const load = useChatStore((s) => s.loadConversations);
  const followed = useChatStore((s) => s.runningConversationIds.size);
  // A run that is followed says itself when it ends.
  const hasOthers = useChatStore((s) => s.conversations.some((c) => c.runningRunId && !s.runningConversationIds.has(c.id)));
  const before = useRef(followed);

  useEffect(() => {
    void load();
    return onReturn(() => void load());
  }, [load]);

  useEffect(() => {
    if (followed < before.current) void load();
    before.current = followed;
  }, [followed, load]);

  useEffect(() => {
    if (!hasOthers) return;
    const timer = setInterval(() => {
      if (!document.hidden) void load();
    }, LOOK_EVERY_MS);
    return () => clearInterval(timer);
  }, [hasOthers, load]);
}
