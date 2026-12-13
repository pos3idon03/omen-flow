import { useState } from 'react';
import { ShieldCheck, X } from 'lucide-react';
import { useChatStore } from '../../stores/chatStore';
import { useApprovalStore } from '../../stores/approvalStore';
import type { ChatMessage } from '../../types/chat';
import { isAboutTool, isToolFailure } from '../../utils/actionReview';
import { approvalOfRun } from '../../utils/approvalOfRun';
import { whoAnswers } from '../../utils/approvalText';
import { VisibleText } from '../shared/ActionArguments';
import ActionReview, { ActionReviewCard } from '../shared/ActionReview';
import Button from '../shared/Button';
import WaitingForReviewer from '../shared/WaitingForReviewer';

/** Plain text: what it says can come from anywhere. */
function PlainText({ text }: { text: string }) {
  return <p className="whitespace-pre-wrap break-words text-sm text-spotify-white"><VisibleText text={text} /></p>;
}

function ReviewerAnswers({ message }: { message: ChatMessage }) {
  const { question } = message;
  const toGive = useApprovalStore((s) => s.toGive);
  const toReceive = useApprovalStore((s) => s.toReceive);
  const done = useApprovalStore((s) => s.done);
  const stopping = useChatStore((s) => !!s.activeConversationId && s.stopping.has(s.activeConversationId));
  const stop = useChatStore((s) => s.stopExecution);
  const leave = useChatStore((s) => s.leaveInterrupt);

  const approval = approvalOfRun([...toGive, ...toReceive, ...done], question?.runId);
  // After a reload the tool and its arguments are only in the list of approvals.
  const metadata = (question?.metadata?.tool_name ? null : approval?.metadata) ?? question?.metadata ?? null;
  return (
    <WaitingForReviewer
      goesOnHere={!!question?.runId}
      state={question?.state}
      stopping={stopping}
      onStop={stop}
      onLeave={leave}
    >
      <ActionReview metadata={metadata} fallback={<PlainText text={question?.text || message.content} />} />
      {approval?.status === 'pending' && <p className="text-sm text-spotify-white">{whoAnswers(approval)}</p>}
    </WaitingForReviewer>
  );
}

/** What can be done about the open question of a conversation, besides typing an answer. */
export default function InterruptPrompt({ message }: { message: ChatMessage }) {
  const decide = useChatStore((s) => s.decideInterrupt);
  const reload = useChatStore((s) => s.reloadInterrupt);
  const [sending, setSending] = useState(false);
  const { question, interruptType: type } = message;
  const metadata = question?.metadata ?? null;

  if (question?.forReviewer) return <ReviewerAnswers message={message} />;

  const aboutTool = isAboutTool(metadata);
  // Nobody approves what is not on the screen: the server has to say it again after a reload.
  const isShown = !!question?.id && (!aboutTool || isToolFailure(metadata) || !!metadata?.content_preview);
  if (aboutTool && isShown) return <ActionReviewCard key={question.id} metadata={metadata} onAnswer={decide} />;
  if (!aboutTool && type !== 'input' && type !== 'gate') return null;

  const send = async (action: () => Promise<void>) => {
    setSending(true);
    await action();
    setSending(false);
  };
  return (
    <div
      role="group"
      aria-label="Your decision"
      className="space-y-3 rounded-lg border border-amber-500/30 bg-amber-500/5 p-3"
    >
      {aboutTool && <PlainText text={message.content} />}
      {!aboutTool && metadata?.note && <ActionReview metadata={metadata} />}
      <p className="text-sm text-spotify-white">
        {isShown ? 'Approve or reject this, or type what should change.' : 'This has to be loaded again before it can be approved.'}
      </p>
      <div className="flex flex-wrap gap-2">
        {isShown ? (
          <Button size="sm" disabled={sending} onClick={() => send(() => decide('approved'))}>
            <ShieldCheck size={14} aria-hidden /> Approve
          </Button>
        ) : (
          <Button size="sm" variant="secondary" disabled={sending} onClick={() => send(reload)}>Show it again</Button>
        )}
        <Button size="sm" variant="danger" disabled={sending} onClick={() => send(() => decide('rejected'))}>
          <X size={14} aria-hidden /> Reject
        </Button>
      </div>
    </div>
  );
}
