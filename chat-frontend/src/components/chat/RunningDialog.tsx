import { Bot, Loader2, Brain } from 'lucide-react';
import { useChatStore } from '../../stores/chatStore';
import AgentStepList from './AgentStepList';
import RunTimer from './RunTimer';
import RoutingStepList from './RoutingStepList';
import DocumentReadingProgress from './DocumentReadingProgress';
import WorkflowProgressBar from './WorkflowProgressBar';

function formatExpectedDuration(ms: number): string {
  const totalSec = Math.round(ms / 1000);
  if (totalSec < 60) return `${totalSec}s`;
  const min = Math.floor(totalSec / 60);
  const sec = totalSec % 60;
  return sec > 0 ? `${min}m ${sec}s` : `${min}m`;
}

export default function RunningDialog() {
  const running = useChatStore((s) => s.running);
  const activeConversationId = useChatStore((s) => s.activeConversationId);
  const runningConversationId = useChatStore((s) => s.runningConversationId);
  const activeNodeName = useChatStore((s) => s.activeNodeName);
  const activeTrajectory = useChatStore((s) => s.activeTrajectory);
  const runStartedAt = useChatStore((s) => s.runStartedAt);
  const activeRoutingSteps = useChatStore((s) => s.activeRoutingSteps);
  const activeDocumentProgress = useChatStore((s) => s.activeDocumentProgress);
  const expectedDuration = useChatStore((s) => s.expectedDuration);

  if (!running || activeConversationId !== runningConversationId) return null;

  const statusLabel = activeNodeName
    ? `${activeNodeName} reasoning`
    : 'Reasoning...';

  return (
    <div
      className="px-0 py-3"
      data-testid="running-dialog"
    >
      <div className="flex gap-3">
        <div className="shrink-0 w-8 h-8 rounded-full flex items-center justify-center bg-spotify-gray border border-spotify-lightgray">
          <Bot size={16} className="text-spotify-silver" />
        </div>
        <div className="rounded-2xl rounded-bl-md px-4 py-3 bg-spotify-darkgray border border-spotify-gray max-w-[85%]">
          {activeRoutingSteps.length > 0 && (
            <div className="mb-2">
              <RoutingStepList steps={activeRoutingSteps} />
            </div>
          )}

          {activeDocumentProgress && !activeDocumentProgress.done && (
            <div className="mb-2">
              <DocumentReadingProgress progress={activeDocumentProgress} />
            </div>
          )}

          {runStartedAt && expectedDuration && (
            <div className="mb-2">
              <WorkflowProgressBar
                startedAt={runStartedAt}
                expectedDuration={expectedDuration}
              />
            </div>
          )}

          <div className="flex items-center justify-between gap-3 mb-1" data-testid="thinking-indicator">
            <div className="flex items-center gap-1.5 min-w-0">
              <Brain size={14} className="text-spotify-green shrink-0" />
              <span className="text-xs font-medium text-spotify-green truncate">
                {statusLabel}
              </span>
              <Loader2 size={10} className="animate-spin text-spotify-green shrink-0" />
            </div>
            <div className="flex items-center gap-2">
              {expectedDuration && (
                <span className="text-[10px] text-spotify-lightgray whitespace-nowrap">
                  est. {formatExpectedDuration(expectedDuration)}
                </span>
              )}
              {runStartedAt && <RunTimer startedAt={runStartedAt} />}
            </div>
          </div>

          {activeTrajectory.length > 0 && (
            <div className="mt-2">
              <AgentStepList trajectory={activeTrajectory} activeNode={activeNodeName} />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
