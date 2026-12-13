import { useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { Briefcase, MessageSquare, ClipboardCheck } from 'lucide-react';
import { useAuthStore } from '../stores/authStore';
import { useChatStore, setChatNavigate, clearChatNavigate } from '../stores/chatStore';
import { useDeepAgentStore } from '../stores/deepAgentStore';
import DeepAgentInput from '../components/deepAgent/DeepAgentInput';
import DeepAgentChat from '../components/deepAgent/DeepAgentChat';

export default function HomePage() {
  const user = useAuthStore((s) => s.user);
  const navigate = useNavigate();
  const hydrate = useChatStore((s) => s.hydrate);
  const planStatus = useDeepAgentStore((s) => s.planStatus);

  useEffect(() => {
    setChatNavigate(navigate);
    return () => clearChatNavigate();
  }, [navigate]);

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

  if (isDeepAgentActive) {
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
        <div className="animate-fadeIn text-center max-w-lg">
          {displayName && (
            <h1 className="text-2xl font-semibold text-spotify-white mb-2">
              Welcome back, {displayName}
            </h1>
          )}
          <p className="text-spotify-silver mb-8">
            Select a position from the sidebar to start a new workflow, or browse your past threads.
          </p>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <button
              onClick={() => navigate('/threads')}
              className="flex flex-col items-center gap-2 p-5 rounded-xl border border-spotify-gray
                hover:border-spotify-green hover:bg-spotify-lavender transition-all group"
            >
              <MessageSquare size={24} className="text-spotify-lightgray group-hover:text-spotify-green transition-colors" />
              <span className="text-sm font-medium text-spotify-white">Threads</span>
              <span className="text-[11px] text-spotify-lightgray">View past conversations</span>
            </button>

            <button
              onClick={() => navigate('/approvals')}
              className="flex flex-col items-center gap-2 p-5 rounded-xl border border-spotify-gray
                hover:border-spotify-green hover:bg-spotify-lavender transition-all group"
            >
              <ClipboardCheck size={24} className="text-spotify-lightgray group-hover:text-spotify-green transition-colors" />
              <span className="text-sm font-medium text-spotify-white">Approvals</span>
              <span className="text-[11px] text-spotify-lightgray">Review pending items</span>
            </button>

            <button
              onClick={() => {}}
              className="flex flex-col items-center gap-2 p-5 rounded-xl border border-spotify-gray
                bg-spotify-darkgray cursor-default"
            >
              <Briefcase size={24} className="text-spotify-lightgray" />
              <span className="text-sm font-medium text-spotify-white">Positions</span>
              <span className="text-[11px] text-spotify-lightgray">Select from sidebar</span>
            </button>
          </div>

          <DeepAgentInput />
        </div>
      </div>
    </div>
  );
}
