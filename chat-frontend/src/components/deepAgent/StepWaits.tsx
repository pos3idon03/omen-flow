import { useApprovalStore } from '../../stores/approvalStore';
import type { WaitingStep } from '../../stores/deepAgentStore';
import { whoAnswers } from '../../utils/approvalOfRun';
import ActionReview from '../shared/ActionReview';
import WaitingForReviewer from '../shared/WaitingForReviewer';

interface StepWaitsProps {
  waiting: WaitingStep;
  stopping: boolean;
  onStop: () => void;
  onLeave: () => void;
}

/** A step of a plan that goes on by itself after the answer of a reviewer. */
export default function StepWaits({ waiting, stopping, onStop, onLeave }: StepWaitsProps) {
  const toGive = useApprovalStore((s) => s.toGive);
  const toReceive = useApprovalStore((s) => s.toReceive);
  const approval = [...toGive, ...toReceive].find((a) => a.thread_id === waiting.threadId);
  return (
    <WaitingForReviewer goesOnHere canLeave stopping={stopping} onStop={onStop} onLeave={onLeave}>
      <p className="text-sm text-spotify-white break-words">
        {waiting.step != null && `Step ${waiting.step}: `}{waiting.agentName || 'The agent'} waits for an approval.
      </p>
      {approval && (
        <>
          <ActionReview metadata={approval.metadata ?? null} />
          <p className="text-sm text-spotify-white">{whoAnswers(approval)}</p>
        </>
      )}
    </WaitingForReviewer>
  );
}
