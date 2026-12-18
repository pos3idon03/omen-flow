import { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { Briefcase, MessageSquare, ClipboardCheck } from 'lucide-react';
import { useAuthStore } from '../stores/authStore';
import { useChatStore, setChatNavigate, clearChatNavigate } from '../stores/chatStore';
import { useDeepAgentStore } from '../stores/deepAgentStore';
import ChatInput from '../components/chat/ChatInput';
import DeepAgentInput from '../components/deepAgent/DeepAgentInput';
import DeepAgentChat from '../components/deepAgent/DeepAgentChat';
import { GENERAL_ASSISTANT_ID } from '../constants/agents';

const ANSWERERS = { general: 'General tasks', complex: 'Complex tasks' } as const;
type Answerer = keyof typeof ANSWERERS;

export default function HomePage() {
  const user = useAuthStore((s) => s.user);
  const navigate = useNavigate();
  const hydrate = useChatStore((s) => s.hydrate);
  const planStatus = useDeepAgentStore((s) => s.planStatus);
  const planId = useDeepAgentStore((s) => s.conversationId);
  const location = useLocation();
  /** Set when the person came for a new thread. The plan that was open then does not take the page. */
  const [newThread] = useState(() => (location.state?.newThread ? { besidePlan: planId } : null));
  const [answerer, setAnswerer] = useState<Answerer>('general');

  useEffect(() => {
    setChatNavigate(navigate);
    return () => clearChatNavigate();
  }, [navigate]);

  useEffect(() => {
    // Only once: a reload and the way back are ordinary visits.
    if (newThread) navigate('/', { replace: true });
  }, [newThread, navigate]);

  useEffect(() => {
    if (user?.platform_role) {
      hydrate();
    }
  }, [hydrate, user?.platform_role]);

  if (user && !user.platform_role) {
    return (
      <div className="flex h-full items-center justify-center p-8">
        <div className="max-w-md text-center text-spotify-silver text-sm leading-relaxed">
          Your account does not have a platform role yet. Ask an administrator to assign you in
          Roles Management so you can use chat.
        </div>
      </div>
    );
  }

  const isDeepAgentActive = planStatus !== 'idle';
  const isPlanBeside = isDeepAgentActive && !!planId && newThread?.besidePlan === planId;

  if (isDeepAgentActive && !isPlanBeside) {
    return (
      <div className="flex h-full overflow-hidden">
        <div className="flex-1 min-w-0 flex flex-col">
          <DeepAgentChat />
        </div>
      </div>
    );
  }

  const displayName = user?.username?.split('@')[0] ?? '';

  return (
    <div className="h-full overflow-y-auto">
      <div className="flex min-h-full flex-col items-center justify-center px-4 py-6 md:px-8">
        <div className="animate-fadeIn text-center w-full max-w-2xl">
          {displayName && (
            <h1 className="text-2xl font-semibold text-spotify-white mb-2">
              Welcome back, {displayName}
            </h1>
          )}
          <p className="text-spotify-silver mb-4 low:mb-2">What can I help you with?</p>

          <div
            role="radiogroup"
            aria-label="Who answers"
            className="inline-flex gap-1 mb-2 p-1 rounded-full border border-spotify-gray bg-spotify-darkgray"
          >
            {(Object.keys(ANSWERERS) as Answerer[]).map((id) => (
              <label key={id} className="relative cursor-pointer">
                <input
                  type="radio"
                  name="answerer"
                  checked={answerer === id}
                  onChange={() => setAnswerer(id)}
                  className="peer sr-only"
                />
                <span
                  className="flex min-h-[44px] items-center rounded-full px-4 text-sm font-medium text-spotify-silver
                    hover:text-spotify-white transition-colors peer-checked:bg-spotify-green peer-checked:text-white
                    peer-focus-visible:ring-2 peer-focus-visible:ring-spotify-green peer-focus-visible:ring-offset-2"
                >
                  {ANSWERERS[id]}
                </span>
              </label>
            ))}
          </div>

          {/* Only hidden, so that what was typed and uploaded is still there after a look at the other one. */}
          <div hidden={answerer !== 'general'} className="-mx-4 text-left">
            <ChatInput newThreadAgentId={GENERAL_ASSISTANT_ID} autoFocus={!!newThread} />
          </div>
          {answerer === 'complex' && (isPlanBeside ? (
            <p role="status" className="py-4 text-sm text-spotify-silver">
              A complex task still has a plan that is not over.{' '}
              <Link
                to={`/deep-agent/${planId}`}
                className="inline-flex min-h-[44px] md:min-h-0 items-center font-medium text-spotify-green underline rounded
                  focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green"
              >
                Open the plan
              </Link>
            </p>
          ) : <DeepAgentInput />)}

          <div className="mx-auto mt-6 grid max-w-lg grid-cols-1 sm:grid-cols-3 gap-3">
            <button
              onClick={() => navigate('/threads')}
              className="flex flex-col items-center gap-1 p-3 rounded-xl border border-spotify-gray
                hover:border-spotify-green hover:bg-spotify-lavender transition-all group"
            >
              <MessageSquare size={20} className="text-spotify-lightgray group-hover:text-spotify-green transition-colors" />
              <span className="text-sm font-medium text-spotify-white">Threads</span>
              <span className="text-[11px] text-spotify-lightgray">View past conversations</span>
            </button>

            <button
              onClick={() => navigate('/approvals')}
              className="flex flex-col items-center gap-1 p-3 rounded-xl border border-spotify-gray
                hover:border-spotify-green hover:bg-spotify-lavender transition-all group"
            >
              <ClipboardCheck size={20} className="text-spotify-lightgray group-hover:text-spotify-green transition-colors" />
              <span className="text-sm font-medium text-spotify-white">Approvals</span>
              <span className="text-[11px] text-spotify-lightgray">Review pending items</span>
            </button>

            <button
              onClick={() => {}}
              className="flex flex-col items-center gap-1 p-3 rounded-xl border border-spotify-gray
                bg-spotify-darkgray cursor-default"
            >
              <Briefcase size={20} className="text-spotify-lightgray" />
              <span className="text-sm font-medium text-spotify-white">Positions</span>
              <span className="text-[11px] text-spotify-lightgray">Select from sidebar</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
