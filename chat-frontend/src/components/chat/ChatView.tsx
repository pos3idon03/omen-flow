import { Loader2, MessageSquare } from 'lucide-react';
import MessageList from './MessageList';
import ChatInput from './ChatInput';
import InterruptPrompt from './InterruptPrompt';
import WorkflowConfirmation from './WorkflowConfirmation';
import { useChatStore } from '../../stores/chatStore';
import { useAuthStore } from '../../stores/authStore';

export default function ChatView() {
  const activeId = useChatStore((s) => s.activeConversationId);
  const selectedJobPositionId = useChatStore((s) => s.selectedJobPositionId);
  const messages = useChatStore((s) => s.getActiveMessages());
  const running = useChatStore((s) => s.running);
  const loadingHistory = useChatStore((s) => s.loadingHistory);
  const pendingRouteMatch = useChatStore((s) => s.pendingRouteMatch);
  const interruptPending = useChatStore((s) => s.interruptPending);
  const user = useAuthStore((s) => s.user);

  const hasJobPosition = !!selectedJobPositionId;
  const canSend = hasJobPosition || !!activeId;
  const isEmpty = messages.length === 0 && !running && !pendingRouteMatch;
  const isLoading = isEmpty && (loadingHistory || !!activeId);
  const isWelcome = isEmpty && !isLoading;

  const displayName = user?.username?.split('@')[0] ?? '';

  if (isLoading) {
    return (
      <div className="flex-1 flex items-center justify-center bg-white">
        <Loader2 size={28} className="text-spotify-green animate-spin" />
      </div>
    );
  }

  if (isWelcome && hasJobPosition) {
    return (
      <div className="flex-1 flex flex-col items-center bg-white px-4">
        <div className="flex-1" />
        <div className="animate-fadeIn text-center mb-4">
          {displayName && (
            <h1 className="text-xl font-semibold text-spotify-silver mb-1">
              Hi {displayName}
            </h1>
          )}
          <p className="text-3xl font-light text-spotify-white">
            Where should we start?
          </p>
        </div>
        <div className="w-full max-w-[720px] animate-fadeIn" style={{ animationDelay: '0.15s' }}>
          <ChatInput disabled={!canSend} />
        </div>
        <div className="flex-1" />
      </div>
    );
  }

  if (isWelcome && !hasJobPosition) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center bg-white px-4">
        <div className="animate-fadeIn text-center">
          <MessageSquare size={48} className="mx-auto text-spotify-gray mb-4" />
          <h2 className="text-lg font-semibold text-spotify-silver mb-2">
            No conversation selected
          </h2>
          <p className="text-sm text-spotify-lightgray max-w-md">
            Select a conversation from the list or start a new one by choosing a position from the sidebar.
          </p>
        </div>
      </div>
    );
  }

  const lastInterrupt = interruptPending && !running
    ? [...messages].reverse().find((m) => m.role === 'interrupt')
    : null;

  return (
    <div className="flex-1 flex flex-col overflow-hidden bg-white">
      <MessageList />

      {pendingRouteMatch && !running && (
        <div className="shrink-0 border-t border-spotify-gray">
          <WorkflowConfirmation pending={pendingRouteMatch} />
        </div>
      )}

      {lastInterrupt && (
        <div className="shrink-0 border-t border-spotify-gray">
          <InterruptPrompt
            prompt={lastInterrupt.content}
            nodeName={lastInterrupt.interruptNode}
            content={lastInterrupt.interruptContent}
            interruptType={lastInterrupt.interruptType}
            notificationChannel={lastInterrupt.notificationChannel}
          />
        </div>
      )}

      <ChatInput disabled={!canSend} />
    </div>
  );
}
