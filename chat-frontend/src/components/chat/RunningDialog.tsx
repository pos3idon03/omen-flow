import { Bot } from 'lucide-react';
import { useChatStore } from '../../stores/chatStore';
import { isRunningHere } from '../../stores/runTurn';
import AgentStepList from './AgentStepList';
import RunStatus from '../shared/RunStatus';
import LostConnection from '../shared/LostConnection';
import { useWaitsForPlace, WAITS_FOR_PLACE } from '../../hooks/useWaitsForPlace';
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
  const running = useChatStore(isRunningHere);
  const convId = useChatStore((s) => s.runningConversationId);
  // Nothing of one conversation stays on the screen of another.
  return running ? <RunProgress key={convId} /> : null;
}

function RunProgress() {
  const activeStatus = useChatStore((s) => s.activeStatus);
  const activeNodeName = useChatStore((s) => s.activeNodeName);
  const activeTrajectory = useChatStore((s) => s.activeTrajectory);
  const plan = useChatStore((s) => s.activePlans[s.activePlans.length - 1]);
  const hasOthers = useChatStore((s) => s.activeAgents.length > 1);
  const runStartedAt = useChatStore((s) => s.runStartedAt);
  const activeRoutingSteps = useChatStore((s) => s.activeRoutingSteps);
  const documents = useChatStore((s) => s.activeDocumentProgress) ?? [];
  const expectedDuration = useChatStore((s) => s.expectedDuration);
  const connection = useChatStore((s) => s.connection);
  const waitsForPlace = useWaitsForPlace(useChatStore((s) => s.isQueued && s.connection === 'open'));
  const isReadingSeveral = documents.length > 1;
  const label = isReadingSeveral
    ? `Reading ${documents.length} files…`
    : activeStatus ?? (activeNodeName ? `${activeNodeName} reasoning` : waitsForPlace ? WAITS_FOR_PLACE : 'Thinking…');

  // Each thing is said once: these say themselves what happens now, and a plan says more than an estimate.
  const isReading = documents.length === 1;
  const isRouting = activeRoutingSteps.length > 0 && !activeStatus;
  const isSaidAbove = isReading || (!isReadingSeveral && isRouting && activeRoutingSteps.some((s) => s.status === 'active'));
  const estimate = plan ? null : expectedDuration;
  const showAgents = !plan && activeTrajectory.length > (activeStatus ? 1 : 0);

  return (
    <div
      className="px-0 py-3"
      data-testid="running-dialog"
    >
      <div className="flex gap-3">
        <div className="shrink-0 w-8 h-8 rounded-full flex items-center justify-center bg-spotify-gray border border-spotify-line">
          <Bot size={16} className="text-spotify-silver" />
        </div>
        <div className="min-w-0 w-full max-w-[85%] md:max-w-md rounded-2xl rounded-bl-md px-4 py-3 bg-spotify-darkgray border border-spotify-gray">
          {isRouting && (
            <div className="mb-2">
              <RoutingStepList steps={activeRoutingSteps} />
            </div>
          )}

          {isReading && (
            <div className="mb-2">
              <DocumentReadingProgress progress={documents[0]} />
            </div>
          )}

          {runStartedAt && estimate && (
            <div className="mb-2">
              <WorkflowProgressBar
                startedAt={runStartedAt}
                expectedDuration={estimate}
              />
            </div>
          )}

          <RunStatus top="-top-6" label={label} isSaid={isSaidAbove} startedAt={runStartedAt} plan={plan} hasOthers={hasOthers}>
            {estimate && <span>est. {formatExpectedDuration(estimate)}</span>}
          </RunStatus>

          <LostConnection connection={connection} goesOn="The agent keeps working on the server." />

          {showAgents && (
            <div className="mt-2">
              <AgentStepList trajectory={activeTrajectory} activeNode={activeNodeName} />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
