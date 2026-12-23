import { useEffect, useRef, type ReactNode } from 'react';
import { Bot, Clock, MessageSquare, Paperclip, Workflow, type LucideIcon } from 'lucide-react';
import { isToolFailure } from '../../utils/actionReview';
import { deadlineOf, descriptionOf, whoAnswers } from '../../utils/approvalText';
import { closedReason, isExpired } from '../../utils/closedQuestion';
import type { Approval, ApprovalDecision, OriginalInput } from '../../types/approval';
import { VisibleText } from '../shared/ActionArguments';
import ActionReview from '../shared/ActionReview';
import Modal from '../shared/Modal';
import RequestText from '../shared/RequestText';
import FromTo from './FromTo';

function Fact({ icon: Icon, label, children }: { icon: LucideIcon; label: string; children: ReactNode }) {
  return (
    <span className="flex min-w-0 items-center gap-1.5 rounded-md bg-surface-sunken px-2.5 py-1 text-xs text-ink-muted">
      <Icon size={12} className="shrink-0" aria-hidden />
      <span className="min-w-0 break-words"><span className="sr-only">{label}: </span>{children}</span>
    </span>
  );
}

/** What became of it. Somebody else can answer or close it while the dialog is open. */
function outcomeOf(approval: Approval): string {
  if (approval.status === 'pending') return '';
  if (isExpired(approval)) return closedReason(approval);
  return `This was ${isToolFailure(approval.metadata) ? 'answered' : approval.status}.`;
}

function UserRequest({ input }: { input: OriginalInput }) {
  const attachments = input.attachments ?? [];
  if (!input.query && attachments.length === 0) return null;
  return (
    <div className="space-y-2">
      <h3 className="flex items-center gap-2 text-xs font-medium text-ink-muted">
        <MessageSquare size={14} aria-hidden /> User Request
      </h3>
      <div className="space-y-3 rounded-lg border border-line p-3">
        {input.query && (
          <p className="max-h-48 overflow-y-auto whitespace-pre-wrap break-words text-sm text-ink">
            <VisibleText text={input.query} />
          </p>
        )}
        {attachments.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {attachments.map((file, i) => (
              <Fact key={i} icon={Paperclip} label="File">{file.name || file.type || 'Attachment'}</Fact>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

interface ApprovalDetailModalProps {
  approval: Approval;
  /** Why the last answer was refused. */
  refusal: string;
  onClose: () => void;
  /** Set when the person here decides. */
  onAnswer?: (decision: ApprovalDecision, feedback?: string) => Promise<void>;
}

export default function ApprovalDetailModal({ approval, refusal, onClose, onAnswer }: ApprovalDetailModalProps) {
  const refusalRef = useRef<HTMLParagraphElement>(null);
  const { metadata } = approval;
  const isAgent = metadata?.target_type === 'agent';
  const agentName = isAgent ? approval.workflow_name : metadata?.agent_name || approval.node_name;
  const description = descriptionOf(approval);
  const isPending = approval.status === 'pending';
  const deadline = deadlineOf(approval);

  // The buttons can be gone now, and the focus with them.
  useEffect(() => {
    if (refusal) refusalRef.current?.focus();
  }, [refusal]);

  return (
    <Modal open onClose={onClose} title={approval.title} wide>
      <div className="space-y-4">
        <FromTo approval={approval} />
        <div className="flex flex-wrap items-center gap-2">
          {agentName && <Fact icon={Bot} label="Agent">{agentName}</Fact>}
          {!isAgent && <Fact icon={Workflow} label="Workflow">{approval.workflow_name}</Fact>}
          {approval.created_at && <Fact icon={Clock} label="Asked">{new Date(approval.created_at).toLocaleString()}</Fact>}
        </div>

        {deadline && (
          <p className="text-sm text-ink">{deadline}. Without an answer by then it counts as rejected.</p>
        )}

        {/* Always there, so that a change is read out while the dialog is open. */}
        <p role="status" className="text-sm text-ink empty:sr-only">
          {outcomeOf(approval)}
          {!isPending && approval.resolved_at && ` (${new Date(approval.resolved_at).toLocaleString()})`}
        </p>

        {metadata?.original_input && <UserRequest input={metadata.original_input} />}

        <ActionReview
          metadata={metadata}
          fallback={description
            ? <RequestText text={description} metadata={metadata} />
            : <p className="text-sm text-ink-muted">No description.</p>}
          onAnswer={isPending ? onAnswer : undefined}
        />

        {isPending && !onAnswer && <p className="text-sm text-ink">{whoAnswers(approval)}</p>}

        {refusal && (
          <p
            ref={refusalRef}
            role="alert"
            tabIndex={-1}
            className="break-words rounded-lg border border-danger/40 bg-danger-soft p-3 text-sm text-danger focus:outline-none focus-visible:ring-2 focus-visible:ring-danger"
          >
            {refusal}
          </p>
        )}
      </div>
    </Modal>
  );
}
