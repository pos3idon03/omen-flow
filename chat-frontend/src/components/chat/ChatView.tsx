import { useRef } from 'react';
import { Link } from 'react-router-dom';
import { Loader2, MessageSquare } from 'lucide-react';
import MessageList from './MessageList';
import ChatInput from './ChatInput';
import Button from '../shared/Button';
import InterruptPrompt from './InterruptPrompt';
import WorkflowConfirmation from './WorkflowConfirmation';
import { useChatStore } from '../../stores/chatStore';
import { isRunningHere, openQuestionIn } from '../../stores/runTurn';
import { useFocusAfterQuestion } from '../../hooks/useFocusAfterQuestion';
import { useAuthStore } from '../../stores/authStore';

export default function ChatView() {
  const activeId = useChatStore((s) => s.activeConversationId);
  const selectedJobPositionId = useChatStore((s) => s.selectedJobPositionId);
  const messages = useChatStore((s) => s.getActiveMessages());
  const running = useChatStore(isRunningHere);
  const loadingHistory = useChatStore((s) => s.loadingHistory);
  const proposal = useChatStore((s) => (s.pendingRouteMatch?.conversationId === s.activeConversationId ? s.pendingRouteMatch : null));
  const loadError = useChatStore((s) => (activeId ? s.historyErrors[activeId] : undefined));
  const isLoaded = useChatStore((s) => !!activeId && activeId in s.hasMore);
  const reloadHistory = useChatStore((s) => s.reloadHistory);
  const notice = useChatStore((s) => s.notice);
  const user = useAuthStore((s) => s.user);
  const boxRef = useRef<HTMLDivElement>(null);
  const question = openQuestionIn(messages);
  useFocusAfterQuestion(!!question, running, boxRef);

  const hasJobPosition = !!selectedJobPositionId;
  const canSend = hasJobPosition || !!activeId;
  const isEmpty = messages.length === 0 && !running && !proposal;
  const isLoading = isEmpty && !loadError && (activeId ? !isLoaded : loadingHistory);
  const isWelcome = isEmpty && !activeId && !isLoading;

  const displayName = user?.username?.split('@')[0] ?? '';

  if (isLoading) {
    return (
      <div role="status" className="flex-1 flex items-center justify-center bg-white">
        <Loader2 size={28} className="text-spotify-green animate-spin" aria-hidden />
        <span className="sr-only">Loading the conversation...</span>
      </div>
    );
  }

  const failedLoad = loadError && (
    <div role="alert" className="flex flex-wrap items-center justify-center gap-3 px-5 py-3 text-sm">
      <p className="text-spotify-red break-words">This conversation could not be loaded. {loadError}</p>
      <Button size="sm" variant="secondary" onClick={() => void reloadHistory()}>Try again</Button>
    </div>
  );
  // Nobody knows here what was asked last, so nothing can be sent.
  if (isEmpty && failedLoad) return <div className="flex-1 flex items-center justify-center bg-white">{failedLoad}</div>;

  if (isWelcome && hasJobPosition) {
    return (
      <div className="flex-1 min-h-0 flex flex-col items-center overflow-y-auto bg-white px-4">
        <div className="flex-1" />
        <div className="animate-fadeIn shrink-0 text-center mb-4">
          {displayName && (
            <h1 className="text-xl font-semibold text-spotify-silver mb-1">
              Hi {displayName}
            </h1>
          )}
          <p className="text-3xl font-light text-spotify-white">
            Where should we start?
          </p>
        </div>
        <div className="w-full max-w-[720px] shrink-0 animate-fadeIn" style={{ animationDelay: '0.15s' }}>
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

  return (
    <div className="flex-1 flex flex-col overflow-hidden bg-white">
      {failedLoad}
      <MessageList>{question && !running && <InterruptPrompt key={question.id} message={question} />}</MessageList>

      {proposal && !running && (
        <div className="min-h-[96px] max-h-[60%] overflow-y-auto border-t border-spotify-gray">
          <WorkflowConfirmation pending={proposal} />
        </div>
      )}

      {notice && notice.conversationId === activeId && (
        <p
          role={notice.failed ? 'alert' : 'status'}
          className={`shrink-0 px-5 pt-3 text-sm break-words ${notice.failed ? 'text-spotify-red' : 'text-spotify-silver'}`}
        >
          {notice.text}
          {notice.planId && (
            <>
              {' '}
              <Link
                to={`/deep-agent/${notice.planId}`}
                className="font-medium text-spotify-green underline rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green"
              >
                Open the plan
              </Link>
            </>
          )}
        </p>
      )}

      {/* A reviewer answers, not the person here. */}
      {!(question?.question?.forReviewer && !running) && (
        <div ref={boxRef} className="shrink-0">
          <ChatInput disabled={!canSend} question={question} />
        </div>
      )}
    </div>
  );
}
